"""Notion -> applications import. Fake Notion pages, real Postgres (TEST_DATABASE_URL)."""
import io
import os
import unittest
from contextlib import redirect_stdout

URL = os.environ.get("TEST_DATABASE_URL")

SECRET_WORDS = ("Shopify", "Stripe", "Ramp", "Toronto", "Backend Intern", "shopify.com", "LinkedIn")


def page(pid, company="Shopify", status="Applied", link="https://www.shopify.com/careers/1",
         date="2026-10-01", role="Backend Intern", location="Toronto", source="LinkedIn", **extra):
    def rt(v, kind="rich_text"):
        return {"type": kind, kind: [{"plain_text": v}] if v else []}
    props = {
        "Company": rt(company, "title"),
        "Role": rt(role), "Location": rt(location), "Source": rt(source),
        "Link": {"type": "url", "url": link},
        "Status": {"type": "select", "select": {"name": status} if status else None},
        "Date Applied": {"type": "date", "date": {"start": date} if date else None},
    }
    return {"id": pid, "created_time": "2026-09-15T12:00:00.000Z", "properties": props, **extra}


class FakeNotion:
    """Serves pages two at a time, like Notion's cursor paging."""
    def __init__(self, pages):
        self.pages, self.calls = pages, []

    def __call__(self, path, body):
        self.calls.append((path, body))
        start = int(body.get("start_cursor") or 0)
        chunk = self.pages[start:start + 2]
        more = start + 2 < len(self.pages)
        return {"results": chunk, "has_more": more, "next_cursor": str(start + 2) if more else None}


@unittest.skipUnless(URL, "TEST_DATABASE_URL not set")
class ImportNotionTest(unittest.TestCase):
    def setUp(self):
        from engine import db
        self.conn = db.connect(URL)
        self.conn.execute("drop schema public cascade; create schema public;")
        db.migrate(self.conn)
        for uid, role in (("OWNER", "owner"), ("FRIEND", "user")):
            self.conn.execute("""insert into "user" (id, name, email, "emailVerified", role)
                                 values (%s, %s, %s, true, %s)""", (uid, uid, f"{uid}@test.dev", role))

    def tearDown(self):
        self.conn.close()

    def go(self, pages, write=True, status_map=None):
        from scripts import import_notion
        out = io.StringIO()
        with redirect_stdout(out):
            fetched = import_notion.read_pages(FakeNotion(pages), "db")
            result = import_notion.run(self.conn, fetched, status_map or {}, write)
        self.log = out.getvalue()
        for word in SECRET_WORDS:
            self.assertNotIn(word, self.log, "logs are public: no application details")
        return result

    def rows(self, archived=False):
        return self.conn.execute(
            f"""select notion_page_id, user_id, company, status, to_char(date_applied, 'YYYY-MM-DD'), url_key
                from applications where archived_at is {'not ' if archived else ''}null order by notion_page_id""").fetchall()

    def test_imports_every_page_across_notion_paging_into_the_owner_only(self):
        pages = [page(f"p{i}", link=f"https://shopify.com/j/{i}", status=s)
                 for i, s in enumerate(["Applied", "Interviewing", "Offer", "Rejected", "Interview and Rejected"])]
        r = self.go(pages)
        self.assertEqual(r["counts"]["added"], 5)
        self.assertTrue(r["match"])
        self.assertEqual({row[1] for row in self.rows()}, {"OWNER"})
        self.assertEqual(self.rows()[0][5], "shopify.com/j/0")

    def test_dry_run_writes_nothing_but_previews_accurately(self):
        r = self.go([page("p1"), page("p2", link="https://x.com/2")], write=False)
        self.assertEqual(r["counts"]["added"], 2)
        self.assertEqual(r["got"], {"Applied": 2})
        self.assertIn("DRY RUN", self.log)
        self.assertEqual(self.rows(), [])

    def test_rerun_adds_new_updates_changed_removes_deleted_and_never_duplicates(self):
        self.go([page("p1"), page("p2", link="https://x.com/2"), page("p3", link="https://x.com/3")])
        r = self.go([page("p1"), page("p2", link="https://x.com/2", status="Interviewing"),
                     page("p4", link="https://x.com/4")])
        self.assertEqual(r["counts"], {"added": 1, "updated": 1, "unchanged": 1, "removed": 1, "already_on_site": 0})
        self.assertEqual([(x[0], x[3]) for x in self.rows()], [("p1", "Applied"), ("p2", "Interviewing"), ("p4", "Applied")])
        self.assertEqual([x[0] for x in self.rows(archived=True)], ["p3"])
        again = self.go([page("p1"), page("p2", link="https://x.com/2", status="Interviewing"),
                         page("p4", link="https://x.com/4")])
        self.assertEqual(again["counts"]["unchanged"], 3)
        back = self.go([page("p1"), page("p2", link="https://x.com/2", status="Interviewing"),
                        page("p3", link="https://x.com/3"), page("p4", link="https://x.com/4")])
        self.assertEqual(back["counts"]["updated"], 1, "a page restored in Notion comes back")
        self.assertEqual(self.conn.execute("select count(*) from applications").fetchone()[0], 4)

    def test_messy_rows(self):
        pages = [
            page("nocompany", company=""),
            page("badlink", link="javascript:alert(1)"),
            page("nodate", link="https://x.com/nodate", date=None),
            page("dup-old", link="https://x.com/same", status="Applied", date="2026-10-01"),
            page("dup-best", link="https://www.x.com/same/", status="Interviewing", date="2026-09-01"),
            page("unknown", link="https://x.com/u", status="OA"),
            page("blank", link="https://x.com/b", status=None),
            page("trashed", link="https://x.com/t", archived=True),
        ]
        r = self.go(pages)
        self.assertEqual(r["notes"], {"no_company": 1, "bad_link": 1, "status:OA": 1, "status:(blank)": 1, "duplicate_page": 1})
        ids = {x[0]: x for x in self.rows()}
        self.assertEqual(set(ids), {"badlink", "nodate", "dup-best"})
        self.assertIsNone(ids["badlink"][5])
        self.assertEqual(ids["nodate"][4], "2026-09-15", "no date -> the day the Notion page was made")
        self.assertIn('"OA": 1', self.log)
        mapped = self.go(pages, status_map={"OA": "Applied", "(blank)": "Applied", "": "Applied"})
        self.assertEqual(mapped["counts"]["added"], 2)

    def test_different_roles_sharing_one_careers_link_are_both_kept(self):
        r = self.go([
            page("swe", link="https://shopify.com/careers", role="Backend Intern", status="Applied"),
            page("pm", link="https://www.shopify.com/careers/", role="Product Intern", status="Rejected"),
            page("swe-again", link="https://shopify.com/careers", role="backend intern ", status="Interviewing"),
        ])
        self.assertEqual(r["notes"], {"duplicate_page": 1, "shared_link": 1})
        rows = {x[0]: x for x in self.rows()}
        self.assertEqual(set(rows), {"swe-again", "pm"})
        self.assertEqual(rows["swe-again"][5], "shopify.com/careers", "furthest-along keeps the match key")
        self.assertIsNone(rows["pm"][5])
        link = self.conn.execute("select link from applications where notion_page_id = 'pm'").fetchone()[0]
        self.assertEqual(link, "https://www.shopify.com/careers/", "its link is kept")
        self.assertTrue(r["match"])
        again = self.go([
            page("swe", link="https://shopify.com/careers", role="Backend Intern", status="Applied"),
            page("pm", link="https://www.shopify.com/careers/", role="Product Intern", status="Rejected"),
            page("swe-again", link="https://shopify.com/careers", role="backend intern ", status="Interviewing"),
        ])
        self.assertEqual(again["counts"]["unchanged"], 2)

    def test_status_names_match_case_insensitively(self):
        self.go([page("p1", status="interviewing")])
        self.assertEqual(self.rows()[0][3], "Interviewing")

    def test_a_link_already_tracked_on_the_site_is_left_alone(self):
        self.conn.execute("""insert into applications (user_id, company, url_key, link)
                             values ('OWNER', 'Site', 'x.com/1', 'https://x.com/1')""")
        r = self.go([page("p1", link="https://x.com/1")])
        self.assertEqual(r["counts"]["already_on_site"], 1)
        self.assertEqual(self.conn.execute("select count(*) from applications").fetchone()[0], 1)

    def test_refuses_without_exactly_one_owner(self):
        self.conn.execute("""update "user" set role = 'user'""")
        with self.assertRaises(SystemExit):
            self.go([page("p1")])
        self.conn.execute("""update "user" set role = 'owner'""")
        with self.assertRaises(SystemExit):
            self.go([page("p1")])

    def test_never_touches_another_accounts_rows(self):
        self.conn.execute("""insert into applications (user_id, company, notion_page_id)
                             values ('FRIEND', 'Theirs', 'p1')""")
        with self.assertRaises(SystemExit):
            self.go([page("p1")])
        self.assertEqual(self.conn.execute("select user_id, company from applications").fetchall(), [("FRIEND", "Theirs")])
        self.go([])
        self.assertIsNone(self.conn.execute("select archived_at from applications").fetchone()[0],
                          "removal only ever applies to the owner's rows")


if __name__ == "__main__":
    unittest.main()
