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
import urllib.parse, urllib.request, webbrowser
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
            "catalog": catalog, "pkeys": pstats, "important": important, "ratio": ratio, "leaders": leaders, "last_scorers": last_scorers, "fetched": time.strftime("%H:%M:%S")}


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
    if best:
        top = max(best.values(), key=lambda c: c[0])
        ls["A"] = {"side": top[1], "num": top[2]}
    newest = max(cands, key=lambda c: c[0])
    lower = [c[0] for c in cands if c[0] < newest[0]]
    return ls, {"pts": str(newest[0] - (max(lower) if lower else 0)),
                "type": SHOT_TYPES.get(newest[3].upper(), newest[3].title())}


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
                ls[side], ls["A"], last = num, {"side": side, "num": num}, {"pts": "1", "type": kind}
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
    return out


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


def item_text(it, g, feed):
    st = it.get("stat", "")
    if st == "CUSTOM":
        core = it.get("text", "")
    elif st == "CALC":
        core = calc_text(it, g, feed)[0]
    elif feed is None:
        core = sample_for(st)
    else:
        core = value_for(feed, st, it.get("player") or g.get("player") or "")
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


def find_photo(p, feed, hs_dir):
    """<headshots>/<TEAMID>/13.png  first; our own team may also use <headshots>/13.png; default.png last."""
    num, side = p["num"], p["side"]
    tid = re.sub(r"[^A-Za-z0-9_-]+", "_", feed["teams"].get(side, {}).get("ID", ""))
    dirs = [os.path.join(hs_dir, tid)] if tid else []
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

def build_tile(im, w, h, fit, focus, shape, radius, border, bcol, opacity):
    sc = (min if fit == "contain" else max)(w / im.width, h / im.height)
    nw, nh = max(1, int(round(im.width * sc))), max(1, int(round(im.height * sc)))
    im = im.resize((nw, nh), Image.LANCZOS)
    tile = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ox = (w - nw) // 2
    oy = (h - nh) // 2 if fit == "contain" else int((h - nh) * (focus / 100.0))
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
        path = find_photo(pl, feed, hs_dir) if pl else None
        if path:
            note = "Photo: " + os.path.relpath(path, hs_dir)
        elif pl:
            tid = re.sub(r"[^A-Za-z0-9_-]+", "_", feed["teams"].get(pl["side"], {}).get("ID", ""))
            where = hs_dir if pl["side"] == feed["u"] else os.path.join(hs_dir, tid)
            note = "No photo found for #%s. Name it %s.png and put it in %s" % (pl["num"], pl["num"], where)
        else:
            note = "No player picked yet (or that player isn't in the feed)."
        ph1, ph2 = "#%s" % (pl["num"] if pl else "--"), "NO PHOTO"
    if not path and not preview:
        return box, note
    fit = it.get("fit", "cover")
    focus = max(0, min(100, num("focus", 30)))
    shape = it.get("shape", "rounded")
    radius, border = max(0, num("radius", 40)), max(0, num("border", 0))
    bcol, opacity = hex_rgb(it.get("border_color", "#ffffff")), max(0, min(100, num("opacity", 100))) / 100.0
    key = (path, _mtime(path) if path else ph1, w, h, fit, focus, shape, radius, border,
           bcol, opacity)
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
        tile = build_tile(src, w, h, fit, focus, shape, radius, border, bcol, opacity)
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
    boxes, notes = [], []
    for it in g.get("items", []):
        if (it.get("kind") or "text") == "photo":
            box, note = draw_photo_item(img, it, g, feed, hs_dir, preview, logos)
        else:
            box = draw_text_item(img, it, g, feed)
            note = calc_text(it, g, feed)[1] if it.get("stat") == "CALC" and feed is not None else ""
        boxes.append(box)
        notes.append(note)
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
        self.ndi = NDIOut()
        load_season()
        self.want_fetch, self.dirty, self.next = True, True, 0
        self.fonts = scan_fonts()

    def fetch(self):
        req = urllib.request.Request(self.project["feed_url"], headers={"User-Agent": "Mozilla/5.0"})
        root = ET.fromstring(urllib.request.urlopen(req, timeout=10).read())
        feed = build_feed(root, self.project.get("our_team", ""))
        self.track_scores(feed)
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
        st["tot"], st["pts"] = cur, pts
        st["watching"] = sum(1 for v in cur.values() if any(v.values()))
        self.track = st
        feed["last_scorers"] = json.loads(json.dumps(st["ls"]))
        if st["last"]:
            feed["game"]["LAST_SCORE_PTS"], feed["game"]["LAST_SCORE_TYPE"] = st["last"]["pts"], st["last"]["type"]
            for k, lab in (("LAST_SCORE_PTS", None), ("LAST_SCORE_TYPE", None)):
                if not any(e[0] == k for e in feed["catalog"]["game"]):
                    feed["catalog"]["game"].append([k, SPORT_LABELS.get(feed["sport"], {}).get(k) or GAME_LABELS.get(k, k)])

    def logo_cfg(self):
        p = self.project
        return {"dir": p.get("logo_dir") or LOGOS, "opp_logo": p.get("opp_logo") or "auto", "our_logo": p.get("our_logo") or "auto"}

    def render_all(self):
        with self.lock:
            p, feed = self.project, self.feed
            logos = self.logo_cfg()
        if not feed:
            return
        hs = p.get("headshot_dir") or HEADSHOTS
        used, err, ndi_on = set(), "", {}
        for i, g in enumerate(p["graphics"]):
            if not g.get("items") and not g.get("background"):
                continue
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
                    path = find_photo(pl, feed, hs) if pl else None
                    parts.append([path, _mtime(path) if path else 0, pl["num"] if pl else ""])
                else:
                    parts.append(item_text(it, g, feed))
            sig = hashlib.md5(json.dumps([g, parts, p["output_dir"], hs], sort_keys=True).encode()).hexdigest()
            if self.sigs.get(rel) == sig:
                continue                     # nothing changed -> don't touch the file
            try:
                img, _b, _n = render(g, feed, hs, logos=logos)
                save_png(img, p["output_dir"], rel)
                if rel in ndi_on:
                    self.ndi.set_frame(rel, ndi_on[rel], img)
                self.sigs[rel] = sig
                self.written[rel] = time.strftime("%H:%M:%S")
            except Exception as e:
                err = "%s: %s" % (rel, e)
        self.render_error = err
        self.ndi.sync(ndi_on)                    # switched-off graphics stop being sent

    def loop(self):
        while True:
            time.sleep(0.5)
            with self.lock:
                p = self.project
                due = p.get("running") and time.time() >= self.next
                do_fetch = due or self.want_fetch
                do_render = do_fetch or self.dirty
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
            self.project = p
            self.dirty = True
            self.next = min(self.next, time.time() + max(5, float(p.get("interval", 60) or 60)))
        save_project(p)

    def set_season(self, side, data):
        with self.lock:
            SEASON[side] = data
            save_season()
            self.sigs.clear()
            self.dirty = True
            self.want_fetch = True

    def season_status(self):
        info = {k: ({"title": v.get("title", ""), "asof": v.get("asof", ""), "file": v.get("file", ""), "players": len(v["players"])}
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
            roster, names, values = {}, {}, {}
            if f:
                for tok in ("U", "O", "H", "V"):
                    side = team_side(f, tok)
                    roster[tok] = [{"num": q["num"], "name": q["id"]["NAME"]}
                                   for q in sorted(f["players"].get(side, []), key=numkey)]
                    names[tok] = f["teams"].get(side, {}).get("NAME", "")
                    for k, v in f["teams"].get(side, {}).items():
                        values[tok + ":" + k] = v
                for k, v in f["game"].items():
                    values["G:" + k] = v
            return {"running": self.project.get("running"), "last": self.last,
                    "error": self.fetch_error or self.render_error, "stale": self.stale and not self.last,
                    "summary": self.summary, "written": self.written,
                    "logos": self.logo_status(f), "season": self.season_status(),
                    "lastscore": self.lastscore_text(),
                    "ndi": {"live": self.ndi.live(), "error": self.ndi.error if any(g.get("ndi") for g in self.project["graphics"]) else ""},
                    "sport": f["sport"] if f else "", "catalog": f["catalog"] if f else DEFAULT_CATALOG,
                    "roster": roster, "names": names, "leaders": f["leaders"] if f else [], "values": values}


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
                buf = io.BytesIO()
                img.save(buf, format="PNG", compress_level=1)
                return self.send(200, buf.getvalue(), "image/png",
                                 {"X-Boxes": json.dumps(boxes), "X-Notes": json.dumps(notes)})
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
                ENGINE.set_season(side, parsed)
                return self.send(200, {"ok": True, "players": len(parsed["players"]), "columns": len(parsed["columns"])})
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
<html><head><meta charset="utf-8"><title>Stat Graphics</title>
<style>
:root{--bg:#0f1115;--panel:#171a21;--line:#262b36;--tx:#e8eaf0;--mut:#8b93a7;--acc:#4c8dff;--ok:#3ecf8e;--bad:#ff6b6b}
*{box-sizing:border-box}
html,body{height:100%;margin:0;background:var(--bg);color:var(--tx);font:13px -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}
header{display:flex;align-items:center;gap:10px;padding:10px 16px;border-bottom:1px solid var(--line);background:var(--panel);height:53px}
h1{font-size:15px;margin:0;font-weight:600;margin-right:6px}
#status{flex:1;color:var(--mut);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.dot{display:inline-block;width:9px;height:9px;border-radius:50%;background:var(--mut);margin-right:7px}
.dot.ok{background:var(--ok)}.dot.bad{background:var(--bad)}.err{color:var(--bad)}
button,select,input{font:inherit;color:var(--tx)}
button{background:#232836;border:1px solid var(--line);border-radius:6px;padding:6px 11px;cursor:pointer}
button:hover{background:#2b3144}button.pri{background:var(--acc);border-color:var(--acc);color:#fff}
button.danger:hover{background:#4a2327}
input,select{background:#0f1218;border:1px solid var(--line);border-radius:6px;padding:6px 8px;width:100%}
input[type=color]{padding:2px;height:30px}
label{display:block;color:var(--mut);font-size:11px;margin:12px 0 4px;text-transform:uppercase;letter-spacing:.04em}
hr{border:0;border-top:1px solid var(--line);margin:16px 0 4px}
.mut{color:var(--mut);font-size:11px;margin-top:5px}
.row{display:flex;gap:6px;margin-top:8px}.row>*{flex:1}
main{display:grid;grid-template-columns:260px 1fr 300px;height:calc(100% - 53px)}
aside{padding:14px;overflow:auto;background:var(--panel)}
#left{border-right:1px solid var(--line)}#right{border-left:1px solid var(--line)}
.g{padding:7px 9px;border-radius:6px;cursor:pointer;margin-bottom:3px;display:flex;align-items:center;gap:6px}.g .nm{flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.ndi{font-size:10px;font-weight:700;padding:2px 6px;border-radius:9px;border:1px solid #3a4152;color:#8b93a7;background:transparent}.ndi.on{background:var(--ok);border-color:var(--ok);color:#06210f}.g:hover{background:#232836}.g.act{background:var(--acc);color:#fff}
.fh{display:flex;align-items:center;gap:6px;padding:6px 8px;border-radius:6px;cursor:pointer;color:var(--mut);font-weight:600;margin-top:4px}
.fh:hover{background:#232836}.fh.over{outline:2px dashed var(--acc)}.fh .x{margin-left:auto;opacity:.6}.fh .x+.x{margin-left:4px}.fh .x:hover{opacity:1;color:var(--tx)}.fn{color:var(--tx)}.kid{margin-left:14px}
#center{display:flex;align-items:center;justify-content:center;padding:18px;overflow:auto}
#stage{position:relative;line-height:0;background-color:#fff;
 background-image:linear-gradient(45deg,#cfd3da 25%,transparent 25%),linear-gradient(-45deg,#cfd3da 25%,transparent 25%),linear-gradient(45deg,transparent 75%,#cfd3da 75%),linear-gradient(-45deg,transparent 75%,#cfd3da 75%);
 background-size:20px 20px;background-position:0 0,0 10px,10px -10px,-10px 0;box-shadow:0 0 0 1px var(--line)}
#stage.drop{outline:3px dashed var(--acc)}
#pv{display:block;max-width:calc(100vw - 640px);max-height:calc(100vh - 110px);min-width:320px;user-select:none}
#handles{position:absolute;inset:0}
.h{position:absolute;border:1px dashed rgba(76,141,255,.8);cursor:move;touch-action:none}
.h.sel{border:2px solid var(--acc);background:rgba(76,141,255,.18)}
#selui,#marq{position:absolute;inset:0;pointer-events:none}
#marq{display:none;inset:auto;border:1px solid var(--acc);background:rgba(76,141,255,.15)}
#selui .gb{position:absolute;border:1px solid var(--acc);pointer-events:none}
#selui .grip{position:absolute;width:11px;height:11px;margin:-6px 0 0 -6px;background:#fff;border:2px solid var(--acc);border-radius:2px;pointer-events:auto;touch-action:none}
#selui .guide{position:absolute;background:#ff3df0;pointer-events:none}
#hint{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;color:#555;font-size:18px;line-height:1.4;pointer-events:none;text-align:center}
.two{display:grid;grid-template-columns:1fr 1fr;gap:8px}
.note{color:#f0c36d;font-size:11px;margin-top:6px}
</style></head><body>
<header>
 <h1>Stat Graphics</h1><div id="status"></div>
 <label style="margin:0;white-space:nowrap">Opponent logo</label><select id="h_opp" style="width:190px"></select><span id="saved" class="mut" style="margin:0 6px;white-space:nowrap"></span>
 <button id="btnRun">Pause</button><button id="btnNow" class="pri">Update now</button><button id="btnOpen">Open output folder</button>
</header>
<main>
 <aside id="left">
  <label style="margin-top:0">Graphics</label><div id="glist"></div>
  <div class="row"><button id="gNew">+ New</button><button id="gFolder">+ Folder</button></div>
  <div class="row"><button id="gDup">Duplicate</button><button id="gDel" class="danger">Delete</button></div>
  <label>Graphic name</label><input id="gname"><div class="mut" id="gfile"></div>
  <label style="display:flex;gap:8px;align-items:center;cursor:pointer"><input type="checkbox" id="gndi" style="width:auto"> Send this graphic over NDI</label>
  <div class="mut" id="gndiinfo"></div>
  <label>Folder</label><select id="gfolder"></select>
  <label>Background image</label>
  <button id="btnBg" style="width:100%">Choose image&hellip;</button><input type="file" id="fileBg" accept="image/*" hidden>
  <div class="mut">Or drag an image anywhere onto this window. Use a PNG to keep transparency.</div>
  <hr>
  <label>Player for this graphic</label><select id="gplayer"></select>
  <div class="mut">Player stats and headshots use this player unless an item picks its own. Change it any time to change who is on air.</div>
  <button id="gAll" style="width:100%;margin-top:8px">Make a card for every player&hellip;</button>
  <hr>
  <label>Stats feed URL</label><input id="s_feed">
  <label>Refresh every (seconds)</label><input id="s_int" type="number" min="5">
  <label>Output folder</label><input id="s_out">
  <label>&ldquo;Our team&rdquo; keywords</label><input id="s_our">
  <div class="mut">Matched against team id or name, so &ldquo;Our team&rdquo; always means you, home or away.</div>
  <label>Headshot folder</label><input id="s_hs">
  <div class="row"><button id="btnHs">Add headshots&hellip;</button><button id="btnHsOpen">Open folder</button></div>
  <input type="file" id="fileHs" accept="image/*" multiple hidden>
  <label>Logo folder</label><input id="s_logo">
  <div class="row"><button id="btnLogo">Add logos&hellip;</button><button id="btnLogoOpen">Open folder</button></div>
  <input type="file" id="fileLogo" accept="image/*" multiple hidden>
  <div class="mut">Name each logo after the team's id or name (e.g. <b>BDN.png</b> or <b>Brandon.png</b>) and <b>Auto</b> picks it for you, or choose one from the <b>Opponent logo</b> list at the top. Transparent PNGs work best.</div>
  <label>Our team logo</label><select id="s_ourlogo"></select>
  <label>Season stats (PDF)</label>
  <div class="two"><select id="ss_side"><option value="U">Our team</option><option value="O">Opponent</option></select><button id="btnSeason">Upload PDF&hellip;</button></div>
  <input type="file" id="fileSeason" accept="application/pdf,.pdf" hidden>
  <div id="ssInfo" class="mut"></div>
  <div class="mut">Upload the &ldquo;Overall Statistics&rdquo; PDF for a team. Then choose <b>Season stats (PDF)</b> under Show and pick a player. Players are matched by jersey number.</div>
  <div class="mut">Name photos by jersey number: <b>13.png</b>. Your team: put them in the folder. Opponents: use a subfolder named after their team ID (e.g. <b>REG/13.png</b>). An optional <b>default.png</b> fills in for missing photos.</div>
 </aside>
 <section id="center"><div id="stage"><img id="pv" draggable="false"><div id="handles"></div><div id="selui"></div><div id="marq"></div>
  <div id="hint">Drag a background image here</div></div></section>
 <aside id="right">
  <div class="row" style="margin-top:0"><button id="tAdd" class="pri">+ Text</button><button id="tAddPh" class="pri">+ Headshot</button><button id="tAddLogo" class="pri">+ Logo</button></div>
  <div id="inspEmpty" class="mut" style="margin-top:14px">Click a box on the preview, or add a new one. Drag boxes to position them (they snap to the center, the edges and each other; hold Alt to turn snapping off). Shift-click or drag a rectangle on empty space to select several. Drag the square grips to resize. Arrow keys nudge (Shift = 10px).</div>
  <div id="multi" style="display:none">
   <div class="mut" id="multiN" style="margin-top:14px"></div>
   <div class="mut">Drag to move them together. Drag a grip on the outer box to resize them together (corners keep the shape, Shift = free).</div>
   <label>Align to each other</label>
   <div class="row"><button data-al="l">Left</button><button data-al="c">Center</button><button data-al="r">Right</button></div>
   <div class="row"><button data-al="t">Top</button><button data-al="m">Middle</button><button data-al="b">Bottom</button></div>
   <label>Center the group on the graphic</label>
   <div class="row"><button class="cenH">Horizontally</button><button class="cenV">Vertically</button></div>
   <div class="row"><button id="mDup">Duplicate</button><button id="mDel" class="danger">Delete</button></div>
  </div>
  <div id="insp" style="display:none">
   <div id="srcBox">
    <label>Show</label><select id="i_src">
     <option value="G">Game</option><option value="U">Our team</option><option value="O">Opponent</option>
     <option value="H">Home team</option><option value="V">Visitor team</option><option value="PL">Player</option><option value="PS">Season stats (PDF)</option>
     <option value="CALC">Math (formula)</option><option value="CUSTOM">Custom text</option></select>
    <select id="i_stat" style="margin-top:6px"></select><div class="mut" id="live"></div>
    <div id="i_text_wrap"><label>Custom text</label><input id="i_text"></div>
    <div id="calcBox" style="display:none">
     <label>Formula</label><input id="i_formula" placeholder="U:tp / U:fga" spellcheck="false">
     <div class="mut">Use + - * / ( ) and numbers, plus min() max() abs() round(). Pick a stat and press Insert to add it.</div>
     <div class="two"><select id="c_src"><option value="U">Our team</option><option value="O">Opponent</option><option value="H">Home team</option><option value="V">Visitor team</option><option value="G">Game</option><option value="PL">Player</option><option value="PS">Season (PDF)</option></select><select id="c_stat"></select></div>
     <button id="c_ins" style="width:100%;margin-top:6px">Insert stat into formula</button>
     <div class="two"><div><label>Decimals</label><select id="i_dec"><option value="">Auto</option><option value="0">0</option><option value="1">1</option><option value="2">2</option><option value="3">3</option></select></div>
      <div><label>Format</label><select id="i_cfmt"><option value="">Number</option><option value="percent">Percent (x100, adds %)</option></select></div></div>
     <label style="display:flex;gap:8px;align-items:center;text-transform:none;font-size:13px;color:var(--tx)"><input id="i_lz" type="checkbox" style="width:auto">Drop the leading 0 (.333)</label>
    </div>
    <div class="two"><div><label>Before</label><input id="i_prefix"></div><div><label>After</label><input id="i_suffix"></div></div>
    <label>Letter case</label><select id="i_case"><option value="">As is</option><option value="upper">UPPERCASE</option><option value="lower">lowercase</option><option value="title">Title Case</option></select>
   </div>
   <div id="plBox"><label>Player</label><select id="i_pl"></select></div>
   <div id="fontBox">
    <label>Font</label><select id="i_font"></select>
    <div class="mut"><a href="#" id="addFont" style="color:var(--acc)">Add a font file&hellip;</a><input type="file" id="fileFont" accept=".ttf,.otf,.ttc" hidden></div>
    <div class="two"><div><label>Size</label><input id="i_size" type="number" min="4"></div><div><label>Align</label>
     <select id="i_align"><option value="left">Left</option><option value="center">Center</option><option value="right">Right</option></select></div></div>
    <div class="two"><div><label>Color</label><input id="i_color" type="color"></div><div><label>Outline color</label><input id="i_scolor" type="color"></div></div>
    <div class="two"><div><label>Outline width</label><input id="i_stroke" type="number" min="0"></div><div></div></div>
   </div>
   <div id="phBox">
    <label>Picture</label><select id="i_psrc"><option value="player">Player headshot</option><option value="opp_logo">Opponent logo</option><option value="our_logo">Our team logo</option></select>
    <div class="two"><div><label>Width</label><input id="i_w" type="number" min="8"></div><div><label>Height</label><input id="i_h" type="number" min="8"></div></div>
    <div class="two"><div><label>Fit</label><select id="i_fit"><option value="cover">Fill (crop)</option><option value="contain">Fit inside</option></select></div>
     <div><label>Vertical focus %</label><input id="i_focus" type="number" min="0" max="100"></div></div>
    <div class="two"><div><label>Shape</label><select id="i_shape"><option value="rect">Rectangle</option><option value="rounded">Rounded</option><option value="circle">Circle / oval</option></select></div>
     <div><label>Corner radius</label><input id="i_rad" type="number" min="0"></div></div>
    <div class="two"><div><label>Border width</label><input id="i_bd" type="number" min="0"></div><div><label>Border color</label><input id="i_bdc" type="color"></div></div>
    <div class="two"><div><label>Opacity %</label><input id="i_op" type="number" min="0" max="100"></div><div></div></div>
   </div>
   <div class="note" id="note"></div>
   <label style="display:flex;gap:8px;align-items:center;text-transform:none;font-size:13px;color:var(--tx)"><input id="i_sh" type="checkbox" style="width:auto">Drop shadow</label>
   <div id="shBox" style="display:none">
    <div class="two"><div><label>Shadow color</label><input id="i_shc" type="color"></div><div><label>Opacity %</label><input id="i_sho" type="number" min="0" max="100"></div></div>
    <div class="two"><div><label>Offset X</label><input id="i_shx" type="number"></div><div><label>Offset Y</label><input id="i_shy" type="number"></div></div>
    <div class="two"><div><label>Blur</label><input id="i_shb" type="number" min="0"></div><div><label>Spread</label><input id="i_shs" type="number" min="0" max="40"></div></div>
   </div>
   <div class="two"><div><label>X</label><input id="i_x" type="number"></div><div><label>Y</label><input id="i_y" type="number"></div></div>
   <div class="mut">X/Y is the item's center (text: left/center/right edge, vertical middle).</div>
   <div class="row"><button class="cenH">Center horizontally</button><button class="cenV">Center vertically</button></div>
   <div class="row"><button id="tDup">Duplicate</button><button id="tDel" class="danger">Delete</button></div>
  </div>
 </aside>
</main>
<script>
let S,gi=0,sel=null,ms=[],boxes=[],notes=[],lastSig='',lastFetch='',saveT,pvT,pvSeq=0,dirtyUI=false,dragging=false;
const $=id=>document.getElementById(id);
const cur=()=>S&&S.project.graphics[gi];
const ids=()=>{const g=cur();if(!g||sel==null)return[];if(!ms.includes(sel))ms=[sel];ms=ms.filter(i=>g.items.some(x=>x.id===i));return ms};
const selItems=()=>{const g=cur();return g?ids().map(i=>g.items.find(x=>x.id===i)).filter(Boolean):[]};
const item=()=>{const g=cur();return g&&ids().length<=1?g.items.find(i=>i.id===sel):null};
function setSel(list,primary){ms=list.slice();sel=ms.length?(primary||ms[ms.length-1]):null;markSel();fillInsp()}
const rid=()=>Math.random().toString(36).slice(2,9);
const slug=n=>(n||'').replace(/[^A-Za-z0-9_-]+/g,'_').replace(/^_+|_+$/g,'')||'graphic';
const kindOf=it=>it.kind||'text';
const folderOf=g=>g.folder||'';
const FIELDS=[['i_text','text'],['i_prefix','prefix'],['i_suffix','suffix'],['i_case','case'],['i_font','font'],['i_size','size'],['i_color','color'],['i_align','align'],['i_stroke','stroke'],['i_scolor','stroke_color'],['i_x','x'],['i_y','y'],
 ['i_w','w'],['i_h','h'],['i_fit','fit'],['i_focus','focus'],['i_shape','shape'],['i_rad','radius'],['i_bd','border'],['i_bdc','border_color'],['i_op','opacity'],
 ['i_psrc','photo_src'],['i_formula','formula'],['i_dec','decimals'],['i_cfmt','calc_fmt'],['i_lz','lead0'],['i_sh','shadow'],['i_shc','sh_color'],['i_sho','sh_opacity'],['i_shx','sh_x'],['i_shy','sh_y'],['i_shb','sh_blur'],['i_shs','sh_spread']];
const SH={shadow:false,sh_color:'#000000',sh_opacity:70,sh_x:10,sh_y:10,sh_blur:12,sh_spread:0};
const D_TXT={case:'',prefix:'',suffix:'',player:'',formula:'',decimals:'1',calc_fmt:'',lead0:false};
const D_PH={photo_src:'player',player:'',w:600,h:600,fit:'cover',focus:30,shape:'rounded',radius:40,border:0,border_color:'#ffffff',opacity:100};
const ensure=it=>{const D=kindOf(it)==='photo'?D_PH:D_TXT;for(const k in SH)if(it[k]===undefined)it[k]=SH[k];for(const k in D)if(it[k]===undefined)it[k]=D[k]};
const cat=()=>(S.status&&S.status.catalog)||{game:[],team:[],player:[]};

/* ---------- saving ---------- */
function save(){dirtyUI=true;$('saved').textContent='Saving\u2026';$('saved').classList.remove('err');clearTimeout(saveT);saveT=setTimeout(flush,250)}
async function flush(){
 clearTimeout(saveT);if(!dirtyUI)return;dirtyUI=false;
 try{const r=await fetch('/api/project',{method:'POST',body:JSON.stringify(S.project)});const j=await r.json();
  if(j.ok)$('saved').textContent='\u2713 Saved '+j.saved;else throw new Error(j.error)}
 catch(e){dirtyUI=true;$('saved').textContent='SAVE FAILED';$('saved').classList.add('err')}
}
addEventListener('pagehide',()=>{if(dirtyUI){navigator.sendBeacon('/api/project',new Blob([JSON.stringify(S.project)],{type:'application/json'}));dirtyUI=false}});
document.addEventListener('visibilitychange',()=>{if(document.hidden)flush()});

/* ---------- preview + handles ---------- */
function preview(){clearTimeout(pvT);pvT=setTimeout(doPreview,90)}
function changed(){save();preview()}
async function doPreview(){
 const g=cur();if(!g)return;const seq=++pvSeq;
 const r=await fetch('/api/preview',{method:'POST',body:JSON.stringify(g)});
 if(seq!==pvSeq||!r.ok)return;
 boxes=JSON.parse(r.headers.get('X-Boxes')||'[]');notes=JSON.parse(r.headers.get('X-Notes')||'[]');
 const url=URL.createObjectURL(await r.blob()),img=$('pv'),old=img.src;
 img.onload=()=>{if(!dragging)drawHandles();showNote();if(old.startsWith('blob:'))URL.revokeObjectURL(old)};
 img.src=url;$('hint').style.display=g.background?'none':'flex';
}
const scale=()=>{const i=$('pv');return i.naturalWidth?i.clientWidth/i.naturalWidth:1};
function drawHandles(){
 const h=$('handles');h.innerHTML='';const g=cur();if(!g)return;const k=scale();const on=ids();
 g.items.forEach((it,n)=>{const b=boxes[n];if(!b)return;const d=document.createElement('div');
  d.className='h'+(on.includes(it.id)?' sel':'');d.style.left=b[0]*k+'px';d.style.top=b[1]*k+'px';
  d.style.width=Math.max(10,(b[2]-b[0])*k)+'px';d.style.height=Math.max(10,(b[3]-b[1])*k)+'px';
  d.onpointerdown=e=>startDrag(e,it,d);h.appendChild(d)});
 drawSelUI();
}
function unionBox(its){const g=cur();let u=null;its.forEach(i=>{const b=boxes[g.items.indexOf(i)];if(!b)return;
 u=u?[Math.min(u[0],b[0]),Math.min(u[1],b[1]),Math.max(u[2],b[2]),Math.max(u[3],b[3])]:b.slice()});return u}
const GRIPS=[['nw',0,0,'nwse-resize'],['n',.5,0,'ns-resize'],['ne',1,0,'nesw-resize'],['e',1,.5,'ew-resize'],['se',1,1,'nwse-resize'],['s',.5,1,'ns-resize'],['sw',0,1,'nesw-resize'],['w',0,.5,'ew-resize']];
function paintSel(gb,gx,gy,noGrips){
 const u=$('selui');u.innerHTML='';const k=scale();
 if(gb){const d=document.createElement('div');d.className='gb';d.style.left=gb[0]*k+'px';d.style.top=gb[1]*k+'px';
  d.style.width=(gb[2]-gb[0])*k+'px';d.style.height=(gb[3]-gb[1])*k+'px';u.appendChild(d);
  if(!noGrips)GRIPS.forEach(([p,fx,fy,c])=>{const q=document.createElement('div');q.className='grip';
   q.style.left=(gb[0]+(gb[2]-gb[0])*fx)*k+'px';q.style.top=(gb[1]+(gb[3]-gb[1])*fy)*k+'px';q.style.cursor=c;
   q.onpointerdown=e=>startResize(e,p);u.appendChild(q)})}
 if(gx!=null&&gx!==undefined){const l=document.createElement('div');l.className='guide';l.style.cssText+='left:'+gx*k+'px;top:0;width:1px;height:100%';u.appendChild(l)}
 if(gy!=null&&gy!==undefined){const l=document.createElement('div');l.className='guide';l.style.cssText+='top:'+gy*k+'px;left:0;height:1px;width:100%';u.appendChild(l)}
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
  paintSel([gb[0]+dx,gb[1]+dy,gb[2]+dx,gb[3]+dy],s.gx,s.gy,true);syncFields()};
 d.onpointerup=()=>{d.onpointermove=null;d.onpointerup=null;dragging=false;
  if(moved)changed();else{if(wasMany)setSel([it.id]);drawSelUI()}};
}
let rzT=0;
function startResize(e,pos){
 e.preventDefault();e.stopPropagation();const its=selItems(),gb=unionBox(its);if(!its.length||!gb)return;
 dragging=true;const k=scale(),r=$('pv').getBoundingClientRect();
 const L=pos.includes('w'),R=pos.includes('e'),T=pos.includes('n'),B=pos.includes('s'),corner=(L||R)&&(T||B);
 const ax=L?gb[2]:gb[0],ay=T?gb[3]:gb[1],w0=Math.max(1,gb[2]-gb[0]),h0=Math.max(1,gb[3]-gb[1]);
 const base=its.map(i=>({i,x:i.x,y:i.y,size:i.size,stroke:i.stroke,w:i.w,h:i.h}));
 const mv=ev=>{
  const mx=(ev.clientX-r.left)/k,my=(ev.clientY-r.top)/k;let sx=1,sy=1,tf;
  if(L||R)sx=Math.max(.05,(R?mx-gb[0]:gb[2]-mx)/w0);
  if(T||B)sy=Math.max(.05,(B?my-gb[1]:gb[3]-my)/h0);
  if(corner){if(!ev.shiftKey){const s=Math.abs(sx-1)>=Math.abs(sy-1)?sx:sy;sx=sy=s}tf=Math.sqrt(sx*sy)}else tf=(L||R)?sx:sy;
  base.forEach(b=>{const i=b.i;i.x=Math.round(ax+(b.x-ax)*sx);i.y=Math.round(ay+(b.y-ay)*sy);
   if(kindOf(i)==='photo'){i.w=Math.max(8,Math.round(b.w*sx));i.h=Math.max(8,Math.round(b.h*sy))}
   else{i.size=Math.max(4,Math.round(b.size*tf));if(b.stroke)i.stroke=Math.round(b.stroke*tf)}});
  const nb=[ax+(gb[0]-ax)*sx,ay+(gb[1]-ay)*sy,ax+(gb[2]-ax)*sx,ay+(gb[3]-ay)*sy];
  const q=$('selui').querySelector('.gb');if(q){q.style.left=nb[0]*k+'px';q.style.top=nb[1]*k+'px';q.style.width=(nb[2]-nb[0])*k+'px';q.style.height=(nb[3]-nb[1])*k+'px'}
  syncFields();if(!rzT)rzT=setTimeout(()=>{rzT=0;doPreview()},130)};
 const up=()=>{removeEventListener('pointermove',mv);removeEventListener('pointerup',up);dragging=false;changed()};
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
  if(!moved&&!add)setSel([]);else fillInsp()};
 addEventListener('pointermove',mv);addEventListener('pointerup',up);
});
function markSel(){const g=cur(),on=ids();[...$('handles').children].forEach((d,n)=>d.classList.toggle('sel',!!g.items[n]&&on.includes(g.items[n].id)));drawSelUI()}
function selectItem(id){setSel([id])}
function showNote(){const it=item();const n=it?notes[cur().items.indexOf(it)]:'';$('note').textContent=n||''}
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
function fillInsp(){
 const many=ids().length>1;$('multi').style.display=many?'block':'none';
 if(many){$('insp').style.display='none';$('inspEmpty').style.display='none';$('multiN').textContent=ids().length+' items selected';return}
 const it=item();$('insp').style.display=it?'block':'none';$('inspEmpty').style.display=it?'none':'block';if(!it)return;
 ensure(it);const photo=kindOf(it)==='photo';
 const src=photo?'':(it.stat==='CUSTOM'||it.stat==='CALC'?it.stat:(it.stat||'U:SCORE').split(':')[0]);
 if(!photo){$('i_src').value=src;fillStat(it,src)}
 for(const [id,k] of FIELDS){const el=$(id);if(el.type==='checkbox')el.checked=!!it[k];else el.value=it[k]!==undefined?it[k]:''}
 buildPlayerSel($('i_pl'),'(same as this graphic)',it.player||'');
 $('srcBox').style.display=photo?'none':'block';$('fontBox').style.display=photo?'none':'block';$('phBox').style.display=photo?'block':'none';
 $('plBox').style.display=((photo&&(it.photo_src||'player')==='player')||src==='PL'||src==='PS'||src==='CALC')?'block':'none';
 $('i_stat').style.display=(src==='CUSTOM'||src==='CALC')?'none':'block';$('i_text_wrap').style.display=src==='CUSTOM'?'block':'none';
 $('calcBox').style.display=src==='CALC'?'block':'none';if(src==='CALC')fillCalcStat();
 $('shBox').style.display=it.shadow?'block':'none';liveVal();showNote();
}
function liveVal(){
 const it=item();if(!it||kindOf(it)==='photo')return;const v=(S.status.values||{})[it.stat];
 $('live').textContent=it.stat==='CUSTOM'||it.stat==='CALC'||(it.stat||'').startsWith('PL:')?'':(it.stat||'').startsWith('PS:')?(seasonCols().length?'':'Upload a season stats PDF in the left panel first.'):(v!==undefined?'Live value right now: '+v:'No live value yet (showing a placeholder)');
}
for(const [id,k] of FIELDS)$(id).addEventListener('input',()=>{
 const it=item();if(!it)return;const el=$(id);it[k]=el.type==='checkbox'?el.checked:el.type==='number'?Number(el.value):el.value;
 if(k==='shadow')$('shBox').style.display=it.shadow?'block':'none';changed()});
$('i_pl').onchange=e=>{const it=item();if(!it)return;it.player=e.target.value;changed()};
$('i_src').onchange=e=>{const it=item();if(!it)return;const v=e.target.value;
 it.stat=(v==='CUSTOM'||v==='CALC')?v:v+':'+(fillStat({stat:v+':'},v),$('i_stat').value);fillInsp();changed()};
$('c_src').onchange=fillCalcStat;
$('c_ins').onclick=()=>{const it=item();if(!it)return;const f=$('i_formula'),ref=$('c_src').value+':'+$('c_stat').value;
 const a=f.selectionStart==null?f.value.length:f.selectionStart,b=f.selectionEnd==null?a:f.selectionEnd;
 f.value=f.value.slice(0,a)+ref+f.value.slice(b);it.formula=f.value;f.focus();f.selectionStart=f.selectionEnd=a+ref.length;changed()};
$('i_stat').onchange=e=>{const it=item();if(!it)return;it.stat=$('i_src').value+':'+e.target.value;liveVal();changed()};

function buildFonts(){const el=$('i_font');el.innerHTML='';opt(el,'','Default');S.fonts.forEach(f=>opt(el,f.path,f.name))}

/* ---------- graphics list, folders ---------- */
function uniq(base,skip,folder){let n=base,i=2;const taken=()=>S.project.graphics.filter((g,j)=>j!==skip&&folderOf(g)===(folder||'')).map(g=>slug(g.name).toLowerCase());
 while(taken().includes(slug(n).toLowerCase()))n=base+' '+i++;return n}
function addGraphic(g){S.project.graphics.push(g);gi=S.project.graphics.length-1}
function moveGraphic(n,folder){n=parseInt(n);const g=S.project.graphics[n];if(isNaN(n)||!g)return;g.folder=folder;g.name=uniq(g.name,n,folder);gi=n;save();buildAll()}
function renderList(){
 const l=$('glist');l.innerHTML='';const P=S.project;P.folders=P.folders||[];P.collapsed=P.collapsed||[];
 const row=(g,n,kid)=>{const d=document.createElement('div');d.className='g'+(n===gi?' act':'')+(kid?' kid':'');const nm=document.createElement('span');nm.className='nm';nm.textContent=g.name;d.appendChild(nm);
  const nb=document.createElement('span');nb.className='ndi'+(g.ndi?' on':'');nb.textContent='NDI';nb.title=g.ndi?'Sending over NDI - click to stop':'Click to send over NDI';
  nb.onclick=e=>{e.stopPropagation();g.ndi=!g.ndi;save();renderList();renderGraphic()};d.appendChild(nb);d.draggable=true;
  d.onclick=()=>{gi=n;sel=null;buildAll()};d.ondragstart=e=>e.dataTransfer.setData('text/gfx',String(n));l.appendChild(d)};
 P.folders.forEach(f=>{
  const open=!P.collapsed.includes(f),h=document.createElement('div');h.className='fh';
  const cnt=P.graphics.filter(g=>folderOf(g)===f).length;
  h.innerHTML='<span>'+(open?'\u25be':'\u25b8')+'</span><span class="fn"></span><span class="mut" style="margin:0">'+cnt+'</span><span class="x" title="Rename">\u270e</span><span class="x" title="Delete folder">\u2715</span>';
  h.querySelector('.fn').textContent=f;const ren=h.children[3],del=h.children[4];
  h.onclick=e=>{if(e.target===ren||e.target===del)return;P.collapsed=open?P.collapsed.concat([f]):P.collapsed.filter(x=>x!==f);save();renderList()};
  ren.onclick=()=>renameFolder(f);del.onclick=()=>deleteFolder(f);
  h.ondragover=e=>{e.preventDefault();h.classList.add('over')};h.ondragleave=()=>h.classList.remove('over');
  h.ondrop=e=>{e.preventDefault();e.stopPropagation();h.classList.remove('over');moveGraphic(e.dataTransfer.getData('text/gfx'),f)};
  l.appendChild(h);
  if(open)P.graphics.forEach((g,n)=>{if(folderOf(g)===f)row(g,n,true)});
 });
 P.graphics.forEach((g,n)=>{if(!folderOf(g))row(g,n,false)});
 l.ondragover=e=>e.preventDefault();l.ondrop=e=>{e.preventDefault();moveGraphic(e.dataTransfer.getData('text/gfx'),'')};
}
function addFolder(){const nm=(prompt('Folder name?')||'').trim();if(!nm)return;const P=S.project;P.folders=P.folders||[];
 if(P.folders.some(f=>slug(f).toLowerCase()===slug(nm).toLowerCase())){alert('A folder with that name already exists.');return}
 P.folders.push(nm);save();renderList();renderFolderSel()}
function renameFolder(f){const nm=(prompt('Rename folder',f)||'').trim();if(!nm||nm===f)return;const P=S.project;
 if(P.folders.some(x=>x!==f&&slug(x).toLowerCase()===slug(nm).toLowerCase())){alert('A folder with that name already exists.');return}
 P.folders=P.folders.map(x=>x===f?nm:x);P.collapsed=(P.collapsed||[]).map(x=>x===f?nm:x);P.graphics.forEach(g=>{if(folderOf(g)===f)g.folder=nm});save();buildAll()}
function deleteFolder(f){if(!confirm('Delete folder "'+f+'"? Its graphics move out of the folder; nothing else is deleted.'))return;const P=S.project;
 P.graphics.forEach((g,n)=>{if(folderOf(g)===f){g.folder='';g.name=uniq(g.name,n,'')}});
 P.folders=P.folders.filter(x=>x!==f);P.collapsed=(P.collapsed||[]).filter(x=>x!==f);save();buildAll()}
function renderFolderSel(){const el=$('gfolder');el.innerHTML='';opt(el,'','(No folder)');(S.project.folders||[]).forEach(f=>opt(el,f,f));el.value=folderOf(cur())}
const fileLabel=()=>{$('gfile').textContent='Saves as '+(cur().folder?slug(cur().folder)+'/':'')+slug(cur().name)+'.png'};
function ndiInfo(){const n=(S.status&&S.status.ndi)||{},c=cur();const e=$('gndiinfo');if(!c||!c.ndi){e.textContent='Off. When on, it appears as an NDI source on this computer.';e.className='mut';return}
 e.className='mut'+(n.error?' err':'');e.textContent=n.error||('Source name: "'+((S.project.ndi_prefix||'Stat Graphics')+' - '+(c.folder?c.folder+' / ':'')+c.name)+'"')}
function renderGraphic(){$('gndi').checked=!!cur().ndi;ndiInfo();$('gname').value=cur().name;renderFolderSel();fileLabel();buildPlayerSel($('gplayer'),'(none)',cur().player||'')}
function buildLogoSels(){
 const L=(S.status&&S.status.logos)||{files:[],auto_opp:'',auto_our:''},P=S.project;
 const fill=(el,val,auto,who)=>{const was=document.activeElement===el;if(was)return;el.innerHTML='';
  opt(el,'auto','Auto'+(auto?' - '+auto:' (no '+who+' match)'));opt(el,'none','(No logo)');L.files.forEach(f=>opt(el,f,f));
  if(val&&val!=='auto'&&val!=='none'&&![...el.options].some(o=>o.value===val))opt(el,val,val+' (file missing)');el.value=val||'auto'};
 fill($('h_opp'),P.opp_logo,L.auto_opp,'opponent');fill($('s_ourlogo'),P.our_logo,L.auto_our,'our team');
}
async function logoChanged(){save();await flush();preview()}
$('h_opp').onchange=e=>{S.project.opp_logo=e.target.value;logoChanged()};
$('s_ourlogo').onchange=e=>{S.project.our_logo=e.target.value;logoChanged()};
$('i_psrc').addEventListener('change',()=>fillInsp());
$('tAddLogo').onclick=()=>{const it=Object.assign({id:rid(),kind:'photo',x:cx(),y:cy()},D_PH,SH,{photo_src:'opp_logo',w:400,h:400,fit:'contain',shape:'rect',radius:0,border:0,opacity:100});addItem(it)};
$('btnLogo').onclick=()=>$('fileLogo').click();
$('fileLogo').onchange=async e=>{let n=0;for(const f of e.target.files){if(await upload('logo',f))n++}e.target.value='';await poll();preview();alert(n+' logo file(s) added.')};
$('btnLogoOpen').onclick=()=>fetch('/api/open?what=logos',{method:'POST'});
const seasonCols=()=>((S.status&&S.status.season)||{columns:[]}).columns;
function renderSeason(){const I=((S.status&&S.status.season)||{info:{}}).info,e=$('ssInfo');e.innerHTML='';
 [['U','Our team'],['O','Opponent']].forEach(([k,lab])=>{const v=I[k];const d=document.createElement('div');
  if(v){d.textContent=lab+': '+(v.title||v.file)+(v.asof?' (as of '+v.asof+')':'')+' - '+v.players+' players ';const a=document.createElement('a');a.href='#';a.textContent='Remove';a.style.color='var(--acc)';
   a.onclick=async ev=>{ev.preventDefault();await fetch('/api/season_clear?side='+k,{method:'POST'});await poll();fillInsp();preview()};d.appendChild(a)}
  else d.textContent=lab+': none loaded';e.appendChild(d)})}
$('btnSeason').onclick=()=>$('fileSeason').click();
$('fileSeason').onchange=async e=>{const f=e.target.files[0];e.target.value='';if(!f)return;
 const r=await fetch('/api/upload?kind=season&side='+$('ss_side').value+'&name='+encodeURIComponent(f.name),{method:'POST',body:f});const j=await r.json();
 if(!j.ok){alert(j.error||'Upload failed');return}await poll();fillInsp();preview();alert('Loaded '+j.players+' players and '+j.columns+' stat columns.')};
function renderSettings(){const p=S.project;renderSeason();$('s_logo').value=p.logo_dir||'';buildLogoSels();$('s_feed').value=p.feed_url;$('s_int').value=p.interval;$('s_out').value=p.output_dir;$('s_our').value=p.our_team;$('s_hs').value=p.headshot_dir||''}
function buildAll(){renderList();renderGraphic();renderSettings();buildFonts();sel=null;fillInsp();preview()}

$('gname').oninput=e=>{cur().name=e.target.value||'Graphic';renderList();fileLabel();save()};
$('gname').onchange=()=>{cur().name=uniq(cur().name||'Graphic',gi,folderOf(cur()));renderList();renderGraphic();save()};
$('gfolder').onchange=e=>moveGraphic(gi,e.target.value);
$('gplayer').onchange=e=>{cur().player=e.target.value;changed()};
$('gndi').onchange=e=>{cur().ndi=e.target.checked;save();renderList();ndiInfo()};
$('gFolder').onclick=addFolder;
$('gNew').onclick=()=>{const f=folderOf(cur());addGraphic({name:uniq('Graphic',-1,f),background:'',folder:f,player:'',items:[]});save();buildAll()};
$('gDup').onclick=()=>{const c=JSON.parse(JSON.stringify(cur()));c.name=uniq(c.name+' copy',-1,folderOf(c));c.items.forEach(i=>i.id=rid());addGraphic(c);save();buildAll()};
$('gDel').onclick=()=>{if(!confirm('Delete graphic "'+cur().name+'"?'))return;S.project.graphics.splice(gi,1);
 if(!S.project.graphics.length)S.project.graphics.push({name:'Graphic 1',background:'',folder:'',player:'',items:[]});gi=Math.max(0,gi-1);save();buildAll()};
$('gAll').onclick=()=>{
 const tm=(prompt('Make a copy of this graphic for every player on which team?\nType U for your team or O for the opponent.','U')||'').trim().toUpperCase();
 if(!['U','O'].includes(tm))return;const ro=(S.status.roster||{})[tm]||[];
 if(!ro.length){alert('No roster yet - wait for the feed to load, then try again.');return}
 const P=S.project,fol=((S.status.names||{})[tm]||'Team')+' players';P.folders=P.folders||[];if(!P.folders.includes(fol))P.folders.push(fol);
 if(!confirm('Create '+ro.length+' graphics in the folder "'+fol+'"?'))return;
 ro.forEach(p=>{const c=JSON.parse(JSON.stringify(cur()));c.items.forEach(i=>i.id=rid());c.folder=fol;c.player=tm+':'+p.num;c.name=uniq('#'+p.num+' '+p.name,-1,fol);P.graphics.push(c)});
 save();buildAll()};
for(const [id,k] of [['s_feed','feed_url'],['s_int','interval'],['s_out','output_dir'],['s_our','our_team'],['s_hs','headshot_dir'],['s_logo','logo_dir']])
 $(id).oninput=e=>{S.project[k]=k==='interval'?Number(e.target.value):e.target.value;save()};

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
 if(['INPUT','SELECT','TEXTAREA'].includes(document.activeElement.tagName))return;
 if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='a'){e.preventDefault();setSel(cur().items.map(i=>i.id));return}
 if(e.key==='Escape'){setSel([]);return}
 const its=selItems();if(!its.length)return;
 const s=e.shiftKey?10:1,m={ArrowLeft:[-s,0],ArrowRight:[s,0],ArrowUp:[0,-s],ArrowDown:[0,s]}[e.key];
 if(m){e.preventDefault();its.forEach(i=>{i.x+=m[0];i.y+=m[1]});syncFields();changed()}
 else if(e.key==='Delete'||e.key==='Backspace'){e.preventDefault();delSel()}
});

/* ---------- uploads ---------- */
async function upload(kind,f){
 const r=await fetch('/api/upload?kind='+kind+'&name='+encodeURIComponent(f.name),{method:'POST',body:f});const j=await r.json();
 if(!j.ok){alert(j.error||'Upload failed');return null}return j;
}
async function uploadBg(f){const j=await upload('bg',f);if(j){cur().background=j.file;changed()}}
async function uploadFont(f){const j=await upload('font',f);if(j){S.fonts=j.fonts;buildFonts();fillInsp()}}
$('btnBg').onclick=()=>$('fileBg').click();$('fileBg').onchange=e=>{if(e.target.files[0])uploadBg(e.target.files[0]);e.target.value=''};
$('addFont').onclick=e=>{e.preventDefault();$('fileFont').click()};$('fileFont').onchange=e=>{if(e.target.files[0])uploadFont(e.target.files[0]);e.target.value=''};
$('btnHs').onclick=()=>$('fileHs').click();
$('fileHs').onchange=async e=>{let n=0;for(const f of e.target.files){if(await upload('headshot',f))n++}e.target.value='';alert(n+' headshot file(s) added.');S.status.last='';preview()};
$('btnHsOpen').onclick=()=>fetch('/api/open?what=headshots',{method:'POST'});
const st=$('stage');
['dragenter','dragover'].forEach(n=>window.addEventListener(n,ev=>{ev.preventDefault();if(ev.dataTransfer&&[...ev.dataTransfer.types].includes('Files'))st.classList.add('drop')}));
window.addEventListener('dragleave',ev=>{if(!ev.relatedTarget)st.classList.remove('drop')});
window.addEventListener('drop',ev=>{ev.preventDefault();st.classList.remove('drop');const f=ev.dataTransfer&&ev.dataTransfer.files[0];
 if(f)/\.(ttf|otf|ttc)$/i.test(f.name)?uploadFont(f):uploadBg(f)});
new ResizeObserver(()=>{if(!dragging)drawHandles()}).observe($('pv'));

/* ---------- status ---------- */
$('btnRun').onclick=()=>{S.project.running=!S.project.running;save();renderStatus()};
$('btnNow').onclick=()=>fetch('/api/refresh',{method:'POST'});
$('btnOpen').onclick=()=>fetch('/api/open?what=output',{method:'POST'});
function renderStatus(){
 const s=S.status||{},run=S.project.running,n=Object.keys(s.written||{}).length;
 $('btnRun').textContent=run?'Pause':'Resume';
 $('status').innerHTML='<span class="dot '+(s.error?'bad':run?'ok':'')+'"></span>'+(run?'Running':'Paused')+' &middot; every '+S.project.interval+'s &middot; '
  +(s.summary||'waiting for feed')+(s.lastscore?' &middot; '+s.lastscore.replace(/</g,'&lt;'):'')+(s.stale?' (saved data)':'')+(s.last?' &middot; fetched '+s.last:'')+(n?' &middot; '+n+' file'+(n>1?'s':'')+' written':'')
  +(s.error?' &middot; <span class="err">'+s.error.replace(/</g,'&lt;')+'</span>':'');
}
async function poll(){
 try{S.status=await (await fetch('/api/status')).json();
  const sig=JSON.stringify([S.status.catalog,S.status.roster,S.status.leaders,S.status.names,S.status.logos,S.status.season]);
  if(sig!==lastSig){lastSig=sig;buildLogoSels();renderSeason();buildPlayerSel($('gplayer'),'(none)',cur().player||'');if(!dragging)fillInsp()}
  if(S.status.last!==lastFetch){lastFetch=S.status.last;if(!dragging)preview()}
  liveVal();renderStatus();ndiInfo()}catch(e){$('status').textContent='Cannot reach the app - is it still running?'}
}
(async()=>{S=await (await fetch('/api/state')).json();lastSig=JSON.stringify([S.status.catalog,S.status.roster,S.status.leaders,S.status.names,S.status.logos,S.status.season]);lastFetch=S.status.last;buildAll();renderStatus();setInterval(poll,2000)})();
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
