"""Run expanded searches and supplier filtering one incident at a time."""

import json
from contextlib import ExitStack
from pathlib import Path

from app.linking.decision import request_structured_response
from app.linking.read_instructions import read_prompt

from .deduplicate_candidates import shortlist_candidates
from .match_rows import find_expanded_matches, incident_only_row, record_key
from .progress import save_stage, write_rows
from .supplier_llm import expand_names, excluded_suppliers, group_suppliers, incident_context, prepare_search_names


PROMPT_FILE = Path(__file__).with_name("prompt.yml")


def distinct_incidents(incidents, fields):
    """Use one consistent set of model inputs per incident ID."""
    selected = {}
    for index, (incident, name) in enumerate(incidents):
        key = record_key(incident, fields["identifier"], index)
        context = incident_context(incident, fields["supplier"])
        if key not in selected or (name and not selected[key][1]):
            selected[key] = (incident, name, context)
        elif name and selected[key][2] != context:
            raise ValueError(f"Conflicting supplier or incident details for incident {key}.")
    return list(selected.values())


def run_assisted(incidents, suppliers, supplier_headers, columns, *, calls=None, responder=None):
    """Keep playground and evaluation runs in memory, independent of production progress."""
    results = []
    review = []
    batches = assisted_incidents(incidents, suppliers, supplier_headers, columns, calls=calls, responder=responder)
    for rows, decisions in batches:
        results.extend(rows)
        review.extend(decisions)
    return results, review


def assisted_incidents(incidents, suppliers, supplier_headers, columns, *, progress=None, calls=None, responder=None):
    """Yield one incident at a time. Open a provider connection only when a request is needed."""
    fields = columns["engagement"]
    search_columns = [field for field in fields["search_columns_eng"] if field in supplier_headers]
    if "supplier_number" in search_columns:
        raise ValueError("supplier_number is reserved for the supplier filter.")
    cases = distinct_incidents(incidents, columns["incident"])
    completed = progress["state"]["completed"] if progress else 0
    expansion_prompt = read_prompt(PROMPT_FILE, "expansion_prompt")
    filter_prompt = read_prompt(PROMPT_FILE, "filter_prompt")
    can_search = any(names for _, names in suppliers)

    with ExitStack() as stack:
        connection = None

        def request(payload, prompt, schema):
            nonlocal connection
            if responder is None:
                if connection is None:
                    from app.linking.llm_connection import llm_connection

                    connection = stack.enter_context(llm_connection())
                client, model, temperature = connection
                response = request_structured_response(client, model, payload, prompt, temperature, schema)
            else:
                response = responder(payload, schema)
            if calls is not None:
                calls.append({"input": payload, "output": response.model_dump(), "prompt": prompt})
            return response

        for incident, name, context in cases[completed:]:
            incident_id = incident.get(columns["incident"]["identifier"], "")
            names = incident_search_names(incident_id, name, context, can_search, request, expansion_prompt, progress)
            candidates = search_engagements(names, suppliers, fields["identifier"], progress)
            groups, numbers = group_suppliers(candidates, search_columns)
            review = review_rows(incident_id, context, name, names, candidates, numbers, fields["identifier"])
            excluded = filter_groups(request, filter_prompt, context, groups, review, progress)
            rows = retained_rows(incident, name, supplier_headers, candidates, numbers, review, excluded)
            if candidates:
                kept = len(rows) if rows[0][-1] == "MATCHED" else 0
                print(f"Incident {incident_id}: {len(candidates)} candidates, "
                      f"{len(groups)} supplier groups, {kept} retained.", flush=True)
            yield rows, review


def incident_search_names(incident_id, name, context, can_search, request, prompt, progress):
    state = progress["state"] if progress else {}
    stage = state.get("stage", "READY")
    if stage == "READY":
        alternatives = expand_names(request, prompt, context) if name and can_search else []
        if progress:
            save_stage(progress, "EXPANDED", incident_id=incident_id, alternative_names=alternatives)
    else:
        alternatives = state["alternative_names"]

    names = prepare_search_names(name, alternatives) if name and can_search else {}
    if progress and stage in ("READY", "EXPANDED"):
        row = [incident_id, context["classified_supplier_name"], name, json.dumps(alternatives, ensure_ascii=False),
               json.dumps(list(names), ensure_ascii=False), "EXPANDED" if names else "SKIPPED"]
        write_rows(progress, "expansion", [row])
    return names


def search_engagements(names, suppliers, engagement_id, progress):
    state = progress["state"] if progress else {}
    if state.get("stage") in ("SEARCHED", "FILTERED"):
        shortlist = state["shortlist"]
    else:
        shortlist = []
        if names:
            matches = find_expanded_matches(names, suppliers, engagement_id)
            shortlist = shortlist_candidates(matches)
        if progress:
            save_stage(progress, "SEARCHED", shortlist=shortlist)

    candidates = []
    for index, column, query, method, score in shortlist:
        supplier = suppliers[index][0]
        candidates.append((supplier, column, query, method, score))
    return candidates


def review_rows(incident_id, context, name, names, candidates, numbers, engagement_id):
    alternatives = "\n".join(query for query, source in names.items() if source == "SUGGESTED")
    details = [incident_id, context["classified_supplier_name"], name, alternatives]
    if not candidates:
        status = "NO_MATCH" if name else "INVALID_NAME"
        return [[*details, "", "", "", "", "", "", "", "", status]]

    review = []
    for candidate, number in zip(candidates, numbers):
        supplier, column, query, method, score = candidate
        review.append([*details, supplier[engagement_id], number, query, names[query], column,
                       supplier[column], method, score, "PENDING"])
    return review


def filter_groups(request, prompt, context, groups, review, progress):
    if not groups:
        return set()
    if progress:
        state = progress["state"]
        if state["stage"] == "FILTERED":
            return set(state["excluded_groups"])
        write_rows(progress, "review", review, pending=True)

    excluded = excluded_suppliers(request, prompt, context, groups)
    if progress:
        save_stage(progress, "FILTERED", excluded_groups=sorted(excluded))
    return excluded


def retained_rows(incident, name, supplier_headers, candidates, numbers, review, excluded):
    results = []
    for candidate, number, decision in zip(candidates, numbers, review):
        supplier, column, query, method, score = candidate
        if number in excluded:
            decision[-1] = "EXCLUDED"
            continue
        decision[-1] = "KEPT"
        results.append([*incident.values(), *supplier.values(), name, column, method,
                        supplier[column], score, "MATCHED"])

    if not results:
        results.append(incident_only_row(incident, name, supplier_headers))
    return results
