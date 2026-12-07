"""Status history (0004): the trigger records creation and every status change, folds quick undos,
and the website's `app` login can read only its own history and never write it.
Runs against real Postgres (TEST_DATABASE_URL), as the `app` role like the website."""
import os
import unittest

URL = os.environ.get("TEST_DATABASE_URL")


@unittest.skipUnless(URL, "TEST_DATABASE_URL not set")
class StatusHistoryTest(unittest.TestCase):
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
        with self.conn.transaction():
            self.conn.execute("set local role app")
            if uid is not None:
                self.conn.execute("select set_config('app.user_id', %s, true)", (uid,))
            cur = self.conn.execute(sql, params)
            return cur.fetchall() if cur.description else cur.rowcount

    def add(self, uid, company="Acme", status="Applied"):
        return self.as_user(uid, "insert into applications (user_id, company, status) values (%s, %s, %s) returning id",
                            (uid, company, status))[0][0]

    def set_status(self, uid, app_id, status):
        return self.as_user(uid, "update applications set status = %s where id = %s", (status, app_id))

    def history(self, uid, app_id):
        return self.as_user(uid, """select from_status, to_status from application_events
                                    where application_id = %s order by at, id""", (app_id,))

    def age_last_event(self, app_id, minutes=2):
        """Pretend the latest change happened a while ago (as the owner, outside the website)."""
        self.conn.execute("""update application_events set at = at - make_interval(mins => %s)
                             where application_id = %s""", (minutes, app_id))

    def test_creation_is_recorded(self):
        a = self.add("A", status="Interviewing")
        self.assertEqual(self.history("A", a), [(None, "Interviewing")])

    def test_each_status_change_is_recorded_once_and_other_edits_are_not(self):
        a = self.add("A")
        self.age_last_event(a)
        self.set_status("A", a, "Interviewing")
        self.as_user("A", "update applications set notes = 'call went well', role = 'SWE' where id = %s", (a,))
        self.set_status("A", a, "Interviewing")  # same status again: nothing new
        self.age_last_event(a)
        self.set_status("A", a, "Interviewing")  # ...even long after the last change
        self.assertEqual(self.history("A", a), [(None, "Applied"), ("Applied", "Interviewing")])

    def test_quick_change_and_undo_leaves_no_trace(self):
        a = self.add("A")
        self.age_last_event(a)
        self.set_status("A", a, "Rejected")
        self.set_status("A", a, "Applied")
        self.assertEqual(self.history("A", a), [(None, "Applied")])

    def test_quick_double_change_folds_into_one(self):
        a = self.add("A")
        self.age_last_event(a)
        self.set_status("A", a, "Interviewing")
        self.set_status("A", a, "Offer")
        self.assertEqual(self.history("A", a), [(None, "Applied"), ("Applied", "Offer")])

    def test_changes_a_minute_apart_are_kept_separately(self):
        a = self.add("A")
        self.age_last_event(a)
        self.set_status("A", a, "Interviewing")
        self.age_last_event(a)
        self.set_status("A", a, "Applied")
        self.assertEqual(self.history("A", a), [(None, "Applied"), ("Applied", "Interviewing"), ("Interviewing", "Applied")])

    def test_each_person_sees_only_their_own_history(self):
        a = self.add("A")
        b = self.add("B")
        self.assertEqual(self.as_user("A", "select application_id from application_events"), [(a,)])
        self.assertEqual(self.as_user("B", "select application_id from application_events"), [(b,)])
        self.assertEqual(self.history("A", b), [])
        self.assertEqual(self.as_user(None, "select * from application_events"), [])

    def test_the_website_cannot_write_history(self):
        a = self.add("A")
        for sql in ("insert into application_events (application_id, user_id, to_status) values (%s, 'A', 'Offer')",
                    "update application_events set to_status = 'Offer' where application_id = %s",
                    "delete from application_events where application_id = %s"):
            with self.subTest(sql=sql.split()[0]), self.assertRaises(self.errors.InsufficientPrivilege):
                self.as_user("A", sql, (a,))
        with self.assertRaises(self.errors.InsufficientPrivilege):
            self.as_user("A", "select record_status()")

    def test_someone_elses_change_does_not_write_into_their_history(self):
        b = self.add("B")
        self.assertEqual(self.set_status("A", b, "Offer"), 0)
        self.assertEqual(self.history("B", b), [(None, "Applied")])

    def test_engine_changes_are_recorded_too(self):
        a = self.add("A")
        self.age_last_event(a)
        self.conn.execute("update applications set status = 'Rejected' where id = %s", (a,))
        self.assertEqual(self.history("A", a), [(None, "Applied"), ("Applied", "Rejected")])

    def test_history_goes_with_the_application_and_the_account(self):
        from scripts import cleanup
        a = self.add("A")
        b = self.add("B")
        self.conn.execute("update applications set archived_at = now() - interval '31 days' where id = %s", (a,))
        cleanup.cleanup(self.conn)
        self.assertEqual(self.conn.execute("select count(*) from application_events where application_id = %s", (a,)).fetchone()[0], 0)
        self.conn.execute("""delete from "user" where id = 'B'""")
        self.assertEqual(self.conn.execute("select count(*) from application_events where user_id = 'B'").fetchone()[0], 0)
        self.assertEqual(self.conn.execute("select count(*) from applications where id = %s", (b,)).fetchone()[0], 0)

    def test_migrating_twice_is_safe(self):
        from engine import db
        db.migrate(self.conn)
        a = self.add("A")
        self.assertEqual(self.history("A", a), [(None, "Applied")])


if __name__ == "__main__":
    unittest.main()
