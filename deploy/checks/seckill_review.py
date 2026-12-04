"""Independently audit the v0.4 JTL files and export one CSV row per formal batch."""

import csv
import json
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def verify(folder, threads, supply, mode):
    meta = read(folder / "run.json")
    n = 10_000
    if not meta["valid"] or (
        meta["workers"],
        meta["supply"],
        meta["mode"],
        meta["requests"],
        meta["verified_claims"],
    ) != (threads, supply, mode, n, supply):
        raise ValueError(f"{folder.name} 未通过业务核验")
    campaign = meta["campaign"]
    data = ET.parse(folder / "claim.jtl").getroot()
    expected = "202" if mode == "C" else "201"
    success = set()
    seen = set()
    counts = Counter()
    elapsed = []
    start, end = float("inf"), 0
    for row in data:
        key = int(row.get("sampleNo"))
        url = row.findtext("java.net.URL")
        if (
            row.get("lb") != "claim"
            or url != f"http://127.0.0.1:18027/api/campaigns/{campaign}/claims"
        ):
            raise ValueError(f"{folder.name} 接口或活动不符")
        seen.add(key)
        code = row.get("rc")
        counts[code] += 1
        body = json.loads(row.findtext("responseData"))
        if code == expected:
            success.add(body["claimId"])
            if body["state"] != ("HELD" if mode == "C" else "CREATED"):
                raise ValueError(f"{folder.name} 状态不符")
        elif code != "409" or body["code"] != (
            "活动不可用或已领取" if mode == "A" else "SOLD_OUT"
        ):
            raise ValueError(f"{folder.name} 出现非预期响应")
        ts, duration = int(row.get("ts")), int(row.get("t"))
        start = min(start, ts)
        end = max(end, ts + duration)
        elapsed.append(duration)
    if (
        seen != set(range(n))
        or len(data) != n
        or len(success) != supply
        or counts[expected] != supply
    ):
        raise ValueError(f"{folder.name} 样本、状态码或受理号不符")
    elapsed.sort()
    values = [n * 1000 / (end - start), sum(elapsed) / n, elapsed[9499], elapsed[9899]]
    if values != [meta["metrics"][k] for k in KEYS]:
        raise ValueError(f"{folder.name} 四项指标复算不一致")
    return campaign, values


KEYS = ("qps", "avg_ms", "p95_ms", "p99_ms")


def review(root):
    summary = read(root / "summary.json")
    cfg = read(root / "config.json")
    ramp = cfg.get("ramp_seconds", 1)
    levels = cfg["threads"]
    if (
        "500-10000" not in summary
        and levels == [10, 50, 100, 200, 500]
        and (root / "500-10000-1-A/run.json").exists()
        and read(root / "500-10000-1-A/run.json").get("failure")
    ):
        print("500 线程首批失败，仅复核四个完整档位")
        levels = levels[:-1]
    rows = []
    campaigns = set()
    for threads in levels:
        for supply in (10000, 1000):
            label = f"{threads}-{supply}"
            group = {m: [] for m in "ABC"}
            for trial, order in enumerate(("ABC", "BCA", "CAB"), 1):
                for mode in order:
                    folder = root / f"{label}-{trial}-{mode}"
                    if read(folder / "run.json").get("ramp_seconds", 1) != ramp:
                        raise ValueError("启动时间不一致")
                    cid, values = verify(folder, threads, supply, mode)
                    if cid in campaigns:
                        raise ValueError("活动复用")
                    campaigns.add(cid)
                    group[mode].append(values)
                    rows.append([threads, supply, trial, mode, cid, ramp, *values])
            for mode, runs in group.items():
                median = {k: sorted(col)[1] for k, col in zip(KEYS, zip(*runs))}
                if median != summary[label][mode]:
                    raise ValueError(f"{label}-{mode} 中位数不符")
    with (root / "verified.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            ["threads", "supply", "trial", "mode", "campaign", "ramp_seconds", *KEYS]
        )
        writer.writerows(rows)
    print(f"{len(rows)} 批均通过原始样本和中位数复核")


if __name__ == "__main__":
    review(Path(sys.argv[1]))
