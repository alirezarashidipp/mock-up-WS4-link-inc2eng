import csv
import json
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import finding
from app.finding import progress


INCIDENT_HEADERS = ["incident_id", "class", "classified_supplier_name"]
ENGAGEMENT_HEADERS = ["ENGAGEMENT_ID", "THIRD_PARTY_NORMALISED_NAME", "ENGAGEMENT_DESCRIPTION_TEXT"]


def write_csv(path, headers, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(headers)
        writer.writerows(rows)


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


class FindingResumeTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.incidents = self.root / "CLASSIFIED_INCIDENTS.csv"
        self.register = self.root / "ENG_ALL.csv"
        self.output = self.root / "engagement_candidates.csv"
        self.review = self.root / "engagement_candidates_review.csv"
        self.expansion = self.root / "supplier_name_expansion.csv"
        write_csv(self.incidents, INCIDENT_HEADERS, [["001", "SUPPLIER", "BT"]])
        write_csv(self.register, ENGAGEMENT_HEADERS, [["01", "BT", "Network"]])

        self.calls = []
        self.fail_on_call = None
        self.alternatives = []
        client = Mock()
        client.chat.completions.parse.side_effect = self.respond
        connection = nullcontext((client, "offline-model", 0.1))
        provider = patch("app.linking.llm_connection.llm_connection", return_value=connection)
        provider.start()
        self.addCleanup(provider.stop)

    def respond(self, **request):
        payload = json.loads(request["messages"][1]["content"])
        supplier = payload["incident"]["classified_supplier_name"]
        stage = "filter" if "suppliers" in payload else "expand"
        self.calls.append((supplier, stage))
        if len(self.calls) == self.fail_on_call:
            self.saved_review = read_csv(self.review)
            if stage == "expand":
                self.saved_candidates = read_csv(self.output)
            raise RuntimeError("Interrupted model request")

        schema = request["response_format"]
        if stage == "expand":
            parsed = schema(alternative_names=self.alternatives)
        else:
            keep = [int(group["THIRD_PARTY_NORMALISED_NAME"] != "BT Dental") for group in payload["suppliers"]]
            parsed = schema(keep=keep)
        message = SimpleNamespace(refusal=None, parsed=parsed)
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])

    def test_search_reuses_saved_raw_and_cleaned_names_after_interruption(self):
        self.alternatives = ["British Telecom Ltd", "British Telecom", "Unknown", "B.T."]
        write_csv(self.register, ENGAGEMENT_HEADERS, [["01", "British Telecom", "Network"]])
        with patch("app.finding.assisted.find_expanded_matches", side_effect=RuntimeError("Search failed")):
            with self.assertRaisesRegex(RuntimeError, "Search failed"):
                finding.main(self.root, self.output, use_llm=True)

        expansion, = read_csv(self.expansion)
        self.assertEqual(json.loads(expansion["alternative_names"]), self.alternatives)
        self.assertEqual(json.loads(expansion["search_names"]), ["bt", "british telecom"])

        finding.main(self.root, self.output, use_llm=True)
        self.assertEqual(self.calls, [("BT", "expand"), ("BT", "filter")])
        self.assertEqual(read_csv(self.expansion), [expansion])
        candidate, = read_csv(self.output)
        self.assertEqual(candidate["ENGAGEMENT_ID"], "01")
        self.assertEqual(candidate["standardised_supplier_name"], "bt")
        review, = read_csv(self.review)
        self.assertEqual(review["matched_query"], "british telecom")
        self.assertEqual(review["query_source"], "SUGGESTED")

    def test_filter_reuses_ranked_pending_matches_and_the_winning_source_row(self):
        rows = [["001", "BT UK", "Weaker duplicate"], ["002", "BT Dental", "Excluded"]]
        rows.extend([[str(i), "BT London", "Network"] for i in range(3, 145)])
        rows.append(["001", "BT", "Exact match"])
        write_csv(self.register, ENGAGEMENT_HEADERS, rows)
        self.fail_on_call = 2
        with self.assertRaisesRegex(RuntimeError, "Interrupted model request"):
            finding.main(self.root, self.output, use_llm=True)

        expansion, = read_csv(self.expansion)
        self.assertEqual(json.loads(expansion["alternative_names"]), [])
        self.assertEqual(json.loads(expansion["search_names"]), ["bt"])
        pending = read_csv(self.review)
        self.assertEqual(pending, self.saved_review)
        ids = ["001", "002"] + [str(i) for i in range(3, 141)]
        self.assertEqual([row["ENGAGEMENT_ID"] for row in pending], ids)
        self.assertEqual([row["filter_decision"] for row in pending], ["PENDING"] * 140)

        with patch("app.finding.assisted.find_expanded_matches", side_effect=AssertionError("Repeated search")):
            finding.main(self.root, self.output, use_llm=True)
        self.assertEqual(self.calls, [("BT", "expand"), ("BT", "filter"), ("BT", "filter")])
        decisions = read_csv(self.review)
        self.assertEqual([row["ENGAGEMENT_ID"] for row in decisions], ids)
        self.assertEqual([row["filter_decision"] for row in decisions], ["KEPT", "EXCLUDED"] + ["KEPT"] * 138)
        candidates = read_csv(self.output)
        self.assertEqual([row["ENGAGEMENT_ID"] for row in candidates], ["001"] + ids[2:])
        self.assertEqual(candidates[0]["ENGAGEMENT_DESCRIPTION_TEXT"], "Exact match")
        self.assertEqual(candidates[0]["match_type"], "EXACT")

    def test_completed_incidents_are_saved_before_the_next_request_and_never_duplicated(self):
        write_csv(self.incidents, INCIDENT_HEADERS, [["001", "SUPPLIER", "BT"], ["002", "SUPPLIER", "IBM"]])
        write_csv(self.register, ENGAGEMENT_HEADERS, [["01", "BT", "Network"], ["02", "IBM", "Hosting"]])
        self.fail_on_call = 3
        with self.assertRaisesRegex(RuntimeError, "Interrupted model request"):
            finding.main(self.root, self.output, use_llm=True)

        first, = read_csv(self.output)
        self.assertEqual([first], self.saved_candidates)
        self.assertEqual(first["incident_id"], "001")
        review, = read_csv(self.review)
        self.assertEqual([review], self.saved_review)
        self.assertEqual(review["filter_decision"], "KEPT")

        finding.main(self.root, self.output, use_llm=True)
        finding.main(self.root, self.output, use_llm=True)
        self.assertEqual(self.calls, [
            ("BT", "expand"), ("BT", "filter"), ("IBM", "expand"), ("IBM", "expand"), ("IBM", "filter"),
        ])
        for path in (self.expansion, self.review, self.output):
            self.assertEqual([row["incident_id"] for row in read_csv(path)], ["001", "002"])
        self.assertEqual(read_csv(self.output)[0], first)

    def test_changed_register_needs_an_explicit_restart(self):
        finding.main(self.root, self.output, use_llm=True)
        write_csv(self.register, ENGAGEMENT_HEADERS, [["02", "BT London", "New network"]])
        with self.assertRaisesRegex(ValueError, "--restart"):
            finding.main(self.root, self.output, use_llm=True)
        self.assertEqual(self.calls, [("BT", "expand"), ("BT", "filter")])

        finding.main(self.root, self.output, use_llm=True, restart=True)
        self.assertEqual(self.calls, [("BT", "expand"), ("BT", "filter")] * 2)
        for path in (self.review, self.output):
            row, = read_csv(path)
            self.assertEqual(row["ENGAGEMENT_ID"], "02")

    def test_resume_after_filter_and_interrupted_csv_write_uses_saved_decisions(self):
        write_csv(self.incidents, INCIDENT_HEADERS, [["001", "SUPPLIER", "IBM"], ["002", "SUPPLIER", "BT"]])
        write_csv(self.register, ENGAGEMENT_HEADERS, [
            ["01", "IBM", "A, B\nC"], ["02", "BT", "Zürich"], ["03", "BT Dental", "Supplier"]
        ])
        write_rows = progress.write_rows

        def fail_during_second_publish(run, key, rows, **options):
            if key == "candidates" and run["state"]["completed"] == 1:
                with self.output.open("ab") as stream:
                    stream.write(b'002,"interrupted')
                raise OSError("Output interrupted")
            write_rows(run, key, rows, **options)

        with patch.object(progress, "write_rows", side_effect=fail_during_second_publish):
            with self.assertRaisesRegex(OSError, "Output interrupted"):
                finding.main(self.root, self.output, use_llm=True)

        with patch("app.linking.llm_connection.llm_connection", side_effect=AssertionError("Repeated model call")):
            finding.main(self.root, self.output, use_llm=True)
            finding.main(self.root, self.output, use_llm=True)

        self.assertEqual(len(self.calls), 4)
        rows = read_csv(self.output)
        self.assertEqual([row["ENGAGEMENT_DESCRIPTION_TEXT"] for row in rows], ["A, B\nC", "Zürich"])
        self.assertEqual([row["filter_decision"] for row in read_csv(self.review)], ["KEPT", "KEPT", "EXCLUDED"])
        self.assertEqual(len(read_csv(self.expansion)), 2)

    def test_failed_restart_can_continue_without_reusing_the_old_complete_marker(self):
        finding.main(self.root, self.output, use_llm=True)
        self.fail_on_call = 3
        with self.assertRaisesRegex(RuntimeError, "Interrupted model request"):
            finding.main(self.root, self.output, use_llm=True, restart=True)

        self.fail_on_call = 5
        with self.assertRaisesRegex(RuntimeError, "Interrupted model request"):
            finding.main(self.root, self.output, use_llm=True)
        pending = self.root / "engagement_candidates_review_pending.csv"
        self.assertEqual(read_csv(pending)[0]["filter_decision"], "PENDING")
        self.assertEqual(read_csv(self.review)[0]["filter_decision"], "KEPT")
        with patch.object(finding, "save_incident", side_effect=PermissionError("File locked")):
            with self.assertRaisesRegex(PermissionError, "File locked"):
                finding.main(self.root, self.output, use_llm=True)
        finding.main(self.root, self.output, use_llm=True)
        self.assertFalse(pending.exists())
        self.assertEqual(len(self.calls), 6)
        self.assertEqual(len(read_csv(self.output)), 1)

    def test_altered_completed_output_and_damaged_checkpoint_do_not_trigger_new_calls(self):
        finding.main(self.root, self.output, use_llm=True)
        original = self.output.read_bytes()
        self.output.write_bytes(original.replace(b"Network", b"Changed"))
        with self.assertRaisesRegex(ValueError, "--restart"):
            finding.main(self.root, self.output, use_llm=True)
        self.output.write_bytes(original)
        checkpoint = self.root / "engagement_candidates_progress.csv"
        checkpoint.write_bytes(checkpoint.read_bytes().replace(b"COMPLETE", b"EXPANDED"))
        with self.assertRaisesRegex(ValueError, "--restart"):
            finding.main(self.root, self.output, use_llm=True)
        self.assertEqual(len(self.calls), 2)
