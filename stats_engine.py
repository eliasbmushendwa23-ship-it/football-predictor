import csv
import io
import math
import time
import requests
import urllib3

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

LEAGUE_CSV_MAP = {
    "PL": ["2627/E0.csv", "2526/E0.csv", "2425/E0.csv", "2526/E1.csv", "2425/E1.csv"],
    "PD": ["2627/SP1.csv", "2526/SP1.csv", "2425/SP1.csv", "2526/SP2.csv", "2425/SP2.csv"],
    "BL1": ["2627/D1.csv", "2526/D1.csv", "2425/D1.csv", "2526/D2.csv", "2425/D2.csv"],
    "SA": ["2627/I1.csv", "2526/I1.csv", "2425/I1.csv", "2526/I2.csv", "2425/I2.csv"],
    "FL1": ["2627/F1.csv", "2526/F1.csv", "2425/F1.csv", "2526/F2.csv", "2425/F2.csv"],
}

CSV_HEADERS = {"User-Agent": "Mozilla/5.0"}

TEAM_ALIASES = {
    "man united": "man united",
    "manchester united": "man united",
    "man city": "man city",
    "manchester city": "man city",
    "tottenham": "tottenham",
    "tottenham hotspur": "tottenham",
    "wolverhampton": "wolves",
    "wolves": "wolves",
    "newcastle": "newcastle",
    "newcastle united": "newcastle",
    "west ham": "west ham",
    "west ham united": "west ham",
    "brighton hove": "brighton",
    "brighton": "brighton",
    "nottingham": "nott'm forest",
    "nottingham forest": "nott'm forest",
    "leicester city": "leicester",
    "ipswich town": "ipswich",
    "leeds united": "leeds",
    "coventry city": "coventry",
    "hull city": "hull",
    "sunderland": "sunderland",
    "como 1907": "como",
    "venezia": "venezia",
    "atletico madrid": "ath madrid",
    "ath madrid": "ath madrid",
    "athletic club": "ath bilbao",
    "real betis": "betis",
    "real sociedad": "sociedad",
    "celta vigo": "celta",
    "rayo vallecano": "vallecano",
    "bayern munich": "bayern munich",
    "borussia dortmund": "dortmund",
    "bayer leverkusen": "leverkusen",
    "eintracht frankfurt": "ein frankfurt",
    "monchengladbach": "m'gladbach",
    "inter": "inter",
    "milan": "milan",
    "juventus": "juventus",
    "napoli": "napoli",
    "roma": "roma",
    "lazio": "lazio",
    "atalanta": "atalanta",
    "paris sg": "paris sg",
    "psg": "paris sg",
    "marseille": "marseille",
    "lyon": "lyon",
    "monaco": "monaco",
    "lille": "lille",
}

_CSV_CACHE = {}


def normalize_name(name):
    clean = (name or "").lower()
    for s in (" fc", " cf", " afc", " bc", " ssc", " ac", " as", " ss", " us", " rc", " ud", " cd", " sd", " rcd"):
        if clean.endswith(s):
            clean = clean[:-len(s)]
    clean = " ".join(clean.strip().split())
    return TEAM_ALIASES.get(clean, clean)


def _to_float(v):
    try:
        return float(v) if v is not None and str(v).strip() != "" else None
    except ValueError:
        return None


def fetch_league_rows(comp):
    if comp == "CL":
        out = []
        for c in ("PL", "PD", "BL1", "SA", "FL1"):
            out.extend(fetch_league_rows(c))
        return out
    if comp not in LEAGUE_CSV_MAP:
        return []
    now = time.time()
    if comp in _CSV_CACHE and now - _CSV_CACHE[comp]["ts"] < 21600:
        return _CSV_CACHE[comp]["rows"]
    batches = []
    base = "https://football-data.co.uk" + "/mmz" + "4281/"
    for p in LEAGUE_CSV_MAP[comp]:
        try:
            r = requests.get(base + p, headers=CSV_HEADERS, timeout=10, verify=False)
            if r.status_code == 200 and "HomeTeam" in r.text:
                rows = []
                for row in csv.DictReader(io.StringIO(r.text.lstrip("\ufeff"))):
                    vals = [_to_float(row.get(k)) for k in ("HC", "AC", "HY", "AY", "HR", "AR", "HST", "AST")]
                    if None not in vals:
                        rows.append({
                            "h": normalize_name(row.get("HomeTeam")),
                            "a": normalize_name(row.get("AwayTeam")),
                            "HC": vals[0], "AC": vals[1],
                            "HY": vals[2], "AY": vals[3],
                            "HR": vals[4], "AR": vals[5],
                            "HST": vals[6], "AST": vals[7],
                            "Ref": (row.get("Referee") or "").strip(),
                        })
                if rows:
                    batches.append(rows)
        except Exception:
            continue
    if not batches:
        return []
    comb = [x for b in reversed(batches) for x in b]
    _CSV_CACHE[comp] = {"ts": now, "rows": comb}
    return comb


def poisson_over(lam, line):
    t = math.floor(line)
    cdf = sum((lam ** k) * math.exp(-lam) / math.factorial(k) for k in range(t + 1))
    return round(max(0.0, min(1.0, 1.0 - cdf)) * 100, 1)


def get_stats(rows, team, cl=False):
    ms = [r for r in rows if r["h"] == team or r["a"] == team][-10:]
    if len(ms) < 5:
        if cl and rows:
            return {"cf": 4.8, "ca": 5.2, "yf": 2.1, "ya": 2.0, "rf": 0.08, "ra": 0.08, "sf": 4.1, "sa": 4.6}
        return None
    m = len(ms)
    return {
        "cf": sum(r["HC"] if r["h"] == team else r["AC"] for r in ms) / m,
        "ca": sum(r["AC"] if r["h"] == team else r["HC"] for r in ms) / m,
        "yf": sum(r["HY"] if r["h"] == team else r["AY"] for r in ms) / m,
        "ya": sum(r["AY"] if r["h"] == team else r["HY"] for r in ms) / m,
        "rf": sum(r["HR"] if r["h"] == team else r["AR"] for r in ms) / m,
        "ra": sum(r["AR"] if r["h"] == team else r["HR"] for r in ms) / m,
        "sf": sum(r["HST"] if r["h"] == team else r["AST"] for r in ms) / m,
        "sa": sum(r["AST"] if r["h"] == team else r["HST"] for r in ms) / m,
    }


def _half_goal_markets(lh, la):
    n = 8
    mat = [[(lh**i)*math.exp(-lh)/math.factorial(i) * (la**j)*math.exp(-la)/math.factorial(j) for j in range(n)] for i in range(n)]
    hw = sum(mat[i][j] for i in range(n) for j in range(n) if i > j)
    dr = sum(mat[i][j] for i in range(n) for j in range(n) if i == j)
    aw = sum(mat[i][j] for i in range(n) for j in range(n) if i < j)
    tot = hw + dr + aw or 1.0
    hw, dr, aw = hw/tot, dr/tot, aw/tot
    by = sum(mat[i][j] for i in range(1, n) for j in range(1, n)) / tot
    o05 = sum(mat[i][j] for i in range(n) for j in range(n) if i + j > 0) / tot
    o15 = sum(mat[i][j] for i in range(n) for j in range(n) if i + j > 1) / tot
    o25 = sum(mat[i][j] for i in range(n) for j in range(n) if i + j > 2) / tot
    return {
        "double_chance": {"1X": round((hw+dr)*100, 1), "X2": round((dr+aw)*100, 1), "12": round((hw+aw)*100, 1)},
        "btts_yes": round(by*100, 1), "btts_no": round((1-by)*100, 1),
        "over_0_5": round(o05*100, 1), "under_0_5": round((1-o05)*100, 1),
        "over_1_5": round(o15*100, 1), "under_1_5": round((1-o15)*100, 1),
        "over_2_5": round(o25*100, 1), "under_2_5": round((1-o25)*100, 1),
    }

def predict_extended_markets(comp, home, away, ph, pd, pa, h_xg=1.35, a_xg=1.15):
    dc = {"1X": round(ph + pd, 1), "X2": round(pd + pa, 1), "12": round(ph + pa, 1)}
    h1g = _half_goal_markets(max(0.05, (h_xg or 1.35) * 0.44), max(0.05, (a_xg or 1.15) * 0.44))
    h2g = _half_goal_markets(max(0.05, h_xg * 0.56), max(0.05, a_xg * 0.56))
    rows = fetch_league_rows(comp)
    h = get_stats(rows, normalize_name(home), comp == "CL") if rows else None
    a = get_stats(rows, normalize_name(away), comp == "CL") if rows else None
    if not h or not a:
        return {"status": "Not enough data", "double_chance": dc, "h1_goals": h1g, "h2_goals": h2g}
    ehc, eac = (h["cf"] + a["ca"]) / 2.0, (a["cf"] + h["ca"]) / 2.0
    tc = ehc + eac
    pmh = sum((ehc**i)*math.exp(-ehc)/math.factorial(i) * (eac**j)*math.exp(-eac)/math.factorial(j) for i in range(25) for j in range(25) if i > j)
    pma = sum((ehc**i)*math.exp(-ehc)/math.factorial(i) * (eac**j)*math.exp(-eac)/math.factorial(j) for i in range(25) for j in range(25) if j > i)
    mc = f"{home} ({round(pmh*100,1)}%)" if pmh > pma+0.04 else (f"{away} ({round(pma*100,1)}%)" if pma > pmh+0.04 else f"Close ({round(pmh*100,1)}% vs {round(pma*100,1)}%)")
    ty = ((h["yf"] + a["ya"]) / 2.0) + ((a["yf"] + h["ya"]) / 2.0)
    refs = [r for r in rows if r["Ref"]]
    if refs: ty = 0.9 * ty + 0.1 * (sum(r["HY"] + r["AY"] for r in refs) / len(refs))
    tr = ((h["rf"] + a["ra"]) / 2.0) + ((a["rf"] + h["ra"]) / 2.0)
    hsot, asot = (h["sf"] + a["sa"]) / 2.0, (a["sf"] + h["sa"]) / 2.0
    tsot = hsot + asot
    ou = lambda lam, ln: {"over": poisson_over(lam, ln), "under": round(100.0 - poisson_over(lam, ln), 1)}
    return {
        "status": "ok", "double_chance": dc, "h1_goals": h1g, "h2_goals": h2g,
        "corners": {"expected_total": round(tc,1), "expected_1h": round(tc*0.46,1), "expected_2h": round(tc*0.54,1), "more_corners": mc,
            "ft_8_5": ou(tc,8.5), "ft_9_5": ou(tc,9.5), "ft_10_5": ou(tc,10.5),
            "h1_3_5": ou(tc*0.46,3.5), "h1_4_5": ou(tc*0.46,4.5), "h1_5_5": ou(tc*0.46,5.5),
            "h2_4_5": ou(tc*0.54,4.5), "h2_5_5": ou(tc*0.54,5.5), "h2_6_5": ou(tc*0.54,6.5)},
        "yellow_cards": {"expected_total": round(ty,1), "expected_1h": round(ty*0.38,1), "expected_2h": round(ty*0.62,1),
            "ft_3_5": ou(ty,3.5), "ft_4_5": ou(ty,4.5), "h1_1_5": ou(ty*0.38,1.5), "h2_2_5": ou(ty*0.62,2.5)},
        "red_card": {"ft_0_5": ou(tr,0.5), "h1_0_5": ou(tr*0.32,0.5), "h2_0_5": ou(tr*0.68,0.5)},
        "shots_on_target": {"home_ft": round(hsot,1), "away_ft": round(asot,1), "home_1h": round(hsot*0.45,1), "away_1h": round(asot*0.45,1),
            "home_2h": round(hsot*0.55,1), "away_2h": round(asot*0.55,1), "total_ft": round(tsot,1), "total_1h": round(tsot*0.45,1), "total_2h": round(tsot*0.55,1),
            "ft_6_5": ou(tsot,6.5), "ft_7_5": ou(tsot,7.5), "ft_8_5": ou(tsot,8.5), "ft_9_5": ou(tsot,9.5),
            "h1_2_5": ou(tsot*0.45,2.5), "h1_3_5": ou(tsot*0.45,3.5), "h1_4_5": ou(tsot*0.45,4.5),
            "h2_3_5": ou(tsot*0.55,3.5), "h2_4_5": ou(tsot*0.55,4.5), "h2_5_5": ou(tsot*0.55,5.5)},
    }
