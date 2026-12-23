# Linking evaluation

[Documentation](../README.md) · [Linking](README.md) · [Evaluator](../../linking_eval/evaluate.py)

Measure how often the model confirms reviewed incident and engagement pairs. This check reads the source CSVs directly. It runs independently of Finding, its evaluation and the candidate CSV.

## Run

1. Add reviewed positive pairs to [golden_source.csv](../../linking_eval/golden_source.csv) with the two supplied headers. Use one row per pair. Keep identifiers as text to preserve leading zeros. The following rows are illustrative.

   ```csv
   incident_id,engagement_id
   INC001,ENG001
   INC001,ENG003
   INC002,ENG007
   ```

2. Supply `data/input/CLASSIFIED_INCIDENTS.csv` with `incident_id` and `data/input/ENG_ALL.csv` with `ENGAGEMENT_ID`. The engagement register accepts headers across the first row or down the first column. Include the [configured evidence fields](../../config/linking_fields.yml) needed to assess the service and scope.
3. Install the [project dependencies](../../README.md) and set up the [Linking provider](README.md#run-linking). Running this evaluator sends selected data to that provider and can incur usage charges.
4. From the project root, run `python linking_eval/evaluate.py`. On Windows you can use `.\.venv\Scripts\python.exe linking_eval/evaluate.py`.

## How the check works

The evaluator trims surrounding ID whitespace, preserves case and checks every pair before contacting the model. An empty list, a blank ID, a duplicate pair, a missing ID or conflicting selected fields for the same requested ID stops the run. Repeated identical records are accepted.

The evaluator uses the existing Linking prompt, field definitions, connection and response validation. It keeps a supplied `standardised_supplier_name`. If that field is blank, the evaluator cleans `classified_supplier_name` with the shared Finding cleaner to derive it. This step supplies context to the model without searching for candidates.

Only reviewed pairs reach the model. Requests group up to 20 engagements from the same incident. Each response maps back by local candidate number. This evaluation skips ranking.

## Read the reports

Each completed run replaces two CSVs in `linking_eval/results/`. The main pipeline files in `data/output/` stay untouched.

- **details.csv** follows golden row order and records both IDs, `model_decision`, `confidence`, `status` and `link_rationale`. Only `LINKED` counts as `FOUND`. All other decisions count as `MISSED`.
- **summary.csv** lists the number of incidents, expected links, counts for all four decisions, missed links and recall. If the model confirms three of four reviewed pairs, recall is 75%.

Recall is the number of reviewed pairs labelled `LINKED` divided by the total number of reviewed pairs. Every pair has equal weight, so an incident with three reviewed engagements contributes three observations. Positive pairs alone cannot measure precision or false positives. This check also leaves candidate retrieval and ranking quality unmeasured.

## Saving and resuming

After each completed incident, the evaluator saves an `in_progress_*.csv` in the results folder. Rerun after an interruption to reuse completed incidents with matching inputs, prompt, field definitions, model name and temperature. A failed incident is assessed again. Successful completion removes the matching progress file so the next run measures a fresh set of decisions.

## Offline checks

Run `python -m unittest discover -s tests -p "test_linking_eval.py"` for synthetic inputs and mocked responses. These [tests](../../tests/test_linking_eval.py) run offline.
