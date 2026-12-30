# regime-dashboard-scripts

Scripts behind the dashboard "Leading indicators vs markets — Brazil & US". Scheduled tasks download them at a pinned
commit, check each file's SHA-256 and run them; a change here does nothing until a task's instructions name the new
commit and hashes. Standard library only, network via curl. Nothing here is investment advice.

| File | What it does | Run by |
|---|---|---|
| `fetch_regime.py` | Daily series, the two recession models, and a digest for the written readings | daily task |
| `fetch_news.py` | Candidate news for each section, and the merge of the task's picks | every task |
| `check_readings.py` | Rule checks on the written readings before they are saved | every task |
| `fetch_agro.py`, `digest_agro.py` | Exports and agro series, and their digest | weekly agro task |
| `fetch_accel.py`, `readings_accel.py` | AI acceleration series, the Vals RSI Index, and their digest | weekly acceleration task |
| `fetch_diffusion.py` | AI use and payback series, read from the Singularity Index's public API; an optional source | weekly acceleration task |
| `fetch_fiscal.py` | Brazil's public accounts, the Focus survey's fiscal forecasts and the Treasury's auctions | weekly fiscal and geopolitics task |
| `fetch_geo.py` | Geopolitical risk, policy uncertainty, energy and grain prices, ships through chokepoints, supply chains | weekly fiscal and geopolitics task |
| `digest_themes.py` | Digests for the readings of the fiscal and geopolitics tabs and of the use-and-payback block | both of those tasks |
| `model/validate.py` | Refits the recession models from `model/data` and writes `model/REPORT.md` | by hand |

## What the daily script guarantees

- A value read while its market is trading carries its clock time (São Paulo). Every other value is the last close or
  official figure before today, with its own date; the digest lists which series were observed today.
- `recession.json` is written only when both models were computed. If an essential series is missing the run fails.
- A recession reading is dated by the newest month that has every input. A missing month repeats the month before it;
  nothing published later is ever used for an earlier month.
- Curve slopes, policy rates and the two-year Treasury yield are not scored.

## What the weekly theme scripts do

- Each source is read on its own, and one that does not answer is listed under "problems". When a series that the tab's
  reading is worked out from is missing (each script's `NEEDED`), the script fails and writes nothing (`"ok": false`,
  exit code 2, the missing series under "missing"): the dashboard then keeps last week's file. Everything else is optional.
- `fetch_diffusion.py` depends on one outside catalogue. When it fails the dashboard keeps its last file, and each
  weekly file is a copy of what the catalogue said that week, because the catalogue revises its history.
- `fetch_geo.py` reads three Excel 97 files (two of the geopolitical risk index, one of the New York Fed) with its own
  small reader, checked cell by cell against `xlrd` on the files as they were on 30 December 2026. A passage counts as
  disrupted under 75% of the middle day of its whole record, and all five watched passages are needed: a missing one
  would read as an open one.
- `digest_themes.py` applies the same rules of thumb as the dashboard page, with the same rounding, and stops when a
  needed series is missing.

## Tests

    python3 -m unittest discover tests        # rules of the daily script, the readings check and the weekly theme scripts, no network

End to end, with one source blocked (needs the network; `tests/curl_stub.sh` stands in for curl):

    mkdir -p /tmp/stub out && cp tests/curl_stub.sh /tmp/stub/curl && chmod +x /tmp/stub/curl
    BLOCK=stlouisfed PATH=/tmp/stub:$PATH python3 -I fetch_regime.py out   # FRED down: no recession.json, "recession_file": false
    BLOCK=bcb.gov.br PATH=/tmp/stub:$PATH python3 -I fetch_regime.py out   # central bank down: "ok": false, exit code 2
    BLOCK=arcgis PATH=/tmp/stub:$PATH python3 -I fetch_geo.py out          # PortWatch down: "ok": false, the passages under "missing"
    BLOCK=tesouro PATH=/tmp/stub:$PATH python3 -I fetch_fiscal.py out      # Treasury down: "ok": false, "missing": ["auc_rate_fix"]

## The recession models

`model/REPORT.md` says what they estimate, how they were checked and where they fail. In short: the United States
model ranks months well but is overconfident at high readings; the Brazil model showed no skill when tested on months outside its fit and is
labelled experimental. Both charts on the dashboard are retrospective fits on revised data.
