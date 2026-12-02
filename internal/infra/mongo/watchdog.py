"""MongoDB connectivity gate and watchdog: restart the pod when MongoDB stays down.

Startup gate (``startup_gate``)
    Pings every configured MongoDB client (audit + OAuth). A failing client is
    retried once after each delay in ``MONGO_RECONNECT_DELAYS_S`` (default 5s,
    10s, 15s). If it is still unreachable, a restart is requested and
    ``MongoUnavailableError`` is raised, which aborts app startup.

Runtime watchdog (``run_watchdog``)
    Every ``MONGO_WATCHDOG_INTERVAL_S`` (default 15s) runs the same
    ping-with-retries. If MongoDB stays unreachable through all retries, a
    restart is requested and SIGTERM is sent to this process so uvicorn drains
    in-flight requests and shuts down cleanly.

Either way the container exits non-zero and the orchestrator starts a new one:
  - startup: uvicorn returns, ``app.main`` sees ``restart_requested()`` and
    exits with code 1;
  - runtime: after graceful shutdown uvicorn re-raises the SIGTERM, so the
    process ends with code 143 (128 + SIGTERM).

Set ``MONGO_RESTART_ON_UNREACHABLE=false`` to keep the old non-fatal
behaviour: failures are logged and the watchdog keeps checking.
"""

import asyncio
import os
import signal
from typing import Any, Awaitable, Callable, Optional, Sequence

from internal.infra.observability import get_logger
from internal.infra.observability.metrics import MONGO_AUDIT_HEALTHY, OAUTH_MONGO_HEALTHY

logger = get_logger(__name__)

AUDIT = "audit_mongodb"
OAUTH = "oauth_mongodb"

_HEALTH_GAUGES = {AUDIT: MONGO_AUDIT_HEALTHY, OAUTH: OAUTH_MONGO_HEALTHY}

# name -> client exposing ``await client.admin.command("ping")``
Targets = dict[str, Any]
OnHealthy = Callable[[set[str]], Awaitable[None]]


class MongoUnavailableError(RuntimeError):
    """MongoDB stayed unreachable through every retry at startup."""


_restart_reason: Optional[str] = None


def restart_requested() -> Optional[str]:
    """Return why a restart was requested, or None."""
    return _restart_reason


def _request_restart(reason: str) -> None:
    global _restart_reason
    _restart_reason = reason


# ---------------------------------------------------------------------------
# Pinging
# ---------------------------------------------------------------------------

async def ping_all(targets: Targets, timeout_s: Optional[float] = None) -> dict[str, str]:
    """Ping all targets concurrently and update their health gauges.

    Returns {name: error} for the ones that failed (or exceeded ``timeout_s``).
    """

    async def _one(name: str, client: Any) -> Optional[str]:
        try:
            await asyncio.wait_for(client.admin.command("ping"), timeout=timeout_s)
        except asyncio.TimeoutError:
            return f"ping timed out after {timeout_s}s"
        except Exception as exc:  # pymongo raises several unrelated types here
            return str(exc) or type(exc).__name__
        return None

    names = list(targets)
    results = await asyncio.gather(*(_one(n, targets[n]) for n in names))
    failed = {}
    for name, err in zip(names, results):
        gauge = _HEALTH_GAUGES.get(name)
        if gauge is not None:
            gauge.set(0 if err else 1)
        if err:
            failed[name] = err
    return failed


async def ping_with_retries(targets: Targets, delays: Sequence[float]) -> dict[str, str]:
    """Ping; retry the failing targets once after each delay.

    Returns {name: last_error} for targets still unreachable after the last retry.
    """
    failed = await ping_all(targets)
    for attempt, delay in enumerate(delays, start=1):
        if not failed:
            break
        logger.warning(
            "MongoDB unreachable -- retrying",
            targets=sorted(failed),
            retry=attempt,
            max_retries=len(delays),
            retry_in_s=delay,
            error=next(iter(failed.values())),
        )
        await asyncio.sleep(delay)
        failed = await ping_all({name: targets[name] for name in failed})
    return failed


# ---------------------------------------------------------------------------
# Startup gate
# ---------------------------------------------------------------------------

async def startup_gate(
    targets: Targets,
    *,
    delays: Sequence[float],
    restart_on_unreachable: bool,
    on_healthy: Optional[OnHealthy] = None,
    unavailable: Optional[dict[str, str]] = None,
) -> None:
    """Block startup until MongoDB answers, or give up and request a restart.

    ``unavailable`` names MongoDB dependencies whose client could not even be
    created ({name: error}). They are treated like unreachable ones: a fresh
    process is the only retry for client construction, so with
    ``restart_on_unreachable`` they trigger a restart instead of leaving the
    dependency silently disabled.
    """
    if not targets and not unavailable:
        return

    failed = await ping_with_retries(targets, delays) if targets else {}
    failed.update(unavailable or {})
    healthy = set(targets) - set(failed)
    if healthy:
        logger.info("MongoDB connected and verified", targets=sorted(healthy))
        if on_healthy is not None:
            await on_healthy(healthy)

    if not failed:
        return

    if restart_on_unreachable:
        reason = f"MongoDB unreachable at startup after {len(delays)} retries: {sorted(failed)}"
        logger.critical(
            "MongoDB unreachable at startup -- exiting so the pod is restarted",
            targets=sorted(failed),
            retries=len(delays),
            error=next(iter(failed.values())),
        )
        _request_restart(reason)
        raise MongoUnavailableError(reason)

    logger.error(
        "MongoDB unreachable at startup -- continuing degraded "
        "(audit logging and OAuth endpoints fail until it recovers)",
        targets=sorted(failed),
        error=next(iter(failed.values())),
    )


# ---------------------------------------------------------------------------
# Runtime watchdog
# ---------------------------------------------------------------------------

async def run_watchdog(
    targets: Targets,
    *,
    interval_s: float,
    delays: Sequence[float],
    restart_on_unreachable: bool,
    on_healthy: Optional[OnHealthy] = None,
) -> None:
    """Check MongoDB periodically; request a restart if it stays unreachable."""
    if not targets:
        return

    was_failing = False
    while True:
        await asyncio.sleep(interval_s)
        failed = await ping_with_retries(targets, delays)
        healthy = set(targets) - set(failed)

        if healthy and on_healthy is not None:
            try:
                await on_healthy(healthy)
            except Exception as exc:
                logger.warning("MongoDB on_healthy hook failed", error=str(exc))

        if not failed:
            if was_failing:
                logger.info("MongoDB reachable again", targets=sorted(targets))
            was_failing = False
            continue

        was_failing = True
        if restart_on_unreachable:
            reason = f"MongoDB unreachable after {len(delays)} retries: {sorted(failed)}"
            logger.critical(
                "MongoDB unreachable -- shutting down so the pod is restarted",
                targets=sorted(failed),
                retries=len(delays),
                error=next(iter(failed.values())),
            )
            _request_restart(reason)
            # Graceful: uvicorn drains in-flight requests, runs lifespan shutdown,
            # then re-raises SIGTERM so the process exits 143.
            os.kill(os.getpid(), signal.SIGTERM)
            return

        logger.error(
            "MongoDB still unreachable -- will keep checking",
            targets=sorted(failed),
            error=next(iter(failed.values())),
        )
