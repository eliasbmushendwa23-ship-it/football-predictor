import json, os, math, requests, urllib3
from datetime import datetime, timezone
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

API_KEY = "0c153401a72a4557a3e31fcf5684c04d"
BASE_URL = "https://" + "api." + "football-data.org" + "/v4"
HEADERS = {"X-Auth-Token": API_KEY}
LEAGUES = {"PL": "Premier League", "SA": "Serie A", "PD": "La Liga", "BL1": "Bundesliga", "FL1": "Ligue 1", "CL": "Champions League"}

def _data_file(comp):
    return f"teams_data_{comp}.json"

def load_data(comp="PL"):
    path = _data_file(comp)
    if os.path.exists(path):
        with open(path) as f:
            return json.load(f)
    return {"competition": comp, "teams": {}, "league_avg_home_goals": 1.55, "league_avg_away_goals": 1.20, "last_update": None}

def save_data(data, comp="PL"):
    data["last_update"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    with open(_data_file(comp), "w") as f:
        json.dump(data, f, indent=2)

def _get(url):
    r = requests.get(url, headers=HEADERS, timeout=15, verify=False)
    r.raise_for_status()
    return r.json()

def update_team_ratings(comp="PL"):
    data = load_data(comp)
    res = _get(f"{BASE_URL}/competitions/{comp}/matches?status=FINISHED")
    matches = res.get("matches", [])
    matches.sort(key=lambda m: m["utcDate"])
    now = datetime.now(timezone.utc)
    stats = {}
    total_w_home, total_w_away, total_weight = 0.0, 0.0, 0.0
    for m in matches:
        hg, ag = m["score"]["fullTime"]["home"], m["score"]["fullTime"]["away"]
        if hg is None or ag is None:
            continue
        home = m["homeTeam"].get("shortName") or m["homeTeam"]["name"]
        away = m["awayTeam"].get("shortName") or m["awayTeam"]["name"]
        match_dt = datetime.fromisoformat(m["utcDate"].replace("Z", "+00:00"))
        w = math.exp(-0.025 * max((now - match_dt).days, 0))
        total_w_home += hg * w
        total_w_away += ag * w
        total_weight += w
        stats.setdefault(home, []).append({"home": True, "gf": hg, "ga": ag, "w": w})
        stats.setdefault(away, []).append({"home": False, "gf": ag, "ga": hg, "w": w})
    if not stats or total_weight == 0:
        return f"No finished matches found for {LEAGUES.get(comp, comp)}."
    league_home = max(total_w_home / total_weight, 0.5)
    league_away = max(total_w_away / total_weight, 0.5)
    data["league_avg_home_goals"] = round(league_home, 3)
    data["league_avg_away_goals"] = round(league_away, 3)
    def w_avg(games_list, key, fallback):
        if not games_list:
            return fallback
        w_sum = sum(g["w"] for g in games_list)
        return sum(g[key] * g["w"] for g in games_list) / w_sum if w_sum else fallback
    new_teams = {}
    for team, games in stats.items():
        home_g = [g for g in games if g["home"]]
        away_g = [g for g in games if not g["home"]]
        overall_gf = w_avg(games, "gf", (league_home + league_away) / 2)
        overall_ga = w_avg(games, "ga", (league_home + league_away) / 2)
        new_teams[team] = {
            "attack_home": round(w_avg(home_g, "gf", overall_gf) / league_home, 3),
            "defense_home": round(w_avg(home_g, "ga", overall_ga) / league_away, 3),
            "attack_away": round(w_avg(away_g, "gf", overall_gf) / league_away, 3),
            "defense_away": round(w_avg(away_g, "ga", overall_ga) / league_home, 3),
            "matches": len(games),
        }
    data["teams"] = new_teams
    save_data(data, comp)
    return f"Updated {len(new_teams)} teams in {LEAGUES.get(comp, comp)} ({len(matches)} matches analyzed)."

def get_upcoming_fixtures(comp="PL"):
    data = load_data(comp)
    res = _get(f"{BASE_URL}/competitions/{comp}/matches")
    fixtures = []
    for m in res.get("matches", []):
        if m.get("status") not in ("SCHEDULED", "TIMED"):
            continue
        home = m["homeTeam"].get("shortName") or m["homeTeam"]["name"]
        away = m["awayTeam"].get("shortName") or m["awayTeam"]["name"]
        if home in data["teams"] and away in data["teams"]:
            fixtures.append({"home": home, "away": away, "date": m["utcDate"][:16].replace("T", " ") + " UTC"})
    return fixtures[:15]
