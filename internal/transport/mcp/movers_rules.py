"""Default rules for the movers tools (plan 41/26 C4).

The upstream movers lists carry warrants, rights, units, rows with no previous
close, and prints of a few shares. The default list drops those rows and says
how many it dropped. A move over 100% is not dropped: it is flagged in the
notice, because the feed does not verify it.
"""

import re
from typing import Any, Dict, List, Optional, Tuple

from internal.transport.mcp.filters import _as_float

# The documented maximum page of the upstream movers list (tools_equity.py).
MOVERS_WINDOW: int = 99
# Prints under this many shares are excluded by default.
TINY_PRINT_VOLUME: int = 10_000
# A move larger than this (percent) is flagged in the notice.
FLAGGED_MOVE_PERCENT: float = 100.0

_ARTIFACT_SYMBOL = re.compile(r"\.(WS|WT|RT|U)$")
_ARTIFACT_TYPE_WORDS = ("WARRANT", "RIGHT", "UNIT")


def apply_movers_rules(
    rows: List[Dict[str, Any]],
    include_artifacts: bool = False,
) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
    """Drop artefact rows unless asked to keep them. Returns the kept rows and the counts dropped."""
    kept: List[Dict[str, Any]] = []
    excluded = {"warrant_right_unit": 0, "no_previous_close": 0, "tiny_print": 0}
    for row in rows:
        if not include_artifacts:
            symbol = str(row.get("symbol", "")).upper()
            kind = str(row.get("type", "")).upper()
            if _ARTIFACT_SYMBOL.search(symbol) or any(w in kind for w in _ARTIFACT_TYPE_WORDS):
                excluded["warrant_right_unit"] += 1
                continue
            previous = _as_float(row.get("previousClose"))
            if previous is None or previous <= 0:
                excluded["no_previous_close"] += 1
                continue
            volume = _as_float(row.get("volume"))
            if volume is not None and volume < TINY_PRINT_VOLUME:
                excluded["tiny_print"] += 1
                continue
        kept.append(row)
    return kept, excluded


def _moves_over_limit(rows: List[Dict[str, Any]]) -> int:
    count = 0
    for row in rows:
        change: Optional[float] = _as_float(row.get("changePercent"))
        if change is not None and abs(change) > FLAGGED_MOVE_PERCENT:
            count += 1
    return count


def movers_notices(excluded: Dict[str, int], shown: List[Dict[str, Any]]) -> List[str]:
    """Notice sentences for a movers list. A clause with a zero count is left out."""
    notices: List[str] = []
    clauses = []
    if excluded.get("warrant_right_unit"):
        clauses.append(f"{excluded['warrant_right_unit']} warrant, right or unit rows")
    if excluded.get("no_previous_close"):
        clauses.append(f"{excluded['no_previous_close']} with no previous close")
    if excluded.get("tiny_print"):
        clauses.append(f"{excluded['tiny_print']} with volume under {TINY_PRINT_VOLUME:,}")
    if clauses:
        notices.append(
            "Excluded from this list: " + ", ".join(clauses)
            + ". Pass include_artifacts=true to keep them."
        )
    flagged = _moves_over_limit(shown)
    if flagged:
        notices.append(
            f"{flagged} move(s) over {FLAGGED_MOVE_PERCENT:g}% are in this list and are unverified."
        )
    return notices
