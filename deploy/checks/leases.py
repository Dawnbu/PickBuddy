"""Check lease ownership and recovery against the two real local job runners."""

from common import key, secret, until
import psycopg
from psycopg.types.json import Jsonb

with psycopg.connect(
    host="127.0.0.1",
    port=55439,
    user="buddy",
    password=secret,
    dbname="pickbuddy",
    autocommit=True,
) as c:
    ids = []
    for seconds in (6, -2):
        row = c.execute(
            "INSERT INTO evaluation(query,expected) VALUES('通勤耳机','耳机') RETURNING id"
        ).fetchone()[0]
        eid = key()
        ids.append(eid)
        c.execute(
            """INSERT INTO inbox(channel,eid,topic,payload,digest,state,lease,due)
            VALUES('background',%s,'job.evaluate',%s,'fixture','running',%s,now()+%s*interval '1 second')""",
            (eid, Jsonb({"id": row}), key(), seconds),
        )

    def state(idx):
        return c.execute(
            "SELECT state FROM inbox WHERE eid=%s", (ids[idx],)
        ).fetchone()[0]

    until(lambda: state(1) == "done", 5)
    assert state(0) == "running"
    until(lambda: state(0) == "done", 10)
    print("PASS expired task recovered, unexpired lease respected")
