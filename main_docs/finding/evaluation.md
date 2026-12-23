# Finding evaluation

[Documentation](../README.md) / [Finding](README.md) / Evaluation

Choose the question you want to answer. Each evaluation uses its own reviewed positives. Run the commands below from the project root with the [project dependencies](../../README.md#run-the-finder) installed.

| Command | Measures | Reports under `finding_eval/results/` |
| --- | --- | --- |
| `python finding_eval/evaluate.py --example` | Synthetic before and after comparison, no credentials required | `example/` |
| `python finding_eval/evaluate.py --review data/output/engagement_candidates_review.csv` | Replay a saved Finding run without contacting a model | `replay/` |
| `python finding_eval/evaluate.py --llm` | Live assisted search and filtering for the reviewed incidents | `assisted/` |
| `python finding_eval/evaluate.py` | Offline supplier name recall at the 140-candidate limit | Current folder |

## Engagement recall before and after filtering

For live runs or replay, fill [golden_engagements.csv](../../finding_eval/golden_engagements.csv) with one independently confirmed pair per row. The headers must be `incident_id,engagement_id`. An incident can have several correct engagements. Keep leading zeros. Duplicate or blank pairs are rejected. Pass `--gold path/to/pairs.csv` to select another set. Do not derive the expected pairs from the run being evaluated.

**Live evaluation** uses the same [Finding implementation and settings](README.md#llm-assisted-finding) as `finding.py --llm`. It reads `data/input/CLASSIFIED_INCIDENTS.csv` and `data/input/ENG_ALL.csv`. Every reviewed incident must be present and eligible. Only those incidents are sent for assisted search. The model receives the configured incident and supplier fields and never sees the gold list. Provider charges can apply. The evaluator writes its own `review.csv`, leaves production outputs untouched and does not run Linking.

**Replay** reads the specified review CSV and the gold list only. Wait for Finding to finish. Supply a complete review from a single run. Rows still marked `PENDING` cannot be scored. Each reviewed incident must have candidate rows with distinct IDs and `KEPT` or `EXCLUDED`, or one `NO_MATCH` or `INVALID_NAME` row. Other incidents are ignored. Both modes use the same calculations.

- **summary.csv** reports one row per incident plus pooled totals. Recall before filtering measures the share of expected pairs in the shortlist. Live assisted runs select up to 140 distinct engagement IDs per incident across all search names. Replay scores the supplied review as recorded. Recall after filtering uses the same denominator and counts only retained pairs. The reduction divides removed candidates by all candidates before filtering, or shows `N/A` when there were none. `correct_removed` counts expected pairs lost specifically during filtering.
- **details.csv** preserves the reviewed pair order. `FOUND` followed by `MISSED` with decision `EXCLUDED` identifies a correct engagement removed by the filter. Two `MISSED` values mean the pair was absent from the candidates before filtering. Other candidates affect volume only. These positive lists cannot measure precision.

### Worked example

The [sample gold](../../finding_eval/example/gold.csv) lists four correct pairs. The [sample review](../../finding_eval/example/review.csv) has five candidates. Three survive, a 40% reduction. Recall falls from 3/4 (75%) to 2/4 (50%). The filter removed `I01/E03`. Search had already missed `I03/E09`. The figures illustrate how to read the reports and do not measure provider quality.

The saved example uses the earlier `THIRD_PARTY_NAME` label. Replay scores the saved IDs and decisions without repeating the search. New searches use `THIRD_PARTY_NORMALISED_NAME` with the current configuration.

## Offline supplier name recall

The default search reads [golden_source.csv](../../finding_eval/golden_source.csv) and `data/input/ENG_ALL.csv`. It requires no incident file, candidate file or model connection.

1. Install the [project dependencies](../../README.md#run-the-finder) and supply `ENG_ALL.csv` in the [Finding input format](README.md#input-files-and-formats).
2. Enter one required name per row in the UTF-8 golden CSV. Keep the two headers in the supplied order. Use the original spelling from `THIRD_PARTY_NORMALISED_NAME`, the configured engagement search field. The following rows are illustrative.

   ```csv
   input,must_be_found
   Amazon,Amazon
   Amazon,Amazon USA
   Google,Google LLC
   ```

3. From the project root, run `python finding_eval/evaluate.py`. On Windows you can use `.\.venv\Scripts\python.exe finding_eval/evaluate.py`.

Each distinct input becomes one supplier incident for the search. The script trims the input and keeps its spelling. Empty values, duplicate expectations and an empty reference list stop the run. It uses the current selection, name cleaning, search fields, matching rules, deduplication and candidate limit. It leaves `data/output/` untouched.

### Read the name reports

Each successful run replaces two CSVs in `finding_eval/results/`.

- **details.csv** has one row per expectation in golden source order. Next to `must_be_found`, `found_name_in_source` shows the first matching value from `ENG_ALL.csv` with its original spelling and spacing. Comparison ignores case and differences in whitespace. Punctuation and legal suffixes matter. A `FOUND` row includes the match details. A `MISSED` row leaves the source name and match details blank. Extra names produce no rows.
- **summary.csv** shows expected, found and missed name counts, recall and total retained candidates per input. The final `Overall` row divides the total found by the total expected. For example, finding three of four required names gives 75% recall.

`position` starts at 1 in the final candidate list. If three different engagement IDs return the same name, they occupy three positions and contribute three to `total_candidates`. The name counts once at its first position. `match_type` records the method at that position. `similarity` is the recorded percentage for a fuzzy match and stays blank for other methods. An incident with zero matches contributes zero candidates.

The score measures coverage of the listed names. A supplier name can occur on many engagements, so 100% name recall alone cannot establish that a smaller candidate limit would retain every required engagement ID.

Run the synthetic checks with `python -m unittest discover -s tests -p "test_finding_eval*.py"`.

## Profile supplier names

Run `python finding_eval/profile_suppliers.py` for an offline summary of the configured search fields in `data/input/ENG_ALL.csv`. The current configuration profiles only `THIRD_PARTY_NORMALISED_NAME`. Use `--eng-all path/to/register.csv` to select another register.

- `--top` prints the 20 most frequent cleaned names per field.
- `--csv` writes the summary to `finding_eval/results/supplier_profile.csv`.

The report counts empty values and distinct names before and after cleaning. Duplicate percentage counts repeated occurrences beyond the first, divided by the number of nonempty cleaned names. Several engagements can legitimately share one supplier.
