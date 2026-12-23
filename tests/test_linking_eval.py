import csv
import json
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from app.linking.schema import LinkingDecision
from linking_eval import evaluate


GOLDEN_HEADERS = ["incident_id", "engagement_id"]


def write_csv(path, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        csv.writer(stream).writerows(rows)


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.reader(stream))


def model_response(*decisions):
    assessments = []
    for number, decision in enumerate(decisions, start=1):
        assessments.append({
            "candidate_number": number,
            "link_decision": decision,
            "link_decision_confidence": "HIGH",
            "link_rationale": f"Evidence for candidate {number}.",
        })
    # The provider can return the assessments in any order.
    parsed = LinkingDecision(assessments=assessments[::-1])
    message = SimpleNamespace(refusal=None, parsed=parsed)
    return SimpleNamespace(choices=[SimpleNamespace(message=message)])


class LinkingEvaluationTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.golden = root / "golden.csv"
        self.input_dir = root / "input"
        self.input_dir.mkdir()
        self.results = root / "results"
        self.incidents = self.input_dir / "CLASSIFIED_INCIDENTS.csv"
        self.engagements = self.input_dir / "ENG_ALL.csv"
        write_csv(self.incidents, [["incident_id"], ["001"], ["002"]])
        write_csv(self.engagements, [["ENGAGEMENT_ID"], ["01"], ["02"]])

        client = Mock()
        self.parse = client.chat.completions.parse
        connection = nullcontext((client, "offline-model", 0.1))
        connection_patch = patch.object(evaluate, "llm_connection", return_value=connection)
        self.connect = connection_patch.start()
        self.addCleanup(connection_patch.stop)

    def test_evaluates_only_golden_pairs_and_reports_them_in_original_order(self):
        pairs = [["001", "01"], ["002", "02"], ["001", "03"], ["001", "02"], ["002", "01"]]
        write_csv(self.golden, [GOLDEN_HEADERS, *pairs])
        write_csv(self.incidents, [
            ["incident_id", "incident_description"], ["002", "Power loss"], ["001", "WAN outage"],
        ])
        write_csv(self.engagements, [
            ["ENGAGEMENT_NAME", "Power", "WAN", "Other", "Unused"],
            ["ENGAGEMENT_ID", "02", "01", "03", "04"],
        ])
        self.parse.side_effect = [
            model_response("LINKED", "LINKED", "NOT_LINKED"),
            model_response("POSSIBLY_LINKED", "INSUFFICIENT_EVIDENCE"),
        ]

        evaluate.main(self.golden, self.input_dir, self.results)

        self.assertEqual(self.parse.call_count, 2)
        request = self.parse.call_args_list[0].kwargs
        payload = json.loads(request["messages"][1]["content"])
        incident = {field["column_name"]: field["value"] for field in payload["incident"]}
        self.assertEqual(incident["incident_description"], "WAN outage")
        rows = payload["engagements"]["rows"]
        self.assertEqual([row[:3] for row in rows], [[1, "01", "WAN"], [2, "03", "Other"], [3, "02", "Power"]])
        self.assertEqual(read_csv(self.results / "details.csv"), [
            [*GOLDEN_HEADERS, "model_decision", "confidence", "status", "link_rationale"],
            ["001", "01", "LINKED", "HIGH", "FOUND", "Evidence for candidate 1."],
            ["002", "02", "POSSIBLY_LINKED", "HIGH", "MISSED", "Evidence for candidate 1."],
            ["001", "03", "LINKED", "HIGH", "FOUND", "Evidence for candidate 2."],
            ["001", "02", "NOT_LINKED", "HIGH", "MISSED", "Evidence for candidate 3."],
            ["002", "01", "INSUFFICIENT_EVIDENCE", "HIGH", "MISSED", "Evidence for candidate 2."],
        ])
        self.assertEqual(read_csv(self.results / "summary.csv"), [
            ["metric", "value"], ["Total Incidents", "2"], ["Expected Links", "5"],
            ["LINKED", "2"], ["POSSIBLY_LINKED", "1"], ["NOT_LINKED", "1"],
            ["INSUFFICIENT_EVIDENCE", "1"], ["Missed Links", "3"], ["Recall", "40.00%"],
        ])

    def test_cleaned_supplier_name_fills_only_missing_standardised_names(self):
        write_csv(self.golden, [GOLDEN_HEADERS, ["001", "01"], ["002", "02"]])
        write_csv(self.incidents, [
            ["incident_id", "classified_supplier_name", "standardised_supplier_name"],
            ["001", "A.W.S. Ltd", ""],
            ["002", "AWS", "existing name"],
        ])
        self.parse.side_effect = [model_response("LINKED"), model_response("LINKED")]

        evaluate.main(self.golden, self.input_dir, self.results)

        suppliers = {}
        for call in self.parse.call_args_list:
            payload = json.loads(call.kwargs["messages"][1]["content"])
            incident = {field["column_name"]: field["value"] for field in payload["incident"]}
            suppliers[incident["incident_id"]] = (incident["classified_supplier_name"],
                                                  incident["standardised_supplier_name"])
        self.assertEqual(suppliers, {"001": ("A.W.S. Ltd", "aws"), "002": ("AWS", "existing name")})

    def test_selected_fields_only_with_engagement_ids_across_the_first_row(self):
        write_csv(self.golden, [GOLDEN_HEADERS, ["001", "01"]])
        write_csv(self.incidents, [["incident_id", "classified_supplier_name"], ["001", "AWS"]])
        write_csv(self.engagements, [
            ["ENGAGEMENT_ID", "02", "01"],
            ["ENGAGEMENT_NAME", "Backup", "Hosting"],
        ])
        definitions = {
            "incident": {"standardised_supplier_name": "Cleaned supplier name"},
            "engagement": {"ENGAGEMENT_NAME": "Service name"},
        }
        self.parse.return_value = model_response("LINKED")
        with patch.object(evaluate, "read_definitions", return_value=definitions):
            evaluate.main(self.golden, self.input_dir, self.results)

        payload = json.loads(self.parse.call_args.kwargs["messages"][1]["content"])
        fields = {field["column_name"]: field["value"] for field in payload["incident"]}
        self.assertEqual(fields, {"standardised_supplier_name": "aws"})
        self.assertEqual(payload["engagements"]["columns"], ["candidate_number", "ENGAGEMENT_NAME"])
        self.assertEqual(payload["engagements"]["rows"], [[1, "Hosting"]])

    def test_candidate_numbers_restart_after_twenty_and_recall_uses_all_batches(self):
        ids = [f"{number:02}" for number in range(1, 22)]
        write_csv(self.golden, [GOLDEN_HEADERS] + [["001", identifier] for identifier in ids])
        write_csv(self.engagements, [["ENGAGEMENT_ID"]] + [[identifier] for identifier in ids])
        decisions = ["LINKED"] * 14 + ["NOT_LINKED"] * 6
        self.parse.side_effect = [model_response(*decisions), model_response("NOT_LINKED")]

        evaluate.main(self.golden, self.input_dir, self.results)

        self.assertEqual(self.parse.call_count, 2)
        details = read_csv(self.results / "details.csv")
        self.assertEqual([row[2] for row in details[1:]], decisions + ["NOT_LINKED"])
        self.assertEqual(details[-1][-1], "Evidence for candidate 1.")
        self.assertIn(["Recall", "66.67%"], read_csv(self.results / "summary.csv"))

    def test_interruption_resumes_only_finished_incidents_and_complete_runs_start_fresh(self):
        write_csv(self.golden, [GOLDEN_HEADERS, ["001", "01"], ["002", "02"]])
        self.parse.side_effect = [model_response("LINKED"), RuntimeError("Interrupted")]
        with self.assertRaisesRegex(RuntimeError, "Interrupted"):
            evaluate.main(self.golden, self.input_dir, self.results)
        self.assertFalse((self.results / "summary.csv").exists())
        self.assertFalse((self.results / "details.csv").exists())

        self.parse.side_effect = [model_response("NOT_LINKED")]
        evaluate.main(self.golden, self.input_dir, self.results)
        self.assertEqual(self.parse.call_count, 3)
        self.assertIn(["Recall", "50.00%"], read_csv(self.results / "summary.csv"))
        self.assertEqual(list(self.results.glob("in_progress*")), [])

        self.parse.side_effect = [model_response("LINKED"), model_response("LINKED")]
        evaluate.main(self.golden, self.input_dir, self.results)
        self.assertEqual(self.parse.call_count, 5)
        self.assertIn(["Recall", "100.00%"], read_csv(self.results / "summary.csv"))

    def test_updated_evidence_invalidates_interrupted_run(self):
        write_csv(self.golden, [GOLDEN_HEADERS, ["001", "01"], ["002", "02"]])
        self.parse.side_effect = [model_response("NOT_LINKED"), RuntimeError("Interrupted")]
        with self.assertRaisesRegex(RuntimeError, "Interrupted"):
            evaluate.main(self.golden, self.input_dir, self.results)

        notes = "Corrected incident record, with notes\n" + "x" * 150000
        write_csv(self.incidents, [["incident_id", "incident_work_notes"], ["001", notes], ["002", ""]])
        self.parse.side_effect = [model_response("LINKED"), model_response("LINKED")]
        evaluate.main(self.golden, self.input_dir, self.results)
        self.assertEqual(self.parse.call_count, 4)
        self.assertIn(["Recall", "100.00%"], read_csv(self.results / "summary.csv"))

    def test_invalid_golden_files_fail_before_connecting(self):
        invalid_files = [
            [GOLDEN_HEADERS],
            [["incident_id", "ENGAGEMENT_ID"], ["001", "01"]],
            [[*GOLDEN_HEADERS, "extra"], ["001", "01", "value"]],
            [GOLDEN_HEADERS, [" ", "01"]],
            [GOLDEN_HEADERS, ["001", ""]],
            [GOLDEN_HEADERS, ["001", "01"], ["001", "01"]],
        ]
        for rows in invalid_files:
            with self.subTest(rows=rows):
                write_csv(self.golden, rows)
                with self.assertRaises(ValueError):
                    evaluate.main(self.golden, self.input_dir, self.results)
                self.connect.assert_not_called()

    def test_missing_or_ambiguous_source_ids_fail_before_connecting(self):
        write_csv(self.golden, [GOLDEN_HEADERS, ["001", "01"], ["002", "02"]])
        incidents = [["incident_id", "incident_description"], ["001", "WAN"], ["002", "Power"]]
        engagements = [["ENGAGEMENT_ID", "ENGAGEMENT_NAME"], ["01", "WAN"], ["02", "Power"]]
        cases = [
            (incidents[:-1], engagements),
            (incidents, engagements[:-1]),
            (incidents + [["002", "Other"]], engagements),
            (incidents, engagements + [["02", "Other"]]),
        ]
        for incident_rows, engagement_rows in cases:
            with self.subTest(incidents=incident_rows, engagements=engagement_rows):
                write_csv(self.incidents, incident_rows)
                write_csv(self.engagements, engagement_rows)
                with self.assertRaises(ValueError):
                    evaluate.main(self.golden, self.input_dir, self.results)
                self.connect.assert_not_called()
