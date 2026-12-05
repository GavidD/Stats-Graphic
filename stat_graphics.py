#!/usr/bin/env python3
"""
Stat Graphics  (v2)
-------------------
Drag in a background image, place live-stat text and player headshots on it, and the
app keeps re-exporting transparent PNGs in the background. No Photoshop needed.

 * Works with any Sidearm / PrestoSports stats feed: the stat menus are DISCOVERED from
   whatever feed you point it at (basketball, soccer, volleyball, ...).
 * Player-specific stats + headshots (named by jersey number), with drop shadows.

Setup (once):   python3 -m pip install pillow
Optional:       python3 -m pip install pdfplumber    (only needed to read season-stats PDFs)
Run:            python3 stat_graphics.py
Then use the window that opens in your browser. Stop with Control + C.

Everything is stored in ~/StatGraphics
   project.json  assets/  fonts/  headshots/  output/  last_feed.json
"""
import hashlib, io, json, os, re, shutil, signal, subprocess, sys, threading, time
import urllib.error, urllib.parse, urllib.request, webbrowser
import xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

try:
    from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps
except ImportError:
    sys.exit("Pillow is missing. Install it with:  python3 -m pip install pillow")

try:
    import fcntl
except ImportError:
    fcntl = None

HOME = os.environ.get("STATGFX_HOME") or os.path.expanduser("~/StatGraphics")
ASSETS, FONTS = os.path.join(HOME, "assets"), os.path.join(HOME, "fonts")
HEADSHOTS = os.path.join(HOME, "headshots")
LOGOS = os.path.join(HOME, "logos")
SEASON_FILE, SEASON_DIR = os.path.join(HOME, "season.json"), os.path.join(HOME, "season")
SEASON = {"U": None, "O": None}              # season stats read from PDFs: our team / the opponent
PROJECT = os.path.join(HOME, "project.json")
SNAPSHOT = os.path.join(HOME, "last_feed.json")
PORT = int(os.environ.get("STATGFX_PORT", "8765"))


def fullsync(fd):
    """Force data to the physical disk (macOS needs F_FULLFSYNC), so a sudden shutdown can't lose it."""
    try:
        if fcntl and hasattr(fcntl, "F_FULLFSYNC"):
            fcntl.fcntl(fd, fcntl.F_FULLFSYNC)
        else:
            os.fsync(fd)
    except OSError:
        pass


DEFAULT = {
    "feed_url": "https://sidearmstats.com/ubcokanagan/mbball/1.xml",
    "interval": 60,
    "output_dir": os.path.join(HOME, "output"),
    "headshot_dir": HEADSHOTS,
    "logo_dir": LOGOS,
    "opp_logo": "auto",                      # "auto" = match the opponent by team id / name, "none", or a file name
    "our_logo": "auto",
    "our_team": "ubco, bco, okanagan",
    "running": True,
    "folders": [],
    "collapsed": [],
    "graphics": [{"name": "Graphic 1", "background": "", "folder": "", "player": "", "items": []}],
}

# ======================================================================
#  STAT DISCOVERY
#  The feed is scanned on every fetch; every attribute found becomes a menu option.
#  LABELS only makes the names friendlier - anything not listed still works (shown by its code).
# ======================================================================
LABELS = {
    "NAME": "Team name", "SCORE": "Score", "RECORD": "Record", "RECORD_CONF": "Conference record",
    "tp": "Points", "pts": "Points", "g": "Goals", "a": "Assists",
    "fgm": "Field goals made", "fga": "Field goals attempted", "fgm3": "3-pointers made",
    "fga3": "3-pointers attempted", "ftm": "Free throws made", "fta": "Free throws attempted",
    "fg_ma": "Field goals (made-att)", "fg3_ma": "3-pointers (made-att)", "ft_ma": "Free throws (made-att)",
    "fgpct": "Field goal %", "fg3pct": "3-point %", "ftpct": "Free throw %",
    "oreb": "Offensive rebounds", "dreb": "Defensive rebounds", "treb": "Rebounds", "ast": "Assists",
    "stl": "Steals", "blk": "Blocks", "to": "Turnovers", "pf": "Fouls", "tf": "Technical fouls",
    "min": "Minutes", "dq": "Disqualifications", "gp": "Games played", "gs": "Games started",
    "pts_to": "Points off turnovers", "pts_ch2": "Second-chance points", "pts_paint": "Points in the paint",
    "pts_fastb": "Fast-break points", "pts_bench": "Bench points", "large_lead": "Largest lead",
    "sh": "Shots", "sog": "Shots on goal", "corners": "Corners", "fouls": "Fouls", "offsides": "Offsides",
    "saves": "Saves",
    "POINTS": "Points", "SERVING": "Serving flag (shows SERVING)",
    # volleyball: stats sit under <attack>, <set>, <serve>, <defense>, <block>, <misc>
    "attack.k": "Kills", "attack.e": "Attack errors", "attack.ta": "Attack attempts", "attack.pct": "Hitting %",
    "set.a": "Assists", "set.e": "Setting errors", "set.ta": "Set attempts",
    "serve.sa": "Service aces", "serve.se": "Service errors", "serve.ta": "Serve attempts",
    "defense.dig": "Digs", "defense.re": "Reception errors", "defense.ta": "Reception attempts",
    "block.bs": "Solo blocks", "block.ba": "Block assists", "block.be": "Block errors", "block.tb": "Total blocks",
    "misc.bhe": "Ball-handling errors", "misc.pts": "Points (kills + aces + blocks)",
    "k": "Kills", "sa": "Service aces", "dig": "Digs", "bs": "Solo blocks", "ba": "Block assists",
}
SPORT_LABELS = {"vbgame": {"SCORE": "Sets won", "POINTS": "Points this set", "PERIOD": "Set (Set 1, Set 2...)",
                           "PERIOD_ORD": "Set (1st set, 2nd set...)", "PERIOD_NUM": "Set number",
                           "LAST_SCORE_PTS": "Last point: points (always 1)",
                           "LAST_SCORE_TYPE": "Last point: how (Kill, Service ace, Block)"}}
PLAYER_LABELS = {"NAME": "Player name", "FIRST": "First name", "LAST": "Last name",
                 "INITIAL_LAST": "Initial + last (W. Zylyk)", "NUMBER": "Jersey number"}
GAME_LABELS = {"CLOCK": "Game clock", "PERIOD": "Period (Q1, H2, OT...)", "PERIOD_ORD": "Period (1st, 2nd...)",
               "PERIOD_NUM": "Period number", "STATUS": "FINAL (blank until game ends)", "TITLE": "Matchup",
               "LOCATION": "Location", "DATE": "Date", "TIME": "Start time", "ATTEND": "Attendance",
               "DURATION": "Game duration", "LAST_SCORE_PTS": "Last score: points (1, 2, 3)",
               "LAST_SCORE_TYPE": "Last score: shot type (3-pointer, layup...)", "SERVING_TEAM": "Serving team"}
PRIORITY = ["tp", "pts", "g", "k", "fg_ma", "fgm", "fga", "fgpct", "fg3_ma", "ft_ma", "treb", "oreb", "dreb",
            "ast", "a", "stl", "blk", "to", "pf", "min", "sh", "sog", "shots.sh", "shots.sog", "shots.a",
            "lineprd.corners", "penalty.fouls", "goalie.saves",
            "misc.pts", "attack.k", "attack.e", "attack.ta", "attack.pct", "serve.sa", "serve.se", "serve.ta",
            "defense.dig", "defense.re", "block.bs", "block.ba", "block.tb", "set.a"]
LEADER_PREF = ["tp", "pts", "g", "misc.pts", "attack.k", "serve.sa", "defense.dig", "block.ba", "set.a",
               "treb", "ast", "a", "stl", "blk", "sog", "sh"]
# ---- WHICH STATS COUNT AS "IMPORTANT" (used by "#1 stat, #2 stat..." on player graphics) ----
# Edit these lists to change what can appear. Order matters: it breaks ties (equal numbers).
# Ratios (hitting %), errors, attempts and reception/setting details are left out on purpose.
IMPORTANT = {
    "vbgame": [("attack.k", "Kills"), ("serve.sa", "Aces"), ("defense.dig", "Digs"),
               ("block.tb", "Blocks"), ("set.a", "Assists")],
    "bbgame": [("tp", "Points"), ("treb", "Rebounds"), ("ast", "Assists"), ("stl", "Steals"), ("blk", "Blocks")],
    "sogame": [("g", "Goals"), ("a", "Assists"), ("sog", "Shots on goal"), ("saves", "Saves")],
}
# Ratio stats that join the ranking only when they are good enough (volleyball hitting %).
#   min      : below this it is never shown
#   top      : at or above this it ranks #1; in between it is placed by how close it is to "top",
#              measured against the player's own best count (so it works for one set or a whole match)
#   min_att  : needs at least this many attack attempts (stops a 1-for-1 swing showing 1.000)
# Used when a feed has NO play-by-play (e.g. the men's volleyball feed): the app watches these counters
# between refreshes and credits whoever's number just went up.
SCORE_KEYS = {
    "vbgame": [("attack.k", "Kill"), ("serve.sa", "Service ace"), ("block.bs", "Block"), ("block.ba", "Block")],
    "bbgame": [("tp", "Score")],
    "sogame": [("g", "Goal")],
}
RATIOS = {"vbgame": {"key": "attack.pct", "label": "Hitting %", "att_key": "attack.ta",
                     "min": 0.25, "top": 0.60, "min_att": 5}}
for _i in range(1, 9):
    PLAYER_LABELS.update({"TOP%d" % _i: "#%d stat: number + name" % _i,
                          "TOP%d_VAL" % _i: "#%d stat: number only" % _i,
                          "TOP%d_NAME" % _i: "#%d stat: name only" % _i})
DEFAULT_CATALOG = {"game": [["CLOCK", "Game clock"], ["PERIOD", "Period"]],
                   "team": [["NAME", "Team name"], ["SCORE", "Score"]],
                   "player": [["NAME", "Player name"], ["LAST", "Last name"], ["NUMBER", "Jersey number"]]}


def label_for(key, qh="P"):
    m = re.match(r"^P(\d+)$", key)
    if m:
        return "%s %s score" % ({"Q": "Quarter", "H": "Half", "S": "Set"}.get(qh, "Period"), m.group(1))
    m = re.match(r"^S(\d+)$", key)
    if m:
        return "Set %s points" % m.group(1)
    base = key.split(".")[-1]
    if key in LABELS:
        return LABELS[key]
    if base in LABELS:
        return LABELS[base]
    t = base.replace("_", " ").strip()
    return t.upper() if len(t) <= 3 else t.capitalize()


def order(keys, first=()):
    keys = list(dict.fromkeys(keys))
    head = [k for k in first if k in keys] + [k for k in PRIORITY if k in keys and k not in first]
    return head + [k for k in keys if k not in head]


_PAIR = re.compile(r"^(.*?)m(\d*)$")

def add_pairs(d):
    """fgm + fga  ->  an extra 'fg_ma' = '12-30' style stat (works for any xxm/xxa pair)."""
    extra = {}
    for k in list(d):
        m = _PAIR.match(k)
        if m and m.group(1) and (m.group(1) + "a" + m.group(2)) in d:
            extra["%s%s_ma" % (m.group(1), m.group(2))] = "%s-%s" % (d[k], d[m.group(1) + "a" + m.group(2)])
    d.update(extra)


def _attrs_into(d, el, skip_children=()):
    for child in el:
        if child.tag in skip_children:
            continue
        for a, v in child.attrib.items():
            if a != "vh":
                d[a if child.tag == "stats" else child.tag + "." + a] = v


def parse_team(t, st=None):
    d = {"NAME": t.get("name", ""), "ID": t.get("id", "")}
    parts = [x.strip() for x in t.get("record", "").split(",")]
    if parts and parts[0]:
        d["RECORD"] = parts[0]
    if len(parts) > 1 and parts[1]:
        d["RECORD_CONF"] = parts[1]
    ls = t.find("linescore")
    d["SCORE"] = (ls.get("score") if ls is not None else None) or "0"
    if ls is not None:
        sums = {}
        for n in ls.findall("lineprd"):
            if n.get("score") is not None and n.get("prd"):
                d["P" + n.get("prd")] = n.get("score")
            for a, v in n.attrib.items():
                if a not in ("prd", "score", "line"):
                    try:
                        sums[a] = sums.get(a, 0) + int(float(v))
                    except ValueError:
                        pass
        for a, v in sums.items():
            d["lineprd." + a] = str(v)
    if ls is not None:
        for n in ls.findall("linegame"):                       # volleyball: points in each set
            if n.get("game") and n.get("points") is not None:
                d["S" + n.get("game")] = n.get("points")
    vh = t.get("vh")
    if st is not None and vh in ("V", "H"):
        if st.get("vpoints" if vh == "V" else "hpoints") is not None:
            d["POINTS"] = st.get("vpoints" if vh == "V" else "hpoints")
        if st.get("serving") in ("V", "H"):
            d["SERVING"] = "SERVING" if st.get("serving") == vh else ""
    tot = t.find("totals")
    if tot is not None:
        _attrs_into(d, tot)
    add_pairs(d)
    return d


def parse_player(p, side):
    num = (p.get("uni") or "").strip()
    if not num or num == "TM":                       # "TM" is the team pseudo-player
        return None
    name = (p.get("name") or "").strip()
    chk_last, _, chk_first = (p.get("checkname") or "").partition(",")
    if "," in name:                                   # "Last, First" feeds (volleyball)
        last, _, first = name.partition(",")
        last, first = last.strip(), first.strip()
        name = ("%s %s" % (first, last)).strip()
    else:
        words, n_first = name.split(), len(chk_first.split())
        if n_first and len(words) > n_first:
            first, last = " ".join(words[:n_first]), " ".join(words[n_first:])
        else:
            first, last = " ".join(words[:-1]), (words[-1] if words else chk_last.title())
    stats = {}
    _attrs_into(stats, p, skip_children=("statsbyprd",))
    for a in ("gp", "gs"):
        if p.get(a) is not None:
            stats[a] = p.get(a)
    add_pairs(stats)
    ident = {"NAME": name, "FIRST": first, "LAST": last, "NUMBER": num,
             "INITIAL_LAST": ("%s. %s" % (first[:1], last)) if first else last}
    return {"num": num, "side": side, "id": ident, "stats": stats}


def ordinal(n):
    return {1: "1st", 2: "2nd", 3: "3rd"}.get(n, "%dth" % n)


def build_feed(root, our_team):
    els = {t.get("vh"): t for t in root.findall("team")}
    H, V = els.get("H"), els.get("V")
    if H is None and V is None:
        raise ValueError("no <team> elements found - is this a stats feed?")
    toks = [x.strip().lower() for x in our_team.split(",") if x.strip()]

    def ours(t):
        return t is not None and (t.get("id", "").lower() in toks
                                  or any(k in t.get("name", "").lower() for k in toks))
    u = "V" if (ours(V) and not ours(H)) else "H"

    st, rules, venue = root.find("status"), root.find("venue/rules"), root.find("venue")
    qh = (rules.get("qh") if rules is not None else None) or "P"
    try:
        p = int((st.get("period") if st is not None else "1") or 1)
    except ValueError:
        p = 1
    try:
        prds = int(rules.get("prds") or 0) if rules is not None else 0
    except ValueError:
        prds = 0
    ot = (rules.get("overtimeType") if rules is not None else None) or "OT"
    if prds and p > prds:
        n = p - prds
        per, ordn = (ot if n == 1 else "%d%s" % (n, ot)), (ot if n == 1 else "%d%s" % (n, ot))
    else:
        per, ordn = "%s%d" % (qh, p), ordinal(p)
    teams, players = {}, {}
    for side, t in (("H", H), ("V", V)):
        if t is not None:
            teams[side] = parse_team(t, st)
            players[side] = [x for x in (parse_player(e, side) for e in t.findall("player")) if x]
    game = {"CLOCK": (st.get("clock", "") if st is not None else ""), "PERIOD": per,
            "PERIOD_ORD": ordn, "PERIOD_NUM": str(p)}
    if st is not None and st.get("complete") == "Y":
        game["STATUS"] = "FINAL"
    if root.tag == "vbgame" and st is not None:
        n = st.get("game") or "1"
        game.update({"PERIOD": "Set " + n, "PERIOD_NUM": n,
                     "PERIOD_ORD": (ordinal(int(n)) + " set") if n.isdigit() else n})
        if st.get("serving") in ("H", "V"):
            game["SERVING_TEAM"] = teams.get(st.get("serving"), {}).get("NAME", "")
    if st is None or st.get("clock") is None:
        game.pop("CLOCK", None)                       # feeds with no clock (volleyball) don't offer one
    game["TITLE"] = "%s at %s" % (teams.get("V", {}).get("NAME", ""), teams.get("H", {}).get("NAME", ""))
    if venue is not None:
        for a in ("location", "date", "time", "attend", "duration"):
            if venue.get(a):
                game[a.upper()] = venue.get(a)
        if "TIME" not in game and venue.get("start"):
            game["TIME"] = venue.get("start")

    if root.tag == "vbgame":
        last_scorers, last_play = find_last_scorers_vb(root, els, players)
    else:
        last_scorers, last_play = find_last_scorers(root)
    if last_play:
        game["LAST_SCORE_PTS"], game["LAST_SCORE_TYPE"] = last_play["pts"], last_play["type"]

    tkeys = [k for k in order([k for d in teams.values() for k in d],
                              first=("NAME", "SCORE", "POINTS", "SERVING", "RECORD", "RECORD_CONF")) if k != "ID"]
    pstats = order([k for pl in players.values() for q in pl for k in q["stats"]])
    important = [[k, lab] for k, lab in (IMPORTANT.get(root.tag) or []) if k in pstats]
    if not important:                                  # unknown sport: fall back to the usual headline stats
        important = [[k, label_for(k, qh)] for k in LEADER_PREF if k in pstats][:5]
    ratio = RATIOS.get(root.tag)
    if ratio and ratio["key"] not in pstats:
        ratio = None
    n_ranks = len(important) + (1 if ratio else 0)
    top_keys = [k for i in range(1, n_ranks + 1) for k in ("TOP%d" % i, "TOP%d_VAL" % i, "TOP%d_NAME" % i)]
    pkeys = ["NAME", "FIRST", "LAST", "INITIAL_LAST", "NUMBER"] + top_keys + pstats
    leaders = [[k, label_for(k, qh)] for k in LEADER_PREF if k in pstats][:8]
    catalog = {
        "game": [[k, GAME_LABELS.get(k, k)] for k in GAME_LABELS if k in game],
        "team": [[k, label_for(k, qh)] for k in tkeys],
        "player": [[k, PLAYER_LABELS.get(k) or label_for(k, qh)] for k in pkeys],
    }
    ov = SPORT_LABELS.get(root.tag, {})
    for grp in catalog.values():
        for entry in grp:
            entry[1] = ov.get(entry[0], entry[1])
    return {"sport": root.tag, "u": u, "qh": qh, "game": game, "teams": teams, "players": players,
            "catalog": catalog, "pkeys": pstats, "important": important, "ratio": ratio, "leaders": leaders, "last_scorers": last_scorers, "fetched": time.strftime("%H:%M:%S"),
            "score_key": (last_play or {}).get("key")}


NON_SCORING = {"MISS", "ASSIST", "SUB", "FOUL", "TURNOVER", "REBOUND", "STEAL", "BLOCK", "TIMEOUT"}
SHOT_TYPES = {"3PTR": "3-pointer", "FT": "Free throw", "LAYUP": "Layup", "JUMPER": "Jumper", "DUNK": "Dunk"}

def find_last_scorers(root):
    """Uses the play-by-play: scoring plays carry the running score, so the play with the highest
    combined score is the latest basket (works even if the feed lists plays newest-first)."""
    cands = []
    for per in root.findall("plays/period"):
        for pl in per.findall("play"):
            if (pl.get("action") or "").upper() in NON_SCORING:
                continue
            try:
                tot = int(pl.get("vscore")) + int(pl.get("hscore"))
            except (TypeError, ValueError):
                continue
            if pl.get("vh") in ("H", "V"):
                cands.append((tot, pl.get("vh"), (pl.get("uni") or "").strip(), pl.get("type") or ""))
    if not cands:
        return {}, None
    best = {}
    for c in cands:
        if c[2] not in ("", "TM") and (c[1] not in best or c[0] > best[c[1]][0]):
            best[c[1]] = c
    ls = {side: c[2] for side, c in best.items()}
    key = None
    if best:
        top = max(best.values(), key=lambda c: c[0])
        ls["A"] = {"side": top[1], "num": top[2]}
        key = ["bb", top[0]]                       # combined score at the last credited basket
    newest = max(cands, key=lambda c: c[0])
    lower = [c[0] for c in cands if c[0] < newest[0]]
    return ls, {"pts": str(newest[0] - (max(lower) if lower else 0)),
                "type": SHOT_TYPES.get(newest[3].upper(), newest[3].title()), "key": key}


def _name_key(n):
    return frozenset(re.sub(r"[^a-z0-9]+", " ", (n or "").lower()).split())

VB_KILL = re.compile(r"Kill by (.+?)(?= from|\s*\(|,\s*Block|\.|$)")
VB_BLOCK = re.compile(r"\(block by ([^)]*)\)", re.I)

def _play_no(p):
    try:
        return int(p.get("number") or 0)
    except ValueError:
        return 0

def find_last_scorers_vb(root, els, players):
    """Volleyball plays are sentences ('[Server] Kill by Rosser, Rachel from (Finseth, Kylan)').
    The credited player is the hitter of a kill, the server of an ace, or the first blocker of a block.
    Points that are only opponent errors have no scorer, so they are skipped."""
    side_of = {e.get("id"): s for s, e in els.items()}
    keys = {s: {_name_key(p["id"]["NAME"]): p["num"] for p in pl} for s, pl in players.items()}
    ls, last = {}, None
    for g in sorted(root.findall("plays/game"), key=_play_no):
        for pl in sorted(g.findall("play"), key=_play_no):
            side, text = side_of.get(pl.get("point")), pl.get("text") or ""
            if not side:
                continue
            name = kind = None
            m = VB_KILL.search(text)
            if m:
                name, kind = m.group(1), "Kill"
            elif "service ace" in text.lower():
                b = re.match(r"\s*\[([^\]]+)\]", text)
                name, kind = (b.group(1) if b else None), "Service ace"
            else:
                m = VB_BLOCK.search(text)
                if m:
                    name, kind = m.group(1).split(";")[0], "Block"
            num = keys.get(side, {}).get(_name_key(name)) if name else None
            if num:
                ls[side], ls["A"] = num, {"side": side, "num": num}
                last = {"pts": "1", "type": kind, "key": ["vb", _play_no(g), _play_no(pl)]}
    return ls, last


def _fmt_num(v):
    return str(int(v)) if v == int(v) else ("%g" % v)


SINGULAR = {"Kills": "Kill", "Aces": "Ace", "Digs": "Dig", "Blocks": "Block", "Assists": "Assist",
            "Points": "Point", "Rebounds": "Rebound", "Steals": "Steal", "Goals": "Goal",
            "Shots on goal": "Shot on goal", "Saves": "Save"}


def top_stats(feed, p):
    """This player's important stats, highest first (zeros skipped). Ties keep the IMPORTANT order."""
    rows = []
    for order_i, (k, label) in enumerate(feed.get("important") or []):
        try:
            v = float(p["stats"].get(k))
        except (TypeError, ValueError):
            continue
        if v > 0:
            one = SINGULAR.get(label, label[:-1] if label.endswith("s") and not label.endswith("ss") else label)
            rows.append((-v, order_i, one if v == 1 else label, _fmt_num(v)))
    rt = feed.get("ratio")
    if rt:
        try:
            pct = float(p["stats"].get(rt["key"]))
            att = float(p["stats"].get(rt["att_key"]) or 0)
        except (TypeError, ValueError):
            pct, att = None, 0
        if pct is not None and pct >= rt["min"] and att >= rt["min_att"]:
            best = max([-r[0] for r in rows] + [1.0])
            score = best + 1e-6 if pct >= rt["top"] else best * pct / rt["top"]
            rows.append((-score, -1, rt["label"], str(p["stats"][rt["key"]]).strip()))
    rows.sort()
    return [(r[2], r[3]) for r in rows]


def team_side(feed, tok):
    if tok in ("H", "V"):
        return tok
    return feed["u"] if tok == "U" else ("V" if feed["u"] == "H" else "H")


def get_player(feed, spec):
    """spec: 'U:13' (our team, #13), 'O:@tp' (opponent's leader in stat 'tp'),
    or '@last' forms: 'A:@last' (last to score, either team), 'U:@last', 'O:@last'."""
    if not feed or not spec or ":" not in spec:
        return None
    tok, what = spec.split(":", 1)
    if what == "@last":
        ls = feed.get("last_scorers") or {}
        if tok == "A":
            a = ls.get("A")
            side, num = (a["side"], a["num"]) if a else (None, None)
        else:
            side = team_side(feed, tok)
            num = ls.get(side)
        if not num:
            return None
        return next((p for p in feed["players"].get(side, []) if p["num"] == num), None)
    plist = feed["players"].get(team_side(feed, tok), [])
    if what.startswith("@"):
        best = None
        for p in plist:
            try:
                v = float(p["stats"].get(what[1:], "0") or 0)
            except ValueError:
                continue
            if v > 0 and (best is None or v > best[0]):
                best = (v, p)
        return best[1] if best else None
    for p in plist:
        if p["num"] == what:
            return p
    return None


_NUM_RE = re.compile(r"^[-+\u2212]?[\d,]*\.?\d+(?:[-/]\d+)?%?$|^[-\u2013\u2014]$")


def _col_key(group, label):
    b = re.sub(r"[^a-z0-9_.]+", "_", label.lower().replace("/", "_").replace("%", "pct")).strip("_") or "col"
    g = re.sub(r"[^a-z0-9]+", "_", group.lower()).strip("_")
    return (g + "." + b) if g else b


def parse_season_pdf(path):
    """Read a SIDEARM-style 'Overall Statistics' PDF -> {"title","asof","record","columns":[[key,label]],"players":[...],"summary":{...}}.
    Finds each table by its header row (a '#' column then 'Player'); works for any sport."""
    try:
        import pdfplumber
    except ImportError:
        raise ValueError("Reading PDFs needs one more install. In Terminal run:  python3 -m pip install pdfplumber  then restart this app.")
    out = {"title": "", "asof": "", "record": "", "columns": [], "players": [], "summary": {}}
    seen = set()
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            words = page.extract_words(x_tolerance=1.5, y_tolerance=2)
            if not words:
                continue
            lines, cur, top = [], [], None
            for w in sorted(words, key=lambda w: (w["top"], w["x0"])):
                if top is None or w["top"] - top > 2.5:
                    if cur:
                        lines.append(cur)
                    cur, top = [], w["top"]
                cur.append(w)
            if cur:
                lines.append(cur)
            lines = [sorted(l, key=lambda w: w["x0"]) for l in lines]
            text = "\n".join(" ".join(w["text"] for w in l) for l in lines)
            if not out["title"]:
                out["title"] = next((" ".join(w["text"] for w in l) for l in lines), "")
            m = re.search(r"\(as of ([^)]+)\)", text)
            if m and not out["asof"]:
                out["asof"] = m.group(1).strip()
            m = re.search(r"Overall Record:\s*(\S+)", text)
            if m and not out["record"]:
                out["record"] = m.group(1)
            if re.search(r"conference games only|conference only", text, re.I):
                continue                                   # same table again for conference games: overall only
            i = 0
            while i < len(lines):
                labels = [w["text"].lower().strip(".") for w in lines[i]]
                if not (("player" in labels or "name" in labels) and ("#" in labels or "no" in labels or "no." in labels)):
                    i += 1
                    continue
                head = lines[i]
                pw = next(w for w in head if w["text"].lower().strip(".") in ("player", "name"))
                stat_hdr = [w for w in head if w["x0"] > pw["x1"] + 1]
                if not stat_hdr:
                    i += 1
                    continue
                groups = []                                    # optional row above: "Attack  Set  Serve ..."
                if i > 0 and head[0]["top"] - lines[i - 1][0]["top"] < 16:
                    prev = lines[i - 1]
                    if all(re.match(r"^[A-Za-z]", w["text"]) for w in prev) and len(prev) <= 12:
                        groups = prev
                cols, used = [], set()
                for w in stat_hdr:
                    gl = ""
                    cand = [g for g in groups if g["x0"] <= w["x0"] + 8 and g["x0"] >= stat_hdr[0]["x0"] - 14]
                    if cand:
                        gl = max(cand, key=lambda g: g["x0"])["text"]
                    if w["text"].lower() in ("pts", "points", "pt"):
                        gl = ""                                    # points belong to no group
                    key = _col_key(gl, w["text"])
                    n = 2
                    while key in used or key in seen:
                        key = "%s_%d" % (_col_key(gl, w["text"]), n)
                        n += 1
                    used.add(key)
                    cols.append({"key": key, "label": ("%s %s" % (gl, w["text"])).strip(), "mid": (w["x0"] + w["x1"]) / 2})
                seen |= used
                out["columns"] += [[c["key"], c["label"]] for c in cols]
                i += 1
                rows = 0
                while i < len(lines):
                    ln = lines[i]
                    first = ln[0]
                    jersey = first["text"] if re.match(r"^(\d{1,3}|TM)$", first["text"]) and first["x1"] < pw["x0"] - 1 else None
                    rest = ln[1:] if jersey else ln
                    name = []
                    while rest and not _NUM_RE.match(rest[0]["text"]):
                        name.append(rest.pop(0)["text"])
                    label = " ".join(name)
                    is_sum = jersey is None and label.lower() in ("total", "totals", "opponents", "opponent", "team totals")
                    if not ((jersey and label) or is_sum) or not rest:
                        break
                    vals = {}
                    for w in rest:
                        c = min(cols, key=lambda c: abs(c["mid"] - (w["x0"] + w["x1"]) / 2))
                        vals[c["key"]] = w["text"]
                    for c in cols:
                        vals.setdefault(c["key"], "")
                    if is_sum:
                        out["summary"][label.lower()] = vals
                    elif jersey != "TM":
                        out["players"].append({"num": jersey, "name": label, "stats": vals})
                        rows += 1
                    i += 1
                if not rows:
                    out["columns"] = out["columns"][:len(out["columns"]) - len(cols)]
    if not out["players"]:
        raise ValueError("I couldn't find a player table in that PDF (looking for a header row with # and Player). Is it a text PDF, not a scan?")
    # a second table that repeats players (e.g. Attack table, then Serve table) merges into the same player
    merged = {}
    for r in out["players"]:
        k = (r["num"], r["name"])
        if k in merged:
            merged[k]["stats"].update(r["stats"])
        else:
            merged[k] = r
    out["players"] = list(merged.values())
    season_tidy(out)
    return out


AVG_OF = {"TOT": "REB", "MIN": "MIN", "PTS": "PTS"}       # 'AVG' right after these columns means...


def season_tidy(d):
    """Make PDF columns usable on graphics (basketball etc.), without breaking older keys:
    - a column called just 'AVG' is named after the column before it: MIN AVG, REB AVG, PTS AVG (min_avg ...);
    - 'made-attempts' columns ('37-101' under FG-FGA, '8-7' under GP-GS) also get one column per number.
    The old key (avg, avg_2, fg_fga ...) is kept in every row, so existing graphics keep working."""
    cols, new, used = d.get("columns", []), [], {k for k, _ in d.get("columns", [])}
    rows = [r["stats"] for r in d.get("players", [])] + list((d.get("summary") or {}).values())
    prev = None
    for k, lab in cols:
        base = lab.split()[-1].upper() if lab else ""
        if base == "AVG" and prev and re.match(r"^avg(_\d+)?$", k.split(".")[-1]):
            pb = prev[1].split()[-1].upper()
            name = AVG_OF.get(pb, pb)
            nk = _col_key("", name + "_avg")
            if nk not in used:
                used.add(nk)
                new.append([nk, "%s AVG" % name])
                for st in rows:
                    if k in st:
                        st[nk] = st[k]
                prev = (k, lab)
                continue
        new.append([k, lab])
        m = re.match(r"^([0-9A-Za-z]+)-([0-9A-Za-z]+)$", lab.split()[-1] if lab else "")
        if m:
            a, b = m.group(1), m.group(2)
            pair = (a.upper() + "A" == b.upper() or (b.upper().endswith("A") and a.upper().endswith(b.upper()[:-1])))
            parts = [(_col_key("", a + "m"), a + " made"), (_col_key("", a + "a"), a + " attempts")] if pair \
                else [(_col_key("", a), a), (_col_key("", b), b)]
            if not any(pk in used for pk, _ in parts):
                vals = [st.get(k, "") for st in rows]
                if any(re.match(r"^\d+-\d+$", v or "") for v in vals):
                    for pk, pl in parts:
                        used.add(pk)
                        new.append([pk, pl])
                    for st in rows:
                        mm = re.match(r"^(\d+)-(\d+)$", st.get(k, "") or "")
                        if mm:
                            st[parts[0][0]], st[parts[1][0]] = mm.group(1), mm.group(2)
        prev = (k, lab)
    d["columns"] = new
    return d


def season_row(feed, p):
    ss = SEASON.get("U" if p["side"] == feed["u"] else "O")
    if not ss:
        return None
    nk = lambda x: str(x or "").lstrip("0") or "0"
    rows = [r for r in ss["players"] if nk(r["num"]) == nk(p["num"])]
    if len(rows) > 1:
        want = _name_key(p["id"].get("NAME", ""))
        rows = [r for r in rows if _name_key(r["name"]) == want] or rows
    return rows[0] if rows else None


def season_value(feed, p, key):
    r = season_row(feed, p) if p else None
    return (r["stats"].get(key, "") if r else "")


def season_columns():
    out, seen = [], set()
    for sd in ("U", "O"):
        for k, l in (SEASON.get(sd) or {}).get("columns", []):
            if k not in seen:
                seen.add(k)
                out.append([k, l])
    return out


def load_season():
    try:
        with open(SEASON_FILE) as f:
            d = json.load(f)
        for k in ("U", "O"):
            SEASON[k] = d.get(k)
    except Exception:
        pass


def save_season():
    os.makedirs(HOME, exist_ok=True)
    tmp = SEASON_FILE + ".tmp"
    with open(tmp, "w") as f:
        f.write(json.dumps(SEASON))
        f.flush()
        fullsync(f.fileno())
    os.replace(tmp, SEASON_FILE)


# ======================================================================
#  WEB IMPORT  (SIDEARM team sites: season stats tables + roster headshots)
#  Pure standard library. Pages are the public ones a browser sees:
#    https://<team site>/sports/<sport>/stats[/<season>]   and   .../roster
# ======================================================================
from html.parser import HTMLParser
import html as _html

WEB_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 "
          "(KHTML, like Gecko) Version/17.0 Safari/605.1.15")

# Athletics sites (checked 2026-11) so the app can suggest the opponent's page from the feed's team name.
# Longest / most specific names first ("northern british columbia" before "british columbia").
TEAM_SITES = [
    ("northern british columbia", "unbctimberwolves.com"), ("okanagan", "goheat.ca"), ("fraser valley", "gocascades.ca"),
    ("british columbia", "gothunderbirds.ca"), ("thompson rivers", "gowolfpack.ca"), ("mount royal", "mrucougars.com"),
    ("calgary", "godinos.com"), ("manitoba", "gobisons.ca"), ("saskatchewan", "huskies.usask.ca"),
    ("winnipeg", "wesmen.ca"), ("brandon", "gobobcats.ca"), ("regina", "cougarsandrams.com"),
    ("victoria", "govikesgo.com"), ("macewan", "macewangriffins.ca"),
]
# sidearmstats feed path piece -> sport part of the team-site URL
FEED_SPORTS = {"mvball": "mens-volleyball", "wvball": "womens-volleyball", "mbball": "mens-basketball",
               "wbball": "womens-basketball", "msoc": "mens-soccer", "wsoc": "womens-soccer",
               "mhockey": "mens-ice-hockey", "whockey": "womens-ice-hockey"}
WEB_ALIASES = {"recept.re": "serve.re"}       # the PDF parser files reception errors under Serve


def web_get(url, timeout=20, limit=30 * 1024 * 1024):
    req = urllib.request.Request(url, headers={"User-Agent": WEB_UA, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(limit), r.geturl()


def web_text(url):
    try:
        data, final = web_get(url)
    except urllib.error.HTTPError as e:
        raise ValueError("The site answered with error %s for %s" % (e.code, url))
    except Exception as e:
        raise ValueError("Couldn't open %s (%s). Check the link and the internet connection." % (url, getattr(e, "reason", e)))
    return data.decode("utf-8", "replace"), final


def suggest_site(name, feed_url):
    """Best guess at a team's roster page, from its name and the sport in our feed URL ('' if unknown)."""
    n = (name or "").lower()
    site = next((s for k, s in TEAM_SITES if k in n), "")
    sport = next((v for k, v in FEED_SPORTS.items() if "/%s/" % k in (feed_url or "").lower()), "")
    return "https://%s/sports/%s/roster" % (site, sport) if site and sport else ""


def sport_urls(url):
    """Any page of a team's sport section -> (roster url, stats url)."""
    url = (url or "").strip()
    if not url:
        raise ValueError("Paste a link to the team's roster or stats page first.")
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    u = urllib.parse.urlparse(url)
    m = re.match(r"^(/sports/[^/]+)(?:/(roster|stats|schedule|coaches|news)(/[^/]+)?)?/?$", u.path)
    if not m:
        raise ValueError("That doesn't look like a team page. Paste the team's roster or stats link, "
                         "for example https://gocascades.ca/sports/mens-volleyball/roster")
    base = "%s://%s%s" % (u.scheme, u.netloc, m.group(1))
    kind, season = m.group(2), m.group(3) or ""
    return base + "/roster" + (season if kind == "roster" else ""), base + "/stats" + (season if kind == "stats" else "")


class _Tables(HTMLParser):
    """Collects every <table>: caption, header rows and body/foot rows of cells (text, first link text, spans)."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables, self.stack, self.cell, self.sect, self.in_a, self.in_cap = [], [], None, "tbody", 0, False
        self.inner = []                  # open tags inside the current cell: True = hidden (aria-hidden, mobile-only copy)

    VOID = {"br", "img", "input", "meta", "link", "hr", "wbr", "source"}

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if self.cell is not None and tag not in ("td", "th", "tr", "table") and tag not in self.VOID:
            self.inner.append(a.get("aria-hidden") == "true" or "hide-on-large" in (a.get("class") or "").split())
        if tag == "table":
            self.stack.append({"caption": "", "head": [], "body": [], "foot": []})
        elif not self.stack:
            return
        elif tag == "caption":
            self.in_cap = True
        elif tag in ("thead", "tbody", "tfoot"):
            self.sect = tag
        elif tag == "tr":
            self.stack[-1][{"thead": "head", "tfoot": "foot"}.get(self.sect, "body")].append([])
        elif tag in ("td", "th"):
            def n(k):
                try:
                    return max(1, int(a.get(k) or 1))
                except ValueError:
                    return 1
            self.inner = []
            self.cell = {"text": "", "link": None, "cs": n("colspan"), "rs": n("rowspan"), "th": tag == "th",
                         "hidden": a.get("aria-hidden") == "true" or a.get("data-label") == "BIO"}
        elif tag == "a" and self.cell is not None:
            self.in_a += 1
            if self.cell["link"] is None:
                self.cell["link"] = ""
        elif tag == "br" and self.cell is not None:
            self.cell["text"] += " "

    def handle_endtag(self, tag):
        if self.cell is not None and tag not in ("td", "th", "tr", "table") and tag not in self.VOID and self.inner:
            self.inner.pop()
        if not self.stack:
            return
        if tag == "caption":
            self.in_cap = False
        elif tag in ("td", "th") and self.cell is not None:
            t = self.stack[-1]
            rows = t[{"thead": "head", "tfoot": "foot"}.get(self.sect, "body")]
            if not rows:
                rows.append([])
            c = self.cell
            c["text"] = re.sub(r"\s+", " ", c["text"]).strip()
            c["link"] = re.sub(r"\s+", " ", c["link"]).strip() if c["link"] else c["link"]
            rows[-1].append(c)
            self.cell = None
        elif tag == "a" and self.in_a:
            self.in_a -= 1
        elif tag == "table":
            t = self.stack.pop()
            if t["head"] and not t["head"][0] and len(t["head"]) == 1:
                t["head"] = []
            if not t["head"] and t["body"] and t["body"][0] and all(c.get("th") for c in t["body"][0]):
                t["head"] = [t["body"].pop(0)]
            self.tables.append(t)
            self.sect = "tbody"

    def handle_data(self, d):
        if self.cell is not None and any(self.inner):
            return
        if self.cell is not None:
            self.cell["text"] += d
            if self.in_a:
                self.cell["link"] = (self.cell["link"] or "") + d
        elif self.in_cap and self.stack:
            self.stack[-1]["caption"] += d


def _header_columns(head):
    """Header rows (with colspan/rowspan) -> one (group, label, hidden) per column."""
    grid = []
    for r, row in enumerate(head):
        while len(grid) <= r:
            grid.append([])
        col = 0
        for c in row:
            while col < len(grid[r]) and grid[r][col] is not None:
                col += 1
            for dr in range(c["rs"]):
                while len(grid) <= r + dr:
                    grid.append([])
                g = grid[r + dr]
                while len(g) < col + c["cs"]:
                    g.append(None)
                for dc in range(c["cs"]):
                    g[col + dc] = (c, dr == c["rs"] - 1)
            col += c["cs"]
    width = max((len(g) for g in grid), default=0)
    out = []
    for col in range(width):
        cells = [g[col][0] for g in grid if col < len(g) and g[col]]
        label = cells[-1] if cells else None
        group = next((c for c in cells[:-1] if c is not label), None)
        out.append(((group["text"] if group else "").strip(), (label["text"] if label else "").strip(),
                    bool(label and label["hidden"])))
    return out


def _web_val(t):
    t = (t or "").replace("\xa0", " ").strip()
    return "" if t in ("-", "--", "\u2013") else t


def parse_season_html(text, url=""):
    """SIDEARM cumulative stats page -> the same dict parse_season_pdf returns (so PS: keys match)."""
    p = _Tables()
    p.feed(text)
    tables = [t for t in p.tables if t["head"] and "conference" not in t["caption"].lower()]
    indiv = [t for t in tables if "individual" in t["caption"].lower()]   # volleyball "Individual Overall …", basketball "Overall Individual …"
    tables = indiv or tables
    out = {"title": "", "asof": time.strftime("%b %d, %Y").replace(" 0", " "), "record": "", "columns": [], "players": [],
           "summary": {}, "source": "web", "url": url}
    m = re.search(r"<title>\s*(.*?)\s*</title>", text, re.S | re.I)
    if m:
        out["title"] = _html.unescape(re.sub(r"\s+", " ", m.group(1))).strip()
    m = re.search(r"Team\s*\((\d+-\d+(?:-\d+)?)", text)
    if m:
        out["record"] = m.group(1)
    seen, merged = set(), {}
    for t in tables:
        cols = _header_columns(t["head"])
        labels = [c[1].lower().strip(".") for c in cols]
        if not (("#" in labels or "no" in labels) and ("player" in labels or "name" in labels)):
            continue
        i_num = labels.index("#") if "#" in labels else labels.index("no")
        i_name = labels.index("player") if "player" in labels else labels.index("name")
        stat_cols = []
        per_game = bool(re.search(r"average|per game", t["caption"], re.I))   # e.g. basketball "Individual Player Averages"
        for i, (grp, lab, hid) in enumerate(cols):
            if i in (i_num, i_name) or hid or not lab or lab.lower() in ("bio link", "bio"):
                continue
            if per_game and not grp:
                if lab.upper() == "GP":
                    continue                                   # same as the totals table
                grp = "Avg"
            key = _col_key(grp, lab)
            stat_cols.append((i, key, ("%s %s" % (grp.title(), lab)).strip()))
            if key not in seen:
                seen.add(key)
                out["columns"].append([key, ("%s %s" % (grp.title(), lab)).strip()])
        if not stat_cols:
            continue

        def cell(row, i):
            return row[i] if i < len(row) else {"text": "", "link": None}
        for row in t["body"]:
            if len(row) < 3:
                continue
            num = cell(row, i_num)["text"].strip()
            nc = cell(row, i_name)
            name = (nc["link"] or nc["text"]).strip()
            if nc["link"] is None and num and name.endswith(" " + num):
                name = name[: -len(num) - 1]
            if not name or num.upper() == "TM" or name.lower() in ("team", "totals", "total"):
                continue
            stats = {k: _web_val(cell(row, i)["text"]) for i, k, _l in stat_cols}
            r = merged.setdefault((num, name), {"num": num, "name": name, "stats": {}})
            r["stats"].update(stats)
        for row in t["foot"]:
            texts = [c["text"] for c in row]
            lab = next((x for x in texts if x and not _NUM_RE.match(x)), "").lower()
            if lab in ("total", "totals", "opponents", "opponent"):
                off = len(cols) - len(row)               # foot rows sometimes merge '#' and 'Player'
                vals = {k: _web_val(row[i - off]["text"]) for i, k, _l in stat_cols if 0 <= i - off < len(row)}
                out["summary"].setdefault("total" if lab.startswith("total") else "opponents", {}).update(vals)
    out["players"] = list(merged.values())
    for r in out["players"]:
        for a, b in WEB_ALIASES.items():
            if a in r["stats"] and b not in r["stats"]:
                r["stats"][b] = r["stats"][a]
    if not out["players"]:
        raise ValueError("I couldn't find a player stats table on that page. Use the team's Stats page "
                         "(e.g. .../sports/mens-volleyball/stats/2026).")
    out["checks"] = season_checks(out)
    return out


def season_checks(d):
    """Spot obvious mistakes in season numbers (volleyball formulas). Returns plain-language warnings."""
    def f(r, k):
        try:
            return float(str(r["stats"].get(k, "")).replace(",", ""))
        except ValueError:
            return None
    warn, nums = [], {}
    for r in d.get("players", []):
        who = "#%s %s" % (r["num"], r["name"])
        nums.setdefault(r["num"], []).append(r["name"])
        k, e, ta, pct = (f(r, x) for x in ("attack.k", "attack.e", "attack.ta", "attack.pct"))
        if None not in (k, e, ta, pct) and ta > 0 and abs((k - e) / ta - pct) > 0.0015:
            warn.append("%s: hitting %% is %s but (K - E) / TA = %.3f" % (who, r["stats"]["attack.pct"], (k - e) / ta))
        if None not in (k, e, ta) and k + e > ta:
            warn.append("%s: kills + errors (%g) is more than attempts (%g)" % (who, k + e, ta))
        bs, ba, blk = f(r, "block.bs"), f(r, "block.ba"), f(r, "block.blk")
        if None not in (bs, ba, blk) and abs(bs + ba - blk) > 0.01:
            warn.append("%s: blocks %s but solo + assists = %g" % (who, r["stats"]["block.blk"], bs + ba))
        sa, pts = f(r, "serve.sa"), f(r, "pts")
        if None not in (k, sa, bs, ba, pts) and abs(k + sa + bs + ba / 2 - pts) > 0.01:
            warn.append("%s: points %s but kills + aces + blocks = %g" % (who, r["stats"]["pts"], k + sa + bs + ba / 2))
        for a, b, p in (("fgm", "fga", "fgpct"), ("3fgm", "3fga", "3fgpct"), ("ftm", "fta", "ftpct")):
            mk, at, pc = f(r, a), f(r, b), f(r, p)
            if None not in (mk, at, pc) and at > 0 and abs(mk / at - pc) > 0.0015:
                warn.append("%s: %s is %s but %g / %g = %.3f" % (who, p.replace("pct", "%").upper(), r["stats"][p], mk, at, mk / at))
        o, de, tot = f(r, "off"), f(r, "def"), f(r, "tot")
        if None not in (o, de, tot) and abs(o + de - tot) > 0.01:
            warn.append("%s: rebounds %g but offensive + defensive = %g" % (who, tot, o + de))
        fg, f3, ft, tp = f(r, "fgm"), f(r, "3fgm"), f(r, "ftm"), f(r, "pts")
        if None not in (fg, f3, ft, tp) and r["stats"].get("fg_fga") is not None and abs(2 * fg + f3 + ft - tp) > 0.01:
            warn.append("%s: points %g but 2 x FG + 3FG + FT = %g" % (who, tp, 2 * fg + f3 + ft))
    import difflib
    for n, names in nums.items():
        if len(names) > 1:
            a, b = (re.sub(r"[^a-z]", "", x.lower()) for x in names[:2])
            if a == b or difflib.SequenceMatcher(None, a, b).ratio() > 0.8:
                warn.append("Jersey #%s is listed twice as %s - probably ONE player with a misspelled name, so their "
                            "season totals are split between the two rows" % (n, " and ".join(names)))
            else:
                warn.append("Jersey #%s is used by %s - the graphic picks by name when it can" % (n, " and ".join(names)))
    return warn


def parse_roster_html(text, base_url):
    """SIDEARM roster page -> [{"num","name","img"}] (img = absolute URL of the original photo, or '')."""
    out = []
    for b in re.split(r'<li[^>]+class="sidearm-roster-player"', text)[1:]:
        num = re.search(r'sidearm-roster-player-jersey-number"[^>]*>\s*([^<]*?)\s*<', b)
        name = re.search(r'<h3[^>]*>\s*<a[^>]*>(.*?)</a>', b, re.S) or re.search(r'aria-label="([^"]+?) - View (?:Profile|Full Bio)"', b)
        img = re.search(r'sidearm-roster-player-image.*?<img[^>]+?(?:data-src|src)="([^"]+)"', b, re.S)
        nm = _html.unescape(re.sub(r"<[^>]+>|\s+", " ", name.group(1))).strip() if name else ""
        out.append({"num": num.group(1).strip() if num else "", "name": re.sub(r"\s+", " ", nm),
                    "img": urllib.parse.urljoin(base_url, _html.unescape(img.group(1)).split("?")[0]) if img else ""})
    if not out:                          # other layouts: schema.org people (name + photo) + a numbered roster table
        people = []
        for m in re.finditer(r'"@type":"Person".*?"url":"([^"]+)".*?"name":"([^"]+)"', text):
            people.append((m.group(2), m.group(1)))
        p = _Tables()
        p.feed(text)
        num_of = {}
        for t in p.tables:
            cols = [c[1].lower().strip(".") for c in _header_columns(t["head"])] if t["head"] else []
            if ("#" in cols or "no" in cols) and ("name" in cols or "player" in cols):
                i, j = cols.index("#") if "#" in cols else cols.index("no"), cols.index("name") if "name" in cols else cols.index("player")
                for row in t["body"]:
                    if max(i, j) < len(row):
                        num_of[_name_key(row[j]["link"] or row[j]["text"])] = row[i]["text"].strip()
        out = [{"num": num_of.get(_name_key(n), ""), "name": n, "img": urllib.parse.urljoin(base_url, u.split("?")[0])} for n, u in people]
    return out


def _no_photo(url):
    u = url.lower()
    return not u or any(x in u for x in ("/defaults/", "default_", "no_image", "noimage", "silhouette", "placeholder", "headshot_default"))


def fetch_headshots(url, folder, replace=False, max_px=1400):
    """Download every roster photo to <folder>/<jersey>.jpg. Existing photos are kept unless replace=True
    (then the old file is moved to <folder>/_replaced/). Returns a summary dict."""
    roster_url, _s = sport_urls(url)
    text, final = web_text(roster_url)
    players = parse_roster_html(text, final)
    if not players:
        raise ValueError("I couldn't find any players on %s. Is it the team's roster page?" % roster_url)
    os.makedirs(folder, exist_ok=True)
    saved, kept, missing, failed = [], [], [], []
    for p in players:
        num = re.sub(r"[^0-9A-Za-z]", "", p["num"])
        who = ("#%s %s" % (num, p["name"])).strip()
        if not num:
            missing.append("%s (no jersey number)" % p["name"])
            continue
        if _no_photo(p["img"]):
            missing.append(who)
            continue
        have = [os.path.join(folder, num + e) for e in IMG_EXT + tuple(x.upper() for x in IMG_EXT)
                if os.path.isfile(os.path.join(folder, num + e))]
        if have and not replace:
            kept.append(who)
            continue
        img = None
        for src in (p["img"] + "?width=1000&quality=90", p["img"]):      # resized copy first, then the original
            try:
                data, _u = web_get(src, timeout=25)
                img = Image.open(io.BytesIO(data))
                img.load()
                break
            except Exception:
                img = None
        if img is None:
            failed.append(who)
            continue
        img = ImageOps.exif_transpose(img).convert("RGB")
        if max(img.size) > max_px:
            img.thumbnail((max_px, max_px), Image.LANCZOS)
        if have:
            old = os.path.join(folder, "_replaced")
            os.makedirs(old, exist_ok=True)
            for h in have:
                shutil.move(h, os.path.join(old, "%s-%s%s" % (num, time.strftime("%Y%m%d-%H%M%S"), os.path.splitext(h)[1])))
        dest = os.path.join(folder, num + ".jpg")
        img.save(dest + ".tmp", format="JPEG", quality=92)
        os.replace(dest + ".tmp", dest)
        saved.append(who)
    return {"roster": roster_url, "folder": folder, "saved": saved, "kept": kept, "missing": missing, "failed": failed}


# ======================================================================
#  HEADSHOT CROPPING  (edits the photo files; the untouched original is kept in <folder>/_original/)
# ======================================================================
def hs_file(hs_dir, rel):
    """Safe path of a headshot inside hs_dir (no escaping the folder, images only)."""
    base = os.path.realpath(hs_dir)
    p = os.path.realpath(os.path.join(base, rel or ""))
    if not p.startswith(base + os.sep) or os.path.splitext(p)[1].lower() not in IMG_EXT or not os.path.isfile(p):
        raise ValueError("No such headshot: %s" % rel)
    return p


def _crops_file(p):
    return os.path.join(os.path.dirname(p), "_original", "crops.json")


def _read_crops(p):
    try:
        with open(_crops_file(p)) as f:
            return json.load(f)
    except Exception:
        return {}


def list_headshots(hs_dir):
    """[{"folder": "UFV" ('' = main folder), "files": [{"f": rel path, "name", "crop": [x,y,w,h] fractions or None, "v": mtime}]}]"""
    out = []
    if not os.path.isdir(hs_dir):
        return out
    subs = [""] + sorted(d for d in os.listdir(hs_dir) if os.path.isdir(os.path.join(hs_dir, d)) and not d.startswith(("_", ".")))
    for sub in subs:
        d = os.path.join(hs_dir, sub)
        files = [f for f in os.listdir(d) if os.path.splitext(f)[1].lower() in IMG_EXT and not f.startswith(".")]
        if not files:
            continue
        crops = _read_crops(os.path.join(d, "x.jpg"))
        files.sort(key=lambda f: (0, int(os.path.splitext(f)[0])) if os.path.splitext(f)[0].isdigit() else (1, f.lower()))
        out.append({"folder": sub, "files": [{"f": os.path.join(sub, f) if sub else f, "name": os.path.splitext(f)[0],
                                              "crop": crops.get(f), "v": int(_mtime(os.path.join(d, f))),
                                              "cut": f.lower().endswith(".png") and _cutout_ok(os.path.join(d, f))} for f in files],
                    "with_bg": os.path.isdir(os.path.join(d, "_with_background"))})
    return out


def headshot_image(hs_dir, rel, size=0, original=False):
    """JPEG bytes of a headshot (optionally its original and/or shrunk to fit size x size)."""
    p = hs_file(hs_dir, rel)
    o = os.path.join(os.path.dirname(p), "_original", os.path.basename(p))
    with Image.open(o if original and os.path.isfile(o) else p) as f:
        im = ImageOps.exif_transpose(f)
        im.load()
    if im.mode in ("RGBA", "LA", "P"):                    # cut-outs: show on light grey, not black
        im = im.convert("RGBA")
        bg = Image.new("RGBA", im.size, (214, 218, 224, 255))
        bg.alpha_composite(im)
        im = bg
    im = im.convert("RGB")
    if size:
        im.thumbnail((size, size), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=88)
    return buf.getvalue()


def crop_headshot(hs_dir, rel, box=None):
    """Crop a headshot to box = [x, y, w, h] (fractions of the ORIGINAL picture), or box=None to restore the original.
    The first crop moves the untouched file to _original/, so re-cropping always starts from the full photo."""
    p = hs_file(hs_dir, rel)
    od = os.path.join(os.path.dirname(p), "_original")
    orig = os.path.join(od, os.path.basename(p))
    crops = _read_crops(p)
    name = os.path.basename(p)
    if box is None:
        if os.path.isfile(orig):
            os.replace(orig, p)
        crops.pop(name, None)
    else:
        x, y, w, h = (max(0.0, min(1.0, float(v))) for v in box)
        w, h = min(w, 1 - x), min(h, 1 - y)
        if w < 0.02 or h < 0.02:
            raise ValueError("That crop is too small.")
        os.makedirs(od, exist_ok=True)
        if not os.path.isfile(orig):
            shutil.copy2(p, orig)
        with Image.open(orig) as f:
            im = ImageOps.exif_transpose(f)
            im.load()
        W, H = im.size
        im = im.crop((int(round(x * W)), int(round(y * H)), int(round((x + w) * W)), int(round((y + h) * H))))
        ext = os.path.splitext(p)[1].lower()
        tmp = p + ".tmp"
        if ext in (".jpg", ".jpeg"):
            im.convert("RGB").save(tmp, format="JPEG", quality=94)
        else:
            im.save(tmp, format=Image.registered_extensions().get(ext, "PNG"))
        os.replace(tmp, p)
        crops[name] = [round(x, 5), round(y, 5), round(w, 5), round(h, 5)]
    if os.path.isdir(od):
        tmp = _crops_file(p) + ".tmp"
        with open(tmp, "w") as f:
            json.dump(crops, f)
        os.replace(tmp, _crops_file(p))


# ======================================================================
#  PHOTOSHOP BACKGROUND REMOVAL  (Mac only; one batch, run before a show)
#  Photoshop is driven exactly like the old scripts that worked on the user's Mac: the JSX is passed to
#  osascript as an argument and sent with `tell application id "com.adobe.Photoshop" to do javascript`.
#  Never run during a live show: driving Photoshop once made the incoming NDI video stutter.
# ======================================================================
PS_BUNDLE_ID = "com.adobe.Photoshop"
PS_JSX = r"""
app.displayDialogs = DialogModes.NO;
var FILES = %(files)s, PROGRESS = %(progress)s;
function c(s) { return charIDToTypeID(s); }
function s(t) { return stringIDToTypeID(t); }
function hasMask() {
  try { var r = new ActionReference(); r.putProperty(c("Prpr"), s("hasUserMask"));
        r.putEnumerated(c("Lyr "), c("Ordn"), c("Trgt")); return executeActionGet(r).getBoolean(s("hasUserMask")); }
  catch (e) { return false; }
}
function cutOut() {
  try { executeAction(s("removeBackground"), undefined, DialogModes.NO); } catch (e) {}   // Properties > Remove Background
  if (hasMask()) return "remove background";
  var d = new ActionDescriptor(); d.putBoolean(s("sampleAllLayers"), false);
  executeAction(s("autoCutout"), d, DialogModes.NO);                                    // Select > Subject
  var m = new ActionDescriptor(); m.putClass(c("Nw  "), c("Chnl"));
  var r = new ActionReference(); r.putEnumerated(c("Chnl"), c("Chnl"), c("Msk ")); m.putReference(c("At  "), r);
  m.putEnumerated(c("Usng"), c("UsrM"), c("RvlS")); executeAction(c("Mk  "), m, DialogModes.NO);   // mask from selection
  return "select subject";
}
function note(i, msg) { var f = new File(PROGRESS); f.encoding = "UTF-8"; f.open("a"); f.writeln(i + "\t" + msg); f.close(); }
for (var i = 0; i < FILES.length; i++) {
  var doc = null;
  try {
    doc = app.open(new File(FILES[i][0]));
    if (doc.mode != DocumentMode.RGB) doc.changeMode(ChangeMode.RGB);
    if (doc.activeLayer.isBackgroundLayer) doc.activeLayer.isBackgroundLayer = false;
    var how = cutOut();
    var o = new PNGSaveOptions(); o.compression = 6;
    doc.saveAs(new File(FILES[i][1]), o, true, Extension.LOWERCASE);
    note(i, "ok " + how);
  } catch (e) { note(i, "error " + String(e).replace(/[\r\n\t]+/g, " ")); }
  try { if (doc) doc.close(SaveOptions.DONOTSAVECHANGES); } catch (e2) {}
}
"done";
"""


def _osascript():
    return os.environ.get("STATGFX_OSASCRIPT") or "osascript"       # tests point this at a fake


def _cutout_ok(path):
    """A usable cut-out: has transparency, but isn't (almost) all transparent."""
    try:
        with Image.open(path) as im:
            a = im.convert("RGBA").getchannel("A")
    except Exception:
        return False
    hist = a.histogram()
    n = sum(hist)
    clear, solid = sum(hist[:16]) / n, sum(hist[240:]) / n
    return 0.03 < clear < 0.97 and solid > 0.03


def is_cutout(path):
    return path.lower().endswith(".png") and _cutout_ok(path)


def bg_candidates(folder):
    """Photos in a team folder that still have their background."""
    out = []
    for f in sorted(os.listdir(folder)):
        p = os.path.join(folder, f)
        stem, ext = os.path.splitext(f)
        if os.path.isfile(p) and ext.lower() in IMG_EXT and not f.startswith(".") and stem.lower() != "default" \
                and not is_cutout(p):
            out.append(f)
    return out


def photoshop_explain(err):
    e = err or ""
    if "-1743" in e or "Not authorized" in e or "not allowed" in e.lower():
        return ("macOS blocked Stat Graphics from controlling Photoshop. Open System Settings > Privacy & Security > "
                "Automation, find Terminal (or Python) and switch on Adobe Photoshop, then try again.")
    if "-1728" in e or "Can't get application" in e or "-10814" in e or "Unable to find application" in e:
        return "Photoshop isn't installed on this Mac (or isn't the normal Adobe Photoshop app)."
    if "-1712" in e or "timed out" in e.lower():
        return "Photoshop took too long to answer. Close any open Photoshop dialog and try again."
    return "Photoshop error: " + e.strip()[:300]


def photoshop_cutout(folder, names, progress=None):
    """Run Photoshop's background removal on <folder>/<names>. Each result is checked, saved as <num>.png,
    and the photo with its background goes to <folder>/_with_background/. Returns {"done": [...], "failed": [...]}"""
    if sys.platform != "darwin" and not os.environ.get("STATGFX_OSASCRIPT"):
        raise ValueError("Background removal uses Photoshop on your Mac, so it only works there.")
    work = os.path.join(folder, "_bgwork")
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work)
    pairs = [[os.path.join(folder, n), os.path.join(work, os.path.splitext(n)[0] + ".png")] for n in names]
    prog = os.path.join(work, "progress.txt")
    open(prog, "w").close()
    jsx = PS_JSX % {"files": json.dumps(pairs), "progress": json.dumps(prog)}
    script = ('on run argv\n  set jsxCode to item 1 of argv\n'
              '  tell application id "%s"\n    with timeout of 3600 seconds\n      do javascript jsxCode\n'
              '    end timeout\n  end tell\nend run' % PS_BUNDLE_ID)
    import shlex
    proc = subprocess.Popen(shlex.split(_osascript()) + ["-e", script, jsx], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    limit, seen = time.time() + 120 + 40 * len(names), -1
    while proc.poll() is None:
        try:
            with open(prog, encoding="utf-8", errors="replace") as f:
                n = sum(1 for _ in f)
        except OSError:
            n = 0
        if n != seen and progress:
            progress(n, len(names))
        seen = n
        if time.time() > limit:
            proc.kill()
            break
        time.sleep(0.5)
    out, err = proc.communicate()
    try:
        with open(prog, encoding="utf-8", errors="replace") as f:
            lines = dict(l.rstrip("\n").split("\t", 1) for l in f if "\t" in l)
    except OSError:
        lines = {}
    if proc.returncode not in (0, None) and not lines:
        shutil.rmtree(work, ignore_errors=True)
        raise ValueError(photoshop_explain(err))
    done, failed = [], []
    keep = os.path.join(folder, "_with_background")
    for i, (src, dst) in enumerate(pairs):
        name = os.path.basename(src)
        msg = lines.get(str(i), "no answer from Photoshop")
        if not msg.startswith("ok") or not _cutout_ok(dst):
            failed.append("%s (%s)" % (name, msg if not msg.startswith("ok") else "the result didn't look right, kept the original"))
            continue
        os.makedirs(keep, exist_ok=True)
        stem = os.path.splitext(name)[0]
        for f in os.listdir(folder):                                  # every file for this number moves aside
            if os.path.splitext(f)[0] == stem and os.path.isfile(os.path.join(folder, f)):
                shutil.move(os.path.join(folder, f), os.path.join(keep, f))
        orig = os.path.join(folder, "_original", name)               # a crop's untouched original goes with it
        if os.path.isfile(orig):
            shutil.move(orig, os.path.join(keep, stem + ".uncropped" + os.path.splitext(name)[1]))
            crops = _read_crops(os.path.join(folder, name))
            if crops.pop(name, None) is not None:
                with open(_crops_file(os.path.join(folder, name)), "w") as f:
                    json.dump(crops, f)
        os.replace(dst, os.path.join(folder, stem + ".png"))
        done.append(stem)
    shutil.rmtree(work, ignore_errors=True)
    return {"done": done, "failed": failed}


def restore_backgrounds(folder):
    """Undo: put the photos with their background back (the cut-out PNGs are removed)."""
    keep = os.path.join(folder, "_with_background")
    if not os.path.isdir(keep):
        return 0
    n = 0
    for f in os.listdir(keep):
        if ".uncropped." in f:
            continue
        stem = os.path.splitext(f)[0]
        cut = os.path.join(folder, stem + ".png")
        if os.path.isfile(cut) and is_cutout(cut):
            os.remove(cut)
        shutil.move(os.path.join(keep, f), os.path.join(folder, f))
        n += 1
    for f in os.listdir(keep):                                       # uncropped originals: back to their own name
        stem = f.split(".uncropped.")[0]
        dst = os.path.join(folder, stem + os.path.splitext(f)[1])
        if os.path.isfile(dst):
            os.makedirs(os.path.join(folder, "_original"), exist_ok=True)
            shutil.move(os.path.join(keep, f), os.path.join(folder, "_original", stem + os.path.splitext(f)[1]))
    shutil.rmtree(keep, ignore_errors=True)
    return n


def value_for(feed, stat, spec):
    src, _, key = stat.partition(":")
    if src == "PS":                                   # season stats from an uploaded PDF
        return season_value(feed, get_player(feed, spec), key)
    if src == "G":
        return feed["game"].get(key, "")
    if src in ("U", "O", "H", "V"):
        return feed["teams"].get(team_side(feed, src), {}).get(key, "")
    if src == "PL":
        p = get_player(feed, spec)
        if not p:
            return ""
        m = re.match(r"^TOP(\d+)(_VAL|_NAME)?$", key)
        if m:                                           # "#N stat" of this player
            t = top_stats(feed, p)
            i = int(m.group(1)) - 1
            if i >= len(t):
                return ""
            label, val = t[i]
            return val if m.group(2) == "_VAL" else label if m.group(2) == "_NAME" else "%s %s" % (val, label)
        if key in p["id"]:
            return p["id"][key]
        return p["stats"].get(key, "0" if key in feed.get("pkeys", ()) else "")
    return ""


def sample_for(stat):
    key = stat.partition(":")[2]
    if stat.startswith("PL:") and key == "NAME":
        return "Player Name"
    if stat.startswith("PL:TOP"):
        return "Stat" if key.endswith("_NAME") else "00" if key.endswith("_VAL") else "00 Stat"
    return {"NAME": "TEAM", "CLOCK": "10:00", "PERIOD": "Q1", "LAST": "Lastname", "FIRST": "First",
            "INITIAL_LAST": "F. Lastname", "TITLE": "Away at Home"}.get(key, "00")


class CalcError(Exception):
    pass


class CalcZero(CalcError):             # divided by zero (e.g. before the first possession) -> shows "-"
    pass


class CalcEmpty(CalcError):            # nothing to show yet (e.g. no "last scorer" yet) -> shows nothing
    pass


_CALC_RE = re.compile(r"(\d+\.?\d*|\.\d+)|([A-Za-z]{1,2}:[A-Za-z0-9_.@]+)|([A-Za-z_]+)|(.)")


def calc_tokens(expr):
    out, pos, expr = [], 0, expr or ""
    while pos < len(expr):
        if expr[pos].isspace():
            pos += 1
            continue
        m = _CALC_RE.match(expr, pos)
        pos = m.end()
        num, ref, ident, op = m.groups()
        out.append(("n", float(num)) if num else ("r", ref) if ref else ("f", ident.lower()) if ident else ("o", op))
    return out


def calc_eval(expr, getv):
    """Tiny safe calculator: numbers, stat references like U:tp, + - * / ( ), min max abs round. No eval()."""
    toks, i = calc_tokens(expr), [0]
    if not toks:
        raise CalcError("type a formula, for example  U:tp / U:fga")

    def peek():
        return toks[i[0]] if i[0] < len(toks) else (None, None)

    def take():
        t = peek()
        i[0] += 1
        return t

    def expect(op):
        if take() != ("o", op):
            raise CalcError("expected '%s'" % op)

    def add():
        v = mul()
        while peek() in (("o", "+"), ("o", "-")):
            op = take()[1]
            r = mul()
            v = v + r if op == "+" else v - r
        return v

    def mul():
        v = neg()
        while peek() in (("o", "*"), ("o", "/")):
            op = take()[1]
            r = neg()
            if op == "*":
                v *= r
            elif r == 0:
                raise CalcZero("divides by zero")
            else:
                v /= r
        return v

    def neg():
        if peek() == ("o", "-"):
            take()
            return -neg()
        if peek() == ("o", "+"):
            take()
            return neg()
        return atom()

    def atom():
        k, v = take()
        if k == "n":
            return v
        if k == "r":
            return getv(v)
        if k == "f":
            if v not in ("min", "max", "abs", "round"):
                raise CalcError("unknown function '%s'" % v)
            expect("(")
            args = [add()]
            while peek() == ("o", ","):
                take()
                args.append(add())
            expect(")")
            if v == "abs":
                return abs(args[0])
            if v == "round":
                return round(args[0], int(args[1]) if len(args) > 1 else 0)
            return (min if v == "min" else max)(args)
        if (k, v) == ("o", "("):
            r = add()
            expect(")")
            return r
        raise CalcError("unexpected %s" % ("'%s'" % v if v is not None else "end of formula"))

    out = add()
    if i[0] < len(toks):
        raise CalcError("unexpected '%s'" % (toks[i[0]][1],))
    return out


def calc_ref_value(feed, ref, spec):
    src, _, key = ref.partition(":")
    src = src.upper()
    if src not in ("G", "U", "O", "H", "V", "PL", "PS"):
        raise CalcError("'%s' - start a stat with G: U: O: H: V: PL: or PS:" % ref)
    if src == "G":
        known = set(feed["game"]) | {k for k, _ in feed["catalog"]["game"]}
    elif src == "PL":
        known = {k for k, _ in feed["catalog"]["player"]} | set(feed.get("pkeys", ()))
        if not get_player(feed, spec):
            raise CalcEmpty("no player chosen yet for %s" % ref)
    elif src == "PS":
        known = {k for k, _ in season_columns()}
        if not known:
            raise CalcError("no season stats PDF has been uploaded yet")
        if not get_player(feed, spec):
            raise CalcEmpty("no player chosen yet for %s" % ref)
    else:
        known = set(feed["teams"].get(team_side(feed, src), {})) | {k for k, _ in feed["catalog"]["team"]}
    if key not in known:                                   # allow different capitalisation
        hit = next((k for k in known if k.lower() == key.lower()), None)
        if hit is None:
            raise CalcError("this feed has no stat '%s'" % ref)
        key = hit
    raw = str(value_for(feed, "%s:%s" % (src, key), spec) or "").strip().replace("%", "")
    if raw == "":
        return 0.0
    try:
        return float(raw)
    except ValueError:
        raise CalcError("%s is text (%s), not a number" % (ref, raw))


def fmt_calc(v, it):
    if v != v or v in (float("inf"), float("-inf")):
        return "-"
    pct = it.get("calc_fmt") == "percent"
    if pct:
        v *= 100
    dec = str(it.get("decimals", "1"))
    out = ("%.2f" % v).rstrip("0").rstrip(".") if dec == "" else "%.*f" % (max(0, min(6, int(dec))), v)
    if out in ("-0", "-0.0", "-0.00"):
        out = out[1:]
    if it.get("lead0"):
        out = re.sub(r"^(-?)0\.", r"\1.", out)
    return out + ("%" if pct else "")


def calc_text(it, g, feed):
    """-> (text shown on the graphic, note shown in the editor)"""
    f = (it.get("formula") or "").strip()
    if not f:
        return "", "Type a formula, for example  U:tp / U:fga"
    if feed is None:
        return "00", ""
    spec = it.get("player") or g.get("player") or ""
    try:
        v = calc_eval(f, lambda ref: calc_ref_value(feed, ref, spec))
    except CalcEmpty as e:
        return "", str(e)
    except CalcZero:
        return "-", "Divides by zero right now, so the graphic shows -"
    except CalcError as e:
        return "-", "Formula problem: %s" % e
    out = fmt_calc(v, it)
    return out, "Result right now: " + out


def item_core(it, g, feed):
    """The item's value on its own (no prefix/suffix/case)."""
    st = it.get("stat", "")
    if st == "CUSTOM":
        core = it.get("text", "")
    elif st == "CALC":
        core = calc_text(it, g, feed)[0]
    elif feed is None:
        core = sample_for(st)
    else:
        core = value_for(feed, st, it.get("player") or g.get("player") or "")
    return core


EMPTY_MARKS = ("", "-", "\u2013", "\u2014")

def is_hidden(it, g, feed):
    """Auto-hide: item.hide_when = "empty" (no value, or a dash) | "zero" (also 0, 0.0, .000, 0%).
    Never hides without live data, so the editor still shows placeholders."""
    hw = it.get("hide_when") or ""
    if not hw or feed is None or (it.get("kind") or "text") == "photo":
        return False
    core = str(item_core(it, g, feed)).strip()
    if core in EMPTY_MARKS:
        return True
    if hw == "zero":
        try:
            return float(core.replace(",", "").rstrip("%")) == 0
        except ValueError:
            return False
    return False


def item_text(it, g, feed):
    core = item_core(it, g, feed)
    s = "%s%s%s" % (it.get("prefix", ""), core, it.get("suffix", ""))
    c = it.get("case", "")
    return s.upper() if c == "upper" else s.lower() if c == "lower" else s.title() if c == "title" else s


# ======================================================================
#  RENDERING  (text + headshots, both with optional drop shadow)
# ======================================================================
FONT_EXT = (".ttf", ".otf", ".ttc")
IMG_EXT = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tif", ".tiff")
FONT_DIRS = ["/System/Library/Fonts", "/Library/Fonts", os.path.expanduser("~/Library/Fonts"),
             FONTS, "/usr/share/fonts"]
DEFAULT_FONTS = ["/System/Library/Fonts/Helvetica.ttc", "/System/Library/Fonts/Supplemental/Arial.ttf",
                 "/Library/Fonts/Arial.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]


def scan_fonts():
    found, seen = [], set()
    for base in FONT_DIRS:
        for root, _d, files in os.walk(base):
            for f in files:
                if f.lower().endswith(FONT_EXT) and not f.startswith(".") and "LastResort" not in f:
                    name = os.path.splitext(f)[0]
                    if name not in seen:
                        seen.add(name)
                        found.append({"name": name, "path": os.path.join(root, f)})
    return sorted(found, key=lambda x: x["name"].lower())


_font_cache = {}

def get_font(path, size):
    key = (path, size)
    if key in _font_cache:
        return _font_cache[key]
    font = None
    for cand in ([path] if path else []) + DEFAULT_FONTS:
        try:
            if cand and os.path.exists(cand):
                font = ImageFont.truetype(cand, size)
                break
        except Exception:
            continue
    if font is None:
        try:
            font = ImageFont.load_default(size)
        except TypeError:
            font = ImageFont.load_default()
    _font_cache[key] = font
    return font


def hex_rgb(s):
    s = (s or "#ffffff").lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    try:
        return tuple(int(s[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        return (255, 255, 255)


def shadow_params(it):
    def num(k, d, cast=float):
        try:
            return cast(it.get(k, d) or 0)
        except (TypeError, ValueError):
            return cast(d)
    return (bool(it.get("shadow")), int(num("sh_x", 10)), int(num("sh_y", 10)), max(0.0, num("sh_blur", 12)),
            max(0, min(40, int(num("sh_spread", 0)))), max(0.0, min(100.0, num("sh_opacity", 70))) / 100.0,
            hex_rgb(it.get("sh_color", "#000000")))


def blit(img, layer, ox, oy):
    """alpha-composite `layer` onto `img` at (ox, oy), clipping at the image edges."""
    x0, y0 = max(0, ox), max(0, oy)
    x1, y1 = min(img.width, ox + layer.width), min(img.height, oy + layer.height)
    if x1 > x0 and y1 > y0:
        img.alpha_composite(layer.crop((x0 - ox, y0 - oy, x1 - ox, y1 - oy)), (x0, y0))


def soft_shadow_layer(mask, blur, op, color):
    if blur:
        mask = mask.filter(ImageFilter.GaussianBlur(blur))
    if op < 1:
        mask = mask.point(lambda v: int(v * op))
    layer = Image.new("RGBA", mask.size, color + (0,))
    layer.putalpha(mask)
    return layer


_measure = ImageDraw.Draw(Image.new("L", (1, 1)))

def draw_text_item(img, it, g, feed):
    txt = item_text(it, g, feed)
    font = get_font(it.get("font") or "", max(4, int(it.get("size", 300))))
    anchor = {"left": "lm", "center": "mm", "right": "rm"}.get(it.get("align", "center"), "mm")
    sw = max(0, int(it.get("stroke", 0) or 0))
    pos = (int(it.get("x", 0)), int(it.get("y", 0)))
    fill = hex_rgb(it.get("color"))
    sfill = hex_rgb(it.get("stroke_color")) if sw else fill
    x0, y0, x1, y1 = [int(v) for v in _measure.textbbox(pos, txt or "0000", font=font, anchor=anchor, stroke_width=sw)]
    box = [x0, y0, x1, y1]
    if not txt:
        return box
    sh, dx, dy, blur, spread, op, scol = shadow_params(it)
    pad = sw + 4 + ((int(blur * 3) + spread + abs(dx) + abs(dy)) if sh else 0)
    rx0, ry0 = max(0, x0 - pad), max(0, y0 - pad)
    rx1, ry1 = min(img.width, x1 + pad), min(img.height, y1 + pad)
    if rx1 <= rx0 or ry1 <= ry0:
        return box
    w, h = rx1 - rx0, ry1 - ry0                    # only the area around the text is processed
    lp = (pos[0] - rx0, pos[1] - ry0)
    if sh and op > 0:
        mask = Image.new("L", (w, h), 0)
        ImageDraw.Draw(mask).text((lp[0] + dx, lp[1] + dy), txt, font=font, anchor=anchor, fill=255,
                                  stroke_width=sw + spread, stroke_fill=255)
        img.alpha_composite(soft_shadow_layer(mask, blur, op, scol), (rx0, ry0))
    layer = Image.new("RGBA", (w, h), sfill + (0,))   # tinted with the edge colour -> no dark/white fringes
    ImageDraw.Draw(layer).text(lp, txt, font=font, anchor=anchor, fill=fill + (255,),
                               stroke_width=sw, stroke_fill=sfill + (255,))
    img.alpha_composite(layer, (rx0, ry0))
    return box


def opp_photo_dir(feed, hs_dir, opp_dir=""):
    """Folder the opponent's photos come from: the chosen folder (Settings), else <headshots>/<their team ID>."""
    if opp_dir:
        return opp_dir if os.path.isabs(opp_dir) else os.path.join(hs_dir, opp_dir)
    side = "V" if feed["u"] == "H" else "H"
    tid = re.sub(r"[^A-Za-z0-9_-]+", "_", feed["teams"].get(side, {}).get("ID", ""))
    return os.path.join(hs_dir, tid) if tid else ""


def find_photo(p, feed, hs_dir, opp_dir=""):
    """<headshots>/<TEAMID>/13.png  first (opponent: the chosen opponent folder, if set);
    our own team may also use <headshots>/13.png; default.png last."""
    num, side = p["num"], p["side"]
    tid = re.sub(r"[^A-Za-z0-9_-]+", "_", feed["teams"].get(side, {}).get("ID", ""))
    dirs = [os.path.join(hs_dir, tid)] if tid else []
    if side != feed["u"] and opp_dir:
        dirs = [opp_photo_dir(feed, hs_dir, opp_dir)]
    if side == feed["u"]:
        dirs.append(hs_dir)
    names = list(dict.fromkeys([num, num.lstrip("0") or "0", num.zfill(2)]))
    for d in dirs:
        for n in names:
            for ext in IMG_EXT + tuple(e.upper() for e in IMG_EXT):
                f = os.path.join(d, n + ext)
                if os.path.isfile(f):
                    return f
    for ext in IMG_EXT + tuple(e.upper() for e in IMG_EXT):
        f = os.path.join(hs_dir, "default" + ext)
        if os.path.isfile(f):
            return f
    return None


def list_logos(d):
    try:
        return sorted(f for f in os.listdir(d) if os.path.splitext(f)[1].lower() in IMG_EXT and not f.startswith("."))
    except OSError:
        return []


def _norm(x):
    return re.sub(r"[^a-z0-9]+", "", (x or "").lower())


def auto_logo(which, feed, files):
    """Pick the logo file that belongs to the opponent (or us) by team id / name, e.g. BDN.png or brandon.png."""
    if not feed or not files:
        return None
    team = feed["teams"].get(team_side(feed, "U" if which == "our_logo" else "O"), {})
    tid, tname = _norm(team.get("ID")), _norm(team.get("NAME"))
    stems = [(f, _norm(os.path.splitext(f)[0])) for f in files]
    for f, st in stems:                                    # exact: BDN.png / Brandon_University.png
        if st and st in (tid, tname):
            return f
    for f, st in stems:                                    # brandon.png for "Brandon University"
        if len(st) >= 3 and tname and (st in tname or tname in st):
            return f
    for f, st in stems:                                    # BDN_logo.png
        if len(tid) >= 3 and tid in st:
            return f
    return None


def resolve_logo(which, feed, logos):
    """-> (file path or None, note for the editor)"""
    d = (logos or {}).get("dir") or LOGOS
    choice = (logos or {}).get(which) or "auto"
    who = "our" if which == "our_logo" else "opponent"
    if choice == "none":
        return None, "No %s logo selected." % who
    if choice != "auto":
        f = os.path.join(d, os.path.basename(choice))
        if os.path.isfile(f):
            return f, "Logo: " + os.path.basename(f)
        return None, "Logo file %s is missing from %s" % (choice, d)
    name = auto_logo(which, feed, list_logos(d))
    if name:
        return os.path.join(d, name), "Logo (auto): " + name
    return None, "No logo matched the %s team. Name a file after its team id or name, or pick one from the Opponent logo list." % who


def _mtime(path):
    try:
        return os.path.getmtime(path)
    except OSError:
        return 0


_tiles = {}

def build_tile(im, w, h, fit, focus, shape, radius, border, bcol, opacity, zoom=100, focus_x=50):
    """zoom (100-400 %) enlarges the picture inside its box; focus / focus_x (0-100 %) pick which part shows
    when it's bigger than the box (0 = top/left, 100 = bottom/right)."""
    sc = (min if fit == "contain" else max)(w / im.width, h / im.height) * (zoom / 100.0)
    nw, nh = max(1, int(round(im.width * sc))), max(1, int(round(im.height * sc)))
    im = im.resize((nw, nh), Image.LANCZOS)
    tile = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ox = (w - nw) // 2 if focus_x == 50 or nw <= w else int((w - nw) * (focus_x / 100.0))
    oy = (h - nh) // 2 if (fit == "contain" and zoom == 100) or nh <= h else int((h - nh) * (focus / 100.0))
    tile.paste(im, (ox, oy))
    S = 4

    def shape_mask(inset):                           # supersampled -> smooth edges
        m = Image.new("L", (w * S, h * S), 0)
        box = [inset * S, inset * S, (w - inset) * S - 1, (h - inset) * S - 1]
        if box[2] > box[0] and box[3] > box[1]:
            d = ImageDraw.Draw(m)
            if shape == "circle":
                d.ellipse(box, fill=255)
            elif shape == "rounded":
                d.rounded_rectangle(box, radius=max(0, radius - inset) * S, fill=255)
            else:
                d.rectangle(box, fill=255)
        return m.resize((w, h), Image.LANCZOS)

    outer = shape_mask(0)
    alpha = ImageChops.multiply(tile.getchannel("A"), outer)
    if opacity < 1:
        alpha = alpha.point(lambda v: int(v * opacity))
    tile.putalpha(alpha)
    if border > 0:
        ring = ImageChops.subtract(outer, shape_mask(border))
        if opacity < 1:
            ring = ring.point(lambda v: int(v * opacity))
        rl = Image.new("RGBA", (w, h), bcol + (0,))
        rl.putalpha(ring)
        tile = Image.alpha_composite(tile, rl)
    return tile


def draw_photo_item(img, it, g, feed, hs_dir, preview, logos=None):
    def num(k, d, cast=int):
        try:
            return cast(float(it.get(k, d)))
        except (TypeError, ValueError):
            return cast(d)
    w, h = max(8, num("w", 600)), max(8, num("h", 600))
    cx, cy = num("x", 0), num("y", 0)
    x0, y0 = cx - w // 2, cy - h // 2
    box = [x0, y0, x0 + w, y0 + h]
    psrc = it.get("photo_src") or "player"
    pl = None
    if psrc in ("opp_logo", "our_logo"):
        path, note = resolve_logo(psrc, feed, logos)
        ph1, ph2 = "LOGO", "NO LOGO"
    else:
        spec = it.get("player") or g.get("player") or ""
        pl = get_player(feed, spec) if feed else None
        opp_dir = (logos or {}).get("opp_hs", "")
        path = find_photo(pl, feed, hs_dir, opp_dir) if pl else None
        if path:
            note = "Photo: " + os.path.relpath(path, hs_dir)
        elif pl:
            tid = re.sub(r"[^A-Za-z0-9_-]+", "_", feed["teams"].get(pl["side"], {}).get("ID", ""))
            where = hs_dir if pl["side"] == feed["u"] else opp_photo_dir(feed, hs_dir, opp_dir)
            note = "No photo found for #%s. Name it %s.png and put it in %s" % (pl["num"], pl["num"], where)
        else:
            note = "No player picked yet (or that player isn't in the feed)."
        ph1, ph2 = "#%s" % (pl["num"] if pl else "--"), "NO PHOTO"
    if not path and not preview:
        return box, note
    fit = it.get("fit", "cover")
    focus = max(0, min(100, num("focus", 30)))
    zoom = max(100, min(400, num("zoom", 100) or 100))
    focus_x = max(0, min(100, num("focus_x", 50)))
    shape = it.get("shape", "rounded")
    radius, border = max(0, num("radius", 40)), max(0, num("border", 0))
    bcol, opacity = hex_rgb(it.get("border_color", "#ffffff")), max(0, min(100, num("opacity", 100))) / 100.0
    key = (path, _mtime(path) if path else ph1, w, h, fit, focus, shape, radius, border,
           bcol, opacity, zoom, focus_x)
    tile = _tiles.get(key)
    if tile is None:
        if path:
            try:
                src = ImageOps.exif_transpose(Image.open(path)).convert("RGBA")
            except Exception as e:
                return box, "Could not read %s (%s)" % (os.path.basename(path), e)
        else:
            src = Image.new("RGBA", (w, h), (90, 96, 112, 255))
            d = ImageDraw.Draw(src)
            d.text((w // 2, h // 2 - h // 12), ph1, font=get_font("", max(10, h // 6)),
                   fill=(235, 235, 240, 255), anchor="mm")
            d.text((w // 2, h // 2 + h // 8), ph2, font=get_font("", max(8, h // 14)),
                   fill=(200, 204, 214, 255), anchor="mm")
        tile = build_tile(src, w, h, fit, focus, shape, radius, border, bcol, opacity, zoom, focus_x)
        if len(_tiles) > 80:
            _tiles.clear()
        _tiles[key] = tile
    sh, dx, dy, blur, spread, op, scol = shadow_params(it)
    if sh and op > 0:
        pad = int(blur * 3) + spread + abs(dx) + abs(dy) + 2
        mask = Image.new("L", (w + 2 * pad, h + 2 * pad), 0)
        mask.paste(tile.getchannel("A"), (pad + dx, pad + dy))
        if spread:
            mask = mask.filter(ImageFilter.MaxFilter(2 * spread + 1))
        blit(img, soft_shadow_layer(mask, blur, op, scol), x0 - pad, y0 - pad)
    blit(img, tile, x0, y0)
    return box, note


def render(g, feed, hs_dir, preview=False, logos=None):
    bg = g.get("background")
    path = os.path.join(ASSETS, os.path.basename(bg)) if bg else None
    if path and os.path.exists(path):
        img = Image.open(path).convert("RGBA")
    else:
        img = Image.new("RGBA", (1920, 1080), (0, 0, 0, 0))
    boxes, notes, hide_all = [], [], False
    for it in g.get("items", []):
        if (it.get("kind") or "text") == "photo":
            box, note = draw_photo_item(img, it, g, feed, hs_dir, preview, logos)
        else:
            note = calc_text(it, g, feed)[1] if it.get("stat") == "CALC" and feed is not None else ""
            if is_hidden(it, g, feed):
                hide_all = hide_all or bool(it.get("hide_graphic"))
                note = ("Hidden on air right now (no value)" + (" - whole graphic hidden" if it.get("hide_graphic") else "")
                        + (". " + note if note else ""))
                if preview:                       # editor: show where it is, faded, with a placeholder value
                    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
                    ph = dict(it, stat="CUSTOM", text=sample_for(it.get("stat", "")))
                    box = draw_text_item(layer, ph, g, feed)
                    layer.putalpha(layer.getchannel("A").point(lambda v: v * 35 // 100))
                    img.alpha_composite(layer)
                else:
                    box = [0, 0, 0, 0]
            else:
                box = draw_text_item(img, it, g, feed)
        boxes.append(box)
        notes.append(note)
    if hide_all and not preview:
        img = Image.new("RGBA", img.size, (0, 0, 0, 0))
    return img, boxes, notes


def slug(name):
    return re.sub(r"[^A-Za-z0-9_-]+", "_", name or "").strip("_") or "graphic"


def save_png(img, out_dir, rel):
    final = os.path.join(out_dir, rel + ".png")
    os.makedirs(os.path.dirname(final), exist_ok=True)
    tmp = final + ".tmp"
    img.save(tmp, format="PNG", compress_level=1)
    os.replace(tmp, final)          # atomic swap: players never see a half-written file


# ======================================================================
#  NDI OUTPUT  (needs the free NDI runtime: https://ndi.video/tools/  -> "NDI Tools")
# ======================================================================
import ctypes, ctypes.util, atexit


class _SendCreate(ctypes.Structure):
    _fields_ = [("p_ndi_name", ctypes.c_char_p), ("p_groups", ctypes.c_char_p),
                ("clock_video", ctypes.c_bool), ("clock_audio", ctypes.c_bool)]


class _VideoFrame(ctypes.Structure):
    _fields_ = [("xres", ctypes.c_int), ("yres", ctypes.c_int), ("FourCC", ctypes.c_int),
                ("frame_rate_N", ctypes.c_int), ("frame_rate_D", ctypes.c_int),
                ("picture_aspect_ratio", ctypes.c_float), ("frame_format_type", ctypes.c_int),
                ("timecode", ctypes.c_int64), ("p_data", ctypes.c_void_p),
                ("line_stride_in_bytes", ctypes.c_int), ("p_metadata", ctypes.c_char_p),
                ("timestamp", ctypes.c_int64)]


NDI_FOURCC_RGBA = 0x41424752            # 'R','G','B','A'
NDI_FORMAT_PROGRESSIVE = 1
NDI_TIMECODE_SYNTH = 0x7FFFFFFFFFFFFFFF


def _ndi_candidates():
    import glob
    out = [os.environ["NDI_LIB"]] if os.environ.get("NDI_LIB") else []
    for v in ("V6", "V5", "V4", "V3"):
        d = os.environ.get("NDI_RUNTIME_DIR_" + v)
        if d:
            out += [os.path.join(d, "libndi.dylib"), os.path.join(d, "libndi.so")]
    out += ["/usr/local/lib/libndi.dylib", "/opt/homebrew/lib/libndi.dylib",
            "/Library/NDI SDK for Apple/lib/macOS/libndi.dylib",
            "/Applications/NDI Video Monitor.app/Contents/Frameworks/libndi.dylib",
            "/Applications/NDI Screen Capture.app/Contents/Frameworks/libndi.dylib",
            "libndi.dylib", "libndi.so.6", "libndi.so.5", "libndi.so"]
    f = ctypes.util.find_library("ndi")
    if f:
        out.append(f)
    for pat in ("/Applications/*.app/Contents/Frameworks/libndi*.dylib", "/Applications/NDI*/**/libndi*.dylib",
                "/Applications/**/libndi*.dylib", "/Library/NDI*/**/libndi*.dylib", "/usr/local/lib/libndi*.dylib",
                "/opt/homebrew/lib/libndi*.dylib", os.path.expanduser("~/Library/**/libndi*.dylib")):
        try:
            out += sorted(glob.glob(pat, recursive=True))
        except Exception:
            pass
    return list(dict.fromkeys(out))


class NDIOut:
    """One NDI source per graphic that has its NDI switch on. The picture is re-sent a few times a
    second (receivers drop a source that goes quiet) and is only re-encoded when it changes."""
    FPS = 5

    def __init__(self):
        self.lock = threading.RLock()
        self.lib, self.error, self.tried = None, "", False
        self.src = {}                    # key -> {"name", "h" (sender), "arr", "w", "h_px"}
        self.thread = None
        atexit.register(self.close)

    def _load(self):
        if self.tried:
            return self.lib is not None
        self.tried = True
        last, found = "", []
        for path in _ndi_candidates():
            try:
                lib = ctypes.CDLL(path)
                lib.NDIlib_initialize.restype = ctypes.c_bool
                lib.NDIlib_send_create.restype = ctypes.c_void_p
                lib.NDIlib_send_create.argtypes = [ctypes.POINTER(_SendCreate)]
                lib.NDIlib_send_destroy.argtypes = [ctypes.c_void_p]
                lib.NDIlib_send_send_video_v2.argtypes = [ctypes.c_void_p, ctypes.POINTER(_VideoFrame)]
                if hasattr(lib, "NDIlib_send_get_no_connections"):
                    lib.NDIlib_send_get_no_connections.restype = ctypes.c_int
                    lib.NDIlib_send_get_no_connections.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
                if not lib.NDIlib_initialize():
                    self.error = "NDI could not start on this computer (unsupported CPU?)."
                    return False
                self.lib, self.error = lib, ""
                return True
            except OSError as e:
                if os.path.isabs(path) and os.path.exists(path):
                    found.append("%s: %s" % (path, str(e)[:160]))
                last = str(e)
            except AttributeError as e:
                found.append("%s is missing %s" % (path, e))
        if found:           # a library exists but would not load - say exactly why
            self.error = "Found NDI but could not use it - " + " | ".join(found[:2])
        else:
            self.error = "Could not find the NDI library (libndi.dylib). Install the free NDI Tools (ndi.video/tools) and restart this app."
        return False

    # ---- called by the render loop ----
    def set_frame(self, key, name, img):
        if not self._load():
            return
        im = img.convert("RGBA")
        data = im.tobytes()
        arr = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
        with self.lock:
            cur = self.src.get(key)
            if cur and cur["name"] != name:
                self._destroy(cur)
                cur = None
            if not cur:
                cfg = _SendCreate(name.encode("utf-8"), None, False, False)   # not clocked: we pace it ourselves
                h = self.lib.NDIlib_send_create(ctypes.byref(cfg))
                if not h:
                    self.error = "NDI refused to create the source '%s'." % name
                    return
                cur = self.src[key] = {"name": name, "h": h}
            cur.update(arr=arr, w=im.width, hpx=im.height)
            self.error = ""
        self._start()

    def sync(self, active):
        """active = {key: ndi name}. Anything else is switched off."""
        with self.lock:
            for key in list(self.src):
                if key not in active or self.src[key]["name"] != active[key]:
                    self._destroy(self.src.pop(key))

    def live(self):
        with self.lock:
            return sorted(v["name"] for v in self.src.values())

    # ---- internals ----
    def _destroy(self, s):
        try:
            self.lib.NDIlib_send_destroy(s["h"])
        except Exception:
            pass

    def _start(self):
        if self.thread is None:
            self.thread = threading.Thread(target=self._run, daemon=True)
            self.thread.start()

    def _run(self):
        period = 1.0 / self.FPS
        while True:
            t0 = time.time()
            with self.lock:
                for s in list(self.src.values()):
                    try:
                        if "arr" not in s:
                            continue
                        if hasattr(self.lib, "NDIlib_send_get_no_connections") and \
                                self.lib.NDIlib_send_get_no_connections(s["h"], 0) <= 0:
                            continue                     # nobody is watching -> no work
                        f = _VideoFrame(s["w"], s["hpx"], NDI_FOURCC_RGBA, self.FPS * 1000, 1000,
                                        float(s["w"]) / float(s["hpx"]), NDI_FORMAT_PROGRESSIVE,
                                        NDI_TIMECODE_SYNTH, ctypes.cast(s["arr"], ctypes.c_void_p),
                                        s["w"] * 4, None, 0)
                        self.lib.NDIlib_send_send_video_v2(s["h"], ctypes.byref(f))
                    except Exception as e:
                        self.error = "NDI send failed: %s" % e
            time.sleep(max(0.01, period - (time.time() - t0)))

    def close(self):
        with self.lock:
            for s in list(self.src.values()):
                self._destroy(s)
            self.src.clear()
            if self.lib is not None:
                try:
                    self.lib.NDIlib_destroy()
                except Exception:
                    pass
                self.lib, self.tried = None, True


# ======================================================================
#  PROJECT STORAGE
# ======================================================================
LEGACY = {"FG": "fg_ma", "FGM": "fgm", "FGPCT": "fgpct", "FG3": "fg3_ma", "FT": "ft_ma", "REB": "treb",
          "OREB": "oreb", "DREB": "dreb", "AST": "ast", "TO": "to", "STL": "stl", "BLK": "blk", "PF": "pf",
          "SHOTS": "shots.sh", "SOG": "shots.sog", "ASSISTS": "shots.a", "CORNERS": "lineprd.corners",
          "FOULS": "penalty.fouls", "OFFSIDES": "lineprd.offsides", "SAVES": "goalie.saves"}

def migrate(p):
    """Projects from v1 used fixed stat names; map them onto the discovered names."""
    for g in p.get("graphics", []):
        g.setdefault("player", "")
        for it in g.get("items", []):
            src, _, key = (it.get("stat") or "").partition(":")
            if src in ("U", "O", "H", "V"):
                if key in LEGACY:
                    it["stat"] = src + ":" + LEGACY[key]
                elif key in ("LEAD_NAME", "LEAD_PTS"):
                    it["stat"], it["player"] = ("PL:LAST" if key == "LEAD_NAME" else "PL:tp"), src + ":@tp"


def load_project():
    p = json.loads(json.dumps(DEFAULT))
    for path in (PROJECT, PROJECT + ".bak"):     # fall back to the previous copy if the main file is damaged
        try:
            with open(path) as f:
                p.update(json.load(f))
            break
        except FileNotFoundError:
            continue
        except Exception:                         # unreadable file: set it aside, never silently overwrite it
            try:
                shutil.copy2(path, path + ".corrupt-" + time.strftime("%Y%m%d-%H%M%S"))
            except OSError:
                pass
            continue
    if not p.get("graphics"):
        p["graphics"] = json.loads(json.dumps(DEFAULT["graphics"]))
    migrate(p)
    return p


def save_project(p):
    """Atomic + durable: write temp file, force it to disk, keep a .bak of the last version, swap in."""
    tmp = PROJECT + ".tmp"
    with open(tmp, "w") as f:
        f.write(json.dumps(p, indent=1))
        f.flush()
        fullsync(f.fileno())
    if os.path.exists(PROJECT):
        try:
            shutil.copy2(PROJECT, PROJECT + ".bak")
        except OSError:
            pass
    os.replace(tmp, PROJECT)
    try:
        fd = os.open(HOME, os.O_RDONLY)
        fullsync(fd)
        os.close(fd)
    except OSError:
        pass


def save_snapshot(feed):
    try:
        tmp = SNAPSHOT + ".tmp"
        with open(tmp, "w") as f:
            json.dump(feed, f)
        os.replace(tmp, SNAPSHOT)
    except OSError:
        pass


def load_snapshot():
    try:
        with open(SNAPSHOT) as f:
            return json.load(f)
    except Exception:
        return None


# ======================================================================
#  ENGINE  (fetch feed -> render changed graphics -> swap PNGs)
# ======================================================================
def numkey(p):
    return (0, int(p["num"])) if p["num"].isdigit() else (1, p["num"])


class Engine:
    def __init__(self):
        self.lock = threading.RLock()
        self.project = load_project()
        self.feed = load_snapshot()              # last known data, so menus work instantly after a restart
        self.stale = bool(self.feed)
        self.summary = ""
        self.fetch_error = self.render_error = ""
        self.last = ""
        self.sigs, self.written = {}, {}
        self.track = None                        # score-change tracker (see track_scores)
        self.score_n = 0                         # tracker: credited points so far (pop-up event key)
        self.score_prev = None                   # last score event key seen (None = baseline not taken yet)
        self.pop_t = {}                          # "A"/"H"/"V" -> time of the last credited point (pop-ups)
        self.pop_force = {}                      # graphic index -> time of a "Test now"
        self.pop_wake, self.pop_live = None, []
        self.job = None                          # background job shown in the UI (Photoshop background removal)
        self.wake = threading.Event()            # set by set_project: render now instead of after the 0.5 s tick
        self.ndi = NDIOut()
        load_season()
        self.want_fetch, self.dirty, self.next = True, True, 0
        self.fonts = scan_fonts()

    def fetch(self):
        req = urllib.request.Request(self.project["feed_url"], headers={"User-Agent": "Mozilla/5.0"})
        root = ET.fromstring(urllib.request.urlopen(req, timeout=10).read())
        feed = build_feed(root, self.project.get("our_team", ""))
        self.track_scores(feed)
        self.note_score(feed)
        ss = SEASON.get("U")
        if ss:                                           # let graphics show "as of" date / overall record
            feed["game"]["SEASON_ASOF"], feed["game"]["SEASON_RECORD"] = ss.get("asof", ""), ss.get("record", "")
            for k, lab in (("SEASON_ASOF", "Season stats: as of date"), ("SEASON_RECORD", "Season stats: overall record")):
                if k not in [c[0] for c in feed["catalog"]["game"]]:
                    feed["catalog"]["game"].append([k, lab])
        g, T = feed["game"], feed["teams"]
        v, h = T.get("V", {}), T.get("H", {})
        summary = "%s %s - %s %s  %s %s" % (v.get("NAME", ""), v.get("SCORE", ""), h.get("NAME", ""),
                                            h.get("SCORE", ""), g.get("PERIOD", ""), g.get("CLOCK", ""))
        if "POINTS" in v or "POINTS" in h:               # volleyball: points in this set + sets won
            summary = "%s %s - %s %s  %s  (sets %s-%s)" % (v.get("NAME", ""), v.get("POINTS", ""), h.get("NAME", ""),
                                                          h.get("POINTS", ""), g.get("PERIOD", ""),
                                                          v.get("SCORE", ""), h.get("SCORE", ""))
        with self.lock:
            self.feed, self.stale = feed, False
            self.summary, self.last = summary.strip(), time.strftime("%H:%M:%S")
        save_snapshot(feed)

    def note_score(self, feed):
        """Pop-ups: a NEW credited point (event key went up) starts the pop-up timers.
        The first look after launch / a feed change is only a baseline, and corrections never pop."""
        key, a = feed.get("score_key"), (feed.get("last_scorers") or {}).get("A")
        with self.lock:
            prev, self.score_prev = self.score_prev, key
            if prev is not None and key and a and key[0] == prev[0] and key > prev:
                now = time.time()
                self.pop_t["A"] = self.pop_t[a["side"]] = now

    def hs_folders(self):
        hs = self.project.get("headshot_dir") or HEADSHOTS
        try:
            return sorted(d for d in os.listdir(hs) if os.path.isdir(os.path.join(hs, d)) and not d.startswith(("_", ".")))
        except OSError:
            return []

    def ndi_live(self):
        try:
            return bool(self.ndi.live())
        except Exception:
            return False

    def start_bg_job(self, folder, names=None):
        """Photoshop background removal for <headshots>/<folder> in a thread; progress goes to status()["job"]."""
        hs = self.project.get("headshot_dir") or HEADSHOTS
        d = os.path.realpath(os.path.join(hs, folder or ""))
        if not (d == os.path.realpath(hs) or d.startswith(os.path.realpath(hs) + os.sep)) or not os.path.isdir(d):
            raise ValueError("No headshot folder called %s." % (folder or "(main)"))
        todo = [n for n in bg_candidates(d) if names is None or os.path.splitext(n)[0] in names]
        if not todo:
            raise ValueError("Every photo in %s already has its background removed." % (folder or "the main folder"))
        with self.lock:
            if self.job and self.job.get("running"):
                raise ValueError("Photoshop is already working on photos - wait for it to finish.")
            self.job = {"kind": "bg", "running": True, "done": 0, "total": len(todo), "folder": folder,
                        "msg": "Opening Photoshop...", "ok": [], "failed": [], "error": "", "id": time.time()}

        def work():
            def prog(n, total):
                with self.lock:
                    self.job.update(done=n, msg="Photoshop: removing backgrounds %d of %d..." % (min(n + 1, total), total))
            try:
                r = photoshop_cutout(d, todo, prog)
                with self.lock:
                    self.job.update(ok=r["done"], failed=r["failed"], done=len(todo),
                                    msg="Backgrounds removed: %d of %d." % (len(r["done"]), len(todo)))
            except Exception as e:
                with self.lock:
                    self.job.update(error=str(e), msg=str(e))
            with self.lock:
                self.job["running"] = False
                self.sigs.clear()
                self.dirty = True
        threading.Thread(target=work, daemon=True).start()
        return len(todo)

    def popup_test(self, i):
        with self.lock:
            self.pop_force[i] = time.time()
            self.dirty = True

    def track_scores(self, feed):
        """Feeds without play-by-play: credit the player whose scoring counters rose since the last refresh.
        Only ever fills in 'last scorer' when the feed's own plays gave nothing."""
        if feed.get("last_scorers"):
            self.track = None
            return
        keys = SCORE_KEYS.get(feed["sport"])
        if not keys:
            return

        def num(v):
            try:
                return float(v)
            except (TypeError, ValueError):
                return 0.0
        sig = (feed["sport"], tuple(feed["teams"].get(s, {}).get("ID", "") for s in ("H", "V")),
               feed["game"].get("PERIOD_NUM", ""))                # a new set starts a fresh "last scorer"
        cur = {(side, q["num"]): {k: num(q["stats"].get(k)) for k, _ in keys}
               for side, pl in feed["players"].items() for q in pl}
        pts = {s: num(feed["teams"].get(s, {}).get("POINTS", feed["teams"].get(s, {}).get("SCORE"))) for s in ("H", "V")}
        st = self.track
        if (st is None or st["sig"] != sig
                or any(pts[s_] < st["pts"].get(s_, 0) for s_ in ("H", "V"))):
            st = {"sig": sig, "ls": {}, "last": None}          # new set / first look / score went backwards: start fresh
        else:
            # The scorekeeper fixing a mistake (a count goes DOWN somewhere) must never blank the card.
            fixing = any(cur.get(pk, {}).get(k, 0) < v.get(k, 0) for pk, v in st["tot"].items() for k in v)
            changed = []
            for pk, v in cur.items():
                old = st["tot"].get(pk)
                inc = {k: v[k] - old.get(k, 0) for k in v if old is not None and v[k] - old.get(k, 0) > 0}
                if inc:
                    changed.append((sum(inc.values()), pk, inc))
            up = {s for s in ("H", "V") if pts[s] > st["pts"].get(s, 0)}
            if fixing and not up:
                changed = []                                     # a correction, not a point: keep who we had
            changed = [c for c in changed if c[1][0] in up] or changed   # prefer the team whose points rose
            if changed:
                changed.sort(key=lambda c: -c[0])
                _, (side, number), inc = changed[0]
                label = dict(keys)[max(inc, key=inc.get)]
                st["ls"][side] = number
                st["ls"]["A"] = {"side": side, "num": number}
                st["last"] = {"pts": "1" if feed["sport"] == "vbgame" else str(int(max(inc.values()))), "type": label}
                self.score_n = getattr(self, "score_n", 0) + 1
        st["tot"], st["pts"] = cur, pts
        st["watching"] = sum(1 for v in cur.values() if any(v.values()))
        self.track = st
        feed["last_scorers"] = json.loads(json.dumps(st["ls"]))
        feed["score_key"] = ["tr", getattr(self, "score_n", 0)]
        if st["last"]:
            feed["game"]["LAST_SCORE_PTS"], feed["game"]["LAST_SCORE_TYPE"] = st["last"]["pts"], st["last"]["type"]
            for k, lab in (("LAST_SCORE_PTS", None), ("LAST_SCORE_TYPE", None)):
                if not any(e[0] == k for e in feed["catalog"]["game"]):
                    feed["catalog"]["game"].append([k, SPORT_LABELS.get(feed["sport"], {}).get(k) or GAME_LABELS.get(k, k)])

    def logo_cfg(self):
        p = self.project
        return {"dir": p.get("logo_dir") or LOGOS, "opp_logo": p.get("opp_logo") or "auto", "our_logo": p.get("our_logo") or "auto",
                "opp_hs": p.get("opp_headshots") or ""}

    def render_all(self):
        with self.lock:
            p, feed = self.project, self.feed
            logos = self.logo_cfg()
        if not feed:
            return
        hs = p.get("headshot_dir") or HEADSHOTS
        used, err, ndi_on = set(), "", {}
        now, wake, live = time.time(), None, []
        with self.lock:
            pop_t, pop_force = dict(self.pop_t), dict(self.pop_force)
        for i, g in enumerate(p["graphics"]):
            if not g.get("items") and not g.get("background"):
                continue
            vis = True
            if g.get("popup"):                   # pop-up: on air for N seconds after a point, transparent otherwise
                try:
                    secs = max(1.0, min(120.0, float(g.get("popup_secs") or 5)))
                except (TypeError, ValueError):
                    secs = 5.0
                tok = g.get("popup_on") or "U"
                side = "A" if tok == "A" else team_side(feed, tok)
                until = max(pop_t.get(side, 0), pop_force.get(i, 0)) + secs
                vis = now < until
                if vis:
                    live.append(i)
                    wake = until if wake is None else min(wake, until)
            fn = slug(g.get("name"))
            folder = slug(g.get("folder")) if g.get("folder") else ""
            if (folder, fn) in used:
                fn = "%s_%d" % (fn, i + 1)
            used.add((folder, fn))
            rel = os.path.join(folder, fn) if folder else fn
            if g.get("ndi"):
                ndi_on[rel] = "%s - %s" % (p.get("ndi_prefix") or "Stat Graphics",
                                           ("%s / %s" % (g.get("folder"), g.get("name"))) if g.get("folder") else (g.get("name") or fn))
            parts = []
            for it in g.get("items", []):
                if (it.get("kind") or "text") == "photo":
                    ps = it.get("photo_src") or "player"
                    if ps in ("opp_logo", "our_logo"):
                        path = resolve_logo(ps, feed, logos)[0]
                        parts.append([path, _mtime(path) if path else 0, ps])
                        continue
                    pl = get_player(feed, it.get("player") or g.get("player") or "")
                    path = find_photo(pl, feed, hs, logos.get("opp_hs", "")) if pl else None
                    parts.append([path, _mtime(path) if path else 0, pl["num"] if pl else ""])
                else:
                    parts.append(item_text(it, g, feed))
            sig = hashlib.md5(json.dumps([g, parts, p["output_dir"], hs] + ([vis] if g.get("popup") else []),
                                         sort_keys=True).encode()).hexdigest()
            if self.sigs.get(rel) == sig:
                continue                     # nothing changed -> don't touch the file
            try:
                img, _b, _n = render(g, feed, hs, logos=logos)
                if not vis:
                    img = Image.new("RGBA", img.size, (0, 0, 0, 0))
                save_png(img, p["output_dir"], rel)
                if rel in ndi_on:
                    self.ndi.set_frame(rel, ndi_on[rel], img)
                self.sigs[rel] = sig
                self.written[rel] = time.strftime("%H:%M:%S")
            except Exception as e:
                err = "%s: %s" % (rel, e)
        self.render_error = err
        with self.lock:
            self.pop_wake, self.pop_live = wake, live
        self.ndi.sync(ndi_on)                    # switched-off graphics stop being sent

    def loop(self):
        while True:
            self.wake.wait(0.5)
            self.wake.clear()
            with self.lock:
                p = self.project
                due = p.get("running") and time.time() >= self.next
                do_fetch = due or self.want_fetch
                do_render = do_fetch or self.dirty or bool(self.pop_wake and time.time() >= self.pop_wake)
                self.want_fetch = self.dirty = False
            if do_fetch:
                try:
                    self.fetch()
                    self.fetch_error = ""
                except Exception as e:
                    self.fetch_error = "Feed error: %s" % e   # keep last good values
                self.next = time.time() + max(5, float(p.get("interval", 60) or 60))
            if do_render:
                try:
                    self.render_all()
                except Exception as e:
                    self.render_error = str(e)

    def set_project(self, p):
        with self.lock:
            if p.get("feed_url") != self.project.get("feed_url") or p.get("our_team") != self.project.get("our_team"):
                self.want_fetch = True
                self.track = None
                self.score_prev = None
            self.project = p
            self.dirty = True
            self.next = min(self.next, time.time() + max(5, float(p.get("interval", 60) or 60)))
        if getattr(self, "wake", None):
            self.wake.set()                      # e.g. quick player switch: on air as fast as possible
        save_project(p)

    def set_season(self, side, data):
        with self.lock:
            SEASON[side] = data
            save_season()
            self.sigs.clear()
            self.dirty = True
            self.want_fetch = True

    def season_status(self):
        info = {k: ({"title": v.get("title", ""), "asof": v.get("asof", ""), "file": v.get("file", ""), "players": len(v["players"]),
                     "source": v.get("source", "pdf"), "url": v.get("url", ""), "checks": v.get("checks") or []}
                    if v else None) for k, v in SEASON.items()}
        return {"columns": season_columns(), "info": info}

    def logo_status(self, f):
        files = list_logos(self.project.get("logo_dir") or LOGOS)
        return {"files": files, "auto_opp": auto_logo("opp_logo", f, files) or "", "auto_our": auto_logo("our_logo", f, files) or ""}

    def lastscore_text(self):
        f, st = self.feed, self.track
        if not f or not st or f.get("sport") not in SCORE_KEYS:
            return ""
        a = (f.get("last_scorers") or {}).get("A")
        if a:
            pl = next((q for q in f["players"].get(a["side"], []) if q["num"] == a["num"]), None)
            return "Last point: #%s %s (%s)" % (a["num"], pl["id"]["NAME"] if pl else "", (st.get("last") or {}).get("type", ""))
        return "Last point: waiting for the first point after start (watching %d players)" % st.get("watching", 0)

    def status(self):
        with self.lock:
            f = self.feed
            roster, names, values, ids, sites = {}, {}, {}, {}, {}
            if f:
                for tok in ("U", "O", "H", "V"):
                    side = team_side(f, tok)
                    roster[tok] = [{"num": q["num"], "name": q["id"]["NAME"]}
                                   for q in sorted(f["players"].get(side, []), key=numkey)]
                    names[tok] = f["teams"].get(side, {}).get("NAME", "")
                    ids[tok] = f["teams"].get(side, {}).get("ID", "")
                    sites[tok] = suggest_site(names[tok], self.project.get("feed_url", ""))
                    for k, v in f["teams"].get(side, {}).items():
                        values[tok + ":" + k] = v
                for k, v in f["game"].items():
                    values["G:" + k] = v
            return {"running": self.project.get("running"), "last": self.last,
                    "error": self.fetch_error or self.render_error, "stale": self.stale and not self.last,
                    "summary": self.summary, "written": self.written,
                    "logos": self.logo_status(f), "season": self.season_status(),
                    "lastscore": self.lastscore_text(), "popups": list(self.pop_live), "job": self.job,
                    "hs_folders": self.hs_folders(),
                    "ndi": {"live": self.ndi.live(), "error": self.ndi.error if any(g.get("ndi") for g in self.project["graphics"]) else ""},
                    "sport": f["sport"] if f else "", "catalog": f["catalog"] if f else DEFAULT_CATALOG,
                    "roster": roster, "names": names, "team_ids": ids, "web_sites": sites, "leaders": f["leaders"] if f else [], "values": values}


ENGINE = None


# ======================================================================
#  WEB SERVER
# ======================================================================
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="application/json", extra=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def body(self):
        return self.rfile.read(int(self.headers.get("Content-Length", 0) or 0))

    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path
        if path == "/":
            return self.send(200, PAGE, "text/html; charset=utf-8")
        if path == "/api/state":
            return self.send(200, {"project": ENGINE.project, "status": ENGINE.status(), "fonts": ENGINE.fonts})
        if path == "/api/status":
            return self.send(200, ENGINE.status())
        if path in ("/api/headshots", "/api/headshot_img"):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            hs = ENGINE.project.get("headshot_dir") or HEADSHOTS
            if path == "/api/headshots":
                return self.send(200, {"ok": True, "folders": list_headshots(hs)})
            try:
                return self.send(200, headshot_image(hs, q.get("f", [""])[0], int(q.get("size", ["0"])[0] or 0),
                                                     q.get("orig", ["0"])[0] == "1"), "image/jpeg")
            except Exception as e:
                return self.send(404, {"ok": False, "error": str(e)})
        self.send(404, {"error": "not found"})

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        data = self.body()
        try:
            if u.path == "/api/project":
                ENGINE.set_project(json.loads(data))
                return self.send(200, {"ok": True, "saved": time.strftime("%H:%M:%S")})
            if u.path == "/api/preview":
                g = json.loads(data)
                with ENGINE.lock:
                    feed, hs, logos = ENGINE.feed, ENGINE.project.get("headshot_dir") or HEADSHOTS, ENGINE.logo_cfg()
                img, boxes, notes = render(g, feed, hs, preview=True, logos=logos)
                hid = [is_hidden(it, g, feed) for it in g.get("items", [])]
                buf = io.BytesIO()
                img.save(buf, format="PNG", compress_level=1)
                return self.send(200, buf.getvalue(), "image/png",
                                 {"X-Boxes": json.dumps(boxes), "X-Notes": json.dumps(notes),
                                  "X-Hidden": json.dumps({"items": hid, "all": any(h and it.get("hide_graphic")
                                                          for h, it in zip(hid, g.get("items", [])))})})
            if u.path == "/api/upload" and q.get("kind", [""])[0] == "season":
                side = "O" if q.get("side", ["U"])[0] == "O" else "U"
                name = os.path.basename(q.get("name", ["season.pdf"])[0]).replace(" ", "_")
                if not name.lower().endswith(".pdf"):
                    return self.send(200, {"ok": False, "error": "That isn't a PDF file."})
                os.makedirs(SEASON_DIR, exist_ok=True)
                dest = os.path.join(SEASON_DIR, side + ".pdf")
                with open(dest, "wb") as f:
                    f.write(data)
                    f.flush()
                    fullsync(f.fileno())
                try:
                    parsed = parse_season_pdf(dest)
                except Exception as e:
                    return self.send(200, {"ok": False, "error": str(e)})
                parsed["file"] = name
                parsed["checks"] = season_checks(parsed)
                ENGINE.set_season(side, parsed)
                return self.send(200, {"ok": True, "players": len(parsed["players"]), "columns": len(parsed["columns"]),
                                       "checks": parsed["checks"]})
            if u.path == "/api/web_season":
                side = "O" if q.get("side", ["U"])[0] == "O" else "U"
                try:
                    _r, stats_url = sport_urls(q.get("url", [""])[0])
                    text, final = web_text(stats_url)
                    parsed = parse_season_html(text, final)
                except Exception as e:
                    return self.send(200, {"ok": False, "error": str(e)})
                parsed["file"] = final
                ENGINE.set_season(side, parsed)
                return self.send(200, {"ok": True, "players": len(parsed["players"]), "columns": len(parsed["columns"]),
                                       "checks": parsed["checks"], "url": final, "title": parsed["title"]})
            if u.path == "/api/web_headshots":
                side = "O" if q.get("side", ["O"])[0] == "O" else "U"
                hs = ENGINE.project.get("headshot_dir") or HEADSHOTS
                tid = re.sub(r"[^A-Za-z0-9_-]+", "_", q.get("team", [""])[0]).strip("_")
                if side == "O" and not tid:
                    return self.send(200, {"ok": False, "error": "I don't know the opponent's team ID yet - wait for the feed to load, or type it."})
                try:
                    res = fetch_headshots(q.get("url", [""])[0], os.path.join(hs, tid) if tid else hs,
                                          replace=q.get("replace", ["0"])[0] == "1")
                except Exception as e:
                    return self.send(200, {"ok": False, "error": str(e)})
                with ENGINE.lock:
                    ENGINE.sigs.clear()
                    ENGINE.dirty = True
                res["ok"], res["bg"] = True, ""
                if q.get("bg", ["0"])[0] == "1" and res["saved"]:
                    if ENGINE.ndi_live():
                        res["bg"] = ("Backgrounds NOT removed: a graphic is being sent over NDI, and Photoshop can make "
                                     "the video stutter. Run it from Crop photos when you're off air.")
                    else:
                        try:
                            nums = [re.sub(r"[^0-9A-Za-z]", "", w.split()[0]) for w in res["saved"]]
                            ENGINE.start_bg_job(tid, nums)
                            res["bg"] = "started"
                        except Exception as e:
                            res["bg"] = str(e)
                return self.send(200, res)
            if u.path in ("/api/bg_remove", "/api/bg_restore"):
                folder = q.get("folder", [""])[0]
                try:
                    if u.path == "/api/bg_restore":
                        hs = ENGINE.project.get("headshot_dir") or HEADSHOTS
                        d = os.path.realpath(os.path.join(hs, folder))
                        if not (d == os.path.realpath(hs) or d.startswith(os.path.realpath(hs) + os.sep)):
                            raise ValueError("Bad folder")
                        n = restore_backgrounds(d)
                        with ENGINE.lock:
                            ENGINE.sigs.clear()
                            ENGINE.dirty = True
                        return self.send(200, {"ok": True, "restored": n})
                    if ENGINE.ndi_live() and q.get("force", ["0"])[0] != "1":
                        return self.send(200, {"ok": False, "ndi_live": True,
                                               "error": "A graphic is being sent over NDI. Photoshop can make the video stutter."})
                    return self.send(200, {"ok": True, "started": ENGINE.start_bg_job(folder)})
                except Exception as e:
                    return self.send(200, {"ok": False, "error": str(e)})
            if u.path == "/api/season_clear":
                ENGINE.set_season("O" if q.get("side", ["U"])[0] == "O" else "U", None)
                return self.send(200, {"ok": True})
            if u.path == "/api/upload":
                kind = q.get("kind", ["bg"])[0]
                name = os.path.basename(q.get("name", ["file"])[0]).replace(" ", "_")
                ext = os.path.splitext(name)[1].lower()
                ok_ext = FONT_EXT if kind == "font" else IMG_EXT
                if ext not in ok_ext:
                    return self.send(200, {"ok": False, "error": "Unsupported file type: " + ext +
                                           ("" if kind == "font" else " (use PNG or JPG)")})
                folder = FONTS if kind == "font" else (
                    ENGINE.project.get("headshot_dir") or HEADSHOTS if kind == "headshot" else
                    ENGINE.project.get("logo_dir") or LOGOS if kind == "logo" else ASSETS)
                os.makedirs(folder, exist_ok=True)
                dest = os.path.join(folder, name)
                if os.path.exists(dest) and kind == "bg":
                    name = "%d_%s" % (int(time.time()), name)
                    dest = os.path.join(folder, name)
                with open(dest, "wb") as f:                # headshots with the same name replace the old photo
                    f.write(data)
                    f.flush()
                    fullsync(f.fileno())
                if kind == "font":
                    ENGINE.fonts = scan_fonts()
                    return self.send(200, {"ok": True, "fonts": ENGINE.fonts})
                try:
                    Image.open(dest).verify()
                except Exception:
                    os.remove(dest)
                    return self.send(200, {"ok": False, "error": "%s isn't a readable image." % name})
                return self.send(200, {"ok": True, "file": name})
            if u.path == "/api/headshot_crop":
                req = json.loads(data or b"{}")
                hs = ENGINE.project.get("headshot_dir") or HEADSHOTS
                done, errs = 0, []
                for rel in req.get("files", []):
                    try:
                        crop_headshot(hs, rel, None if req.get("reset") else req.get("box"))
                        done += 1
                    except Exception as e:
                        errs.append("%s: %s" % (rel, e))
                with ENGINE.lock:
                    ENGINE.sigs.clear()
                    ENGINE.dirty = True
                return self.send(200, {"ok": not errs, "done": done, "error": "; ".join(errs)})
            if u.path == "/api/popup_test":
                ENGINE.popup_test(int(q.get("i", ["-1"])[0]))
                return self.send(200, {"ok": True})
            if u.path == "/api/refresh":
                with ENGINE.lock:
                    ENGINE.want_fetch = True
                    ENGINE.sigs.clear()
                return self.send(200, {"ok": True})
            if u.path == "/api/open":
                what = q.get("what", ["output"])[0]
                out = (ENGINE.project.get("headshot_dir") or HEADSHOTS) if what == "headshots" \
                    else (ENGINE.project.get("logo_dir") or LOGOS) if what == "logos" else ENGINE.project["output_dir"]
                os.makedirs(out, exist_ok=True)
                subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", out])
                return self.send(200, {"ok": True})
        except Exception as e:
            return self.send(500, {"ok": False, "error": str(e)})
        self.send(404, {"error": "not found"})


# ======================================================================
#  USER INTERFACE (served to your browser)
# ======================================================================
PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Stat Graphics</title>
<style>
/* ---------- design tokens ---------- */
:root{color-scheme:dark;
 --bg:#0d0f13;--surface:#15181e;--surface-2:#1c2029;--surface-3:#262b36;--field:#0f1217;--stagebg:#0a0b0e;
 --line:#262b35;--line-2:#363c49;--line-3:#4a5262;
 --tx:#e8eaef;--tx-2:#aeb5c4;--tx-3:#8b93a5;
 --acc:#2f6fe4;--acc-hi:#5b96ff;--acc-soft:rgba(91,150,255,.16);
 --ok:#35c47c;--ok-bg:#12321f;--warn:#f2b441;--warn-bg:#3a2e12;--bad:#ff6b6b;--bad-bg:#4a1c22;--bad-line:#7a2e36;
 --sel:#3d8bff;--guide:#ff2bd6;
 --s1:4px;--s2:8px;--s3:12px;--s4:16px;--s5:24px;
 --r1:4px;--r2:6px;--r3:10px;
 --fs-xs:11px;--fs-sm:12px;--fs:13px;--fs-lg:15px;
 --ctl:30px;--hdr:56px;--left:260px;--right:300px;--drawer:340px;
 --font:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif;
 --mono:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace}
*{box-sizing:border-box}
[hidden]{display:none!important}
html,body{height:100%;margin:0}
body{background:var(--bg);color:var(--tx);font:var(--fs)/1.4 var(--font);display:grid;grid-template-rows:var(--hdr) minmax(0,1fr);overflow:hidden;-webkit-font-smoothing:antialiased}
h1,h2,p{margin:0}
.sp{flex:1}

/* ---------- controls ---------- */
button,select,input,textarea{font:inherit;color:inherit}
:focus{outline:none}
:focus-visible{outline:2px solid var(--acc-hi);outline-offset:2px}
button{height:var(--ctl);padding:0 12px;border-radius:var(--r2);border:1px solid var(--line-2);background:var(--surface-2);color:var(--tx);cursor:pointer;
 display:inline-flex;align-items:center;justify-content:center;gap:6px;white-space:nowrap;font-weight:500;line-height:1}
button:hover{background:var(--surface-3);border-color:var(--line-3)}
button:active{background:var(--line-2)}
button:disabled{opacity:.45;cursor:default}
button.pri{background:var(--acc);border-color:var(--acc);color:#fff}
button.pri:hover{background:#3b7bf0;border-color:#3b7bf0}
button.danger{color:var(--bad)}
button.danger:hover{background:var(--bad-bg);border-color:var(--bad-line)}
button.ghost{background:transparent;border-color:transparent}
button.ghost:hover{background:var(--surface-2);border-color:var(--line-2)}
button.icon{width:var(--ctl);padding:0}
button.sm{height:24px;padding:0 8px;font-size:var(--fs-sm)}
button.wide{width:100%}
button.warnb{border-color:var(--warn);color:var(--warn)}
input,select,textarea{height:var(--ctl);width:100%;min-width:0;background:var(--field);border:1px solid var(--line-2);border-radius:var(--r2);padding:0 8px;color:var(--tx)}
select{padding-right:4px;cursor:pointer}
textarea{height:auto;padding:6px 8px;resize:vertical;line-height:1.45}
input:hover,select:hover,textarea:hover{border-color:var(--line-3)}
input:focus-visible,select:focus-visible,textarea:focus-visible{outline:2px solid var(--acc-hi);outline-offset:-1px;border-color:var(--acc-hi)}
input[type=number]{font-variant-numeric:tabular-nums}
input[type=checkbox]{width:16px;height:16px;margin:0;accent-color:var(--acc-hi);flex:none;cursor:pointer}
input[type=color]{padding:3px;cursor:pointer}
input[type=color]::-webkit-color-swatch-wrapper{padding:0}
input[type=color]::-webkit-color-swatch{border:0;border-radius:3px}
.mono{font-family:var(--mono);font-size:var(--fs-sm)}
.f{display:flex;flex-direction:column;gap:5px;min-width:0}
.f>label,.lab{font-size:var(--fs-sm);color:var(--tx-2);font-weight:500;display:flex;align-items:center;gap:6px}
.stack>*+*{margin-top:12px}
.two{display:grid;grid-template-columns:1fr 1fr;gap:8px}
.three{display:grid;grid-template-columns:1fr 1fr 1fr;gap:6px}
.hint{font-size:var(--fs-xs);color:var(--tx-3);line-height:1.45}
.hint b{color:var(--tx-2);font-weight:600}
.hint.err,.err{color:var(--bad)}
.hint.ok{color:var(--ok);font-weight:600}
.check{display:flex;align-items:center;gap:8px;cursor:pointer;color:var(--tx);font-size:var(--fs);min-height:var(--ctl)}
.sec-h{font-size:var(--fs-xs);font-weight:600;letter-spacing:.06em;text-transform:uppercase;color:var(--tx-3)}
kbd{font:600 11px/1 var(--font);background:var(--surface-3);border:1px solid var(--line-3);border-bottom-width:2px;border-radius:4px;padding:2px 5px;color:var(--tx)}
.note{font-size:var(--fs-sm);line-height:1.4;padding:6px 8px;border-radius:var(--r2);border:1px solid var(--line-2);background:var(--surface-2);color:var(--tx-2)}
.note:empty{display:none}
.note.ok{border-color:#1f5a3a;background:var(--ok-bg);color:#bdf0d3}
.note.warn{border-color:#6a5220;background:var(--warn-bg);color:#ffe0a3}

/* ---------- header ---------- */
header{display:flex;align-items:center;gap:8px;padding:0 12px 0 16px;border-bottom:1px solid var(--line);background:var(--surface);min-width:0}
header h1{font-size:var(--fs-lg);font-weight:650;letter-spacing:-.01em;margin-right:6px;white-space:nowrap}
.health{flex:1 1 auto;min-width:120px;display:flex;align-items:center;gap:10px;padding:5px 10px;border-radius:var(--r3);border:1px solid var(--line);background:var(--bg);height:44px;overflow:hidden}
.health .hl{min-width:0;flex:1}
.health .l1,.health .l2{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.health .l1{font-size:var(--fs);color:var(--tx-2)}
.health .l1 b{color:var(--tx);font-weight:650;margin-right:6px}
.health .l2{font-size:var(--fs-xs);color:var(--tx-3);margin-top:1px}
.health.bad{border-color:var(--bad-line);background:var(--bad-bg)}
.health.bad .l1 b,.health.bad .l2{color:#ffd0d0}
.health.warn{border-color:#5e4a1c}
.dot{width:10px;height:10px;border-radius:50%;background:var(--tx-3);flex:none}
.dot.ok{background:var(--ok);box-shadow:0 0 0 3px rgba(53,196,124,.18)}
.dot.warn{background:var(--warn)}
.dot.bad{background:var(--bad);box-shadow:0 0 0 3px rgba(255,107,107,.25)}
.hctl{display:flex;align-items:center;gap:6px}
.hctl label{font-size:var(--fs-sm);color:var(--tx-2);white-space:nowrap}
#h_opp{width:170px}
.badge{font-size:var(--fs-xs);font-weight:600;padding:3px 8px;border-radius:99px;white-space:nowrap}
.badge.bad{background:var(--bad-bg);color:#ffd0d0;border:1px solid var(--bad-line)}
.savechip{min-width:92px;height:var(--ctl);font-size:var(--fs-sm);color:var(--tx-3);background:transparent;border-color:transparent;padding:0 8px}
.savechip:disabled{opacity:1;cursor:default}
.savechip.busy{color:var(--tx-2)}
.savechip.err{background:var(--bad);border-color:var(--bad);color:#2a0507;font-weight:700}
.savechip.err:hover{background:#ff8585}
.ico{width:16px;height:16px;flex:none}

/* ---------- three zones ---------- */
main{display:grid;grid-template-columns:var(--left) minmax(0,1fr) var(--right);min-height:0}
body.set-open main{grid-template-columns:var(--left) minmax(0,1fr) var(--drawer)}
body.set-open #right{display:none}
#settings{display:none}
body.set-open #settings{display:flex}
aside{background:var(--surface);min-height:0;min-width:0}
#left{border-right:1px solid var(--line);display:flex;flex-direction:column}
#right,#settings{border-left:1px solid var(--line)}
#right{overflow-y:auto}

/* ---------- left: graphics list ---------- */
.lhead{display:flex;align-items:center;gap:6px;padding:12px 12px 8px}
#glist{flex:1 1 auto;min-height:96px;overflow-y:auto;padding:0 8px 8px}
.g{display:flex;align-items:center;gap:6px;height:32px;padding:0 6px 0 10px;border-radius:var(--r2);cursor:pointer;margin-bottom:1px;position:relative;color:var(--tx)}
.g .nm{flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.g:hover{background:var(--surface-2)}
.g.act{background:var(--acc-soft);color:#fff;font-weight:600}
.g.act::before{content:"";position:absolute;left:0;top:6px;bottom:6px;width:3px;border-radius:2px;background:var(--acc-hi)}
.g.kid{margin-left:14px}
.g:focus-visible{outline-offset:-2px}
.ndi{height:20px;font-size:10px;font-weight:700;letter-spacing:.04em;padding:0 7px;border-radius:99px;border:1px solid var(--line-3);color:var(--tx-3);background:transparent}
.ndi:hover{background:var(--surface-3)}
.ndi.on{background:var(--ok);border-color:var(--ok);color:#05210f}
.ndi.on:hover{background:#4ad48d}
.ndi.err{background:var(--bad-bg);border-color:var(--bad);color:#ffd0d0}
.fh{display:flex;align-items:center;gap:2px;margin-top:6px;border-radius:var(--r2)}
.fh.over{outline:2px dashed var(--acc-hi)}
.fh .ftog{flex:1;justify-content:flex-start;background:transparent;border-color:transparent;color:var(--tx-2);font-weight:600;padding:0 6px;height:28px;min-width:0}
.fh .ftog:hover{background:var(--surface-2)}
.fh .ftog .fn{color:var(--tx);overflow:hidden;text-overflow:ellipsis}
.fh .cnt{color:var(--tx-3);font-weight:500;font-size:var(--fs-xs)}
.fh .car{width:12px;color:var(--tx-3)}
.fh .x{width:24px;height:24px;padding:0;background:transparent;border-color:transparent;color:var(--tx-3);opacity:0}
.fh:hover .x,.fh:focus-within .x{opacity:1}
.fh .x:hover{color:var(--tx);background:var(--surface-3)}
.fh .x.del:hover{color:var(--bad)}
#gpanel{flex:0 1 auto;max-height:64%;overflow-y:auto;border-top:1px solid var(--line);padding:12px 12px 14px;background:var(--surface)}

.qrow{display:flex;gap:6px}
#gquick{font-size:var(--fs-lg);font-weight:650;height:34px;font-variant-numeric:tabular-nums}
.seg{display:flex;flex:none}
.seg button{height:34px;padding:0 9px;border-radius:0;font-size:var(--fs-sm)}
.seg button:first-child{border-radius:var(--r2) 0 0 var(--r2)}
.seg button:last-child{border-radius:0 var(--r2) var(--r2) 0;margin-left:-1px}
.seg button[aria-pressed="true"]{background:var(--acc);border-color:var(--acc);color:#fff}
#gqmsg.ok{color:var(--ok);font-weight:600}
#gqmsg.err{color:var(--bad);font-weight:600}

/* ---------- center: canvas ---------- */
#center{position:relative;display:flex;align-items:center;justify-content:center;padding:16px 16px 36px;overflow:hidden;background:var(--stagebg);min-width:0}
#stage{position:relative;line-height:0;background-color:#fff;
 background-image:linear-gradient(45deg,#cfd3da 25%,transparent 25%),linear-gradient(-45deg,#cfd3da 25%,transparent 25%),linear-gradient(45deg,transparent 75%,#cfd3da 75%),linear-gradient(-45deg,transparent 75%,#cfd3da 75%);
 background-size:20px 20px;background-position:0 0,0 10px,10px -10px,-10px 0;box-shadow:0 0 0 1px var(--line-2),0 10px 40px rgba(0,0,0,.5)}
#stage.drop{outline:3px dashed var(--acc-hi);outline-offset:4px}
#pv{display:block;max-width:none;user-select:none;-webkit-user-select:none;-webkit-user-drag:none}
#handles{position:absolute;inset:0}
.h{position:absolute;cursor:move;touch-action:none;border:1px dashed rgba(255,255,255,.75);outline:1px solid rgba(0,0,0,.32)}
.h:hover{border:1px solid var(--sel);outline-color:rgba(255,255,255,.8)}
.h.sel{border:2px solid var(--sel);outline:1px solid rgba(255,255,255,.95);background:rgba(61,139,255,.12)}
#selui,#marq{position:absolute;inset:0;pointer-events:none}
#marq{display:none;inset:auto;border:1px dashed #fff;outline:1px solid rgba(0,0,0,.55);background:rgba(61,139,255,.16)}
#selui .gb{position:absolute;border:1px solid var(--sel);box-shadow:0 0 0 1px rgba(255,255,255,.85),0 0 0 2px rgba(0,0,0,.25);pointer-events:none}
#selui .grip{position:absolute;width:11px;height:11px;margin:-5.5px 0 0 -5.5px;background:#fff;border:2px solid var(--sel);border-radius:2px;
 box-shadow:0 0 0 1px rgba(0,0,0,.35);pointer-events:auto;touch-action:none}
#selui .grip::before{content:"";position:absolute;inset:-8px}
#selui .grip:hover{background:var(--sel)}
#selui.rz .grip{display:none}
#selui .guide{position:absolute;background:var(--guide);box-shadow:0 0 0 1px rgba(0,0,0,.5);pointer-events:none;z-index:2}
#selui .rd{position:absolute;transform:translate(-50%,10px);background:rgba(10,12,16,.9);color:#fff;font:600 11px/1 var(--font);padding:5px 7px;border-radius:4px;
 white-space:nowrap;pointer-events:none;font-variant-numeric:tabular-nums;z-index:3;box-shadow:0 0 0 1px rgba(255,255,255,.2)}
#hint{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;pointer-events:none;line-height:1.4}
.hcard{pointer-events:auto;display:flex;flex-direction:column;align-items:center;gap:8px;padding:18px 22px;border-radius:var(--r3);background:rgba(13,15,19,.88);color:var(--tx);text-align:center;box-shadow:0 6px 24px rgba(0,0,0,.4)}
.hcard b{font-size:var(--fs-lg)}
.hcard span{color:var(--tx-2);font-size:var(--fs-sm)}
#cbar{position:absolute;left:12px;right:12px;bottom:6px;display:grid;grid-template-columns:1fr auto 1fr;align-items:center;gap:12px;font-size:var(--fs-xs);color:var(--tx-3);pointer-events:none;font-variant-numeric:tabular-nums}
#cbar .ub{display:flex;gap:6px}
#cbar button{pointer-events:auto;height:24px;padding:0 8px;font-size:var(--fs-xs)}
#cstate{justify-self:end;color:var(--warn);font-weight:600;text-align:right;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:100%}
.h.hid{border-color:var(--warn);border-style:dotted}
.gtag{font-size:9px;font-weight:700;letter-spacing:.05em;padding:2px 5px;border-radius:4px;border:1px solid var(--line-3);color:var(--tx-3)}
.gtag.live{background:var(--warn);border-color:var(--warn);color:#2a1d00}

/* ---------- right: inspector ---------- */
.addbar{display:flex;align-items:center;gap:6px;padding:12px;border-bottom:1px solid var(--line);position:sticky;top:0;background:var(--surface);z-index:2}
.addbar .sec-h{margin-right:2px}
.addbar button{flex:1;padding:0 6px}
.empty{padding:20px 16px}
.empty .etitle{font-weight:600;font-size:var(--fs);margin-bottom:6px}
.empty .hint{font-size:var(--fs-sm);margin-bottom:12px}
.ihead{display:flex;align-items:center;gap:6px;padding:12px 12px 10px}
.ihead .kind{font-weight:650;font-size:var(--fs);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
details.sec{border-top:1px solid var(--line)}
details.sec>summary{list-style:none;display:flex;align-items:center;gap:8px;height:38px;padding:0 12px;cursor:pointer;font-weight:600;font-size:var(--fs-sm);color:var(--tx);user-select:none}
details.sec>summary::-webkit-details-marker{display:none}
details.sec>summary::before{content:"";width:6px;height:6px;border-right:1.5px solid var(--tx-3);border-bottom:1.5px solid var(--tx-3);transform:rotate(-45deg);margin:0 2px 0 1px;flex:none}
details.sec[open]>summary::before{transform:rotate(45deg);margin-top:-3px}
details.sec>summary:hover{background:var(--surface-2)}
details.sec>summary:focus-visible{outline-offset:-2px}
details.sec>summary .tag{margin-left:auto;font-size:var(--fs-xs);font-weight:500;color:var(--tx-3)}
details.sec>.body{padding:2px 12px 16px}
.pad{padding:0 12px 16px}
.live{font-size:var(--fs-xs);color:var(--tx-3)}
#calcBox .formula{border:1px solid var(--line-2);border-radius:var(--r3);padding:10px;background:var(--bg)}
#i_formula{font-family:var(--mono);font-size:var(--fs);min-height:52px}
.lnk{height:auto;padding:0;background:none;border:0;color:var(--acc-hi);font-weight:500;font-size:var(--fs-xs)}
.lnk:hover{background:none;text-decoration:underline}

/* ---------- settings drawer ---------- */
#settings{flex-direction:column;min-height:0}
.dhead{display:flex;align-items:center;gap:8px;height:48px;padding:0 8px 0 16px;border-bottom:1px solid var(--line);flex:none}
.dhead span{font-weight:650;font-size:var(--fs-lg)}
.dbody{overflow-y:auto;padding:4px 16px 24px}
.grp{padding:14px 0 16px;border-bottom:1px solid var(--line)}
.grp:last-child{border-bottom:0}
.grp h2{font-size:var(--fs-xs);font-weight:600;letter-spacing:.06em;text-transform:uppercase;color:var(--tx-3);margin-bottom:10px}
#ssInfo div{display:flex;align-items:center;gap:8px;font-size:var(--fs-sm);color:var(--tx-2);padding:3px 0}
#ssInfo ul.chk,#w_result ul{margin:2px 0 6px;padding:6px 8px 6px 22px;border-radius:var(--r2);background:var(--warn-bg);border:1px solid #6a5220;color:#ffe0a3;font-size:var(--fs-xs);line-height:1.45}
#w_result b{color:var(--tx)}

/* ---------- headshot crop editor ---------- */
#cropper{position:fixed;left:0;right:0;bottom:0;top:var(--hdr);z-index:40;background:var(--bg);display:flex;flex-direction:column}
.crhead{display:flex;align-items:center;gap:10px;height:52px;padding:0 12px 0 16px;border-bottom:1px solid var(--line);background:var(--surface);flex:none}
.crhead #cropT{font-weight:650;font-size:var(--fs-lg)}
.crhead select{width:220px}
.crbody{flex:1;min-height:0;display:grid;grid-template-columns:280px minmax(0,1fr)}
#crGrid{overflow-y:auto;border-right:1px solid var(--line);background:var(--surface);padding:10px;display:grid;grid-template-columns:repeat(3,1fr);gap:8px;align-content:start}
#crGrid button{height:auto;padding:4px;flex-direction:column;gap:4px;border-radius:var(--r2);position:relative}
#crGrid button img{width:100%;aspect-ratio:3/4;object-fit:cover;border-radius:4px;background:#fff;display:block}
#crGrid button span{font-size:var(--fs-xs);color:var(--tx-2)}
#crGrid button.act{border-color:var(--acc-hi);box-shadow:0 0 0 1px var(--acc-hi)}
#crGrid button .ct.cut{background:var(--acc-hi);color:#fff;top:auto;bottom:24px}
#crGrid button .ct{position:absolute;top:6px;right:6px;font-size:9px;font-weight:700;padding:1px 4px;border-radius:3px;background:var(--ok);color:#05210f}
.cred{display:flex;flex-direction:column;min-width:0;min-height:0}
#crStage{flex:1;min-height:0;display:flex;align-items:center;justify-content:center;padding:20px;background:var(--stagebg)}
#crWrap{position:relative;line-height:0;overflow:hidden;user-select:none}
#crImg{display:block;-webkit-user-drag:none}
#crBox{position:absolute;border:2px solid #fff;outline:1px solid rgba(0,0,0,.6);box-shadow:0 0 0 9999px rgba(0,0,0,.55);cursor:move;touch-action:none}
#crBox::before,#crBox::after{content:"";position:absolute;inset:33.33% 0;border-top:1px solid rgba(255,255,255,.35);border-bottom:1px solid rgba(255,255,255,.35);pointer-events:none}
#crBox::after{inset:0 33.33%;border:0;border-left:1px solid rgba(255,255,255,.35);border-right:1px solid rgba(255,255,255,.35)}
#crBox .crg{position:absolute;width:14px;height:14px;margin:-7px 0 0 -7px;background:#fff;border:2px solid var(--sel);border-radius:2px;touch-action:none;z-index:1}
#crBox .crg::before{content:"";position:absolute;inset:-8px}
.crbar{display:flex;align-items:center;gap:8px;padding:10px 16px;border-top:1px solid var(--line);background:var(--surface);flex-wrap:wrap}
.crbar label{font-size:var(--fs-sm);color:var(--tx-2)}
.crbar select{width:150px}
#crInfo{padding:0 16px 10px;background:var(--surface)}
.crempty{grid-column:1/-1;padding:12px;color:var(--tx-3);font-size:var(--fs-sm)}

/* ---------- toasts + popovers ---------- */
#toasts{position:absolute;left:50%;bottom:34px;transform:translateX(-50%);display:flex;flex-direction:column-reverse;gap:6px;align-items:center;z-index:30;pointer-events:none;width:min(560px,calc(100% - 32px))}
.toast{pointer-events:auto;display:flex;align-items:center;gap:10px;max-width:100%;background:var(--surface-3);border:1px solid var(--line-3);border-left:4px solid var(--ok);
 padding:8px 6px 8px 12px;border-radius:var(--r2);box-shadow:0 8px 28px rgba(0,0,0,.5);animation:tin .14s ease-out}
.toast.err{border-left-color:var(--bad);background:#3a1b20}
.toast.info{border-left-color:var(--acc-hi)}
.toast .tx{flex:1;min-width:0}
.toast button{width:24px;height:24px;padding:0;background:transparent;border-color:transparent;color:var(--tx-2)}
@keyframes tin{from{opacity:0;transform:translateY(6px)}to{opacity:1;transform:none}}
#pop{position:fixed;z-index:50;width:320px;max-width:calc(100vw - 24px);background:var(--surface-2);border:1px solid var(--line-3);border-radius:var(--r3);
 box-shadow:0 12px 40px rgba(0,0,0,.55);padding:14px}
#pop .pt{font-weight:650;margin-bottom:6px;overflow-wrap:anywhere}
#pop .pm{color:var(--tx-2);font-size:var(--fs-sm);margin-bottom:10px;white-space:pre-line}
#pop .pm:empty{display:none}
#pop .pb>*+*{margin-top:8px}
#pop .perr{color:var(--bad);font-size:var(--fs-sm);margin-top:6px}
#pop .pbtns{display:flex;justify-content:flex-end;gap:8px;margin-top:14px}
#pop button.pri.danger{background:var(--bad);border-color:var(--bad);color:#2a0507}
.keys{display:grid;grid-template-columns:auto 1fr;gap:7px 12px;font-size:var(--fs-sm);color:var(--tx-2);align-items:center}
.keys>span:nth-child(odd){white-space:nowrap;text-align:right}

/* ---------- responsive ---------- */
@media (max-width:1599px){:root{--left:240px;--right:292px;--drawer:330px}}
@media (max-width:1439px){:root{--left:224px;--right:284px;--drawer:320px}#h_opp{width:150px}.hctl label .long{display:none}}
@media (max-width:1300px){.health{min-width:90px}header h1{font-size:var(--fs)}#btnOpen .lbl{display:none}#btnOpen{width:var(--ctl);padding:0}}
@media (max-width:1150px){:root{--left:200px;--right:264px;--drawer:300px}header h1{display:none}}
@media (max-height:820px){#left{overflow-y:auto}#glist{flex:none;overflow:visible;min-height:0}#gpanel{max-height:none;overflow:visible}}
@media (min-width:1800px){:root{--left:280px;--right:320px;--drawer:360px}}
@media (prefers-reduced-motion:reduce){*,*::before,*::after{animation:none!important;transition:none!important}}
</style></head><body>
<header>
 <h1>Stat Graphics</h1>
 <div id="health" class="health" role="status" aria-live="polite" title="">
  <span id="hDot" class="dot"></span>
  <div class="hl"><div class="l1"><b id="hState">Starting&hellip;</b><span id="hAge"></span></div><div id="status" class="l2"></div></div>
 </div>
 <span id="ndiBadge" class="badge bad" hidden></span>
 <div class="hctl"><label for="h_opp">Opp<span class="long">onent</span> logo</label><select id="h_opp"></select></div>
 <button id="btnNow" class="pri" title="Fetch the feed and update every graphic now">Update now</button>
 <button id="btnRun" title="Pause or resume automatic updates">Pause</button>
 <span role="status"><button id="saved" class="savechip" disabled>&#10003; Saved</button></span>
 <button id="btnOpen" title="Open output folder" aria-label="Open output folder"><svg class="ico" viewBox="0 0 16 16" aria-hidden="true"><path fill="currentColor" d="M1.5 3A1.5 1.5 0 0 1 3 1.5h3.2l1.5 1.5H13A1.5 1.5 0 0 1 14.5 4.5v8A1.5 1.5 0 0 1 13 14H3a1.5 1.5 0 0 1-1.5-1.5V3zm1.5-.2a.3.3 0 0 0-.3.3v1.4h10.6v-.1a.3.3 0 0 0-.3-.3H7.2L5.7 2.8H3zm-.3 2.9v6.8c0 .2.1.3.3.3h10c.2 0 .3-.1.3-.3V5.7H2.7z"/></svg><span class="lbl">Output folder</span></button>
 <button id="btnSettings" class="icon" aria-label="Settings" title="Settings" aria-expanded="false" aria-controls="settings"><svg class="ico" viewBox="0 0 16 16" aria-hidden="true"><path fill="currentColor" d="M9.4 1l.3 1.8c.4.1.8.3 1.1.5l1.5-1 2 2-1.1 1.5c.2.3.4.7.5 1.1l1.8.3v2.8l-1.8.3c-.1.4-.3.8-.5 1.1l1.1 1.5-2 2-1.5-1.1c-.3.2-.7.4-1.1.5L9.4 15H6.6l-.3-1.8c-.4-.1-.8-.3-1.1-.5l-1.5 1.1-2-2 1.1-1.5c-.2-.3-.4-.7-.5-1.1L.5 9.4V6.6l1.8-.3c.1-.4.3-.8.5-1.1L1.7 3.7l2-2 1.5 1.1c.3-.2.7-.4 1.1-.5L6.6 1h2.8zM8 5.5a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5z"/></svg></button>
 <button id="btnKeys" class="icon" aria-label="Keyboard shortcuts" title="Keyboard shortcuts">?</button>
</header>
<main>
 <aside id="left" aria-label="Graphics">
  <div class="lhead"><span class="sec-h">Graphics</span><span class="sp"></span><button id="gNew" class="sm" title="New empty graphic">+ New</button><button id="gFolder" class="sm" title="New folder">+ Folder</button></div>
  <div id="glist"></div>
  <div id="gpanel" class="stack">
   <div class="sec-h">This graphic</div>
   <div class="f"><label for="gname">Name</label><input id="gname" autocomplete="off" spellcheck="false"><div class="hint" id="gfile"></div></div>
   <div class="f"><label for="gquick">Player</label>
    <div class="qrow"><input id="gquick" inputmode="numeric" autocomplete="off" spellcheck="false" placeholder="Type # then Enter" title="Type a jersey number and press Enter. o23 = opponent, u23 = our team. Typing a number anywhere in the editor jumps here.">
     <div class="seg" role="group" aria-label="Team for typed numbers"><button id="gqU" type="button" title="Typed numbers are our team">Us</button><button id="gqO" type="button" title="Typed numbers are the opponent">Opp</button></div></div>
    <div id="gqmsg" class="hint" role="status"></div>
    <select id="gplayer" aria-label="Player for this graphic"></select><div class="hint">Change it any time to change who is on air. Items use this player unless they pick their own.</div></div>
   <div class="f"><label for="gfolder">Folder</label><select id="gfolder"></select></div>
   <div class="f"><span class="lab">Background image</span><button id="btnBg" title="Or drag an image anywhere onto this window. Use a PNG to keep transparency.">Choose image&hellip;</button><div class="hint">Or drop an image anywhere on the window. PNG keeps transparency.</div></div>
   <input type="file" id="fileBg" accept="image/*" hidden>
   <div class="f"><label class="check" for="gndi"><input type="checkbox" id="gndi">Send this graphic over NDI</label><div class="hint" id="gndiinfo"></div></div>
   <div class="f"><label class="check" for="gpop"><input type="checkbox" id="gpop">Pop-up: only on air after a point</label>
    <div id="popOpts" class="stack" style="display:none">
     <div class="f"><label for="gpopon">Show it when</label><select id="gpopon"><option value="U">Our team scores</option><option value="O">Opponent scores</option><option value="A">Either team scores</option></select></div>
     <div class="f"><label for="gpopsecs">Seconds on air</label><input id="gpopsecs" type="number" min="1" max="120"></div>
     <button id="gpoptest" class="wide" title="Put this pop-up on air now, as if a point was just scored">Test now</button>
     <div class="hint" id="gpopinfo"></div>
    </div></div>
   <button id="gAll" class="wide">Make a card for every player&hellip;</button>
   <div class="two"><button id="gDup">Duplicate</button><button id="gDel" class="danger">Delete graphic</button></div>
  </div>
 </aside>
 <section id="center" aria-label="Preview">
  <div id="stage"><img id="pv" alt="Preview of the selected graphic" draggable="false"><div id="handles"></div><div id="selui"></div><div id="marq"></div>
   <div id="hint"><div class="hcard"><b>No background yet</b><span>Drag an image anywhere onto this window, or</span><button id="hintBg">Choose image&hellip;</button></div></div></div>
  <div id="cbar"><span class="ub"><button id="btnUndo" title="Undo (Cmd/Ctrl+Z)" disabled>&#8630; Undo</button><button id="btnRedo" title="Redo (Shift+Cmd/Ctrl+Z)" disabled>Redo &#8631;</button></span><span id="cinfo"></span><span id="cstate" role="status"></span></div>
  <div id="toasts" aria-live="polite"></div>
 </section>
 <aside id="right" aria-label="Item settings">
  <div class="addbar"><span class="sec-h">Add</span><button id="tAdd">+ Text</button><button id="tAddPh">+ Headshot</button><button id="tAddLogo">+ Logo</button></div>
  <div id="inspEmpty" class="empty">
   <div class="etitle">Nothing selected</div>
   <p class="hint">Click an item on the preview to edit it, or add one above. Shift-click, or drag a box on empty space, to select several.</p>
   <button id="btnKeys2" class="sm">Keyboard shortcuts</button>
  </div>
  <div id="multi" style="display:none">
   <div class="ihead"><span class="kind" id="multiN"></span><span class="sp"></span><button id="mDup" class="sm">Duplicate</button><button id="mDel" class="sm danger">Delete</button></div>
   <div class="pad stack">
    <div class="f"><span class="lab">Align to each other</span>
     <div class="three"><button data-al="l">Left</button><button data-al="c">Center</button><button data-al="r">Right</button>
      <button data-al="t">Top</button><button data-al="m">Middle</button><button data-al="b">Bottom</button></div></div>
    <div class="f"><span class="lab">Center the group on the graphic</span><div class="two"><button class="cenH">Horizontally</button><button class="cenV">Vertically</button></div></div>
    <p class="hint">Drag any selected item to move them together. Drag a grip on the outer box to resize them together (corners keep the shape, <kbd>Shift</kbd> = free).</p>
   </div>
  </div>
  <div id="insp" style="display:none">
   <div class="ihead"><span class="kind" id="iKind">Text</span><span class="sp"></span><button id="tDup" class="sm">Duplicate</button><button id="tDel" class="sm danger">Delete</button></div>
   <details class="sec" id="secContent" open><summary>Content</summary><div class="body stack">
    <div id="srcBox" class="stack">
     <div class="f"><label for="i_src">Show</label><select id="i_src">
      <option value="G">Game</option><option value="U">Our team</option><option value="O">Opponent</option>
      <option value="H">Home team</option><option value="V">Visitor team</option><option value="PL">Player</option><option value="PS">Season stats (PDF)</option>
      <option value="CALC">Math (formula)</option><option value="CUSTOM">Custom text</option></select></div>
     <div class="f" id="statWrap"><label for="i_stat">Stat</label><select id="i_stat"></select><div class="live" id="live"></div></div>
     <div class="f" id="i_text_wrap"><label for="i_text">Custom text</label><input id="i_text"></div>
     <div id="calcBox" class="stack" style="display:none">
      <div class="formula stack">
       <div class="f"><label for="i_formula">Formula</label><textarea id="i_formula" rows="2" placeholder="U:tp / U:fga" spellcheck="false" autocomplete="off" autocapitalize="off"></textarea></div>
       <div id="noteSlotCalc"></div>
       <div class="hint">Use + - * / ( ) and numbers, plus min() max() abs() round(). Pick a stat below and press Insert to add it.</div>
       <div class="f"><span class="lab">Insert a stat</span>
        <div class="two"><select id="c_src" aria-label="Stat comes from"><option value="U">Our team</option><option value="O">Opponent</option><option value="H">Home team</option><option value="V">Visitor team</option><option value="G">Game</option><option value="PL">Player</option><option value="PS">Season (PDF)</option></select><select id="c_stat" aria-label="Stat to insert"></select></div>
        <button id="c_ins" class="wide">Insert stat into formula</button></div>
      </div>
      <div class="two"><div class="f"><label for="i_dec">Decimals</label><select id="i_dec"><option value="">Auto</option><option value="0">0</option><option value="1">1</option><option value="2">2</option><option value="3">3</option></select></div>
       <div class="f"><label for="i_cfmt">Format</label><select id="i_cfmt"><option value="">Number</option><option value="percent">Percent (x100, adds %)</option></select></div></div>
      <label class="check" for="i_lz"><input id="i_lz" type="checkbox">Drop the leading 0 (.333)</label>
     </div>
     <div class="two"><div class="f"><label for="i_prefix">Text before</label><input id="i_prefix"></div><div class="f"><label for="i_suffix">Text after</label><input id="i_suffix"></div></div>
     <div class="f"><label for="i_case">Letter case</label><select id="i_case"><option value="">As is</option><option value="upper">UPPERCASE</option><option value="lower">lowercase</option><option value="title">Title Case</option></select></div>
    </div>
    <div id="plSlotText"><div id="plBox" class="f"><label for="i_pl">Player</label><select id="i_pl"></select></div></div>
    <div class="f" id="hideBox"><label for="i_hide">Hide on air</label><select id="i_hide"><option value="">Never</option><option value="empty">When it has no value</option><option value="zero">When it has no value or is 0</option></select>
     <label class="check" for="i_hideall" id="hideAllRow"><input type="checkbox" id="i_hideall">Hide the whole graphic too (background and all)</label></div>
    <div id="noteSlotText"><div class="note" id="note" role="status"></div></div>
   </div></details>
   <details class="sec" id="secPic" open><summary>Picture</summary><div class="body stack" id="phBox">
    <div class="f"><label for="i_psrc">Picture</label><select id="i_psrc"><option value="player">Player headshot</option><option value="opp_logo">Opponent logo</option><option value="our_logo">Our team logo</option></select></div>
    <div id="plSlotPh"></div>
    <div id="noteSlotPh"></div>
    <div class="two"><div class="f"><label for="i_fit">Fit</label><select id="i_fit"><option value="cover">Fill (crop)</option><option value="contain">Fit inside</option></select></div>
     <div class="f"><label for="i_focus">Up/down focus %</label><input id="i_focus" type="number" min="0" max="100"></div></div>
    <div class="two"><div class="f"><label for="i_zoom">Zoom %</label><input id="i_zoom" type="number" min="100" max="400" step="5" placeholder="100"></div>
     <div class="f"><label for="i_focusx">Left/right focus %</label><input id="i_focusx" type="number" min="0" max="100" placeholder="50"></div></div>
    <div class="hint" id="cropHint">Zoom in, then use the focus numbers to frame the face. This frames every player's photo in this graphic the same way. To fix one photo, use <button id="cropThis" class="lnk" type="button">Crop this photo&hellip;</button></div>
    <div class="two"><div class="f"><label for="i_shape">Shape</label><select id="i_shape"><option value="rect">Rectangle</option><option value="rounded">Rounded</option><option value="circle">Circle / oval</option></select></div>
     <div class="f"><label for="i_rad">Corner radius</label><input id="i_rad" type="number" min="0"></div></div>
    <div class="two"><div class="f"><label for="i_bd">Border width</label><input id="i_bd" type="number" min="0"></div><div class="f"><label for="i_bdc">Border color</label><input id="i_bdc" type="color"></div></div>
    <div class="two"><div class="f"><label for="i_op">Opacity %</label><input id="i_op" type="number" min="0" max="100"></div><div></div></div>
   </div></details>
   <details class="sec" id="secStyle" open><summary>Text style</summary><div class="body stack" id="fontBox">
    <div class="f"><label for="i_font">Font <span class="sp"></span><button id="addFont" class="lnk" type="button">Add a font file&hellip;</button></label><select id="i_font"></select><input type="file" id="fileFont" accept=".ttf,.otf,.ttc" hidden></div>
    <div class="two"><div class="f"><label for="i_size">Size</label><input id="i_size" type="number" min="4"></div><div class="f"><label for="i_align">Align</label>
     <select id="i_align"><option value="left">Left</option><option value="center">Center</option><option value="right">Right</option></select></div></div>
    <div class="two"><div class="f"><label for="i_color">Color</label><input id="i_color" type="color"></div><div class="f"><label for="i_scolor">Outline color</label><input id="i_scolor" type="color"></div></div>
    <div class="two"><div class="f"><label for="i_stroke">Outline width</label><input id="i_stroke" type="number" min="0"></div><div></div></div>
   </div></details>
   <details class="sec" id="secShadow"><summary>Shadow<span class="tag" id="shTag">Off</span></summary><div class="body stack">
    <label class="check" for="i_sh"><input id="i_sh" type="checkbox">Drop shadow</label>
    <div id="shBox" class="stack" style="display:none">
     <div class="two"><div class="f"><label for="i_shc">Shadow color</label><input id="i_shc" type="color"></div><div class="f"><label for="i_sho">Opacity %</label><input id="i_sho" type="number" min="0" max="100"></div></div>
     <div class="two"><div class="f"><label for="i_shx">Offset X</label><input id="i_shx" type="number"></div><div class="f"><label for="i_shy">Offset Y</label><input id="i_shy" type="number"></div></div>
     <div class="two"><div class="f"><label for="i_shb">Blur</label><input id="i_shb" type="number" min="0"></div><div class="f"><label for="i_shs">Spread</label><input id="i_shs" type="number" min="0" max="40"></div></div>
    </div>
   </div></details>
   <details class="sec" id="secPos" open><summary>Position &amp; size</summary><div class="body stack">
    <div class="two"><div class="f"><label for="i_x">X</label><input id="i_x" type="number"></div><div class="f"><label for="i_y">Y</label><input id="i_y" type="number"></div></div>
    <div class="two" id="whBox"><div class="f"><label for="i_w">Width</label><input id="i_w" type="number" min="8"></div><div class="f"><label for="i_h">Height</label><input id="i_h" type="number" min="8"></div></div>
    <div class="hint" id="xyHint"></div>
    <div class="two"><button class="cenH">Center horizontally</button><button class="cenV">Center vertically</button></div>
   </div></details>
  </div>
 </aside>
 <aside id="settings" aria-label="Settings">
  <div class="dhead"><span>Settings</span><span class="sp"></span><button id="btnSetClose" class="icon ghost" aria-label="Close settings" title="Close (Esc)">&#10005;</button></div>
  <div class="dbody">
   <section class="grp stack"><h2>Stats feed</h2>
    <div class="f"><label for="s_feed">Stats feed URL</label><input id="s_feed" class="mono" spellcheck="false" autocomplete="off"></div>
    <div class="f"><label for="s_int">Refresh every (seconds)</label><input id="s_int" type="number" min="5"><div class="hint">Minimum 5. Use about 5 for volleyball so &ldquo;last point&rdquo; keeps up.</div></div>
    <div class="f"><label for="s_our">&ldquo;Our team&rdquo; keywords</label><input id="s_our" spellcheck="false"><div class="hint">Matched against team id or name, so &ldquo;Our team&rdquo; always means you, home or away.</div></div>
   </section>
   <section class="grp stack" id="webGrp"><h2>From a team website</h2>
    <div class="f"><label for="w_side">Team</label><select id="w_side"><option value="O">Opponent</option><option value="U">Our team</option></select></div>
    <div class="f"><label for="w_url">Team roster or stats page</label><input id="w_url" class="mono" spellcheck="false" autocomplete="off" placeholder="https://gocascades.ca/sports/mens-volleyball/roster"><div class="hint" id="w_hint"></div></div>
    <div class="f"><label for="w_team">Headshot folder (team ID)</label><input id="w_team" class="mono" spellcheck="false" autocomplete="off"><div class="hint">Photos are saved as <b>headshots/ID/13.jpg</b> &ndash; the folder the app checks for this team. Players with no photo on the site are skipped.</div></div>
    <label class="check" for="w_replace"><input type="checkbox" id="w_replace">Replace photos I already have (old ones go to a _replaced folder)</label>
    <label class="check" for="w_bg"><input type="checkbox" id="w_bg">Then remove the backgrounds in Photoshop (Mac &middot; before the show)</label>
    <div class="two"><button id="w_hs">Get headshots</button><button id="w_stats">Get season stats</button></div>
    <button id="w_pdf" class="wide" title="Use the team's season stats PDF instead of the web page">Upload their season stats PDF instead&hellip;</button>
    <div id="w_result" class="hint" role="status"></div>
   </section>
   <section class="grp stack"><h2>Output</h2>
    <div class="f"><label for="s_out">Output folder</label><input id="s_out" class="mono" spellcheck="false"><div class="hint">Every graphic is saved here as a PNG. Folders become subfolders.</div></div>
   </section>
   <section class="grp stack"><h2>Logos</h2>
    <div class="f"><label for="s_ourlogo">Our team logo</label><select id="s_ourlogo"></select></div>
    <div class="f"><label for="s_logo">Logo folder</label><input id="s_logo" class="mono" spellcheck="false"></div>
    <div class="two"><button id="btnLogo">Add logos&hellip;</button><button id="btnLogoOpen">Open folder</button></div>
    <input type="file" id="fileLogo" accept="image/*" multiple hidden>
    <div class="hint">Name each logo after the team's id or name (e.g. <b>BDN.png</b> or <b>Brandon.png</b>) and <b>Auto</b> picks it for you, or choose one from the <b>Opponent logo</b> list at the top. Transparent PNGs work best.</div>
   </section>
   <section class="grp stack"><h2>Headshots</h2>
    <div class="f"><label for="s_hs">Headshot folder</label><input id="s_hs" class="mono" spellcheck="false"></div>
    <div class="f"><label for="s_opphs">Opponent photos come from</label><select id="s_opphs"></select>
     <div class="hint">Auto uses the folder named after the opponent's team ID. Pick a folder to use it for whoever the opponent is.</div></div>
    <div class="two"><button id="btnHs">Add headshots&hellip;</button><button id="btnHsOpen">Open folder</button></div>
    <button id="btnHsCrop" class="wide">Crop photos&hellip;</button>
    <input type="file" id="fileHs" accept="image/*" multiple hidden>
    <div class="hint">Name photos by jersey number: <b>13.png</b>. Your team: put them in the folder. Opponents: use a subfolder named after their team ID (e.g. <b>REG/13.png</b>). An optional <b>default.png</b> fills in for missing photos.</div>
   </section>
   <section class="grp stack"><h2>Season stats (PDF)</h2>
    <div class="two"><select id="ss_side" aria-label="Season stats for"><option value="U">Our team</option><option value="O">Opponent</option></select><button id="btnSeason">Upload PDF&hellip;</button></div>
    <input type="file" id="fileSeason" accept="application/pdf,.pdf" hidden>
    <div id="ssInfo"></div>
    <div class="hint">Upload the &ldquo;Overall Statistics&rdquo; PDF for a team, or use <b>Get season stats</b> above to read the team's stats web page instead (usually more up to date). Then choose <b>Season stats (PDF)</b> under Show and pick a player. Players are matched by jersey number. Numbers that don't add up are listed under each team.</div>
   </section>
  </div>
 </aside>
</main>
<div id="cropper" role="dialog" aria-modal="true" aria-labelledby="cropT" hidden>
 <div class="crhead"><span id="cropT">Crop headshots</span><select id="crFolder" aria-label="Team folder"></select><span class="sp"></span>
  <button id="crBg" title="Photoshop removes the background of every photo in this folder that still has one">Remove backgrounds (Photoshop)</button>
  <button id="crBgUndo" title="Put the original photos (with background) back">Put backgrounds back</button>
  <span class="hint">Originals are kept, so you can always go back.</span><button id="crClose" class="icon ghost" aria-label="Close crop editor" title="Close (Esc)">&#10005;</button></div>
 <div class="crbody">
  <div id="crGrid" aria-label="Photos"></div>
  <div class="cred">
   <div id="crStage"><div id="crWrap"><img id="crImg" alt="Photo being cropped" draggable="false"><div id="crBox" aria-label="Crop area">
    <div class="crg" data-c="nw" style="left:0;top:0;cursor:nwse-resize"></div><div class="crg" data-c="ne" style="left:100%;top:0;cursor:nesw-resize"></div>
    <div class="crg" data-c="sw" style="left:0;top:100%;cursor:nesw-resize"></div><div class="crg" data-c="se" style="left:100%;top:100%;cursor:nwse-resize"></div></div></div></div>
   <div class="crbar"><label for="crAspect">Shape</label><select id="crAspect"><option value="0">Free</option><option value="1">Square 1:1</option><option value="0.75">Portrait 3:4</option><option value="0.8">Portrait 4:5</option><option value="1.3333">Landscape 4:3</option></select>
    <button id="crReset">Use the original</button><span class="sp"></span><button id="crAll">Same crop for the whole team&hellip;</button><button id="crSave" class="pri">Save crop</button></div>
   <div class="hint" id="crInfo">Drag the box to move it, drag a corner to resize. The darker part is cut off.</div>
  </div>
 </div>
</div>
<div id="pop" role="dialog" aria-labelledby="popT" hidden><div class="pt" id="popT"></div><div class="pm" id="popM"></div><div class="pb" id="popB"></div><div class="perr" id="popE" hidden></div>
 <div class="pbtns"><button id="popNo">Cancel</button><button id="popOk" class="pri">OK</button></div></div>
<script>
let S,gi=0,sel=null,ms=[],boxes=[],notes=[],hidden={items:[],all:false},lastSig='',lastFetch='',saveT,pvT,pvSeq=0,dirtyUI=false,dragging=false,offline=false;
const $=id=>document.getElementById(id);
const cur=()=>S&&S.project.graphics[gi];
const ids=()=>{const g=cur();if(!g||sel==null)return[];if(!ms.includes(sel))ms=[sel];ms=ms.filter(i=>g.items.some(x=>x.id===i));return ms};
const selItems=()=>{const g=cur();return g?ids().map(i=>g.items.find(x=>x.id===i)).filter(Boolean):[]};
const item=()=>{const g=cur();return g&&ids().length<=1?g.items.find(i=>i.id===sel):null};
function setSel(list,primary){ms=list.slice();sel=ms.length?(primary||ms[ms.length-1]):null;if(ms.length)closeSettings();markSel();fillInsp()}
const rid=()=>Math.random().toString(36).slice(2,9);
const slug=n=>(n||'').replace(/[^A-Za-z0-9_-]+/g,'_').replace(/^_+|_+$/g,'')||'graphic';
const kindOf=it=>it.kind||'text';
const folderOf=g=>g.folder||'';
const FIELDS=[['i_text','text'],['i_prefix','prefix'],['i_suffix','suffix'],['i_case','case'],['i_font','font'],['i_size','size'],['i_color','color'],['i_align','align'],['i_stroke','stroke'],['i_scolor','stroke_color'],['i_x','x'],['i_y','y'],
 ['i_w','w'],['i_h','h'],['i_fit','fit'],['i_focus','focus'],['i_shape','shape'],['i_rad','radius'],['i_bd','border'],['i_bdc','border_color'],['i_op','opacity'],
 ['i_psrc','photo_src'],['i_formula','formula'],['i_dec','decimals'],['i_cfmt','calc_fmt'],['i_lz','lead0'],['i_sh','shadow'],['i_shc','sh_color'],['i_sho','sh_opacity'],['i_shx','sh_x'],['i_shy','sh_y'],['i_shb','sh_blur'],['i_shs','sh_spread'],['i_hide','hide_when'],['i_hideall','hide_graphic'],['i_zoom','zoom'],['i_focusx','focus_x']];
const SH={shadow:false,sh_color:'#000000',sh_opacity:70,sh_x:10,sh_y:10,sh_blur:12,sh_spread:0};
const D_TXT={case:'',prefix:'',suffix:'',player:'',formula:'',decimals:'1',calc_fmt:'',lead0:false};
const D_PH={photo_src:'player',player:'',w:600,h:600,fit:'cover',focus:30,shape:'rounded',radius:40,border:0,border_color:'#ffffff',opacity:100};
const ensure=it=>{const D=kindOf(it)==='photo'?D_PH:D_TXT;for(const k in SH)if(it[k]===undefined)it[k]=SH[k];for(const k in D)if(it[k]===undefined)it[k]=D[k]};
const cat=()=>(S.status&&S.status.catalog)||{game:[],team:[],player:[]};
const store={get(k,d){try{const v=localStorage.getItem('sg.'+k);return v==null?d:JSON.parse(v)}catch(e){return d}},set(k,v){try{localStorage.setItem('sg.'+k,JSON.stringify(v))}catch(e){}}};

/* ---------- toasts + popovers (no blocking browser dialogs) ---------- */
function toast(msg,kind,ms_,tag){
 kind=kind||'ok';const t=document.createElement('div');t.className='toast '+kind;if(tag)t.dataset.tag=tag;t.setAttribute('role',kind==='err'?'alert':'status');
 const x=document.createElement('span');x.className='tx';x.textContent=msg;const c=document.createElement('button');c.setAttribute('aria-label','Dismiss');c.textContent='✕';
 const kill=()=>t.remove();c.onclick=kill;t.append(x,c);$('toasts').appendChild(t);
 while($('toasts').children.length>4)$('toasts').firstChild.remove();
 setTimeout(kill,ms_||(kind==='err'?9000:3500));
}
let popDone=null,popAnchor=null;
function ask(o){
 /* o: {anchor,title,msg,input,placeholder,ok,danger,body,validate,info} -> Promise(value | true | null) */
 if(popDone)popDone(null);
 const P=$('pop'),B=$('popB');$('popT').textContent=o.title||'';$('popM').textContent=o.msg||'';B.innerHTML='';$('popE').hidden=true;
 let inp=null;if(o.input!==undefined){inp=document.createElement('input');inp.value=o.input;inp.placeholder=o.placeholder||'';inp.setAttribute('aria-label',o.title||'Name');B.appendChild(inp)}
 if(o.body)B.appendChild(o.body);
 const ok=$('popOk'),no=$('popNo');ok.textContent=o.ok||'OK';ok.className='pri'+(o.danger?' danger':'');no.textContent=o.info?'Close':'Cancel';ok.hidden=!!o.info;
 P.style.width='';P.hidden=false;popAnchor=o.anchor||document.activeElement;place(P,popAnchor);
 (inp||(o.info?no:(o.danger?no:ok))).focus();if(inp)inp.select();
 return new Promise(res=>{
  popDone=v=>{popDone=null;P.hidden=true;ok.onclick=no.onclick=null;document.removeEventListener('pointerdown',outside,true);
   if(popAnchor&&popAnchor.focus&&document.contains(popAnchor))popAnchor.focus();res(v)};
  const go=()=>{const v=inp?inp.value.trim():true;if(o.validate){const e=o.validate(v);if(e){$('popE').textContent=e;$('popE').hidden=false;(inp||ok).focus();return}}popDone(v)};
  ok.onclick=go;no.onclick=()=>popDone(null);
  if(inp)inp.onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();go()}};
  const outside=e=>{if(!P.contains(e.target))popDone(null)};setTimeout(()=>document.addEventListener('pointerdown',outside,true),0);
 });
}
function place(P,a){
 const r=a&&a.getBoundingClientRect?a.getBoundingClientRect():{left:innerWidth/2-160,right:innerWidth/2+160,top:innerHeight/3,bottom:innerHeight/3};
 const w=P.offsetWidth,h=P.offsetHeight;let x=Math.min(Math.max(12,r.left),innerWidth-w-12),y=r.bottom+8;
 if(y+h>innerHeight-12)y=Math.max(12,r.top-h-8);P.style.left=x+'px';P.style.top=y+'px';
}
document.addEventListener('keydown',e=>{if(popDone&&e.key==='Escape'){e.preventDefault();e.stopPropagation();popDone(null)}},true);
function showKeys(anchor){
 const d=document.createElement('div');d.className='keys';
 const K=[['Click','Select an item'],['Shift / ⌘ / Ctrl + click','Add or remove from the selection'],['Drag on empty space','Select several'],['⌘ / Ctrl + A','Select every item'],
  ['Esc','Deselect (closes popups and Settings first)'],['\u2318 / Ctrl + Z','Undo'],['Shift + \u2318 / Ctrl + Z','Redo'],['Arrow keys','Nudge 1 px'],['Shift + arrows','Nudge 10 px'],['Delete / Backspace','Delete the selected items'],
  ['Drag','Move (snaps to center, edges, other items)'],['Hold Alt / Option','Turn snapping off while dragging'],['Drag a corner grip','Resize, keeping the shape'],['Shift + corner grip','Resize freely'],
  ['Drop an image','Set the background (.ttf / .otf adds a font)'],['Esc in the crop editor','Close it'],['Type a number + Enter','Put that player on the open graphic (o23 = opponent)']];
 K.forEach(([k,t])=>{const a=document.createElement('span'),b=document.createElement('span');k.split(' + ').forEach((p,i)=>{if(i)a.append(' + ');const q=document.createElement('kbd');q.textContent=p;a.append(q)});b.textContent=t;d.append(a,b)});
 ask({anchor,title:'Keyboard shortcuts',body:d,info:true});$('pop').style.width='420px';place($('pop'),anchor);
}
$('btnKeys').onclick=e=>showKeys(e.currentTarget);$('btnKeys2').onclick=e=>showKeys(e.currentTarget);

/* ---------- saving ---------- */
function setSaved(state,text,tip){const b=$('saved');b.className='savechip '+state;b.textContent=text;b.disabled=state!=='err';b.title=tip||''}
function save(){histMark();dirtyUI=true;if(!$('saved').classList.contains('err'))setSaved('busy','Saving…');clearTimeout(saveT);saveT=setTimeout(flush,250)}
async function flush(){
 clearTimeout(saveT);if(!dirtyUI)return;dirtyUI=false;
 try{const r=await fetch('/api/project',{method:'POST',body:JSON.stringify(S.project)});const j=await r.json();
  if(j.ok){setSaved('ok','\u2713 Saved '+j.saved,'All changes are saved to project.json');dropToasts('save')}else throw new Error(j.error)}
 catch(e){dirtyUI=true;const was=$('saved').classList.contains('err');
  setSaved('err','SAVE FAILED – retry','Your latest changes are NOT saved'+(e&&e.message?' ('+e.message+')':'')+'. Click to try again. They are also retried on your next change.');
  if(!was)toast('SAVE FAILED: your latest changes are not saved yet. Click the red button at the top to retry.','err',15000,'save')}
}
$('saved').onclick=()=>{if(dirtyUI){setSaved('err','Retrying…');$('saved').classList.add('err');flush()}};
/* ---------- undo / redo: snapshots of the project (pause/resume and folder open/closed are not edits) ---------- */
let hist=[],hi=-1,histT=0;
const snap=()=>{const p=Object.assign({},S.project);delete p.running;delete p.collapsed;return JSON.stringify(p)};
function histInit(){hist=[snap()];hi=0;histUI()}
function histMark(){if(hi<0)return;clearTimeout(histT);histT=setTimeout(histCommit,350)}
function histCommit(){clearTimeout(histT);if(hi<0)return;const s=snap();if(s===hist[hi])return;
 hist=hist.slice(0,hi+1);hist.push(s);if(hist.length>100)hist.shift();hi=hist.length-1;histUI()}
function histUI(){$('btnUndo').disabled=hi<=0;$('btnRedo').disabled=hi>=hist.length-1}
function undo(){histCommit();if(hi>0)restore(--hi,'Undone')}
function redo(){histCommit();if(hi<hist.length-1)restore(++hi,'Redone')}
function restore(n,what){
 const target=JSON.parse(hist[n]),was=S.project.graphics,keepSel=ids().slice();
 const len=Math.max(was.length,target.graphics.length);let at=-1;
 for(let i=0;i<len;i++)if(JSON.stringify(was[i])!==JSON.stringify(target.graphics[i])){at=i;break}
 target.running=S.project.running;target.collapsed=S.project.collapsed;S.project=target;
 gi=Math.max(0,Math.min(at>=0?at:gi,S.project.graphics.length-1));
 buildAll();const g=cur(),still=keepSel.filter(id=>g.items.some(i=>i.id===id));if(still.length)setSel(still);
 histUI();dirtyUI=true;clearTimeout(saveT);saveT=setTimeout(flush,250);
 if(!$('saved').classList.contains('err'))setSaved('busy','Saving\u2026');
 dropToasts('undo');toast(what+(at>=0&&g?' \u00b7 '+g.name:''),'info',1600,'undo');
}
$('btnUndo').onclick=undo;$('btnRedo').onclick=redo;
addEventListener('pagehide',()=>{if(dirtyUI){navigator.sendBeacon('/api/project',new Blob([JSON.stringify(S.project)],{type:'application/json'}));dirtyUI=false}});
document.addEventListener('visibilitychange',()=>{if(document.hidden)flush()});

/* ---------- preview + handles ---------- */
function preview(){clearTimeout(pvT);pvT=setTimeout(doPreview,90)}
function changed(){save();preview()}
async function doPreview(){
 const g=cur();if(!g)return;const seq=++pvSeq;
 const r=await fetch('/api/preview',{method:'POST',body:JSON.stringify(g)});
 if(seq!==pvSeq||!r.ok)return;
 boxes=JSON.parse(r.headers.get('X-Boxes')||'[]');notes=JSON.parse(r.headers.get('X-Notes')||'[]');hidden=JSON.parse(r.headers.get('X-Hidden')||'{"items":[],"all":false}');cState();
 const url=URL.createObjectURL(await r.blob()),img=$('pv'),old=img.src;
 img.onload=()=>{fit();if(!dragging)drawHandles();showNote();if(old.startsWith('blob:'))URL.revokeObjectURL(old)};
 img.src=url;$('hint').style.display=g.background?'none':'flex';
}
const scale=()=>{const i=$('pv');return i.naturalWidth?i.clientWidth/i.naturalWidth:1};
function fit(){
 const img=$('pv'),c=$('center'),nw=img.naturalWidth,nh=img.naturalHeight;if(!nw||!nh)return;
 const k=Math.max(.05,Math.min((c.clientWidth-32)/nw,(c.clientHeight-46)/nh)),w=Math.floor(nw*k)+'px',h=Math.floor(nh*k)+'px';
 if(img.style.width!==w||img.style.height!==h){img.style.width=w;img.style.height=h}
 $('cinfo').textContent=nw+' × '+nh+' px · shown at '+Math.round(k*100)+'%';
}
new ResizeObserver(fit).observe($('center'));
function drawHandles(){
 const h=$('handles');h.innerHTML='';const g=cur();if(!g)return;const k=scale();const on=ids();
 g.items.forEach((it,n)=>{const b=boxes[n];if(!b)return;const d=document.createElement('div');
  d.className='h'+(on.includes(it.id)?' sel':'')+(hidden.items[n]?' hid':'');d.style.left=b[0]*k+'px';d.style.top=b[1]*k+'px';
  d.style.width=Math.max(10,(b[2]-b[0])*k)+'px';d.style.height=Math.max(10,(b[3]-b[1])*k)+'px';
  d.onpointerdown=e=>startDrag(e,it,d);h.appendChild(d)});
 drawSelUI();
}
function unionBox(its){const g=cur();let u=null;its.forEach(i=>{const b=boxes[g.items.indexOf(i)];if(!b)return;
 u=u?[Math.min(u[0],b[0]),Math.min(u[1],b[1]),Math.max(u[2],b[2]),Math.max(u[3],b[3])]:b.slice()});return u}
const GRIPS=[['nw',0,0,'nwse-resize'],['n',.5,0,'ns-resize'],['ne',1,0,'nesw-resize'],['e',1,.5,'ew-resize'],['se',1,1,'nwse-resize'],['s',.5,1,'ns-resize'],['sw',0,1,'nesw-resize'],['w',0,.5,'ew-resize']];
const PAD=5; /* the selection box sits a few screen px outside the items so grips don't cover small text */
function boxPx(gb,k){return [gb[0]*k-PAD,gb[1]*k-PAD,gb[2]*k+PAD,gb[3]*k+PAD]}
function readout(u,b,txt){let r=u.querySelector('.rd');if(!txt){if(r)r.remove();return}
 if(!r){r=document.createElement('div');r.className='rd';u.appendChild(r)}r.textContent=txt;r.style.left=(b[0]+b[2])/2+'px';r.style.top=b[3]+'px'}
function paintSel(gb,gx,gy,noGrips,label){
 const u=$('selui');u.innerHTML='';u.classList.remove('rz');const k=scale();
 if(gb){const b=boxPx(gb,k),d=document.createElement('div');d.className='gb';d.style.left=b[0]+'px';d.style.top=b[1]+'px';
  d.style.width=(b[2]-b[0])+'px';d.style.height=(b[3]-b[1])+'px';u.appendChild(d);
  const small=(b[2]-b[0])<46,short=(b[3]-b[1])<46;
  if(!noGrips)GRIPS.forEach(([p,fx,fy,c])=>{if((p==='n'||p==='s')&&small||(p==='e'||p==='w')&&short)return;const q=document.createElement('div');q.className='grip';
   q.style.left=(b[0]+(b[2]-b[0])*fx)+'px';q.style.top=(b[1]+(b[3]-b[1])*fy)+'px';q.style.cursor=c;
   q.onpointerdown=e=>startResize(e,p);u.appendChild(q)});
  readout(u,b,label)}
 if(gx!=null){const l=document.createElement('div');l.className='guide';l.style.cssText+='left:'+gx*k+'px;top:0;width:1px;height:100%';u.appendChild(l)}
 if(gy!=null){const l=document.createElement('div');l.className='guide';l.style.cssText+='top:'+gy*k+'px;left:0;height:1px;width:100%';u.appendChild(l)}
}
function drawSelUI(){paintSel(unionBox(selItems()))}
function snapMove(gb,dx,dy,others,W,H,thr){
 const xs=[0,W/2,W],ys=[0,H/2,H];
 others.forEach(b=>{xs.push(b[0],(b[0]+b[2])/2,b[2]);ys.push(b[1],(b[1]+b[3])/2,b[3])});
 const best=(ms_,ts,d)=>{let r=null;ms_.forEach(m=>ts.forEach(t=>{const e=t-(m+d);if(Math.abs(e)<=thr&&(r===null||Math.abs(e)<Math.abs(r.e)))r={e,t}}));return r};
 const bx=best([gb[0],(gb[0]+gb[2])/2,gb[2]],xs,dx),by=best([gb[1],(gb[1]+gb[3])/2,gb[3]],ys,dy);
 return {dx:dx+(bx?bx.e:0),dy:dy+(by?by.e:0),gx:bx?bx.t:null,gy:by?by.t:null};
}
function syncFields(){const its=selItems();if(its.length!==1)return;const it=its[0];for(const id of ['i_x','i_y','i_size','i_w','i_h','i_stroke']){const k=FIELDS.find(f=>f[0]===id)[1];if(it[k]!==undefined&&$(id))$(id).value=it[k]}}
function startDrag(e,it,d){
 e.preventDefault();
 if(e.shiftKey||e.ctrlKey||e.metaKey){const l=ids().slice(),j=l.indexOf(it.id);if(j>=0)l.splice(j,1);else l.push(it.id);setSel(l);return}
 const wasIn=ids().includes(it.id),wasMany=ids().length>1;if(!wasIn)setSel([it.id]);
 dragging=true;d.setPointerCapture(e.pointerId);
 const g=cur(),k=scale(),its=selItems(),W=$('pv').naturalWidth||1920,H=$('pv').naturalHeight||1080;
 const st0=its.map(i=>[i,i.x,i.y]),idx=its.map(i=>g.items.indexOf(i)),gb=unionBox(its)||[0,0,0,0];
 const ch=idx.map(n=>$('handles').children[n]),l0=ch.map(c=>parseFloat(c.style.left)),t0=ch.map(c=>parseFloat(c.style.top));
 const others=boxes.filter((b,n)=>b&&!idx.includes(n)),sx=e.clientX,sy=e.clientY;let moved=false;
 d.onpointermove=ev=>{
  if(Math.abs(ev.clientX-sx)+Math.abs(ev.clientY-sy)>3)moved=true;if(!moved)return;
  let dx=(ev.clientX-sx)/k,dy=(ev.clientY-sy)/k,s={};
  if(!ev.altKey){s=snapMove(gb,dx,dy,others,W,H,8/k);dx=s.dx;dy=s.dy}
  dx=Math.round(dx);dy=Math.round(dy);
  st0.forEach(([i,x,y],j)=>{i.x=x+dx;i.y=y+dy;if(ch[j]){ch[j].style.left=l0[j]+dx*k+'px';ch[j].style.top=t0[j]+dy*k+'px'}});
  const lab=its.length===1?'X '+its[0].x+'  ·  Y '+its[0].y:'X '+Math.round(gb[0]+dx)+'  ·  Y '+Math.round(gb[1]+dy);
  paintSel([gb[0]+dx,gb[1]+dy,gb[2]+dx,gb[3]+dy],s.gx,s.gy,true,lab);syncFields()};
 d.onpointerup=()=>{d.onpointermove=null;d.onpointerup=null;dragging=false;
  if(moved)changed();else{if(wasMany)setSel([it.id]);drawSelUI()}};
}
let rzT=0;
function startResize(e,pos){
 e.preventDefault();e.stopPropagation();const its=selItems(),gb=unionBox(its);if(!its.length||!gb)return;
 dragging=true;const k=scale(),px0=e.clientX,py0=e.clientY,u=$('selui');u.classList.add('rz');
 const L=pos.includes('w'),R=pos.includes('e'),T=pos.includes('n'),B=pos.includes('s'),corner=(L||R)&&(T||B);
 const ax=L?gb[2]:gb[0],ay=T?gb[3]:gb[1],w0=Math.max(1,gb[2]-gb[0]),h0=Math.max(1,gb[3]-gb[1]);
 const base=its.map(i=>({i,x:i.x,y:i.y,size:i.size,stroke:i.stroke,w:i.w,h:i.h}));
 const mv=ev=>{
  /* measured from where the grip was grabbed, so the outside-the-box grip position causes no jump */
  const mx=(R?gb[2]:gb[0])+(ev.clientX-px0)/k,my=(B?gb[3]:gb[1])+(ev.clientY-py0)/k;let sx=1,sy=1,tf;
  if(L||R)sx=Math.max(.05,(R?mx-gb[0]:gb[2]-mx)/w0);
  if(T||B)sy=Math.max(.05,(B?my-gb[1]:gb[3]-my)/h0);
  if(corner){if(!ev.shiftKey){const s=Math.abs(sx-1)>=Math.abs(sy-1)?sx:sy;sx=sy=s}tf=Math.sqrt(sx*sy)}else tf=(L||R)?sx:sy;
  base.forEach(b=>{const i=b.i;i.x=Math.round(ax+(b.x-ax)*sx);i.y=Math.round(ay+(b.y-ay)*sy);
   if(kindOf(i)==='photo'){i.w=Math.max(8,Math.round(b.w*sx));i.h=Math.max(8,Math.round(b.h*sy))}
   else{i.size=Math.max(4,Math.round(b.size*tf));if(b.stroke)i.stroke=Math.round(b.stroke*tf)}});
  const nb=[ax+(gb[0]-ax)*sx,ay+(gb[1]-ay)*sy,ax+(gb[2]-ax)*sx,ay+(gb[3]-ay)*sy],bp=boxPx(nb,k);
  const q=u.querySelector('.gb');if(q){q.style.left=bp[0]+'px';q.style.top=bp[1]+'px';q.style.width=(bp[2]-bp[0])+'px';q.style.height=(bp[3]-bp[1])+'px'}
  const one=its.length===1?its[0]:null;
  readout(u,bp,one?(kindOf(one)==='photo'?'W '+one.w+'  ×  H '+one.h:'Size '+one.size):'W '+Math.round(nb[2]-nb[0])+'  ×  H '+Math.round(nb[3]-nb[1]));
  syncFields();if(!rzT)rzT=setTimeout(()=>{rzT=0;doPreview()},130)};
 const up=()=>{removeEventListener('pointermove',mv);removeEventListener('pointerup',up);dragging=false;u.classList.remove('rz');changed()};
 addEventListener('pointermove',mv);addEventListener('pointerup',up);
}
$('handles').addEventListener('pointerdown',e=>{
 if(e.target!==$('handles'))return;e.preventDefault();
 const rc=$('handles').getBoundingClientRect(),k=scale(),add=e.shiftKey||e.ctrlKey||e.metaKey;
 const x0=e.clientX-rc.left,y0=e.clientY-rc.top,base=add?ids().slice():[],m=$('marq');let moved=false;dragging=true;
 const mv=ev=>{const x=ev.clientX-rc.left,y=ev.clientY-rc.top;if(Math.abs(x-x0)+Math.abs(y-y0)>3)moved=true;if(!moved)return;
  const Lx=Math.min(x,x0),Ty=Math.min(y,y0),Rx=Math.max(x,x0),By=Math.max(y,y0);
  m.style.display='block';m.style.left=Lx+'px';m.style.top=Ty+'px';m.style.width=(Rx-Lx)+'px';m.style.height=(By-Ty)+'px';
  const hit=cur().items.filter((it,n)=>{const b=boxes[n];return b&&b[0]*k<Rx&&b[2]*k>Lx&&b[1]*k<By&&b[3]*k>Ty}).map(i=>i.id);
  ms=base.concat(hit.filter(i=>!base.includes(i)));sel=ms.length?ms[ms.length-1]:null;markSel()};
 const up=()=>{removeEventListener('pointermove',mv);removeEventListener('pointerup',up);m.style.display='none';dragging=false;
  if(!moved&&!add)setSel([]);else{if(ms.length)closeSettings();fillInsp()}};
 addEventListener('pointermove',mv);addEventListener('pointerup',up);
});
function markSel(){const g=cur(),on=ids();[...$('handles').children].forEach((d,n)=>d.classList.toggle('sel',!!g.items[n]&&on.includes(g.items[n].id)));drawSelUI()}
function selectItem(id){setSel([id])}
function showNote(){const it=item();const n=(it?notes[cur().items.indexOf(it)]:'')||'',e=$('note');e.textContent=n;
 e.className='note'+(!n?'':/^(Result right now|Photo:|Logo:|Logo \(auto\):)/.test(n)?' ok':/^Type a formula/.test(n)?'':' warn')}
function alignSel(mode){const g=cur(),its=selItems(),u=unionBox(its);if(!u)return;
 its.forEach(i=>{const b=boxes[g.items.indexOf(i)];if(!b)return;let dx=0,dy=0;
  if(mode==='l')dx=u[0]-b[0];else if(mode==='r')dx=u[2]-b[2];else if(mode==='c')dx=(u[0]+u[2])/2-(b[0]+b[2])/2;
  else if(mode==='t')dy=u[1]-b[1];else if(mode==='b')dy=u[3]-b[3];else if(mode==='m')dy=(u[1]+u[3])/2-(b[1]+b[3])/2;
  i.x+=Math.round(dx);i.y+=Math.round(dy)});syncFields();changed()}
function centerSel(axis){const its=selItems(),u=unionBox(its);if(!u)return;
 const dx=axis==='h'?($('pv').naturalWidth||1920)/2-(u[0]+u[2])/2:0,dy=axis==='v'?($('pv').naturalHeight||1080)/2-(u[1]+u[3])/2:0;
 its.forEach(i=>{i.x+=Math.round(dx);i.y+=Math.round(dy)});syncFields();changed()}
document.querySelectorAll('[data-al]').forEach(b=>b.onclick=()=>alignSel(b.dataset.al));
document.querySelectorAll('.cenH').forEach(b=>b.onclick=()=>centerSel('h'));
document.querySelectorAll('.cenV').forEach(b=>b.onclick=()=>centerSel('v'));

/* ---------- inspector ---------- */
function opt(parent,v,t){const o=document.createElement('option');o.value=v;o.textContent=t;parent.appendChild(o);return o}
function buildPlayerSel(el,first,val){
 el.innerHTML='';opt(el,'',first);const R=S.status.roster||{},N=S.status.names||{},L=S.status.leaders||[];
 const au=document.createElement('optgroup');au.label='Auto - follows the game';opt(au,'A:@last','Last player to score (either team)');opt(au,'U:@last','Our team: last to score');opt(au,'O:@last','Opponent: last to score');el.appendChild(au);
 [['U','Our team'],['O','Opponent']].forEach(([t,lab])=>{
  if(!(R[t]||[]).length)return;
  let g=document.createElement('optgroup');g.label=lab+(N[t]?' - '+N[t]:'');R[t].forEach(p=>opt(g,t+':'+p.num,'#'+p.num+'  '+p.name));el.appendChild(g);
  if(L.length){g=document.createElement('optgroup');g.label=lab+' - leaders';L.forEach(([k,l])=>opt(g,t+':@'+k,l+' leader'));el.appendChild(g)}});
 if(val&&![...el.options].some(o=>o.value===val))opt(el,val,val+' (not in feed yet)');
 el.value=val||'';
}
function fillStat(it,src){
 const el=$('i_stat');el.innerHTML='';const c=cat();
 const list=src==='G'?c.game:src==='PL'?c.player:src==='PS'?seasonCols():(['U','O','H','V'].includes(src)?c.team:[]);
 list.forEach(([k,l])=>opt(el,k,l));
 const key=(it.stat||'').split(':')[1]||'';if(key&&![...el.options].some(o=>o.value===key))opt(el,key,key);
 el.value=key||(list[0]?list[0][0]:'');
}
function fillCalcStat(){const src=$('c_src').value,el=$('c_stat'),c=cat(),was=el.value;el.innerHTML='';
 (src==='G'?c.game:src==='PL'?c.player:src==='PS'?seasonCols():c.team).forEach(([k,l])=>opt(el,k,l));if(was&&[...el.options].some(o=>o.value===was))el.value=was}
const show=(id,on)=>{$(id).style.display=on?'':'none'};
function fillInsp(){
 const n=ids().length,many=n>1;show('multi',many);
 if(many){show('insp',false);show('inspEmpty',false);$('multiN').textContent=n+' items selected';return}
 const it=item();show('insp',!!it);show('inspEmpty',!it);if(!it)return;
 ensure(it);const photo=kindOf(it)==='photo';
 const src=photo?'':(it.stat==='CUSTOM'||it.stat==='CALC'?it.stat:(it.stat||'U:SCORE').split(':')[0]);
 if(!photo){$('i_src').value=src;fillStat(it,src)}
 for(const [id,k] of FIELDS){const el=$(id);if(el.type==='checkbox')el.checked=!!it[k];else el.value=it[k]!==undefined?it[k]:''}
 buildPlayerSel($('i_pl'),'(same as this graphic)',it.player||'');
 const ps=it.photo_src||'player';
 $('iKind').textContent=photo?(ps==='player'?'Headshot':ps==='opp_logo'?'Opponent logo':'Our team logo'):src==='CALC'?'Math (formula)':src==='CUSTOM'?'Custom text':'Text';
 show('cropHint',photo&&ps==='player');show('secContent',!photo);show('secStyle',!photo);show('secPic',photo);show('whBox',photo);
 $('xyHint').textContent=photo?'X/Y is the center of the picture.':'X is the left, center or right edge of the text (see Align); Y is its vertical middle.';
 show('plBox',(photo&&ps==='player')||src==='PL'||src==='PS'||src==='CALC');
 $(photo?'plSlotPh':'plSlotText').appendChild($('plBox'));
 $(photo?'noteSlotPh':src==='CALC'?'noteSlotCalc':'noteSlotText').appendChild($('note'));
 show('statWrap',src!=='CUSTOM'&&src!=='CALC');show('i_text_wrap',src==='CUSTOM');
 show('calcBox',src==='CALC');if(src==='CALC')fillCalcStat();
 show('hideAllRow',!!it.hide_when);shadowUI(it);liveVal();showNote();
}
function shadowUI(it){show('shBox',!!it.shadow);$('shTag').textContent=it.shadow?'On':'Off'}
function liveVal(){
 const it=item();if(!it||kindOf(it)==='photo')return;const v=(S.status.values||{})[it.stat];
 $('live').textContent=it.stat==='CUSTOM'||it.stat==='CALC'||(it.stat||'').startsWith('PL:')?'':(it.stat||'').startsWith('PS:')?(seasonCols().length?'':'Upload a season stats PDF in Settings first.'):(v!==undefined?'Live value right now: '+v:'No live value yet (showing a placeholder)');
}
for(const [id,k] of FIELDS)$(id).addEventListener('input',()=>{
 const it=item();if(!it)return;const el=$(id);
 if((k==='zoom'||k==='focus_x')&&el.value===''){delete it[k];changed();return}   /* blank = default framing */
 it[k]=el.type==='checkbox'?el.checked:el.type==='number'?Number(el.value):el.value;
 if(k==='shadow')shadowUI(it);if(k==='hide_when')show('hideAllRow',!!it.hide_when);changed()});
$('i_formula').addEventListener('keydown',e=>{if(e.key==='Enter')e.preventDefault()});
$('i_pl').onchange=e=>{const it=item();if(!it)return;it.player=e.target.value;changed()};
$('i_src').onchange=e=>{const it=item();if(!it)return;const v=e.target.value;
 it.stat=(v==='CUSTOM'||v==='CALC')?v:v+':'+(fillStat({stat:v+':'},v),$('i_stat').value);fillInsp();changed()};
$('c_src').onchange=fillCalcStat;
$('c_ins').onclick=()=>{const it=item();if(!it)return;const f=$('i_formula'),ref=$('c_src').value+':'+$('c_stat').value;
 const a=f.selectionStart==null?f.value.length:f.selectionStart,b=f.selectionEnd==null?a:f.selectionEnd;
 f.value=f.value.slice(0,a)+ref+f.value.slice(b);it.formula=f.value;f.focus();f.selectionStart=f.selectionEnd=a+ref.length;changed()};
$('i_stat').onchange=e=>{const it=item();if(!it)return;it.stat=$('i_src').value+':'+e.target.value;liveVal();changed()};
['secContent','secPic','secStyle','secShadow','secPos'].forEach(id=>{const d=$(id),o=store.get('sec',{});if(o[id]!==undefined)d.open=o[id];
 d.addEventListener('toggle',()=>{const s=store.get('sec',{});s[id]=d.open;store.set('sec',s)})});

function buildFonts(){const el=$('i_font');el.innerHTML='';opt(el,'','Default');S.fonts.forEach(f=>opt(el,f.path,f.name))}

/* ---------- graphics list, folders ---------- */
function uniq(base,skip,folder){let n=base,i=2;const taken=()=>S.project.graphics.filter((g,j)=>j!==skip&&folderOf(g)===(folder||'')).map(g=>slug(g.name).toLowerCase());
 while(taken().includes(slug(n).toLowerCase()))n=base+' '+i++;return n}
function addGraphic(g){S.project.graphics.push(g);gi=S.project.graphics.length-1}
function moveGraphic(n,folder){n=parseInt(n);const g=S.project.graphics[n];if(isNaN(n)||!g)return;g.folder=folder;g.name=uniq(g.name,n,folder);gi=n;save();buildAll()}
const ndiErr=()=>((S.status&&S.status.ndi)||{}).error||'';
function renderList(){
 const l=$('glist'),foc=document.activeElement&&l.contains(document.activeElement)?document.activeElement.dataset.k:null;
 l.innerHTML='';const P=S.project;P.folders=P.folders||[];P.collapsed=P.collapsed||[];
 const row=(g,n,kid)=>{const d=document.createElement('div');d.className='g'+(n===gi?' act':'')+(kid?' kid':'');d.tabIndex=0;d.setAttribute('role','button');d.dataset.k='g'+n;
  if(n===gi)d.setAttribute('aria-current','true');
  const nm=document.createElement('span');nm.className='nm';nm.textContent=g.name;nm.title=g.name;d.appendChild(nm);
  if(g.popup){const t=document.createElement('span'),lv=((S.status&&S.status.popups)||[]).includes(n);t.className='gtag'+(lv?' live':'');t.textContent='POP';
   t.title=lv?'Pop-up: on air now':'Pop-up: shows after a point';d.appendChild(t)}
  const er=g.ndi&&ndiErr(),nb=document.createElement('button');nb.className='ndi'+(g.ndi?(er?' err':' on'):'');nb.textContent=er?'NDI !':'NDI';nb.dataset.k='n'+n;
  nb.setAttribute('aria-pressed',g.ndi?'true':'false');nb.setAttribute('aria-label','Send '+g.name+' over NDI');
  nb.title=g.ndi?(er?'NDI is on but not working: '+er:'Sending over NDI - click to stop'):'Click to send over NDI';
  nb.onclick=e=>{e.stopPropagation();g.ndi=!g.ndi;save();renderList();renderGraphic()};d.appendChild(nb);d.draggable=true;
  const pick=()=>{gi=n;sel=null;buildAll()};d.onclick=pick;d.onkeydown=e=>{if(e.target===d&&(e.key==='Enter'||e.key===' ')){e.preventDefault();pick();const q=$('glist').querySelector('[data-k="g'+n+'"]');if(q)q.focus()}};
  d.ondragstart=e=>e.dataTransfer.setData('text/gfx',String(n));l.appendChild(d)};
 P.folders.forEach(f=>{
  const open=!P.collapsed.includes(f),h=document.createElement('div');h.className='fh';
  const cnt=P.graphics.filter(g=>folderOf(g)===f).length;
  const t=document.createElement('button');t.className='ftog';t.setAttribute('aria-expanded',open?'true':'false');t.dataset.k='f'+f;
  t.innerHTML='<span class="car" aria-hidden="true">'+(open?'▾':'▸')+'</span><span class="fn"></span><span class="cnt"></span>';
  t.querySelector('.fn').textContent=f;t.querySelector('.cnt').textContent=cnt;
  const ren=document.createElement('button'),del=document.createElement('button');ren.className='x';del.className='x del';ren.textContent='✎';del.textContent='✕';
  ren.title='Rename folder';del.title='Delete folder';ren.setAttribute('aria-label','Rename folder '+f);del.setAttribute('aria-label','Delete folder '+f);
  t.onclick=()=>{P.collapsed=open?P.collapsed.concat([f]):P.collapsed.filter(x=>x!==f);save();renderList();const q=[...$('glist').querySelectorAll('.ftog')].find(b=>b.dataset.k==='f'+f);if(q)q.focus()};
  ren.onclick=()=>renameFolder(f,ren);del.onclick=()=>deleteFolder(f,del);h.append(t,ren,del);
  h.ondragover=e=>{e.preventDefault();h.classList.add('over')};h.ondragleave=()=>h.classList.remove('over');
  h.ondrop=e=>{e.preventDefault();e.stopPropagation();h.classList.remove('over');moveGraphic(e.dataTransfer.getData('text/gfx'),f)};
  l.appendChild(h);
  if(open)P.graphics.forEach((g,n)=>{if(folderOf(g)===f)row(g,n,true)});
 });
 P.graphics.forEach((g,n)=>{if(!folderOf(g))row(g,n,false)});
 l.ondragover=e=>e.preventDefault();l.ondrop=e=>{e.preventDefault();moveGraphic(e.dataTransfer.getData('text/gfx'),'')};
 if(foc){const q=[...l.querySelectorAll('[data-k]')].find(x=>x.dataset.k===foc);if(q)q.focus()}
}
const dropToasts=tag=>document.querySelectorAll('.toast[data-tag="'+tag+'"]').forEach(t=>t.remove());
const dupName=(nm,skip)=>(S.project.folders||[]).some(x=>x!==skip&&slug(x).toLowerCase()===slug(nm).toLowerCase())?'A folder with that name already exists.':'';
async function addFolder(){const nm=await ask({anchor:$('gFolder'),title:'Folder name?',input:'',placeholder:'e.g. Lower thirds',ok:'Create folder',validate:v=>dupName(v)});
 if(!nm)return;const P=S.project;P.folders=P.folders||[];P.folders.push(nm);save();renderList();renderFolderSel()}
async function renameFolder(f,a){const nm=await ask({anchor:a,title:'Rename folder',input:f,ok:'Rename',validate:v=>dupName(v,f)});if(!nm||nm===f)return;const P=S.project;
 P.folders=P.folders.map(x=>x===f?nm:x);P.collapsed=(P.collapsed||[]).map(x=>x===f?nm:x);P.graphics.forEach(g=>{if(folderOf(g)===f)g.folder=nm});save();buildAll()}
async function deleteFolder(f,a){if(!await ask({anchor:a,title:'Delete folder "'+f+'"?',msg:'Its graphics move out of the folder; nothing else is deleted.',ok:'Delete folder',danger:true}))return;const P=S.project;
 P.graphics.forEach((g,n)=>{if(folderOf(g)===f){g.folder='';g.name=uniq(g.name,n,'')}});
 P.folders=P.folders.filter(x=>x!==f);P.collapsed=(P.collapsed||[]).filter(x=>x!==f);save();buildAll()}
function renderFolderSel(){const el=$('gfolder');el.innerHTML='';opt(el,'','(No folder)');(S.project.folders||[]).forEach(f=>opt(el,f,f));el.value=folderOf(cur())}
const fileLabel=()=>{$('gfile').textContent='Saves as '+(cur().folder?slug(cur().folder)+'/':'')+slug(cur().name)+'.png'};
function ndiInfo(){const n=(S.status&&S.status.ndi)||{},c=cur();const e=$('gndiinfo');if(!c||!c.ndi){e.textContent='Off. When on, it appears as an NDI source on this computer.';e.className='hint';return}
 e.className='hint'+(n.error?' err':'');e.textContent=n.error||('Source name: "'+((S.project.ndi_prefix||'Stat Graphics')+' - '+(c.folder?c.folder+' / ':'')+c.name)+'"')}
function popInfo(){const g=cur();if(!g)return;show('popOpts',!!g.popup);if(!g.popup){cState();return}
 const on=((S.status&&S.status.popups)||[]).includes(gi);
 $('gpopinfo').textContent=on?'On air now.':'Transparent on air until the next point. Tip: use Player "Last player to score" and Game "Last point" items.';
 $('gpopinfo').className='hint'+(on?' ok':'');cState()}
function cState(){const g=cur();let t='';if(hidden.all)t='Hidden on air right now (an item has no value)';
 else if(g&&g.popup&&!((S.status&&S.status.popups)||[]).includes(gi))t='Pop-up: transparent on air until the next point';$('cstate').textContent=t;$('cstate').title=t}
function renderGraphic(){const g=cur();if(document.activeElement!==$('gquick')){$('gquick').value='';$('gqmsg').textContent='';$('gqmsg').className='hint'}$('gpop').checked=!!g.popup;$('gpopon').value=g.popup_on||'U';$('gpopsecs').value=g.popup_secs||5;popInfo();$('gndi').checked=!!cur().ndi;ndiInfo();$('gname').value=cur().name;renderFolderSel();fileLabel();buildPlayerSel($('gplayer'),'(none)',cur().player||'')}
function buildOppHs(){const el=$('s_opphs');if(document.activeElement===el)return;const st=S.status||{},id=((st.team_ids||{}).O)||'',v=S.project.opp_headshots||'';
 el.innerHTML='';opt(el,'','Auto'+(id?' - '+id+' folder':' - team ID folder'));(st.hs_folders||[]).forEach(f=>opt(el,f,f));
 if(v&&![...el.options].some(o=>o.value===v))opt(el,v,v+' (folder missing)');el.value=v}
$('s_opphs').onchange=e=>{if(e.target.value)S.project.opp_headshots=e.target.value;else delete S.project.opp_headshots;logoChanged();webFill(true)};
function buildLogoSels(){
 const L=(S.status&&S.status.logos)||{files:[],auto_opp:'',auto_our:''},P=S.project;
 const fill=(el,val,auto,who)=>{const was=document.activeElement===el;if(was)return;el.innerHTML='';
  opt(el,'auto','Auto'+(auto?' - '+auto:' (no '+who+' match)'));opt(el,'none','(No logo)');L.files.forEach(f=>opt(el,f,f));
  if(val&&val!=='auto'&&val!=='none'&&![...el.options].some(o=>o.value===val))opt(el,val,val+' (file missing)');el.value=val||'auto'};
 buildOppHs();fill($('h_opp'),P.opp_logo,L.auto_opp,'opponent');fill($('s_ourlogo'),P.our_logo,L.auto_our,'our team');
 $('h_opp').title=$('h_opp').selectedOptions[0]?$('h_opp').selectedOptions[0].textContent:'';
}
async function logoChanged(){save();await flush();preview()}
$('h_opp').onchange=e=>{S.project.opp_logo=e.target.value;$('h_opp').title=e.target.selectedOptions[0].textContent;logoChanged()};
$('s_ourlogo').onchange=e=>{S.project.our_logo=e.target.value;logoChanged()};
$('i_psrc').addEventListener('change',()=>fillInsp());
$('tAddLogo').onclick=()=>{const it=Object.assign({id:rid(),kind:'photo',x:cx(),y:cy()},D_PH,SH,{photo_src:'opp_logo',w:400,h:400,fit:'contain',shape:'rect',radius:0,border:0,opacity:100});addItem(it)};
$('btnLogo').onclick=()=>$('fileLogo').click();
$('fileLogo').onchange=async e=>{let n=0;for(const f of e.target.files){if(await upload('logo',f))n++}e.target.value='';await poll();preview();if(n)toast(n+' logo file(s) added.')};
$('btnLogoOpen').onclick=()=>fetch('/api/open?what=logos',{method:'POST'});
const seasonCols=()=>((S.status&&S.status.season)||{columns:[]}).columns;
function renderSeason(){const I=((S.status&&S.status.season)||{info:{}}).info,e=$('ssInfo');e.innerHTML='';
 [['U','Our team'],['O','Opponent']].forEach(([k,lab])=>{const v=I[k];const d=document.createElement('div');const t=document.createElement('span');t.style.flex='1';d.appendChild(t);
  if(v){t.textContent=lab+': '+(v.title||v.file)+(v.asof?' ('+(v.source==='web'?'from the web, ':'')+'as of '+v.asof+')':'')+' - '+v.players+' players';const a=document.createElement('button');a.className='sm danger';a.textContent='Remove';
   a.setAttribute('aria-label','Remove '+lab+' season stats');
   a.onclick=async()=>{await fetch('/api/season_clear?side='+k,{method:'POST'});await poll();fillInsp();preview();toast(lab+' season stats removed.','info')};d.appendChild(a)}
  else t.textContent=lab+': none loaded';e.appendChild(d);
  if(v&&v.checks&&v.checks.length)e.appendChild(checkList(v.checks,lab+': possible mistakes in these season numbers'))})}
function checkList(list,title){const u=document.createElement('ul');u.className='chk';u.setAttribute('aria-label',title);u.title=title;
 list.slice(0,6).forEach(c=>{const li=document.createElement('li');li.textContent=c;u.appendChild(li)});
 if(list.length>6){const li=document.createElement('li');li.textContent='+'+(list.length-6)+' more';u.appendChild(li)}return u}
/* ---------- headshot crop editor ---------- */
let CR={folders:[],files:[],cur:null,rect:[0,0,1,1]};
const crOpen=()=>!$('cropper').hidden;
async function openCropper(rel){
 let j;try{j=await (await fetch('/api/headshots')).json()}catch(e){toast('Cannot reach the app - is it still running?','err');return}
 CR.folders=j.folders||[];const sel=$('crFolder');sel.innerHTML='';
 CR.folders.forEach(f=>opt(sel,f.folder,f.folder?f.folder+' ('+f.files.length+')':'Main folder - our team ('+f.files.length+')'));
 const want=rel?(rel.includes('/')?rel.split('/')[0]:''):(((S.status||{}).team_ids||{}).O||'');
 if(CR.folders.some(f=>f.folder===want))sel.value=want;
 $('cropper').hidden=false;$('crClose').focus();crFolder(rel);
}
function closeCropper(){$('cropper').hidden=true;$('btnHsCrop').focus()}
function crFolder(rel){const f=CR.folders.find(x=>x.folder===$('crFolder').value);CR.files=f?f.files:[];const g=$('crGrid');g.innerHTML='';
 $('crBg').disabled=!CR.files.some(x=>!x.cut);$('crBgUndo').disabled=!(f&&f.with_bg);
 if(!CR.files.length){const d=document.createElement('div');d.className='crempty';d.textContent='No headshots yet. Use Settings \u2192 From a team website \u2192 Get headshots, or Add headshots.';g.appendChild(d);CR.cur=null;crShow();return}
 CR.files.forEach(x=>{const b=document.createElement('button');b.dataset.f=x.f;b.setAttribute('aria-label','Photo '+x.name+(x.crop?' (cropped)':''));
  const im=document.createElement('img');im.alt='';im.loading='lazy';im.src='/api/headshot_img?size=200&f='+encodeURIComponent(x.f)+'&v='+x.v;
  const t=document.createElement('span');t.textContent=/^\d+$/.test(x.name)?'#'+x.name:x.name;b.append(im,t);
  if(x.crop){const c=document.createElement('span');c.className='ct';c.textContent='CROPPED';b.appendChild(c)}
  if(x.cut){const c=document.createElement('span');c.className='ct cut';c.textContent='NO BG';b.appendChild(c)}
  b.onclick=()=>crPick(x.f);g.appendChild(b)});
 crPick(rel&&CR.files.some(x=>x.f===rel)?rel:CR.files[0].f)}
function crPick(f){CR.cur=CR.files.find(x=>x.f===f)||null;[...$('crGrid').querySelectorAll('button')].forEach(b=>b.classList.toggle('act',b.dataset.f===f));
 CR.rect=CR.cur&&CR.cur.crop?CR.cur.crop.slice():[0,0,1,1];crShow()}
function crShow(){const img=$('crImg');$('crWrap').style.display=CR.cur?'':'none';['crSave','crAll','crReset'].forEach(i=>$(i).disabled=!CR.cur);if(!CR.cur)return;
 $('crReset').disabled=!CR.cur.crop;img.onload=()=>{crFit();if(CR.cur&&!CR.cur.crop)CR.rect=crAspect([0,0,1,1]);crDraw()};img.src='/api/headshot_img?orig=1&size=1600&f='+encodeURIComponent(CR.cur.f)+'&v='+CR.cur.v;
 $('crInfo').textContent=(CR.cur.crop?'This photo is cropped. ':'')+'Drag the box to move it, drag a corner to resize. The darker part is cut off.'}
function crFit(){const img=$('crImg'),st=$('crStage');if(!img.naturalWidth)return;const k=Math.min((st.clientWidth-40)/img.naturalWidth,(st.clientHeight-40)/img.naturalHeight);
 img.style.width=Math.floor(img.naturalWidth*k)+'px';img.style.height=Math.floor(img.naturalHeight*k)+'px'}
new ResizeObserver(()=>{if(crOpen()){crFit();crDraw()}}).observe($('crStage'));
function crDraw(){const img=$('crImg'),W=img.clientWidth,H=img.clientHeight,[x,y,w,h]=CR.rect,b=$('crBox');
 b.style.left=x*W+'px';b.style.top=y*H+'px';b.style.width=w*W+'px';b.style.height=h*H+'px'}
function crAspect(r,anchor){const a=Number($('crAspect').value),img=$('crImg');if(!a||!img.naturalWidth)return r;
 const W=img.naturalWidth,H=img.naturalHeight;let [x,y,w,h]=r;h=w*W/a/H;if(h>1){h=1;w=h*H*a/W}if(y+h>1)y=1-h;if(x+w>1)x=1-w;return [Math.max(0,x),Math.max(0,y),w,h]}
$('crAspect').onchange=()=>{CR.rect=crAspect(CR.rect);crDraw()};
$('crBox').addEventListener('pointerdown',e=>{
 e.preventDefault();const img=$('crImg'),W=img.clientWidth,H=img.clientHeight,c=e.target.dataset.c||'',r0=CR.rect.slice(),sx=e.clientX,sy=e.clientY,a=Number($('crAspect').value);
 const ratio=a?a*img.naturalHeight/img.naturalWidth:0;   /* w/h in fractions */
 const mv=ev=>{let dx=(ev.clientX-sx)/W,dy=(ev.clientY-sy)/H,[x,y,w,h]=r0;const m=.03;
  if(!c){x=Math.min(Math.max(0,x+dx),1-w);y=Math.min(Math.max(0,y+dy),1-h)}
  else{let L=x,T=y,R=x+w,B=y+h;if(c.includes('w'))L=Math.min(Math.max(0,L+dx),R-m);if(c.includes('e'))R=Math.max(Math.min(1,R+dx),L+m);
   if(c.includes('n'))T=Math.min(Math.max(0,T+dy),B-m);if(c.includes('s'))B=Math.max(Math.min(1,B+dy),T+m);
   if(ratio){const nw=R-L;let nh=nw/ratio;if(c.includes('n')){T=B-nh;if(T<0){T=0;nh=B;const w2=nh*ratio;if(c.includes('w'))L=R-w2;else R=L+w2}}else{B=T+nh;if(B>1){B=1;nh=1-T;const w2=nh*ratio;if(c.includes('w'))L=R-w2;else R=L+w2}}}
   x=L;y=T;w=R-L;h=B-T}
  CR.rect=[x,y,w,h];crDraw()};
 const up=()=>{removeEventListener('pointermove',mv);removeEventListener('pointerup',up)};addEventListener('pointermove',mv);addEventListener('pointerup',up)});
async function crPost(files,body,msg){try{const j=await (await fetch('/api/headshot_crop',{method:'POST',body:JSON.stringify(Object.assign({files},body))})).json();
  if(!j.ok){toast(j.error||'Crop failed','err');return false}toast(msg(j.done));
  const keep=CR.cur&&CR.cur.f,fd=$('crFolder').value;const r=await (await fetch('/api/headshots')).json();CR.folders=r.folders||[];$('crFolder').value=fd;crFolder(keep);preview();return true}
 catch(e){toast('Cannot reach the app - is it still running?','err');return false}}
$('crSave').onclick=()=>crPost([CR.cur.f],{box:CR.rect},n=>'Photo '+CR.cur.name+' cropped.');
$('crReset').onclick=()=>crPost([CR.cur.f],{reset:true},n=>'Photo '+CR.cur.name+' is back to the original.');
$('crAll').onclick=async()=>{const fd=$('crFolder').value,n=CR.files.length;
 if(!await ask({anchor:$('crAll'),title:'Crop all '+n+' photos in '+(fd||'the main folder')+' the same way?',msg:'Uses the same box on every photo. Works best when the team\u2019s photos are all framed alike. Originals are kept.',ok:'Crop all '+n}))return;
 crPost(CR.files.map(x=>x.f),{box:CR.rect},k=>k+' photos cropped.')};
$('crFolder').onchange=()=>crFolder();
async function crReload(){const keep=CR.cur&&CR.cur.f,fd=$('crFolder').value;try{const r=await (await fetch('/api/headshots')).json();CR.folders=r.folders||[];$('crFolder').value=fd;crFolder(keep)}catch(e){}}
async function bgRemove(anchor,force){const fd=$('crFolder').value;
 const j=await (await fetch('/api/bg_remove?folder='+encodeURIComponent(fd)+(force?'&force=1':''),{method:'POST'})).json();
 if(j.ndi_live){if(await ask({anchor,title:'Run Photoshop while NDI is live?',msg:'A graphic is being sent over NDI right now. Photoshop working in the background has made the NDI video stutter before. Best to do this when you are off air.',ok:'Run anyway',danger:true}))bgRemove(anchor,true);return}
 if(!j.ok){toast(j.error,'err');return}jobSeen=null;poll()}
$('crBg').onclick=e=>bgRemove(e.currentTarget).catch(()=>toast('Cannot reach the app - is it still running?','err'));
$('crBgUndo').onclick=async e=>{const fd=$('crFolder').value;
 if(!await ask({anchor:e.currentTarget,title:'Put the backgrounds back in '+(fd||'the main folder')+'?',msg:'The cut-out PNGs are removed and the original photos come back.',ok:'Put them back'}))return;
 const j=await (await fetch('/api/bg_restore?folder='+encodeURIComponent(fd),{method:'POST'})).json();
 if(!j.ok){toast(j.error,'err');return}toast(j.restored+' photo'+(j.restored===1?'':'s')+' back to the original.');crReload();preview()};
/* progress of the Photoshop job (status.job), shown as one updating message */
let jobSeen=null;
function jobUI(){const j=(S.status||{}).job;if(!j)return;const key=j.id+'|'+j.running+'|'+j.msg;if(key===jobSeen)return;const first=jobSeen===null&&!j.running;jobSeen=key;
 dropToasts('job');if(j.running){toast(j.msg,'info',600000,'job');return}if(first)return;
 if(j.error)toast(j.error,'err',20000);else toast(j.msg+(j.failed.length?' Not done: '+j.failed.join('; '):''),j.failed.length?'info':'ok',j.failed.length?20000:6000);
 if(crOpen())crReload();preview()}$('crClose').onclick=closeCropper;
$('btnHsCrop').onclick=()=>openCropper();
$('cropThis').onclick=()=>{const n=$('note').textContent,m=/^Photo: (.+)$/.exec(n);if(!m){toast('No photo file is shown for this item right now.','info');return}openCropper(m[1])};

/* ---------- from a team website (headshots + season stats) ---------- */
const wEdited={U:false,O:false};
function webFill(force){const sd=$('w_side').value,st=S.status||{},sug=((st.web_sites||{})[sd])||'',id=(sd==='O'&&S.project.opp_headshots)||((st.team_ids||{})[sd])||'';
 if(force||!wEdited[sd]){if(document.activeElement!==$('w_url'))$('w_url').value=sug;if(document.activeElement!==$('w_team'))$('w_team').value=id}
 $('w_hint').textContent=sug?'Suggested from the feed ('+((st.names||{})[sd]||'')+'). Check it opens the right team.':'Paste any page from the team\u2019s site: .../sports/<sport>/roster or .../stats';}
$('w_side').onchange=()=>{webFill(true);$('w_result').textContent=''};
$('w_url').oninput=()=>{wEdited[$('w_side').value]=true};$('w_team').oninput=()=>{wEdited[$('w_side').value]=true};
async function webBusy(btn,label,fn){const was=btn.textContent;btn.disabled=true;btn.textContent=label;try{await fn()}catch(e){toast('Cannot reach the app - is it still running?','err')}finally{btn.disabled=false;btn.textContent=was}}
try{$('w_bg').checked=!!store.get('wbg',false)}catch(e){}$('w_bg').onchange=e=>store.set('wbg',e.target.checked);
$('w_hs').onclick=()=>webBusy($('w_hs'),'Downloading\u2026',async()=>{
 const q='bg='+($('w_bg').checked?1:0)+'&side='+$('w_side').value+'&team='+encodeURIComponent($('w_team').value.trim())+'&replace='+($('w_replace').checked?1:0)+'&url='+encodeURIComponent($('w_url').value.trim());
 const j=await (await fetch('/api/web_headshots?'+q,{method:'POST'})).json(),R=$('w_result');R.innerHTML='';
 if(!j.ok){toast(j.error,'err');R.textContent=j.error;R.className='hint err';return}
 R.className='hint';const line=(t,list)=>{if(!list.length)return;const d=document.createElement('div');const b=document.createElement('b');b.textContent=t+' ('+list.length+'): ';d.append(b,list.join(', '));R.appendChild(d)};
 line('Saved',j.saved);line('Already had - kept',j.kept);line('No photo on the site',j.missing);line('Could not download',j.failed);
 const f=document.createElement('div');f.textContent='Folder: '+j.folder;R.appendChild(f);
 toast('Saved '+j.saved.length+' headshot'+(j.saved.length===1?'':'s')+(j.kept.length?' ('+j.kept.length+' already there, kept)':'')+'.',j.saved.length||j.kept.length?'ok':'err');preview();
 if(j.bg==='started'){jobSeen=null;poll()}else if(j.bg){toast(j.bg,'info',15000);const d=document.createElement('div');d.textContent=j.bg;R.appendChild(d)}});
$('w_stats').onclick=()=>webBusy($('w_stats'),'Reading\u2026',async()=>{
 const sd=$('w_side').value,j=await (await fetch('/api/web_season?side='+sd+'&url='+encodeURIComponent($('w_url').value.trim()),{method:'POST'})).json(),R=$('w_result');R.innerHTML='';
 if(!j.ok){toast(j.error,'err');R.textContent=j.error;R.className='hint err';return}
 R.className='hint';R.textContent='Loaded '+j.players+' players and '+j.columns+' stat columns from '+j.url;
 if(j.checks.length)R.appendChild(checkList(j.checks,'Possible mistakes'));
 await poll();fillInsp();preview();
 toast('Loaded '+j.players+' players from the web'+(j.checks.length?' - '+j.checks.length+' possible mistake'+(j.checks.length>1?'s':'')+' found, see Settings':'')+'.',j.checks.length?'info':'ok',j.checks.length?8000:3500)});
$('btnSeason').onclick=()=>$('fileSeason').click();
$('w_pdf').onclick=()=>{$('ss_side').value=$('w_side').value;$('fileSeason').click()};
$('fileSeason').onchange=async e=>{const f=e.target.files[0];e.target.value='';if(!f)return;
 try{const r=await fetch('/api/upload?kind=season&side='+$('ss_side').value+'&name='+encodeURIComponent(f.name),{method:'POST',body:f});const j=await r.json();
  if(!j.ok){toast(j.error||'Upload failed','err');return}await poll();fillInsp();preview();toast('Loaded '+j.players+' players and '+j.columns+' stat columns for '+($('ss_side').value==='O'?'the opponent':'our team')+'.'+((j.checks||[]).length?' '+j.checks.length+' possible mistake'+(j.checks.length>1?'s':'')+' found - see Settings.':''),(j.checks||[]).length?'info':'ok',(j.checks||[]).length?8000:3500)}
 catch(err){toast('Upload failed - is the app still running?','err')}};
function renderSettings(){const p=S.project;renderSeason();webFill();$('s_logo').value=p.logo_dir||'';buildLogoSels();$('s_feed').value=p.feed_url;$('s_int').value=p.interval;$('s_out').value=p.output_dir;$('s_our').value=p.our_team;$('s_hs').value=p.headshot_dir||''}
function buildAll(){renderList();renderGraphic();renderSettings();buildFonts();sel=null;fillInsp();preview()}

$('gname').oninput=e=>{cur().name=e.target.value||'Graphic';renderList();fileLabel();save()};
$('gname').onchange=()=>{cur().name=uniq(cur().name||'Graphic',gi,folderOf(cur()));renderList();renderGraphic();save()};
$('gfolder').onchange=e=>moveGraphic(gi,e.target.value);
$('gplayer').onchange=e=>{cur().player=e.target.value;changed()};
/* ---------- quick player switch: type a jersey number + Enter ---------- */
let qTeam=store.get('qteam','U');
function qUI(){$('gqU').setAttribute('aria-pressed',qTeam==='U'?'true':'false');$('gqO').setAttribute('aria-pressed',qTeam==='O'?'true':'false')}
$('gqU').onclick=()=>{qTeam='U';store.set('qteam','U');qUI();qMatch();$('gquick').focus()};
$('gqO').onclick=()=>{qTeam='O';store.set('qteam','O');qUI();qMatch();$('gquick').focus()};qUI();
const nk=x=>String(x||'').replace(/^0+(?=\d)/,'');
function qMatch(){const v=$('gquick').value.trim(),m=/^([uohvUOHV])?\s*#?\s*(\d{1,3})$/.exec(v),e=$('gqmsg');e.className='hint';
 if(!v){e.textContent='';return null}if(!m){e.textContent='Type a jersey number, e.g. 23 (o23 = opponent)';return null}
 const t=(m[1]||qTeam).toUpperCase(),ro=((S.status||{}).roster||{})[t]||[],p=ro.find(x=>nk(x.num)===nk(m[2])),who=t==='U'?'our team':t==='O'?'the opponent':t==='H'?'home':'visitors';
 if(!p){e.className='hint err';e.textContent=ro.length?'No #'+m[2]+' on '+who+'\u2019s roster':'No roster yet - wait for the feed';return null}
 e.textContent='Enter \u2192 #'+p.num+' '+p.name+' ('+who+')';return {t,p}}
function qApply(){const r=qMatch(),e=$('gqmsg');if(!r)return;const g=cur();g.player=r.t+':'+r.p.num;
 buildPlayerSel($('gplayer'),'(none)',g.player);changed();flush();
 e.className='hint ok';e.textContent='On air: #'+r.p.num+' '+r.p.name+' on '+g.name;$('gquick').select()}
$('gquick').addEventListener('input',qMatch);
$('gquick').addEventListener('keydown',e=>{if(e.key==='Enter'){e.preventDefault();qApply()}else if(e.key==='Escape'){e.preventDefault();e.stopPropagation();$('gquick').value='';qMatch();$('gquick').blur()}});
$('gndi').onchange=e=>{cur().ndi=e.target.checked;save();renderList();ndiInfo()};
$('gpop').onchange=e=>{const g=cur();g.popup=e.target.checked;if(g.popup){if(!g.popup_on)g.popup_on='U';if(!g.popup_secs)g.popup_secs=5}save();renderGraphic();renderList()};
$('gpopon').onchange=e=>{cur().popup_on=e.target.value;save()};
$('gpopsecs').oninput=e=>{const v=Number(e.target.value);if(v>0){cur().popup_secs=Math.min(120,v);save()}};
$('gpoptest').onclick=()=>{const secs=cur().popup_secs||5;fetch('/api/popup_test?i='+gi,{method:'POST'}).then(()=>toast('Pop-up on air for '+secs+' s (test).','info',2500)).catch(()=>toast('Cannot reach the app - is it still running?','err'))};
$('gFolder').onclick=addFolder;
$('gNew').onclick=()=>{const f=folderOf(cur());addGraphic({name:uniq('Graphic',-1,f),background:'',folder:f,player:'',items:[]});save();buildAll()};
$('gDup').onclick=()=>{const c=JSON.parse(JSON.stringify(cur()));c.name=uniq(c.name+' copy',-1,folderOf(c));c.items.forEach(i=>i.id=rid());addGraphic(c);save();buildAll()};
$('gDel').onclick=async()=>{if(!await ask({anchor:$('gDel'),title:'Delete graphic "'+cur().name+'"?',msg:'This removes it from the editor. There is no undo.',ok:'Delete graphic',danger:true}))return;S.project.graphics.splice(gi,1);
 if(!S.project.graphics.length)S.project.graphics.push({name:'Graphic 1',background:'',folder:'',player:'',items:[]});gi=Math.max(0,gi-1);save();buildAll()};
$('gAll').onclick=async()=>{
 const body=document.createElement('div'),sl=document.createElement('select'),info=document.createElement('div');sl.setAttribute('aria-label','Team');info.className='hint';
 opt(sl,'U','Your team'+((S.status.names||{}).U?' - '+S.status.names.U:''));opt(sl,'O','Opponent'+((S.status.names||{}).O?' - '+S.status.names.O:''));
 const plan=()=>{const tm=sl.value,ro=(S.status.roster||{})[tm]||[],fol=((S.status.names||{})[tm]||'Team')+' players';
  info.textContent=ro.length?'Creates '+ro.length+' graphics in the folder "'+fol+'".':'No roster yet - wait for the feed to load, then try again.';return {tm,ro,fol}};
 sl.onchange=plan;plan();body.append(sl,info);
 if(!await ask({anchor:$('gAll'),title:'Make a card for every player',msg:'Make a copy of this graphic for every player on which team?',body,ok:'Create cards',validate:()=>plan().ro.length?'':'No roster yet - wait for the feed to load, then try again.'}))return;
 const {tm,ro,fol}=plan(),P=S.project;P.folders=P.folders||[];if(!P.folders.includes(fol))P.folders.push(fol);
 ro.forEach(p=>{const c=JSON.parse(JSON.stringify(cur()));c.items.forEach(i=>i.id=rid());c.folder=fol;c.player=tm+':'+p.num;c.name=uniq('#'+p.num+' '+p.name,-1,fol);P.graphics.push(c)});
 save();buildAll();toast('Created '+ro.length+' graphics in "'+fol+'".')};
for(const [id,k] of [['s_feed','feed_url'],['s_int','interval'],['s_out','output_dir'],['s_our','our_team'],['s_hs','headshot_dir'],['s_logo','logo_dir']])
 $(id).oninput=e=>{S.project[k]=k==='interval'?Number(e.target.value):e.target.value;save()};

/* ---------- settings drawer ---------- */
const setOpen=()=>document.body.classList.contains('set-open');
function openSettings(){document.body.classList.add('set-open');$('btnSettings').setAttribute('aria-expanded','true');$('btnSetClose').focus()}
function closeSettings(focus){if(!setOpen())return;document.body.classList.remove('set-open');$('btnSettings').setAttribute('aria-expanded','false');if(focus)$('btnSettings').focus()}
$('btnSettings').onclick=()=>setOpen()?closeSettings(true):openSettings();
$('btnSetClose').onclick=()=>closeSettings(true);

/* ---------- adding / removing items ---------- */
const cx=()=>Math.round(($('pv').naturalWidth||1920)/2),cy=()=>Math.round(($('pv').naturalHeight||1080)/2);
function lastOf(kind){return [...cur().items].reverse().find(i=>kindOf(i)===kind)||{}}
function addItem(it){cur().items.push(it);sel=it.id;fillInsp();changed()}
$('tAdd').onclick=()=>{const last=lastOf('text');
 const it=Object.assign({id:rid(),kind:'text',stat:'U:SCORE',text:'',prefix:'',suffix:'',case:'',player:'',x:cx(),y:cy(),font:last.font||'',size:300,color:last.color||'#ffffff',align:'center',stroke:last.stroke||0,stroke_color:last.stroke_color||'#000000'},SH);
 for(const k in SH)if(last[k]!==undefined)it[k]=last[k];addItem(it)};
$('tAddPh').onclick=()=>{const last=lastOf('photo');
 const it=Object.assign({id:rid(),kind:'photo',x:cx(),y:cy()},D_PH,SH);for(const k in Object.assign({},D_PH,SH))if(last[k]!==undefined&&k!=='player')it[k]=last[k];addItem(it)};
function dupSel(){const its=selItems();if(!its.length)return;
 const cs=its.map(it=>Object.assign({},it,{id:rid(),x:it.x+20,y:it.y+20}));cur().items.push(...cs);
 ms=cs.map(c=>c.id);sel=ms[ms.length-1];fillInsp();changed()}
function delSel(){const on=ids();if(!on.length)return;cur().items=cur().items.filter(i=>!on.includes(i.id));sel=null;ms=[];fillInsp();changed()}
$('tDup').onclick=dupSel;$('tDel').onclick=delSel;$('mDup').onclick=dupSel;$('mDel').onclick=delSel;
document.addEventListener('keydown',e=>{
 if(crOpen()){if(e.key==='Escape'&&!popDone){e.preventDefault();closeCropper()}return}
 if(['INPUT','SELECT','TEXTAREA'].includes(document.activeElement.tagName))return;
 if(/^[0-9]$/.test(e.key)&&!e.ctrlKey&&!e.metaKey&&!e.altKey){e.preventDefault();const q=$('gquick');q.value=e.key;q.focus();qMatch();return}
 if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='z'){e.preventDefault();e.shiftKey?redo():undo();return}
 if(e.ctrlKey&&!e.metaKey&&e.key.toLowerCase()==='y'){e.preventDefault();redo();return}
 if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='a'){e.preventDefault();setSel(cur().items.map(i=>i.id));return}
 if(e.key==='Escape'){if(setOpen()){closeSettings(true);return}setSel([]);return}
 const its=selItems();if(!its.length)return;
 const s=e.shiftKey?10:1,m={ArrowLeft:[-s,0],ArrowRight:[s,0],ArrowUp:[0,-s],ArrowDown:[0,s]}[e.key];
 if(m){e.preventDefault();its.forEach(i=>{i.x+=m[0];i.y+=m[1]});syncFields();changed()}
 else if(e.key==='Delete'||e.key==='Backspace'){e.preventDefault();delSel()}
});

/* ---------- uploads ---------- */
async function upload(kind,f){
 try{const r=await fetch('/api/upload?kind='+kind+'&name='+encodeURIComponent(f.name),{method:'POST',body:f});const j=await r.json();
  if(!j.ok){toast((j.error||'Upload failed')+' ('+f.name+')','err');return null}return j}
 catch(e){toast('Upload failed ('+f.name+') - is the app still running?','err');return null}
}
async function uploadBg(f){const j=await upload('bg',f);if(j){cur().background=j.file;changed()}}
async function uploadFont(f){const j=await upload('font',f);if(j){S.fonts=j.fonts;buildFonts();fillInsp();toast('Font added: '+f.name)}}
$('btnBg').onclick=()=>$('fileBg').click();$('hintBg').onclick=()=>$('fileBg').click();$('fileBg').onchange=e=>{if(e.target.files[0])uploadBg(e.target.files[0]);e.target.value=''};
$('addFont').onclick=e=>{e.preventDefault();$('fileFont').click()};$('fileFont').onchange=e=>{if(e.target.files[0])uploadFont(e.target.files[0]);e.target.value=''};
$('btnHs').onclick=()=>$('fileHs').click();
$('fileHs').onchange=async e=>{let n=0;for(const f of e.target.files){if(await upload('headshot',f))n++}e.target.value='';if(n)toast(n+' headshot file(s) added.');S.status.last='';preview()};
$('btnHsOpen').onclick=()=>fetch('/api/open?what=headshots',{method:'POST'});
const st=$('stage');
['dragenter','dragover'].forEach(n=>window.addEventListener(n,ev=>{ev.preventDefault();if(ev.dataTransfer&&[...ev.dataTransfer.types].includes('Files'))st.classList.add('drop')}));
window.addEventListener('dragleave',ev=>{if(!ev.relatedTarget)st.classList.remove('drop')});
window.addEventListener('drop',ev=>{ev.preventDefault();st.classList.remove('drop');const f=ev.dataTransfer&&ev.dataTransfer.files[0];
 if(f)/\.(ttf|otf|ttc)$/i.test(f.name)?uploadFont(f):uploadBg(f)});
new ResizeObserver(()=>{if(!dragging)drawHandles()}).observe($('pv'));

/* ---------- status ---------- */
$('btnRun').onclick=()=>{S.project.running=!S.project.running;save();renderStatus()};
$('btnNow').onclick=()=>{fetch('/api/refresh',{method:'POST'}).then(()=>toast('Updating now…','info',1800)).catch(()=>toast('Cannot reach the app - is it still running?','err'))};
$('btnOpen').onclick=()=>fetch('/api/open?what=output',{method:'POST'});
function ageOf(t){const m=/^(\d+):(\d+):(\d+)$/.exec(t||'');if(!m)return null;const d=new Date();d.setHours(+m[1],+m[2],+m[3],0);let a=(Date.now()-d)/1000;if(a<-60)a+=86400;return Math.max(0,a)}
const fmtAge=a=>a<60?Math.round(a)+' s ago':a<3600?Math.round(a/60)+' min ago':Math.floor(a/3600)+' h ago';
/* plain-language version of the engine's feed error (the raw text stays in the tooltip) */
function plainErr(e){const m=e.replace(/^Feed error:\s*/,'');
 if(/No such file|Errno 2/.test(m))return 'Feed file not found: '+((/'([^']+)'/.exec(m)||[])[1]||m);
 if(/timed out|timeout/i.test(m))return 'The feed did not answer in time - check the internet connection.';
 if(/Name or service not known|nodename nor servname|getaddrinfo|Temporary failure in name resolution|Network is unreachable/i.test(m))return 'Cannot reach the feed server - check the internet connection and the feed URL.';
 if(/Connection refused|Connection reset/i.test(m))return 'The feed server refused the connection.';
 const h=/HTTP Error (\d+)/.exec(m);if(h)return 'The feed server answered with error '+h[1]+' - check the feed URL.';
 if(/not well-formed|syntax error|ParseError|no element found/i.test(m))return 'The feed sent something that is not stats XML - check the feed URL.';
 return m}
function renderStatus(){
 const s=S.status||{},run=S.project.running,n=Object.keys(s.written||{}).length,iv=Math.max(5,Number(S.project.interval)||60),a=ageOf(s.last);
 const ago=s.last?(a==null?s.last:fmtAge(a)):'';let st,cls,l1,l2;
 if(offline){st='App not responding';cls='bad';l1='';l2='Cannot reach the app - is it still running?'}
 else if(s.error){st=/^Feed error/.test(s.error)?'Feed error':'Problem';cls='bad';l1=ago?'last good data '+ago:'no data yet';l2=/^Feed error/.test(s.error)?plainErr(s.error):s.error}
 else if(!s.last){st=s.stale?'Using saved data':'Waiting for feed';cls='warn';l1=s.stale?'from the last time the app ran':''}
 else if(!run){st='Paused';cls='warn';l1='updated '+ago}
 else if(a!=null&&a>Math.max(30,iv*3)){st='Stale';cls='warn';l1='updated '+ago+' · every '+iv+' s'}
 else{st='Live';cls='ok';l1='updated '+ago+' · every '+iv+' s'}
 if(!l2)l2=[s.summary||'waiting for feed',s.lastscore||''].filter(Boolean).join('   ·   ');
 $('hState').textContent=st;$('hAge').textContent=l1;$('status').textContent=l2;$('hDot').className='dot '+cls;$('health').className='health '+(cls==='ok'?'':cls);
 $('health').title=[st+(l1?' - '+l1:''),(run?'Running':'Paused')+' · every '+iv+' s',s.summary,s.lastscore,s.stale?'(saved data)':'',s.last?'Fetched '+s.last:'',n?n+' file'+(n>1?'s':'')+' written':'',s.error].filter(Boolean).join('\n');
 const b=$('btnRun');b.textContent=run?'Pause':'Resume';b.classList.toggle('warnb',!run);b.setAttribute('aria-pressed',run?'false':'true');
 const ne=ndiErr(),nb=$('ndiBadge');nb.hidden=!ne;nb.textContent='NDI not working';nb.title=ne;
}
async function poll(){
 try{S.status=await (await fetch('/api/status')).json();offline=false;
  const sig=JSON.stringify([S.status.catalog,S.status.roster,S.status.leaders,S.status.names,S.status.logos,S.status.season,S.status.web_sites,S.status.team_ids,S.status.hs_folders]);
  if(sig!==lastSig){lastSig=sig;buildLogoSels();renderSeason();webFill();buildPlayerSel($('gplayer'),'(none)',cur().player||'');if(!dragging)fillInsp()}
  if(S.status.last!==lastFetch){lastFetch=S.status.last;if(!dragging)preview()}
  const ne=ndiErr(),pp=JSON.stringify(S.status.popups||[]);if(ne!==poll.ne||pp!==poll.pp){poll.ne=ne;poll.pp=pp;renderList();popInfo()}
  liveVal();renderStatus();ndiInfo();jobUI()}catch(e){offline=true;renderStatus()}
}
(async()=>{S=await (await fetch('/api/state')).json();lastSig=JSON.stringify([S.status.catalog,S.status.roster,S.status.leaders,S.status.names,S.status.logos,S.status.season,S.status.web_sites,S.status.team_ids]);lastFetch=S.status.last;poll.ne=ndiErr();poll.pp=JSON.stringify(S.status.popups||[]);buildAll();histInit();renderStatus();setInterval(poll,2000)})();
</script></body></html>
"""


def main():
    global ENGINE
    for d in (HOME, ASSETS, FONTS, HEADSHOTS, LOGOS):
        os.makedirs(d, exist_ok=True)
    url = "http://127.0.0.1:%d" % PORT
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    except OSError:
        print("Stat Graphics seems to be running already. Opening", url)
        webbrowser.open(url)
        return
    ENGINE = Engine()
    threading.Thread(target=ENGINE.loop, daemon=True).start()
    print("Stat Graphics is running at", url)
    print("Projects, headshots and PNGs live in", HOME)
    print("Press Control + C to quit.")
    if not os.environ.get("STATGFX_NOBROWSER"):
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()

    def bye(*_):
        raise SystemExit(0)
    for sig in ("SIGTERM", "SIGHUP"):            # shutdown / closing Terminal -> save, then exit cleanly
        if hasattr(signal, sig):
            signal.signal(getattr(signal, sig), bye)
    try:
        srv.serve_forever()
    except (KeyboardInterrupt, SystemExit):
        pass
    finally:
        try:
            save_project(ENGINE.project)
        except Exception as e:
            print("Could not save on exit:", e)
        print("\nSaved and stopped.")


if __name__ == "__main__":
    main()
