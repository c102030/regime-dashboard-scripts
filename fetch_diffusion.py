#!/usr/bin/env python3
"""Diffusion of AI and what it gives back, read from the Singularity Index (singularity-index.org), a public catalogue of
charts with an open API: how much AI is used, who pays for it, what goes into building it and what comes back in revenue
and productivity, plus the catalogue's own composite index and what moves it. Writes diff_series.json as {rows, meta}.
An optional source: when it does not answer the run fails and the dashboard keeps its last file.
Standard library only; network via curl.
Usage: python3 fetch_diffusion.py <output-dir>"""
import csv, io, json, os, subprocess, sys, datetime as dt
from zoneinfo import ZoneInfo

OUT = sys.argv[1] if len(sys.argv) > 1 else "."
TODAY = dt.datetime.now(ZoneInfo("America/Sao_Paulo")).date()
API = "https://singularity-index.org/api/v1/"
# id here: (id in the catalogue, scale, decimals)
PICK = {"tokens": ("review_115", 1, 1), "agents": ("usage_cli", 1e-6, 2), "paying": ("master_269", 1, 1), "workers": ("review_265", 1, 1),
        "capex": ("master_51", 1, 1), "nvda": ("master_64", 1, 1), "prod": ("ophnfb", 1, 2), "soft_jobs": ("indeed_software_rel", 1, 1),
        "labs": ("review_3", 1, 1)}
# What the block's reading is worked out from: without any of these the run fails, and the dashboard keeps last week's file.
NEEDED = ("paying", "workers", "capex", "capex_yoy", "back", "gap", "prod_yoy", "tokens")
rows, problems, ids, sources = [], [], [], []

def get(url, timeout=120):
    r = subprocess.run(["curl", "-fsS", "-L", "--http1.1", "-m", str(timeout), "--retry", "2", "--retry-all-errors",
                        "-A", "regime-dashboard/1.0", url], capture_output=True)  # -f: a 404 or 429 is an error, not an answer
    if r.returncode != 0 or not r.stdout:
        raise RuntimeError(r.stderr.decode()[:160] or "empty answer")
    return r.stdout

def put(sid, pairs, dec=2):
    pairs = sorted((d, v) for d, v in pairs if d is not None and v is not None and d <= TODAY)
    if not pairs:
        raise RuntimeError(sid + ": no observations")
    ids.append(sid)
    rows.extend({"id": sid, "date": d.isoformat(), "value": round(v, dec) + 0.0} for d, v in pairs)
    return pairs

def period_end(key, freq, fiscal_end=False): # the catalogue dates a period by a month: its last day here, so that nothing looks early
    y, m = int(key[:4]), int(key[5:7])
    m += 11 if freq == "Y" else 2 if freq == "Q" and not fiscal_end else 0
    y, m = y + (m - 1) // 12, (m - 1) % 12 + 1
    return dt.date(y + m // 12, m % 12 + 1, 1) - dt.timedelta(days=1)

def a_year_before(pairs, d, slack=20): # the observation about twelve months before d
    hit = [v for x, v in pairs if abs((d - x).days - 365) <= slack]
    return hit[0] if hit else None

def growth(pairs): # percent change from the observation a year earlier
    return [(d, (v / b - 1) * 100) for d, v in pairs for b in [a_year_before(pairs, d)] if b]

def series(): # the picked charts, complete periods only
    answer = json.loads(get(API + "series?id=" + ",".join(v[0] for v in PICK.values()), 180))["series"]
    by = {s["id"]: s for s in answer}
    got = {}
    for sid, (code, scale, dec) in PICK.items():
        try:
            s = by[code]
            fiscal = str(s.get("fiscal_end", "")).lower() == "true"
            pairs = [(period_end(p["date"], p.get("frequency") or s.get("frequency", "M"), fiscal), float(p["value"]) * scale)
                     for p in s["data"] if p.get("status") == "closed" and p.get("value") is not None]
            got[sid] = put(sid, [p for p in pairs if p[0] >= dt.date(1999, 1, 1)], dec)  # output per hour goes back to 1947: this century is enough
            sources.append(f"{s.get('title')} ({s.get('source')})")
        except Exception as e:
            problems.append(f"{sid}: {e}")
    for sid, base in (("capex_yoy", "capex"), ("nvda_yoy", "nvda"), ("prod_yoy", "prod")):
        try:
            put(sid, growth(got[base]), 1)
        except Exception as e:
            problems.append(f"{sid}: {e}")
    try:  # what the two largest labs earn, at an annual rate, for each dollar the four largest cloud companies spend on equipment and buildings
        labs, back, gap = got["labs"], [], []
        for d, v in got["capex"]:
            seen = [x for x in labs if x[0] <= d]
            if seen and (d - seen[-1][0]).days <= 200:
                back.append((d, seen[-1][1] / (v * 4) * 100))
                gap.append((d, v * 4 - seen[-1][1]))
        put("back", back, 1)
        put("gap", gap, 0)
    except Exception as e:
        problems.append(f"back: {e}")

def composite(): # the catalogue's own index: level, growth, and how many of its inputs each month has
    data = json.loads(get(API + "index", 120))["data"]
    keep = [p for p in data if p["date"] >= "2015-01"]
    put("si", [(period_end(p["date"], "M"), float(p["value"])) for p in keep], 1)
    put("si_yoy", [(period_end(p["date"], "M"), float(p["year_over_year_pct"])) for p in keep if p.get("year_over_year_pct") is not None], 1)
    put("si_inputs", [(period_end(p["date"], "M"), float(p["inputs"])) for p in keep if p.get("inputs") is not None], 0)

def groups(): # the index's own table of monthly contributions: which groups of inputs its growth comes from, and what the newest month lacks
    table = list(csv.DictReader(io.StringIO(get("https://singularity-index.org/singularity-index-weights.csv", 240).decode("utf-8-sig"))))
    months = sorted({r["month"] for r in table})
    size, by = {}, {}
    for r in table:
        size.setdefault(r["group"], set()).add(r["indicator"])
        try:
            by.setdefault(r["month"], {})[r["indicator"]] = (r["group"], r["title"], float(r["weighted_annual_signal"]))
        except ValueError:
            continue
    last, before = months[-1], months[-2]
    when = period_end(last, "M")
    total = sum(v[2] for v in by[last].values())
    for group in sorted(size):
        part = [v[2] for v in by[last].values() if v[0] == group]
        rows.append({"id": "si_group", "date": when.isoformat(), "group": group, "value": round(sum(part) / total * 100, 1) + 0.0 if total else None,
                     "weight": round(len(size[group]) / sum(len(x) for x in size.values()) * 100, 1), "active": len(part), "inputs": len(size[group])})
    ids.append("si_group")
    both = [k for k in by[last] if k in by[before]]
    gone = sorted(v[1] for k, v in by[before].items() if k not in by[last])
    rows.append({"id": "si_edge", "date": when.isoformat(), "value": round((sum(by[last][k][2] for k in both) - sum(by[before][k][2] for k in both)) * 100, 2) + 0.0,
                 "all": round((total - sum(v[2] for v in by[before].values())) * 100, 2) + 0.0, "now": len(by[last]), "before": len(by[before]),
                 "of": sum(len(x) for x in size.values()), "missing": "; ".join(gone)})
    ids.append("si_edge")

if __name__ == "__main__":
    for name, fn in (("series", series), ("composite", composite), ("groups", groups)):
        try:
            fn()
        except Exception as e:
            problems.append(f"{name}: {e}")
    missing = [k for k in NEEDED if k not in ids]
    if missing:
        print(json.dumps({"ok": False, "series": len(ids), "missing": missing, "problems": problems}))
        sys.exit(2)
    meta = [{"label": "fetch_diffusion.py", "value": open(os.path.abspath(__file__), encoding="utf-8").read(), "type": "code", "lang": "python"},
            {"label": "Inputs", "value": "Singularity Index (singularity-index.org, by Will DePue), public API version 1, which republishes: " + "; ".join(sources)},
            {"label": "Run", "value": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")},
            {"label": "Skipped", "value": "; ".join(problems) or "none"}]
    with open(os.path.join(OUT, "diff_series.json"), "w", encoding="utf-8") as f:
        json.dump({"rows": rows, "meta": meta}, f, ensure_ascii=False, separators=(",", ":"))
    newest, value = {}, {}
    for r in rows:  # rows of one series are in date order, so the last one seen is its latest
        if r["id"] not in ("si_group", "si_edge"):
            newest[r["id"]], value[r["id"]] = r["date"], r["value"]
    keys = ("tokens", "agents", "paying", "workers", "capex", "capex_yoy", "nvda", "labs", "back", "gap", "prod_yoy", "soft_jobs", "si", "si_yoy", "si_inputs")
    edge = next((r for r in rows if r["id"] == "si_edge"), None)
    print(json.dumps({"ok": True, "series": len(ids), "rows": len(rows), "problems": problems,
                      "headline": {k: [value.get(k), newest.get(k)] for k in keys}, "edge": edge,
                      "groups": {r["group"]: [r["value"], r["active"], r["inputs"]] for r in rows if r["id"] == "si_group"}}))
