"""Phase 2 account tables: row-level security, the restricted `app` role, constraints.
Runs against real Postgres (TEST_DATABASE_URL). Queries run as the `app` role, exactly like the
website, because superusers skip row-level security."""
import os
import unittest

URL = os.environ.get("TEST_DATABASE_URL")


@unittest.skipUnless(URL, "TEST_DATABASE_URL not set")
class AccountsTest(unittest.TestCase):
    def setUp(self):
        import psycopg
        from engine import db
        self.errors = psycopg.errors
        self.conn = db.connect(URL)
        self.conn.execute("drop schema public cascade; create schema public;")
        self.conn.execute("""do $$ begin
            if not exists (select from pg_roles where rolname = 'app') then create role app; end if;
            end $$""")
        db.migrate(self.conn)
        for uid in ("A", "B"):
            self.conn.execute("""insert into "user" (id, name, email, "emailVerified")
                                 values (%s, %s, %s, true)""", (uid, uid, f"{uid}@test.dev"))

    def tearDown(self):
        self.conn.close()

    def as_user(self, uid, sql, params=()):
        """One website request: a transaction as `app` with app.user_id set (None = not signed in)."""
        with self.conn.transaction():
            self.conn.execute("set local role app")
            if uid is not None:
                self.conn.execute("select set_config('app.user_id', %s, true)", (uid,))
            cur = self.conn.execute(sql, params)
            return cur.fetchall() if cur.description else cur.rowcount

    def add(self, uid, company="Acme", **kw):
        cols = {"user_id": uid, "company": company, **kw}
        names = ", ".join(cols)
        marks = ", ".join(["%s"] * len(cols))
        return self.as_user(uid, f"insert into applications ({names}) values ({marks}) returning id",
                            tuple(cols.values()))[0][0]

    def test_each_user_sees_only_their_rows(self):
        self.add("A", "Shopify")
        b_id = self.add("B", "Stripe")
        self.assertEqual(self.as_user("A", "select company from applications"), [("Shopify",)])
        self.assertEqual(self.as_user("B", "select company from applications"), [("Stripe",)])
        self.assertEqual(self.as_user("A", "select * from applications where id = %s", (b_id,)), [])

    def test_cannot_change_or_delete_someone_elses_rows(self):
        b_id = self.add("B", "Stripe")
        self.assertEqual(self.as_user("A", "update applications set status = 'Offer' where id = %s", (b_id,)), 0)
        self.assertEqual(self.as_user("A", "delete from applications where id = %s", (b_id,)), 0)
        self.assertEqual(self.as_user("B", "select status from applications"), [("Applied",)])

    def test_cannot_write_a_row_for_someone_else(self):
        with self.assertRaises(self.errors.InsufficientPrivilege):
            self.as_user("A", "insert into applications (user_id, company) values ('B', 'Evil')")
        a_id = self.add("A")
        with self.assertRaises(self.errors.InsufficientPrivilege):
            self.as_user("A", "update applications set user_id = 'B' where id = %s", (a_id,))
        with self.assertRaises(self.errors.InsufficientPrivilege):
            self.as_user("A", "insert into user_settings (user_id) values ('B')")

    def test_not_signed_in_sees_nothing(self):
        self.add("A")
        self.as_user("A", "insert into user_settings (user_id, tracks) values ('A', '{swe}')")
        self.assertEqual(self.as_user(None, "select * from applications"), [])
        self.assertEqual(self.as_user(None, "select * from user_settings"), [])

    def test_setting_does_not_leak_between_transactions(self):
        self.add("A")
        self.assertEqual(len(self.as_user("A", "select * from applications")), 1)
        self.assertEqual(self.as_user(None, "select * from applications"), [])

    def test_app_role_cannot_touch_engine_tables(self):
        for table in ("seen", "seeded_sources", "runs", "detections", "shadow_reports", "schema_migrations"):
            with self.assertRaises(self.errors.InsufficientPrivilege, msg=table):
                self.as_user("A", f"select * from {table} limit 1")

    def test_app_role_cannot_change_the_schema(self):
        with self.assertRaises(self.errors.InsufficientPrivilege):
            self.as_user("A", "alter table applications disable row level security")
        with self.assertRaises(self.errors.InsufficientPrivilege):
            self.as_user("A", "create table sneaky (x int)")

    def test_delete_account_removes_everything(self):
        self.add("A")
        self.as_user("A", "insert into user_settings (user_id) values ('A')")
        self.conn.execute("""insert into session (id, "expiresAt", token, "updatedAt", "userId")
                             values ('s1', now() + interval '1 day', 't1', now(), 'A')""")
        self.add("B")
        self.as_user("A", """delete from "user" where id = 'A'""")
        for table, col in (("applications", "user_id"), ("user_settings", "user_id"), ("session", '"userId"')):
            n = self.conn.execute(f"select count(*) from {table} where {col} = 'A'").fetchone()[0]
            self.assertEqual(n, 0, table)
        self.assertEqual(self.conn.execute("select count(*) from applications").fetchone()[0], 1)

    def test_one_live_application_per_link(self):
        a_id = self.add("A", url_key="x.com/1")
        with self.assertRaises(self.errors.UniqueViolation):
            self.add("A", url_key="x.com/1")
        self.add("B", url_key="x.com/1")  # other users are unaffected
        self.as_user("A", "update applications set archived_at = now() where id = %s", (a_id,))
        self.add("A", url_key="x.com/1")  # archived (undone) rows don't block re-applying

    def test_constraints(self):
        with self.assertRaises(self.errors.CheckViolation):
            self.add("A", link="javascript:alert(1)")
        with self.assertRaises(self.errors.CheckViolation):
            self.add("A", status="Hired")
        with self.assertRaises(self.errors.CheckViolation):
            self.add("A", company="")
        with self.assertRaises(self.errors.CheckViolation):
            self.as_user("A", """update "user" set role = 'admin' where id = 'A'""")
        self.add("A", link="https://jobs.example.com/1")

    def test_updated_at_moves_on_edit(self):
        a_id = self.add("A")
        before = self.as_user("A", "select updated_at from applications")[0][0]
        self.as_user("A", "update applications set notes = 'phone screen fri' where id = %s", (a_id,))
        after = self.as_user("A", "select updated_at from applications")[0][0]
        self.assertGreater(after, before)

    def test_engine_still_sees_all_rows(self):
        self.add("A")
        self.add("B")
        self.assertEqual(self.conn.execute("select count(*) from applications").fetchone()[0], 2)

    def test_app_role_that_can_bypass_rls_gets_nothing(self):
        from engine import db
        self.add("A")
        self.conn.execute("alter role app bypassrls")
        try:
            db.migrate(self.conn)
            for table in ("applications", '"user"', "session"):
                with self.assertRaises((self.errors.InsufficientPrivilege, self.errors.UndefinedTable), msg=table):
                    self.as_user("A", f"select * from {table}")
        finally:
            self.conn.execute("alter role app nobypassrls")
        db.migrate(self.conn)
        self.assertEqual(len(self.as_user("A", "select * from applications")), 1)

    def test_cleanup_removes_only_expired_and_long_removed_rows(self):
        from scripts import cleanup
        keep = self.add("A", "Keep")
        undo = self.add("A", "RecentlyRemoved")
        old = self.add("B", "LongRemoved")
        self.conn.execute("update applications set archived_at = now() - interval '2 days' where id = %s", (undo,))
        self.conn.execute("update applications set archived_at = now() - interval '31 days' where id = %s", (old,))
        self.conn.execute("""insert into session (id, "expiresAt", token, "updatedAt", "userId") values
            ('live', now() + interval '1 day', 'tl', now(), 'A'), ('dead', now() - interval '1 hour', 'td', now(), 'A')""")
        self.conn.execute("""insert into verification (id, identifier, value, "expiresAt") values
            ('v1', 'x', 'y', now() - interval '2 days'), ('v2', 'x', 'y', now() + interval '5 minutes')""")
        self.conn.execute("""insert into "rateLimit" (id, key, count, "lastRequest") values
            ('r1', 'r1', 1, 0), ('r2', 'r2', 1, (extract(epoch from now()) * 1000)::bigint)""")
        counts = cleanup.cleanup(self.conn)
        self.assertEqual(counts, {"applications": 1, "verification": 1, "session": 1, "rateLimit": 1})
        left = {r[0] for r in self.conn.execute("select id from applications")}
        self.assertEqual(left, {keep, undo})
        self.assertEqual([r[0] for r in self.conn.execute("select id from session")], ["live"])

    def test_grants_are_reapplied_and_idempotent(self):
        from engine import db
        db.migrate(self.conn)
        db.migrate(self.conn)
        self.add("A")


if __name__ == "__main__":
    unittest.main()
