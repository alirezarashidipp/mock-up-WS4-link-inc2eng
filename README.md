# WS4 incident-to-engagement linking

This demo starts with an HSBC incident already attributed to a named supplier. One supplier can provide several services under different engagement IDs. Finding retrieves candidate engagements by supplier name. Linking checks which of them cover the supplier service or activity implicated in the failure. The relevant engagement may be outside the candidate list.

Both stages run from the project root and write to `data/output/`.

Open the [interactive pipeline](main_docs/index.html#assisted) in a browser. Toggle the five supplier groups in the simulated BT case to see how filtering changes recall, the number of Linking requests and the ranked results. The [Finding rules](main_docs/finding-rules.html) show both search modes and the two model requests. These pages run locally without credentials.

| Stage guide | Command | Output | One row per |
| --- | --- | --- | --- |
| [Finding candidates](app/finding/docs/README.md) | `python finding.py` or `python finding.py --llm` | `engagement_candidates.csv` | Matching incident–engagement pair, or one row for a selected incident with no candidate |
| [Linking incidents](app/linking/docs/README.md) | `python linking.py` | `engagement_links.csv` | Source row in the candidate file |

## Evaluate each stage independently

Fill the relevant two-column reference file with reviewed positives. After installing the project dependencies, run the chosen command from the project root. The evaluators read the original source CSVs in `data/input/` independently of production outputs.

| Guide | Golden source | Command | What counts as found |
| --- | --- | --- | --- |
| [Finding evaluation](finding_eval/README.md) | [input, must_be_found](finding_eval/golden_source.csv) | `python finding_eval/evaluate.py` | The retained candidates include the required original supplier name. Runs offline using `ENG_ALL.csv`. |
| [Assisted Finding evaluation](finding_eval/README.md#engagement-recall-before-and-after-filtering) | [incident_id, engagement_id](finding_eval/golden_engagements.csv) | `python finding_eval/evaluate.py --llm` | Finding retrieves the reviewed engagement and the supplier filter keeps it. Live model calls apply. |
| [Linking evaluation](linking_eval/README.md) | [incident_id, engagement_id](linking_eval/golden_source.csv) | `python linking_eval/evaluate.py` | The configured model returns `LINKED` for a reviewed pair from `CLASSIFIED_INCIDENTS.csv` and `ENG_ALL.csv`. This makes live provider requests. |

Reports contain `summary.csv` and `details.csv` under each evaluator's `results/`. Assisted Finding writes to `results/assisted/` and reports recall before and after filtering, candidate reduction and correct pairs removed. Try `python finding_eval/evaluate.py --example` for a synthetic report or `python finding_eval/evaluate.py --review data/output/engagement_candidates_review.csv` to score a saved review. Neither command calls the provider. Recall measures coverage of listed expectations. Positive examples alone cannot measure precision.

## Run the finder

Finding reads its input and output CSV header names from [finding_columns.yml](config/finding_columns.yml). The defaults below produce the candidate format used by Linking.

1. Put `CLASSIFIED_INCIDENTS.csv` in `data/input/`. It must contain the headers `class` and `classified_supplier_name`.
2. In the same folder, supply `ENG_ALL.csv` with `ENGAGEMENT_ID` and `THIRD_PARTY_NORMALISED_NAME`. Both Finding modes search only `THIRD_PARTY_NORMALISED_NAME`. A blank value produces no match for that engagement. Finding preserves `THIRD_PARTY_NAME` in the output when supplied.
3. Use UTF-8, comma-separated CSV files. The incident file has headers in the first row. For `ENG_ALL`, field names can run across the first row (one engagement per row) or down the first column (one engagement per column).

From the project root on Windows, run:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe finding.py
```

For subsequent offline runs, use the last command. The default search keeps up to 140 distinct engagements per incident.

For [LLM-assisted Finding](app/finding/docs/README.md#llm-assisted-finding), configure Linking's [OpenAI or Azure OpenAI settings](.env.example) in the project-root `.env`, then run `python finding.py --llm`. Live requests can incur charges. Both requests use the same incident fields — `classified_supplier_name`, `incident_description`, `supplier_product_or_service` and `problem_root_cause`. The second request adds only the numbered groups of supplier names found in the register.

With `--llm`, Finding searches the cleaned original name and up to five distinct suggestions from the model. Finding groups all matching engagement IDs by supplier name without a candidate limit. The model returns one decision per group in input order. A `1` keeps the group, including uncertain matches. A `0` removes a clearly different supplier. Inspect `data/output/engagement_candidates_review.csv` for the searches and each candidate's filtering decision.

To search for one supplier in the browser, run `.\.venv\Scripts\python.exe open_finding.py` from the project root. The [Finding playground](finding_playground/README.md) offers offline and live assisted searches. **Try BT example** runs a simulated case locally and shows both model requests, the 250 matches and the 70 retained engagements. Results stay in memory. Press Ctrl+C in that terminal to stop the local server.

## Read the results

Open `data/output/engagement_candidates.csv`. Finding selects rows whose `class` is exactly `SUPPLIER` and whose supplier name contains text. It skips the whole value `Unknown` regardless of case or surrounding whitespace. It cleans the incident name and every configured engagement search field, removing whole words such as `vendor`, `global`, `bureau`, `group`, `service`, `services` and `insurance`. It removes the phrases `success factors` and `marketing cloud`. For example, `SAP Success Factors` becomes `sap` and `Salesforce Marketing Cloud` becomes `salesforce`. It strips recognised legal endings such as `GmbH`, `Pte Ltd` and `Sdn Bhd` when a supplier name remains. For example, `B.T.` becomes `bt` and matches `BT UK`. With `--llm`, Finding also searches for `British Telecom` if the model suggests it. The candidate file retains the original source values.

For a search name of one to four characters after cleaning and space removal, `SUBSTRING` requires a whole word in the cleaned engagement field. For example, `ICE` matches `ICE Data Services` and skips `Office Supplies`. Queries of five or more characters can also match inside a word or across spaces. If neither `EXACT` nor `SUBSTRING` matches the field, these longer queries qualify for `FUZZY` at 50% Levenshtein similarity or higher against one or more adjacent words. [Matching rules](app/finding/docs/README.md#matching-rules-and-priority)

Filter `finding_status` in the candidate CSV to see the outcome for each selected incident. Both modes use the same candidate columns. Run Linking separately on this file.

| `finding_status` | Rows in `engagement_candidates.csv` |
| --- | --- |
| `MATCHED` | Offline Finding keeps up to 140 unique engagement IDs per incident. With `--llm`, it keeps every distinct match that passes the supplier filter. Both modes preserve original source values. |
| `NO_MATCH` | One row for an incident with a usable search name and no remaining candidates, including when the filter excludes every group. The original incident and its search name are retained. |
| `INVALID_NAME` | One row when the selected incident has an empty search name after cleaning. The original incident is retained. |

For both incident-only statuses, the engagement fields and match details are empty except for the search name when available. Finding keeps the strongest match per engagement ID. It ranks `EXACT` first, then `SUBSTRING`, then `FUZZY` by descending recorded similarity. The assisted search ranks matches from the original name and all suggestions together, then applies the supplier filter to every distinct engagement. [Candidate deduplication rules](app/finding/docs/README.md#candidate-deduplication)

- `standardised_supplier_name` holds the cleaned incident supplier name. Model suggestions never replace this value.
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

For example, if an Amazon name match returns 22 distinct engagements across hosting, connectivity and backup, Linking assesses 20 candidates in the first request and two in the second. If five are confirmed, one further request ranks those five and returns the strongest three. Set the input columns and their order for both Linking and Ranking in [linking_fields.yml](config/linking_fields.yml). Each request contains the incident, the engagement field definitions and the candidate records for that batch. Each of the 76 incident fields carries its column name, definition and value, including the classified supplier name and its cleaned form. The request lists `candidate_number` and the 38 engagement fields once in `engagements.columns`. Each array in `engagements.rows` holds one candidate's values in that order. A clear supplier identity conflict yields `NOT_LINKED` even when services match. [LLM input columns](app/linking/docs/input-fields.md)

For each candidate, Linking gathers evidence about the supplier service implicated in the failure and the engagement's scope, checks whether both records support a link, and records a decision and its rationale. `LINKED` requires defensible evidence from both records. `POSSIBLY_LINKED` requires a concrete service fit and a specific gap or conflict that prevents confirmation. `NOT_LINKED` requires evidence that excludes the candidate. `INSUFFICIENT_EVIDENCE` applies when the available information cannot establish or exclude a service fit, including when only the supplier name matches.

For each candidate, the prompt asks what went wrong based on the incident and what work the supplier agreed to do based on the engagement. The model must leave gaps in either record unfilled. It gives confirmed findings more weight than initial guesses and separates causes from downstream effects. The rationale explains the decision. Confidence describes how sure the model is that it chose the right label.

Open `data/output/engagement_links.csv`. The CSV contains the original candidate rows and columns in source order, followed by seven assessment columns. Citations are optional for every decision, including `LINKED`. Each citation column stores the names supplied by the model, one per line, or `[]` when none are supplied. Linking accepts those names during assessment and resume even when the referenced source column is missing or empty. A single confirmed engagement receives `Rank 1` locally with a blank `link_rank_reason`. Resume clears any previous rank reason for a sole confirmed engagement. When two or more engagements are confirmed, the model ranks up to three using service fit, component fit, contractual scope, location and dates, and directness of evidence. Only these engagements receive a rank and reason. The CSV is saved after ranking succeeds. Rerun with the same input to continue from the first pending incident. Resume converts matching legacy snapshots to seven output columns and preserves completed decisions. [Output columns and recovery](app/linking/docs/README.md)
