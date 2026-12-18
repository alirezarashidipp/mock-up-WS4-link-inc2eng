"""Measure how many reviewed incident and engagement pairs Linking confirms."""

import csv
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path
from typing import get_args

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from app.finding.clean_incidents import clean_incidents
from app.finding.read_files import read_table
from app.finding.replace_names import read_replacements, replace_incident_names
from app.linking.decision import request_decision
from app.linking.llm_connection import llm_connection
from app.linking.read_instructions import read_definitions, read_prompt
from app.linking.save_results import save_progress
from app.linking.schema import LinkDecision


GOLDEN_FILE = HERE / "golden_source.csv"
INPUT = ROOT / "data/input"
RESULTS = HERE / "results"
GOLDEN_COLUMNS = ["incident_id", "engagement_id"]
DETAIL_COLUMNS = [*GOLDEN_COLUMNS, "model_decision", "confidence", "status", "link_rationale"]


def read_expected_links(path):
    pairs = []
    seen = set()
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        if next(reader, None) != GOLDEN_COLUMNS:
            raise ValueError(f"{path.name} must have exactly these headers: incident_id,engagement_id")
        for row in reader:
            if not row:
                continue
            if len(row) != 2 or not row[0].strip() or not row[1].strip():
                raise ValueError(f"{path.name} line {reader.line_num} requires both IDs.")
            pair = (row[0].strip(), row[1].strip())
            if pair in seen:
                raise ValueError(f"Duplicate pair in {path.name} line {reader.line_num}: {pair}.")
            seen.add(pair)
            pairs.append(pair)

    if not pairs:
        raise ValueError(f"Add at least one reviewed incident and engagement pair to {path}.")
    return pairs


def read_engagement_rows(path, expected_ids):
    """Identify a vertical register even when ENGAGEMENT_ID is the top-left cell."""
    required = ["ENGAGEMENT_ID"]
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        first = next(reader, [])
        if first and first[0] == "ENGAGEMENT_ID" and any(value.strip() in expected_ids for value in first[1:]):
            # A second field tells the shared reader which axis holds the headers.
            for row in reader:
                if any(row):
                    required.append(row[0])
                    break
            else:
                return [{"ENGAGEMENT_ID": value} for value in first[1:]]
    _, rows = read_table(path, required, allow_vertical_headers=True)
    return rows


def select_records(rows, filename, id_column, expected_ids, fields):
    """Resolve all requested IDs before opening a provider connection."""
    records = {}
    for row in rows:
        identifier = (row[id_column] or "").strip()
        if identifier not in expected_ids:
            continue
        record = {field: row.get(field) for field in fields}
        if identifier in records and records[identifier] != record:
            raise ValueError(f"Conflicting records for {id_column} {identifier} in {filename}.")
        records[identifier] = record

    missing = expected_ids.difference(records)
    if missing:
        raise ValueError(f"Missing {id_column} in {filename}: " + ", ".join(sorted(missing)))
    return records


def read_incidents(path, incident_ids, fields):
    """Keep the raw supplier locally when only the derived name is requested."""
    local_fields = list(fields)
    if "standardised_supplier_name" in fields and "classified_supplier_name" not in fields:
        local_fields.append("classified_supplier_name")
    _, rows = read_table(path, ["incident_id"])
    incidents = select_records(rows, path.name, "incident_id", incident_ids, local_fields)
    if "standardised_supplier_name" not in fields:
        return incidents

    missing = []
    for incident in incidents.values():
        supplier = incident.get("classified_supplier_name") or ""
        standardised = incident.get("standardised_supplier_name") or ""
        if supplier.strip() and not standardised.strip():
            missing.append(incident)
    if missing:
        replacements = read_replacements(ROOT / "config/supplier_aliases.yml")
        cleaned = clean_incidents(missing, "classified_supplier_name")
        for incident, name in replace_incident_names(cleaned, replacements):
            incident["standardised_supplier_name"] = name
    return incidents


def read_engagements(path, engagement_ids, fields):
    rows = read_engagement_rows(path, engagement_ids)
    return select_records(rows, path.name, "ENGAGEMENT_ID", engagement_ids, fields)


def read_completed_links(path, groups):
    pending = path.with_name(path.name + ".pending")
    if pending.exists():
        pending.replace(path)
    if not path.exists():
        return {}

    headers, rows = read_table(path, DETAIL_COLUMNS)
    if headers != DETAIL_COLUMNS:
        raise ValueError(f"Unexpected evaluation columns in {path}.")
    completed = {}
    for row in rows:
        pair = (row["incident_id"], row["engagement_id"])
        expected_ids = groups.get(row["incident_id"], [])
        decision = row["model_decision"]
        status = "FOUND" if decision == "LINKED" else "MISSED"
        if row["engagement_id"] not in expected_ids or pair in completed or decision not in get_args(LinkDecision):
            raise ValueError(f"Invalid saved evaluation for {pair} in {path}.")
        valid_confidence = row["confidence"] in ("LOW", "MEDIUM", "HIGH")
        if row["status"] != status or not valid_confidence or not row["link_rationale"].strip():
            raise ValueError(f"Incomplete saved evaluation for {pair} in {path}.")
        completed[pair] = row
    return completed


def detail_row(incident_id, engagement_id, assessment):
    decision = assessment["link_decision"]
    return {
        "incident_id": incident_id,
        "engagement_id": engagement_id,
        "model_decision": decision,
        "confidence": assessment["link_decision_confidence"],
        "status": "FOUND" if decision == "LINKED" else "MISSED",
        "link_rationale": assessment["link_rationale"],
    }


def save_details(path, details):
    rows = []
    for detail in details:
        rows.append([detail[column] for column in DETAIL_COLUMNS])
    save_progress(path, DETAIL_COLUMNS, rows)


def evaluate_links(groups, incidents, engagements, definitions, prompt, results_dir):
    with llm_connection() as (client, model, temperature):
        # An interrupted run is reusable only for the same inputs and model settings.
        inputs = [groups, incidents, engagements, definitions, prompt, model, temperature]
        digest = hashlib.sha256(json.dumps(inputs).encode("utf-8")).hexdigest()
        progress = results_dir / f"in_progress_{digest}.csv"
        completed = read_completed_links(progress, groups)

        for incident_id, engagement_ids in groups.items():
            if all((incident_id, engagement_id) in completed for engagement_id in engagement_ids):
                continue
            incident = incidents[incident_id]
            candidates = [engagements[engagement_id] for engagement_id in engagement_ids]
            assessments = request_decision(client, model, incident, candidates, definitions, prompt, temperature)
            for number, engagement_id in enumerate(engagement_ids, start=1):
                completed[incident_id, engagement_id] = detail_row(incident_id, engagement_id, assessments[number])
            save_details(progress, completed.values())
            print(f"Evaluated incident {incident_id}.", flush=True)
    return completed, progress


def summarize_links(details, incident_count):
    counts = Counter(row["model_decision"] for row in details)
    expected = len(details)
    found = counts["LINKED"]
    return [
        ["Total Incidents", incident_count],
        ["Expected Links", expected],
        ["LINKED", found],
        ["POSSIBLY_LINKED", counts["POSSIBLY_LINKED"]],
        ["NOT_LINKED", counts["NOT_LINKED"]],
        ["INSUFFICIENT_EVIDENCE", counts["INSUFFICIENT_EVIDENCE"]],
        ["Missed Links", expected - found],
        ["Recall", f"{found / expected:.2%}"],
    ]


def main(golden_file=GOLDEN_FILE, input_dir=INPUT, results_dir=RESULTS):
    input_dir = Path(input_dir)
    results_dir = Path(results_dir)
    # Incident work notes can exceed the CSV parser's default field size.
    csv.field_size_limit(max(csv.field_size_limit(), 2**31 - 1))
    pairs = read_expected_links(Path(golden_file))
    groups = {}
    for incident_id, engagement_id in pairs:
        groups.setdefault(incident_id, []).append(engagement_id)

    definitions = read_definitions()
    prompt = read_prompt(ROOT / "app/linking/prompt.yml")
    incidents = read_incidents(input_dir / "CLASSIFIED_INCIDENTS.csv", set(groups), definitions["incident"])
    engagement_ids = {engagement_id for _, engagement_id in pairs}
    engagements = read_engagements(input_dir / "ENG_ALL.csv", engagement_ids, definitions["engagement"])

    results_dir.mkdir(parents=True, exist_ok=True)
    completed, progress = evaluate_links(groups, incidents, engagements, definitions, prompt, results_dir)
    details = [completed[pair] for pair in pairs]
    summary = summarize_links(details, len(groups))
    save_details(results_dir / "details.csv", details)
    save_progress(results_dir / "summary.csv", ["metric", "value"], summary)
    progress.unlink()
    print(f"Evaluated {len(pairs)} expected links. Reports saved to {results_dir}.")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, csv.Error) as error:
        raise SystemExit(str(error)) from error
