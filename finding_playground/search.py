"""Run the project's Finding steps for one supplier, keeping inputs and results in memory."""

import csv
import io
from contextlib import nullcontext
from pathlib import Path

import finding
from app.finding.read_files import read_table
from app.finding.save_csv import REVIEW_HEADERS, candidate_headers


# Older clients can supply a short description for the source row. Neither model call receives it.
CONTEXT_FIELDS = ("incident_short_description", "incident_description",
                  "supplier_product_or_service", "problem_root_cause")


class ReferenceCSV:
    """Let Finding's path-based reader use a text stream already opened by the caller."""

    def __init__(self, stream, filename):
        path = Path(filename)
        self.stream = stream
        self.name = path.name
        self.suffix = path.suffix

    def open(self, *, encoding, newline):
        return nullcontext(self.stream)


def search_supplier(raw_name, reference, reference_name="ENG_ALL.csv", *, use_llm=False, context=None,
                    responder=None):
    if not isinstance(raw_name, str):
        raise ValueError("Enter a supplier name as text.")

    config = finding.read_columns(finding.COLUMNS)
    incident_fields = config["incident"]
    engagement_fields = config["engagement"]
    candidate_fields = config["candidate"]
    incident_id = incident_fields["identifier"]
    supplier_name = incident_fields["supplier"]
    classification = incident_fields["classification"]
    engagement_id = engagement_fields["identifier"]
    search_fields = engagement_fields["search_columns_eng"]

    incident = {incident_id: "EVAL-0001", classification: "SUPPLIER", supplier_name: raw_name}
    if use_llm:
        context = {} if context is None else context
        if not isinstance(context, dict) or any(field not in CONTEXT_FIELDS for field in context):
            raise ValueError("Use only the four supported incident context fields.")
        for field, value in context.items():
            if value is not None and not isinstance(value, str):
                raise ValueError(f"Enter {field} as text.")
            incident[field] = value if value and value.strip() else None
    incident_headers = list(incident)
    selected = finding.select_incidents([incident], classification, supplier_name)
    incidents = finding.clean_incidents(selected, supplier_name)

    source = ReferenceCSV(reference, reference_name)
    engagement_headers, engagements = read_table(
        source, [engagement_id], allow_vertical_headers=True, search_columns=search_fields
    )
    headers = candidate_headers(incident_headers, engagement_headers, candidate_fields)
    suppliers = finding.clean_suppliers(engagements, search_fields)
    calls = []
    review = []
    if use_llm:
        from app.finding.assisted import run_assisted

        rows, records = run_assisted(incidents, suppliers, engagement_headers, config,
                                     calls=calls, responder=responder)
        review = [dict(zip(REVIEW_HEADERS, row)) for row in records if row[-1] in ("KEPT", "EXCLUDED")]
    else:
        matches = finding.find_matches(incidents, suppliers, incident_id, engagement_id, engagement_headers)
        rows = finding.deduplicate_candidates(matches)

    # Display missing values as empty cells, as in the candidate CSV.
    rows = [["" if value is None else value for value in row] for row in rows]
    status = rows[0][-1] if rows else "SKIPPED"
    id_position = len(incident_headers) + engagement_headers.index(engagement_id)
    return {
        "mode": "llm" if use_llm else "offline",
        "calls": calls,
        "review": review,
        "supplier_name": raw_name,
        "search_name": incidents[0][1] if incidents else "",
        "status": status,
        "headers": headers,
        "rows": rows,
        "match_count": len(rows) if status == "MATCHED" else 0,
        "reference": source.name,
        "columns": {**candidate_fields, "id": headers[id_position]},
    }


def sample_search():
    """Run the matching and filtering steps on a fictional register with two fixed replies."""
    context = {
        "incident_description": "The London office lost connectivity on a British Telecom circuit.",
        "supplier_product_or_service": "Managed WAN connectivity",
        "problem_root_cause": "Fibre cut on the provider network",
    }
    groups = [
        ("British Telecom", 30),
        ("British Telecommunications", 25),
        ("BT Dental", 40),
        ("British Telecom Ireland", 15),
        ("BT Travel", 30),
    ]
    config = finding.read_columns(finding.COLUMNS)["engagement"]
    field = config["search_columns_eng"][0]
    stream = io.StringIO()
    writer = csv.writer(stream)
    writer.writerow([config["identifier"], field])
    number = 0
    for name, count in groups:
        for _ in range(count):
            number += 1
            writer.writerow([f"ENG-{number:04}", name])
    stream.seek(0)

    def respond(payload, schema):
        if "suppliers" not in payload:
            return schema(alternative_names=["British Telecom", "British Telecommunications"])
        keep = [int(name not in ("BT Dental", "BT Travel")) for _, name in payload["suppliers"]["rows"]]
        return schema(keep=keep)

    result = search_supplier("BT", stream, "BT sample.csv", use_llm=True, context=context, responder=respond)
    result["mode"] = "sample"
    return result
