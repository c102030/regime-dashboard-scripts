#!/usr/bin/env python3
"""Geopolitical tension and the channels it travels through: the news-based risk index, policy uncertainty, energy, grain
and gold prices, ships through the main chokepoints, supply-chain pressure, the tariff the United States collects,
inflation priced into bonds, the dollar and defence shares. Writes geo_series.json as {rows, meta}.
Standard library only; network via curl.
Usage: python3 fetch_geo.py <output-dir>"""
import csv, io, json, os, struct, subprocess, sys, time, datetime as dt, urllib.parse as up
from zoneinfo import ZoneInfo

OUT = sys.argv[1] if len(sys.argv) > 1 else "."
TODAY = dt.datetime.now(ZoneInfo("America/Sao_Paulo")).date()
START = TODAY - dt.timedelta(days=800)  # a little over two years, so every daily chart can be set against a year earlier
rows, problems, ids = [], [], []
PORTS = {"suez": "Suez Canal", "bab": "Bab el-Mandeb Strait", "hormuz": "Strait of Hormuz", "cape": "Cape of Good Hope",
         "taiwan": "Taiwan Strait", "panama": "Panama Canal"}
# What the tab's reading is worked out from. A missing passage would read as an open one, so without any of these the run fails.
NEEDED = ("gpr_30", "gpr_30_long", "brent", "be5", "gold", "usd", "gscpi") + tuple(p + s for p in ("hormuz", "suez", "bab", "panama", "taiwan") for s in ("_7", "_norm"))

def get(url, timeout=120, agent="regime-dashboard/1.0"):
    r = subprocess.run(["curl", "-fsS", "-L", "--http1.1", "-m", str(timeout), "--retry", "2", "--retry-all-errors",
                        "-A", agent, url], capture_output=True)  # -f: a 404 or 429 is an error, not an answer
    if r.returncode != 0 or not r.stdout:
        raise RuntimeError(r.stderr.decode()[:160] or "empty answer")
    return r.stdout

def put(sid, pairs, dec=2):
    pairs = sorted((d, v) for d, v in pairs if d is not None and v is not None and d <= TODAY)
    if not pairs:
        raise RuntimeError(sid + ": no observations")
    ids.append(sid)
    rows.extend({"id": sid, "date": d.isoformat(), "value": round(v, dec) + 0.0} for d, v in pairs)

def fred(code, start): # the CSV behind FRED's own graphs, which needs no key; it answers curl's own client name and refuses others
    r = subprocess.run(["curl", "-sS", "-L", "--http1.1", "-m", "45", f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={code}&cosd={start}"],
                       capture_output=True)
    table = list(csv.reader(io.StringIO(r.stdout.decode(errors="replace")))) if r.returncode == 0 else []
    if not table or table[0][0].strip().lower() not in ("observation_date", "date"):
        raise RuntimeError("FRED's CSV download did not answer for " + code)
    time.sleep(0.4)  # spaced out, as a person clicking through FRED would be
    return [(dt.date.fromisoformat(r[0]), float(r[1])) for r in table[1:] if len(r) > 1 and r[1] not in ("", ".")]

def yahoo(symbol): # daily closes over two years; today's unfinished session is left out
    q, r = f"/v8/finance/chart/{up.quote(symbol)}?range=2y&interval=1d", None
    for host, wait in (("query1", 1), ("query2", 6), ("query1", 20)):  # unofficial endpoint: go slowly, back off when it is busy
        time.sleep(wait)
        try:
            r = json.loads(get(f"https://{host}.finance.yahoo.com{q}", 40))["chart"]["result"][0]
            break
        except (RuntimeError, ValueError, KeyError, TypeError, IndexError):
            r = None
    if not r:
        raise RuntimeError("no answer from Yahoo Finance for " + symbol)
    off, out = r["meta"].get("gmtoffset", 0), {}
    for t, c in zip(r["timestamp"], r["indicators"]["quote"][0]["close"]):
        if c is not None:
            out[dt.datetime.fromtimestamp(t + off, dt.timezone.utc).date()] = float(c)
    return {d: v for d, v in out.items() if d < TODAY}

def mean_over(pairs, days): # average of the observations in the `days` up to each date, once at least two thirds of those days are there
    pairs, out, lo, total = sorted(pairs), [], 0, 0.0
    for i, (d, v) in enumerate(pairs):
        total += v
        while (d - pairs[lo][0]).days >= days:
            total -= pairs[lo][1]
            lo += 1
        if (i - lo + 1) * 3 >= days * 2:
            out.append((d, total / (i - lo + 1)))
    return out

def xls(data): # the first sheet of an Excel 97 file (BIFF8 records inside a compound file) as {(row, column): number or text}
    if data[:8] != b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        raise RuntimeError("not an Excel 97 file")
    u16, u32 = (lambda b, o: struct.unpack_from("<H", b, o)[0]), (lambda b, o: struct.unpack_from("<I", b, o)[0])
    size, END = 1 << u16(data, 30), 0xFFFFFFFC
    sector = lambda n: data[(n + 1) * size:(n + 2) * size]
    table, more = list(struct.unpack_from("<109I", data, 76)), u32(data, 68)
    while more < END and len(table) < 100000:  # allocation sectors beyond the 109 the header lists
        block = struct.unpack("<%dI" % (size // 4), sector(more))
        table, more = table + list(block[:-1]), block[-1]
    fat = [x for n in table if n < END for x in struct.unpack("<%dI" % (size // 4), sector(n))]
    def chain(n):
        out = []
        while n < END and len(out) <= len(fat):
            out.append(sector(n))
            n = fat[n]
        return b"".join(out)
    folder, book = chain(u32(data, 48)), None
    for i in range(0, len(folder) - 127, 128):
        e = folder[i:i + 128]
        if e[66] == 2 and e[:max(u16(e, 64) - 2, 0)].decode("utf-16-le", "replace") in ("Workbook", "Book"):
            if u32(e, 120) < u32(data, 56):
                raise RuntimeError("workbook too small to read")
            book = chain(u32(e, 116))[:u32(e, 120)]
    if book is None:
        raise RuntimeError("no workbook inside the file")
    def rk(v): # a number packed into four bytes: an integer or the top of a float, either one optionally in hundredths
        if v & 2:
            x = v >> 2
            x = x - (1 << 30) if x & (1 << 29) else x
        else:
            x = struct.unpack("<d", struct.pack("<II", 0, v & 0xFFFFFFFC))[0]
        return x / 100 if v & 1 else float(x)
    pos, part, cells, parts, last = 0, -1, {}, [], None
    while pos + 4 <= len(book):
        rid, n = struct.unpack_from("<HH", book, pos)
        body, pos = book[pos + 4:pos + 4 + n], pos + 4 + n
        if rid == 0x0809:
            part += 1
        elif rid == 0x000A and part == 1:
            break  # end of the first sheet
        elif rid == 0x00FC and part == 0:
            parts = [body]
        elif rid == 0x003C and last == 0x00FC:
            parts.append(body)
            continue  # a shared-strings record may be continued more than once
        elif part == 1 and rid == 0x0203:
            cells[struct.unpack_from("<HH", body)] = struct.unpack_from("<d", body, 6)[0]
        elif part == 1 and rid == 0x027E:
            cells[struct.unpack_from("<HH", body)] = rk(u32(body, 6))
        elif part == 1 and rid == 0x00BD:
            r, c = struct.unpack_from("<HH", body)
            for k in range((n - 6) // 6):
                cells[(r, c + k)] = rk(u32(body, 6 + 6 * k))
        elif part == 1 and rid == 0x0006 and body[12:14] != b"\xff\xff":
            cells[struct.unpack_from("<HH", body)] = struct.unpack_from("<d", body, 6)[0]
        elif part == 1 and rid == 0x00FD:
            cells[struct.unpack_from("<HH", body)] = ("s", u32(body, 6))
        last = rid
    shared, k, p = [], 0, 8
    def take(count): # bytes that may run on into the next record
        nonlocal k, p
        out = b""
        while count:
            while k < len(parts) and p >= len(parts[k]):
                k, p = k + 1, 0
            if k >= len(parts):
                raise RuntimeError("shared strings cut short")
            piece = parts[k][p:p + count]
            out, p, count = out + piece, p + len(piece), count - len(piece)
        return out
    for _ in range(u32(parts[0], 4) if parts else 0):
        chars, flags = struct.unpack("<HB", take(3))
        runs = struct.unpack("<H", take(2))[0] if flags & 8 else 0
        ext = struct.unpack("<I", take(4))[0] if flags & 4 else 0
        wide, text = flags & 1, ""
        while chars:
            if p >= len(parts[k]):  # the text runs on into the next record, which opens with its own width flag
                k, p = k + 1, 1
                if k >= len(parts):
                    raise RuntimeError("shared strings cut short")
                wide = parts[k][0] & 1
            step = min(chars, (len(parts[k]) - p) // (2 if wide else 1))
            if step == 0:
                p = len(parts[k])
                continue
            piece = parts[k][p:p + step * (2 if wide else 1)]
            text, p, chars = text + piece.decode("utf-16-le" if wide else "latin-1", "replace"), p + len(piece), chars - step
        take(runs * 4 + ext)
        shared.append(text)
    return {at: (shared[v[1]] if isinstance(v, tuple) and v[1] < len(shared) else v) for at, v in cells.items() if not isinstance(v, tuple) or v[1] < len(shared)}

def sheet(data, wanted): # the named columns of a sheet whose first row holds the names, as one list of values per row
    cells = xls(data)
    head = {str(v).strip(): c for (r, c), v in cells.items() if r == 0}
    missing = [name for name in wanted if name not in head]
    if missing:
        raise RuntimeError("columns missing: " + ", ".join(missing))
    return [[cells.get((r, head[name])) for name in wanted] for r in range(1, max(r for r, _ in cells) + 1)]

def serial(v): # Excel's day count, as a date
    return dt.date(1899, 12, 30) + dt.timedelta(days=int(v)) if isinstance(v, float) and 20000 < v < 80000 else None

def risk(): # Caldara and Iacoviello's geopolitical risk index, counted from newspaper articles: daily with its threats and acts parts, and monthly since 1990
    base = "https://www.matteoiacoviello.com/gpr_files/"
    daily = [(serial(d), v, a, t) for d, v, a, t in sheet(get(base + "data_gpr_daily_recent.xls", 240), ("date", "GPRD", "GPRD_ACT", "GPRD_THREAT"))]
    daily = sorted(r for r in daily if r[0] and isinstance(r[1], float))
    if not daily or (TODAY - daily[-1][0]).days > 45:
        raise RuntimeError("geopolitical risk index: the daily file is stale or empty")
    first = START - dt.timedelta(days=35)
    recent = [r for r in daily if r[0] >= first]
    for sid, col, days in (("gpr_7", 1, 7), ("gpr_30", 1, 30), ("gpr_act30", 2, 30), ("gpr_thr30", 3, 30)):
        put(sid, [p for p in mean_over([(r[0], r[col]) for r in recent if isinstance(r[col], float)], days) if p[0] >= START], 1)
    put("gpr_30_long", [p for p in mean_over([(r[0], r[1]) for r in daily if r[0] >= TODAY - dt.timedelta(days=5 * 366 + 35)], 30)
                        if p[0] >= TODAY - dt.timedelta(days=5 * 366) and p[0].weekday() == 4], 1)  # five years, one point a week, to place today's level
    try:
        month = [(serial(m), g) for m, g in sheet(get(base + "data_gpr_export.xls", 240), ("month", "GPR"))]
        put("gpr_m", [r for r in month if r[0] and r[0] >= dt.date(1990, 1, 1) and isinstance(r[1], float)], 1)
    except Exception as e:
        problems.append(f"risk, monthly: {e}")

def uncertainty(): # Baker, Bloom and Davis: US policy uncertainty in the news, daily, and its trade-policy part, monthly
    put("epu_30", [p for p in mean_over(fred("USEPUINDXD", START - dt.timedelta(days=35)), 30) if p[0] >= START], 1)
    put("tpu_m", fred("EPUTRADE", "2015-01-01"), 1)

def prices(): # futures closes: Brent crude, Dutch gas, gold and Chicago wheat
    for sid, symbol, scale, dec in (("brent", "BZ=F", 1, 2), ("ttf", "TTF=F", 1, 2), ("gold", "GC=F", 1, 0), ("wheat", "ZW=F", 0.01, 2)):
        try:
            put(sid, [(d, v * scale) for d, v in yahoo(symbol).items()], dec)
        except Exception as e:
            problems.append(f"{sid}: {e}")

def ships(): # IMF PortWatch: ships through each chokepoint a day, estimated from satellite tracking of their transponders
    u = "https://hub.arcgis.com/api/v3/datasets/3da2b9ca97684916b75c4013f95d18ab_0/downloads/data?format=csv&spatialRefId=4326&where=1%3D1"
    body = b""
    for wait in (0, 45):  # the whole table as one file; when the copy is being rebuilt the first answer is not the file yet
        time.sleep(wait)
        body = get(u, 300)
        if body[:40].decode("utf-8-sig", "replace").lower().startswith("date,"):
            break
    else:
        raise RuntimeError("PortWatch did not send the table")
    sid_of, first, seen, every = {name: sid for sid, name in PORTS.items()}, START - dt.timedelta(days=10), {sid: {} for sid in PORTS}, {sid: [] for sid in PORTS}
    for r in csv.DictReader(io.StringIO(body.decode("utf-8-sig", "replace"))):
        sid = sid_of.get(r.get("portname"))
        try:
            d = dt.date.fromisoformat((r.get("date") or "")[:10].replace("/", "-"))
            if sid:
                every[sid].append(float(r["n_total"]))
                if d >= first:
                    seen[sid][d] = (float(r["n_total"]), float(r.get("n_tanker") or 0))
        except (TypeError, ValueError):
            continue
    for sid, name in PORTS.items():
        try:
            days = seen[sid]
            if len(days) < 380 or (TODAY - max(days)).days > 21:
                raise RuntimeError("too few days or stale")
            put(sid + "_7", [p for p in mean_over([(d, v[0]) for d, v in days.items()], 7) if p[0] >= START], 1)
            usual = sorted(every[sid])[len(every[sid]) // 2]  # the middle day of everything PortWatch has, from 2019: what this passage usually carries
            put(sid + "_norm", [(max(START, min(days)), usual), (max(days), usual)], 1)
            if sid == "hormuz":
                put("hormuz_tk7", [p for p in mean_over([(d, v[1]) for d, v in days.items()], 7) if p[0] >= START], 1)
        except Exception as e:
            problems.append(f"ships, {name}: {e}")

def supply(): # New York Fed: global supply chain pressure index, in standard deviations from its average
    body = get("https://www.newyorkfed.org/medialibrary/research/interactives/gscpi/downloads/gscpi_data.xlsx", 120)
    out = []
    for when, v in sheet(body, ("Date", "GSCPI")):
        try:
            out.append((dt.datetime.strptime(str(when).strip(), "%d-%b-%Y").date(), float(v)))
        except (TypeError, ValueError):
            continue
    put("gscpi", [p for p in out if p[0] >= dt.date(2015, 1, 1)], 2)

def markets(): # what bonds, the dollar and defence shares price in
    put("be5", fred("T5YIE", START), 2)
    put("usd", fred("DTWEXBGS", START), 2)
    try:
        ita, spx = yahoo("ITA"), yahoo("^GSPC")
        days = sorted(d for d in ita if d in spx)
        put("defence", [(d, ita[d] / spx[d] / (ita[days[0]] / spx[days[0]]) * 100) for d in days], 1)
    except Exception as e:
        problems.append(f"defence: {e}")

def tariff(): # customs duties collected against goods imported, both at annual rates from the national accounts
    duties, goods = fred("B235RC1Q027SBEA", "2015-01-01"), dict(fred("A255RC1Q027SBEA", "2015-01-01"))
    end = lambda d: (dt.date(d.year + (d.month + 2) // 12, (d.month + 2) % 12 + 1, 1) - dt.timedelta(days=1))  # a quarter is dated by its last day
    put("tariff", [(end(d), v / goods[d] * 100) for d, v in duties if goods.get(d)], 2)

if __name__ == "__main__":
    for name, fn in (("risk", risk), ("uncertainty", uncertainty), ("prices", prices), ("markets", markets), ("tariff", tariff),
                     ("supply", supply), ("ships", ships)):
        try:
            fn()
        except Exception as e:
            problems.append(f"{name}: {e}")
    missing = [k for k in NEEDED if k not in ids]
    if missing:  # the tab could not be read from this file: nothing is written, and the dashboard keeps last week's
        print(json.dumps({"ok": False, "series": len(ids), "missing": missing, "problems": problems}))
        sys.exit(2)
    meta = [{"label": "fetch_geo.py", "value": open(os.path.abspath(__file__), encoding="utf-8").read(), "type": "code", "lang": "python"},
            {"label": "Inputs", "value": "Caldara and Iacoviello (geopolitical risk index), Baker, Bloom and Davis through FRED (economic policy uncertainty), Yahoo Finance (Brent, Dutch gas, gold and wheat futures, ITA and the S&P 500), IMF PortWatch (ships through chokepoints), Federal Reserve Bank of New York (global supply chain pressure index), FRED (five-year breakeven inflation, broad dollar index, customs duties and goods imports)"},
            {"label": "Run", "value": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")},
            {"label": "Skipped", "value": "; ".join(problems) or "none"}]
    with open(os.path.join(OUT, "geo_series.json"), "w", encoding="utf-8") as f:
        json.dump({"rows": rows, "meta": meta}, f, ensure_ascii=False, separators=(",", ":"))
    newest, value = {}, {}
    for r in rows:  # rows of one series are in date order, so the last one seen is its latest
        newest[r["id"]], value[r["id"]] = r["date"], r["value"]
    keys = ("gpr_7", "gpr_30", "gpr_m", "epu_30", "tpu_m", "brent", "ttf", "gold", "wheat", "suez_7", "bab_7", "hormuz_7", "cape_7", "gscpi", "be5", "usd", "defence", "tariff")
    print(json.dumps({"ok": True, "series": len(ids), "rows": len(rows), "problems": problems,
                      "headline": {k: [value.get(k), newest.get(k)] for k in keys}}))
