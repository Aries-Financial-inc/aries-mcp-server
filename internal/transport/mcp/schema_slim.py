"""Shrink the primary MCP surface's per-request tool schema.

Clients can include the tool catalog on every model turn, making its size a
recurring input cost. This module runs once at import time, after every
``tools_*`` module has registered its tools, and rewrites the registered tools
in place.

GATED: the whole pass runs only when ``MCP_COMPACT_TOOL_DESCRIPTIONS_ENABLED``
is true (default false). Off, ``tools/list`` is byte-identical to the
registry. Set it false and restart to roll back.

WHAT THIS DOES NOT DO: no tool is removed, renamed, or made unreachable, and
no parameter is dropped -- ``table_title`` stays because the chat agent is told
to set it. The Mongo + S3 WORM audit trail (which keys on tool name) is
unaffected.

SCOPE: the ``mcp`` instance only. ``catalog_introspect`` reads
``get_tool_description()`` and keeps the full text.

The pass, per tool:

    1  drop the shared output_type rules block (_RULES_STANDARD, byte-identical
       across the tools that carry it). Tool-specific blocks stay verbatim.
    2  drop "Returns columns" (order tools keep theirs)
    3  move FILTERS prose onto the matching inputSchema property descriptions
       (the longer of it and the handler's Args doc wins)
    4  rewrite Optional[X] anyOf/null branches as type: [X, "null"]
    5  replace the core prose with the reviewed text in compact_descriptions.py
    6  add the degraded-feed note (DEGRADED_TOOL_NOTES) last, so no earlier step removes it

Measure with a real tokenizer; chars/4 understates this catalog.
"""

import re
from typing import Any, Dict, Iterable, Iterator, Optional, Tuple

from fastmcp import FastMCP

from internal.config import get_config
from internal.infra.observability import get_logger
from internal.transport.mcp.compact_descriptions import PRIMARY_TOOL_DESCRIPTIONS
from internal.transport.mcp.tool_description_registry import (
    _RULES_STANDARD,
    with_degraded_note,
)

logger = get_logger(__name__)

# Both headings a rules block can open with: the shared data-handling text and
# the chart-tool blocks (volatility surface, IV smile), which are not shared.
RULES_MARKERS = ("DATA HANDLING GUIDANCE", "TOOL RULES FOR AI")
RETURNS_MARKER = "Returns columns: ["
_RETURNS_LINE = re.compile(r"\nReturns columns: \[[^\n]*\]")
FILTERS_MARKER = "FILTERS (all optional"

# Step 1 removes ONLY this block, because it is byte-identical across every tool
# that carries it. A tool that appends a rule to it (get_company_executives)
# no longer matches and stays inline -- which is right, since that rule exists
# nowhere else.
#
# The block is the public server's output_type guidance. Compacting strips it
# from every tool, so enable MCP_COMPACT_TOOL_DESCRIPTIONS_ENABLED only when the
# consuming agent carries that guidance in its own system prompt.
_DUPLICATED_RULES = frozenset({_RULES_STANDARD.strip()})

# Step 2 exempts the order tools: the agent reads the confirmation back to the
# user, and the returns line is the ONLY place the confirmation fields (status,
# order id, qty, price) are named. delete_watchlist's prose says to inspect the
# returned name/symbols to tell a delete from a last-watchlist reset.
_KEEP_RETURNS_LINE = frozenset({
    "place_order",
    "preview_order",
    "update_order",
    "cancel_order",
    "delete_watchlist",
})

_NULL_BRANCH = {"type": "null"}
_MISSING = object()

# "  sector (str) — Sector name (case-insensitive equality). Example: "TECH""
# Two-space indent, name, parenthesised type, em-dash or hyphen, then the doc.
# The type is dropped: the JSON schema already states it.
_FILTER_LINE = re.compile(r"^ {2}(\w+)\s*\(([^)]*)\)\s*[-—]\s*(.+)$")


# ---------------------------------------------------------------------------
# Description surgery (steps 1, 2, 3, 5)
# ---------------------------------------------------------------------------

def _find_rules(text: str) -> int:
    """Index of the first rules heading in *text*, or -1."""
    hits = [i for i in (text.find(m) for m in RULES_MARKERS) if i != -1]
    return min(hits) if hits else -1


def _cut_paragraph(text: str, marker: str) -> Tuple[str, str]:
    """Split the paragraph containing *marker* out of *text*.

    The paragraph runs from the marker to the next blank line (or the end of
    *text*), and absorbs the blank line that introduces it. Returns
    ``(remainder, block)``; *block* is "" if absent.
    """
    start = text.find(marker)
    if start == -1:
        return text, ""
    end = text.find("\n\n", start)
    if end == -1:
        end = len(text)
    if text[start - 2:start] == "\n\n":
        start -= 2
    return text[:start] + text[end:], text[start:end]


def strip_duplicated_rules(description: str) -> str:
    """Step 1: drop the rules block iff it is one of the shared two."""
    start = _find_rules(description)
    if start == -1:
        return description
    if description[start:].strip() not in _DUPLICATED_RULES:
        return description  # tool-specific block -- it says something
    if description[start - 2:start] == "\n\n":
        start -= 2
    return description[:start]


def strip_returns_line(description: str) -> str:
    """Step 2: drop the generated ``Returns columns: [...]`` line.

    get_tool_description appends it on its own line; the rules block follows on
    the next line, so only the line itself is cut.
    """
    return _RETURNS_LINE.sub("", description)


def extract_filter_docs(description: str) -> Tuple[str, Dict[str, str]]:
    """Step 3: lift the FILTERS prose block into per-parameter docs.

    Returns ``(description_without_the_block, {param: doc})``. If no line
    parses, the prose is kept rather than silently dropped.
    """
    remainder, block = _cut_paragraph(description, FILTERS_MARKER)
    if not block:
        return description, {}

    docs: Dict[str, str] = {}
    for line in block.splitlines():
        match = _FILTER_LINE.match(line)
        if match:
            docs[match.group(1)] = match.group(3).strip()
    if not docs:
        return description, {}
    return remainder, docs


def compact_tool_description(tool_name: str, description: str) -> str:
    """Step 5: reviewed core prose, keeping tool-specific contract blocks.

    Run after extract_filter_docs so argument docs are already on the schema.
    Kept: an unparsed FILTERS paragraph, the returns line (order tools), and
    any rules block that survived step 1. Unknown tools keep their text.
    """
    core = PRIMARY_TOOL_DESCRIPTIONS.get(tool_name)
    if core is None:
        return description

    start = _find_rules(description)
    body, rules = (description, "") if start == -1 else (description[:start], description[start:])
    body, returns = _cut_paragraph(body, RETURNS_MARKER)
    _, filters = _cut_paragraph(body, FILTERS_MARKER)
    return "\n\n".join(
        part.strip() for part in (core, filters, returns, rules) if part.strip()
    )


# ---------------------------------------------------------------------------
# inputSchema surgery (steps 3, 4)
# ---------------------------------------------------------------------------

def collapse_optionals(node: Any) -> Any:
    """Rewrite ``Optional[X]``'s ``anyOf: [X, null]`` as ``type: [X, "null"]``.

    Same accepted values -- an explicit null stays valid for clients that
    validate calls against inputSchema -- in a fraction of the chars. The
    redundant ``"default": null`` is dropped. Left untouched: genuine unions
    (3+ branches, or two non-null branches) and branches without a single
    plain ``type`` or with ``enum``/``const``, where null cannot be added by
    widening ``type`` alone. Returns a freshly built structure.
    """
    if isinstance(node, list):
        return [collapse_optionals(item) for item in node]
    if not isinstance(node, dict):
        return node

    out = {key: collapse_optionals(value) for key, value in node.items()}
    branches = out.get("anyOf")
    if isinstance(branches, list) and len(branches) == 2 and _NULL_BRANCH in branches:
        non_null = [branch for branch in branches if branch != _NULL_BRANCH]
        if (
            len(non_null) == 1
            and isinstance(non_null[0], dict)
            and isinstance(non_null[0].get("type"), str)
            and "enum" not in non_null[0]
            and "const" not in non_null[0]
        ):
            branch = non_null[0]
            del out["anyOf"]
            if out.get("default", _MISSING) is None:
                del out["default"]
            out = {**branch, **out, "type": [branch["type"], "null"]}
    return out


def slim_input_schema(
    schema: Dict[str, Any],
    filter_docs: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """Apply steps 3-4 to one generated inputSchema."""
    slimmed: Dict[str, Any] = collapse_optionals(schema)

    properties = slimmed.get("properties")
    if not isinstance(properties, dict):
        return slimmed

    for name, doc in (filter_docs or {}).items():
        prop = properties.get(name)
        if not isinstance(prop, dict):
            continue
        # Both texts reached the model before compaction (Args doc in the
        # schema, FILTERS line in the prose); keep the more complete one. The
        # registry line usually wins (full Allowed: lists, examples), but on
        # range suffixes it is a bare ">= value" and the Args doc names the field.
        if len(doc) > len(prop.get("description") or ""):
            prop["description"] = doc
    return slimmed


# ---------------------------------------------------------------------------
# The one-shot pass
# ---------------------------------------------------------------------------

def _registered_tools(server: FastMCP) -> Iterator[Any]:
    """Yield the live ``FunctionTool`` objects registered on *server*.

    This pass runs at module-import time where there is no event loop to await
    ``list_tools()`` on. ``_local_provider._components`` is the synchronous
    store those tools live in; mutating them here is what the wire sees.

    Private-attribute access is guarded: a FastMCP upgrade that moves this
    store raises here rather than silently shipping the full schema.
    ``tests/test_schema_slim.py`` fails loudly if so.
    """
    components = getattr(getattr(server, "_local_provider", None), "_components", None)
    if not isinstance(components, dict):
        raise RuntimeError(
            "Cannot reach FastMCP's tool store to slim the tool schema "
            "(expected mcp._local_provider._components to be a dict, got "
            f"{type(components).__name__}). FastMCP's internals moved; update "
            "internal/transport/mcp/schema_slim.py before deploying."
        )
    for key, component in components.items():
        if str(key).startswith("tool:") and hasattr(component, "parameters"):
            yield component


def slim_tools(tools: Iterable[Any]) -> Dict[str, int]:
    """Rewrite each tool's description and parameters in place."""
    stats = {"tools": 0, "rules_stripped": 0, "returns_stripped": 0,
             "filter_docs_moved": 0, "descriptions_compacted": 0,
             "chars_before": 0, "chars_after": 0}

    for tool in tools:
        description = tool.description or ""
        schema = tool.parameters or {}
        stats["tools"] += 1
        stats["chars_before"] += len(description) + len(str(schema))

        without_rules = strip_duplicated_rules(description)
        stats["rules_stripped"] += without_rules != description

        if tool.name in _KEEP_RETURNS_LINE:
            without_returns = without_rules
        else:
            without_returns = strip_returns_line(without_rules)
            stats["returns_stripped"] += without_returns != without_rules

        final_description, filter_docs = extract_filter_docs(without_returns)
        stats["filter_docs_moved"] += len(filter_docs)

        compact_description = compact_tool_description(tool.name, final_description)
        compact_description = with_degraded_note(tool.name, compact_description)
        stats["descriptions_compacted"] += compact_description != final_description
        tool.description = compact_description.strip()
        tool.parameters = slim_input_schema(schema, filter_docs)
        stats["chars_after"] += len(tool.description) + len(str(tool.parameters))
    return stats


def slim_tool_schemas(server: FastMCP) -> Optional[Dict[str, int]]:
    """Compact *server*'s tools when the flag is on; otherwise do nothing."""
    if not get_config().server.compact_tool_descriptions_enabled:
        logger.info("primary_tool_schema_compaction_disabled")
        return None
    stats = slim_tools(_registered_tools(server))
    logger.info("primary_tool_schema_slimmed", extra=dict(stats))
    return stats
