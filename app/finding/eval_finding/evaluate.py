"""Evaluate the project's Finding results against expected engagement supplier names."""

import argparse
import sys
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
if __name__ == "__main__":
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(ROOT))
    sys.path.append(str(HERE / ".packages"))

import finding
from app.finding.read_files import read_table
from app.finding.save_csv import candidate_headers


def distinct_names(names):
    """Keep the first spelling of each name; ignore only case and whitespace."""
    distinct = {}
    for name in names:
        key = " ".join(name.split()).casefold()
        if key:
            distinct.setdefault(key, name)
    return distinct


def metrics(correct, extra, missed):
    expected = correct + missed
    found = correct + extra
    return {
        "expected": expected, "found": found, "correct": correct, "extra": extra, "missed": missed,
        "precision": correct / found if found else None,
        "recall": correct / expected if expected else None,
    }


def evaluate(expectations, engagement_file):
    config = finding.read_columns(finding.COLUMNS)
    incident = config["incident"]
    engagement = config["engagement"]
    candidate = config["candidate"]
    replacements = finding.read_replacements(finding.ALIASES)

    # Read and clean ENG_ALL once, exactly as for the batch Finding entry point.
    search_columns = engagement["search_columns_eng"]
    headers, records = read_table(Path(engagement_file), [engagement["identifier"]],
                                  allow_vertical_headers=True, search_columns=search_columns)
    suppliers = finding.clean_suppliers(records, search_columns)
    incident_headers = [incident["identifier"], incident["classification"], incident["supplier"]]
    columns = candidate_headers(incident_headers, headers, candidate)
    status_column = columns.index(candidate["status"])
    source_column = columns.index(candidate["source_value"])

    summaries = []
    details = []
    for number, (query, expected_values) in enumerate(expectations.items(), start=1):
        row = dict(zip(incident_headers, [str(number), "SUPPLIER", query]))
        selected = finding.select_incidents([row], incident["classification"], incident["supplier"])
        cleaned = finding.clean_incidents(selected, incident["supplier"])
        queries = finding.replace_incident_names(cleaned, replacements)
        matches = finding.find_matches(queries, suppliers, incident["identifier"], engagement["identifier"], headers)
        candidates = finding.deduplicate_candidates(matches)
        found = distinct_names(r[source_column] for r in candidates if r[status_column] == "MATCHED")
        expected = distinct_names(expected_values)

        for key, name in found.items():
            result = "TRUE_POSITIVE" if key in expected else "FALSE_POSITIVE"
            details.append({"query": query, "name": name, "result": result})
        for key, name in expected.items():
            if key not in found:
                details.append({"query": query, "name": name, "result": "FALSE_NEGATIVE"})

        correct = len(found.keys() & expected.keys())
        counts = metrics(correct, len(found) - correct, len(expected) - correct)
        summaries.append({"query": query, **counts})

    totals = metrics(sum(s["correct"] for s in summaries), sum(s["extra"] for s in summaries),
                     sum(s["missed"] for s in summaries))
    return summaries, details, totals


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=HERE / "finding_expectations.xlsx",
                        help="Excel workbook with expected supplier names.")
    parser.add_argument("--eng-all", type=Path, default=finding.INPUT / "ENG_ALL.csv",
                        help="Engagement reference CSV (default: data/input/ENG_ALL.csv).")
    args = parser.parse_args()
    from app.finding.eval_finding.workbooks import read_expectations, write_results
    from app.finding.eval_finding.report_pdf import write_pdf

    output = HERE / "reports"
    expectations = read_expectations(args.input)
    summaries, details, totals = evaluate(expectations, args.eng_all)
    output.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=output) as tmp:
        # Publish the two reports together after both writers finish.
        run_name = datetime.now().strftime("%Y-%m-%d_%H%M%S_%f") + "_" + Path(tmp).name[-4:]
        run_dir = output / run_name
        staged = Path(tmp) / "completed"
        staged.mkdir()
        write_results(staged / "finding_results.xlsx", summaries, details, totals)
        write_pdf(staged / "finding_report.pdf", summaries, details, totals,
                  expectations_filename=args.input.name, engagement_filename=args.eng_all.name)
        staged.rename(run_dir)
    print(f"Evaluated {len(summaries)} input names. Correct: {totals['correct']}, "
          f"extra: {totals['extra']}, missed: {totals['missed']}.")
    print(run_dir / "finding_results.xlsx")
    print(run_dir / "finding_report.pdf")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError) as error:
        raise SystemExit(str(error)) from error
