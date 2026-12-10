"""Pins the classification rules so a config edit can't silently change them."""
import unittest

from engine import classify


def posting(company="Acme", title="Software Engineer Intern", location="Toronto, ON", category="", **kw):
    return {"company": company, "title": title, "location": location, "category": category,
            "intern_list": kw.get("intern_list", False), "season": "", "sponsorship": "",
            "url": "https://x.com/1", "source": kw.get("source", "speedyapply")}


class ClassifyTest(unittest.TestCase):
    def test_targets_and_aliases(self):
        for name, canon in [("IBM", "ibm"), ("IBM Canada Ltd.", "ibm"),
                            ("International Business Machines Corporation", "ibm"),
                            ("YouTube", "google"), ("Google LLC", "google"), ("Ibotta", None), ("Red Hat", None)]:
            self.assertEqual(classify.is_target(name), canon, name)

    def test_tiers(self):
        self.assertEqual(classify.tier_for(posting("Shopify")), "A")
        self.assertEqual(classify.tier_for(posting("Acme")), "B")
        self.assertEqual(classify.tier_for(posting("Acme", location="Omaha, NE")), "C")
        self.assertEqual(classify.tier_for(posting("Acme", title="Senior Software Engineer")), "C")

    def test_tracks(self):
        self.assertEqual(classify.track_for(posting(title="Product Manager Intern")), "pm")
        self.assertEqual(classify.track_for(posting(title="Technical Program Manager Intern")), "pm")
        self.assertEqual(classify.track_for(posting(title="Product Design Engineer Intern")), "pm")
        self.assertEqual(classify.track_for(posting(title="Software Engineer Intern")), "swe")
        self.assertEqual(classify.track_for(posting(title="Data Science Intern")), "data")

    def test_new_tracks(self):
        cases = [
            # (title, category, track)
            ("Data Scientist Intern", "", "data"),
            ("Data Analyst Co-op", "", "data"),
            ("Data Engineer Intern", "software", "data"),
            ("Software Engineer Intern, Data Platform", "", "swe"),
            ("Software Engineer Intern, Data Platform", "ai/ml/data", "swe"),
            ("Machine Learning Engineer Intern", "ai/ml/data", "swe"),
            ("ML Engineer Intern", "", "swe"),
            ("AI/ML Intern", "ai/ml/data", "data"),
            ("Machine Learning Research Intern", "", "data"),
            ("Research Intern - Machine Learning", "data & ml/ai", "data"),
            ("Product Data Scientist Intern", "", "data"),
            ("Quant Developer Intern", "software", "quant"),
            ("Quantitative Researcher Intern", "", "quant"),
            ("Summer Analyst", "quant", "quant"),
            ("Trading Intern", "", "quant"),
            ("Software Engineer Intern - Trading Systems", "", "swe"),
            ("Quantum Computing Intern", "", "swe"),
            ("Firmware Engineer Intern", "", "hardware"),
            ("FPGA Design Intern", "", "hardware"),
            ("Electrical Engineering Intern", "", "hardware"),
            ("Embedded Software Engineer Intern", "", "swe"),
            ("Software Engineer Intern", "hardware", "hardware"),
            ("Product Manager Intern", "hardware", "pm"),
            ("Software Engineer Intern", "software", "swe"),
            ("Security Engineer Intern", "security", "swe"),
        ]
        for title, cat, want in cases:
            self.assertEqual(classify.track_for(posting(title=title, category=cat)), want, f"{title} [{cat}]")

    def test_friend_region_whole_words(self):
        self.assertTrue(classify.is_friend_role(posting(location="San Jose, CA", source="earlycareers_eu")))
        self.assertFalse(classify.is_friend_role(posting(location="Cape Town, South Africa", source="earlycareers_eu")))


if __name__ == "__main__":
    unittest.main()
