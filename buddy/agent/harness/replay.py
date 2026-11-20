"""Read-only replay of recorded admission and circuit decisions. No DB or provider."""

import argparse
import json
from pathlib import Path

from buddy.agent.harness.guard import admission, should_open


def replay(package):
    if package["format"] != "pickbuddy.trace.v1":
        raise ValueError("不支持的追踪包版本")
    events = package["events"]
    if not events or [e["seq"] for e in events] != list(range(1, package["seq"] + 1)):
        raise ValueError("事件不完整或顺序错误")
    checks = []
    for event in events:
        gate = event.get("gate")
        if not gate:
            continue
        decision = event["admission"]
        expected = {}
        if event["kind"] == "tool_start" or decision.startswith("TOOL_"):
            expected["admission"] = admission(gate)
        if "streak" in event and not event.get("stale_generation"):
            opened = should_open(
                decision == "probe", event["streak"], gate["policy"]["threshold"]
            )
            expected["circuit_after"] = "open" if opened else "closed"
        if expected:
            checks.append(
                {
                    "seq": event["seq"],
                    "expected": expected,
                    "match": all(event.get(k) == v for k, v in expected.items()),
                }
            )
    return checks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    args = parser.parse_args()
    try:
        packet = json.loads(args.trace.read_text(encoding="utf8"))
        checks = replay(packet)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        parser.error(f"无法回放，请核对诊断包完整性 ({type(exc).__name__})")
    for e in packet["events"]:
        print(
            f"#{e['seq']} {e['task']} {e['kind']}",
            e.get("operation_id", ""),
            e.get("tool", ""),
            e.get("code", ""),
            e.get("circuit_after", ""),
        )
    inconsistent = [c["seq"] for c in checks if not c["match"]]
    print(
        f"复算 {len(checks)} 项，差异事件 {inconsistent}"
        if checks
        else "未记录工具治理快照，仅回放事件"
    )
    if inconsistent:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
