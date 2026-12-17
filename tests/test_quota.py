from collections import Counter
from pathlib import Path
import asyncio
import json
import unittest
from uuid import uuid4

import asyncpg

from service import ledger
from service.main import app
from tests.host import call, running, parallel


class QuotaChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.host = running()
        cls.root = cls.host.__enter__()
        cls.addClassCleanup(cls.host.__exit__, None, None, None)

    def setUp(self):
        code, f = call(self.root, "demo/fixtures", body={})
        self.assertEqual(code, 201)
        self.token, self.station = f["token"], f["station_id"]
        self.people, self.inputs = f["candidates"], f["input_count"]

    def book(self, item):
        return call(self.root, "bookings", self.token, item)

    def request(self, i):
        return {"station_id": self.station, "candidate_id": self.people[i]["id"],
                "request_id": str(uuid4())}

    def check_ledger(self, active, cancelled=0):
        code, result = call(self.root, "demo/ledger", self.token)
        self.assertEqual(code, 200)
        self.assertEqual(result, dict(open_quota=5-active, booked=active, cancelled=cancelled,
                                      created_events=active+cancelled, cancelled_events=cancelled))

    def test_input_dedup(self):
        self.assertEqual(100, self.inputs)
        self.assertEqual(80, len({x["id"] for x in self.people}))
        self.assertEqual(Counter(p["desk"] for p in self.people), {1: 40, 2: 40})
        self.assertTrue(all(set(p) == {"id", "desk"} for p in self.people))
        self.check_ledger(0)

    def test_50_requests_last_5(self):
        requests = [self.request(i) for i in range(50)]
        self.assertEqual(len({req["candidate_id"] for req in requests}), 50)
        results = parallel(requests, self.book)
        wins = [res["booking"] for code, res in results if code == 200 and not res["replay"]]
        losses = [res for code, res in results if code == 409 and res["code"] == "FULL"]
        self.assertEqual([len(wins), len(losses)], [5, 45])
        self.assertEqual(len({w["candidate_id"] for w in wins}), 5)
        self.assertEqual(len({w["id"] for w in wins}), 5)
        self.check_ledger(5)
        print("50 simultaneous clients / 5 booked / 45 FULL / 0 remaining / 5 creation events")

    def test_parallel_replays_and_key_collision(self):
        item = self.request(0)
        results = parallel([item] * 12, self.book)
        self.assertTrue(all(code == 200 for code, _ in results))
        self.assertEqual(sum(not r["replay"] for _, r in results), 1)
        self.assertEqual(len({r["booking"]["id"] for _, r in results}), 1)
        code, err = self.book(dict(self.request(1), request_id=item["request_id"]))
        self.assertEqual((code, err["code"]), (409, "KEY_REUSED"))
        code, err = self.book(self.request(0))
        self.assertEqual((code, err["code"]), (409, "ALREADY_BOOKED"))
        self.check_ledger(1)

    def test_cancel_only_releases_one_seat(self):
        requests = [self.request(i) for i in range(5)]
        wins = [self.book(req)[1]["booking"] for req in requests]
        self.check_ledger(5)
        path = f"bookings/{wins[0]['id']}/cancel"
        results = parallel(range(8), lambda _: call(self.root, path, self.token, {}))
        self.assertEqual(Counter((code, r["replay"]) for code, r in results),
                         {(200, False): 1, (200, True): 7})
        self.check_ledger(4, 1)
        code, stale = self.book(requests[0])
        self.assertEqual((code, stale["replay"], stale["booking"]["status"]), (200, True, "cancelled"))
        next_run = parallel([self.request(i) for i in range(6, 16)], self.book)
        self.assertEqual(Counter(code for code, _ in next_run), {200: 1, 409: 9})
        self.check_ledger(5, 1)

    def test_station_scope_and_error_contract(self):
        item = self.request(1)
        code, err = call(self.root, "bookings", body=item)
        self.assertEqual((code, err["code"]), (401, "AUTH"))
        self.assertEqual(set(err), {"code", "message"})
        other = call(self.root, "demo/fixtures", body={})[1]
        self.assertEqual(call(self.root, "bookings", other["token"], item)[0], 403)
        self.assertEqual(self.book(dict(item, candidate_id=other["candidates"][0]["id"]))[0], 404)
        self.assertEqual(self.book(dict(item, extra_value="unused"))[0], 422)
        self.check_ledger(0)

    def test_event_write_failure_rolls_back_booking_and_quota(self):
        async def probe():
            # Separate schema in a transaction. Revert even a successful test.
            con = await asyncpg.connect()
            name = "probe_" + uuid4().hex
            try:
                tx = con.transaction()
                await tx.start()
                await con.execute(f'CREATE SCHEMA "{name}"')
                await con.execute(f'SET LOCAL search_path TO "{name}"')
                sql = Path(__file__).parents[1] / "service" / "quota.sql"
                await con.execute(sql.read_text(encoding="utf-8"))
                station, people = await ledger.seed(con)
                await con.execute("ALTER TABLE outbox ADD CONSTRAINT stop_insert CHECK (false)")
                with self.assertRaises(asyncpg.CheckViolationError):
                    await ledger.reserve(con, station, people[0]["id"], uuid4())
                self.assertEqual((await ledger.summary(con, station))["open_quota"], 5)
                self.assertEqual(await con.fetchval("SELECT count(*) FROM booking"), 0)
                await tx.rollback()
            finally:
                await con.close()
        asyncio.run(probe())

    def test_schema_matches_snapshot(self):
        path = Path(__file__).parents[1] / "docs" / "openapi.json"
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), app.openapi())
