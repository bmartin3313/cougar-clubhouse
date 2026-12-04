"""Daily refresh for Cougar Clubhouse.

  python run_daily.py                 # normal daily run (skips outside Feb 1 - Jun 30)
  python run_daily.py --force         # run any day
  python run_daily.py --backfill      # also re-pull past seasons listed in config
  python run_daily.py --dry-run       # don't touch the database; write JSON to ./out

Steps:
  1. Cleary schedule -> every box score -> pitching lines (Cleary + the opponent's pitchers)
  2. Cleary roster -> player details
  3. Opponents' season stats pages -> full-season totals (percentile pool)
  4. Percentiles for every pitcher against each pool
"""
import argparse
import datetime as dt
import json
import sys
import traceback
from pathlib import Path
from zoneinfo import ZoneInfo

from db import Store
from parsers import parse_boxscore, parse_cumulative_pitching, parse_roster, parse_schedule_boxscores
from stats import build_percentiles
from util import clean_name, fetch, player_id, season_label, slug

ROOT = Path(__file__).resolve().parent.parent
CONFIG = json.loads((ROOT / "config" / "teams.json").read_text())
SETTINGS = CONFIG["settings"]
LOG = []


def log(msg):
    print(msg, flush=True)
    LOG.append(msg)


def in_window(today):
    start = dt.date.fromisoformat(f"{today.year}-{SETTINGS['refresh_window']['start']}")
    end = dt.date.fromisoformat(f"{today.year}-{SETTINGS['refresh_window']['end']}")
    return start <= today <= end


def current_season(today):
    return today.year if today.month <= 7 else today.year + 1


def team_id_for(name):
    if not name:
        return None
    aliases = CONFIG["aliases"]
    if name in aliases:
        return aliases[name]
    base = name.replace("at ", "").replace("vs. ", "").strip()
    return aliases.get(base) or slug(base)


def team_row(tid, name=None):
    if tid == "cleary":
        c = CONFIG["cleary"]
        return {"id": "cleary", "name": c["name"], "level": c["level"], "conference": c["conference"],
                "stats_site": c["stats_site"], "platform": c["platform"], "presto_slug": c["presto_slug"],
                "is_cleary": True}
    o = CONFIG["opponents"].get(tid, {})
    return {"id": tid, "name": o.get("name") or name or tid, "level": o.get("level") or "Unknown",
            "conference": o.get("conference"), "platform": o.get("platform"), "is_cleary": False}


# ------------------------------------------------------------------ 1. box scores
def crawl_cleary_season(store, season):
    label = season_label(season)
    sched_url = CONFIG["cleary"]["schedule_url"].format(label=label, season=season)
    log(f"[{season}] schedule: {sched_url}")
    try:
        links = parse_schedule_boxscores(fetch(sched_url), sched_url)
    except Exception as exc:
        log(f"  !! schedule failed: {exc}")
        return
    log(f"  {len(links)} box scores")
    teams, players, games, lines = {}, {}, [], []
    teams["cleary"] = team_row("cleary")
    for url in links:
        try:
            box = parse_boxscore(fetch(url), url)
        except Exception as exc:
            log(f"  !! {url}: {exc}")
            continue
        g = box["game"]
        away_id, home_id = team_id_for(g["away_name"]), team_id_for(g["home_name"])
        if "cleary" not in (away_id, home_id):
            log(f"  ?? could not find Cleary in {url} ({g['away_name']} at {g['home_name']})")
        for tid, nm in ((away_id, g["away_name"]), (home_id, g["home_name"])):
            if tid and tid not in teams:
                teams[tid] = team_row(tid, nm)
        games.append(dict(g, season=season, away_team_id=away_id, home_team_id=home_id))
        for block in box["pitching"]:
            tid = away_id if block["side"] == "away" else home_id
            opp = home_id if block["side"] == "away" else away_id
            for ln in block["lines"]:
                pid = player_id(tid, ln["name"])
                players.setdefault(pid, {"id": pid, "team_id": tid, "name": ln["name"],
                                         "person_id": f"{slug(ln['name'])}"})
                row = {k: ln.get(k) for k in ("appearance_order", "started", "decision", "outs", "h", "r",
                                              "er", "bb", "so", "hr", "wp", "hbp", "bf", "ab",
                                              "pitches", "strikes")}
                row.update(game_id=g["id"], player_id=pid, team_id=tid, opponent_id=opp,
                           season=season, game_date=g["game_date"], source="website")
                lines.append(row)
    store.upsert("teams", list(teams.values()), "id")
    store.upsert("players", list(players.values()), "id")
    store.upsert("games", games, "id")
    store.upsert("pitching_lines", lines, "game_id,player_id")
    log(f"  saved {len(games)} games, {len(lines)} pitching lines, {len(players)} pitchers")


# ------------------------------------------------------------------ 2. roster
def crawl_cleary_roster(store, season):
    url = CONFIG["cleary"]["roster_url"].format(label=season_label(season), season=season)
    try:
        roster = parse_roster(fetch(url))
    except Exception as exc:
        log(f"  !! roster failed: {exc}")
        return
    rows = []
    for p in roster:
        pid = player_id("cleary", p["name"])
        first, _, last = p["name"].partition(" ")
        rows.append({"id": pid, "team_id": "cleary", "name": p["name"], "first_name": first,
                     "last_name": last, "person_id": slug(p["name"]),
                     **{k: p.get(k) for k in ("number", "position", "class_year", "throws", "bats",
                                              "height", "weight", "hometown")}})
    store.upsert("players", rows, "id")
    log(f"  roster: {len(rows)} players")


# ------------------------------------------------------------------ 3. opponents' season totals
def crawl_external(store, season):
    for tid, o in CONFIG["opponents"].items():
        if not o.get("stats_url"):
            continue
        url = o["stats_url"].format(season=season, label=season_label(season))
        try:
            rows = parse_cumulative_pitching(fetch(url))
        except Exception as exc:
            log(f"  !! {tid} {season}: {exc}")
            continue
        store.upsert("teams", [team_row(tid)], "id")
        players, totals = [], []
        for r in rows:
            pid = player_id(tid, r["name"])
            players.append({"id": pid, "team_id": tid, "name": r["name"], "person_id": slug(r["name"])})
            totals.append({"player_id": pid, "team_id": tid, "season": season, "level": o["level"],
                           "source_url": url,
                           **{k: r.get(k) for k in ("app", "gs", "w", "l", "sv", "outs", "h", "r", "er",
                                                    "bb", "so", "hr", "hbp", "wp", "ab", "bf")}})
        store.upsert("players", players, "id")
        store.upsert("pitching_seasons_external", totals, "player_id,season")
        log(f"  {tid} {season}: {len(totals)} pitchers")


# ------------------------------------------------------------------ 4. percentiles
TOTAL_KEYS = ("outs", "h", "r", "er", "bb", "so", "hr", "hbp", "wp", "ab", "bf", "pitches", "strikes")


def season_totals(store):
    """Best available season totals per player: full-season page if we have it, else box scores."""
    totals = {}
    if store.dry_run:
        for ln in store.select("pitching_lines"):
            key = (ln["player_id"], ln["season"])
            t = totals.setdefault(key, {"player_id": ln["player_id"], "team_id": ln["team_id"],
                                        "season": ln["season"], "source": "box"})
            for k in TOTAL_KEYS:
                if ln.get(k) is not None:
                    t[k] = (t.get(k) or 0) + ln[k]
    else:
        for row in store.select("pitching_seasons"):
            totals[(row["player_id"], row["season"])] = dict(row, source="box")
    for row in store.select("pitching_seasons_external"):
        key = (row["player_id"], row["season"])
        if key in totals and totals[key]["team_id"] == "cleary":
            continue  # Cleary's own box scores are complete and include pitch counts
        totals[key] = dict(row, source="season")
    return totals


def compute_percentiles(store, seasons):
    teams = {t["id"]: t for t in store.select("teams")}
    playoff = {(p["season"], p["team_id"]) for p in store.select("playoff_teams") if p.get("team_id")}
    totals = season_totals(store)
    min_outs = SETTINGS["percentile_min_ip"] * 3
    page_outs = SETTINGS["player_page_min_ip"] * 3

    def level_of(t):
        return t.get("level") or teams.get(t["team_id"], {}).get("level")

    # only full seasons belong in a pool; an opponent's 'vs Cleary' box lines are partial
    full = [t for t in totals.values()
            if (t["source"] == "season" or t["team_id"] == "cleary") and (t.get("outs") or 0) >= min_outs]
    playoff_pool = [t for t in full if level_of(t) == "NAIA" and (t["season"], t["team_id"]) in playoff
                    and t["season"] in SETTINGS["playoff_pool_seasons"]]
    # opponents with only their 'vs Cleary' lines get no percentiles (too small a slice of their season)
    targets = [{"player_id": t["player_id"], "season": t["season"], "totals": t}
               for t in totals.values()
               if (t.get("outs") or 0) >= page_outs and t["season"] in seasons
               and (t["source"] == "season" or t["team_id"] == "cleary")]

    rows = []
    for season in seasons:
        season_targets = [p for p in targets if p["season"] == season]
        for level in ("NAIA", "JUCO", "NCAA D3", "NCAA D2", "NCAA D1"):
            pool = [t for t in full if t["season"] == season and level_of(t) == level]
            for r in build_percentiles(season_targets, pool):
                rows.append(dict(r, pool=level))
        for r in build_percentiles(season_targets, playoff_pool):
            rows.append(dict(r, pool="NAIA Playoff (2021+)"))
    store.upsert("percentiles", rows, "player_id,season,pool,stat")
    log(f"  percentiles: {len(rows)} rows")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--backfill", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--season", type=int)
    args = ap.parse_args()

    today = dt.datetime.now(ZoneInfo("America/Detroit")).date()
    if not (args.force or args.backfill or in_window(today)):
        print(f"{today}: outside the Feb 1 - Jun 30 window, nothing to do.")
        return 0

    store = Store(dry_run=args.dry_run)
    season = args.season or current_season(today)
    seasons = SETTINGS["seasons_to_backfill"] if args.backfill else [season]
    log(f"Cougar Clubhouse refresh {today} | seasons {seasons} | {'DRY RUN' if store.dry_run else 'live'}")

    failures = 0
    for s in seasons:
        for step in (crawl_cleary_season, crawl_cleary_roster, crawl_external):
            try:
                step(store, s)
            except Exception:
                failures += 1
                log(traceback.format_exc())
    try:
        compute_percentiles(store, seasons)
    except Exception:
        failures += 1
        log(traceback.format_exc())
    store.dump()
    Path("run_log.txt").write_text("\n".join(LOG))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
