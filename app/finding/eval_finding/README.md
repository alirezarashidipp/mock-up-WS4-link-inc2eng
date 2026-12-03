# Evaluate Finding against expected supplier names

From the project root, run the evaluator using the project Python environment:

```powershell
.\.venv\Scripts\python.exe app/finding/eval_finding/evaluate.py
```

The default input is [finding_expectations.xlsx](finding_expectations.xlsx). It contains illustrative expectations for Jones and GCP. Replace its rows with reviewed expectations for your engagement data, or keep the sample and pass another workbook:

```powershell
.\.venv\Scripts\python.exe app/finding/eval_finding/evaluate.py --input "C:\data\expected_names.xlsx"
```

The reference file defaults to `data/input/ENG_ALL.csv`. To evaluate a different export, add `--eng-all "C:\data\ENG_ALL.csv"`. Both horizontal and vertical engagement files use the standard Finding reader. For a fresh checkout with the project's standard dependencies already installed, install the additional reporting packages once:

```powershell
.\.venv\Scripts\python.exe -m pip install --target app/finding/eval_finding/.packages -r app/finding/eval_finding/requirements.txt
```

## Input workbook

On the first worksheet, use the two text headers below in row 1. Repeat the INC input for each expected ENG name. To express that a query should return zero names, enter the INC name and leave ENG blank.

| Supplier Name in INC | Supplier Name in ENG |
| --- | --- |
| Jones | jones lang |
| Jones | jones lng lastes |
| GCP | Google LLC |

Enter the original ENG value expected in Finding's `found_name_in_source` column. This is the source value from the retained matching field, which may be any of the configured search fields. List every distinct name you expect for each input. An unlisted result counts as extra.

## Search and scoring

The evaluator reads and cleans ENG_ALL once. For each input it uses the project's incident selection, shared cleaning, incident aliases, field matching and candidate deduplication. The configured field order, ranking and production limit of 140 engagements per incident all apply. The evaluation counts distinct returned names after those steps. Comparison ignores case, leading/trailing whitespace and repeated whitespace. Punctuation and legal suffixes remain significant when comparing expected and returned names.

| Result | Meaning |
| --- | --- |
| TRUE_POSITIVE | Expected and returned |
| FALSE_POSITIVE | Returned and absent from the expected list |
| FALSE_NEGATIVE | Expected and absent from Finding's results |

Precision is correct divided by found. Recall is correct divided by expected. A zero denominator displays as N/A. Overall percentages use pooled counts across inputs. For example, one correct name, two extras and one miss give three found and two expected, with 33.3% precision and 50.0% recall.

## Reports

Each completed run prints the paths to two files in its own subfolder under `reports/`. The **Summary** sheet of `finding_results.xlsx` lists counts and scores per input and overall. **Details** lists each expected or returned name, its presence on each side and its classification. The English `finding_report.pdf` contains the scores and the name comparison.

Run the evaluator's synthetic checks from the project root:

```powershell
.\.venv\Scripts\python.exe -B -m unittest app.finding.eval_finding.test_evaluation
```
