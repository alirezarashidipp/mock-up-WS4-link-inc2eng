from .decision import MAX_ENGAGEMENTS_PER_REQUEST, build_engagement_table, build_incident_fields, request_structured_response
from .schema import LinkingRanking


MAX_RANKED = 3


def rank_linked_candidates(client, model, incident, engagements, assessments, definitions, prompt, temperature):
    """Compare confirmed candidates across the incident and annotate only its final top three."""
    linked = []
    for number in range(1, len(engagements) + 1):
        assessment = assessments[number]
        assessment["link_rank"] = ""
        assessment["link_rank_reason"] = ""
        if assessment["link_decision"] == "LINKED":
            linked.append(number)
    if not linked:
        return
    if len(linked) == 1:
        assessment = assessments[linked[0]]
        assessment["link_rank"] = "Rank 1"
        assessment["link_rank_reason"] = assessment["link_rationale"]
        return

    incident_fields = build_incident_fields(incident, definitions["incident"])
    finalists = []
    start = 0
    while start < len(linked):
        # Carry the strongest three forward, leaving room for fresh candidates in each request.
        end = start + MAX_ENGAGEMENTS_PER_REQUEST - len(finalists)
        group = sorted(finalists + linked[start:end])
        records = [engagements[number - 1] for number in group]
        payload = {
            "incident": incident_fields,
            "field_definitions": {"engagement": definitions["engagement"]},
            "engagements": build_engagement_table(records),
        }
        ranking = request_structured_response(client, model, payload, prompt, temperature, LinkingRanking)
        if len(ranking.ranked) != min(MAX_RANKED, len(group)):
            raise ValueError("Incorrect number of ranked candidates.")

        finalists = []
        for item in ranking.ranked:
            if not 1 <= item.candidate_number <= len(group):
                raise ValueError("Unknown ranked candidate number.")
            number = group[item.candidate_number - 1]
            if number in finalists or not item.link_rank_reason.strip():
                raise ValueError("Repeated ranked candidate or missing rank reason.")
            finalists.append(number)
        start = end

    for rank, (number, item) in enumerate(zip(finalists, ranking.ranked), start=1):
        assessments[number]["link_rank"] = f"Rank {rank}"
        assessments[number]["link_rank_reason"] = item.link_rank_reason.strip()
