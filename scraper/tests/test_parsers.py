import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from parsers import parse_boxscore, parse_cumulative_pitching  # noqa: E402
from stats import percentile, rates  # noqa: E402
from util import clean_name, ip_to_outs, outs_to_ip, season_label  # noqa: E402

FIX = HERE / "fixtures"


def test_helpers():
    assert ip_to_outs("5.2") == 17 and ip_to_outs("0.1") == 1 and ip_to_outs("-") == 0
    assert outs_to_ip(17) == "5.2"
    assert clean_name("Lieng, Ryan") == "Ryan Lieng"
    assert clean_name("Ryan Lieng (W, 1-0)") == "Ryan Lieng"
    assert season_label(2026) == "2025-26"


def test_boxscore():
    url = "https://www.clearycougars.com/sports/bsb/2025-26/boxscores/20260419_al30.xml"
    box = parse_boxscore((FIX / "boxscore_presto.html").read_text(), url)
    g = box["game"]
    assert g["id"] == "20260419_al30" and g["game_date"] == "2026-04-19"
    assert g["away_name"] == "Michigan-Dearborn" and g["home_name"] == "Cleary (MI)"
    assert g["away_score"] == 0 and g["home_score"] == 11 and g["innings"] == 7
    away, home = box["pitching"]
    assert away["side"] == "away" and home["side"] == "home"
    assert [l["name"] for l in away["lines"]] == ["Zander Greene", "Zack Lemke"]
    lieng = home["lines"][0]
    assert lieng["name"] == "Ryan Lieng" and lieng["decision"] == "W" and lieng["started"]
    assert lieng["outs"] == 15 and lieng["so"] == 5 and lieng["bf"] == 18
    assert lieng["pitches"] == 68 and lieng["strikes"] == 40
    assert away["lines"][0]["decision"] == "L"
    assert away["lines"][1]["hbp"] == 1
    assert len(home["lines"]) == 3  # totals row skipped


def test_sidearm():
    rows = parse_cumulative_pitching((FIX / "sidearm_stats.html").read_text())
    assert len(rows) == 2
    m = rows[0]
    assert m["name"] == "Micah George" and m["outs"] == 26 and m["app"] == 4 and m["gs"] == 0
    assert m["bf"] == 36 + 12 + 3 + 1 + 0
    assert rows[1]["w"] == 6 and rows[1]["l"] == 2


def test_rates_and_percentile():
    r = rates({"outs": 15, "er": 0, "h": 1, "bb": 2, "so": 5, "hr": 0, "bf": 18, "ab": 16,
               "pitches": 68, "strikes": 40})
    assert r["era"] == 0 and round(r["whip"], 2) == 0.6 and round(r["k_pct"], 3) == round(5 / 18, 3)
    assert percentile(1.0, [1.0, 2.0, 3.0, 4.0], higher_is_better=False) == 88
    assert percentile(4.0, [1.0, 2.0, 3.0, 4.0], higher_is_better=False) == 12
