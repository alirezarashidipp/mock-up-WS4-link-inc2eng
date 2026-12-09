from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


LinkDecision = Literal["LINKED", "POSSIBLY_LINKED", "NOT_LINKED", "INSUFFICIENT_EVIDENCE"]


class EngagementAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    candidate_number: int = Field(ge=1, description="Number assigned to this engagement in the request.")
    incident_evidence_citation: Optional[list[str]] = Field(
        default=None,
        description="Exact column names from the incident whose populated values support or challenge this link. Use [] when none apply."
    )
    engagement_evidence_citation: Optional[list[str]] = Field(
        default=None,
        description="Exact column names from this engagement whose populated values support or challenge this link. Use [] when none apply."
    )
    link_decision: LinkDecision = Field(
        description=(
            "Assess this candidate independently. "
            "Use LINKED when evidence from both records connects its documented scope "
            "to the supplier service implicated in the failure. "
            "Use NOT_LINKED when the evidence rules this candidate out. "
            "Use POSSIBLY_LINKED for a concrete service fit with a specific material gap or conflict. "
            "Use INSUFFICIENT_EVIDENCE when the records establish neither a concrete fit nor an exclusion."
        )
    )
    link_rationale: str = Field(
        min_length=1,
        description="In one or two English sentences, explain the decisive evidence, exclusion or material gap for this candidate's decision."
    )
    link_decision_confidence: Literal["LOW", "MEDIUM", "HIGH"] = Field(
        description="Confidence in the appropriateness of this pair's decision. LOW for substantial doubt, MEDIUM for meaningful doubt, HIGH for little remaining doubt. Any justified label, including POSSIBLY_LINKED or NOT_LINKED, can receive HIGH. These are qualitative judgments."
    )


class RankedEngagement(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    candidate_number: int = Field(ge=1, description="Local candidate number from the ranking request.")
    link_rank_reason: str = Field(min_length=1, description="Evidence explaining this placement in English.")


class LinkingRanking(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    ranked: list[RankedEngagement] = Field(description="Up to three distinct candidates, strongest first.")


class LinkingDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    assessments: list[EngagementAssessment] = Field(
        description=(
            "Return exactly one assessment for every supplied candidate_number, including excluded "
            "and uncertain candidates. A complete response may contain zero LINKED assessments."
        )
    )
