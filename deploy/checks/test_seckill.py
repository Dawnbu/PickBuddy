"""Offline checks using synthetic JTL. No application or database required."""

import io
import unittest

from seckill import metrics, parse


def row(index, rc, body):
    return f'<httpSample lb="claim" sampleNo="{index}" rc="{rc}" ts="1000" t="{index + 1}"><responseData>{body}</responseData></httpSample>'


def read(rows, mode="C", supply=1):
    data = "<testResults>" + "".join(rows) + "</testResults>"
    return parse(io.StringIO(data), mode, [10, 20], supply)


class TestSeckill(unittest.TestCase):
    def test_overlap_and_nearest_rank(self):
        samples = [(1000, ms) for ms in range(100, 0, -1)]
        self.assertEqual(
            metrics(samples), {"qps": 1000, "avg_ms": 50.5, "p95_ms": 95, "p99_ms": 99}
        )

    def test_expected_rejections_count_toward_qps(self):
        for mode, rc, state, code in (
            ("A", 201, "CREATED", "活动不可用或已领取"),
            ("B", 201, "CREATED", "SOLD_OUT"),
            ("C", 202, "HELD", "SOLD_OUT"),
        ):
            success = row(1, rc, '{"claimId":"abc","state":"' + state + '"}')
            sold = row(0, 409, '{"code":"' + code + '"}')
            claims, result = read([success, sold], mode)
            self.assertEqual(claims, {"abc": 20})
            self.assertEqual(result["qps"], 1000)
            self.assertEqual(result["avg_ms"], 1.5)
            with self.assertRaises(ValueError):
                read([success, sold], mode, supply=2)

    def test_reject_invalid_batches(self):
        ok = row(0, 202, '{"claimId":"a","state":"HELD"}')
        sold = row(1, 409, '{"code":"SOLD_OUT"}')
        for batch in (
            [ok],
            [ok, sold.replace('sampleNo="1"', 'sampleNo="0"')],
            [ok, sold.replace("SOLD_OUT", "INACTIVE")],
            [ok, sold.replace("409", "500")],
            [ok.replace("HELD", "CREATED"), sold],
            [ok, row(1, 202, '{"claimId":"a","state":"HELD"}')],
        ):
            with self.subTest(batch=batch), self.assertRaises(ValueError):
                read(batch)
