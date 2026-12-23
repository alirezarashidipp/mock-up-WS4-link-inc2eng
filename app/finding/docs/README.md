# Finding candidate engagements

Finding retrieves candidate engagements by supplier name. The default search runs offline and keeps up to 140 distinct engagements per incident. [LLM-assisted Finding](#llm-assisted-finding) expands the search and checks supplier identity for every matching engagement. Linking separately checks which engagements cover the service involved in the incident. [Project guide](../../../README.md) · [Linking guide](../../linking/docs/README.md)

## Run and data flow

Install the dependencies using the project guide, then run this command from the project root.

```powershell
.\.venv\Scripts\python.exe finding.py
```

The offline command performs these steps in order.

1. Load the CSV column mappings from YAML.
2. Read the incident CSV and select supplier-attributed rows.
3. Clean incident supplier names.
4. Read ENG_ALL and clean the available fields listed in `engagement.search_columns_eng`.
5. Compare each selected incident with every engagement record and yield each matching field.
6. Keep the strongest match for each incident–engagement pair, rank the engagements and retain up to 140 per incident. Keep one status row for each selected incident with zero candidates.
7. Save all results in `engagement_candidates.csv` and print the counts.

Paths are relative to the project root in `finding.py`. Python callers can supply `input_dir`, `output_file` and `columns_file` to `main()`. [Entry point](../../../finding.py)

To try a single supplier in the [Finding playground](../../../finding_playground/README.md), run `.\.venv\Scripts\python.exe open_finding.py` from the project root and press Ctrl+C in the terminal when finished. Choose offline search, live assisted search or the simulated BT example. The playground displays the inputs and outputs of each model call, the matches and group decisions in memory.

To measure offline name recall, add reviewed name pairs to [finding_eval/golden_source.csv](../../../finding_eval/golden_source.csv) and run `python finding_eval/evaluate.py`. To compare assisted results before and after supplier filtering, add reviewed incident and engagement IDs to [golden_engagements.csv](../../../finding_eval/golden_engagements.csv). The [Finding evaluator](../../../finding_eval/README.md) can run live with `--llm`, replay the saved review with `--review data/output/engagement_candidates_review.csv` or show a synthetic report with `--example`.

## LLM-assisted Finding

The [interactive BT case](../../../main_docs/index.html#assisted) illustrates both model calls, supplier groups and the handoff to Linking. Change the simulated decisions to see which known engagements survive.

Set up the same [OpenAI or Azure OpenAI settings](../../../.env.example) as Linking in the project-root `.env`. Use a model that supports structured responses and the configured temperature. Run this command from the project root or call `finding.main(use_llm=True)` in Python.

```powershell
.\.venv\Scripts\python.exe finding.py --llm
```

This mode makes live requests using the [Finding prompts](../prompt.yml) and can incur charges. Both requests use the same four incident fields — `classified_supplier_name`, `incident_description`, `supplier_product_or_service` and `problem_root_cause`. Missing optional columns are sent as `null`. Skipped incidents, invalid names and an empty engagement register require no model call.

1. **Expand the name.** The first request asks for up to five other names for the same supplier. Finding cleans the suggestions, skips empty values and `Unknown`, and removes duplicates after stripping spaces. It always searches the cleaned original. For example, `B.T.` gives `bt`. If the model suggests `British Telecom`, Finding also searches `british telecom`.
2. **Match locally.** Finding ranks matches from the original name and all suggestions together. It keeps the strongest match per engagement ID and passes every distinct match to supplier filtering. Match strength determines order, with ties in first-match order.
3. **Check supplier identity.** If there are candidates, Finding groups them by the combination of available `search_columns_eng` values, ignoring case and whitespace differences. The second request adds only a local `supplier_number` and the first spelling of each group's name fields to the incident context. The model checks each group independently, without seeing the first request's list of suggestions. The service and root cause help identify the supplier. Linking checks whether each engagement covers the affected service.

The filter returns one integer per group in input order. A `1` keeps a plausible or uncertain match. A `0` removes a clearly different supplier. For example, `{"keep":[1,1,0,1,0]}` keeps groups 1, 2 and 4 and removes every engagement in groups 3 and 5.

Assisted Finding has no candidate limit before or after filtering. It sends all distinct supplier groups for one incident in a single request. A large number of groups can exceed the model’s request or response limits. If 40 engagements share the same normalised supplier name, one decision keeps or removes all 40. If no candidates survive, Finding writes a single `NO_MATCH` row. A failed model request, a value other than the integers `0` and `1`, or a different number of decisions and groups stops the run before Finding replaces the outputs.

### Review the results

The assisted run also writes `data/output/engagement_candidates_review.csv`. A custom output such as `batch.csv` produces `batch_review.csv` beside it.

- `alternative_names` lists the cleaned suggestions used for the incident. They never change `standardised_supplier_name`.
- `matched_query` shows which cleaned name produced the retained match for an engagement. `query_source` records `STANDARDISED` for the cleaned incident name or `SUGGESTED` for an alternative from the model.
- `supplier_number` groups engagements within the incident. `filter_decision` records `KEPT` or `EXCLUDED` for each candidate. An incident with no initial candidates has one review row marked `NO_MATCH` or `INVALID_NAME`.

Check excluded groups against known correct engagements before relying on the filter. A mistaken exclusion removes all engagements in that group from Linking. An offline run leaves any earlier review CSV in place.

Run `python linking.py` separately on `engagement_candidates.csv`. Linking assesses up to 20 candidates from one incident per request. When comparing different candidate files, [use separate Linking outputs](../../linking/docs/README.md#saving-and-resuming) because resume requires matching source rows.

## Input files and formats

The column mapping identifies the role of each input and output header. The `candidate.status` setting names the status column, which defaults to `finding_status`. Linking uses its documented headers by default. [Column mapping](../../../config/finding_columns.yml)

| Input | Location | Required headers |
| --- | --- | --- |
| Incidents | `data/input/CLASSIFIED_INCIDENTS.csv` | `class`, `classified_supplier_name` |
| Engagements | `data/input/ENG_ALL.csv` | `ENGAGEMENT_ID`, `THIRD_PARTY_NORMALISED_NAME` |

Both offline and assisted Finding search only `THIRD_PARTY_NORMALISED_NAME`. The assisted filter groups candidates by this field alone. A blank value skips the engagement even when `THIRD_PARTY_NAME` contains a matching name.

```yaml
engagement:
  identifier: ENGAGEMENT_ID
  search_columns_eng:
    - THIRD_PARTY_NORMALISED_NAME
```

List one or more distinct, nonblank CSV headers. Add a header to search it, remove it to stop searching it, or move it up to give it priority in a same-row tie. Finding skips headers absent from a particular CSV and reports an error if none of the configured search fields are present.

With `--llm`, choose only supplier name fields for `search_columns_eng` because the filter sends their values to the provider. The filter reserves `supplier_number` for local group numbers.

Finding carries all supplied source columns into its output. The subsequent Linking stage also needs a nonblank `incident_id` and `ENGAGEMENT_ID` on each candidate row. Finding checks the engagement identifier header but allows an individual identifier to be blank.

CSV files use comma separators and UTF-8, with or without a BOM. Incident headers occupy the first row. ENG_ALL supports two layouts.

| Layout | Field names | Engagement records |
| --- | --- | --- |
| Horizontal | First row | Following rows |
| Vertical | First column | Following columns |

The engagement reader first looks for all required names in the first row. Otherwise it checks the first column, discards completely empty field rows, and transposes when all required names appear there. Short vertical rows are padded with empty values.

Header spelling and case must match. Blank or duplicate headers are rejected. Completely empty data rows are skipped. A nonempty row with a different number of fields from the headers is rejected. [Table reader](../read_files.py) · [Engagement reader](../read_suppliers.py)

## Incident selection and shared name cleaning

The selector requires `class` to equal `SUPPLIER` exactly. It skips rows where `classified_supplier_name` is blank, contains only whitespace or equals `Unknown` after trimming surrounding whitespace and ignoring case. The check uses the whole source name, so `Unknown Ventures` remains eligible. Filtered rows produce no output. A selected incident whose only name is `Solutions Ltd` receives `INVALID_NAME` because cleaning removes every word. [Selector](../select_incidents.py)

The incident name and each configured engagement search field use the following rules.

1. Convert the supplier name to lowercase.
2. Delete periods, treat `&` as the word `and`, and replace each configured separator with a space.
3. Split on whitespace and remove adjacent word pairs listed in `WORDS_TO_REMOVE`. Remove a listed legal ending only at the end of the name and only if the remaining words retain a letter or digit after ordinary word removal. Check two-word endings before individual words.
4. Drop whole words in `WORDS_TO_REMOVE` and join the rest with single spaces.

| Set | Current contents |
| --- | --- |
| `WORDS_TO_REMOVE` (two-word phrases) | `success factors`, `marketing cloud` |
| `WORDS_TO_REMOVE` (common words) | `a`, `an`, `and`, `of`, `on`, `the`, `holding`, `holdings`, `llm`, `partners`, `solution`, `solutions`, `vendor`, `global`, `bureau`, `group`, `service`, `services`, `insurance` |
| `WORDS_TO_REMOVE` (legal terms and company suffixes) | `company`, `corp`, `corporation`, `inc`, `incorporated`, `limited`, `llc`, `llp`, `ltd`, `plc` |
| `LEGAL_NAME_ENDINGS` (terminal only) | `gmbh`, `sarl`, `ltda`, `pte ltd`, `pty ltd`, `pvt ltd`, `sdn bhd`, `sendirian berhad`. The five two-word endings also match their joined spellings as whole words. |
| `SPECIAL_CHARACTERS` | Semicolons, commas, colon, Arabic semicolon and comma, round/square/curly brackets, hyphen/en dash/em dash, underscore, slash, backslash, vertical bar, and straight/curly double quotation marks |

Words in `WORDS_TO_REMOVE` are removed wherever they appear. For example, `Orion Pte.Ltd.` and `Orion GmbH` both become `orion`, while `ServiceNow Services` becomes `servicenow`. Digits and apostrophes are retained. For example, `A.B.C. & Studio 24 Ltd.` becomes `abc studio 24`. [Shared cleaning rules](../clean_names.py)

Offline Finding searches the cleaned name directly. For example, `Vendor G.C.P.` becomes `gcp`, which can match `GCP Support` but misses `Google LLC`. [LLM-assisted Finding](#llm-assisted-finding) can also find `Google LLC` if the model suggests `Google` for this incident.

## Engagement name preparation

For each configured field with a usable value, Finding keeps the cleaned words for whole-word and fuzzy comparisons. It also keeps a copy without spaces for full-name equality and longer substring searches. The original source row supplies the candidate's output values. [Reference cleaning](../clean_suppliers.py)

At matching time, Finding removes spaces from each cleaned search name. The length of this query determines the substring rule and whether fuzzy matching is available. The candidate file's `standardised_supplier_name` retains the readable spaces from the earlier step.

| Value | Example |
| --- | --- |
| Incident source name | `The North-Star (Solutions); PLC` |
| Cleaned name saved in the candidate file | `north star` |
| Query used for comparisons | `northstar` |
| Engagement source name | `North Star` |
| Engagement comparison value | `northstar` |

## Matching rules and priority

Finding compares the incident search name with each configured field in YAML order. Each matching field yields one result with its strongest method. All of these results go to candidate deduplication. [Field matching](../match_rows.py)

| Priority | Comparison | Output label |
| --- | --- | --- |
| 1 | The query equals the entire cleaned reference field with spaces removed | `EXACT` |
| 2 | For 1–4 characters, the query equals one word in the cleaned reference field. For 5 or more, it occurs anywhere in the field with spaces removed. | `SUBSTRING` |
| 3 | A query of at least 5 characters reaches the fuzzy similarity threshold against adjacent reference words | `FUZZY` |

For example, an `AXA` incident matches `THIRD_PARTY_NORMALISED_NAME = AXA UK` by substring. Even if `THIRD_PARTY_NAME = AXA`, the saved candidate records `SUBSTRING`, `THIRD_PARTY_NORMALISED_NAME` and the source value `AXA UK`.

### Fuzzy comparison

The `fuzzy-match` library supplies normalized Levenshtein similarity. Its score is `1 - edit_distance / max(query_length, candidate_length)`, with insertion, deletion and substitution costs of one. An adjacent transposition can require two edits.

The fuzzy pass requires a query of at least five characters and similarity of at least 50%. It concatenates contiguous words from the cleaned reference field for comparison. Length bounds skip sequences that cannot reach the threshold. The first passing sequence establishes the match.

For example, comparing `Cisco` with `Syscom misco` records `FUZZY` with a similarity of 50%. The first word qualifies, so the search stops before the 80% match on the second word. Against `Ricoh` alone, the score is 40%, below the threshold. [12 worked scenarios](matching.html)

## Candidate deduplication

The candidate CSV contains one row per retained `(incident_id, ENGAGEMENT_ID)` pair. Different engagement IDs can qualify for the same incident, and the same engagement ID can qualify for several incidents.

| Condition | Row kept in the CSV |
| --- | --- |
| A pair has matches of different types | The strongest match and its full source row. Priority is `EXACT`, then `SUBSTRING`, then `FUZZY`. |
| Several fuzzy matches qualify for a pair | The row and field with the highest recorded similarity. |
| Several fields on the same source row tie on method and score | The first matching field in `search_columns_eng` order. |
| Multiple source records tie on the strongest method and score for a pair | The first such record in input order. |
| An identifier is missing or blank | Finding uses the corresponding source row's position as its identity. Linking requires both IDs on each matched row. |

After deduplication, offline Finding keeps the first 140 engagements per incident. It ranks `EXACT` matches first, then `SUBSTRING`, then `FUZZY` by descending recorded similarity. Equally ranked engagements retain their first-match order, including ties at the cutoff. For example, if incident `I01` matches `E07` by both `FUZZY` and `EXACT`, the pair ranks as `EXACT`. The same engagement is ranked independently for incident `I02`. [Deduplication rules in code](../deduplicate_candidates.py)

## Output candidate file

The output is `data/output/engagement_candidates.csv`, a UTF-8 CSV with a BOM and a header row. Columns appear in this order.

1. All incident columns in input order.
2. All engagement columns in input order.
3. Five matching details followed by the Finding status.

| Added column | Contents |
| --- | --- |
| `standardised_supplier_name` | Cleaned original incident supplier name |
| `matched_supplier_column` | Original ENG_ALL field producing the retained match |
| `match_type` | `EXACT`, `SUBSTRING` or `FUZZY` |
| `found_name_in_source` | Full original value from that engagement field |
| `fuzzy_similarity_pct` | Similarity of the first qualifying word span in the retained `FUZZY` field, expressed as a number from 0 to 100 rounded to two decimal places. Empty for all other rows. |
| `finding_status` | `MATCHED`, `NO_MATCH` or `INVALID_NAME` |

An engagement header receives the prefix `ENG.` when it conflicts with an incident header or an added column. Any remaining combined-header conflict is rejected. CSV quoting preserves commas, quotes and embedded newlines. Source values are preserved as loaded, including leading zeros in identifiers.

A `MATCHED` row holds one retained engagement. A selected incident with a usable search name and zero candidates gets one `NO_MATCH` row. A selected incident whose search name is empty after cleaning gets one `INVALID_NAME` row. Both incident-only rows preserve the incident source values and leave the engagement fields, matched field, method, source value and similarity empty. `NO_MATCH` retains the standardised search name.

Offline, if an incident ID repeats, any real match takes precedence over an incident-only row. When every occurrence misses, Finding retains the first usable search name, or the first selected row if all names are invalid.

With `--llm`, Finding processes duplicate incidents once and prefers a usable name over an empty cleaned name. If usable rows with the same ID disagree on any incident field used by either request, Finding stops before contacting the provider. Blank IDs stay separate. With zero selected incidents the candidate CSV contains only its headers. [CSV writer](../save_csv.py)

## Interpreting results and limitations

| Situation | Current behavior |
| --- | --- |
| `PINGidentity` versus `Ping Identity` | Whitespace-insensitive equality can produce `EXACT`. |
| `Microsfot` versus `Microsoft Ltd` | The fuzzy pass can produce `FUZZY`. |
| `IBM` versus `IBN` | The query is too short for the fuzzy pass. |
| `BT` versus `btartbox` | The two-character query `bt` requires a whole word, so this pair produces zero matches. |
| `ICE` versus `ICE Data Services`, or `INE` versus `UK-INE` | Each query is a complete word after cleaning. Both pairs produce `SUBSTRING`. |
| `ICE` versus `Office Supplies`, `INE` versus `Online`, or `XY` versus `XYartbox` | Each query occurs inside a longer word. These pairs produce zero matches. |
| Several services from one supplier | Offline Finding keeps up to 140 IDs. Assisted Finding checks supplier identity for all matching IDs. Linking checks service scope. |
| An abbreviation such as `BT` | Both modes search the cleaned abbreviation. Assisted Finding can also search suggested expansions. |

Removing common words can make different supplier names equal. For example, `Acme Holdings` and `Acme Solutions` both reduce to `acme`. Supplier status, geography, description and service category are carried forward. Retrieval uses the configured search fields.

The implementation loads tables and candidates into memory and scans all incident–engagement pairs. A representative labelled dataset is needed to measure retrieval quality at the 50% threshold.

## Troubleshooting and code map

| Symptom | Check |
| --- | --- |
| Missing engagement file error | Supply `data/input/ENG_ALL.csv`. |
| Missing-column or duplicate-header error | Inspect spelling, case, orientation and headers. |
| Wrong number of fields | Check comma quoting and CSV row width. |
| Zero candidates | Check the exact `SUPPLIER` class, cleaned name and reference fields. |
| Combined-column conflict | Resolve duplicate names remaining after the `ENG.` prefix. |
| Candidate file save failure | Close programs holding the output open and check the path. |

| Module | Responsibility |
| --- | --- |
| [read_incidents.py](../read_incidents.py), [read_suppliers.py](../read_suppliers.py), [read_files.py](../read_files.py) | Source selection and table parsing |
| [select_incidents.py](../select_incidents.py) | Incident eligibility |
| [clean_names.py](../clean_names.py) | Shared rules for cleaning a single supplier name |
| [clean_incidents.py](../clean_incidents.py) | Apply the shared cleaner to each incident's classified supplier name |
| [clean_suppliers.py](../clean_suppliers.py) | Reference comparison values |
| [match_rows.py](../match_rows.py) | Compare supplier fields and yield matches in source order |
| [deduplicate_candidates.py](../deduplicate_candidates.py) | Keep the strongest row per ID and limit offline results to 140 per incident |
| [assisted.py](../assisted.py) | Run the expanded search and collect candidate and review rows per incident |
| [supplier_llm.py](../supplier_llm.py) | Request alternative names, group supplier names and validate filtering decisions |
| [prompt.yml](../prompt.yml) | Define the name expansion and supplier filtering instructions |
| [save_csv.py](../save_csv.py) | Output headers and candidate file writing |
