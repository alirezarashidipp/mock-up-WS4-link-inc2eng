import csv
import json
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from pydantic import ValidationError

import finding
import linking
from app.linking.schema import EngagementAssessment, LinkingRanking


EXPECTED_COLUMNS = [
    "incident_evidence_citation", "engagement_evidence_citation",
    "link_rationale", "link_decision", "link_rank", "link_rank_reason", "link_decision_confidence",
]
SOURCE_HEADERS = ["incident_id", "incident_description", "ENG.ENGAGEMENT_ID", "ENGAGEMENT_NAME", "extra"]


def write_csv(path, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        csv.writer(stream).writerows(rows)


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.reader(stream))


def candidate_rows(incident_id, count):
    return [[incident_id, "WAN outage", f"ENG{i}", "WAN", ""] for i in range(1, count + 1)]


def assessment(number, decision="NOT_LINKED"):
    return {
        "candidate_number": number,
        "incident_evidence_citation": [],
        "engagement_evidence_citation": [],
        "link_decision": decision,
        "link_rationale": "The documented service scope explains the decision.",
        "link_decision_confidence": "MEDIUM",
    }


class LinkingTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.input = Path(directory.name) / "candidates.csv"
        self.output = Path(directory.name) / "links.csv"
        self.client = Mock()
        connection = nullcontext((self.client, "offline-model", 0.1))
        connection_patch = patch.object(linking, "llm_connection", return_value=connection)
        self.connect = connection_patch.start()
        self.addCleanup(connection_patch.stop)

    def return_assessments(self, *responses, rankings=()):
        responses = iter(responses)
        rankings = iter(rankings)

        def parse(**request):
            if request["response_format"] is LinkingRanking:
                parsed = LinkingRanking(ranked=[
                    {"candidate_number": number, "link_rank_reason": reason}
                    for number, reason in next(rankings)
                ])
            else:
                parsed = request["response_format"](
                    assessments=next(responses)
                )
            message = SimpleNamespace(refusal=None, parsed=parsed)
            return SimpleNamespace(choices=[SimpleNamespace(message=message)])

        self.client.chat.completions.parse.side_effect = parse

    def test_linking_and_ranking_use_the_same_yaml_order(self):
        config_dir = self.input.parent
        for source in ("incident", "engagement"):
            name = f"{source}_columns.yml"
            (config_dir / name).write_bytes((linking.CONFIG_DIR / name).read_bytes())
        (config_dir / "linking_fields.yml").write_text(
            "incident_fields: [incident_description, incident_category]\n"
            "engagement_fields: [ENGAGEMENT_NAME, ENGAGEMENT_STATUS_NAME]\n",
            encoding="utf-8",
        )
        write_csv(self.input, [SOURCE_HEADERS, *candidate_rows("001", 2)])
        self.return_assessments([assessment(1, "LINKED"), assessment(2, "LINKED")],
                                rankings=[[(2, "Specific coverage."), (1, "Broader coverage.")]])
        linking.main(self.input, self.output, config_dir=config_dir)

        calls = self.client.chat.completions.parse.call_args_list
        self.assertEqual(len(calls), 2)
        for call in calls:
            payload = json.loads(call.kwargs["messages"][1]["content"])
            self.assertEqual([item["column_name"] for item in payload["incident"]],
                             ["incident_description", "incident_category"])
            columns = ["ENGAGEMENT_NAME", "ENGAGEMENT_STATUS_NAME"]
            self.assertEqual(list(payload["field_definitions"]["engagement"]), columns)
            self.assertEqual(payload["engagements"]["columns"], ["candidate_number", *columns])
            self.assertEqual(payload["engagements"]["rows"], [[1, "WAN", None], [2, "WAN", None]])

    def test_reader_returns_headers_and_raw_rows(self):
        note = "First line, with a comma\n" + "x" * 150_000
        headers = ["reference", "note"]
        rows = [["0007", note], [], ["0008", ""]]
        write_csv(self.input, [headers, *rows])
        self.assertEqual(linking.read_candidates(self.input), (headers, rows))

    def test_decisions_follow_candidate_number_and_original_rows(self):
        incident = "WAN outage at a branch. Monitoring raised an alert."
        network = ["001", incident, "01", "WAN", "first, row"]
        monitoring = ["001", incident, "02", "Monitoring", "first copy"]
        regional = ["001", incident, "03", "Regional WAN", ""]
        other = ["002", "Supplier mentioned", "04", "Other", ""]
        source = [network, other, monitoring, [""] * len(SOURCE_HEADERS),
                  monitoring[:-1] + ["second copy"], regional]
        write_csv(self.input, [SOURCE_HEADERS, *source])
        affected = assessment(1, "LINKED")
        affected["incident_evidence_citation"] = ["incident_description"]
        affected["engagement_evidence_citation"] = ["ENGAGEMENT_NAME"]
        self.return_assessments(
            [assessment(3, "POSSIBLY_LINKED"), assessment(2, "NOT_LINKED"), affected],
            [assessment(1, "INSUFFICIENT_EVIDENCE")],
        )

        linking.main(self.input, self.output)
        linking.main(self.input, self.output)

        rows = read_csv(self.output)
        self.assertEqual(rows[0], SOURCE_HEADERS + EXPECTED_COLUMNS)
        self.assertEqual([row[:len(SOURCE_HEADERS)] for row in rows[1:]], source)
        decision_index = rows[0].index("link_decision")
        self.assertEqual([row[decision_index] for row in rows[1:]],
                         ["LINKED", "INSUFFICIENT_EVIDENCE", "NOT_LINKED", "", "NOT_LINKED", "POSSIBLY_LINKED"])
        self.assertEqual(rows[3][len(SOURCE_HEADERS):], rows[5][len(SOURCE_HEADERS):])
        self.assertEqual(rows[4][len(SOURCE_HEADERS):], [""] * len(EXPECTED_COLUMNS))
        calls = self.client.chat.completions.parse.call_args_list
        self.assertEqual(len(calls), 2)
        self.assertEqual(rows[1][rows[0].index("link_rank")], "Rank 1")
        payload = json.loads(calls[0].kwargs["messages"][1]["content"])
        self.assertEqual(list(payload), ["incident", "field_definitions", "engagements"])
        definitions = linking.read_definitions()
        source_incident = {"incident_id": "001", "incident_description": incident}
        expected_fields = [
            {"column_name": name, "definition": definitions["incident"][name], "value": source_incident.get(name)}
            for name in definitions["incident"]
        ]
        self.assertEqual(payload["incident"], expected_fields)
        self.assertEqual(payload["field_definitions"], {"engagement": definitions["engagement"]})
        empty_fields = [None] * (len(definitions["engagement"]) - 2)
        self.assertEqual(payload["engagements"], {
            "columns": ["candidate_number", *definitions["engagement"]],
            "rows": [
                [1, "01", "WAN", *empty_fields],
                [2, "02", "Monitoring", *empty_fields],
                [3, "03", "Regional WAN", *empty_fields],
            ],
        })
        self.connect.assert_called_once()

    def test_request_maps_all_38_engagement_fields_in_register_order(self):
        fields = [
            "ENGAGEMENT_ID", "ENGAGEMENT_NAME", "ENGAGEMENT_DESCRIPTION_TEXT", "ENGAGEMENT_STATUS_NAME",
            "THIRD_PARTY_ID", "COUPA_THIRD_PARTY_ID", "THIRD_PARTY_NAME", "THIRD_PARTY_NORMALISED_NAME",
            "THIRD_PARTY_TYPE_NAME", "CONTRACT_REFERENCE_NUM_TEXT", "CONTRACT_ID", "HUB_SITE_NAME",
            "SOURCE_SERVICE_CATEGORY_NAME", "SERVICE_CATEGORY_L1_NAME", "SERVICE_CATEGORY_L2_NAME",
            "SERVICE_CATEGORY_L3_NAME", "ENGAGEMENT_CLASSIFICATION_LEVEL_NAME", "ENGAGEMENT_COVERAGE_TYPE_NAME",
            "MANAGING_BGI_NAME", "MANAGING_BGI_L1_NAME", "MANAGING_BGI_L2_NAME", "MANAGING_BGI_L3_NAME",
            "MANAGING_BGI_L4_NAME", "MANAGING_BGI_L5_NAME",
            "CONSUMING_BGI_DISTINCT_L1_NAME_LIST_TEXT", "CONSUMING_BGI_DISTINCT_L2_NAME_LIST_TEXT",
            "CONSUMING_BGI_DISTINCT_L3_NAME_LIST_TEXT", "CONSUMING_BGI_DISTINCT_L4_NAME_LIST_TEXT",
            "CONSUMING_BGI_DISTINCT_L5_NAME_LIST_TEXT", "CONTRACTS_DETAIL_CONTRACT_NAME",
            "CONTRACTS_DETAIL_CONTRACT_DESC", "CONTRACTS_DETAIL_COMMODITY_CODE", "CONTRACTS_DETAIL_COMMODITY_NAME",
            "CONTRACTS_DETAIL_PROCUREMENT_CATEGORY_L0_TEXT", "CONTRACTS_DETAIL_PROCUREMENT_CATEGORY_L1_TEXT",
            "CONTRACTS_DETAIL_PROCUREMENT_CATEGORY_L2_TEXT", "CONTRACTS_DETAIL_PROCUREMENT_CATEGORY_L3_TEXT",
            "ENGAGEMENT_EXECUTED_DATE",
        ]
        # Reverse the CSV column order to exercise lookup by header.
        source = [["incident_id", *reversed(fields)]]
        expected_rows = []
        for number in range(1, 6):
            values = [f"{field}-{number}" for field in fields]
            source.append(["001", *reversed(values)])
            expected_rows.append([number, *values])
        write_csv(self.input, source)
        self.return_assessments([assessment(number) for number in range(1, 6)])

        linking.main(self.input, self.output)

        request = self.client.chat.completions.parse
        request.assert_called_once()
        payload = json.loads(request.call_args.kwargs["messages"][1]["content"])
        definitions = payload["field_definitions"]["engagement"]
        self.assertEqual(list(definitions), fields)
        self.assertTrue(all(text.strip() for text in definitions.values()))
        self.assertEqual(payload["engagements"]["columns"], ["candidate_number", *fields])
        self.assertEqual(payload["engagements"]["rows"], expected_rows)

    def test_22_distinct_candidates_are_assessed_in_batches_of_twenty(self):
        source = candidate_rows("001", 22)
        source.append(source[20][:-1] + ["duplicate source row"])
        write_csv(self.input, [SOURCE_HEADERS, *source])
        expected_batches = [(0, 20), (20, 2)]
        responses = []
        for start, size in expected_batches:
            batch = []
            for number in range(size, 0, -1):
                result = assessment(number)
                result["link_rationale"] = f"Assessed ENG{start + number}."
                batch.append(result)
            responses.append(batch)
        self.return_assessments(*responses)

        linking.main(self.input, self.output)

        calls = self.client.chat.completions.parse.call_args_list
        self.assertEqual(len(calls), len(expected_batches))
        for call, (start, size) in zip(calls, expected_batches):
            payload = json.loads(call.kwargs["messages"][-1]["content"])
            expected = [[n, f"ENG{start + n}"] for n in range(1, size + 1)]
            self.assertEqual([row[:2] for row in payload["engagements"]["rows"]], expected)

        headers, *saved = read_csv(self.output)
        self.assertEqual([row[:len(SOURCE_HEADERS)] for row in saved], source)
        rationale = headers.index("link_rationale")
        self.assertEqual([row[rationale] for row in saved], [f"Assessed {row[2]}." for row in source])
        self.assertEqual(headers, SOURCE_HEADERS + EXPECTED_COLUMNS)
        self.assertEqual(len({call.kwargs["messages"][0]["content"] for call in calls}), 1)

    def test_single_link_across_30_engagements_needs_only_two_assessment_calls(self):
        source = candidate_rows("001", 30)
        source.append(source[-1].copy())
        write_csv(self.input, [SOURCE_HEADERS, *source])
        first_batch = [assessment(n) for n in range(1, 21)]
        second_batch = [assessment(n) for n in range(1, 11)]
        reason = "The contract covers repair of the affected WAN service."
        second_batch[-1] = assessment(10, "LINKED")
        second_batch[-1]["link_rationale"] = reason
        self.return_assessments(first_batch, second_batch)

        linking.main(self.input, self.output)
        linking.main(self.input, self.output)

        calls = self.client.chat.completions.parse.call_args_list
        sizes = [len(json.loads(call.kwargs["messages"][1]["content"])["engagements"]["rows"]) for call in calls]
        self.assertEqual(sizes, [20, 10])
        self.connect.assert_called_once()
        headers, *rows = read_csv(self.output)
        self.assertEqual([row[:len(SOURCE_HEADERS)] for row in rows], source)
        self.assertEqual([row[headers.index("link_rank")] for row in rows], [""] * 29 + ["Rank 1"] * 2)
        self.assertEqual([row[headers.index("link_rank_reason")] for row in rows], [""] * len(rows))
        self.assertEqual([row[headers.index("link_rationale")] for row in rows[-2:]], [reason, reason])

    def test_resume_requires_reasons_for_compared_links(self):
        source = candidate_rows("001", 2)
        write_csv(self.input, [SOURCE_HEADERS, *source])
        first = ["[]", "[]", "WAN repair", "LINKED", "Rank 1", "", "HIGH"]
        second = ["[]", "[]", "WAN support", "LINKED", "Rank 2", "Broader scope", "HIGH"]
        write_csv(self.output, [SOURCE_HEADERS + EXPECTED_COLUMNS, source[0] + first, source[1] + second])
        with self.assertRaisesRegex(ValueError, "Missing saved rank reason"):
            linking.main(self.input, self.output)
        self.connect.assert_not_called()

    def test_resume_converts_legacy_columns_without_reassessing_completed_rows(self):
        source = candidate_rows("001", 1)[0]
        write_csv(self.input, [SOURCE_HEADERS, source])
        old = ["incident_evidence_citation_strength", "engagement_evidence_citation_strength"]
        columns = EXPECTED_COLUMNS[:2] + old + EXPECTED_COLUMNS[2:]
        result = ["incident_description", "ENGAGEMENT_NAME", "Covered service", "LINKED", "Rank 1", "", "HIGH"]
        write_csv(self.output, [SOURCE_HEADERS + columns, source + result[:2] + ["STRONG", "MODERATE"] + result[2:]])
        linking.main(self.input, self.output)
        self.assertEqual(read_csv(self.output), [SOURCE_HEADERS + EXPECTED_COLUMNS, source + result])
        self.connect.assert_not_called()


    def test_failed_second_batch_leaves_whole_incident_pending_for_resume(self):
        complete = candidate_rows("001", 20)
        pending = candidate_rows("002", 21)
        write_csv(self.input, [SOURCE_HEADERS, *complete, *pending])
        full_batch = [assessment(n) for n in range(1, 21)]
        invalid = assessment(1, "LINKED")
        invalid["link_rationale"] = " "
        self.return_assessments(full_batch, full_batch, [invalid])

        with self.assertRaisesRegex(ValueError, "Missing link_rationale"):
            linking.main(self.input, self.output)

        headers, *saved = read_csv(self.output)
        decision = headers.index("link_decision")
        self.assertEqual([row[decision] for row in saved[:len(complete)]], ["NOT_LINKED"] * len(complete))
        self.assertEqual(saved[len(complete):], [row + [""] * len(EXPECTED_COLUMNS) for row in pending])
        self.assertEqual(self.client.chat.completions.parse.call_count, 3)

        self.return_assessments(full_batch, [assessment(1, "INSUFFICIENT_EVIDENCE")])
        linking.main(self.input, self.output)
        result = read_csv(self.output)[1:]
        self.assertEqual(result[:len(complete)], saved[:len(complete)])
        self.assertEqual([row[decision] for row in result[len(complete):]], ["NOT_LINKED"] * len(complete) + ["INSUFFICIENT_EVIDENCE"])
        self.assertEqual(self.client.chat.completions.parse.call_count, 5)

    def test_linked_accepts_empty_engagement_citations_and_blank_list_items(self):
        write_csv(self.input, [SOURCE_HEADERS, *candidate_rows("001", 2)])
        first = assessment(1, "LINKED")
        first["incident_evidence_citation"] = [" "]
        second = assessment(2, "LINKED")
        second["incident_evidence_citation"] = [" ", "incident_description", "incident_id", "incident_description"]
        second["engagement_evidence_citation"] = ["ENGAGEMENT_NAME", ""]
        self.return_assessments([first, second], rankings=[[(2, "Direct service coverage."), (1, "Broader scope.")]])

        linking.main(self.input, self.output)

        headers, *rows = read_csv(self.output)
        self.assertEqual([row[headers.index("link_decision")] for row in rows], ["LINKED", "LINKED"])
        self.assertEqual(rows[0][headers.index("incident_evidence_citation")], "[]")
        self.assertEqual(rows[0][headers.index("engagement_evidence_citation")], "[]")
        self.assertEqual(rows[1][headers.index("incident_evidence_citation")], "incident_description\nincident_id")
        self.assertEqual(rows[1][headers.index("engagement_evidence_citation")], "ENGAGEMENT_NAME")

    def test_citation_names_are_saved_without_matching_them_to_source_columns(self):
        source = candidate_rows("001", 2)
        source[1][3] = ""  # Only the first candidate has a populated ENGAGEMENT_NAME.
        write_csv(self.input, [SOURCE_HEADERS, *source])
        second = assessment(2, "LINKED")
        second["incident_evidence_citation"] = ["incident_description: WAN outage", "ENGAGEMENT_NAME"]
        second["engagement_evidence_citation"] = ["ENGAGEMENT_NAME", "unknown field"]
        self.return_assessments([second, assessment(1)])

        linking.main(self.input, self.output)
        linking.main(self.input, self.output)

        headers, first_row, second_row = read_csv(self.output)
        self.assertEqual(first_row[headers.index("engagement_evidence_citation")], "[]")
        self.assertEqual(second_row[headers.index("incident_evidence_citation")],
                         "incident_description: WAN outage\nENGAGEMENT_NAME")
        self.assertEqual(second_row[headers.index("engagement_evidence_citation")],
                         "ENGAGEMENT_NAME\nunknown field")
        self.assertEqual(second_row[headers.index("link_rank")], "Rank 1")
        self.connect.assert_called_once()

    def test_resume_accepts_existing_citation_text_without_rewriting_output(self):
        source = candidate_rows("001", 1)[0]
        write_csv(self.input, [SOURCE_HEADERS, source])
        saved = ["incident_description: WAN outage", "[]", "Limited scope", "NOT_LINKED", "", "", "LOW"]
        original = [SOURCE_HEADERS + EXPECTED_COLUMNS, source + saved]
        write_csv(self.output, original)

        linking.main(self.input, self.output)

        self.assertEqual(read_csv(self.output), original)
        self.connect.assert_not_called()

    def test_linked_without_citations_is_ranked_saved_and_skipped_on_resume(self):
        write_csv(self.input, [SOURCE_HEADERS, *candidate_rows("001", 3)])
        empty = assessment(1, "LINKED")
        missing = assessment(2, "LINKED")
        null = assessment(3, "LINKED")
        for field in ("incident_evidence_citation", "engagement_evidence_citation"):
            del missing[field]
            null[field] = None
        self.return_assessments([empty, missing, null], rankings=[[
            (2, "The contract covers the affected router."),
            (1, "The scope includes branch WAN."),
            (3, "The service covers the region."),
        ]])

        linking.main(self.input, self.output)
        linking.main(self.input, self.output)

        headers, *rows = read_csv(self.output)
        self.assertEqual([row[headers.index("link_rank")] for row in rows], ["Rank 2", "Rank 1", "Rank 3"])
        for row in rows:
            self.assertEqual(row[headers.index("link_decision")], "LINKED")
            self.assertEqual(row[headers.index("incident_evidence_citation")], "[]")
            self.assertEqual(row[headers.index("engagement_evidence_citation")], "[]")
        self.assertEqual(self.client.chat.completions.parse.call_count, 2)
        self.connect.assert_called_once()

    def test_incident_top_three_cross_batch_boundaries_and_preserve_original_rows(self):
        source = candidate_rows("001", 24)
        source.append(source[-1].copy())
        write_csv(self.input, [SOURCE_HEADERS, *source])
        decisions = []
        for number in range(24):
            candidate = assessment(number % 20 + 1, "NOT_LINKED" if number == 1 else "LINKED")
            candidate["incident_evidence_citation"] = ["incident_description"]
            decisions.append(candidate)
        self.return_assessments(decisions[:20], decisions[20:], rankings=[
            [(20, "Specific component."), (2, "Explicit service."), (1, "Regional coverage.")],
            [(6, "Direct repair record."), (3, "Specific component."), (2, "Explicit service.")],
        ])

        linking.main(self.input, self.output)
        linking.main(self.input, self.output)
        calls = self.client.chat.completions.parse.call_args_list
        self.assertEqual(len(calls), 4)
        for call, ids in zip(calls[2:], [[1, *range(3, 22)], [1, 3, 21, 22, 23, 24]]):
            payload = json.loads(call.kwargs["messages"][1]["content"])
            self.assertEqual([row[1] for row in payload["engagements"]["rows"]], [f"ENG{i}" for i in ids])
        headers, *rows = read_csv(self.output)
        winners = {"ENG24": ("Rank 1", "Direct repair record."), "ENG21": ("Rank 2", "Specific component."),
                   "ENG3": ("Rank 3", "Explicit service.")}
        self.assertEqual([row[:len(SOURCE_HEADERS)] for row in rows], source)
        for row in rows:
            rank = row[headers.index("link_rank")]
            reason = row[headers.index("link_rank_reason")]
            self.assertEqual((rank, reason), winners.get(row[2], ("", "")))

    def test_invalid_ranking_never_commits_a_partial_incident(self):
        source = candidate_rows("001", 2)
        write_csv(self.input, [SOURCE_HEADERS, *source])
        decisions = [assessment(1, "LINKED"), assessment(2, "LINKED")]
        for item in decisions:
            item["incident_evidence_citation"] = ["incident_description"]
        for ranking in [[(1, "Direct.")], [(1, "Direct."), (1, "Broader.")],
                        [(1, "Direct."), (3, "Broader.")], [(2, " "), (1, "Direct.")]]:
            with self.subTest(ranking=ranking):
                self.return_assessments(decisions, rankings=[ranking])
                with self.assertRaisesRegex(ValueError, "rank"):
                    linking.main(self.input, self.output)
                self.assertEqual(read_csv(self.output)[1:], [row + [""] * len(EXPECTED_COLUMNS) for row in source])

    def test_model_schema_accepts_the_current_fields_only(self):
        record = assessment(1)
        self.assertEqual(EngagementAssessment(**record).model_dump(), record)
        self.assertEqual(set(EngagementAssessment.model_json_schema()["properties"]), set(record))
        with self.assertRaises(ValidationError):
            EngagementAssessment(**record, extra_field="unexpected")

    def test_resume_requests_only_the_pending_incident(self):
        done = ["001", "WAN outage", "01", "WAN", ""]
        pending = ["002", "Supplier mentioned", "02", "Support", ""]
        write_csv(self.input, [SOURCE_HEADERS, done, pending])
        previous = ["[]", "[]", "Earlier rationale", "POSSIBLY_LINKED", "", "", "LOW"]
        write_csv(self.output, [SOURCE_HEADERS + EXPECTED_COLUMNS, done + previous,
                                pending + [""] * len(EXPECTED_COLUMNS)])
        self.return_assessments([assessment(1, "INSUFFICIENT_EVIDENCE")])

        linking.main(self.input, self.output)
        linking.main(self.input, self.output)

        request = self.client.chat.completions.parse
        request.assert_called_once()
        payload = json.loads(request.call_args.kwargs["messages"][1]["content"])
        values = {field["column_name"]: field["value"] for field in payload["incident"]}
        self.assertEqual(values["incident_id"], "002")
        headers, first, second = read_csv(self.output)
        self.assertEqual(headers, SOURCE_HEADERS + EXPECTED_COLUMNS)
        self.assertEqual(first, done + previous)
        self.assertEqual(second[headers.index("link_decision")], "INSUFFICIENT_EVIDENCE")

    def test_empty_input(self):
        write_csv(self.input, [SOURCE_HEADERS])
        linking.main(self.input, self.output)
        self.assertEqual(read_csv(self.output), [SOURCE_HEADERS + EXPECTED_COLUMNS])
        self.connect.assert_not_called()

    def test_finding_status_rows_keep_their_positions_and_only_matches_reach_the_model(self):
        input_dir = self.input.parent
        write_csv(input_dir / "CLASSIFIED_INCIDENTS.csv", [
            ["incident_id", "class", "classified_supplier_name", "ENGAGEMENT_ID"],
            ["001", "SUPPLIER", "Unlisted", "original incident value"],
            ["002", "SUPPLIER", "Microsoft", ""], ["003", "SUPPLIER", "Solutions Ltd", ""],
        ])
        write_csv(input_dir / "ENG_ALL.csv", [
            ["ENGAGEMENT_ID", "THIRD_PARTY_NAME", "THIRD_PARTY_NORMALISED_NAME", "finding_status", "CONTRACT_ID",
             "CONSUMING_BGI_DISTINCT_L1_NAME_LIST_TEXT", "MANAGING_BGI_L3_NAME", "CONSUMING_LEGAL_ENTITY_CODE_LIST",
             "MANAGING_BGI_L3_ID"],
            ["01", "Microsoft", "Microsift", "source value", "0007", "Retail;Operations", "Network Services", "LE01, LE02", "BGI-03"],
        ])
        finding.main(input_dir, self.input)
        headers, *source = read_csv(self.input)
        self.assertEqual([row[headers.index("finding_status")] for row in source],
                         ["NO_MATCH", "MATCHED", "INVALID_NAME"])
        self.assertEqual(source[1][headers.index("ENG.finding_status")], "source value")
        self.assertEqual(source[1][headers.index("fuzzy_similarity_pct")], "88.89")
        self.return_assessments([assessment(1)])
        linking.main(self.input, self.output)
        linking.main(self.input, self.output)

        result_header, before, assessed, after = read_csv(self.output)
        self.assertEqual(result_header, headers + EXPECTED_COLUMNS)
        self.assertEqual(before, source[0] + [""] * len(EXPECTED_COLUMNS))
        self.assertEqual(after, source[2] + [""] * len(EXPECTED_COLUMNS))
        self.assertEqual(assessed[:len(headers)], source[1])
        self.assertEqual(assessed[result_header.index("link_decision")], "NOT_LINKED")
        request = self.client.chat.completions.parse
        request.assert_called_once()
        payload = json.loads(request.call_args.kwargs["messages"][1]["content"])
        self.assertNotIn("fuzzy_similarity_pct", payload["incident"])
        table = payload["engagements"]
        self.assertEqual(len(table["rows"]), 1)
        sent = dict(zip(table["columns"], table["rows"][0]))
        self.assertEqual(sent["ENGAGEMENT_ID"], "01")
        self.assertEqual(sent["THIRD_PARTY_NAME"], "Microsoft")
        self.assertNotIn("fuzzy_similarity_pct", sent)
        self.assertEqual(sent["CONTRACT_ID"], "0007")
        self.assertEqual(sent["CONSUMING_BGI_DISTINCT_L1_NAME_LIST_TEXT"], "Retail;Operations")
        self.assertEqual(sent["MANAGING_BGI_L3_NAME"], "Network Services")
        self.assertIsNone(sent["CONTRACTS_DETAIL_COMMODITY_NAME"])
        self.assertNotIn("CONSUMING_LEGAL_ENTITY_CODE_LIST", sent)
        self.assertNotIn("MANAGING_BGI_L3_ID", sent)
        self.assertEqual(payload["field_definitions"]["engagement"]["CONTRACT_ID"],
                         "Unique identifier for the related contract.")

    def test_only_incident_status_rows_need_no_model_connection(self):
        headers = SOURCE_HEADERS + ["retrieval outcome"]
        source = [["001", "", "", "", "", "NO_MATCH"], ["002", "", "", "", "", "INVALID_NAME"]]
        write_csv(self.input, [headers, *source])
        linking.main(self.input, self.output, finding_status_column="retrieval outcome")
        self.assertEqual(read_csv(self.output), [
            headers + EXPECTED_COLUMNS, *[row + [""] * len(EXPECTED_COLUMNS) for row in source],
        ])
        self.connect.assert_not_called()

    def test_matched_row_still_requires_an_engagement_id(self):
        headers = SOURCE_HEADERS + ["finding_status"]
        write_csv(self.input, [headers, ["001", "WAN outage", "", "", "", "MATCHED"]])
        with self.assertRaisesRegex(ValueError, "ENGAGEMENT_ID"):
            linking.main(self.input, self.output)
        self.connect.assert_not_called()

    def test_physical_blank_lines_keep_their_positions_on_resume(self):
        record = ["001", "Supplier mentioned", "01", "Service", ""]
        write_csv(self.input, [SOURCE_HEADERS, [], record, []])
        self.return_assessments([assessment(1, "INSUFFICIENT_EVIDENCE")])
        linking.main(self.input, self.output)
        linking.main(self.input, self.output)
        headers, before, assessed, after = read_csv(self.output)
        self.assertEqual(before, [""] * len(headers))
        self.assertEqual(after, before)
        self.assertEqual(assessed[:len(SOURCE_HEADERS)], record)
        self.client.chat.completions.parse.assert_called_once()

    def test_assessment_columns_are_reserved(self):
        write_csv(self.input, [SOURCE_HEADERS + ["link_decision"]])
        with self.assertRaisesRegex(ValueError, "linking output column"):
            linking.main(self.input, self.output)
        self.assertFalse(self.output.exists())

    def test_invalid_candidate_numbers_leave_the_whole_incident_pending(self):
        source = [["001", "WAN outage", "01", "WAN", ""], ["001", "WAN outage", "02", "Monitoring", ""]]
        write_csv(self.input, [SOURCE_HEADERS, *source])
        for numbers in ([1], [1, 1], [1, 3]):
            with self.subTest(numbers=numbers):
                self.return_assessments([assessment(number) for number in numbers])
                with self.assertRaisesRegex(ValueError, "candidate"):
                    linking.main(self.input, self.output)
                self.assertEqual(read_csv(self.output)[1:], [row + [""] * len(EXPECTED_COLUMNS) for row in source])

    def test_resume_rejects_an_unexpected_header_before_writing(self):
        write_csv(self.input, [SOURCE_HEADERS])
        original = [SOURCE_HEADERS + EXPECTED_COLUMNS + ["unexpected_column"]]
        write_csv(self.output, original)
        with self.assertRaisesRegex(ValueError, "different headers"):
            linking.main(self.input, self.output)
        self.assertEqual(read_csv(self.output), original)
        self.connect.assert_not_called()

    def test_completed_pending_snapshot_is_recovered_before_a_request(self):
        source = ["001", "WAN outage", "01", "WAN", ""]
        write_csv(self.input, [SOURCE_HEADERS, source])
        columns = SOURCE_HEADERS + EXPECTED_COLUMNS
        completed = ["", "", "Covered service", "LINKED", "Rank 1", "", "HIGH"]
        pending = self.output.with_suffix(".csv.pending")
        write_csv(self.output, [columns, source + [""] * len(EXPECTED_COLUMNS)])
        write_csv(pending, [columns, source + completed[:-2] + ["Covered service", "HIGH"]])
        linking.main(self.input, self.output)
        self.assertEqual(read_csv(self.output), [columns, source + completed])
        self.assertFalse(pending.exists())
        self.connect.assert_not_called()

    def test_invalid_pending_decision_preserves_the_existing_output(self):
        source = ["001", "WAN outage", "01", "WAN", ""]
        write_csv(self.input, [SOURCE_HEADERS, source])
        columns = SOURCE_HEADERS + EXPECTED_COLUMNS
        original = [columns, source + [""] * len(EXPECTED_COLUMNS)]
        write_csv(self.output, original)
        invalid = ["[]", "[]", "Limited scope", "typo", "", "", "LOW"]
        pending = self.output.with_suffix(".csv.pending")
        write_csv(pending, [columns, source + invalid])
        with self.assertRaisesRegex(ValueError, "Invalid saved decision"):
            linking.main(self.input, self.output)
        self.assertEqual(read_csv(self.output), original)
        self.assertTrue(pending.exists())
        self.connect.assert_not_called()
