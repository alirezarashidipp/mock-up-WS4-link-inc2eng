import argparse
from contextlib import closing
from pathlib import Path

import yaml
from filelock import FileLock

from app.finding.clean_incidents import clean_incidents
from app.finding.clean_suppliers import clean_suppliers
from app.finding.deduplicate_candidates import deduplicate_candidates
from app.finding.match_rows import find_matches, record_key
from app.finding.progress import finish_run, open_progress, run_signature, save_incident
from app.finding.read_incidents import read_incidents
from app.finding.read_suppliers import read_suppliers
from app.finding.save_csv import candidate_headers
from app.finding.select_incidents import select_incidents


ROOT = Path(__file__).resolve().parent
INPUT = ROOT / "data/input"
OUTPUT = ROOT / "data/output/engagement_candidates.csv"
COLUMNS = ROOT / "config/finding_columns.yml"


def read_columns(path):
    with Path(path).open(encoding="utf-8-sig") as stream:
        columns = yaml.safe_load(stream)
    required = {
        "incident": ("identifier", "classification", "supplier"),
        "engagement": ("identifier",),
        "candidate": ("search_name", "source_field", "method", "source_value", "fuzzy_similarity_pct", "status"),
    }
    for section, roles in required.items():
        fields = columns.get(section) if isinstance(columns, dict) else None
        if not isinstance(fields, dict):
            raise ValueError(f"Missing column mapping for {section}.")
        if section == "candidate":
            fields.setdefault("fuzzy_similarity_pct", "fuzzy_similarity_pct")
            if "status" not in fields:
                legacy_report = columns.get("invalid_name_report")
                if isinstance(legacy_report, dict):
                    fields["status"] = legacy_report.get("status")
        for role in roles:
            header = fields.get(role)
            if not isinstance(header, str) or not header.strip():
                raise ValueError(f"Provide a CSV header for {section}.{role}.")
        if len({fields[role] for role in roles}) != len(roles):
            raise ValueError(f"Duplicate CSV headers in {section}.")
    search_columns = columns["engagement"].get("search_columns_eng")
    if not isinstance(search_columns, list) or not search_columns:
        raise ValueError("Provide a nonempty list for engagement.search_columns_eng.")
    if any(not isinstance(name, str) or not name.strip() for name in search_columns):
        raise ValueError("Each entry in search_columns_eng must be a nonblank CSV header.")
    if len(search_columns) != len(set(search_columns)):
        raise ValueError("Duplicate CSV headers in search_columns_eng.")

    return columns


def main(input_dir=INPUT, output_file=OUTPUT, columns_file=COLUMNS, *, use_llm=False, restart=False):
    input_dir = Path(input_dir)
    output_file = Path(output_file)
    if output_file.suffix.lower() != ".csv":
        raise ValueError("Choose a CSV candidate output.")

    columns = read_columns(columns_file)
    signature = run_signature(input_dir, columns, use_llm)
    incident_fields = columns["incident"]
    engagement_fields = columns["engagement"]

    incident_headers, incidents = read_incidents(input_dir, incident_fields)
    incidents = select_incidents(incidents, incident_fields["classification"], incident_fields["supplier"])
    incidents = clean_incidents(incidents, incident_fields["supplier"])

    supplier_headers, suppliers = read_suppliers(input_dir, engagement_fields)
    suppliers = clean_suppliers(suppliers, engagement_fields["search_columns_eng"])

    headers = candidate_headers(incident_headers, supplier_headers, columns["candidate"])
    output_file.parent.mkdir(parents=True, exist_ok=True)
    with FileLock(str(output_file) + ".lock", timeout=0):
        progress = open_progress(output_file, headers, signature, use_llm, restart)
        if use_llm:
            from app.finding.assisted import assisted_incidents

            batches = assisted_incidents(incidents, suppliers, supplier_headers, columns, progress=progress)
            with closing(batches):
                for candidates, review in batches:
                    save_incident(progress, candidates, review)
        else:
            incident_id = incident_fields["identifier"]
            engagement_id = engagement_fields["identifier"]
            groups = {}
            for number, (incident, name) in enumerate(incidents):
                key = record_key(incident, incident_id, number)
                groups.setdefault(key, []).append((incident, name))

            completed = progress["state"]["completed"]
            for group in list(groups.values())[completed:]:
                matches = find_matches(group, suppliers, incident_id, engagement_id, supplier_headers)
                candidates = deduplicate_candidates(matches)
                save_incident(progress, candidates)

        finish_run(progress, use_llm)
    if use_llm:
        print(f"Supplier names: {progress['paths']['expansion']}")
        print(f"Candidate review: {progress['paths']['review']}")
    counts = progress["state"]["counts"]
    print(f"Selected {len(incidents)} supplier incident rows. Saved {sum(counts.values())} Finding rows to {output_file}.")
    print(f"MATCHED: {counts.get('MATCHED', 0)}, NO_MATCH: {counts.get('NO_MATCH', 0)}, "
          f"INVALID_NAME: {counts.get('INVALID_NAME', 0)}.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Find supplier engagements for classified incidents.")
    parser.add_argument("--llm", action="store_true",
                        help="Send supplier names, descriptions, product or service and root cause to the configured model "
                             "for name expansion and supplier filtering. The default search is offline.")
    parser.add_argument("--restart", action="store_true",
                        help="Start from the first incident and replace saved Finding progress and results.")
    args = parser.parse_args()
    main(use_llm=args.llm, restart=args.restart)
