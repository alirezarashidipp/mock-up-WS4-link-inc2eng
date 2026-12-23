"""Check which required supplier names survive Finding's candidate selection."""

import argparse
import csv
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
if __name__ == "__main__":
    sys.path.insert(0, str(HERE.parent))

import finding
from app.finding.save_csv import candidate_headers


GOLDEN_FILE = HERE / "golden_source.csv"
INPUT = finding.INPUT
RESULTS = HERE / "results"
SUMMARY_COLUMNS = ["input", "expected", "found", "missed", "recall", "total_candidates"]
DETAIL_COLUMNS = ["input", "must_be_found", "found_name_in_source", "status", "match_type", "position", "similarity"]


def name_key(name):
    """Compare original source values without removing punctuation or legal endings."""
    return " ".join(name.split()).casefold()


def read_expectations(path):
    expectations = []
    seen = set()
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        if next(reader, None) != ["input", "must_be_found"]:
            raise ValueError(f"{path.name} must have exactly these headers: input,must_be_found")

        for row in reader:
            if not row:
                continue
            if len(row) != 2 or not row[0].strip() or not row[1].strip():
                raise ValueError(f"{path.name} line {reader.line_num} needs a nonblank input and must_be_found.")
            query = row[0].strip()
            name = row[1]
            pair = (query, name_key(name))
            if pair in seen:
                raise ValueError(f"Duplicate expectation in {path.name} line {reader.line_num}: {query}, {name}")
            seen.add(pair)
            expectations.append((query, name))

    if not expectations:
        raise ValueError(f"Add at least one input and must_be_found row to {path.name} before evaluating.")
    return expectations


def index_matches(candidates, headers, fields):
    """Count every retained match and keep the first spelling and position of each name."""
    names = {}
    position = 0
    for values in candidates:
        row = dict(zip(headers, values))
        if row[fields["status"]] != "MATCHED":
            continue
        position += 1
        source_name = row[fields["source_value"]]
        key = name_key(source_name)
        if key in names:
            continue
        method = row[fields["method"]]
        similarity = row[fields["fuzzy_similarity_pct"]] if method == "FUZZY" else ""
        names[key] = (source_name, method, position, similarity)
    return names, position


def run_finding(queries, input_dir):
    columns = finding.read_columns(finding.COLUMNS)
    incident = columns["incident"]
    engagement = columns["engagement"]
    supplier_headers, rows = finding.read_suppliers(input_dir, engagement)
    suppliers = finding.clean_suppliers(rows, engagement["search_columns_eng"])
    incident_headers = [incident["identifier"], incident["classification"], incident["supplier"]]
    headers = candidate_headers(incident_headers, supplier_headers, columns["candidate"])

    matches_by_input = {}
    candidate_counts = {}
    for number, query in enumerate(queries, start=1):
        source = dict(zip(incident_headers, [str(number), "SUPPLIER", query]))
        selected = finding.select_incidents([source], incident["classification"], incident["supplier"])
        incidents = finding.clean_incidents(selected, incident["supplier"])
        matches = finding.find_matches(incidents, suppliers, incident["identifier"], engagement["identifier"],
                                       supplier_headers)
        candidates = finding.deduplicate_candidates(matches)
        names, count = index_matches(candidates, headers, columns["candidate"])
        matches_by_input[query] = names
        candidate_counts[query] = count
    return matches_by_input, candidate_counts


def compare_names(expectations, matches_by_input):
    details = []
    found = Counter()
    for query, name in expectations:
        match = matches_by_input[query].get(name_key(name))
        if match is None:
            details.append([query, name, "", "MISSED", "", "", ""])
        else:
            found[query] += 1
            source_name, method, position, similarity = match
            details.append([query, name, source_name, "FOUND", method, position, similarity])
    return details, found


def summary_row(query, expected, found, total_candidates):
    missed = expected - found
    recall = found / expected
    return [query, expected, found, missed, f"{recall:.2%}", total_candidates]


def write_csv(path, headers, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(headers)
        writer.writerows(rows)


def main(golden_file=GOLDEN_FILE, input_dir=INPUT, results_dir=RESULTS):
    expectations = read_expectations(Path(golden_file))
    expected = Counter(query for query, name in expectations)
    matches, candidate_counts = run_finding(expected.keys(), Path(input_dir))
    details, found = compare_names(expectations, matches)

    summary = []
    for query in expected:
        summary.append(summary_row(query, expected[query], found[query], candidate_counts[query]))
    total_found = sum(found.values())
    summary.append(summary_row("Overall", len(expectations), total_found, sum(candidate_counts.values())))

    results_dir = Path(results_dir)
    results_dir.mkdir(parents=True, exist_ok=True)
    write_csv(results_dir / "summary.csv", SUMMARY_COLUMNS, summary)
    write_csv(results_dir / "details.csv", DETAIL_COLUMNS, details)
    print(f"Found {total_found} of {len(expectations)} required names. Reports saved to {results_dir}.")


def run_cli():
    parser = argparse.ArgumentParser(description="Evaluate supplier name or engagement recall in Finding.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--llm", action="store_true", help="Run live assisted Finding on reviewed incidents.")
    mode.add_argument("--review", type=Path, help="Score an existing Finding review CSV without model calls.")
    mode.add_argument("--example", action="store_true", help="Score the included synthetic review offline.")
    parser.add_argument("--gold", type=Path, help="Override the selected mode's golden CSV.")
    args = parser.parse_args()
    if not args.llm and args.review is None and not args.example:
        main(args.gold or GOLDEN_FILE)
        return

    from finding_eval.assisted import evaluate_assisted

    if args.example:
        if args.gold:
            parser.error("--example uses its own reviewed pairs.")
        sample = HERE / "example"
        evaluate_assisted(sample / "gold.csv", INPUT, RESULTS / "example", review_file=sample / "review.csv")
    else:
        gold = args.gold or HERE / "golden_engagements.csv"
        folder = "assisted" if args.llm else "replay"
        evaluate_assisted(gold, INPUT, RESULTS / folder, review_file=args.review)


if __name__ == "__main__":
    try:
        run_cli()
    except (ValueError, OSError, csv.Error) as error:
        raise SystemExit(str(error)) from error
