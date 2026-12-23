"""Save one Finding stage at a time without rewriting earlier incidents."""

import csv
import hashlib
import io
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from .deduplicate_candidates import MAX_CANDIDATES_PER_INCIDENT
from .match_rows import MAX_SHORT_NAME_LENGTH, MIN_FUZZY_LENGTH, MIN_FUZZY_SIMILARITY
from .save_csv import REVIEW_HEADERS


EXPANSION_HEADERS = [
    "incident_id", "classified_supplier_name", "standardised_supplier_name",
    "alternative_names", "search_names", "expansion_status",
]
STATE_FIELDS = [
    "signature", "completed", "stage", "incident_id", "prior_review", "alternative_names",
    "shortlist", "excluded_groups", "counts", "files",
]
RESTART = "Restore the original files or use --restart to start a new run."


def run_signature(input_dir, columns, use_llm):
    """Bind saved row positions to the exact source files and search settings."""
    settings = [columns, use_llm, MAX_CANDIDATES_PER_INCIDENT, MAX_SHORT_NAME_LENGTH,
                MIN_FUZZY_LENGTH, MIN_FUZZY_SIMILARITY]
    if use_llm:
        from dotenv import load_dotenv

        from .supplier_llm import MAX_ALTERNATIVES

        load_dotenv(Path(__file__).resolve().parents[2] / ".env")
        provider = os.getenv("LLM_PROVIDER", "openai").strip().lower()
        settings.extend([provider, os.getenv("LLM_TEMPERATURE"), MAX_ALTERNATIVES])
        if provider == "azure":
            settings.extend(os.getenv(key) for key in (
                "AZURE_OPENAI_ENDPOINT", "AZURE_OPENAI_DEPLOYMENT", "AZURE_OPENAI_API_VERSION"
            ))
        else:
            settings.append(os.getenv("OPENAI_MODEL"))
        settings.append(Path(__file__).with_name("prompt.yml").read_text(encoding="utf-8-sig"))

    for filename in ("CLASSIFIED_INCIDENTS.csv", "ENG_ALL.csv"):
        digest = hashlib.sha256()
        with (input_dir / filename).open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        settings.append(digest.hexdigest())
    return hashlib.sha256(json.dumps(settings).encode()).hexdigest()


def replace_file(path, data):
    """Publish a complete file or leave the previous version intact."""
    stream = NamedTemporaryFile(dir=path.parent, delete=False)
    temporary = Path(stream.name)
    try:
        with stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def csv_bytes(headers, rows):
    text = io.StringIO(newline="")
    writer = csv.writer(text)
    if headers:
        writer.writerow(headers)
    writer.writerows(rows)
    return text.getvalue().encode("utf-8-sig" if headers else "utf-8")


def save_stage(progress, stage, **changes):
    state = progress["state"]
    state.update(changes, stage=stage)
    values = []
    for field in STATE_FIELDS:
        value = state[field]
        if isinstance(value, (dict, list)):
            value = json.dumps(value, ensure_ascii=False)
        values.append(str(value))
    checksum = hashlib.sha256(csv_bytes(STATE_FIELDS, [values])).hexdigest()
    data = csv_bytes([*STATE_FIELDS, "checksum"], [[*values, checksum]])
    replace_file(progress["path"], data)


def read_state(path):
    # The ordered shortlist shares one CSV cell and can exceed the parser's default size.
    csv.field_size_limit(max(csv.field_size_limit(), path.stat().st_size))
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        headers = next(reader, [])
        row = next(reader, [])
        if headers != [*STATE_FIELDS, "checksum"] or len(row) != len(headers) or next(reader, None) is not None:
            raise ValueError(f"Invalid Finding progress in {path}. {RESTART}")
    if hashlib.sha256(csv_bytes(STATE_FIELDS, [row[:-1]])).hexdigest() != row[-1]:
        raise ValueError(f"Finding progress changed in {path}. {RESTART}")
    state = dict(zip(STATE_FIELDS, row))
    state["completed"] = int(state["completed"])
    state["prior_review"] = int(state["prior_review"])
    for key in ("alternative_names", "shortlist", "excluded_groups", "counts", "files"):
        state[key] = json.loads(state[key])
    return state


def check_output(path, size, expected_digest, allow_unfinished_tail):
    """Verify the committed prefix. An interrupted incident can leave extra rows."""
    digest = hashlib.sha256()
    if not path.is_file():
        raise ValueError(f"Missing Finding output {path}. {RESTART}")
    with path.open("rb") as stream:
        remaining = size
        while remaining:
            block = stream.read(min(remaining, 1024 * 1024))
            if not block:
                break
            digest.update(block)
            remaining -= len(block)
        if remaining or digest.hexdigest() != expected_digest or (not allow_unfinished_tail and stream.read(1)):
            raise ValueError(f"Finding output changed in {path}. {RESTART}")
    return digest


def open_progress(output, headers, signature, use_llm, restart):
    path = output.with_name(output.stem + "_progress.csv")
    paths = {"candidates": output}
    titles = {"candidates": headers}
    if use_llm:
        expansion = output.stem + "_expansion.csv"
        if output.stem == "engagement_candidates":
            expansion = "supplier_name_expansion.csv"
        paths["expansion"] = output.with_name(expansion)
        paths["review"] = output.with_name(output.stem + "_review.csv")
        titles.update(expansion=EXPANSION_HEADERS, review=REVIEW_HEADERS)

    prior_review = use_llm and paths["review"].exists()
    state = dict(signature=signature, completed=0, stage="READY", incident_id="", prior_review=int(prior_review),
                 alternative_names=[], shortlist=[], excluded_groups=[], counts={}, files={})
    digests = {key: hashlib.sha256() for key in paths}
    if path.exists() and not restart:
        state = read_state(path)
        if state["signature"] != signature:
            raise ValueError(f"Finding inputs, mode or settings changed. {RESTART}")
        for key, (size, digest) in state["files"].items():
            if key == "expansion":
                unfinished = state["stage"] == "EXPANDED"
            else:
                unfinished = not use_llm or state["stage"] in ("SEARCHED", "FILTERED")
            digests[key] = check_output(paths[key], size, digest, unfinished)
        print(f"Completed incidents: {state['completed']}. Saved Finding stage: {state['stage']}.")

    progress = {"path": path, "paths": paths, "headers": titles, "state": state, "digests": digests}
    if state["prior_review"] and not state["completed"]:
        progress["pending_review"] = output.with_name(output.stem + "_review_pending.csv")
    if restart:
        # A failed first model call must not bring back a previous COMPLETE marker.
        save_stage(progress, "READY")
    return progress


def write_rows(progress, key, rows, *, pending=False):
    """Replace only the current incident's tail, starting at the last saved byte offset."""
    state = progress["state"]
    path = progress["paths"][key]
    offset = state["files"].get(key, (0, ""))[0]
    if offset:
        data = csv_bytes(None, rows)
        with path.open("r+b") as stream:
            if stream.seek(0, os.SEEK_END) < offset:
                raise ValueError(f"Finding output truncated in {path}. {RESTART}")
            stream.seek(offset)
            stream.write(data)
            stream.truncate()
            stream.flush()
            os.fsync(stream.fileno())
    else:
        data = csv_bytes(progress["headers"][key], rows)
        if pending and "pending_review" in progress:
            # Preserve the prior run's review until the first new filter succeeds.
            path = progress["pending_review"]
        replace_file(path, data)

    if not pending:
        digest = progress["digests"][key]
        digest.update(data)
        state["files"][key] = [offset + len(data), digest.hexdigest()]


def save_incident(progress, candidates, review=None):
    state = progress["state"]
    if review is not None:
        write_rows(progress, "review", review)
    write_rows(progress, "candidates", candidates)
    counts = state["counts"]
    for row in candidates:
        status = row[-1]
        counts[status] = counts.get(status, 0) + 1
    if "pending_review" in progress:
        progress.pop("pending_review").unlink(missing_ok=True)
    save_stage(progress, "READY", completed=state["completed"] + 1, incident_id="",
               alternative_names=[], shortlist=[], excluded_groups=[])


def finish_run(progress, use_llm):
    state = progress["state"]
    if state["stage"] == "COMPLETE":
        return
    if not state["completed"]:
        for key in progress["paths"]:
            write_rows(progress, key, [])
    if use_llm:
        save_stage(progress, "COMPLETE")
    else:
        progress["path"].unlink(missing_ok=True)
