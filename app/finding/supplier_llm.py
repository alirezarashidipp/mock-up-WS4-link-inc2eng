"""Suggest search names and check the identities of suppliers found in ENG_ALL."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, field_validator

from .clean_names import clean_name


MAX_ALTERNATIVES = 4


class NameExpansion(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    alternative_names: list[str]


class SupplierFilter(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    keep: list[Literal[0, 1]]

    @field_validator("keep", mode="before")
    @classmethod
    def require_integers(cls, values):
        # Literal equality alone also accepts booleans and floats such as 1.0.
        if isinstance(values, list) and any(type(value) is not int for value in values):
            raise ValueError("Each keep decision must be the integer 0 or 1.")
        return values


def incident_context(incident, supplier_column):
    """Build the four source fields shared by both Finding requests."""
    return {
        "classified_supplier_name": incident[supplier_column],
        "incident_description": incident.get("incident_description"),
        "supplier_product_or_service": incident.get("supplier_product_or_service"),
        "problem_root_cause": incident.get("problem_root_cause"),
    }


def expand_names(request, prompt, context):
    response = request({"incident": context}, prompt, NameExpansion)
    return response.alternative_names


def prepare_search_names(standardised, alternatives):
    names = {standardised: "STANDARDISED"}
    seen = {standardised.replace(" ", "")}
    for suggestion in alternatives:
        name = clean_name(suggestion)
        compact = name.replace(" ", "")
        if not compact or compact == "unknown" or compact in seen:
            continue
        names[name] = "SUGGESTED"
        seen.add(compact)
        if len(names) == 1 + MAX_ALTERNATIVES:
            break
    return names


def group_suppliers(candidates, search_columns):
    """Number distinct source name combinations in order of first appearance."""
    groups = []
    group_numbers = {}
    candidate_numbers = []
    for supplier, *_ in candidates:
        values = {column: supplier.get(column) for column in search_columns}
        key = tuple(" ".join((value or "").split()).casefold() for value in values.values())
        if key not in group_numbers:
            number = len(groups) + 1
            group_numbers[key] = number
            groups.append({"supplier_number": number, **values})
        candidate_numbers.append(group_numbers[key])
    return groups, candidate_numbers


def excluded_suppliers(request, prompt, context, groups):
    if not groups:
        return set()
    columns = list(groups[0])
    rows = [[group[column] for column in columns] for group in groups]
    payload = {"incident": context, "suppliers": {"columns": columns, "rows": rows}}
    response = request(payload, prompt, SupplierFilter)
    if len(response.keep) != len(groups):
        raise ValueError(f"Expected {len(groups)} keep decisions, received {len(response.keep)}.")
    return {group["supplier_number"] for group, keep in zip(groups, response.keep) if keep == 0}
