import csv
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import yaml

import finding
from finding_eval.evaluate import main


def write_csv(path, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        csv.writer(stream).writerows(rows)


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.reader(stream))


class FindingEvaluationTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.golden = self.folder / "golden_source.csv"
        self.engagements = self.folder / "ENG_ALL.csv"
        self.results = self.folder / "results"

    def evaluate(self, expectations, engagements):
        write_csv(self.golden, [["input", "must_be_found"], *expectations])
        write_csv(self.engagements, [["ENGAGEMENT_ID", "THIRD_PARTY_NORMALISED_NAME", "THIRD_PARTY_NAME"], *engagements])
        main(self.golden, self.folder, self.results)
        summary = read_csv(self.results / "summary.csv")
        details = read_csv(self.results / "details.csv")
        return summary, details

    def test_retained_names_positions_and_pooled_recall_in_golden_order(self):
        expectations = [
            ["Microsoft", "Microsoft UK"],
            ["AB", "AB"],
            ["Microsoft", "  MICROSOFT   ltd. "],
            ["Microsoft", "Microsoft Ltd"],
            ["Microsoft", "Microsfot"],
            ["Microsoft", "Microsoft Europe"],
        ]
        engagements = [
            ["E1", "Microsoft Ltd.", "Microsoft Europe"],
            ["E1", "Microsoft", ""],
            ["E2", "Microsoft Ltd.", ""],
            ["E3", "Microsoft UK", ""],
            ["E4", "Microsfot", ""],
            ["E5", "AB", ""],
        ]
        summary, details = self.evaluate(expectations, engagements)
        self.assertEqual(summary, [
            ["input", "expected", "found", "missed", "recall", "total_candidates"],
            ["Microsoft", "5", "3", "2", "60.00%", "4"],
            ["AB", "1", "1", "0", "100.00%", "1"],
            ["Overall", "6", "4", "2", "66.67%", "5"],
        ])
        self.assertEqual(details, [
            ["input", "must_be_found", "found_name_in_source", "status", "match_type", "position", "similarity"],
            ["Microsoft", "Microsoft UK", "Microsoft UK", "FOUND", "SUBSTRING", "3", ""],
            ["AB", "AB", "AB", "FOUND", "EXACT", "1", ""],
            ["Microsoft", "  MICROSOFT   ltd. ", "Microsoft Ltd.", "FOUND", "EXACT", "1", ""],
            ["Microsoft", "Microsoft Ltd", "", "MISSED", "", "", ""],
            ["Microsoft", "Microsfot", "Microsfot", "FOUND", "FUZZY", "4", "77.78"],
            ["Microsoft", "Microsoft Europe", "", "MISSED", "", "", ""],
        ])
        for filename in ("summary.csv", "details.csv"):
            self.assertTrue((self.results / filename).read_bytes().startswith(b"\xef\xbb\xbf"))

    def test_first_source_spelling_is_preserved_once_per_expectation(self):
        engagements = [
            ["E1", "  GooGle   LLC ", ""],
            ["E2", "Google LLC", ""],
            ["E3", "Google UK", ""],
        ]
        summary, details = self.evaluate([["Google", "google llc"]], engagements)
        self.assertEqual(summary[1], ["Google", "1", "1", "0", "100.00%", "3"])
        self.assertEqual(details[1:], [["Google", "google llc", "  GooGle   LLC ", "FOUND", "EXACT", "1", ""]])

    def test_offline_evaluation_does_not_expand_product_names(self):
        summary, details = self.evaluate([["Azure", "Microsoft Ltd"]], [["E1", "Microsoft Ltd", ""]])
        self.assertEqual(summary[1], ["Azure", "1", "0", "1", "0.00%", "0"])
        self.assertEqual(details[1], ["Azure", "Microsoft Ltd", "", "MISSED", "", "", ""])

    def test_candidate_limit_applies_before_comparing_names(self):
        engagements = [["S", "Cisco UK", ""]]
        engagements.extend([str(number), "Cisco", ""] for number in range(140))
        summary, details = self.evaluate([["Cisco", "Cisco UK"], ["Cisco", "Cisco"]], engagements)
        self.assertEqual(summary[1], ["Cisco", "2", "1", "1", "50.00%", "140"])
        self.assertEqual(details[1][2:], ["", "MISSED", "", "", ""])
        self.assertEqual(details[2][2:], ["Cisco", "FOUND", "EXACT", "1", ""])

    def test_unmatched_invalid_and_skipped_inputs_have_no_candidates(self):
        queries = ["XYZ", "Services Ltd", "Unknown"]
        expectations = [[query, "Supplier Z"] for query in queries]
        summary, details = self.evaluate(expectations, [["E1", "AB", ""]])
        for row in summary[1:-1]:
            self.assertEqual(row[1:], ["1", "0", "1", "0.00%", "0"])
        self.assertEqual(summary[-1], ["Overall", "3", "0", "3", "0.00%", "0"])
        self.assertEqual([row[3] for row in details[1:]], ["MISSED"] * 3)

    def test_uses_configured_headers_and_field_order(self):
        columns = finding.read_columns(finding.COLUMNS)
        columns["engagement"]["search_columns_eng"] = ["THIRD_PARTY_NAME", "THIRD_PARTY_NORMALISED_NAME"]
        columns["candidate"]["source_value"] = "retained_value"
        columns["candidate"]["method"] = "method"
        columns_path = self.folder / "columns.yml"
        columns_path.write_text(yaml.safe_dump(columns), encoding="utf-8")
        with patch.object(finding, "COLUMNS", columns_path):
            summary, details = self.evaluate([["ABC", "ABC LLC"]], [["E1", "ABC Ltd", "ABC LLC"]])
        self.assertEqual(summary[1], ["ABC", "1", "1", "0", "100.00%", "1"])
        self.assertEqual(details[1], ["ABC", "ABC LLC", "ABC LLC", "FOUND", "EXACT", "1", ""])

    def test_invalid_expectations_fail_before_reading_engagements(self):
        headers = ["input", "must_be_found"]
        cases = [
            ([headers], "at least one"),
            ([["input", "name"]], "headers"),
            ([[*headers, "extra"]], "headers"),
            ([headers, [" ", "ABC"]], "nonblank"),
            ([headers, ["ABC", " "]], "nonblank"),
            ([headers, ["ABC"]], "nonblank"),
            ([headers, ["ABC", "ABC Ltd"], ["ABC", " abc   LTD "]], "Duplicate expectation"),
        ]
        for rows, message in cases:
            with self.subTest(rows=rows):
                write_csv(self.golden, rows)
                with self.assertRaisesRegex(ValueError, message):
                    main(self.golden, self.folder, self.results)
                self.assertFalse(self.results.exists())
