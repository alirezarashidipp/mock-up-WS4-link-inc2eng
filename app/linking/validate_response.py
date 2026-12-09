def assessments_by_number(decision, candidate_count):
    """Require exactly one assessment for each local candidate number."""
    assessments = {}
    for candidate in decision.assessments:
        number = candidate.candidate_number
        if not 1 <= number <= candidate_count or number in assessments:
            raise ValueError(f"Unknown or repeated candidate_number {number}.")
        if not candidate.link_rationale.strip():
            raise ValueError(f"Missing link_rationale for candidate {number}.")
        assessments[number] = candidate.model_dump()

    if len(assessments) != candidate_count:
        raise ValueError("The model omitted a candidate assessment.")
    return assessments
