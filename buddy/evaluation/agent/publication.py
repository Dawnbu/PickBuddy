from buddy.evaluation.agent.scoring import CASES, report

SUITE = "shopping-v2"


def reports(row):

    result = {
        key: report(row.results.get(key, {}), len(row.plan["cases"]))
        for key in row.plan["keys"]
    }
    if row.plan.get("interrupted"):
        for summary in result.values():
            summary["cost_per_task"] = None
    return result


def publishable(row, current, target):

    return (
        row.state == "done"
        and row.plan["live"]
        and row.plan["suite"] == SUITE
        and row.plan["keys"] == [current, target]
        and row.plan["cases"] == list(CASES)
        and all(
            len(row.results.get(key, {}).get(code, []))
            == (3 if code == "decision" else 2)
            for key in (current, target)
            for code in CASES
        )
        and reports(row)[target]["success_rate"] == 1
    )
