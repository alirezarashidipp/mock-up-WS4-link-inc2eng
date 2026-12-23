from operator import itemgetter


MAX_CANDIDATES_PER_INCIDENT = 140
ROW_PRIORITY = {"EXACT": 0, "SUBSTRING": 1, "FUZZY": 2, "NO_MATCH": 3, "INVALID_NAME": 4}


def match_rank(method, score):
    """Lower ranks win. Only fuzzy matches have a numeric score."""
    if method == "FUZZY" and isinstance(score, (int, float)):
        return ROW_PRIORITY[method], -score
    return ROW_PRIORITY[method], 0


def top_candidates(candidates):
    """Apply the same per-incident limit after deduplication in both search modes."""
    ranked = sorted(candidates.values(), key=itemgetter(0))
    return [candidate for _, candidate in ranked[:MAX_CANDIDATES_PER_INCIDENT]]


def deduplicate_candidates(matches):
    """Keep the strongest offline match per incident and engagement ID."""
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

        rows.extend(top_candidates(candidates))
    return rows


def shortlist_candidates(matches):
    """Rank original and suggested matches together before supplier filtering."""
    candidates = {}
    for key, source_index, column, query, method, score in matches:
        rank = match_rank(method, score)
        if key not in candidates or rank < candidates[key][0]:
            candidates[key] = (rank, (source_index, column, query, method, score))

    return top_candidates(candidates)
