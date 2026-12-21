# WS4 incident-to-engagement linking

This demo starts with an HSBC incident already attributed to a named supplier. One supplier can provide several services under different engagement IDs. Finding retrieves candidate engagements by supplier name. Linking checks which of them cover the supplier service or activity implicated in the failure. The relevant engagement may be outside the candidate list.

Both stages run from the project root and write to `data/output/`.

| Stage guide | Command | Output | One row per |
| --- | --- | --- | --- |
| [Finding candidates](app/finding/docs/README.md) | `python finding.py` | `engagement_candidates.csv` | Matching incident–engagement pair, or one row for a selected incident with no candidate |
| [Linking incidents](app/linking/docs/README.md) | `python linking.py` | `engagement_links.csv` | Source row in the candidate file |

## Evaluate each stage independently

Fill the two columns in the relevant `golden_source.csv` with reviewed examples. After installing the project dependencies, run either command from the project root. Each evaluator reads its own reference list and the original source CSVs in `data/input/`. Both work without any files in `data/output/`.

| Guide | Golden source | Command | What counts as found |
| --- | --- | --- | --- |
| [Finding evaluation](finding_eval/README.md) | [input, must_be_found](finding_eval/golden_source.csv) | `python finding_eval/evaluate.py` | The retained candidates include the required original supplier name. Runs offline using `ENG_ALL.csv`. |
| [Linking evaluation](linking_eval/README.md) | [incident_id, engagement_id](linking_eval/golden_source.csv) | `python linking_eval/evaluate.py` | The configured model returns `LINKED` for a reviewed pair from `CLASSIFIED_INCIDENTS.csv` and `ENG_ALL.csv`. This makes live provider requests. |

Each evaluator writes `results/summary.csv` and `results/details.csv` inside its own folder. Finding places the original matched name in `found_name_in_source` beside `must_be_found` in `details.csv`. Recall is the percentage of listed expectations found. Both lists contain positive examples only, so precision cannot be inferred from these reports.

## Run the finder

Finding reads its input and output CSV header names from [finding_columns.yml](config/finding_columns.yml). The defaults below produce the candidate format used by Linking.

1. Put `CLASSIFIED_INCIDENTS.csv` in `data/input/`. It must contain the headers `class` and `classified_supplier_name`.
2. In the same folder, supply `ENG_ALL.csv` with the engagement identifier and at least one field from `engagement.search_columns_eng`. Finding searches `THIRD_PARTY_NAME` first, then `THIRD_PARTY_NORMALISED_NAME`. Add, remove or reorder headers in this list to choose which fields Finding searches.
3. Use UTF-8, comma-separated CSV files. The incident file has headers in the first row. For `ENG_ALL`, field names can run across the first row (one engagement per row) or down the first column (one engagement per column).

From the project root on Windows, run:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe finding.py
```

For subsequent runs, use the last command.

To search for one supplier in the browser, run `.\.venv\Scripts\python.exe open_finding.py` from the project root. The [Finding playground](finding_playground/README.md) displays matches in memory. Press Ctrl+C in that terminal to stop the local server.

## Read the results

Open `data/output/engagement_candidates.csv`. Finding selects rows whose `class` is exactly `SUPPLIER` and whose supplier name contains text. It skips the whole value `Unknown` regardless of case or surrounding whitespace. It cleans the incident name and every configured engagement search field, removing whole words such as `vendor`, `global`, `bureau`, `group`, `service`, `services` and `insurance`. It removes the phrases `success factors` and `marketing cloud`. For example, `SAP Success Factors` becomes `sap` and `Salesforce Marketing Cloud` becomes `salesforce`. The joined incident name `SuccessFactors` maps to `sap` through the alias file. It strips recognised legal endings such as `GmbH`, `Pte Ltd` and `Sdn Bhd` when a supplier name remains. It then applies whole-name YAML aliases to the incident name only. For example, `Vendor GCP` becomes `google` and matches `Google LLC`. The source spelling `google clould platfrom` also maps to `google`. Both `AWS` and `Amazon Web Services` map to `amazon`. The candidate file retains the original source values.

For a search name of one to four characters after alias replacement and space removal, `SUBSTRING` requires a whole word in the cleaned engagement field. For example, `ICE` matches `ICE Data Services` and skips `Office Supplies`. Queries of five or more characters can also match inside a word or across spaces. If neither `EXACT` nor `SUBSTRING` matches the field, these longer queries qualify for `FUZZY` at 50% Levenshtein similarity or higher against one or more adjacent words. [Matching rules](app/finding/docs/README.md#matching-rules-and-priority)

Finding writes one CSV. Filter its `finding_status` column to see the outcome for each selected incident.

| `finding_status` | Rows in `engagement_candidates.csv` |
| --- | --- |
| `MATCHED` | Up to 140 unique engagement IDs per incident, with original values from both sources. |
| `NO_MATCH` | One row for an incident with a usable search name and zero matching engagements. The original incident and its search name are retained. |
| `INVALID_NAME` | One row when the selected incident has an empty search name after cleaning and alias replacement. The original incident is retained. |

For both incident-only statuses, the engagement fields and match details are empty except for the search name when available. Finding keeps the strongest match per engagement ID, then selects up to 140 IDs per incident. It ranks `EXACT` first, then `SUBSTRING`, then `FUZZY` by descending recorded similarity. Equally ranked IDs retain their first-match order. [Candidate deduplication rules](app/finding/docs/README.md#candidate-deduplication)

- `standardised_supplier_name` holds the incident name used in the comparison.
- `matched_supplier_column` identifies the field that produced the retained match. When fields in the same row tie on method, the first in YAML order wins.
- `match_type` records `EXACT`, `SUBSTRING` or `FUZZY`.
- `found_name_in_source` contains the full original ENG_ALL value from the matched column.
- `fuzzy_similarity_pct` holds the first qualifying word span's similarity in the retained field, rounded to two decimal places. For example, `Microsoft` against `Microsift` gives `88.89`. Other rows leave this cell empty.

## Link incidents to engagements

1. Place the Finding output at `data/output/engagement_candidates.csv`. Linking groups `MATCHED` rows by `incident_id` for assessment. It copies `NO_MATCH` and `INVALID_NAME` rows to its output in source order with seven empty assessment fields.
2. Configure the existing OpenAI or Azure OpenAI connection in the project-root `.env`. See [.env.example](.env.example) for the provider settings and `LLM_TEMPERATURE`. Use a model or deployment that supports structured outputs and the configured temperature.
3. Run `.\.venv\Scripts\python.exe linking.py` from the project root.

Linking and its evaluator read the assessment prompt from [prompt.yml](app/linking/prompt.yml). The [prompt archive](app/linking/docs/README.md#prompt-archive) keeps earlier versions for reference.

Linking sends up to 20 distinct engagements from one incident per request. Requests run sequentially and repeat the incident in each batch. Both OpenAI and Azure OpenAI use a 180-second SDK request timeout.

For example, if an Amazon name match returns 22 distinct engagements across hosting, connectivity and backup, Linking assesses 20 candidates in the first request and two in the second. If five are confirmed, one further request ranks those five and returns the strongest three. Set the input columns and their order for both Linking and Ranking in [linking_fields.yml](config/linking_fields.yml). Each request contains the incident, the engagement field definitions and the candidate records for that batch. Each of the 76 incident fields carries its column name, definition and value, including the classified supplier name and the search name after aliases. The request lists `candidate_number` and the 38 engagement fields once in `engagements.columns`. Each array in `engagements.rows` holds one candidate's values in that order. A clear supplier identity conflict yields `NOT_LINKED` even when services match. [LLM input columns](app/linking/docs/input-fields.md)

For each candidate, Linking gathers evidence about the supplier service implicated in the failure and the engagement's scope, checks whether both records support a link, and records a decision and its rationale. `LINKED` requires defensible evidence from both records. `POSSIBLY_LINKED` requires a concrete service fit and a specific gap or conflict that prevents confirmation. `NOT_LINKED` requires evidence that excludes the candidate. `INSUFFICIENT_EVIDENCE` applies when the available information cannot establish or exclude a service fit, including when only the supplier name matches.

For each candidate, the prompt asks what went wrong based on the incident and what work the supplier agreed to do based on the engagement. The model must leave gaps in either record unfilled. It gives confirmed findings more weight than initial guesses and separates causes from downstream effects. The rationale explains the decision. Confidence describes how sure the model is that it chose the right label.

Open `data/output/engagement_links.csv`. The CSV contains the original candidate rows and columns in source order, followed by seven assessment columns. Citations are optional for every decision, including `LINKED`. Each citation column stores the names supplied by the model, one per line, or `[]` when none are supplied. Linking accepts those names during assessment and resume even when the referenced source column is missing or empty. A single confirmed engagement receives `Rank 1` locally with a blank `link_rank_reason`. Resume clears any previous rank reason for a sole confirmed engagement. When two or more engagements are confirmed, the model ranks up to three using service fit, component fit, contractual scope, location and dates, and directness of evidence. Only these engagements receive a rank and reason. The CSV is saved after ranking succeeds. Rerun with the same input to continue from the first pending incident. Resume converts matching legacy snapshots to seven output columns and preserves completed decisions. [Output columns and recovery](app/linking/docs/README.md)
