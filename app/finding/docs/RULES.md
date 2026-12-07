# Finding rules

## Inputs and names

- Read UTF-8 CSVs from `data/input/` with unique, nonempty headers in row 1 or, for engagements, column 1. [CSV layouts and row checks](README.md#input-files-and-formats)
- In `CLASSIFIED_INCIDENTS.csv`, require `class` to equal `SUPPLIER` exactly and skip `classified_supplier_name` if blank or equal to `Unknown` after trimming and case-folding.
- `ENG_ALL.csv` requires `ENGAGEMENT_ID` and at least one header listed in `search_columns_eng`. The list controls search order. [Column mapping](../../../config/finding_columns.yml)
- On both sides, lowercase names, delete periods, expand `&` to `and`, replace separators with spaces and strip listed terminal legal forms when a base name remains and drop whole stop words and legal terms, preserving digits and apostrophes. [Cleaning lists](README.md#incident-selection-and-shared-name-cleaning)
- Apply the last matching whole-name alias once to the cleaned incident name only, then remove spaces to form and measure the query. [Aliases](../../../config/supplier_aliases.yml)

## Matching

Search each available, nonempty cleaned `search_columns_eng` field in YAML order and send its first passing match to deduplication.

| Method | Query length | Rule |
| --- | --- | --- |
| `EXACT` | 1+ | Both full cleaned names are equal without spaces. |
| `SUBSTRING` | 1–4 | Match a whole reference word (`ICE` matches `ICE Data Services` and skips `Office Supplies`). |
| `SUBSTRING` | 5+ | Match anywhere in the cleaned field without spaces, including across words. |
| `FUZZY` | 5+ | Require normalized Levenshtein similarity ≥ 50% against one or more consecutive cleaned reference words joined without spaces. |

## Deduplication

- Keep the strongest full row for every distinct `(incident_id, ENGAGEMENT_ID)` pair using `EXACT` > `SUBSTRING` > `FUZZY`.
- Between fuzzy matches, keep the highest recorded similarity. Ties go to the first matching source row, then the first tied column in `search_columns_eng` order.
- A missing or blank ID uses its source-row position for deduplication.
- Keep at most 140 unique engagements per incident in method priority order, sorting fuzzy matches by descending recorded similarity. Equally ranked pairs stay in first-match order. If at least 140 distinct IDs match exactly, the first 140 exact matches fill the output for that incident.

## Output in `data/output/`

- `engagement_candidates.csv` preserves original incident columns followed by engagement columns. It appends `standardised_supplier_name` (spaces retained), `matched_supplier_column`, `match_type`, `found_name_in_source` (original value), `fuzzy_similarity_pct` and `finding_status`.
- For a retained `FUZZY` match, write the percentage for the first qualifying span in the matched field, rounded to two decimal places. Leave it empty for every other row.
- Prefix conflicting engagement headers with `ENG.` and reject remaining duplicates.
- Write `MATCHED` for each retained candidate. A selected incident with zero candidates gets one `NO_MATCH` row if it has a usable search name, or one `INVALID_NAME` row if all its selected names cleaned or resolved to empty.
- Incident-only rows retain the original incident columns and available search name. Engagement fields and match-specific fields are empty. Each run writes one UTF-8 CSV with a BOM and headers, including when no incidents qualify.
