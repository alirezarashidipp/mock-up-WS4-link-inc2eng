# Finding evaluation

Use this offline check to see whether the current Finding rules retrieve each supplier name you expect. It reads [golden_source.csv](golden_source.csv) and `data/input/ENG_ALL.csv`. It requires no incident file, candidate file or model connection.

## Run

1. Install the [project dependencies](../README.md#run-the-finder) and supply `ENG_ALL.csv` in the [Finding input format](../app/finding/docs/README.md#input-files-and-formats).
2. Enter one required name per row in the UTF-8 golden CSV. Keep the two headers in the supplied order. Use a name as recorded in a configured engagement search field. The following rows are illustrative.

   ```csv
   input,must_be_found
   AWS,Amazon
   AWS,Amazon USA
   GCP,Google LLC
   ```

3. From the project root, run `python finding_eval/evaluate.py`. On Windows you can use `.\.venv\Scripts\python.exe finding_eval/evaluate.py`.

Each distinct input becomes one supplier incident for the search. The script trims the input and keeps its spelling. Empty values, duplicate expectations and an empty reference list stop the run. It uses the current selection, name cleaning, incident aliases, search fields, matching rules, deduplication and candidate limit. It leaves `data/output/` untouched.

## Read the reports

Each successful run replaces two CSVs in `finding_eval/results/`.

- **details.csv** has one row per expectation in golden source order. Next to `must_be_found`, `found_name_in_source` shows the first matching value from `ENG_ALL.csv` with its original spelling and spacing. Comparison ignores case and differences in whitespace. Punctuation and legal suffixes matter. A `FOUND` row includes the match details. A `MISSED` row leaves the source name and match details blank. Extra names produce no rows.
- **summary.csv** shows expected, found and missed name counts, recall and total retained candidates per input. The final `Overall` row divides the total found by the total expected. For example, finding three of four required names gives 75% recall.

`position` starts at 1 in the final candidate list. If three different engagement IDs return the same name, they occupy three positions and contribute three to `total_candidates`. The name counts once at its first position. `match_type` records the method at that position. `similarity` is the recorded percentage for a fuzzy match and stays blank for other methods. An incident with zero matches contributes zero candidates.

The score measures coverage of the listed names. A supplier name can occur on many engagements, so 100% name recall alone cannot establish that a smaller candidate limit would retain every required engagement ID.

Run the synthetic checks with `python -m unittest discover -s tests -p "test_finding_eval.py"`.
