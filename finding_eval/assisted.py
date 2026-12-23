"""Measure the same reviewed engagement IDs before and after supplier filtering."""

from collections import Counter
from pathlib import Path

import finding
from app.finding.read_files import read_table
from app.finding.save_csv import REVIEW_HEADERS, candidate_headers, save_csv


PAIR_HEADERS = ["incident_id", "engagement_id"]
SUMMARY_HEADERS = [
    "incident_id", "expected", "found_before", "found_after", "recall_before", "recall_after",
    "candidates_before", "candidates_after", "reduction", "correct_removed",
]
DETAIL_HEADERS = [
    *PAIR_HEADERS, "status_before", "status_after", "filter_decision", "supplier_number",
    "matched_query", "found_name_in_source", "match_type",
]


def read_pairs(path):
    headers, rows = read_table(path, PAIR_HEADERS)
    if headers != PAIR_HEADERS:
        raise ValueError(f"{path.name} must have exactly these headers: incident_id,engagement_id")
    pairs = []
    seen = set()
    for row in rows:
        pair = (row["incident_id"].strip(), row["engagement_id"].strip())
        if not all(pair):
            raise ValueError(f"Provide both IDs for each pair in {path.name}.")
        if pair in seen:
            raise ValueError(f"Duplicate pair in {path.name}: {pair}.")
        seen.add(pair)
        pairs.append(pair)
    if not pairs:
        raise ValueError(f"Add at least one reviewed incident and engagement pair to {path}.")
    return pairs


def run_review(input_dir, expected):
    """Search the full register once per reviewed incident using the production code."""
    from app.finding.assisted import run_assisted

    columns = finding.read_columns(finding.COLUMNS)
    fields = columns["incident"]
    identifier = fields["identifier"]
    headers, incidents = finding.read_incidents(input_dir, fields)
    if identifier not in headers:
        raise ValueError(f"CLASSIFIED_INCIDENTS.csv is missing column {identifier}.")
    incidents = [row for row in incidents if row[identifier].strip() in expected]
    incidents = finding.select_incidents(incidents, fields["classification"], fields["supplier"])
    missing = set(expected).difference(row[identifier].strip() for row in incidents)
    if missing:
        raise ValueError("Missing or ineligible supplier incidents: " + ", ".join(sorted(missing)))
    incidents = finding.clean_incidents(incidents, fields["supplier"])

    register_headers, rows = finding.read_suppliers(input_dir, columns["engagement"])
    candidate_headers(headers, register_headers, columns["candidate"])
    suppliers = finding.clean_suppliers(rows, columns["engagement"]["search_columns_eng"])
    _, review = run_assisted(incidents, suppliers, register_headers, columns)
    return [dict(zip(REVIEW_HEADERS, row)) for row in review]


def index_review(rows, expected):
    """Count each distinct candidate once, including candidates outside the positive list."""
    candidates = {}
    empty = set()
    before = Counter()
    after = Counter()
    for row in rows:
        incident = row["incident_id"].strip()
        if incident not in expected:
            continue
        engagement = (row["ENGAGEMENT_ID"] or "").strip()
        decision = row["filter_decision"]
        if decision in ("NO_MATCH", "INVALID_NAME"):
            if engagement or incident in empty or before[incident]:
                raise ValueError(f"Conflicting review rows for incident {incident}.")
            empty.add(incident)
            continue
        if decision not in ("KEPT", "EXCLUDED") or not engagement or incident in empty:
            raise ValueError(f"Invalid candidate or filter_decision for incident {incident}.")
        pair = (incident, engagement)
        if pair in candidates:
            raise ValueError(f"Duplicate candidate in review: {pair}.")
        candidates[pair] = row
        before[incident] += 1
        if decision == "KEPT":
            after[incident] += 1
    missing = set(expected).difference(before, empty)
    if missing:
        raise ValueError("Missing incidents in review: " + ", ".join(sorted(missing)))
    return candidates, before, after


def summary_row(incident, total, found, kept, before, after):
    reduction = f"{(before - after) / before:.2%}" if before else "N/A"
    return [incident, total, found, kept, f"{found / total:.2%}", f"{kept / total:.2%}",
            before, after, reduction, found - kept]


def evaluate_assisted(golden_file, input_dir, results_dir, *, review_file=None):
    pairs = read_pairs(Path(golden_file))
    expected = Counter(incident for incident, _ in pairs)
    if review_file is None:
        review = run_review(Path(input_dir), expected)
    else:
        _, review = read_table(Path(review_file), ["incident_id", "ENGAGEMENT_ID", "filter_decision"])

    candidates, before, after = index_review(review, expected)
    found = Counter()
    kept = Counter()
    details = []
    for incident, engagement in pairs:
        row = candidates.get((incident, engagement), {})
        decision = row.get("filter_decision", "")
        if row:
            found[incident] += 1
        if decision == "KEPT":
            kept[incident] += 1
        details.append([incident, engagement, "FOUND" if row else "MISSED",
                        "FOUND" if decision == "KEPT" else "MISSED", decision,
                        row.get("supplier_number"), row.get("matched_query"),
                        row.get("found_name_in_source"), row.get("match_type")])

    summary = [summary_row(key, total, found[key], kept[key], before[key], after[key])
               for key, total in expected.items()]
    overall = summary_row("Overall", len(pairs), sum(found.values()), sum(kept.values()),
                          sum(before.values()), sum(after.values()))
    summary.append(overall)
    folder = Path(results_dir)
    if review_file is None:
        save_csv(folder / "review.csv", REVIEW_HEADERS, ([row[k] for k in REVIEW_HEADERS] for row in review))
    save_csv(folder / "summary.csv", SUMMARY_HEADERS, summary)
    save_csv(folder / "details.csv", DETAIL_HEADERS, details)
    print(f"Recall {overall[4]} -> {overall[5]}. Candidates {overall[6]} -> {overall[7]}. "
          f"Reduction {overall[8]}. Correct engagements removed {overall[9]}. Reports saved to {folder}.")
