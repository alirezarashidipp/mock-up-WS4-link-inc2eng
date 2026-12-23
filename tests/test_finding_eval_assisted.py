import csv
import json
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from app.finding.save_csv import REVIEW_HEADERS
from finding_eval.assisted import evaluate_assisted


PAIR_HEADERS = ["incident_id", "engagement_id"]


def write_csv(path, headers, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(headers)
        writer.writerows(rows)


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def review_row(incident, engagement, decision):
    values = {"incident_id": incident, "ENGAGEMENT_ID": engagement, "filter_decision": decision,
              "classified_supplier_name": "BT", "standardised_supplier_name": "bt"}
    if engagement:
        values.update(supplier_number="1", matched_query="bt", query_source="STANDARDISED",
                      matched_supplier_column="THIRD_PARTY_NORMALISED_NAME", found_name_in_source="BT", match_type="EXACT")
    return [values.get(column, "") for column in REVIEW_HEADERS]


class AssistedFindingEvaluationTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.golden = self.root / "gold.csv"
        self.review = self.root / "saved_review.csv"
        self.results = self.root / "results"
        self.requests = []
        client = Mock()
        client.chat.completions.parse.side_effect = self.respond
        provider = patch("app.linking.llm_connection.llm_connection",
                         return_value=nullcontext((client, "offline-model", 0.1)))
        self.connect = provider.start()
        self.addCleanup(provider.stop)

    def respond(self, **request):
        payload = json.loads(request["messages"][1]["content"])
        self.requests.append(payload)
        if "suppliers" in payload:
            keep = [int(group["THIRD_PARTY_NORMALISED_NAME"] != "BT South") for group in payload["suppliers"]]
            parsed = request["response_format"](keep=keep)
        else:
            names = ["British Telecom"] if payload["incident"]["classified_supplier_name"] == "BT" else []
            parsed = request["response_format"](alternative_names=names)
        message = SimpleNamespace(refusal=None, parsed=parsed)
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])

    def test_pooled_recall_uses_incident_engagement_pairs_and_replays_without_inputs(self):
        write_csv(self.golden, PAIR_HEADERS, [
            ["001", "0001"], ["002", "0003"], ["001", "0002"], ["001", "0003"],
        ])
        write_csv(self.root / "CLASSIFIED_INCIDENTS.csv",
                  ["incident_id", "class", "classified_supplier_name", "incident_description"], [
                      ["001", "SUPPLIER", "BT", "The London circuit failed."],
                      ["002", "SUPPLIER", "AB", "A disk failed."],
                      ["003", "SUPPLIER", "XY", "Outside the reviewed incidents."],
                  ])
        write_csv(self.root / "ENG_ALL.csv", ["ENGAGEMENT_ID", "THIRD_PARTY_NORMALISED_NAME"], [
            ["0001", "British Telecom Ltd"], ["0002", "BT South"], ["0003", "AB"],
            ["0004", "BT South"], ["0005", "BT North"],
        ])
        evaluate_assisted(self.golden, self.root, self.results)

        self.assertCountEqual([p["incident"]["classified_supplier_name"] for p in self.requests],
                              ["BT", "BT", "AB", "AB"])
        for expansion, filtering in zip(self.requests[::2], self.requests[1::2]):
            self.assertEqual(filtering["incident"], expansion["incident"])
            self.assertEqual(set(filtering), {"incident", "suppliers"})
        summary = {r["incident_id"]: r for r in read_csv(self.results / "summary.csv")}
        columns = ["expected", "found_before", "found_after", "recall_before", "recall_after",
                   "candidates_before", "candidates_after", "reduction", "correct_removed"]
        self.assertEqual({key: [row[c] for c in columns] for key, row in summary.items()}, {
            "001": ["3", "2", "1", "66.67%", "33.33%", "4", "2", "50.00%", "1"],
            "002": ["1", "1", "1", "100.00%", "100.00%", "1", "1", "0.00%", "0"],
            "Overall": ["4", "3", "2", "75.00%", "50.00%", "5", "3", "40.00%", "1"],
        })
        details = read_csv(self.results / "details.csv")
        self.assertCountEqual([(r["incident_id"], r["engagement_id"], r["status_before"], r["status_after"],
                                r["filter_decision"]) for r in details], [
            ("001", "0001", "FOUND", "FOUND", "KEPT"),
            ("001", "0002", "FOUND", "MISSED", "EXCLUDED"),
            ("001", "0003", "MISSED", "MISSED", ""),
            ("002", "0003", "FOUND", "FOUND", "KEPT"),
        ])
        review = self.results / "review.csv"
        records = read_csv(review)
        self.assertEqual(len(records), 5)
        self.assertEqual({r["ENGAGEMENT_ID"] for r in records if r["query_source"] == "SUGGESTED"}, {"0001"})

        replay = self.root / "replay"
        self.connect.reset_mock()
        evaluate_assisted(self.golden, self.root / "does-not-exist", replay, review_file=review)
        self.connect.assert_not_called()
        for filename in ("summary.csv", "details.csv"):
            self.assertEqual(read_csv(replay / filename), read_csv(self.results / filename))
        self.assertFalse((replay / "review.csv").exists())

    def test_candidate_limit_misses_are_distinct_from_supplier_exclusions(self):
        write_csv(self.golden, PAIR_HEADERS, [["I1", "140"], ["I1", "141"]])
        write_csv(self.root / "CLASSIFIED_INCIDENTS.csv", ["incident_id", "class", "classified_supplier_name"],
                  [["I1", "SUPPLIER", "BT"]])
        engagements = [[str(i), "BT North"] for i in range(1, 140)]
        engagements.extend([["140", "BT South"], ["141", "BT West"]])
        write_csv(self.root / "ENG_ALL.csv", ["ENGAGEMENT_ID", "THIRD_PARTY_NORMALISED_NAME"], engagements)

        evaluate_assisted(self.golden, self.root, self.results)

        overall = read_csv(self.results / "summary.csv")[-1]
        self.assertEqual([overall[k] for k in ("candidates_before", "candidates_after", "correct_removed")],
                         ["140", "139", "1"])
        details = read_csv(self.results / "details.csv")
        self.assertEqual([(r["engagement_id"], r["status_before"], r["status_after"], r["filter_decision"])
                          for r in details], [("140", "FOUND", "MISSED", "EXCLUDED"), ("141", "MISSED", "MISSED", "")])

    def test_status_rows_count_as_zero_candidates_and_never_as_filtered_positives(self):
        write_csv(self.golden, PAIR_HEADERS, [["I1", "A"], ["I2", "B"]])
        write_csv(self.review, REVIEW_HEADERS, [
            review_row("I1", "", "NO_MATCH"), review_row("I2", "", "INVALID_NAME"),
            review_row("I3", "A", "KEPT"),
        ])
        evaluate_assisted(self.golden, self.root, self.results, review_file=self.review)
        self.connect.assert_not_called()
        summary = read_csv(self.results / "summary.csv")
        self.assertEqual({r["incident_id"] for r in summary}, {"I1", "I2", "Overall"})
        for row in summary:
            self.assertEqual([row[c] for c in ("candidates_before", "candidates_after", "correct_removed")],
                             ["0", "0", "0"])
            self.assertEqual(row["reduction"], "N/A")
            self.assertEqual(row["recall_before"], "0.00%")
            self.assertEqual(row["recall_after"], "0.00%")
        details = read_csv(self.results / "details.csv")
        self.assertEqual([r["filter_decision"] for r in details], ["", ""])

    def test_bad_gold_is_rejected_before_loading_inputs_or_contacting_provider(self):
        cases = [
            (["input", "must_be_found"], [["I1", "A"]]),
            (PAIR_HEADERS, []),
            (PAIR_HEADERS, [["I1", ""]]),
            (PAIR_HEADERS, [[" ", "A"]]),
            (PAIR_HEADERS, [["I1", "A"], ["I1", "A"]]),
        ]
        for headers, rows in cases:
            with self.subTest(headers=headers, rows=rows):
                write_csv(self.golden, headers, rows)
                with self.assertRaises(ValueError):
                    evaluate_assisted(self.golden, self.root, self.results)
        self.connect.assert_not_called()

    def test_missing_or_ineligible_incident_stops_the_whole_batch_before_requests(self):
        write_csv(self.root / "CLASSIFIED_INCIDENTS.csv", ["incident_id", "class", "classified_supplier_name"], [
            ["I1", "SUPPLIER", "BT"], ["I2", "HSBC", "AB"], ["I3", "SUPPLIER", "Unknown"],
        ])
        write_csv(self.root / "ENG_ALL.csv", ["ENGAGEMENT_ID", "THIRD_PARTY_NORMALISED_NAME"], [["A", "BT"]])
        for incident in ["I2", "I3", "missing"]:
            with self.subTest(incident=incident):
                write_csv(self.golden, PAIR_HEADERS, [["I1", "A"], [incident, "A"]])
                with self.assertRaises(ValueError):
                    evaluate_assisted(self.golden, self.root, self.results)
        self.connect.assert_not_called()

    def test_invalid_reviews_cannot_silently_change_the_denominator(self):
        write_csv(self.golden, PAIR_HEADERS, [["I1", "A"]])
        kept = review_row("I1", "A", "KEPT")
        cases = [
            (PAIR_HEADERS, [["I1", "A"]]),
            (REVIEW_HEADERS, [review_row("I2", "A", "KEPT")]),
            (REVIEW_HEADERS, [review_row("I1", "A", "UNKNOWN")]),
            (REVIEW_HEADERS, [review_row("I1", "", "KEPT")]),
            (REVIEW_HEADERS, [kept, kept]),
            (REVIEW_HEADERS, [kept, review_row("I1", "A", "EXCLUDED")]),
            (REVIEW_HEADERS, [kept, review_row("I1", "", "NO_MATCH")]),
        ]
        for headers, rows in cases:
            with self.subTest(headers=headers, rows=rows):
                write_csv(self.review, headers, rows)
                with self.assertRaises(ValueError):
                    evaluate_assisted(self.golden, self.root, self.results, review_file=self.review)
        self.connect.assert_not_called()
