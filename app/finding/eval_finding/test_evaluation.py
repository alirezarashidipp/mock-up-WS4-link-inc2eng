"""Offline checks for name-level Finding evaluation with the real matcher."""

import csv
import tempfile
import unittest
from pathlib import Path

from app.finding.eval_finding.evaluate import evaluate


class FindingEvaluationTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.engagement_file = Path(directory.name) / "ENG_ALL.csv"

    def write_engagements(self, rows):
        with self.engagement_file.open("w", encoding="utf-8", newline="") as stream:
            csv.writer(stream).writerows(rows)

    def test_expected_returned_extra_and_missed_names(self):
        self.write_engagements([
            ["ENGAGEMENT_ID", "THIRD_PARTY_NAME"],
            ["E1", "Jones Lang"],
            ["E2", "JONES  LANG"],
            ["E3", "Jones Consulting"],
            ["E4", "Jones Group"],
            ["E5", "ICE"],
        ])
        expectations = {
            "Jones": ["jones lang", " Jones   LANG ", "jones lng lastes"],
            "ICE": ["ICE"],
        }
        summaries, details, totals = evaluate(expectations, self.engagement_file)
        by_query = {row["query"]: row for row in summaries}
        jones = by_query["Jones"]
        columns = ["expected", "found", "correct", "extra", "missed"]
        self.assertEqual([jones[key] for key in columns], [2, 3, 1, 2, 1])
        self.assertAlmostEqual(jones["precision"], 1 / 3)
        self.assertAlmostEqual(jones["recall"], 1 / 2)
        outcomes = {
            " ".join(row["name"].casefold().split()): row["result"]
            for row in details if row["query"] == "Jones"
        }
        self.assertEqual(outcomes, {
            "jones lang": "TRUE_POSITIVE",
            "jones consulting": "FALSE_POSITIVE",
            "jones group": "FALSE_POSITIVE",
            "jones lng lastes": "FALSE_NEGATIVE",
        })
        self.assertEqual(len(details), 5)
        self.assertEqual([totals[key] for key in columns], [3, 4, 2, 2, 1])
        self.assertAlmostEqual(totals["precision"], 2 / 4)
        self.assertAlmostEqual(totals["recall"], 2 / 3)

    def test_uses_alias_and_original_value_of_matching_column(self):
        self.write_engagements([
            ["ENGAGEMENT_ID", "E1"],
            ["THIRD_PARTY_NAME", "Unrelated"],
            ["PRAD_NAME", "Google LLC"],
        ])
        _, details, totals = evaluate({"Vendor GCP": ["Google LLC"]}, self.engagement_file)
        self.assertEqual(details[0]["name"], "Google LLC")
        self.assertEqual(details[0]["result"], "TRUE_POSITIVE")
        self.assertEqual((totals["precision"], totals["recall"]), (1.0, 1.0))

    def test_measures_only_retained_candidates_after_finding_cap(self):
        rows = [["ENGAGEMENT_ID", "THIRD_PARTY_NAME"]]
        for number in range(141):
            rows.append([str(number), f"ICE desk {number}"])
        self.write_engagements(rows)
        _, details, totals = evaluate({"ICE": ["ICE desk 140"]}, self.engagement_file)
        self.assertEqual(totals["found"], 140)
        self.assertEqual(totals["extra"], 140)
        self.assertEqual(totals["missed"], 1)
        self.assertIn(("ICE desk 140", "FALSE_NEGATIVE"),
                      [(row["name"], row["result"]) for row in details])

    def test_undefined_percentages_and_empty_expectations(self):
        self.write_engagements([["ENGAGEMENT_ID", "THIRD_PARTY_NAME"], ["E1", "ICE"]])
        expectations = {"XYZ": [], "ABC": ["Missing Name"], "ICE": []}
        summaries, details, totals = evaluate(expectations, self.engagement_file)
        by_query = {row["query"]: row for row in summaries}
        self.assertIsNone(by_query["XYZ"]["precision"])
        self.assertIsNone(by_query["XYZ"]["recall"])
        self.assertIsNone(by_query["ABC"]["precision"])
        self.assertEqual(by_query["ABC"]["recall"], 0.0)
        self.assertEqual(by_query["ICE"]["precision"], 0.0)
        self.assertIsNone(by_query["ICE"]["recall"])
        self.assertEqual(len(details), 2)
        self.assertEqual((totals["precision"], totals["recall"]), (0.0, 0.0))


if __name__ == "__main__":
    unittest.main()
