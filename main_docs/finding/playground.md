# Finding playground

[Documentation](../README.md) / [Finding](README.md) / Playground

Use the playground to inspect [Finding](README.md) for one incident. For recall across reviewed cases, use the [Finding evaluator](evaluation.md).

Start the playground from the project root on Windows.

```powershell
.\.venv\Scripts\python.exe open_finding.py
```

With the project environment active, use `python open_finding.py`. The terminal prints the address and opens it in your browser. Press Ctrl+C in the same terminal to stop the server. Run the command again to reopen it.

## Choose a search

- **Try BT example** uses a fictional register with 140 engagements and two simulated replies. Five name groups receive `[1,1,0,1,0]`, so 70 engagements remain. This runs locally without credentials or project data.
- **Offline** is the default. Enter a supplier name and click **Run Finding** to search the register locally. The limit is 140 distinct engagements per incident.
- **LLM assisted** uses the same model settings, prompts and matching code as `python finding.py --llm`. Configure [the provider](../../.env.example) in the root `.env`. Both requests use the supplier name, incident description, supplier product or service and problem root cause. The last three fields are optional. The second request adds the numbered supplier names found in the register. **Run live search** sends these inputs to the configured provider and can incur charges. Finding selects the top 140 distinct engagement IDs across all search names before grouping suppliers for filtering. [Fields sent in each request](README.md#llm-assisted-finding)

**Inspect LLM 1** shows the input, raw model suggestions and system prompt. Finding searches the original name and up to four alternatives after cleaning and removing duplicates, empty values and `Unknown`. **View shortlist** shows each matched query, method, score and group. Both modes require at least 70% similarity for a fuzzy match.

**Inspect LLM 2** shows a single header in `suppliers.columns` and one numbered entry per distinct group in `suppliers.rows`. The decisions follow the row order. A `1` keeps every engagement in a group and a `0` excludes them. The filter is skipped when the search finds nothing. Expand **Supplier decisions** to see the names and counts, then switch between **Kept**, **Shortlist** and **Excluded**. **All columns** displays the candidate rows that Finding would save. The playground never writes the candidate or review CSV and never runs Linking.

## Reference and results

The form reads `data/input/ENG_ALL.csv` on each submission. Under the current configuration it requires `ENGAGEMENT_ID` and `THIRD_PARTY_NORMALISED_NAME`. A blank normalised value cannot match, even when `THIRD_PARTY_NAME` contains the search term. If the file is added while the page is open, run the search again.

The offline **Match summary** shows **Engagement ID**, **Matched source value**, **Match type** and **Fuzzy similarity (%)** in that order. The percentage is filled only for `FUZZY` matches. A search with no candidates shows its status. Both modes rank exact matches first, then substring matches, then fuzzy matches by descending recorded similarity. Results are paginated at 50 rows per page.

The default address is [127.0.0.1:8765](http://127.0.0.1:8765/). If that port is busy, the launcher prints and opens a free local port. With the default server running, opening `index.html` directly also lets you type a name and submit it to that frontend. **Change reference** lets you choose another CSV for the current tab. The alternative default filename `data/input/ALL_ENG.csv` is also recognised.

Finding reads the current column configuration and applies the project's cleaning, matching and deduplication rules. The playground processes the selected CSV and displays results in memory without writing any files.

| Outcome | Result |
| --- | --- |
| MATCHED | One row per retained incident–engagement pair. |
| NO_MATCH | The search name was usable and no engagement matched. |
| INVALID_NAME | Cleaning left an empty search name. |
| SKIPPED | Finding skips a blank supplier name or the whole name Unknown. |

Use `--eng-all` to choose a different default register for every search.

```powershell
.\.venv\Scripts\python.exe open_finding.py --eng-all "D:\exports\ALL_ENG.csv"
```

Use `--port` to choose a different local port or `--no-browser` to print the address without opening a tab. The service listens on the local computer only.
