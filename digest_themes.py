#!/usr/bin/env python3
"""Digests for the written readings of three parts of the dashboard, worked out from the weekly files in the given folder
with the same rules of thumb the page applies: fiscal (fiscal_series.json), geo (geo_series.json) and diffusion
(diff_series.json). Prints one JSON line {"ok", "problems", "digest": {<theme>: {...}}}. Standard library only, no network.
Usage: python3 digest_themes.py <output-dir> <theme> [<theme> ...]"""
import json, os, sys, datetime as dt


def load(out, name):
    by, extra = {}, {}
    with open(os.path.join(out, name), encoding="utf-8") as f:
        table = json.load(f)["rows"]
    for r in table:
        if r.get("value") is None:
            continue
        by.setdefault(r["id"], []).append((r["date"], r["value"]))
        extra.setdefault(r["id"], []).append(r)
    for k in by:
        by[k].sort()
    return by, extra


def tools(by):
    def at(k, d):  # the latest observation on or before a date
        seen = [p for p in by.get(k, []) if p[0] <= d]
        return seen[-1] if seen else None
    last = lambda k: by[k][-1]  # for what the reading cannot do without: a missing series stops the digest
    nth = lambda k, n: by[k][-1 - n] if len(by.get(k, [])) > n else None  # n observations before the latest
    return at, last, nth


def value(p):  # the value of an observation that may be missing
    return p[1] if p else None


def vd(p):  # an observation as [value, date], the order every digest uses
    return [p[1], p[0]] if p else None


def days(d, n):  # the date n days before d
    return (dt.date.fromisoformat(d) - dt.timedelta(days=n)).isoformat()


def year(d, n):
    return str(int(d[:4]) + n) + d[4:]


def pct(a, b):
    return round((a / b - 1) * 100, 1)


def fiscal(out):
    by, extra = load(out, "fiscal_series.json")
    at, last, nth = tools(by)
    p, i, debt, share, term = last("prim"), last("interest"), last("debt"), last("selic_share"), last("term")
    f1, fd, rate, fix_term = last("fx_prim_y1"), last("fx_debt_y1"), last("auc_rate_fix"), nth("auc_term_fix", 0)
    f1_4w, fd_4w, rate_13w = at("fx_prim_y1", days(f1[0], 28)), at("fx_debt_y1", days(fd[0], 28)), at("auc_rate_fix", days(rate[0], 91))
    expect = "better" if f1[1] > f1_4w[1] + 0.02 else "worse" if f1[1] < f1_4w[1] - 0.02 else "same"
    owed = "lower" if fd[1] < fd_4w[1] - 0.05 else "higher" if fd[1] > fd_4w[1] + 0.05 else "same"
    funding = "cheaper" if rate[1] < rate_13w[1] - 0.10 else "dearer" if rate[1] > rate_13w[1] + 0.10 else "same"
    passed = [expect != "worse", owed != "higher", funding != "dearer"].count(True)
    extra_13w = round(sum(v for d, v in by.get("auc_extra", []) if d > days(rate[0], 91)), 1)
    fix_1y = at("auc_term_fix", days(fix_term[0], 364)) if fix_term else None
    focus = {str(extra[k][-1].get("ref")): vd(nth(k, 0)) for k in ("fx_prim_y0", "fx_prim_y1") if k in by}
    return {"read": "credited" if passed == 3 else "doubted" if passed == 0 else "mixed",
            "expected_primary": expect, "expected_debt": owed, "funding": funding,
            "accounts": "improving" if p[1] > nth("prim", 3)[1] else "worsening", "debt": "rising" if debt[1] > nth("debt", 12)[1] else "falling",
            "fixed_rate_term": None if not fix_term or not fix_1y else "shorter" if fix_term[1] < fix_1y[1] else "longer",
            "primary_12m_pct_gdp": [p[1], p[0]], "three_months_before": nth("prim", 3)[1], "a_year_before": nth("prim", 12)[1],
            "primary_central_government": vd(nth("prim_cg", 0)), "interest_12m_pct_gdp": [i[1], i[0]], "interest_a_year_before": nth("interest", 12)[1],
            "nominal_balance": vd(nth("nominal", 0)), "gross_debt_pct_gdp": [debt[1], debt[0]], "gross_debt_a_year_before": nth("debt", 12)[1],
            "net_debt": vd(nth("net_debt", 0)), "selic_linked_share": [share[1], share[0]], "selic_linked_share_a_year_before": nth("selic_share", 12)[1],
            "average_term_years": [term[1], term[0]], "average_term_a_year_before": nth("term", 12)[1],
            "focus_primary": focus,
            "focus_primary_next_year_4_weeks_before": f1_4w[1],
            "focus_debt_next_year": [fd[1], fd[0]], "focus_debt_next_year_4_weeks_before": fd_4w[1],
            "auction_fixed_rate_4w": [rate[1], rate[0]], "auction_fixed_rate_13_weeks_before": rate_13w[1], "auction_real_rate_4w": vd(nth("auc_rate_real", 0)),
            "auction_fixed_term_years": vd(fix_term), "auction_fixed_term_a_year_before": value(fix_1y),
            "auction_floating_share_4w": vd(nth("auc_float", 0)), "auction_lines_fully_sold_4w": vd(nth("auc_full", 0)), "extraordinary_auctions_13w_brl_bn": extra_13w}


PORTS = ("hormuz", "suez", "bab", "panama", "taiwan")


def geo(out):
    by, _ = load(out, "geo_series.json")
    at, last, nth = tools(by)
    g, week = last("gpr_30"), [v for d, v in by["gpr_30_long"]]
    rank = int(sum(1 for v in week if v <= g[1]) / len(week) * 100 + 0.5)
    risk = "high" if rank >= 80 else "above" if rank >= 50 else "ordinary"
    brent, be, gold, usd, sc, de = last("brent"), last("be5"), last("gold"), last("usd"), last("gscpi"), nth("defence", 0)
    brent_1y = at("brent", year(brent[0], -1)) or by["brent"][0]
    energy = "higher" if brent[1] > brent_1y[1] * 1.2 else "lower" if brent[1] < brent_1y[1] * 0.8 else "flat"
    ships, low = {}, []
    for port in PORTS:  # all five have to be there: a missing passage would read as an open one
        now, usual = last(port + "_7"), last(port + "_norm")[1]
        ships[port] = [now[1], usual, int(now[1] / usual * 100 + 0.5) if usual else None, now[0]]
        if usual and now[1] < usual * 0.75:
            low.append(port)
    shipping = "disrupted" if low else "flowing"
    be_3m, gold_3m, usd_3m = at("be5", days(be[0], 91)), at("gold", days(gold[0], 91)), at("usd", days(usd[0], 91))
    chains = "pressed" if sc[1] >= 0.5 else "normal"
    priced = "rising" if be[1] > be_3m[1] + 0.10 else "falling" if be[1] < be_3m[1] - 0.10 else "steady"
    havens = "bid" if gold[1] > gold_3m[1] and usd[1] > usd_3m[1] else "apart"
    first = [energy == "higher", shipping == "disrupted"].count(True)
    second = [chains == "pressed", priced == "rising", havens == "bid"].count(True)
    tpu, tariff = nth("tpu_m", 0), nth("tariff", 0)
    tpu_5y = [v for d, v in by["tpu_m"] if d >= year(tpu[0], -5)] if tpu else []
    return {"read": "contained" if first == 0 else "spreading" if second >= 2 else "transmitting", "first_order_active": first, "second_order_active": second,
            "risk": risk, "risk_30d": [g[1], g[0]], "risk_rank_in_5_years": rank, "risk_7d": vd(nth("gpr_7", 0)),
            "threats_30d": vd(nth("gpr_thr30", 0)), "acts_30d": vd(nth("gpr_act30", 0)), "risk_monthly": vd(nth("gpr_m", 0)),
            "policy_uncertainty_30d": vd(nth("epu_30", 0)), "trade_policy_uncertainty": vd(tpu),
            "trade_policy_uncertainty_rank_in_5_years": int(sum(1 for v in tpu_5y if v <= tpu[1]) / len(tpu_5y) * 100 + 0.5) if tpu_5y else None,
            "energy": energy, "brent": [brent[1], brent[0]], "brent_change_1y": pct(brent[1], brent_1y[1]),
            "brent_change_1m": pct(brent[1], (at("brent", days(brent[0], 30)) or brent)[1]),
            "dutch_gas": vd(nth("ttf", 0)), "wheat": vd(nth("wheat", 0)),
            "shipping": shipping, "ships_7d_avg_vs_usual": ships, "below_three_quarters_of_usual": low,
            "tankers_hormuz_7d": vd(nth("hormuz_tk7", 0)), "cape_of_good_hope_7d": vd(nth("cape_7", 0)),
            "supply_chains": chains, "supply_chain_pressure": [sc[1], sc[0]], "three_months_before": value(nth("gscpi", 3)),
            "inflation_priced": priced, "breakeven_5y": [be[1], be[0]], "breakeven_3_months_before": be_3m[1],
            "havens": havens, "gold": [gold[1], gold[0]], "gold_change_3m": pct(gold[1], gold_3m[1]), "dollar_change_3m": pct(usd[1], usd_3m[1]),
            "defence_vs_market": vd(de), "defence_3_months_before": value(at("defence", days(de[0], 91))) if de else None,
            "us_tariff_rate": vd(tariff), "us_tariff_rate_a_year_before": value(nth("tariff", 4))}


def diffusion(out):
    by, extra = load(out, "diff_series.json")
    at, last, nth = tools(by)
    pay, work, capex, cy, back, gap, prod = last("paying"), last("workers"), last("capex"), last("capex_yoy"), last("back"), last("gap"), last("prod_yoy")
    back_1y, cy_1y = at("back", days(back[0], 350)), at("capex_yoy", days(cy[0], 350))
    tok = last("tokens")
    tok_1y = at("tokens", days(tok[0], 350))
    usual = sorted(v for d, v in by["prod_yoy"] if d > year(prod[0], -10))
    middle = usual[len(usual) // 2]
    money_back = back[1] > back_1y[1]
    payoff = "above" if prod[1] > middle + 0.5 else "below" if prod[1] < middle - 0.5 else "usual"  # half a point either way is its usual pace
    edge = extra["si_edge"][-1] if "si_edge" in extra else {}
    groups = {r["group"]: [r["value"], r["active"], r["inputs"]] for r in extra.get("si_group", [])}
    return {"read": "both" if money_back and payoff == "above" else "revenue" if money_back else "productivity" if payoff == "above" else "neither",
            "paid_adoption": "rising" if pay[1] > nth("paying", 3)[1] else "stalling", "use_at_work": "rising" if work[1] > nth("workers", 4)[1] else "falling",
            "money_in": "accelerating" if cy[1] > cy_1y[1] else "slowing", "money_back": "rising" if money_back else "falling",
            "productivity": payoff,
            "tokens_trillion_month": vd(tok), "tokens_times_a_year_before": round(tok[1] / tok_1y[1], 1) if tok_1y else None,
            "coding_agent_downloads_million_day": vd(nth("agents", 0)), "businesses_paying_pct": [pay[1], pay[0]], "three_months_before": nth("paying", 3)[1],
            "a_year_before": nth("paying", 12)[1], "workers_using_pct": [work[1], work[0]], "workers_survey_before": nth("workers", 1)[1], "workers_a_year_before": nth("workers", 4)[1],
            "capex_quarter_usd_bn": [capex[1], capex[0]], "capex_change_1y_pct": cy[1], "capex_change_1y_a_year_before": cy_1y[1],
            "nvidia_data_centre_quarter_usd_bn": vd(nth("nvda", 0)), "nvidia_change_1y_pct": value(nth("nvda_yoy", 0)),
            "labs_revenue_run_rate_usd_bn": vd(nth("labs", 0)), "revenue_per_capex_dollar_cents": [back[1], back[0]], "cents_a_year_before": back_1y[1],
            "gap_usd_bn": gap[1], "gap_a_year_before": value(at("gap", days(gap[0], 350))),
            "productivity_change_1y_pct": [prod[1], prod[0]], "productivity_usual_10y": round(middle, 1),
            "software_postings_index": vd(nth("soft_jobs", 0)), "software_postings_a_year_before": value(nth("soft_jobs", 12)),
            "composite": {"level": vd(nth("si", 0)), "change_1y_pct": value(nth("si_yoy", 0)), "inputs_in_newest_month": edge.get("now"), "inputs_month_before": edge.get("before"),
                          "inputs_in_all": edge.get("of"), "pace_change_all_inputs": edge.get("all"), "pace_change_like_for_like": edge.get("value"),
                          "share_of_growth_by_group_pct": groups}}


THEMES = {"fiscal": fiscal, "geo": geo, "diffusion": diffusion}

if __name__ == "__main__":
    out, digest, problems = sys.argv[1] if len(sys.argv) > 1 else ".", {}, []
    for name in sys.argv[2:]:
        try:
            digest[name] = THEMES[name](out)
        except Exception as e:
            problems.append(f"{name}: {type(e).__name__}: {e}")
    print(json.dumps({"ok": bool(digest) and not problems, "problems": problems, "digest": digest}))
