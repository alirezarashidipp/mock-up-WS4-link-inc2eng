from operator import itemgetter


MAX_CANDIDATES_PER_INCIDENT = 140
MAX_CANDIDATES_BEFORE_FILTER = 250
ROW_PRIORITY = {"EXACT": 0, "SUBSTRING": 1, "FUZZY": 2, "NO_MATCH": 3, "INVALID_NAME": 4}


def match_rank(method, score):
    """Lower ranks win. Only fuzzy matches have a numeric score."""
    if method == "FUZZY" and isinstance(score, (int, float)):
        return ROW_PRIORITY[method], -score
    return ROW_PRIORITY[method], 0


def deduplicate_candidates(matches):
    """Select and rank up to 140 distinct engagements per incident."""
    incidents = {}
    for incident_key, engagement_key, method, row in matches:
        candidates = incidents.setdefault(incident_key, {})
        rank = match_rank(method, row[-2])
        if engagement_key in candidates and candidates[engagement_key][0] <= rank:
            continue
        candidates[engagement_key] = (rank, row)

    rows = []
    for candidates in incidents.values():
        status = candidates.pop(None, None)
        if not candidates:
            rows.append(status[1])
            continue

        ranked = sorted(candidates.values(), key=itemgetter(0))
        for _, row in ranked[:MAX_CANDIDATES_PER_INCIDENT]:
            rows.append(row)
    return rows


def shortlist_candidates(matches):
    """Keep the strongest match per engagement and rank all search names together."""
    candidates = {}
    for key, supplier, column, query, method, score in matches:
        rank = match_rank(method, score)
        if key not in candidates or rank < candidates[key][0]:
            candidates[key] = (rank, (supplier, column, query, method, score))

    ranked = sorted(candidates.values(), key=itemgetter(0))
    return [candidate for _, candidate in ranked[:MAX_CANDIDATES_BEFORE_FILTER]]
