# Finding candidate engagements

[Documentation](../README.md) · [Interactive rules](../finding-rules.html) · [12 worked examples](matching.html) · [BT simulation](../index.html#assisted) · [Playground](playground.md) · [Evaluation](evaluation.md) · [Linking](../linking/README.md)

Finding takes an incident already attributed to a supplier and retrieves that supplier’s possible engagements. One company can provide several services. A name match gets an engagement into consideration. Linking then checks which services the engagement actually covers.

## Run and data flow

Install the [project dependencies](../../README.md), prepare the [two input CSVs](#input-files-and-formats) and run one command from the project root.

| Mode | Command | How it selects candidates |
| --- | --- | --- |
| Offline | `.\.venv\Scripts\python.exe finding.py` | Search the cleaned incident supplier name locally. |
| [LLM-assisted](#llm-assisted-finding) | `.\.venv\Scripts\python.exe finding.py --llm` | Add suggested supplier names, search locally, then ask the model to check supplier identity. Live requests can incur charges. |

Both modes read the column mapping, select eligible incidents, clean names on both sides and compare each query with the configured engagement fields. Finding keeps the strongest match per incident and engagement ID. **The limit is 140 distinct engagement IDs per incident**, applied once across all search names, before any supplier filtering.

Finding loads both tables into memory and saves one incident at a time in `data/output/engagement_candidates.csv`. The final counts show selected source rows and output rows by [status](#output-candidate-file). Wait for Finding to finish before running `python linking.py` or evaluating the review. If a run stops, [resume it with the same command](#save-and-resume-finding).

For a single supplier, run `.\.venv\Scripts\python.exe open_finding.py`. The [playground](playground.md) shows matches, model inputs, responses and group decisions in memory. The BT example is simulated. Press Ctrl+C in the terminal to stop the server.

## Input files and formats

| File | Required headers with the current [column mapping](../../config/finding_columns.yml) |
| --- | --- |
| `data/input/CLASSIFIED_INCIDENTS.csv` | `class`, `classified_supplier_name` |
| `data/input/ENG_ALL.csv` | `ENGAGEMENT_ID`, `THIRD_PARTY_NORMALISED_NAME` |

Supply a nonblank `incident_id` and `ENGAGEMENT_ID` on every pair that will go to Linking. Finding can run without the incident identifier column and allows blank ID values. It uses the source row position in place of a missing ID for deduplication.

Use UTF-8 with or without a BOM, comma separators and unique, nonempty headers with the exact configured spelling and case. Incident headers go in the first row. The engagement reader accepts two layouts.

- **Horizontal** uses the first row for headers and each following row for one engagement.
- **Vertical** uses the first column for headers and each following column for one engagement. If the required headers are missing in the first row, the reader checks the first column. It discards empty field rows, pads shorter rows with empty values and transposes the table.

The reader skips completely empty records and rejects nonempty records with a different number of fields from the headers. Quote source values containing commas, quotes or line breaks.

### Choosing supplier fields

The current mapping searches **only** `THIRD_PARTY_NORMALISED_NAME`. A blank value skips that engagement even when `THIRD_PARTY_NAME` contains the supplier. The assisted filter also uses the normalised name alone for grouping.

```yaml
engagement:
  identifier: ENGAGEMENT_ID
  search_columns_eng:
    - THIRD_PARTY_NORMALISED_NAME
```

List one or more distinct, nonblank headers in `engagement.search_columns_eng`. Finding searches available fields in this order, skips absent fields and stops with an error if none are present. Order breaks ties within a row. For assisted searches, include only supplier name fields because the filter sends their source values to the provider. The field name `supplier_number` is reserved for local group numbers.

## Incident selection and shared name cleaning

Finding requires `class` to equal `SUPPLIER` exactly. It skips blank or whitespace-only supplier names and the whole value `Unknown` after trimming and ignoring case. These rows produce no output. `Unknown Ventures` remains eligible. `Solutions Ltd` also qualifies, but cleaning removes every word, leading to `INVALID_NAME`.

The [shared cleaner](../../app/finding/clean_names.py) applies the same rules to incident names, engagement fields and suggested alternatives.

1. Lowercase the name, delete periods, expand `&` to `and` and replace the separators below with spaces.
2. Split on whitespace and remove the listed two-word phrases.
3. Check terminal legal endings, trying two words before one. Strip the ending only when the remaining name will still contain a letter or digit after ordinary word removal.
4. Remove listed whole words anywhere in the name and join the remaining tokens with single spaces. Preserve digits and apostrophes.

| Set | Values |
| --- | --- |
| Phrases | `success factors`, `marketing cloud` |
| Common words | `a`, `an`, `and`, `of`, `on`, `the`, `holding`, `holdings`, `llm`, `partners`, `solution`, `solutions`, `vendor`, `global`, `bureau`, `group`, `service`, `services`, `insurance` |
| Legal terms removed anywhere | `company`, `corp`, `corporation`, `inc`, `incorporated`, `limited`, `llc`, `llp`, `ltd`, `plc` |
| Terminal legal endings | `gmbh`, `sarl`, `ltda`, `pte ltd`, `pty ltd`, `pvt ltd`, `sdn bhd`, `sendirian berhad`. Each two-word ending also matches its joined spelling as a whole word. |
| Separators | Semicolons, commas, colon, Arabic semicolon and comma, round, square and curly brackets, hyphen, en dash, em dash, underscore, slash, backslash, vertical bar, straight and curly double quotes |

`Orion Pte.Ltd.` and `Orion GmbH` both become `orion`. `ServiceNow Services` becomes `servicenow`. `A.B.C. & Studio 24 Ltd.` becomes `abc studio 24`. Cleaning can also make different names identical. For example, `Acme Holdings` and `Acme Solutions` both become `acme`.

### Engagement name preparation

Finding keeps the words of each usable engagement field for short-name and fuzzy comparisons. It also keeps a copy without spaces for full-name and longer substring comparisons. On the incident side, the cleaned name keeps its spaces in `standardised_supplier_name`. The search query removes those spaces.

| Incident source | Saved cleaned name | Query | Engagement source | Compact comparison |
| --- | --- | --- | --- | --- |
| `The North-Star (Solutions); PLC` | `north star` | `northstar` | `North Star` | `northstar` |

## Matching rules and priority

For each available field in YAML order, Finding tries the methods below in order and passes the first successful method for **each field** to deduplication. Length means the number of characters in the query after removing spaces.

| Priority | Method | Query length | Rule | Example |
| --- | --- | --- | --- | --- |
| 1 | `EXACT` | 1+ | The entire cleaned field equals the query after removing spaces. | `PINGidentity` matches `Ping Identity`. |
| 2 | `SUBSTRING` | 1–4 | A whole word in the cleaned field equals the query. | `ICE` matches `ICE Data Services` and skips `Office Supplies`. `INE` matches `UK-INE` and skips `Online`. |
| 2 | `SUBSTRING` | 5+ | The query occurs anywhere in the compact field, including across word boundaries. | `northstar` matches `North Star UK`. |
| 3 | `FUZZY` | 5+ | One or more consecutive cleaned words reach at least 70% Levenshtein similarity. | `Microsfot` matches `Microsoft Ltd` at 77.78%. |

Under the current mapping, an incident naming `AXA` matches `THIRD_PARTY_NORMALISED_NAME = AXA UK` by `SUBSTRING`. A separate `THIRD_PARTY_NAME = AXA` on that record has no effect. `BT` in `btartbox` and `XY` in `XYartbox` both fail the whole-word test. `IBM` against `IBN` is too short for fuzzy matching.

### Fuzzy comparison

`fuzzy-match==0.0.1` computes `1 - edit_distance / max(query_length, candidate_length)`. Insertion, deletion and substitution each cost one. Swapping adjacent letters can cost two edits. Finding joins contiguous words without spaces, skipping lengths that cannot meet the threshold. It records the **first qualifying span** in that field, rounded to two decimal places as a percentage.

For `Cisco` against `Syscom misco`, the first word scores 50% and fails. Finding continues and accepts `misco` at 80%. For `NorthPoint` against `SouthPrint NorthPoinx`, the first word scores exactly 70% and passes. Finding stops there even though the next word would score 90%. [Explore 12 matching examples](matching.html)

## Candidate deduplication

Finding keeps one full source row per `(incident_id, ENGAGEMENT_ID)` pair. The same engagement can qualify independently for several incidents.

1. Keep the strongest method for the pair, in the order `EXACT`, `SUBSTRING`, `FUZZY`. For several fuzzy matches, keep the highest recorded score.
2. On equal method and score, retain the first matching source record. Within a record, the first tied field in YAML order wins.
3. Rank distinct engagements in the same method order, sorting fuzzy matches by descending score. Equally ranked IDs stay in first-match order, even at the cutoff. If 140 or more IDs match exactly, the first 140 fill the shortlist.

For example, if `I01` matches `E07` by both `FUZZY` and `EXACT`, the pair ranks as `EXACT`. Incident `I02` gets its own assessment of `E07`. The [candidate limit](../../app/finding/deduplicate_candidates.py) is shared by both modes.

**Repeated incident IDs** follow the order of their first appearance. Offline, a real match takes precedence over an incident-only row. If every occurrence misses, Finding keeps the first usable name or the first selected row if all are invalid. Assisted Finding processes each ID once, preferring a usable name. If usable rows disagree on any of the four model inputs, the run stops before contacting the provider. Blank IDs stay separate.

## LLM-assisted Finding

Configure [OpenAI or Azure OpenAI](../../.env.example) in the project-root `.env` with a model supporting structured responses and the configured temperature. Run `python finding.py --llm` in the project environment. The [Finding prompts](../../app/finding/prompt.yml) use the same four incident fields in both requests.

- `classified_supplier_name`
- `incident_description`
- `supplier_product_or_service`
- `problem_root_cause`

Missing optional columns are sent as `null`. Skipped incidents, empty cleaned names and a register with no searchable name require no request.

1. **Expand the supplier name.** The first call requests zero to four alternatives. Finding searches the cleaned original plus up to four usable suggestions, for a maximum of five search terms. It cleans suggestions, skips empty names and `Unknown`, and removes duplicates after stripping spaces. For `B.T.`, a suggestion of `British Telecom` adds `british telecom` alongside `bt`. For `Vendor G.C.P.`, the offline query `gcp` finds `GCP Support`. A suggestion of `Google` can also retrieve `Google LLC`.
2. **Search locally.** Finding ranks matches from all names together. The first 140 distinct engagement IDs form a single shortlist. A stronger suggested-name match can outrank a weaker original-name match. The cleaned original always remains in `standardised_supplier_name`.
3. **Check supplier identity.** If the shortlist contains candidates, Finding groups them by the combination of configured source name fields. It ignores case and collapses whitespace. One request sends all groups in first-appearance order with a local `supplier_number` and the first spelling of each group’s fields. The model sees the incident context and these groups. It receives no list of suggestions from the first call. A difference in service alone cannot exclude the supplier. Linking evaluates the service scope later.

Call 2 sends the same four incident fields and a `suppliers` table. The header appears once. Each row follows that column order. With the current configuration the table looks like this.

```json
{
  "suppliers": {
    "columns": ["supplier_number", "THIRD_PARTY_NORMALISED_NAME"],
    "rows": [[1, "BT"], [2, "British Telecom"], [3, "BT Dental"]]
  }
}
```

The filter returns one integer per data row in input order. A `1` keeps a plausible or uncertain match. A `0` excludes a clearly different supplier. For example, `{"keep":[1,1,0]}` removes every engagement in group 3. A failed request, an invalid value or a decision count different from the row count stops the run.

**One decision applies to the whole group**, including matches from the original query. Excluding a group with 40 IDs removes all 40. If the filter removes 30 of 140 engagements, 110 remain. Finding never pulls in lower-ranked IDs to replace exclusions. If all groups are excluded, the incident receives one `NO_MATCH` row. Try changing the group decisions in the [simulated BT case](../index.html#assisted).

## Output candidate file

`data/output/engagement_candidates.csv` contains the original incident columns followed by the original engagement columns, each in source order. The writer preserves source values, including leading zeros and embedded line breaks. It prefixes a conflicting engagement header with `ENG.` and rejects any remaining duplicates. The file uses UTF-8 with a BOM and always contains headers, even if no incidents qualify.

The [mapping](../../config/finding_columns.yml) names the six appended columns in this order. Keep the default headers for the standard Linking workflow.

| Column | Value |
| --- | --- |
| `standardised_supplier_name` | Cleaned original incident supplier name, with spaces preserved |
| `matched_supplier_column` | Source field that produced the retained match |
| `match_type` | `EXACT`, `SUBSTRING` or `FUZZY` |
| `found_name_in_source` | Full original value of the matched engagement field |
| `fuzzy_similarity_pct` | First qualifying span’s similarity in the winning fuzzy field, on a 0–100 scale rounded to two decimal places. Blank for all other rows. |
| `finding_status` | Outcome for this row, configurable through `candidate.status` |

| Status | Rows written for a selected incident |
| --- | --- |
| `MATCHED` | One row per retained engagement ID. |
| `NO_MATCH` | One incident-only row with a usable search name and no retained candidates, including when the supplier filter excludes every group. |
| `INVALID_NAME` | One incident-only row when cleaning leaves no usable name. |

Incident-only rows preserve the incident values and leave engagement fields and match details empty. Linking copies those rows with empty assessment fields and assesses up to 20 distinct matched candidates per incident per request. When comparing runs, [use separate Linking outputs](../linking/README.md#saving-and-resuming) because resume requires matching source rows.

### Review the results

Assisted runs also write two CSVs under `data/output/`. They use `alternative_names` differently.

| File | How to read it |
| --- | --- |
| `supplier_name_expansion.csv` | One row per processed incident. `alternative_names` holds the raw JSON list from the model. `search_names` holds a JSON list of the cleaned original and usable suggestions. `expansion_status` is `EXPANDED` even for an empty suggestion list, or `SKIPPED` if there is no usable query or searchable register name. |
| `engagement_candidates_review.csv` | One row per shortlisted engagement, including exclusions. `alternative_names` lists cleaned suggestions on separate lines. `matched_query` identifies the winning name and `query_source` records `STANDARDISED` or `SUGGESTED`. `supplier_number` identifies the group within the incident. |

In the review, `filter_decision` starts as `PENDING` and changes to `KEPT` or `EXCLUDED`. An incident with no initial candidates gets one review row marked `NO_MATCH` or `INVALID_NAME`. If the filter excludes every candidate, the review retains those exclusions while the candidate file shows `NO_MATCH`. Offline runs leave earlier assisted review files in place.

Use the [Finding evaluator](evaluation.md) to check reviewed names against [name pairs](../../finding_eval/golden_source.csv) or measure engagement recall before and after filtering against [reviewed IDs](../../finding_eval/golden_engagements.csv). The evaluator can replay a completed review with `--review data/output/engagement_candidates_review.csv`, show a synthetic report with `--example` or make live requests with `--llm`. Inspect correct engagements lost to group exclusions. Positive examples alone cannot measure precision.

## Save and resume Finding

**Repeat the interrupted command without `--restart`.** Finding verifies the run settings and saved data, skips completed incidents and continues from the last saved stage. For example, after a failed filter request, `python finding.py --llm` reuses the saved expansion and ranked matches and retries only the filter for that incident.

| Checkpoint stage | What Finding has saved | Next action |
| --- | --- | --- |
| `READY` | The completed incident count and any committed outputs, in incident order. | Process the next incident. |
| `EXPANDED` | Raw suggestions, including an empty list for a skipped expansion. | Write or restore the expansion row and search locally. |
| `SEARCHED` | The ranked shortlist, including the winning register row and match details for each ID. | Prepare the `PENDING` review and filter the groups. With no candidates, save the incident-only outcome. |
| `FILTERED` | Validated supplier group decisions. | Write final review and candidate rows without repeating the filter request. |
| `COMPLETE` | All assisted outputs are complete. | An unchanged rerun makes no model calls. |

Offline runs save `READY` after each completed incident and remove the checkpoint on success. The next offline run then starts from the beginning. Assisted runs retain `COMPLETE`. The playground and evaluators run independently of these checkpoints.

Finding replaces `engagement_candidates_progress.csv` after each saved stage. It records the input signature, completed incident count, stage, current work and committed portion of each output. On recovery, Finding verifies committed data and rewrites any unfinished incident from its saved position. A provider call interrupted before its response is saved may run again. When a previous review exists, the first new shortlist uses `engagement_candidates_review_pending.csv` until the first incident succeeds.

Keep the input CSVs, mapping, mode, candidate limit and matching thresholds unchanged. Assisted runs also check prompts, expansion limit, provider and model settings. Changed settings or damaged committed data stop recovery. Restore the original files or choose a separate output for a new run.

**To intentionally start over**, copy any results you want to keep first. Then run `python finding.py --restart` or `python finding.py --llm --restart`. This replaces saved progress and results. Repeating live requests can incur new charges.

The [Python entry point](../../finding.py) accepts `input_dir`, `output_file` and `columns_file`, plus the keyword arguments `use_llm=True` and `restart=True`. Defaults resolve from the project root. A custom output such as `batch.csv` uses `batch_progress.csv` and, for assisted runs, `batch_expansion.csv` and `batch_review.csv` beside it.

## Troubleshooting and code map

| Symptom | What to check |
| --- | --- |
| Missing file, header or row width error | Verify [file names, layout](#input-files-and-formats), exact header spelling, comma quoting and field counts. |
| No output row for an incident | Check the exact `SUPPLIER` class and whether the source name is blank or `Unknown`. |
| `NO_MATCH` | Check the cleaned name, the normalised field, short-name boundaries and any excluded groups in the assisted review. |
| Combined header conflict | Resolve duplicate headers that remain after the `ENG.` prefix. |
| Locked output or failed write | Close any program holding the CSV, check the destination and rerun the same command. Only one Finding process can write to that candidate path at a time. |

| Step | Implementation |
| --- | --- |
| Read and select | [Incidents](../../app/finding/read_incidents.py), [engagements](../../app/finding/read_suppliers.py), [CSV reader](../../app/finding/read_files.py), [incident selection](../../app/finding/select_incidents.py) |
| Prepare names | [Shared cleaner](../../app/finding/clean_names.py), [incident names](../../app/finding/clean_incidents.py), [engagement names](../../app/finding/clean_suppliers.py) |
| Match and rank | [Field comparisons](../../app/finding/match_rows.py), [deduplication and cutoff](../../app/finding/deduplicate_candidates.py) |
| Expand and filter | [Assisted workflow](../../app/finding/assisted.py), [model inputs and validation](../../app/finding/supplier_llm.py), [prompts](../../app/finding/prompt.yml) |
| Save and recover | [CSV headers and writer](../../app/finding/save_csv.py), [checkpoint and incident writes](../../app/finding/progress.py) |
