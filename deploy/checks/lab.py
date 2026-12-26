"""End-to-end lab checks. Simulated agents and lexical retrieval only."""

from common import Client, until

a = Client("PB_TEST_ADMIN")
cfg = "/api/admin/agent-configs"
trials = "/api/admin/agent-trials"
rag = "/api/admin/rag"
Client("PB_TEST_CUSTOMER").get(cfg, expect=403)
c = a.get(cfg)
initial = c["active"]
draft = next(x["settings"] for x in c["configs"] if x["id"] == initial)
draft["name"] = "隔离模拟验收"
candidate = a.post(cfg, **draft)["id"]
params = dict(baseline=initial, candidate=candidate, sample="audio")
a.post(trials, **params, live=True, expect=422 if c["providers"]["default"] else 409)
assert not a.post(trials + "/estimate", **params)["max_calls"]
job = a.post(trials, **params)["id"]


def result():
    run = a.get(trials + "/" + job)
    return run if run["state"] in ("done", "paused") else None


run = until(result, 120)
print("trial", run["state"], run["error"])
assert run["state"] == "done" and len(run["reports"]) == 2
assert all(
    r["total"] == 1 and r["tool_f1"] is not None for r in run["reports"].values()
)
a.post(
    cfg + "/" + candidate + "/publish",
    trial=job,
    reason="模拟报告不能发布",
    version=c["version"],
    expect=409,
)
assert a.get(cfg)["active"] == initial
print("PASS baseline, candidate, task metrics and release gate")
dataset = a.post(rag + "/datasets")["id"]
test = dict(dataset=dataset, algorithm=0, mode="retrieval", sample_by_kind=True)
plan = a.post(rag + "/estimates", **test)
job = a.post(rag + "/experiments", **test)["id"]


def rag_result():
    report = a.get(rag + "/experiments/" + job)
    return report if report.get("state") in ("done", "paused", "failed") else None


report = until(rag_result, 60)
print("RAG", report["state"])
assert report["state"] == "done"
