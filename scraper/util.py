"""Small helpers shared by every scraper module."""
import re
import time
import unicodedata

import requests

USER_AGENT = (
    "Mozilla/5.0 (compatible; CougarClubhouse/1.0; Cleary University Baseball stats; "
    "+https://github.com/Bmartin3313/cougar-clubhouse)"
)

_session = requests.Session()
_session.headers.update({"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml"})


def fetch(url, tries=3, delay=1.5):
    """GET a page politely (pause between requests, retry on hiccups)."""
    last = None
    for attempt in range(tries):
        try:
            resp = _session.get(url, timeout=30)
            if resp.status_code == 200:
                time.sleep(delay)
                return resp.text
            last = f"HTTP {resp.status_code}"
        except requests.RequestException as exc:  # network blip
            last = str(exc)
        time.sleep(delay * (attempt + 2))
    raise RuntimeError(f"Could not fetch {url}: {last}")


def slug(text):
    text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode()
    text = re.sub(r"[^a-zA-Z0-9]+", "-", text.lower()).strip("-")
    return text


def clean_name(raw):
    """'Lieng, Ryan' -> 'Ryan Lieng'; strips decisions like '(W, 1-0)' and jersey numbers."""
    name = re.sub(r"\(.*?\)", "", raw or "")
    name = re.sub(r"^\s*#?\d+\s+", "", name)          # leading jersey number
    name = re.sub(r"\s+", " ", name).strip(" ,*")
    if "," in name:
        last, first = [p.strip() for p in name.split(",", 1)]
        if first and last:
            name = f"{first} {last}"
    return name


def player_id(team_id, name):
    return f"{team_id}:{slug(clean_name(name))}"


def to_int(value):
    if value is None:
        return None
    text = str(value).strip().replace(",", "")
    if text in ("", "-", "--", "—"):
        return 0
    try:
        return int(float(text))
    except ValueError:
        return None


def ip_to_outs(ip):
    """'5.2' innings -> 17 outs. Baseball decimals are thirds, not tenths."""
    if ip is None:
        return 0
    text = str(ip).strip()
    if text in ("", "-", "--"):
        return 0
    whole, _, frac = text.partition(".")
    outs = int(whole or 0) * 3
    if frac:
        outs += int(frac[0])
    return outs


def outs_to_ip(outs):
    outs = outs or 0
    return f"{outs // 3}.{outs % 3}"


def season_label(season):
    """2026 -> '2025-26' (how PrestoSports names seasons)."""
    return f"{season - 1}-{str(season)[-2:]}"
