"""Run expanded searches and supplier filtering one incident at a time."""

from contextlib import nullcontext
from pathlib import Path

from app.linking.decision import request_structured_response
from app.linking.read_instructions import read_prompt

from .deduplicate_candidates import shortlist_candidates
from .match_rows import find_expanded_matches, incident_only_row, record_key
from .supplier_llm import expand_names, excluded_suppliers, group_suppliers, incident_context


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
    """Use one connection for the batch. The playground can record calls or supply a fixed example."""
    if "supplier_number" in columns["engagement"]["search_columns_eng"] and "supplier_number" in supplier_headers:
        raise ValueError("supplier_number is reserved for the supplier filter.")
    cases = distinct_incidents(incidents, columns["incident"])
    has_incidents = any(name for _, name, _ in cases)
    can_search = has_incidents and any(names for _, names in suppliers)
    provider = nullcontext()
    if can_search and responder is None:
        from app.linking.llm_connection import llm_connection

        provider = llm_connection()

    with provider as connection:
        def request(payload, prompt, schema):
            if responder is None:
                client, model, temperature = connection
                response = request_structured_response(client, model, payload, prompt, temperature, schema)
            else:
                response = responder(payload, schema)
            if calls is not None:
                calls.append({"input": payload, "output": response.model_dump(), "prompt": prompt})
            return response

        return find_with_llm(cases, suppliers, supplier_headers, columns, request if can_search else None)


def find_with_llm(cases, suppliers, supplier_headers, columns, request):
    incident_id = columns["incident"]["identifier"]
    engagement_id = columns["engagement"]["identifier"]
    search_columns = [field for field in columns["engagement"]["search_columns_eng"] if field in supplier_headers]
    expansion_prompt = read_prompt(PROMPT_FILE, "expansion_prompt")
    filter_prompt = read_prompt(PROMPT_FILE, "filter_prompt")
    results = []
    review = []

    for incident, name, context in cases:
        original = context["classified_supplier_name"]
        names = {}
        candidates = []
        if name and request is not None:
            names = expand_names(request, expansion_prompt, context, name)
            matches = find_expanded_matches(names, suppliers, engagement_id)
            candidates = shortlist_candidates(matches)

        alternatives = "\n".join(query for query, source in names.items() if source == "SUGGESTED")
        details = [incident.get(incident_id), original, name, alternatives]
        if not candidates:
            row = incident_only_row(incident, name, supplier_headers)
            results.append(row)
            review.append([*details, "", "", "", "", "", "", "", "", row[-1]])
            continue

        groups, numbers = group_suppliers(candidates, search_columns)
        excluded = excluded_suppliers(request, filter_prompt, context, groups)

        kept = 0
        for candidate, number in zip(candidates, numbers):
            supplier, column, query, method, score = candidate
            decision = "EXCLUDED" if number in excluded else "KEPT"
            review.append([*details, supplier[engagement_id], number, query, names[query], column,
                           supplier[column], method, score, decision])
            if number in excluded:
                continue
            # Keep the cleaned incident name consistent across all candidates sent to Linking.
            results.append([*incident.values(), *supplier.values(), name, column, method,
                            supplier[column], score, "MATCHED"])
            kept += 1

        if not kept:
            results.append(incident_only_row(incident, name, supplier_headers))
        print(f"Incident {incident.get(incident_id, '')}: {len(candidates)} candidates, "
              f"{len(groups)} supplier groups, {kept} retained.", flush=True)
    return results, review
