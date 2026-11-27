#!/usr/bin/env python3
"""
Live stats -> Photoshop text layers -> PNG export (macOS).

Run:  python3 ps_feed.py
Keep your PSD open and active in Photoshop while this runs.
First run: allow Automation access when macOS asks.
"""
import os, subprocess, time, urllib.request
import xml.etree.ElementTree as ET

# ---- SETTINGS -------------------------------------------------------
URL = "https://sidearmstats.com/ubcokanagan/wsoc/1.xml"
PS_BUNDLE_ID = "com.adobe.Photoshop"  # works for any installed version; set "" to use PS_APP
PS_APP = "Adobe Photoshop 2026"      # only used if PS_BUNDLE_ID is ""
INTERVAL = 60                        # seconds between refreshes
# ---------------------------------------------------------------------

# ---- EDIT THIS BLOCK FOR BASKETBALL ---------------------------------
# LAYER_SUFFIX: (path under <team>, attribute)
# Values are summed across all matching nodes (per-period data adds up).
# Output layers are V_<suffix> and H_<suffix>.
STATS = {
    "FG":  ("totals/shots",       "sog"),      # field goals  <- shots on goal
    "REB": ("linescore/lineprd",  "corners"),  # rebounds     <- corners
    "TO":  ("totals/penalty",     "fouls"),    # turnovers    <- fouls
    "AST": ("totals/shots",       "a"),        # assists      <- assists
}

# Single fields: layer name -> value
def extras(root, t):
    st = root.find("status")
    return {
        "V_NAME": t["V"].get("name"),
        "H_NAME": t["H"].get("name"),
        "V_SCORE": t["V"].find("linescore").get("score"),
        "H_SCORE": t["H"].find("linescore").get("score"),
        "CLOCK": st.get("clock"),
        "PERIOD": "P" + st.get("period"),
    }
# ---------------------------------------------------------------------


def stat(team, path, attr):
    return str(sum(int(n.get(attr) or 0) for n in team.findall(path)))


def fetch():
    root = ET.fromstring(urllib.request.urlopen(URL, timeout=10).read())
    t = {x.get("vh"): x for x in root.findall("team")}
    vals = extras(root, t)
    for key, (path, attr) in STATS.items():
        for side in ("V", "H"):
            vals[f"{side}_{key}"] = stat(t[side], path, attr)
    return vals


def push(vals):
    sets = "\n".join(f'setText("{k}", "{v}");' for k, v in vals.items())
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
    # JSX source is passed as an argument (no temp file, no escaping issues)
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
            print("skipped:", e)   # last good PNG stays on disk
        time.sleep(INTERVAL)
