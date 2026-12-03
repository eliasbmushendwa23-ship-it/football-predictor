import sys
from datetime import datetime
import football_data as fd
from app import predict


def run_walk_forward(comp="PL", warmup=40):
    print(f"Fetching historical matches for {fd.LEAGUES.get(comp, comp)}...")
    res = fd._get(f"{fd.BASE_URL}/competitions/{comp}/matches?status=FINISHED")
    matches = [
        m for m in res.get("matches", [])
        if m["score"]["fullTime"]["home"] is not None and m["score"]["fullTime"]["away"] is not None
    ]
    matches.sort(key=lambda m: m["utcDate"])

    if len(matches) <= warmup:
        print(f"Not enough finished matches ({len(matches)}) to run walk-forward test.")
        return

    total, outcome_hits, exact_hits, ou25_hits = 0, 0, 0, 0

    for i in range(warmup, len(matches)):
        past_matches = matches[:i]
        target = matches[i]
        target_dt = datetime.fromisoformat(target["utcDate"].replace("Z", "+00:00"))

        model_data = fd.compute_ratings_from_matches(past_matches, comp=comp, now=target_dt)
        if not model_data:
            continue

        home = target["homeTeam"].get("shortName") or target["homeTeam"]["name"]
        away = target["awayTeam"].get("shortName") or target["awayTeam"]["name"]
        if home not in model_data["teams"] or away not in model_data["teams"]:
            continue

        pred = predict(model_data, home, away)
        hg = target["score"]["fullTime"]["home"]
        ag = target["score"]["fullTime"]["away"]

        actual_outcome = "HOME" if hg > ag else ("AWAY" if ag > hg else "DRAW")
        hw, dr, aw = pred["home_win_pct"], pred["draw_pct"], pred["away_win_pct"]
        pred_outcome = "HOME" if hw >= dr and hw >= aw else ("AWAY" if aw >= hw and aw >= dr else "DRAW")

        total += 1
        if pred_outcome == actual_outcome:
            outcome_hits += 1
        if pred["most_likely_score"] == f"{hg}-{ag}":
            exact_hits += 1
        if (pred["over_25_pct"] > 50.0) == ((hg + ag) > 2):
            ou25_hits += 1

    print(f"\n=== Walk-Forward Backtest Results ({comp}) ===")
    print(f"Matches Tested : {total}")
    print(f"1X2 Outcome Hit: {outcome_hits}/{total} ({round(outcome_hits / total * 100, 1)}%)")
    print(f"Exact Score Hit: {exact_hits}/{total} ({round(exact_hits / total * 100, 1)}%)")
    print(f"Over/Under 2.5 : {ou25_hits}/{total} ({round(ou25_hits / total * 100, 1)}%)")


if __name__ == "__main__":
    league = sys.argv[1].upper() if len(sys.argv) > 1 else "SA"
    run_walk_forward(league)
