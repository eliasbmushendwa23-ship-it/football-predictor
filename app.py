import math
from flask import Flask, request, jsonify, render_template
import football_data as fd

app = Flask(__name__)

def poisson(k, lam):
    return (lam ** k) * math.exp(-lam) / math.factorial(k)

def dixon_coles_tau(x, y, lam, mu, rho=-0.12):
    if x == 0 and y == 0:
        return 1.0 - (lam * mu * rho)
    elif x == 0 and y == 1:
        return 1.0 + (lam * rho)
    elif x == 1 and y == 0:
        return 1.0 + (mu * rho)
    elif x == 1 and y == 1:
        return 1.0 - rho
    return 1.0

def expected_goals(data, home, away):
    th, ta = data["teams"][home], data["teams"][away]
    hxg = th["attack_home"] * ta["defense_away"] * data["league_avg_home_goals"]
    axg = ta["attack_away"] * th["defense_home"] * data["league_avg_away_goals"]
    return max(hxg, 0.25), max(axg, 0.25)

def score_matrix(hxg, axg, max_goals=7):
    hp = [poisson(i, hxg) for i in range(max_goals + 1)]
    ap = [poisson(j, axg) for j in range(max_goals + 1)]
    raw = []
    total_prob = 0.0
    for i in range(max_goals + 1):
        row = []
        for j in range(max_goals + 1):
            p = max(hp[i] * ap[j] * dixon_coles_tau(i, j, hxg, axg), 0.0)
            row.append(p)
            total_prob += p
        raw.append(row)
    return [[cell / total_prob for cell in row] for row in raw]

def predict(data, home, away):
    hxg, axg = expected_goals(data, home, away)
    matrix = score_matrix(hxg, axg)
    n = len(matrix)

    home_win = sum(matrix[i][j] for i in range(n) for j in range(n) if i > j)
    draw = sum(matrix[i][i] for i in range(n))
    away_win = sum(matrix[i][j] for i in range(n) for j in range(n) if i < j)
    over_25 = sum(matrix[i][j] for i in range(n) for j in range(n) if (i + j) > 2)
    btts_yes = sum(matrix[i][j] for i in range(n) for j in range(n) if i > 0 and j > 0)

    scores = [{"score": f"{i}-{j}", "prob": matrix[i][j]} for i in range(n) for j in range(n)]
    scores.sort(key=lambda s: s["prob"], reverse=True)
    top = [{"score": s["score"], "prob": round(s["prob"] * 100, 1)} for s in scores[:5]]

    return {
        "home": home, "away": away,
        "home_xg": round(hxg, 2), "away_xg": round(axg, 2),
        "home_win_pct": round(home_win * 100, 1),
        "draw_pct": round(draw * 100, 1),
        "away_win_pct": round(away_win * 100, 1),
        "over_25_pct": round(over_25 * 100, 1),
        "btts_pct": round(btts_yes * 100, 1),
        "top_scores": top,
        "most_likely_score": top[0]["score"],
        "last_update": data.get("last_update") or "Never",
    }

@app.route("/")
def index():
    comp = request.args.get("league", "PL")
    if comp not in fd.LEAGUES:
        comp = "PL"
    data = fd.load_data(comp)
    return render_template("index.html", leagues=fd.LEAGUES, selected_league=comp, teams=sorted(data["teams"].keys()))

@app.route("/predict", methods=["POST"])
def api_predict():
    d = request.get_json()
    comp = d.get("league", "PL")
    home, away = d.get("home"), d.get("away")
    if home == away:
        return jsonify({"error": "Pick two different teams."}), 400
    data = fd.load_data(comp)
    if home not in data["teams"] or away not in data["teams"]:
        return jsonify({"error": "Click 'Refresh Data' first to load teams for this league."}), 400
    return jsonify(predict(data, home, away))

@app.route("/refresh", methods=["POST"])
def api_refresh():
    d = request.get_json() or {}
    comp = d.get("league", "PL")
    try:
        return jsonify({"status": fd.update_team_ratings(comp)})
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
