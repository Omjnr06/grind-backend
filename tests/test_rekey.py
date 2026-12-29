"""scripts/rekey_applications against real Postgres (TEST_DATABASE_URL)."""
import os
import unittest

URL = os.environ.get("TEST_DATABASE_URL")
IBM = "https://careers.ibm.com/en_US/careers/JobDetail?jobId="


@unittest.skipUnless(URL, "TEST_DATABASE_URL not set")
class RekeyTest(unittest.TestCase):
    def setUp(self):
        from engine import db
        from engine.sources import norm_url_v1
        self.conn = db.connect(URL)
        self.conn.execute("drop schema public cascade; create schema public;")
        db.migrate(self.conn)
        self.conn.execute("""insert into "user" (id, name, email, "emailVerified") values ('A', 'A', 'a@test.dev', true)""")
        add = lambda link, archived=False: self.conn.execute(  # noqa: E731
            """insert into applications (user_id, company, link, url_key, status, updated_at, archived_at)
               values ('A', 'IBM', %s, %s, 'Applied', '2026-12-01', %s) returning id""",
            (link, norm_url_v1(link), "2026-12-02" if archived else None)).fetchone()[0]
        self.ibm = add(IBM + "128497")
        self.ibm_old = add(IBM + "128508", archived=True)   # removed earlier: no uniqueness rule
        self.plain = add("https://jobs.lever.co/ramp/abc?lever-source=Simplify")

    def tearDown(self):
        self.conn.close()

    def keys(self):
        return dict(self.conn.execute("select id, url_key from applications").fetchall())

    def test_dry_run_writes_nothing(self):
        from scripts import rekey_applications
        before = self.keys()
        out = rekey_applications.rekey(self.conn, apply=False)
        self.assertEqual(out, {"checked": 3, "changed": 0, "would_change": 2, "skipped": 0})
        self.assertEqual(self.keys(), before)

    def test_apply_rekeys_and_frees_the_second_ibm_role(self):
        from scripts import rekey_applications
        out = rekey_applications.rekey(self.conn, apply=True)
        self.assertEqual(out["changed"], 2)
        keys = self.keys()
        self.assertEqual(keys[self.ibm], "careers.ibm.com/en_us/careers/jobdetail?jobid=128497")
        self.assertEqual(keys[self.plain], "jobs.lever.co/ramp/abc")
        # the second IBM role can now be saved alongside the first
        self.conn.execute("""insert into applications (user_id, company, link, url_key, status)
                             values ('A', 'IBM', %s, %s, 'Applied')""",
                          (IBM + "128508", "careers.ibm.com/en_us/careers/jobdetail?jobid=128508"))
        # not a user edit: updated_at untouched, trigger back on afterwards
        self.assertEqual(str(self.conn.execute("select updated_at::date from applications where id = %s",
                                               (self.ibm,)).fetchone()[0]), "2026-12-01")
        self.conn.execute("update applications set notes = 'x' where id = %s", (self.plain,))
        self.assertNotEqual(str(self.conn.execute("select updated_at::date from applications where id = %s",
                                                  (self.plain,)).fetchone()[0]), "2026-12-01")
        self.assertEqual(rekey_applications.rekey(self.conn, apply=True)["would_change"], 0)  # re-run is a no-op


if __name__ == "__main__":
    unittest.main()
