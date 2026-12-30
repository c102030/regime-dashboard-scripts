#!/usr/bin/env python3
"""Brazil's public accounts and how they are funded: the primary balance, the interest bill and the debt (Banco Central),
what forecasters expect for them (Focus survey), and the Treasury's own auctions of domestic debt.
Writes fiscal_series.json as {rows, meta}. Standard library only; network via curl.
Usage: python3 fetch_fiscal.py <output-dir>"""
import io, json, os, re, subprocess, sys, zipfile, datetime as dt, urllib.parse as up
from zoneinfo import ZoneInfo

OUT = sys.argv[1] if len(sys.argv) > 1 else "."
TODAY = dt.datetime.now(ZoneInfo("America/Sao_Paulo")).date()
FIRST = dt.date(TODAY.year - 9, 1, 1)  # the Banco Central answers at most ten years per request
rows, problems, ids = [], [], []
# id: (Banco Central series, factor). The Banco Central counts borrowing needs, so a deficit is positive there; here a surplus is positive.
# The average term of the bonds comes in months and is kept in years.
ACCOUNTS = {"prim": (5793, -1), "prim_cg": (5783, -1), "interest": (5760, 1), "nominal": (5727, -1), "debt": (13762, 1), "net_debt": (4513, 1),
            "selic_share": (4177, 1), "term": (10618, 1 / 12)}
# What the tab's reading is worked out from: without any of these the run fails, and the dashboard keeps last week's file.
NEEDED = ("prim", "interest", "debt", "selic_share", "term", "fx_prim_y1", "fx_debt_y1", "auc_rate_fix")

def get(url, timeout=120):
    r = subprocess.run(["curl", "-fsS", "-L", "--http1.1", "-m", str(timeout), "--retry", "2", "--retry-all-errors",
                        "-A", "regime-dashboard/1.0", url], capture_output=True)  # -f: a 404 or 429 is an error, not an answer
    if r.returncode != 0 or not r.stdout:
        raise RuntimeError(r.stderr.decode()[:160] or "empty answer")
    return r.stdout

def put(sid, pairs, dec=2, **more):
    pairs = sorted((d, v) for d, v in pairs if d is not None and v is not None and d <= TODAY)
    if not pairs:
        raise RuntimeError(sid + ": no observations")
    ids.append(sid)
    rows.extend({"id": sid, "date": d.isoformat(), "value": round(v, dec) + 0.0, **more} for d, v in pairs)

def sgs(code):
    u = (f"https://api.bcb.gov.br/dados/serie/bcdata.sgs.{code}/dados?formato=json"
         f"&dataInicial={FIRST:%d/%m/%Y}&dataFinal={TODAY:%d/%m/%Y}")
    return [(dt.datetime.strptime(r["data"], "%d/%m/%Y").date(), float(r["valor"])) for r in json.loads(get(u))]

def accounts(): # Banco Central fiscal statistics, monthly: flows summed over twelve months and stocks, in percent of GDP
    for sid, (code, sign) in ACCOUNTS.items():
        try:
            put(sid, [(d, sign * v) for d, v in sgs(code)], 2)
        except Exception as e:
            problems.append(f"{sid}: {e}")

def focus(indicator, year): # the median forecast for one calendar year, as it stood on each day of the survey
    q = (f"$top=600&$filter=Indicador eq '{indicator}' and DataReferencia eq '{year}' and baseCalculo eq 0"
         "&$orderby=Data desc&$format=json&$select=Data,Mediana")
    u = "https://olinda.bcb.gov.br/olinda/servico/Expectativas/versao/v1/odata/ExpectativasMercadoAnuais?" + up.quote(q, safe="=&$,'")
    return [(dt.date.fromisoformat(r["Data"]), float(r["Mediana"])) for r in json.loads(get(u))["value"]]

def expectations(): # Focus survey: the primary balance forecasters expect for this year and the next, and the gross debt for the next
    for sid, indicator, ahead in (("fx_prim_y0", "Resultado primário", 0), ("fx_prim_y1", "Resultado primário", 1),
                                  ("fx_debt_y1", "Dívida bruta do governo geral", 1)):
        try:
            put(sid, focus(indicator, TODAY.year + ahead), 2, ref=TODAY.year + ahead)
        except Exception as e:
            problems.append(f"{sid}: {e}")

def auction_lines(body): # one dictionary per line of a yearly file of auction results, keyed by the file's own Portuguese headings
    z = zipfile.ZipFile(io.BytesIO(body))
    name = next(n for n in z.namelist() if n.startswith("xl/worksheets/sheet"))
    shared = []
    if "xl/sharedStrings.xml" in z.namelist():
        shared = [re.sub(r"<[^>]+>", "", s) for s in re.findall(r"<si>(.*?)</si>", z.read("xl/sharedStrings.xml").decode("utf-8"), flags=re.S)]
    head, out = None, []
    for row in re.findall(r"<row[^>]*>(.*?)</row>", z.read(name).decode("utf-8"), flags=re.S):
        cells = {}
        for ref, attrs, inner in re.findall(r'<c r="([A-Z]+)\d+"([^>]*?)(?:/>|>(.*?)</c>)', row, flags=re.S):
            v, t = re.search(r"<v>(.*?)</v>", inner or "", re.S), re.search(r"<t[^>]*>(.*?)</t>", inner or "", re.S)
            cells[ref] = (shared[int(v.group(1))] if 't="s"' in attrs and v else v.group(1) if v else t.group(1) if t else "").strip()
        if head is None:
            if "Data do leilão" in cells.values():
                head = {v: k for k, v in cells.items() if v}
        elif re.match(r"^\d", cells.get(head["Data do leilão"], "")):  # a line of results: its date is a day count
            out.append({name: cells.get(col, "") for name, col in head.items()})
    if head is None:
        raise RuntimeError("auction file: headings not found")
    return out

def weekly(lines): # per week ending on a Friday: what the Treasury offered and sold in its regular auctions, and its extraordinary ones
    num = lambda v: float(v) if re.match(r"^-?\d+(\.\d+)?(E[+-]?\d+)?$", v or "", re.I) else None
    day = lambda v: dt.date(1899, 12, 30) + dt.timedelta(days=int(num(v))) if num(v) and 30000 < num(v) < 80000 else None
    weeks = {}
    for r in lines:
        d, kind, bond = day(r.get("Data do leilão")), r.get("Tipo de leilão", ""), r.get("Título", "")
        if not d:
            continue
        w = weeks.setdefault(d + dt.timedelta(days=(4 - d.weekday()) % 7), {"lines": 0, "full": 0, "fin": {}, "rate": {}, "term": [0.0, 0.0], "extra": 0.0})
        offered, sold, money, rate, due = num(r.get("Oferta")), num(r.get("Venda")), num(r.get("Financeiro (R$)")), num(r.get("Taxa média")), day(r.get("Data de vencimento"))
        if kind.startswith("Extra"):
            w["extra"] += (money or 0.0) / 1e9
            continue
        if kind != "Venda" or offered is None or sold is None:
            continue
        group = "fix" if bond in ("LTN", "NTN-F") else "real" if bond == "NTN-B" else "float" if bond == "LFT" else "other"
        w["fin"][group] = w["fin"].get(group, 0.0) + (money or 0.0) / 1e9
        if r.get("Volta", "").startswith("1"):  # the second round is an optional extra allotment to dealers at the first round's price
            w["lines"] += 1
            w["full"] += sold >= offered > 0
        if money and rate is not None and group in ("fix", "real"):
            a = w["rate"].setdefault(group, [0.0, 0.0])
            a[0], a[1] = a[0] + rate * 100 * money, a[1] + money
            if group == "fix" and due:
                w["term"][0], w["term"][1] = w["term"][0] + (due - d).days / 365.25 * money, w["term"][1] + money
    return weeks

def auctions(): # Tesouro Nacional: results of every auction of domestic federal debt, one file per year
    lines = []
    for year in range((TODAY - dt.timedelta(days=790)).year, TODAY.year + 1):
        try:
            lines += auction_lines(get(f"https://sisweb.tesouro.gov.br/apex/cosis/rleiloes/arquivos/unico/desc/historico-leiloes-{year}.xlsx", 180))
        except Exception as e:
            if year != TODAY.year or TODAY.month > 1:  # in January the new year's file may not exist yet
                problems.append(f"auctions {year}: {e}")
    weeks = weekly(lines)
    days = sorted(weeks)
    if len(days) < 30 or (TODAY - days[-1]).days > 45:
        raise RuntimeError("auctions: too few weeks or stale")
    def over4(i, pick): # the four weeks ending at week i, summed
        return sum(pick(weeks[d]) for d in days[max(0, i - 3):i + 1])
    fin = lambda w: sum(w["fin"].values())
    out = {k: [] for k in ("auc_float", "auc_full", "auc_rate_fix", "auc_rate_real", "auc_term_fix", "auc_extra")}
    for i, d in enumerate(days):
        if i < 3:
            continue
        total = over4(i, fin)
        if total:
            out["auc_float"].append((d, over4(i, lambda w: w["fin"].get("float", 0.0)) / total * 100))
        n = over4(i, lambda w: w["lines"])
        if n:
            out["auc_full"].append((d, over4(i, lambda w: w["full"]) / n * 100))
        for sid, group in (("auc_rate_fix", "fix"), ("auc_rate_real", "real")):
            money = over4(i, lambda w: w["rate"].get(group, [0, 0])[1])
            if money:
                out[sid].append((d, over4(i, lambda w: w["rate"].get(group, [0, 0])[0]) / money))
        money = over4(i, lambda w: w["term"][1])
        if money:
            out["auc_term_fix"].append((d, over4(i, lambda w: w["term"][0]) / money))
        out["auc_extra"].append((d, weeks[d]["extra"]))
    for sid, pairs in out.items():
        try:
            put(sid, pairs, 2)
        except Exception as e:
            problems.append(f"{sid}: {e}")

if __name__ == "__main__":
    for name, fn in (("accounts", accounts), ("expectations", expectations), ("auctions", auctions)):
        try:
            fn()
        except Exception as e:
            problems.append(f"{name}: {e}")
    missing = [k for k in NEEDED if k not in ids]
    if missing:
        print(json.dumps({"ok": False, "series": len(ids), "missing": missing, "problems": problems}))
        sys.exit(2)
    meta = [{"label": "fetch_fiscal.py", "value": open(os.path.abspath(__file__), encoding="utf-8").read(), "type": "code", "lang": "python"},
            {"label": "Inputs", "value": "Banco Central do Brasil (fiscal statistics in SGS; Focus survey of market expectations), Tesouro Nacional (results of the auctions of domestic federal debt)"},
            {"label": "Run", "value": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")},
            {"label": "Skipped", "value": "; ".join(problems) or "none"}]
    with open(os.path.join(OUT, "fiscal_series.json"), "w", encoding="utf-8") as f:
        json.dump({"rows": rows, "meta": meta}, f, ensure_ascii=False, separators=(",", ":"))
    newest, value = {}, {}
    for r in rows:  # rows of one series are in date order, so the last one seen is its latest
        newest[r["id"]], value[r["id"]] = r["date"], r["value"]
    keys = ("prim", "prim_cg", "interest", "nominal", "debt", "net_debt", "selic_share", "term", "fx_prim_y0", "fx_prim_y1", "fx_debt_y1",
            "auc_float", "auc_full", "auc_rate_fix", "auc_rate_real", "auc_term_fix")
    print(json.dumps({"ok": True, "series": len(ids), "rows": len(rows), "problems": problems,
                      "headline": {k: [value.get(k), newest.get(k)] for k in keys}}))
