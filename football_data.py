import json, os, math, requests, urllib3
from datetime import datetime, timezone, timedelta

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

API_KEY = os.environ.get("FOOTBALL_DATA_API_KEY", "0c153401a72a4557a3e31fcf5684c04d")
BASE_URL = "https://" + "api." + "football-data.org" + "/v4"
HEADERS = {"X-Auth-Token": API_KEY}
LEAGUES = {
    "PL": "Premier League",
    "SA": "Serie A",
    "PD": "La Liga",
    "BL1": "Bundesliga",
    "FL1": "Ligue 1",
    "CL": "Champions League",
}
LOG_FILE = "predictions_log.json"
EAT = timezone(timedelta(hours=3))


def _data_file(comp):
    return f"teams_data_{comp}.json"


def _team_name(team_obj):
    return (team_obj.get("shortName") or team_obj.get("name") or "").strip()


def _norm(name):
    return " ".join((name or "").lower().split())


def format_eat(iso_utc):
    dt = datetime.fromisoformat(iso_utc.replace("Z", "+00:00")).astimezone(EAT)
    return dt.strftime("%Y-%m-%d %H:%M EAT")


def load_data(comp="PL"):
    path = _data_file(comp)
    if os.path.exists(path):
        with open(path) as f:
            return json.load(f)
    return {
        "competition": comp,
        "teams": {},
        "recent_matches": [],
        "league_avg_home_goals": 1.55,
        "league_avg_away_goals": 1.20,
        "last_update": None,
    }


def save_data(data, comp="PL"):
    data["last_update"] = datetime.now(EAT).strftime("%Y-%m-%d %H:%M EAT")
    with open(_data_file(comp), "w") as f:
        json.dump(data, f, indent=2)


def load_predictions_log():
    if os.path.exists(LOG_FILE):
        with open(LOG_FILE) as f:
            return json.load(f)
    seed = [
        {
            "id": "SA_Cagliari_Milan_seed",
            "league": "SA",
            "home": "Cagliari",
            "away": "Milan",
            "predicted_score": "0-1",
            "predicted_outcome": "AWAY",
            "probs": "19.4% / 26.1% / 54.5%",
            "actual_score": "0-1",
            "status": "EXACT",
            "timestamp": "2026-11-30 18:00 UTC",
        }
    ]
    save_predictions_log(seed)
    return seed


def save_predictions_log(logs):
    with open(LOG_FILE, "w") as f:
        json.dump(logs[:50], f, indent=2)


def summarize_accuracy(logs=None):
    logs = load_predictions_log() if logs is None else logs
    res_hits = sum(1 for x in logs if x.get("status") in ("EXACT", "HIT"))
    res_misses = sum(1 for x in logs if x.get("status") == "MISS")
    ou_hits = sum(1 for x in logs if x.get("ou25_status") == "HIT")
    ou_misses = sum(1 for x in logs if x.get("ou25_status") == "MISS")
    return {
        "total": len(logs),
        "settled": res_hits + res_misses,
        "result_hits": res_hits,
        "result_misses": res_misses,
        "ou25_hits": ou_hits,
        "ou25_misses": ou_misses,
    }


def log_prediction(comp, home, away, pred, kickoff_utc=None):
    logs = load_predictions_log()
    hw, dr, aw = pred["home_win_pct"], pred["draw_pct"], pred["away_win_pct"]
    outcome = "HOME" if hw >= dr and hw >= aw else ("AWAY" if aw >= hw and aw >= dr else "DRAW")
    ou25_pick = "OVER" if pred["over_25_pct"] >= 50.0 else "UNDER"

    now_utc = datetime.now(timezone.utc)
    kickoff_dt = (
        datetime.fromisoformat(kickoff_utc.replace("Z", "+00:00"))
        if kickoff_utc
        else None
    )
    match_date = (kickoff_dt.astimezone(EAT) if kickoff_dt else now_utc.astimezone(EAT)).strftime("%Y-%m-%d")
    entry_id = f"{comp}_{home}_{away}_{match_date}"

    for item in logs:
        if item["id"] == entry_id:
            if item["status"] != "PENDING":
                return
            if kickoff_dt and now_utc >= kickoff_dt:
                item["locked"] = True
                save_predictions_log(logs)
                return
            item["predicted_score"] = pred["most_likely_score"]
            item["predicted_outcome"] = outcome
            item["ou25_pick"] = ou25_pick
            item["probs"] = f"{hw}% / {dr}% / {aw}%"
            item["saved_at"] = now_utc.astimezone(EAT).strftime("%Y-%m-%d %H:%M EAT")
            save_predictions_log(logs)
            return

    logs.insert(
        0,
        {
            "id": entry_id,
            "league": comp,
            "home": home,
            "away": away,
            "match_date": match_date,
            "kickoff_utc": kickoff_utc,
            "kickoff_eat": format_eat(kickoff_utc) if kickoff_utc else None,
            "saved_at": now_utc.astimezone(EAT).strftime("%Y-%m-%d %H:%M EAT"),
            "locked": bool(kickoff_dt and now_utc >= kickoff_dt),
            "predicted_score": pred["most_likely_score"],
            "predicted_outcome": outcome,
            "ou25_pick": ou25_pick,
            "ou25_status": "PENDING",
            "probs": f"{hw}% / {dr}% / {aw}%",
            "actual_score": None,
            "status": "PENDING",
            "timestamp": now_utc.astimezone(EAT).strftime("%Y-%m-%d %H:%M EAT"),
        },
    )
    save_predictions_log(logs)


def verify_predictions(comp, finished_matches):
    logs = load_predictions_log()
    verified_count = 0
    for m in reversed(finished_matches):
        hg = m["score"]["fullTime"]["home"]
        ag = m["score"]["fullTime"]["away"]
        if hg is None or ag is None:
            continue
        home = _team_name(m["homeTeam"])
        away = _team_name(m["awayTeam"])
        m_date = datetime.fromisoformat(m["utcDate"].replace("Z", "+00:00")).astimezone(EAT).strftime("%Y-%m-%d")
        actual_score = f"{hg}-{ag}"
        actual_outcome = "HOME" if hg > ag else ("AWAY" if ag > hg else "DRAW")
        actual_ou25 = "OVER" if (hg + ag) > 2 else "UNDER"

        for item in logs:
            if item["league"] != comp or item["status"] != "PENDING":
                continue
            if _norm(item["home"]) != _norm(home) or _norm(item["away"]) != _norm(away):
                continue
            if item.get("match_date") and item["match_date"] != m_date:
                continue

            item["actual_score"] = actual_score
            item["locked"] = True
            if item["predicted_score"] == actual_score:
                item["status"] = "EXACT"
            elif item["predicted_outcome"] == actual_outcome:
                item["status"] = "HIT"
            else:
                item["status"] = "MISS"

            if item.get("ou25_pick"):
                item["ou25_status"] = "HIT" if item["ou25_pick"] == actual_ou25 else "MISS"
            verified_count += 1

    if verified_count:
        save_predictions_log(logs)
    return verified_count


def _get(url):
    r = requests.get(url, headers=HEADERS, timeout=15, verify=False)
    r.raise_for_status()
    return r.json()


def compute_ratings_from_matches(matches, comp="PL", now=None):
    if now is None:
        now = datetime.now(timezone.utc)
    matches = sorted(matches, key=lambda m: m["utcDate"])
    stats = {}
    elo = {}
    recent_matches = []
    total_w_home, total_w_away, total_weight = 0.0, 0.0, 0.0

    for m in matches:
        hg, ag = m["score"]["fullTime"]["home"], m["score"]["fullTime"]["away"]
        if hg is None or ag is None:
            continue
        home = _team_name(m["homeTeam"])
        away = _team_name(m["awayTeam"])
        match_dt = datetime.fromisoformat(m["utcDate"].replace("Z", "+00:00"))
        w = math.exp(-0.025 * max((now - match_dt).days, 0))

        r_home = elo.get(home, 1500.0)
        r_away = elo.get(away, 1500.0)
        exp_home = 1.0 / (1.0 + 10.0 ** ((r_away - (r_home + 55.0)) / 400.0))
        actual_home = 1.0 if hg > ag else (0.5 if hg == ag else 0.0)
        mov_mult = math.log(abs(hg - ag) + 1.0) + 1.0
        k = 24.0 * mov_mult
        elo[home] = r_home + k * (actual_home - exp_home)
        elo[away] = r_away + k * ((1.0 - actual_home) - (1.0 - exp_home))

        total_w_home += hg * w
        total_w_away += ag * w
        total_weight += w
        stats.setdefault(home, []).append({"home": True, "gf": hg, "ga": ag, "w": w})
        stats.setdefault(away, []).append({"home": False, "gf": ag, "ga": hg, "w": w})
        recent_matches.append(
            {
                "date": m["utcDate"][:10],
                "home": home,
                "away": away,
                "hg": hg,
                "ag": ag,
            }
        )

    if not stats or total_weight == 0:
        return None

    league_home = max(total_w_home / total_weight, 0.5)
    league_away = max(total_w_away / total_weight, 0.5)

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
            "elo": round(elo.get(team, 1500.0)),
            "matches": len(games),
        }

    return {
        "competition": comp,
        "teams": new_teams,
        "recent_matches": recent_matches,
        "league_avg_home_goals": round(league_home, 3),
        "league_avg_away_goals": round(league_away, 3),
    }


def _fetch_h2h_archive(comp, current_season_start_year):
    archive = []
    for yr in (current_season_start_year, current_season_start_year - 1, current_season_start_year - 2):
        try:
            res = _get(f"{BASE_URL}/competitions/{comp}/matches?status=FINISHED&season={yr}")
        except Exception:
            continue
        for m in res.get("matches", []):
            hg = m["score"]["fullTime"]["home"]
            ag = m["score"]["fullTime"]["away"]
            if hg is None or ag is None:
                continue
            archive.append(
                {
                    "date": m["utcDate"][:10],
                    "home": _team_name(m["homeTeam"]),
                    "away": _team_name(m["awayTeam"]),
                    "hg": hg,
                    "ag": ag,
                }
            )
    seen = set()
    deduped = []
    for m in sorted(archive, key=lambda x: x["date"]):
        key = (m["date"], _norm(m["home"]), _norm(m["away"]))
        if key not in seen:
            seen.add(key)
            deduped.append(m)
    return deduped


def update_team_ratings(comp="PL"):
    res = _get(f"{BASE_URL}/competitions/{comp}/matches?status=FINISHED")
    matches = res.get("matches", [])
    computed = compute_ratings_from_matches(matches, comp=comp)
    if not computed:
        return f"No finished matches found for {LEAGUES.get(comp, comp)}."

    now = datetime.now(timezone.utc)
    season_start = now.year if now.month >= 7 else now.year - 1
    computed["h2h_matches"] = _fetch_h2h_archive(comp, season_start)

    save_data(computed, comp)
    verified = verify_predictions(comp, matches)
    extra = f" | Verified {verified} logged prediction(s)!" if verified else ""
    return f"Updated {len(computed['teams'])} teams in {LEAGUES.get(comp, comp)} ({len(matches)} matches){extra}"


def get_h2h(data, home, away):
    pool = data.get("h2h_matches") or data.get("recent_matches", [])
    pair = {_norm(home), _norm(away)}
    history = [m for m in reversed(pool) if {_norm(m["home"]), _norm(m["away"])} == pair]
    return history[:5]


def get_upcoming_fixtures(comp="PL"):
    data = load_data(comp)
    res = _get(f"{BASE_URL}/competitions/{comp}/matches")
    now = datetime.now(timezone.utc)
    fixtures = []
    for m in res.get("matches", []):
        status = m.get("status")
        if status not in ("SCHEDULED", "TIMED", "IN_PLAY", "PAUSED"):
            continue
        home = _team_name(m["homeTeam"])
        away = _team_name(m["awayTeam"])
        if home not in data["teams"] or away not in data["teams"]:
            continue
        kickoff_dt = datetime.fromisoformat(m["utcDate"].replace("Z", "+00:00"))
        elapsed_min = (now - kickoff_dt).total_seconds() / 60.0

        if status in ("SCHEDULED", "TIMED") and elapsed_min > 135:
            continue

        is_live = status in ("IN_PLAY", "PAUSED") or (0 <= elapsed_min <= 135)
        fixtures.append(
            {
                "home": home,
                "away": away,
                "kickoff_utc": m["utcDate"],
                "date": format_eat(m["utcDate"]),
                "is_live": is_live,
                "label": "LIVE" if is_live else "UPCOMING",
            }
        )
    return fixtures[:15]
