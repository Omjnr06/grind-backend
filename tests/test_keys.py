"""Role keys (sources.norm_url): one key per role, even on careers sites that share one page for every
role and put the job id after the "?". The website's JavaScript copy is checked against these cases too
(oladele-portfolio tests/data/keys.test.mjs runs scripts/keys.py)."""
import unittest

from engine.sources import norm_url, norm_url_v1


class KeyTest(unittest.TestCase):
    def test_roles_on_a_shared_page_get_their_own_keys(self):
        # Dec 2026: two different IBM roles could not both be saved in My applications
        a = norm_url("https://careers.ibm.com/en_US/careers/JobDetail?jobId=128497")
        b = norm_url("https://careers.ibm.com/en_US/careers/JobDetail?jobId=128508")
        self.assertEqual(a, "careers.ibm.com/en_us/careers/jobdetail?jobid=128497")
        self.assertNotEqual(a, b)
        self.assertEqual(norm_url("https://stripe.com/jobs/search?gh_jid=8128745"),
                         "stripe.com/jobs/search?gh_jid=8128745")

    def test_the_same_role_keeps_one_key(self):
        same = [
            "https://boards.greenhouse.io/andurilindustries/jobs/5148079007",
            "https://boards.greenhouse.io/andurilindustries/jobs/5148079007?gh_jid=5148079007",  # id already in path
            "HTTPS://WWW.boards.greenhouse.io/andurilindustries/jobs/5148079007/#app",
        ]
        self.assertEqual({norm_url(u) for u in same}, {"boards.greenhouse.io/andurilindustries/jobs/5148079007"})
        self.assertEqual(norm_url("https://careers.ibm.com/en_US/careers/JobDetail?jobId=1&utm_source=x#apply"),
                         norm_url("https://careers.ibm.com/en_US/careers/JobDetail?utm_campaign=y&jobId=1"))

    def test_tracking_and_settings_are_still_dropped(self):
        for u in ("https://jobs.ashbyhq.com/ramp/abc?embed=js", "https://jobs.lever.co/ramp/abc?lever-source=Simplify",
                  "https://x.com/jobs/1?utm_source=a&ref=b&lang=en&ats=1&siteid=5"):
            self.assertEqual(norm_url(u), norm_url_v1(u))

    def test_edge_cases(self):
        self.assertEqual(norm_url(""), "")
        self.assertEqual(norm_url(None), "")
        self.assertEqual(norm_url("https://example.com/#/route?jobid=1"), "example.com")  # query inside the fragment
        self.assertEqual(norm_url("https://x.com/p?jobid=&id"), "x.com/p")                 # empty or bare values
        self.assertEqual(norm_url("https://x.com/jobs/123?id=12"), "x.com/jobs/123?id=12")  # 12 isn't a whole path part
        self.assertEqual(norm_url("https://x.com/p?JobID=A1&gh_jid=9&jobid=a1"), "x.com/p?gh_jid=9&jobid=a1")
        self.assertEqual(norm_url("https://x.com/p?jobId=1?2"), "x.com/p?jobid=1?2")


if __name__ == "__main__":
    unittest.main()
