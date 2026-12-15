import math
from flask import Flask, request, jsonify, render_template
import football_data as fd
import stats_engine as se

app = Flask(__name__)

LEAGUE_RHO = {
    "SA": -0.14,   # Serie A
    "PD": -0.13,   # La Liga
    "FL1": -0.12,  # Ligue 1
    "PL": -0.11,   # Premier League
    "CL": -0.10,   # Champions League
    "BL1": -0.08,  # Bundesliga
}


def poisson(k, lam):
    return (lam ** k) * math.exp(-lam) / math.factorial(k)


def dixon_coles_tau(x, y, lam, mu, rho=-0.11):
    if x == 0 and y == 0:
        return 1.0 - (lam * mu * rho)
    elif x == 0 and y == 1:
        return 1.0 + (lam * rho)
    elif x == 1 and y == 0:
        return 1.0 + (mu * rho)
    elif x == 1 and y == 1:
        return 1.0 - rho
    return 1.0


def expected_goals(data, home, away, h2h_list=None):
    th, ta = data["teams"][home], data["teams"][away]
    hxg = th["attack_home"] * ta["defense_away"] * data["league_avg_home_goals"]
    axg = ta["attack_away"] * th["defense_home"] * data["league_avg_away_goals"]

    home_elo = th.get("elo", 1500)
    away_elo = ta.get("elo", 1500)
    elo_diff = home_elo - away_elo
    elo_factor = max(0.90, min(1.12, 1.0 + (elo_diff / 3500.0)))
    hxg *= elo_factor
    axg /= elo_factor

    if h2h_list:
        h_pts, a_pts = 0.0, 0.0
        for m in h2h_list:
            if m["hg"] == m["ag"]:
                h_pts += 0.5
                a_pts += 0.5
            elif (m["home"] == home and m["hg"] > m["ag"]) or (m["away"] == home and m["ag"] > m["hg"]):
                h_pts += 1.0
            else:
                a_pts += 1.0
        edge = (h_pts - a_pts) / max(len(h2h_list), 1)
        hxg *= (1.0 + 0.03 * edge)
        axg *= (1.0 - 0.03 * edge)

    return max(0.30, min(hxg, 3.10)), max(0.25, min(axg, 2.85))


def score_matrix(hxg, axg, rho=-0.11, max_goals=7):
    hp = [poisson(i, hxg) for i in range(max_goals + 1)]
    ap = [poisson(j, axg) for j in range(max_goals + 1)]
    raw = []
    total_prob = 0.0
    for i in range(max_goals + 1):
        row = []
        for j in range(max_goals + 1):
            p = max(hp[i] * ap[j] * dixon_coles_tau(i, j, hxg, axg, rho=rho), 0.0)
            row.append(p)
            total_prob += p
        raw.append(row)
    return [[cell / total_prob for cell in row] for row in raw]


def implied_edge(model_prob, decimal_odds):
    if not decimal_odds or decimal_odds <= 1.0:
        return None
    fair_prob = 1.0 / decimal_odds
    return round((model_prob - fair_prob) * 100, 1)


def _float(val):
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def predict(data, home, away, odds=None):
    odds = odds or {}
    comp = data.get("competition", "PL")
    rho = LEAGUE_RHO.get(comp, -0.11)
    h2h_list = fd.get_h2h(data, home, away)
    hxg, axg = expected_goals(data, home, away, h2h_list)
    matrix = score_matrix(hxg, axg, rho=rho)
    n = len(matrix)

    home_win = sum(matrix[i][j] for i in range(n) for j in range(n) if i > j)
    draw = sum(matrix[i][i] for i in range(n))
    away_win = sum(matrix[i][j] for i in range(n) for j in range(n) if i < j)

    over_15 = sum(matrix[i][j] for i in range(n) for j in range(n) if (i + j) > 1)
    over_25 = sum(matrix[i][j] for i in range(n) for j in range(n) if (i + j) > 2)
    under_35 = sum(matrix[i][j] for i in range(n) for j in range(n) if (i + j) <= 3)
    btts_yes = sum(matrix[i][j] for i in range(n) for j in range(n) if i > 0 and j > 0)

    ht_matrix = score_matrix(hxg * 0.45, axg * 0.45, rho=rho, max_goals=5)
    hn = len(ht_matrix)
    ht_home = sum(ht_matrix[i][j] for i in range(hn) for j in range(hn) if i > j)
    ht_draw = sum(ht_matrix[i][i] for i in range(hn))
    ht_away = sum(ht_matrix[i][j] for i in range(hn) for j in range(hn) if i < j)
    ht_o05 = sum(ht_matrix[i][j] for i in range(hn) for j in range(hn) if (i + j) > 0)
    ht_o15 = sum(ht_matrix[i][j] for i in range(hn) for j in range(hn) if (i + j) > 1)

    o25_pct = round(over_25 * 100, 1)
    u25_pct = round((1.0 - over_25) * 100, 1)
    lean_strength = abs(o25_pct - 50.0)
    if lean_strength >= 14.0:
        goal_lean = "🟢 High confidence (model lean)"
    elif lean_strength >= 7.5:
        goal_lean = "🟡 Moderate model lean"
    else:
        goal_lean = "🔴 Coin-flip / skip goals"

    main_25_pick = f"Over 2.5 ({o25_pct}%)" if o25_pct >= 50.0 else f"Under 2.5 ({u25_pct}%)"
    main_25_note = "Picked on the standard 2.5 line; safer lines like Over 1.5 always carry higher hit rates."

    th, ta = data["teams"][home], data["teams"][away]
    home_matches = th.get("matches", 0)
    away_matches = ta.get("matches", 0)
    min_matches = min(home_matches, away_matches)
    low_data_warning = (
        f"Low sample ({home_matches} vs {away_matches} matches) — ratings can swing."
        if min_matches < 8
        else None
    )

    edges = {
        "home": implied_edge(home_win, odds.get("home")), "draw": implied_edge(draw, odds.get("draw")), "away": implied_edge(away_win, odds.get("away")), "over_25": implied_edge(over_25, odds.get("over_25")),
        "under_25": implied_edge(1.0 - over_25, odds.get("under_25")),
        "btts_yes": implied_edge(btts_yes, odds.get("btts_yes")),
        "btts_no": implied_edge(1.0 - btts_yes, odds.get("btts_no")),
    }

    scores = [{"score": f"{i}-{j}", "prob": matrix[i][j]} for i in range(n) for j in range(n)]
    scores.sort(key=lambda s: s["prob"], reverse=True)
    top = [{"score": s["score"], "prob": round(s["prob"] * 100, 1)} for s in scores[:5]]

    hw_pct = round(home_win * 100, 1)
    dr_pct = round(draw * 100, 1)
    aw_pct = round(away_win * 100, 1)
    exp_h = sum(i * matrix[i][j] for i in range(n) for j in range(n))
    exp_a = sum(j * matrix[i][j] for i in range(n) for j in range(n))
    extended = se.predict_extended_markets(comp, home, away, hw_pct, dr_pct, aw_pct, exp_h, exp_a)

    return {
        "home": home,
        "away": away,
        "home_elo": th.get("elo", 1500),
        "away_elo": ta.get("elo", 1500),
        "home_matches": home_matches,
        "away_matches": away_matches,
        "low_data_warning": low_data_warning,
        "home_xg": round(hxg, 2),
        "away_xg": round(axg, 2),
        "home_win_pct": hw_pct,
        "draw_pct": dr_pct,
        "away_win_pct": aw_pct,
        "ht": {
            "home_win_pct": round(ht_home * 100, 1),
            "draw_pct": round(ht_draw * 100, 1),
            "away_win_pct": round(ht_away * 100, 1),
            "over_05_pct": round(ht_o05 * 100, 1),
            "over_15_pct": round(ht_o15 * 100, 1),
        },
        "over_15_pct": round(over_15 * 100, 1),
        "over_25_pct": o25_pct,
        "under_25_pct": u25_pct,
        "under_35_pct": round(under_35 * 100, 1),
        "btts_pct": round(btts_yes * 100, 1),
        "btts_no_pct": round((1.0 - btts_yes) * 100, 1),
        "best_goal_pick": main_25_pick,
        "main_25_note": main_25_note,
        "goal_conf": goal_lean,
        "edges": edges,
        "top_scores": top,
        "most_likely_score": top[0]["score"],
        "h2h": h2h_list,
        "extended": extended,
        "last_update": data.get("last_update") or "Never",
    }


@app.route("/")
def index():
    comp = request.args.get("league", "PL")
    if comp not in fd.LEAGUES:
        comp = "PL"
    data = fd.load_data(comp)
    logs = fd.load_predictions_log()
    summary = fd.summarize_accuracy(logs)
    return render_template(
        "index.html",
        leagues=fd.LEAGUES,
        selected_league=comp,
        teams=sorted(data["teams"].keys()),
        logs=logs,
        summary=summary,
    )


@app.route("/predict", methods=["POST"])
def api_predict():
    d = request.get_json() or {}
    comp = d.get("league", "PL")
    home, away = d.get("home"), d.get("away")
    if home == away:
        return jsonify({"error": "Pick two different teams."}), 400
    data = fd.load_data(comp)
    if home not in data["teams"] or away not in data["teams"]:
        return jsonify({"error": "Click 'Refresh & Verify' first to load teams for this league."}), 400
    odds = {
        "over_25": _float(d.get("odds_over_25")),
        "under_25": _float(d.get("odds_under_25")),
        "btts_yes": _float(d.get("odds_btts_yes")),
        "btts_no": _float(d.get("odds_btts_no")),
    }
    result = predict(data, home, away, odds=odds)
    fd.log_prediction(comp, home, away, result, kickoff_utc=d.get("kickoff_utc"))
    logs = fd.load_predictions_log()
    result["logs"] = logs
    result["summary"] = fd.summarize_accuracy(logs)
    return jsonify(result)


@app.route("/refresh", methods=["POST"])
def api_refresh():
    d = request.get_json() or {}
    comp = d.get("league", "PL")
    try:
        status = fd.update_team_ratings(comp)
        logs = fd.load_predictions_log()
        return jsonify({"status": status, "logs": logs, "summary": fd.summarize_accuracy(logs)})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/fixtures", methods=["GET"])
def api_fixtures():
    comp = request.args.get("league", "PL")
    try:
        return jsonify(fd.get_upcoming_fixtures(comp))
    except Exception as e:
        return jsonify({"error": str(e)}), 500


if __name__ == "__main__":
    app.run(debug=True)
