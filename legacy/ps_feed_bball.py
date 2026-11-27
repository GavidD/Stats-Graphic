#!/usr/bin/env python3
"""
Basketball live stats -> Photoshop text layers -> save PSD (macOS).

Run:  python3 ps_feed_bball.py
Keep your PSD open and active in Photoshop while this runs.
Stop with Control + C.
"""
import json, subprocess, time, urllib.request
import xml.etree.ElementTree as ET

# ---- SETTINGS -------------------------------------------------------
URL = "https://sidearmstats.com/ubcokanagan/mbball/1.xml"
PS_BUNDLE_ID = "com.adobe.Photoshop"  # works for any installed version; set "" to use PS_APP
PS_APP = "Adobe Photoshop 2025"       # only used if PS_BUNDLE_ID is ""
INTERVAL = 60                         # seconds between refreshes
# ---------------------------------------------------------------------

# ---- EDIT THIS BLOCK TO CHANGE WHAT SHOWS ---------------------------
# Each line: LAYER_SUFFIX: function(s) -> text
# `s` is the team's totals (fgm, fga, fgm3, fga3, ftm, fta, treb, oreb,
# dreb, ast, to, stl, blk, pf, tp, fgpct, fg3pct, ftpct).
# Output layers are V_<suffix> and H_<suffix> in your PSD.
STATS = {
    "FG":  lambda s: f"{s['fgm']}-{s['fga']}",   # field goals made-attempted
    "REB": lambda s: s["treb"],                  # total rebounds
    "TO":  lambda s: s["to"],                    # turnovers
    "AST": lambda s: s["ast"],                   # assists
    # Ideas (add matching V_/H_ layers in the PSD to use):
    # "FG3": lambda s: f"{s['fgm3']}-{s['fga3']}",
    # "FT":  lambda s: f"{s['ftm']}-{s['fta']}",
    # "STL": lambda s: s["stl"],
    # "BLK": lambda s: s["blk"],
    # "PF":  lambda s: s["pf"],
    # "FGP": lambda s: s["fgpct"],
}

# Game info layers: layer name -> text
def extras(root, t):
    st = root.find("status")
    p = int((st.get("period") if st is not None else "1") or 1)
    period = f"Q{p}" if p <= 4 else ("OT" if p == 5 else f"{p - 4}OT")
    return {
        "V_NAME": t["V"].get("name", ""),
        "H_NAME": t["H"].get("name", ""),
        "V_SCORE": score(t["V"]),
        "H_SCORE": score(t["H"]),
        "CLOCK": st.get("clock", "") if st is not None else "",
        "PERIOD": period,
    }
# ---------------------------------------------------------------------


class S(dict):
    """Missing stats read as 0 (e.g. before tip-off)."""
    def __missing__(self, key):
        return "0"


def score(team):
    ls = team.find("linescore")
    return (ls.get("score") if ls is not None else None) or "0"


def totals(team):
    n = team.find("totals/stats")
    return S(n.attrib if n is not None else {})


def fetch():
    root = ET.fromstring(urllib.request.urlopen(URL, timeout=10).read())
    t = {x.get("vh"): x for x in root.findall("team")}
    vals = extras(root, t)
    for key, fn in STATS.items():
        for side in ("V", "H"):
            vals[f"{side}_{key}"] = str(fn(totals(t[side])))
    return vals


def push(vals):
    sets = "\n".join(f'setText("{k}", {json.dumps(v)});' for k, v in vals.items())
    jsx = f'''
var d = app.activeDocument;
function find(c, n) {{
  for (var i = 0; i < c.artLayers.length; i++)
    if (c.artLayers[i].name == n) return c.artLayers[i];
  for (var j = 0; j < c.layerSets.length; j++) {{
    var r = find(c.layerSets[j], n); if (r) return r;
  }}
  return null;
}}
function setText(n, v) {{
  var l = find(d, n);
  if (l && l.kind == LayerKind.TEXT) l.textItem.contents = v;
}}
{sets}
d.save();
'''
    target = (f'application id "{PS_BUNDLE_ID}"' if PS_BUNDLE_ID
              else f'application "{PS_APP}"')
    script = ('on run argv\n'
              '  set jsxCode to item 1 of argv\n'
              f'  tell {target}\n'
              '    do javascript jsxCode\n'
              '  end tell\n'
              'end run')
    subprocess.run(["osascript", "-e", script, jsx], check=True)


if __name__ == "__main__":
    while True:
        try:
            push(fetch())
            print("updated", time.strftime("%H:%M:%S"))
        except Exception as e:
            print("skipped:", e)   # last saved PSD stays as-is
        time.sleep(INTERVAL)
