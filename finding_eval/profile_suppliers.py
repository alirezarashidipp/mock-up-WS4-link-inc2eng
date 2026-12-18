"""Profile each engagement search column independently, before and after Finding's cleaning.

Run python finding_eval/profile_suppliers.py for the summary.
Add --top to see the 20 most frequent cleaned names per column.
Add --csv to save the summary to finding_eval/results/supplier_profile.csv.
"""

import argparse
import csv
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
if __name__ == "__main__":
    sys.path.insert(0, str(HERE.parent))

import finding
from app.finding.clean_names import clean_name
from app.finding.read_files import read_table


ENG_ALL = finding.INPUT / "ENG_ALL.csv"
REPORT = HERE / "results" / "supplier_profile.csv"


def read_engagements(path, fields):
    """Accept a full register or a CSV containing just the supplier columns."""
    search_columns = fields["search_columns_eng"]
    known_headers = {fields["identifier"], *search_columns}
    required = []

    # A vertical CSV can start with a supplier header. A second header identifies the axis.
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream)
        first = next(reader, [])
        if len(first) > 1 and first[0] in search_columns and known_headers.isdisjoint(first[1:]):
            for row in reader:
                if row and row[0] in known_headers:
                    required.append(row[0])
                    break

    return read_table(path, required, allow_vertical_headers=True, search_columns=search_columns)


def profile_column(rows, column):
    """Count original spellings and cleaned names separately, excluding blank names."""
    original_names = set()
    cleaned_counts = Counter()
    empty_before = 0

    for row in rows:
        value = row[column]
        if value is None or not value.strip():
            empty_before += 1
            continue

        original_names.add(value)
        name = clean_name(value)
        if name:
            cleaned_counts[name] += 1

    # Finding skips empty cleaned names, so only searchable values can repeat.
    searchable = sum(cleaned_counts.values())
    duplicates = searchable - len(cleaned_counts)
    percentage = f"{duplicates / searchable:.2%}" if searchable else "N/A"

    metrics = {
        "Total Records": len(rows),
        "Empty Before Cleaning": empty_before,
        "Unique Before Cleaning": len(original_names),
        "Unique After Cleaning": len(cleaned_counts),
        "Empty After Cleaning": len(rows) - searchable,
        "Duplicates After Cleaning": duplicates,
        "Duplicate Percentage": percentage,
    }
    return metrics, cleaned_counts


def main(eng_all=ENG_ALL, show_top=False, save_csv=False):
    eng_all = Path(eng_all)
    if save_csv and eng_all.resolve() == REPORT.resolve():
        raise ValueError("Choose an engagement CSV different from the output report.")

    config = finding.read_columns(finding.COLUMNS)
    fields = config["engagement"]
    headers, rows = read_engagements(eng_all, fields)

    profiles = {}
    frequencies = {}
    for column in fields["search_columns_eng"]:
        if column not in headers:
            print(f"Skipping missing column {column}.", file=sys.stderr)
            continue
        profiles[column], frequencies[column] = profile_column(rows, column)

    columns = list(profiles)
    report = [["Metric", *columns]]
    for metric in profiles[columns[0]]:
        values = [profiles[column][metric] for column in columns]
        report.append([metric, *values])

    widths = [max(10, len(column)) for column in columns]
    for metric, *values in report:
        cells = [str(value).rjust(width) for value, width in zip(values, widths)]
        print(f"{metric:<26}", "  ".join(cells))
    print("Duplicate percentage uses nonempty cleaned names as the denominator.")

    if show_top:
        for column in columns:
            print(f"\n{column} - Top 20 cleaned names")
            for name, count in frequencies[column].most_common(20):
                print(f"{count:>8}  {name}")

    if save_csv:
        REPORT.parent.mkdir(parents=True, exist_ok=True)
        with REPORT.open("w", encoding="utf-8-sig", newline="") as stream:
            csv.writer(stream).writerows(report)
        print(f"Saved {REPORT}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Profile supplier names in ENG_ALL.")
    parser.add_argument("--eng-all", type=Path, default=ENG_ALL, help="Path to the engagement CSV.")
    parser.add_argument("--top", action="store_true", help="Print the 20 most frequent cleaned names per column.")
    parser.add_argument("--csv", action="store_true", help="Save the summary to results/supplier_profile.csv.")
    args = parser.parse_args()
    try:
        main(args.eng_all, args.top, args.csv)
    except (ValueError, OSError, csv.Error) as error:
        raise SystemExit(str(error)) from error
