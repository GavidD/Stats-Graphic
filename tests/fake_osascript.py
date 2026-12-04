"""Stand-in for macOS `osascript` + Photoshop in tests (STATGFX_OSASCRIPT="python3 tests/fake_osascript.py").
Reads FILES / PROGRESS from the JSX the app sends, "removes" near-white background, writes the progress file.
FAKE_PS=auth  -> macOS Automation refusal;  FAKE_PS=opaque -> returns a result with no transparency."""
import json, os, re, sys
from PIL import Image

jsx = sys.argv[-1]
assert 'tell application id "com.adobe.Photoshop"' in sys.argv[-2] and "do javascript jsxCode" in sys.argv[-2]
mode = os.environ.get("FAKE_PS", "")
if mode == "auth":
    sys.stderr.write("execution error: Not authorized to send Apple events to Adobe Photoshop. (-1743)\n")
    sys.exit(1)
m = re.search(r"var FILES = (\[.*?\]), PROGRESS = (\".*?\");", jsx, re.S)
files, progress = json.loads(m.group(1)), json.loads(m.group(2))
for i, (src, dst) in enumerate(files):
    im = Image.open(src).convert("RGBA")
    if mode != "opaque":
        im.putdata([(r, g, b, 0 if min(r, g, b) > 235 else 255) for r, g, b, a in im.getdata()])
    im.save(dst)
    with open(progress, "a") as f:
        f.write("%d\tok remove background\n" % i)
print("done")
