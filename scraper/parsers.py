"""Turn athletics-site HTML into clean Python dicts.

Covers the two platforms almost every college uses:
  * PrestoSports (Cleary, many NAIA and JUCO schools): schedule, box scores, roster, team stats
  * SIDEARM (many NCAA and some NAIA schools): cumulative stats page

Every table is read by its column headers, not by position, so small layout
differences between schools don't break anything.
"""
import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from util import clean_name, ip_to_outs, to_int

# Header text (lower-case) -> our field name
PITCH_ALIASES = {
    "ip": "ip", "h": "h", "r": "r", "er": "er", "bb": "bb", "so": "so", "k": "so",
    "hr": "hr", "wp": "wp", "hbp": "hbp", "hb": "hbp", "bf": "bf", "tbf": "bf", "ab": "ab",
    "np": "pitches", "pc": "pitches", "#p": "pitches", "pitches": "pitches",
    "app": "app", "g": "app", "gp": "app", "gs": "gs", "w": "w", "l": "l", "sv": "sv",
    "sfa": "sfa", "sha": "sha", "era": "era",
}


def _soup(html):
    return BeautifulSoup(html, "lxml")


def _cells(row):
    return [c.get_text(" ", strip=True) for c in row.find_all(["th", "td"])]


def _header(table):
    head = table.find("thead")
    row = head.find("tr") if head else table.find("tr")
    return [h.lower() for h in _cells(row)] if row else []


def _body_rows(table):
    body = table.find("tbody") or table
    rows = []
    for tr in body.find_all("tr"):
        if tr.find_parent("thead"):
            continue
        rows.append(tr)
    return rows


# ---------------------------------------------------------------- schedule
def parse_schedule_boxscores(html, base_url):
    """All box score links on a PrestoSports schedule or team page."""
    soup = _soup(html)
    links = []
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if re.search(r"/boxscores/[^/?#]+\.xml", href):
            full = urljoin(base_url, href.split("?")[0])
            if full not in links:
                links.append(full)
    return links


# ---------------------------------------------------------------- box score
_DECISION = re.compile(r"\(\s*(W|L|S|SV)\b", re.I)


def _team_label_for(table):
    """Find the team name printed just above / in a pitching table, if the site prints one."""
    cap = table.find("caption")
    if cap and cap.get_text(strip=True):
        return cap.get_text(" ", strip=True)
    first = _cells(table.find("tr"))[0] if table.find("tr") else ""
    if first and first.lower() not in ("pitchers", "pitcher", "pitching"):
        return first
    prev = table.find_previous(["h2", "h3", "h4", "h5", "span", "div"], string=True)
    return prev.get_text(" ", strip=True) if prev else None


def _line_score(soup):
    """Away/home names and final scores from the linescore table."""
    for table in soup.find_all("table"):
        header = _header(table)
        if header and {"r", "h", "e"} <= set(header) and "1" in header and "ip" not in header:
            rows = [r for r in _body_rows(table) if len(_cells(r)) >= len(header) - 1]
            if len(rows) >= 2:
                r_idx = header.index("r")
                teams = []
                for row in rows[:2]:
                    cells = _cells(row)
                    # header may have one fewer cell than rows (team column unlabeled) or equal
                    offset = len(cells) - len(header)
                    teams.append({"name": cells[0], "runs": to_int(cells[r_idx + offset])})
                innings = len([h for h in header if h.isdigit()])
                return teams[0], teams[1], innings
    return None, None, None


def parse_boxscore(html, url):
    """Return {'game': {...}, 'pitching': [ {team_label, side, lines:[...]}, ... ]}."""
    soup = _soup(html)
    game_id = url.rstrip("/").split("/")[-1].replace(".xml", "")
    m = re.match(r"(\d{4})(\d{2})(\d{2})", game_id)
    game_date = f"{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else None

    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    h1 = soup.find("h1")
    heading = h1.get_text(" ", strip=True) if h1 else title
    away_name = home_name = None
    mt = re.search(r"\d{4}\s+(.+?)\s+(?:at|vs\.?)\s+(.+?)(?:\s*\||$)", heading) or \
        re.search(r"\d{4}\s+(.+?)\s+(?:at|vs\.?)\s+(.+?)(?:\s*\||$)", title)
    if mt:
        away_name, home_name = mt.group(1).strip(), mt.group(2).strip()

    away, home, innings = _line_score(soup)
    if away and not away_name:
        away_name = away["name"]
    if home and not home_name:
        home_name = home["name"]

    # Pitches-Strikes notes: "Pitches-Strikes: Ryan Lieng (68-40), Parker Davis (20-12)"
    text = soup.get_text(" ", strip=True)
    pitch_counts = {}
    for block in re.findall(r"Pitches-Strikes:\s*(.+?)(?:\.\s|$|[A-Z][a-z]+:)", text):
        for name, p, s in re.findall(r"([^,()]+?)\s*\((\d+)-(\d+)\)", block):
            pitch_counts[clean_name(name)] = (int(p), int(s))
    hbp_counts = {}
    # "HBP: by Zack Lemke (Ryan Rose); by Zack Lemke (Ty Cobb)" -> one per 'by <pitcher>'
    for block in re.findall(r"HBP\s*[:\-]\s*(.+?)(?:\.\s|$|[A-Z][a-z]+:)", text):
        for name in re.findall(r"by\s+([^,;()]+?)\s*\(", block):
            hbp_counts[clean_name(name)] = hbp_counts.get(clean_name(name), 0) + 1

    pitching = []
    for table in soup.find_all("table"):
        header = _header(table)
        if not header or "ip" not in header:
            continue
        first = header[0]
        if not any(k in first for k in ("pitch",)) and "er" not in header:
            continue
        lines = []
        for order, row in enumerate(_body_rows(table), start=1):
            cells = _cells(row)
            if not cells or cells[0].lower().startswith(("totals", "total", "team")):
                continue
            if len(cells) < len(header):
                continue
            raw_name = cells[0]
            rec = {"raw_name": raw_name, "name": clean_name(raw_name), "appearance_order": len(lines) + 1}
            dm = _DECISION.search(raw_name)
            rec["decision"] = ("S" if dm.group(1).upper() in ("S", "SV") else dm.group(1).upper()) if dm else None
            for i, h in enumerate(header[1:], start=1):
                field = PITCH_ALIASES.get(h)
                if not field or field in ("era",):
                    continue
                if field == "ip":
                    rec["outs"] = ip_to_outs(cells[i])
                else:
                    rec[field] = to_int(cells[i])
            pc = pitch_counts.get(rec["name"])
            if pc:
                rec["pitches"], rec["strikes"] = pc
            if rec["name"] in hbp_counts and not rec.get("hbp"):
                rec["hbp"] = hbp_counts[rec["name"]]
            rec["started"] = rec["appearance_order"] == 1
            lines.append(rec)
        if lines:
            pitching.append({"team_label": _team_label_for(table), "lines": lines})

    # Presto prints the visitors' pitching first, then the home team's.
    for i, block in enumerate(pitching[:2]):
        block["side"] = "away" if i == 0 else "home"

    return {
        "game": {
            "id": game_id,
            "game_date": game_date,
            "away_name": away_name,
            "home_name": home_name,
            "away_score": away["runs"] if away else None,
            "home_score": home["runs"] if home else None,
            "innings": innings,
            "box_url": url,
        },
        "pitching": pitching[:2],
    }


# ---------------------------------------------------------------- roster
ROSTER_ALIASES = {
    "no.": "number", "no": "number", "#": "number", "name": "name", "pos.": "position",
    "pos": "position", "position": "position", "b/t": "bt", "ht.": "height", "ht": "height",
    "height": "height", "wt.": "weight", "wt": "weight", "weight": "weight", "yr.": "class_year",
    "yr": "class_year", "cl.": "class_year", "class": "class_year", "academic year": "class_year",
    "hometown": "hometown", "hometown/high school": "hometown", "hometown / high school": "hometown",
}


def parse_roster(html):
    soup = _soup(html)
    players = []
    for table in soup.find_all("table"):
        header = _header(table)
        if "name" not in header:
            continue
        for row in _body_rows(table):
            cells = _cells(row)
            if len(cells) < len(header):
                continue
            rec = {}
            for i, h in enumerate(header):
                f = ROSTER_ALIASES.get(h)
                if f:
                    rec[f] = cells[i]
            if not rec.get("name"):
                continue
            rec["name"] = clean_name(rec["name"])
            bt = rec.pop("bt", "")
            if "/" in bt:
                rec["bats"], rec["throws"] = [x.strip() for x in bt.split("/", 1)]
            players.append(rec)
        if players:
            break
    return players


# ---------------------------------------------------------------- team cumulative pitching
def parse_cumulative_pitching(html):
    """Season pitching totals from a Presto team page or a SIDEARM stats page.

    Returns a list of {name, app, gs, w, l, sv, outs, h, r, er, bb, so, hr, hbp, wp, ab, bf}.
    The first table that has IP + ERA + a player column is used (the 'overall' table).
    """
    soup = _soup(html)
    for table in soup.find_all("table"):
        header = _header(table)
        if "ip" not in header or "era" not in header:
            continue
        name_idx = next((i for i, h in enumerate(header) if h in ("player", "name")), None)
        if name_idx is None:
            continue
        out = []
        for row in _body_rows(table):
            cells = _cells(row)
            if len(cells) < len(header):
                continue
            name = cells[name_idx]
            if not name or name.lower().startswith(("total", "opponent", "team")):
                continue
            rec = {"name": clean_name(name)}
            for i, h in enumerate(header):
                if h in ("w-l",):
                    w, _, l = cells[i].partition("-")
                    rec["w"], rec["l"] = to_int(w), to_int(l)
                elif h in ("app-gs",):
                    a, _, g = cells[i].partition("-")
                    rec["app"], rec["gs"] = to_int(a), to_int(g)
                elif h == "ip":
                    rec["outs"] = ip_to_outs(cells[i])
                else:
                    f = PITCH_ALIASES.get(h)
                    if f and f not in ("era", "ip"):
                        rec[f] = to_int(cells[i])
            if "bf" not in rec and rec.get("ab") is not None:
                rec["bf"] = (rec.get("ab") or 0) + (rec.get("bb") or 0) + (rec.get("hbp") or 0) \
                    + (rec.pop("sfa", 0) or 0) + (rec.pop("sha", 0) or 0)
            rec.pop("sfa", None)
            rec.pop("sha", None)
            if rec.get("outs") or rec.get("app"):
                out.append(rec)
        if out:
            return out
    return []
