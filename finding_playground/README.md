# Finding playground

Use the playground to try a single supplier name in your browser. For recall across a list of reviewed names, use the [Finding evaluator](../finding_eval/README.md).

Start the playground from the project root on Windows.

```powershell
.\.venv\Scripts\python.exe open_finding.py
```

With the project environment active, use `python open_finding.py`. The terminal prints the address and opens it in your browser. Press Ctrl+C in the same terminal to stop the server. Run the command again to reopen it.

Type a supplier name and press **Enter**, or click **Run Finding**. The form searches `data/input/ENG_ALL.csv` automatically each time and displays the results below the search box. If the file is added while the page is open, press **Enter** again.

The default **Match summary** shows **Engagement ID**, **Matched source value**, **Match type** and **Fuzzy similarity (%)** in that order. The percentage is filled only for `FUZZY` matches. A search with no candidates shows its status. Select **All columns** to inspect a full Finding row in source order. Each search returns up to 140 unique engagements: exact matches first, then substring matches, then fuzzy matches by descending recorded similarity. Results are paginated at 50 rows per page.

The default address is [127.0.0.1:8765](http://127.0.0.1:8765/). If that port is busy, the launcher prints and opens a free local port. With the default server running, opening `index.html` directly also lets you type a name and submit it to that frontend. **Change reference** lets you choose another CSV for the current tab. The alternative default filename `data/input/ALL_ENG.csv` is also recognised.

Finding reads the current column and alias configurations and applies the project's cleaning, matching and deduplication rules. The playground processes the selected CSV and displays results in memory without writing any files.

| Outcome | Result |
| --- | --- |
| MATCHED | One row per retained incident–engagement pair. |
| NO_MATCH | The search name was usable and no engagement matched. |
| INVALID_NAME | Cleaning or alias replacement left an empty search name. |
| SKIPPED | Finding skips a blank supplier name or the whole name Unknown. |

Use `--eng-all` to choose a different default register for every search.

```powershell
.\.venv\Scripts\python.exe open_finding.py --eng-all "D:\exports\ALL_ENG.csv"
```

Use `--port` to choose a different local port or `--no-browser` to print the address without opening a tab. The service listens on the local computer only.
