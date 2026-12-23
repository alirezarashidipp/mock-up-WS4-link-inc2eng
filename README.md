# WS4 incident-to-engagement linking

The input is an incident already attributed to a supplier. **Finding** retrieves candidate engagements by supplier name. **Linking** checks which of those engagements cover the service or activity that caused or contributed to the incident. It may confirm zero, one or several links.

[Documentation index](main_docs/README.md) · [Interactive pipeline](main_docs/index.html#assisted) · [Run and resume](main_docs/index.html#run-guide) · [Finding rules](main_docs/finding-rules.html)

Open `main_docs/index.html` locally for the simulated BT and Cisco cases. They need no credentials.

## Run the finder

Run these setup commands from the project root on Windows.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Put the two UTF-8 CSVs in `data/input/`. Include the service and incident evidence fields if you plan to run Linking.

| Input | Required columns with the current settings |
| --- | --- |
| `CLASSIFIED_INCIDENTS.csv` | `class`, `classified_supplier_name`. Include `incident_id` for Linking. |
| `ENG_ALL.csv` | `ENGAGEMENT_ID`, `THIRD_PARTY_NORMALISED_NAME` |

Both Finding modes select up to 140 unique engagement IDs per incident. Fuzzy matching requires at least five characters and 70% similarity. Assisted Finding searches the cleaned original and up to four suggestions together. The second model request sends one supplier table with a single header and one row per distinct group. Excluded IDs leave the shortlist without replacement.

| Task | PowerShell command | Provider |
| --- | --- | --- |
| [Offline Finding](main_docs/finding/README.md) | `.\.venv\Scripts\python.exe finding.py` | Offline |
| [Assisted Finding](main_docs/finding/README.md#llm-assisted-finding) | `.\.venv\Scripts\python.exe finding.py --llm` | Live |
| [Try a single supplier](main_docs/finding/playground.md) | `.\.venv\Scripts\python.exe open_finding.py` | Offline or live |

For live requests configure OpenAI or Azure OpenAI in the project-root `.env` using [.env.example](.env.example). Choose a model that supports structured output and the configured temperature. Live calls can incur charges.

## Save and resume Finding

Finding saves each incident before processing the next. Repeat the same command after an interruption. Assisted Finding also saves the expansion, ranked shortlist and validated filter decisions. A completed assisted run reuses its results. Add `--restart` only to start over and replace previous progress. [Output files and recovery](main_docs/finding/README.md#save-and-resume-finding)

## Link incidents to engagements

After Finding completes, run `.\.venv\Scripts\python.exe linking.py` separately. It reads `data/output/engagement_candidates.csv`, assesses up to 20 candidates per request, and saves `data/output/engagement_links.csv` after each incident. It preserves source rows and appends seven assessment columns. [Linking guide](main_docs/linking/README.md) · [Evidence fields](main_docs/linking/input-fields.md) · [Output columns](main_docs/linking/output-columns.html)

## Evaluate each stage independently

Start with `.\.venv\Scripts\python.exe finding_eval/evaluate.py --example` for an offline synthetic report. [Finding evaluation](main_docs/finding/evaluation.md) measures name or engagement recall. [Linking evaluation](main_docs/linking/evaluation.md) measures confirmation of reviewed pairs without running Finding. Positive examples alone cannot measure precision.

Run the offline test suite with `.\.venv\Scripts\python.exe -m unittest discover -s tests`. The model responses in these tests are simulated.
