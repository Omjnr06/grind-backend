"""Usage totals (0005): `app` can call grind_usage_stats() and gets counts across everyone, but still
can't read anyone else's applications. Archived rows and (for the *_not_owner figures) the owner are left out.
Runs against real Postgres (TEST_DATABASE_URL), as the `app` role like the website."""
import json
import os
import unittest

URL = os.environ.get("TEST_DATABASE_URL")


@unittest.skipUnless(URL, "TEST_DATABASE_URL not set")
class UsageStatsTest(unittest.TestCase):
    def setUp(self):
        from engine import db
        self.conn = db.connect(URL)
        self.conn.execute("drop schema public cascade; create schema public;")
        self.conn.execute("""do $$ begin
            if not exists (select from pg_roles where rolname = 'app') then create role app; end if;
            end $$""")
        db.migrate(self.conn)
        for uid, role in (("O", "owner"), ("A", "user"), ("B", "user")):
            self.conn.execute("""insert into "user" (id, name, email, "emailVerified", "role")
                                 values (%s, %s, %s, true, %s)""", (uid, uid, f"{uid}@test.dev", role))

    def tearDown(self):
        self.conn.close()

    def as_app(self, sql, params=(), uid=None):
        with self.conn.transaction():
            self.conn.execute("set local role app")
            if uid:
                self.conn.execute("select set_config('app.user_id', %s, true)", (uid,))
            return self.conn.execute(sql, params).fetchall()

    def add(self, uid, company, status="Applied", archived=False):
        self.conn.execute("""insert into applications (user_id, company, status, archived_at)
                             values (%s, %s, %s, case when %s then now() end)""", (uid, company, status, archived))

    def stats(self):
        row = self.as_app("select grind_usage_stats()")[0][0]
        return row if isinstance(row, dict) else json.loads(row)

    def test_counts_everyone_without_exposing_rows(self):
        self.add("O", "Mine 1")
        self.add("O", "Mine 2", "Offer")
        self.add("A", "Acme", "Interviewing")
        self.add("A", "ACME")  # same company, different case: counted once
        self.add("B", "Globex", "Offer")
        self.add("B", "Gone", archived=True)
        s = self.stats()
        self.assertEqual(s["accounts"], 3)
        self.assertEqual(s["accounts_not_owner"], 2)
        self.assertEqual(s["applications"], 5)
        self.assertEqual(s["applications_not_owner"], 3)
        self.assertEqual(s["people_with_applications"], 2)
        self.assertEqual(s["companies"], 4)  # mine 1, mine 2, acme, globex
        self.assertEqual(s["interviews"], 3)
        self.assertEqual(s["interviews_not_owner"], 2)
        self.assertEqual(s["offers"], 2)
        self.assertEqual(s["offers_not_owner"], 1)
        self.assertEqual(s["by_status"], {"Applied": 1, "Interviewing": 1, "Offer": 1})
        self.assertEqual(len(s["weekly"]), 12)
        self.assertEqual(s["weekly"][-1]["applications"], 3)
        self.assertEqual(s["weekly"][-1]["signups"], 2)
        # ...while app, as A, still sees only A's rows.
        self.assertEqual(self.as_app("select count(*) from applications", uid="A")[0][0], 2)

    def test_nobody_else_can_call_it(self):
        import psycopg
        self.conn.execute("""do $$ begin
            if not exists (select from pg_roles where rolname = 'stranger') then create role stranger; end if;
            end $$""")
        self.conn.execute("grant usage on schema public to stranger")  # can see the function, not run it
        with self.assertRaises(psycopg.errors.InsufficientPrivilege):
            with self.conn.transaction():
                self.conn.execute("set local role stranger")
                self.conn.execute("select grind_usage_stats()")


if __name__ == "__main__":
    unittest.main()
