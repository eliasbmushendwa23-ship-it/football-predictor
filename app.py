import math
from flask import Flask, request, jsonify, render_template
import football_data as fd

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

    # Damped opponent-adjusted Elo modifier
    home_elo = th.get("elo", 1500)
    away_elo = ta.get("elo", 1500)
    elo_diff = home_elo - away_elo
    elo_factor = max(0.90, min(1.12, 1.0 + (elo_diff / 3500.0)))
    hxg *= elo_factor
    axg /= elo_factor

    # Subtle Head-to-Head (H2H) edge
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

    # Cap extreme xG values to prevent unrealistic goal spikes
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


def predict(data, home, away):
    comp = data.get("competition", "PL")
    rho = LEAGUE_RHO.get(comp, -0.11)
    h2h_list = fd.get_h2h(data, home, away)
    hxg, axg = expected_goals(data, home, away, h2h_list)
    matrix = score_matrix(hxg, axg, rho=rho)
    n = len(matrix)

    home_win = sum(matrix[i][j] for i in range(n) for j in range(n) if i > j)
    draw = sum(matrix[i][i] for i in range(n))
    away_win = sum(matrix[i][j] for i in range(n) for j in range(n) if i < j)

    mat_o25 = sum(matrix[i][j] for i in range(n) for j in range(n) if (i + j) > 2)
    mat_btts = sum(matrix[i][j] for i in range(n) for j in range(n) if i > 0 and j > 0)
    over_15 = sum(matrix[i][j] for i in range(n) for j in range(n) if (i + j) > 1)
    under_35 = sum(matrix[i][j] for i in range(n) for j in range(n) if (i + j) <= 3)

    # Blend matrix goal probabilities with historical team rates if available
    th, ta = data["teams"][home], data["teams"][away]
    team_o25 = (th.get("hist_o25", mat_o25) + ta.get("hist_o25", mat_o25)) / 2.0
    team_btts = (th.get("hist_btts", mat_btts) + ta.get("hist_btts", mat_btts)) / 2.0
    over_25 = 0.80 * mat_o25 + 0.20 * team_o25
    btts_yes = 0.80 * mat_btts + 0.20 * team_btts

    o25_pct = round(over_25 * 100, 1)
    u25_pct = round((1.0 - over_25) * 100, 1)
    edge_strength = abs(o25_pct - 50.0)
    if edge_strength >= 14.0:
        goal_conf = "🟢 HIGH CONFIDENCE"
    elif edge_strength >= 7.5:
        goal_conf = "🟡 MODERATE EDGE"
    else:
        goal_conf = "🔴 COIN-FLIP / SKIP GOALS"

    best_goal_pick = f"Over 2.5 ({o25_pct}%)" if o25_pct >= 50 else f"Under 2.5 ({u25_pct}%)"

    scores = [{"score": f"{i}-{j}", "prob": matrix[i][j]} for i in range(n) for j in range(n)]
    scores.sort(key=lambda s: s["prob"], reverse=True)
    top = [{"score": s["score"], "prob": round(s["prob"] * 100, 1)} for s in scores[:5]]

    return {
        "home": home,
        "away": away,
        "home_elo": th.get("elo", 1500),
        "away_elo": ta.get("elo", 1500),
        "home_xg": round(hxg, 2),
        "away_xg": round(axg, 2),
        "home_win_pct": round(home_win * 100, 1),
        "draw_pct": round(draw * 100, 1),
        "away_win_pct": round(away_win * 100, 1),
        "over_15_pct": round(over_15 * 100, 1),
        "over_25_pct": o25_pct,
        "under_25_pct": u25_pct,
        "under_35_pct": round(under_35 * 100, 1),
        "btts_pct": round(btts_yes * 100, 1),
        "best_goal_pick": best_goal_pick,
        "goal_conf": goal_conf,
        "top_scores": top,
        "most_likely_score": top[0]["score"],
        "h2h": h2h_list,
        "last_update": data.get("last_update") or "Never",
    }


@app.route("/")
def index():
    comp = request.args.get("league", "PL")
    if comp not in fd.LEAGUES:
        comp = "PL"
    data = fd.load_data(comp)
    logs = fd.load_predictions_log()
    return render_template(
        "index.html",
        leagues=fd.LEAGUES,
        selected_league=comp,
        teams=sorted(data["teams"].keys()),
        logs=logs,
    )


@app.route("/predict", methods=["POST"])
def api_predict():
    d = request.get_json()
    comp = d.get("league", "PL")
    home, away = d.get("home"), d.get("away")
    if home == away:
        return jsonify({"error": "Pick two different teams."}), 400
    data = fd.load_data(comp)
    if home not in data["teams"] or away not in data["teams"]:
        return jsonify({"error": "Click 'Refresh & Verify' first to load teams for this league."}), 400
    result = predict(data, home, away)
    fd.log_prediction(comp, home, away, result)
    result["logs"] = fd.load_predictions_log()
    return jsonify(result)


@app.route("/refresh", methods=["POST"])
def api_refresh():
    d = request.get_json() or {}
    comp = d.get("league", "PL")
    try:
        status = fd.update_team_ratings(comp)
        return jsonify({"status": status, "logs": fd.load_predictions_log()})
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
