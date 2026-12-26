"""PickBuddy v0.4. Only --run starts HTTP tests, against the isolated benchmark stack."""

import argparse
import csv
import hashlib
import json
import statistics
import subprocess
import time
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PLAN = Path(__file__).with_suffix(".jmx")
RUNTIME = ROOT / ".runtime" / "v04"
JMETER = RUNTIME / "tools" / "apache-jmeter-5.6.3"
MODES = {"A": "NORMAL", "B": "LIMITED", "C": "LIMITED"}
THREADS = (10, 50, 100, 200, 500)
SUPPLY = (10000, 1000)
ORDER = ("ABC", "BCA", "CAB")


def save(path, data):
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def metrics(samples):
    """JTL ts = start time, t = elapsed, both in milliseconds."""
    values = sorted(ms for _, ms in samples)
    span = max(ts + ms for ts, ms in samples) - min(ts for ts, _ in samples)
    if span <= 0 or values[0] < 0:
        raise ValueError("计时无效")
    n = len(values)
    return {
        "qps": n * 1000 / span,
        "avg_ms": statistics.mean(values),
        "p95_ms": values[(95 * n - 1) // 100],
        "p99_ms": values[(99 * n - 1) // 100],
    }


def parse(path, mode, accounts, supply):
    rows = ET.parse(path).getroot()
    if len(rows) != len(accounts):
        raise ValueError("请求数不匹配")
    seen = set()
    accepted = {}
    samples = []
    for row in rows:
        i = int(row.attrib["sampleNo"])
        if i in seen or not 0 <= i < len(accounts) or row.get("lb") != "claim":
            raise ValueError("样本序号重复、越界或混入其他接口")
        seen.add(i)
        rc = row.get("rc")
        expected = "201" if mode != "C" else "202"
        if rc not in (expected, "409"):
            raise ValueError(f"样本 {i} 返回异常 HTTP {rc}")
        body = json.loads(row.findtext("responseData") or "{}")
        if rc == expected:
            claim = body["claimId"]
            if (
                not claim
                or claim in accepted
                or body.get("state") != ("CREATED" if mode != "C" else "HELD")
            ):
                raise ValueError(f"样本 {i} 受理号或状态异常")
            accepted[claim] = accounts[i]
        elif supply >= len(accounts) or body.get("code") != (
            "活动不可用或已领取" if mode == "A" else "SOLD_OUT"
        ):
            raise ValueError(f"样本 {i} 非预期拒绝")
        samples.append((int(row.attrib["ts"]), int(row.attrib["t"])))
    if len(accepted) != supply:
        raise ValueError("单次独立抢券结果与库存不符")
    return accepted, metrics(samples)


def check_database(cid, mode, expected):
    import redis
    from common import secret, sql

    if mode != "A":
        epoch = sql("SELECT epoch FROM campaign WHERE id=%s", cid)[0][0]
        namespace = f"sale:{{{cid}:{epoch}}}:"
        client = redis.Redis(
            host="127.0.0.1",
            port=46384,
            password=secret,
            decode_responses=True,
            socket_timeout=5,
        )
    deadline = time.monotonic() + 600
    while time.monotonic() < deadline:
        # Limit polling to the post-request phase. Never stop a campaign on a 202 alone.
        if sql("SELECT remaining FROM campaign WHERE id=%s", cid)[0][0] == 0:
            if mode == "A" or (
                client.hlen(namespace + "holds") == len(expected)
                and set(client.hvals(namespace + "holds")) == {"CREATED"}
            ):
                break
        time.sleep(1)
    else:
        raise TimeoutError(
            f"活动 {cid} 未完成，检查 Stream、Outbox、RabbitMQ 和异常记录"
        )
    if not sql(
        "SELECT 1 FROM campaign WHERE id=%s AND kind=%s AND state='ACTIVE' AND remaining=0 AND total=%s AND starts<=NOW(3) AND ends>NOW(3)",
        cid,
        MODES[mode],
        len(expected),
    ):
        raise ValueError("活动状态或库存异常")
    for table in ("coupon", "claim_order", "claim_intent"):
        actual = dict(sql(f"SELECT id,uid FROM {table} WHERE campaign_id=%s", cid))
        if actual != expected:
            raise ValueError(f"{table} 的受理号或领券人不一致")
    if sql(
        "SELECT id FROM claim_intent WHERE campaign_id=%s AND (state<>'CREATED' OR result_id IS NULL OR result_id<>id)",
        cid,
    ):
        raise ValueError("受理单终态异常")
    if mode != "A" and (
        client.get(namespace + "stock") != "0"
        or client.xlen(namespace + "stream") != (len(expected) if mode == "C" else 0)
        or set(client.hkeys(namespace + "holds")) != set(expected)
        or client.hgetall(namespace + "owners")
        != {str(uid): claim for claim, uid in expected.items()}
    ):
        raise ValueError("Redis 库存或预扣记录异常")


def sample(folder, mode, count, workers, supply, admin, ramp=1):
    from common import key, sample_sessions, sql, until

    folder.mkdir()
    users = sample_sessions(count)
    ids = [uid for uid, _ in users]
    if len(set(ids)) != count:
        raise ValueError("账号不唯一")
    last_notice = sql("SELECT COALESCE(MAX(id),0) FROM notice")[0][0]
    cid = admin.post(
        "/api/admin/campaigns",
        title="v0.4 接口对照 " + key()[:10],
        kind=MODES[mode],
        threshold=100,
        discount=1,
        total=supply,
        days=1,
    )["id"]
    meta = {
        "campaign": cid,
        "mode": mode,
        "workers": workers,
        "ramp_seconds": ramp,
        "requests": count,
        "supply": supply,
        "valid": False,
    }
    save(folder / "run.json", meta)
    data = folder / "users.csv"
    active = False
    try:
        until(
            lambda: sql(
                "SELECT 1 FROM campaign WHERE id=%s AND state='ACTIVE' AND starts<=NOW(3) AND ends>NOW(3)",
                cid,
            )
        )
        active = True
        with data.open("x", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            for i, (_, token) in enumerate(users):
                writer.writerow((i, token, key()))
        result = folder / "claim.jtl"
        # Invoke Java directly so that paths containing spaces never pass through cmd.exe.
        subprocess.run(
            [
                "java",
                "-Xms512m",
                "-Xmx1g",
                "-Dfile.encoding=UTF-8",
                "-jar",
                str(JMETER / "bin" / "ApacheJMeter.jar"),
                "-n",
                "-t",
                str(PLAN),
                "-l",
                str(result),
                "-j",
                str(folder / "jmeter.log"),
                f"-JusersFile={data.as_posix()}",
                f"-Jcid={cid}",
                f"-Jmode={mode}",
                f"-Jworkers={workers}",
                f"-Jramp={ramp}",
                f"-Jiterations={count // workers}",
                "-Jhttpclient4.retrycount=0",
                "-Jjmeterengine.nongui.port=0",
                "-Jjmeter.exit.check.pause=0",
                "-Jsample_variables=sampleNo",
                "-Jsampleresult.timestamp.start=true",
                "-Jsampleresult.default.encoding=UTF-8",
                "-Jjmeter.save.saveservice.output_format=xml",
                "-Jjmeter.save.saveservice.response_data=true",
                "-Jjmeter.save.saveservice.samplerData=false",
                "-Jjmeter.save.saveservice.requestHeaders=false",
            ],
            cwd=folder,
            timeout=270,
            stdout=subprocess.DEVNULL,
            check=True,
        )
        accepted, figures = parse(result, mode, ids, supply)
        check_database(cid, mode, accepted)
        until(
            lambda: (
                sql("SELECT COUNT(*) FROM notice WHERE id>%s", last_notice)[0][0]
                == supply
            ),
            timeout=180,
        )
        meta["verified_claims"] = len(accepted)
    except Exception as exc:
        meta["failure"] = type(exc).__name__
        save(folder / "run.json", meta)
        raise
    finally:
        data.unlink(missing_ok=True)
        if active:
            admin.post(f"/api/admin/campaigns/{cid}/stop")
            until(
                lambda: sql("SELECT 1 FROM campaign WHERE id=%s AND state='ENDED'", cid)
            )
    until(
        lambda: (
            not sql(
                "SELECT 1 FROM outbox WHERE state IN ('READY','SENDING','DEAD') LIMIT 1"
            )
        ),
        timeout=60,
    )
    meta.update(valid=True, metrics=figures)
    save(folder / "run.json", meta)
    print(folder.name, figures, flush=True)
    return figures


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--run",
        action="store_true",
        help="Use the isolated seckill stack on 127.0.0.1:18027",
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--supplement-500",
        action="store_true",
        help="Separate 500-thread experiment with a 5 second ramp",
    )
    group.add_argument(
        "--smoke",
        action="store_true",
        help="Check success and sold-out in all three groups",
    )
    args = parser.parse_args()
    levels = (500,) if args.supplement_500 else THREADS
    ramp = 5 if args.supplement_500 else 1
    if not args.run:
        print(
            "仅预览，不连接服务。",
            "A/B/C 各 100 人抢 30 张"
            if args.smoke
            else f"A/B/C，{levels} 线程，{ramp} 秒启动，库存 10000、1000，各三轮，共 {len(levels) * 18} 批。",
        )
        return
    if not (JMETER / "bin" / "ApacheJMeter.jar").is_file():
        raise SystemExit(f"缺少 JMeter 5.6.3，请解压至 {JMETER}")
    import os

    import common
    from argon2 import PasswordHasher

    common.base = "http://127.0.0.1:18027"
    common.mysql_port = 43304
    common.until(
        lambda: common.sql(
            "SELECT 1 FROM flyway_schema_history WHERE version='5' AND success=1"
        )
    )
    if not common.sql("SELECT 1 FROM account LIMIT 1"):
        common.sql(
            "INSERT INTO account(username,nickname,password_hash,kind,sample) VALUES(%s,'压测运营',%s,'ADMIN',1)",
            os.environ["PB_TEST_ADMIN"],
            PasswordHasher(time_cost=2, memory_cost=16384, parallelism=1).hash(
                os.environ["PB_TEST_ADMIN_PASSWORD"]
            ),
        )
    admin = common.Client("PB_TEST_ADMIN")
    if common.sql("SELECT 1 FROM campaign WHERE state <> 'ENDED' LIMIT 1"):
        raise RuntimeError("隔离库存在未结束活动，先核对前一次运行")
    root = RUNTIME / "seckill" / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    root.mkdir(parents=True)
    print(root, flush=True)
    target = RUNTIME / "bench-server" / "target"
    files = [
        PLAN,
        Path(__file__),
        Path(common.__file__),
        PLAN.with_suffix(".yaml"),
        target / "pickbuddy-server-0.4.0.jar",
        target / "test-classes/cn/pickbuddy/SynchronousReservation.class",
    ]
    save(
        root / "config.json",
        {
            "args": vars(args),
            "threads": levels,
            "ramp_seconds": ramp,
            "supply": SUPPLY,
            "order": ORDER,
            "accounts": 10000,
            "sha256": {
                p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in files
            },
        },
    )
    if args.smoke:
        for mode in MODES:
            sample(root / mode, mode, 100, 5, 30, admin)
        return
    for mode in MODES:
        sample(root / ("warmup-" + mode), mode, 100, 20, 100, admin)
    summary = {}
    for workers in levels:
        for supply in SUPPLY:
            results = {mode: [] for mode in MODES}
            for trial, order in enumerate(ORDER, 1):
                for mode in order:
                    label = f"{workers}-{supply}-{trial}-{mode}"
                    results[mode].append(
                        sample(root / label, mode, 10000, workers, supply, admin, ramp)
                    )
            summary[f"{workers}-{supply}"] = {
                mode: {k: statistics.median(row[k] for row in runs) for k in runs[0]}
                for mode, runs in results.items()
            }
            save(root / "summary.json", summary)


if __name__ == "__main__":
    main()
