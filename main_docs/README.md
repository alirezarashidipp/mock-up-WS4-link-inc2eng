# WS4 documentation

Start with the [interactive pipeline](index.html#assisted) for a synthetic BT outage, or open the [run guide](index.html#run-guide) for commands, saved files and recovery. Open the HTML pages locally in a browser. They work without credentials or a running server.

## Finding

| Task | Guide |
| --- | --- |
| Prepare the CSV files and run either search mode | [Finding guide](finding/README.md) |
| Check which names the model suggested and which names were searched | [Expansion and search](finding/README.md#llm-assisted-finding) |
| Try a name, compare match methods and see how the top 140 are selected | [Interactive matching rules](finding-rules.html) · [Worked examples](finding/matching.html) |
| Follow a supplier group from the shortlist to the retained engagement IDs | [BT simulation](index.html#assisted) |
| Resume a stopped run or intentionally start over | [Saving and recovery](finding/README.md#save-and-resume-finding) |
| Try one supplier in the local browser tool | [Finding playground](finding/playground.md) |
| Measure name recall, inspect supplier counts or compare recall before and after filtering | [Finding evaluation](finding/evaluation.md) |

## Linking

| Task | Guide |
| --- | --- |
| Run Linking after Finding finishes | [Linking guide](linking/README.md) |
| Trace the incident, service evidence and model decisions | [Cisco journey](index.html#case-journey) · [Cisco ranking map](index.html#pipeline-map) |
| Inspect the request and evidence fields | [Input field definitions](linking/input-fields.md) · [Example JSON](linking/llm-request-example.json) |
| Read the four decisions, ranks and seven output columns | [Decision rules](linking/README.md#decision-rules) · [Output columns](linking/output-columns.html) |
| Measure how often the model confirms reviewed pairs | [Linking evaluation](linking/evaluation.md) |

## Choose the right check

The two stages answer different questions. For a missing engagement, first find the incident in the completed Finding review. An absent ID may have missed the name search or the 140-ID cutoff. An `EXCLUDED` ID was removed with its supplier group. A `KEPT` ID was sent forward for a separate service assessment. Look up its `link_decision` in `engagement_links.csv` after running Linking.

The independent Linking evaluator reads reviewed pairs directly from the source files. It cannot expose retrieval misses or measure ranking quality. Positive examples alone do not measure precision.

[Project setup and commands](../README.md#run-the-finder) · [Finding settings](../config/finding_columns.yml) · [Linking settings](../config/linking_fields.yml)
