import csv
import io
import math
import time
import requests
import urllib3

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

LEAGUE_CSV_MAP = {
    "PL": ["2627/E0.csv", "2526/E0.csv", "2425/E0.csv"],
    "PD": ["2627/SP1.csv", "2526/SP1.csv", "2425/SP1.csv"],
    "BL1": ["2627/D1.csv", "2526/D1.csv", "2425/D1.csv"],
    "SA": ["2627/I1.csv", "2526/I1.csv", "2425/I1.csv"],
    "FL1": ["2627/F1.csv", "2526/F1.csv", "2425/F1.csv"],
}
CSV_HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36"}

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
    "hull city": "hull", "sunderland": "sunderland", "burnley": "burnley", "sheffield united": "sheffield united", "luton town": "luton",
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
CACHE_TTL = 3600 * 6  # 6 hours


def normalize_name(name: str) -> str:
    clean = (name or "").lower()
    for suffix in (" fc", " cf", " afc", " bc", " ssc", " ac", " as", " ss", " us", " rc", " ud", " cd", " sd", " rcd"):
        if clean.endswith(suffix):
            clean = clean[: -len(suffix)]
    clean = " ".join(clean.strip().split())
    return TEAM_ALIASES.get(clean, clean)


def _to_float(val):
    try:
        return float(val) if val is not None and str(val).strip() != "" else None
    except ValueError:
        return None


def fetch_league_rows(comp_code: str) -> list:
    if comp_code not in LEAGUE_CSV_MAP:
        return []

    now = time.time()
    if comp_code in _CSV_CACHE and (now - _CSV_CACHE[comp_code]["ts"] < CACHE_TTL):
        return _CSV_CACHE[comp_code]["rows"]

    batches = []
    for path in LEAGUE_CSV_MAP[comp_code]:
        url = f"https://football-data.co.uk{path}"
        try:
            resp = requests.get(url, headers=CSV_HEADERS, timeout=10, verify=False)
            if resp.status_code == 200 and "HomeTeam" in resp.text:
                reader = csv.DictReader(io.StringIO(resp.text.lstrip("\ufeff")))
                rows = []
                for r in reader:
                    vals = [_to_float(r.get(k)) for k in ("HC", "AC", "HY", "AY", "HR", "AR", "HST", "AST")]
                    if None in vals:
                        continue
                    rows.append({
                        "home_norm": normalize_name(r.get("HomeTeam", "")),
                        "away_norm": normalize_name(r.get("AwayTeam", "")),
                        "HC": vals[0], "AC": vals[1],
                        "HY": vals[2], "AY": vals[3],
                        "HR": vals[4], "AR": vals[5],
                        "HST": vals[6], "AST": vals[7],
                        "Referee": (r.get("Referee") or "").strip(),
                    })
                if rows:
                    batches.append(rows)
        except Exception:
            continue

    if not batches:
        return []

    combined = [r for b in reversed(batches) for r in b]
    _CSV_CACHE[comp_code] = {"ts": now, "rows": combined}
    return combined


def poisson_over(lam: float, line: float) -> float:
    target = math.floor(line)
    cdf = sum((lam ** k) * math.exp(-lam) / math.factorial(k) for k in range(target + 1))
    return round(max(0.0, min(1.0, 1.0 - cdf)) * 100, 1)


def get_team_rolling_stats(rows: list, team_norm: str, n: int = 10):
    matches = [r for r in rows if r["home_norm"] == team_norm or r["away_norm"] == team_norm][-n:]
    if len(matches) < 5:
        return None
    m = len(matches)
    c_f = [r["HC"] if r["home_norm"] == team_norm else r["AC"] for r in matches]
    c_a = [r["AC"] if r["home_norm"] == team_norm else r["HC"] for r in matches]
    y_f = [r["HY"] if r["home_norm"] == team_norm else r["AY"] for r in matches]
    y_a = [r["AY"] if r["home_norm"] == team_norm else r["HY"] for r in matches]
    r_f = [r["HR"] if r["home_norm"] == team_norm else r["AR"] for r in matches]
    r_a = [r["AR"] if r["home_norm"] == team_norm else r["HR"] for r in matches]
    s_f = [r["HST"] if r["home_norm"] == team_norm else r["AST"] for r in matches]
    s_a = [r["AST"] if r["home_norm"] == team_norm else r["HST"] for r in matches]
    return {
        "c_for": sum(c_f) / m, "c_ag": sum(c_a) / m,
        "y_for": sum(y_f) / m, "y_ag": sum(y_a) / m,
        "r_for": sum(r_f) / m, "r_ag": sum(r_a) / m,
        "sot_for": sum(s_f) / m, "sot_ag": sum(s_a) / m,
    }


def predict_extended_markets(comp_code: str, home_team: str, away_team: str, p_home: float, p_draw: float, p_away: float) -> dict:
    dc = {
        "1X": round(p_home + p_draw, 1),
        "X2": round(p_draw + p_away, 1),
        "12": round(p_home + p_away, 1),
    }

    rows = fetch_league_rows(comp_code)
    if not rows:
        return {"status": "Not enough data", "double_chance": dc}

    h = get_team_rolling_stats(rows, normalize_name(home_team), 10)
    a = get_team_rolling_stats(rows, normalize_name(away_team), 10)
    if not h or not a:
        return {"status": "Not enough data", "double_chance": dc}

    # 1. Corners
    ehc = (h["c_for"] + a["c_ag"]) / 2.0
    eac = (a["c_for"] + h["c_ag"]) / 2.0
    tc = ehc + eac

    ph_more, pa_more = 0.0, 0.0
    for hc in range(25):
        ph = (ehc ** hc) * math.exp(-ehc) / math.factorial(hc)
        for ac in range(25):
            pa = (eac ** ac) * math.exp(-eac) / math.factorial(ac)
            if hc > ac:
                ph_more += ph * pa
            elif ac > hc:
                pa_more += ph * pa

    if ph_more > pa_more + 0.04:
        more_c = f"{home_team} ({round(ph_more * 100, 1)}%)"
    elif pa_more > ph_more + 0.04:
        more_c = f"{away_team} ({round(pa_more * 100, 1)}%)"
    else:
        more_c = f"Close / Tie ({round(ph_more * 100, 1)}% vs {round(pa_more * 100, 1)}%)"

    # 2. Yellow Cards (with light Referee league baseline regression)
    ty = ((h["y_for"] + a["y_ag"]) / 2.0) + ((a["y_for"] + h["y_ag"]) / 2.0)
    ref_rows = [r for r in rows if r["Referee"]]
    if ref_rows:
        ty = 0.90 * ty + 0.10 * (sum(r["HY"] + r["AY"] for r in ref_rows) / len(ref_rows))

    # 3. Red Card
    tr = ((h["r_for"] + a["r_ag"]) / 2.0) + ((a["r_for"] + h["r_ag"]) / 2.0)

    # 4. Shots on Target
    hsot = (h["sot_for"] + a["sot_ag"]) / 2.0
    asot = (a["sot_for"] + h["sot_ag"]) / 2.0

    return {
        "status": "ok",
        "corners": {
            "expected_total": round(tc, 1),
            "over_8_5": poisson_over(tc, 8.5),
            "over_9_5": poisson_over(tc, 9.5),
            "over_10_5": poisson_over(tc, 10.5),
            "more_corners": more_c,
        },
        "yellow_cards": {
            "expected_total": round(ty, 1),
            "over_3_5": poisson_over(ty, 3.5),
            "over_4_5": poisson_over(ty, 4.5),
        },
        "red_card": {
            "at_least_one": poisson_over(tr, 0.5),
        },
        "shots_on_target": {
            "home": round(hsot, 1),
            "away": round(asot, 1),
        },
        "double_chance": dc,
    }
