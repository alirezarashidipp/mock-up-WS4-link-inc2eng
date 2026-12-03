def citation_columns(names, record, source):
    """Keep unique column names that have evidence in this record."""
    columns = []
    for name in names:
        if not name.strip():
            continue
        value = record.get(name)
        if value is None or not str(value).strip():
            raise ValueError(f"Invalid {source} citation. Cite a populated column by its exact name.")
        if name not in columns:
            columns.append(name)
    return columns


def validate_assessment(candidate, incident_strength, reported_incident_strength=None):
    number = candidate.candidate_number
    if not candidate.link_rationale.strip():
        raise ValueError(f"Missing link_rationale for candidate {number}.")
    if candidate.link_decision != "LINKED":
        return

    if not any(name.strip() for name in candidate.incident_evidence_citation):
        raise ValueError(f"LINKED candidate {number} needs an incident citation.")
    if "UNSUPPORTED" in (incident_strength, reported_incident_strength, candidate.engagement_evidence_citation_strength):
        raise ValueError(f"LINKED candidate {number} has an unsupported evidence source.")


def assessments_by_number(decision, incident, engagements, incident_strength=None):
    """Require exactly one assessment for each local candidate number."""
    assessments = {}
    if incident_strength is None:
        incident_strength = decision.incident_evidence_citation_strength
    for candidate in decision.assessments:
        number = candidate.candidate_number
        if not 1 <= number <= len(engagements) or number in assessments:
            raise ValueError(f"Unknown or repeated candidate_number {number}.")
        validate_assessment(candidate, incident_strength, decision.incident_evidence_citation_strength)
        assessment = candidate.model_dump()
        assessment["incident_evidence_citation"] = citation_columns(
            candidate.incident_evidence_citation, incident, "incident"
        )
        assessment["engagement_evidence_citation"] = citation_columns(
            candidate.engagement_evidence_citation, engagements[number - 1], "engagement"
        )
        assessment["incident_evidence_citation_strength"] = incident_strength
        assessments[number] = assessment

    if len(assessments) != len(engagements):
        raise ValueError("The model omitted a candidate assessment.")
    return assessments
