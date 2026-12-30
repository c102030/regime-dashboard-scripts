"""Tests of the weekly theme scripts' rules, without the network: python3 -m unittest discover tests"""
import datetime as dt, io, json, os, sys, tempfile, unittest, zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import fetch_geo as G
import fetch_fiscal as F
import fetch_diffusion as X
import digest_themes as T

D = dt.date


def write(folder, name, series, more=()):
    rows = [{"id": k, "date": d, "value": v} for k, pairs in series.items() for d, v in pairs] + list(more)
    with open(os.path.join(folder, name), "w", encoding="utf-8") as f:
        json.dump({"rows": rows, "meta": []}, f)


def daily(last, values):  # one value per day, ending on `last`
    return [((last - dt.timedelta(days=len(values) - 1 - i)).isoformat(), v) for i, v in enumerate(values)]


class Geo(unittest.TestCase):
    def test_mean_waits_for_two_thirds_of_the_window(self):
        pairs = [(D(2026, 1, 1) + dt.timedelta(days=i), float(i)) for i in range(10)]
        out = dict(G.mean_over(pairs, 7))
        self.assertNotIn(D(2026, 1, 4), out)                 # four of seven days: not yet
        self.assertEqual(out[D(2026, 1, 5)], 2.0)            # five of seven: the mean of 0..4
        self.assertEqual(out[D(2026, 1, 10)], 6.0)           # a full window: the mean of 3..9

    def test_mean_drops_days_that_left_the_window(self):
        pairs = [(D(2026, 1, 1), 100.0)] + [(D(2026, 2, 1) + dt.timedelta(days=i), 1.0) for i in range(7)]
        self.assertEqual(dict(G.mean_over(pairs, 7))[D(2026, 2, 7)], 1.0)

    def test_serial_dates(self):
        self.assertEqual(G.serial(46384.0), D(2026, 12, 28))
        self.assertIsNone(G.serial("20261228"))
        self.assertIsNone(G.serial(1.0))

    def test_reads(self):
        end = D(2026, 12, 28)
        flat = lambda v, n=800: daily(end, [v] * n)
        base = {"gpr_30": flat(100), "gpr_7": flat(100), "gpr_thr30": flat(100), "gpr_act30": flat(100), "gpr_m": [("2026-11-01", 100)],
                "gpr_30_long": [((end - dt.timedelta(days=7 * i)).isoformat(), 90 + i % 30) for i in range(260)],
                "epu_30": flat(200), "tpu_m": [(f"{y}-{m:02d}-01", 100 + m) for y in range(2020, 2027) for m in range(1, 13)],
                "brent": flat(70), "be5": flat(2.3), "gold": flat(3000), "usd": flat(120), "gscpi": [("2026-08-31", 0.1), ("2026-09-30", 0.1), ("2026-10-31", 0.1), ("2026-11-30", 0.1)],
                "defence": flat(100), "tariff": [("2025-09-30", 9.0), ("2025-12-31", 9.0), ("2026-03-31", 8.0), ("2026-06-30", 8.0), ("2026-09-30", 7.0)]}
        for port in T.PORTS:
            base[port + "_7"], base[port + "_norm"] = flat(80), [(end.isoformat(), 80)]
        with tempfile.TemporaryDirectory() as folder:
            write(folder, "geo_series.json", base)
            calm = T.geo(folder)
            self.assertEqual((calm["read"], calm["energy"], calm["shipping"], calm["supply_chains"], calm["havens"]), ("contained", "flat", "flowing", "normal", "apart"))
            shut = dict(base, hormuz_7=daily(end, [80] * 700 + [2] * 100))
            write(folder, "geo_series.json", shut)
            one = T.geo(folder)
            self.assertEqual((one["read"], one["below_three_quarters_of_usual"], one["ships_7d_avg_vs_usual"]["hormuz"][2]), ("transmitting", ["hormuz"], 3))   # 2.5% rounds up, as on the page
            wide = dict(shut, gscpi=[("2026-08-31", 0.1), ("2026-09-30", 0.6), ("2026-10-31", 0.9), ("2026-11-30", 1.1)], be5=daily(end, [2.3] * 740 + [2.5] * 60))
            write(folder, "geo_series.json", wide)
            self.assertEqual(T.geo(folder)["read"], "spreading")
            # a price a fifth above a year earlier counts as energy under stress; a tenth does not
            write(folder, "geo_series.json", dict(base, brent=daily(end, [70] * 500 + [85] * 300)))
            self.assertEqual(T.geo(folder)["energy"], "higher")
            write(folder, "geo_series.json", dict(base, brent=daily(end, [70] * 500 + [77] * 300)))
            self.assertEqual(T.geo(folder)["energy"], "flat")


def sheet(lines):  # a yearly auction file as the Treasury writes it: inline strings, headings a few rows down
    cell = lambda col, n, v: f'<c r="{col}{n}" t="inlineStr"><is><t>{v}</t></is></c>' if isinstance(v, str) else f'<c r="{col}{n}"><v>{v}</v></c>'
    heads = ["Data do leilão", "Título", "Tipo de leilão", "Volta", "Data de liquidação", "Data de vencimento", "Oferta", "Taxa média", "Taxa de corte", "Venda", "Financeiro (R$)"]
    xml = ['<row r="1">' + cell("B", 1, "Tesouro Nacional") + "</row>", '<row r="2">' + "".join(cell("BCDEFGHIJKL"[i], 2, h) for i, h in enumerate(heads)) + "</row>",
           '<row r="3">' + cell("B", 3, "Auction Date") + cell("C", 3, "Bond Type") + "</row>"]
    for n, line in enumerate(lines, 4):
        xml.append(f'<row r="{n}">' + "".join(cell("BCDEFGHIJKL"[i], n, v) for i, v in enumerate(line)) + "</row>")
    body = io.BytesIO()
    with zipfile.ZipFile(body, "w") as z:
        z.writestr("xl/worksheets/sheet1.xml", "<worksheet><sheetData>" + "".join(xml) + "</sheetData></worksheet>")
    return body.getvalue()


class Fiscal(unittest.TestCase):
    day = staticmethod(lambda d: float((d - D(1899, 12, 30)).days))

    def lines(self):
        tue, thu, due = self.day(D(2026, 12, 15)), self.day(D(2026, 12, 17)), self.day(D(2029, 1, 1))
        return [[thu, "LTN", "Venda", "1.ª volta", thu + 1, due, 1000.0, 0.14, 0.14, 1000.0, 7.0e8],
                [thu, "LTN", "Venda", "2.ª volta", thu + 1, due, 250.0, 0.14, 0.14, 0.0, 0.0],
                [thu, "NTN-F", "Venda", "1.ª volta", thu + 1, due, 1000.0, 0.15, 0.15, 500.0, 3.0e8],
                [tue, "LFT", "Venda", "1.ª volta", tue + 1, due, 100.0, 0.001, 0.001, 100.0, 1.0e9],
                [tue, "NTN-B", "Extra Compra", "1.ª volta", tue + 1, due, 100.0, 0.07, 0.07, 100.0, 2.0e9]]

    def test_file_lines_are_read_by_their_headings(self):
        got = F.auction_lines(sheet(self.lines()))
        self.assertEqual(len(got), 5)
        self.assertEqual((got[0]["Título"], got[0]["Oferta"], got[2]["Venda"]), ("LTN", "1000.0", "500.0"))

    def test_week_adds_up(self):
        weeks = F.weekly(F.auction_lines(sheet(self.lines())))
        self.assertEqual(list(weeks), [D(2026, 12, 18)])       # both days fall in the week ending Friday the 18th
        w = weeks[D(2026, 12, 18)]
        self.assertEqual((w["lines"], w["full"]), (3, 2))      # second rounds and extraordinary auctions are not lines offered
        self.assertAlmostEqual(w["fin"]["fix"], 1.0)
        self.assertAlmostEqual(w["fin"]["float"], 1.0)
        self.assertAlmostEqual(w["extra"], 2.0)
        self.assertAlmostEqual(w["rate"]["fix"][0] / w["rate"]["fix"][1], 14.3)   # weighted by the money raised
        self.assertAlmostEqual(w["term"][0] / w["term"][1], (D(2029, 1, 1) - D(2026, 12, 17)).days / 365.25)

    def test_reads(self):
        end = D(2026, 12, 24)
        months = [f"{y}-{m:02d}-01" for y in (2025, 2026) for m in range(1, 13)][:23]
        flat = lambda v: [(m, v) for m in months]
        weeks = lambda vs: [((D(2026, 12, 18) - dt.timedelta(days=7 * (len(vs) - 1 - i))).isoformat(), v) for i, v in enumerate(vs)]
        ref = [{"id": "fx_prim_y0", "date": end.isoformat(), "value": -0.5, "ref": 2026}]
        def run(prim, owed, rate):
            series = {"prim": flat(-0.4), "prim_cg": flat(-0.3), "interest": flat(9.0), "nominal": flat(-9.4), "debt": flat(83.0), "net_debt": flat(69.0),
                      "selic_share": flat(53.0), "term": flat(46.0), "fx_prim_y1": daily(end, prim), "fx_debt_y1": daily(end, owed),
                      "auc_rate_fix": weeks(rate), "auc_rate_real": weeks([7.0] * 60), "auc_term_fix": weeks([2.0] * 60), "auc_float": weeks([20.0] * 60),
                      "auc_full": weeks([80.0] * 60), "auc_extra": weeks([0.0] * 57 + [1.5, 0.0, 2.5])}
            with tempfile.TemporaryDirectory() as folder:
                write(folder, "fiscal_series.json", series, ref + [{"id": "fx_prim_y1", "date": "2020-01-01", "value": 0.0, "ref": 2027}])
                return T.fiscal(folder)
        good = run([-0.4] * 30 + [-0.2] * 10, [88.0] * 40, [14.5] * 50 + [14.0] * 10)
        self.assertEqual((good["read"], good["expected_primary"], good["expected_debt"], good["funding"]), ("credited", "better", "same", "cheaper"))
        self.assertEqual(good["extraordinary_auctions_13w_brl_bn"], 4.0)
        bad = run([-0.2] * 30 + [-0.4] * 10, [87.0] * 30 + [88.0] * 10, [14.0] * 50 + [14.5] * 10)
        self.assertEqual((bad["read"], bad["expected_primary"], bad["expected_debt"], bad["funding"]), ("doubted", "worse", "higher", "dearer"))
        self.assertEqual(run([-0.2] * 40, [87.0] * 30 + [88.0] * 10, [14.5] * 50 + [14.0] * 10)["read"], "mixed")
        self.assertEqual(run([-0.2] * 40, [88.0] * 40, [14.0] * 50 + [14.05] * 10)["funding"], "same")   # a twentieth of a point is no move


class Diffusion(unittest.TestCase):
    def test_periods_are_dated_by_their_last_day(self):
        self.assertEqual(X.period_end("2026-11", "M"), D(2026, 11, 30))
        self.assertEqual(X.period_end("2026-07", "Q"), D(2026, 9, 30))             # a calendar quarter is named by its first month
        self.assertEqual(X.period_end("2026-10", "Q", True), D(2026, 10, 31))      # a fiscal quarter by its last
        self.assertEqual(X.period_end("2026-10", "Q"), D(2026, 12, 31))
        self.assertEqual(X.period_end("2026-01", "Y"), D(2026, 12, 31))
        self.assertEqual(X.period_end("2024-02", "M"), D(2024, 2, 29))

    def test_growth_needs_the_same_period_a_year_before(self):
        pairs = [(D(2025, 9, 30), 100.0), (D(2026, 6, 30), 150.0), (D(2026, 9, 30), 210.0)]
        self.assertEqual(X.growth(pairs), [(D(2026, 9, 30), 110.00000000000001)])

    def test_reads(self):
        quarters = [f"{y}-{md}" for y in (2015 + i for i in range(12)) for md in ("03-31", "06-30", "09-30", "12-31")][:-1]
        months = [X.period_end(f"{y}-{m:02d}", "M").isoformat() for y in (2025, 2026) for m in range(1, 13)][:23]
        def run(back, prod_now):
            series = {"paying": [(m, 40.0 + i) for i, m in enumerate(months)], "workers": [(q, 30.0 + i) for i, q in enumerate(quarters[-6:])],
                      "capex": [(q, 100.0) for q in quarters[-6:]], "capex_yoy": [(quarters[-5], 60.0), (quarters[-1], 100.0)],
                      "back": [(quarters[-5], back[0]), (quarters[-1], back[1])], "gap": [(quarters[-5], 300.0), (quarters[-1], 600.0)],
                      "prod_yoy": [(q, 2.0) for q in quarters[:-1]] + [(quarters[-1], prod_now)], "tokens": [(m, 10.0 * (i + 1)) for i, m in enumerate(months)],
                      "agents": [(months[-1], 6.0)], "nvda": [(quarters[-1], 100.0)], "nvda_yoy": [(quarters[-1], 110.0)], "labs": [(months[-1], 130.0)],
                      "soft_jobs": [(m, 70.0) for m in months], "si": [(months[-1], 157.9)], "si_yoy": [(months[-1], 19.9)]}
            with tempfile.TemporaryDirectory() as folder:
                write(folder, "diff_series.json", series)
                return T.diffusion(folder)
        self.assertEqual((run((4.0, 15.0), 2.4)["read"], run((4.0, 15.0), 2.4)["productivity"]), ("revenue", "usual"))   # within half a point of its usual pace
        self.assertEqual(run((4.0, 15.0), 2.6)["read"], "both")
        self.assertEqual(run((15.0, 4.0), 2.6)["read"], "productivity")
        self.assertEqual(run((15.0, 4.0), 1.0)["read"], "neither")
        self.assertEqual(run((15.0, 4.0), 1.0)["productivity"], "below")


if __name__ == "__main__":
    unittest.main()
