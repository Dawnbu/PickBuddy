"""One admission controller per read-only tool. All state belongs to the runtime loop."""

import asyncio
import inspect
import math
import os
import time
from collections import deque
from dataclasses import asdict, dataclass

import httpx
from sqlalchemy import exc as sql


@dataclass(frozen=True)
class Policy:
    rate: int = 20
    concurrent: int = 4
    threshold: int = 3
    cooldown: int = 30
    timeout: float = 8.0

    @classmethod
    def load(cls):
        values = {}
        for key, default in asdict(cls()).items():
            value = type(default)(os.getenv("TOOL_" + key.upper(), default))
            if value <= 0 or not math.isfinite(value):
                raise ValueError("Invalid TOOL_" + key.upper())
            values[key] = value
        return cls(**values)


def admission(state):
    """Only sanitized counters are needed to reproduce a decision."""
    policy = state["policy"]
    if state["cooldown_ms"] or state["probing"]:
        return "TOOL_CIRCUIT_OPEN"
    if state["active"] >= policy["concurrent"]:
        return "TOOL_BUSY"
    if state["recent"] >= policy["rate"]:
        return "TOOL_RATE_LIMIT"
    return "probe" if state["circuit"] == "half_open" else "allow"


def should_open(probe, failures, threshold):
    return probe or failures >= threshold


class ToolFault(ConnectionError):
    def __init__(self, code, details, retryable=False):
        super().__init__(code)
        self.code = code
        self.details = details
        self.retryable = retryable


class Gate:
    def __init__(self, policy, clock=time.monotonic):
        self.policy = policy
        self.clock = clock
        self.starts = deque()
        self.active = self.failures = self.epoch = 0
        self.open_until = None
        self.probing = False
        self.calls = self.errors = self.blocked = 0

    def snapshot(self, policy=None):
        now = self.clock()
        while self.starts and self.starts[0] + 1 <= now:
            self.starts.popleft()
        wait = max(0, (self.open_until or 0) - now)
        return {
            "policy": asdict(policy or self.policy),
            "active": self.active,
            "recent": len(self.starts),
            "failures": self.failures,
            "probing": self.probing,
            "cooldown_ms": math.ceil(wait * 1000),
            "circuit": "closed"
            if self.open_until is None
            else "open"
            if wait
            else "half_open",
        }

    def health(self, policy=None):
        return dict(
            self.snapshot(policy),
            calls=self.calls,
            errors=self.errors,
            blocked=self.blocked,
        )

    def release(self, task):
        self.active -= 1
        # The caller may already have timed out. Observe late exceptions but never commit them.
        if not task.cancelled():
            task.exception()

    async def execute(self, fn, begin, policy=None):
        policy = policy or self.policy
        state = self.snapshot(policy)
        decision = admission(state)
        info = {"gate": state, "admission": decision}
        if decision.startswith("TOOL_"):
            self.blocked += 1
            raise ToolFault(decision, info)
        # No await until the DB reservation and local admission are both complete.
        begin(info)
        probe = decision == "probe"
        generation = self.epoch
        self.probing = probe
        self.calls += 1
        self.active += 1
        self.starts.append(self.clock())
        native = inspect.iscoroutinefunction(fn)
        job = asyncio.create_task(fn() if native else asyncio.to_thread(fn))
        job.add_done_callback(self.release)
        try:
            async with asyncio.timeout(policy.timeout):
                result = await (job if native else asyncio.shield(job))
        except (ValueError, PermissionError):
            # The runtime feeds invalid arguments back to the model.
            raise
        except Exception as exc:  # noqa: BLE001 - isolate and classify tool implementation faults.
            status = (
                exc.response.status_code
                if isinstance(exc, httpx.HTTPStatusError)
                else None
            )
            info["exception"] = type(exc).__name__
            if status:
                info["upstream_status"] = status
                if status not in (408, 429) and status < 500:
                    raise ToolFault("TOOL_REJECTED", info) from None
            self.errors += 1
            transient = isinstance(
                exc,
                (
                    TimeoutError,
                    ConnectionError,
                    httpx.HTTPError,
                    sql.OperationalError,
                    sql.DisconnectionError,
                    sql.TimeoutError,
                ),
            )
            timed = status == 408 or isinstance(
                exc, (TimeoutError, httpx.TimeoutException, sql.TimeoutError)
            )
            code = (
                "TOOL_TIMEOUT"
                if timed
                else "TOOL_UNAVAILABLE"
                if transient
                else "TOOL_INTERNAL"
            )
            info["stale_generation"] = generation != self.epoch
            if generation == self.epoch:
                self.failures += 1
                if should_open(probe, self.failures, policy.threshold):
                    self.epoch += 1
                    self.open_until = self.clock() + policy.cooldown
            info.update(streak=self.failures, circuit_after=self.snapshot()["circuit"])
            raise ToolFault(
                code,
                info,
                transient and self.open_until is None and generation == self.epoch,
            ) from None
        finally:
            if probe:
                self.probing = False
        if generation == self.epoch:
            self.failures = 0
            self.open_until = None
            if probe:
                self.epoch += 1
        return result, self.snapshot()["circuit"]
