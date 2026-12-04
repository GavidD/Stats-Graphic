"""Core regression tests. Run from the repo root:   python3 -m unittest discover -s tests -v
(No network needed: the feed is a saved copy of the real UBCO men's volleyball feed.)
Season-PDF tests are skipped automatically if pdfplumber isn't installed."""
import ctypes, importlib.util, json, os, sys, tempfile, unittest
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIX = os.path.join(ROOT, "tests", "fixtures")
os.environ["STATGFX_HOME"] = tempfile.mkdtemp(prefix="statgfx-test-")      # never touch ~/StatGraphics
spec = importlib.util.spec_from_file_location("sg", os.path.join(ROOT, "stat_graphics.py"))
sg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sg)

OUR = "ubco, bco, okanagan"
FEED_XML = open(os.path.join(FIX, "mvb_ubco_vs_brandon_2026-10-23.xml")).read()
PDF = os.path.join(FIX, "2026_Season_Stats_ubco_mvb.pdf")


def feed(xml=FEED_XML):
    return sg.build_feed(ET.fromstring(xml), OUR)


def calc(f, formula, player="U:8", **kw):
    it = dict(stat="CALC", formula=formula, player=player, **kw)
    return sg.calc_text(it, {"player": ""}, f)[0]


class FeedParsing(unittest.TestCase):
    def test_teams_and_players(self):
        f = feed()
        self.assertEqual(f["sport"], "vbgame")
        self.assertEqual(f["teams"]["H"]["ID"], "BCO")
        self.assertEqual(f["teams"]["V"]["ID"], "BDN")
        self.assertEqual(f["u"], "H")                         # "our team" matched by id/name keywords
        self.assertNotIn("TM", [p["num"] for p in f["players"]["H"]])    # the TEAM pseudo-player is skipped
        self.assertEqual(sg.get_player(f, "U:8")["id"]["LAST"], "Manuel")   # "Last, First" is split correctly

    def test_stat_values(self):
        f = feed()
        self.assertEqual(sg.value_for(f, "U:attack.k", ""), "7")
        self.assertEqual(sg.value_for(f, "O:POINTS", ""), "14")


class LastScorerTracking(unittest.TestCase):
    """The men's feed has an EMPTY <plays>, so the scorer is found by watching counters change."""
    def setUp(self):
        self.e = sg.Engine.__new__(sg.Engine)
        self.e.track, self.e.project = None, {}

    def step(self, xml):
        f = feed(xml)
        self.e.track_scores(f)
        return f

    def test_sequence(self):
        f = self.step(FEED_XML)
        self.assertFalse(f["last_scorers"])                   # blank until the first point after start
        kill = FEED_XML.replace('<attack k="2" e="0" ta="6" pct=".333"/>', '<attack k="3" e="0" ta="7" pct=".429"/>') \
                       .replace('hpoints="15"', 'hpoints="16"')
        f = self.step(kill)
        self.assertEqual(f["last_scorers"]["A"], {"side": "H", "num": "8"})
        self.assertEqual(f["game"]["LAST_SCORE_TYPE"], "Kill")
        # scorekeeper moves the kill from #8 to #10 (a count goes DOWN, score unchanged) -> must keep #8, not blank
        fix = kill.replace('<attack k="3" e="0" ta="7" pct=".429"/>', '<attack k="2" e="0" ta="6" pct=".333"/>') \
                  .replace('<attack k="2" e="1" ta="7" pct=".143"/>', '<attack k="3" e="1" ta="7" pct=".143"/>')
        f = self.step(fix)
        self.assertEqual(f["last_scorers"]["A"]["num"], "8")
        new_set = fix.replace('game="1" serving', 'game="2" serving')
        f = self.step(new_set)
        self.assertFalse(f["last_scorers"])                   # a new set starts blank


class Formulas(unittest.TestCase):
    def setUp(self):
        self.f = feed()

    def test_math(self):
        self.assertEqual(calc(self.f, "U:attack.k / U:attack.ta", decimals="3", lead0=True), ".333")
        self.assertEqual(calc(self.f, "U:attack.k / U:attack.ta", calc_fmt="percent", decimals="0"), "33%")
        self.assertEqual(calc(self.f, "(U:attack.k + U:serve.sa) * 2 - 1", decimals="0"), "13")
        self.assertEqual(calc(self.f, "max(U:attack.k, O:attack.k)", decimals="0"), "7")
        self.assertEqual(calc(self.f, "-U:attack.k", decimals="0"), "-7")

    def test_failures_are_safe(self):
        self.assertEqual(calc(self.f, "U:attack.k / 0"), "-")                 # divide by zero -> "-"
        self.assertEqual(calc(self.f, "U:attack.k +"), "-")                   # syntax error -> "-"
        self.assertEqual(calc(self.f, "U:nope"), "-")                         # unknown stat -> "-"
        self.assertEqual(calc(self.f, "__import__('os')"), "-")               # no eval(): functions are whitelisted
        self.assertEqual(calc(self.f, "PL:attack.k", player="A:@last"), "")   # no last scorer yet -> blank


class Logos(unittest.TestCase):
    def test_auto_match(self):
        f = feed()
        self.assertEqual(sg.auto_logo("opp_logo", f, ["BDN.png", "x.png"]), "BDN.png")                 # by team id
        self.assertEqual(sg.auto_logo("opp_logo", f, ["brandon.png"]), "brandon.png")                    # by name
        self.assertEqual(sg.auto_logo("our_logo", f, ["bco.png", "BDN.png"]), "bco.png")
        self.assertIsNone(sg.auto_logo("opp_logo", f, ["calgary.png"]))


class NDI(unittest.TestCase):
    def test_struct_layout(self):                             # must match NDIlib_video_frame_v2_t (72 bytes on 64-bit)
        self.assertEqual(ctypes.sizeof(sg._VideoFrame), 72)
        self.assertEqual(ctypes.sizeof(sg._SendCreate), 24)
        self.assertEqual(sg.NDI_FOURCC_RGBA, int.from_bytes(b"RGBA", "little"))


@unittest.skipUnless(importlib.util.find_spec("pdfplumber"), "pdfplumber not installed")
class SeasonPDF(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = sg.parse_season_pdf(PDF)

    def test_parse(self):
        s = self.s
        self.assertEqual((s["asof"], s["record"]), ("Nov 13, 2026", "10-5"))
        self.assertEqual(len(s["players"]), 14)
        self.assertEqual(len(s["columns"]), 21)
        self.assertEqual(s["columns"][1], ["attack.k", "Attack K"])
        self.assertIn("pts", [k for k, _ in s["columns"]])                    # PTS belongs to no group
        manuel = next(p for p in s["players"] if p["num"] == "8")
        self.assertEqual((manuel["stats"]["attack.k"], manuel["stats"]["attack.pct"]), ("37", ".162"))
        self.assertEqual(s["summary"]["total"]["attack.k"], "217")

    def test_lookup_and_formula(self):
        old = dict(sg.SEASON)
        try:
            sg.SEASON["U"] = self.s
            f = feed()
            self.assertEqual(sg.item_text(dict(stat="PS:attack.k", player="U:8"), {}, f), "37")
            self.assertEqual(sg.item_text(dict(stat="PS:attack.k", player="U:99"), {}, f), "")     # not in the PDF
            self.assertEqual(calc(f, "PS:attack.k / PS:attack.ta", decimals="3", lead0=True), ".374")
            self.assertEqual(sg.item_text(dict(stat="PS:sp", player="U:9"), {}, f), "6")            # duplicate #9: name picks the row
        finally:
            sg.SEASON.update(old)


class AutoHideAndPopups(unittest.TestCase):
    """Auto-hide (item.hide_when / hide_graphic) and pop-up graphics (graphic.popup)."""
    KILL = FEED_XML.replace('<attack k="2" e="0" ta="6" pct=".333"/>', '<attack k="3" e="0" ta="7" pct=".429"/>') \
                   .replace('hpoints="15"', 'hpoints="16"')

    def test_hide_rules(self):
        f, g = feed(), {"player": ""}
        h = lambda **it: sg.is_hidden(dict(it), g, f)
        self.assertTrue(h(stat="PL:NAME", player="A:@last", hide_when="empty"))      # nobody has scored yet
        self.assertFalse(h(stat="PL:NAME", player="U:8", hide_when="empty"))
        self.assertTrue(h(stat="CALC", formula="U:attack.k / 0", hide_when="empty"))  # "-" counts as no value
        self.assertFalse(h(stat="U:SCORE", hide_when="empty"))                       # 0 is a value...
        self.assertTrue(h(stat="U:SCORE", hide_when="zero"))                         # ...unless asked
        self.assertFalse(h(stat="U:attack.k", hide_when="zero"))                     # 7
        self.assertFalse(h(stat="PL:NAME", player="A:@last"))                        # off by default
        self.assertFalse(sg.is_hidden(dict(stat="PL:NAME", player="A:@last", hide_when="empty"), g, None))  # editor, no data

    def test_hide_whole_graphic(self):
        f = feed()
        g = {"player": "", "items": [dict(stat="U:attack.k", x=200, y=200, size=80, color="#ffffff"),
                                     dict(stat="PL:NAME", player="A:@last", hide_when="empty", hide_graphic=True, x=200, y=400, size=80)]}
        img = sg.render(g, f, sg.HEADSHOTS)[0]
        self.assertIsNone(img.getchannel("A").getbbox())                    # fully transparent on air
        g["items"][1]["hide_graphic"] = False
        img = sg.render(g, f, sg.HEADSHOTS)[0]
        self.assertIsNotNone(img.getchannel("A").getbbox())                 # only that item hides
        pv, _boxes, notes = sg.render(g, f, sg.HEADSHOTS, preview=True)
        self.assertTrue(notes[1].startswith("Hidden on air"))

    def _engine(self, graphics):
        e = sg.Engine.__new__(sg.Engine)
        e.lock, e.track, e.score_n, e.score_prev = sg.threading.RLock(), None, 0, None
        e.pop_t, e.pop_force, e.pop_wake, e.pop_live = {}, {}, None, []
        e.sigs, e.written, e.render_error = {}, {}, ""
        out = tempfile.mkdtemp(prefix="statgfx-out-")
        e.project = {"output_dir": out, "graphics": graphics}
        e.ndi = type("N", (), {"sync": lambda *a: None, "set_frame": lambda *a: None})()
        e.logo_cfg = lambda: {"dir": sg.LOGOS, "opp_logo": "auto", "our_logo": "auto"}
        return e, out

    def step(self, e, xml):
        f = feed(xml)
        e.track_scores(f)
        e.note_score(f)
        e.feed = f
        return f

    def test_popup_events(self):
        e, out = self._engine([{"name": "Pop", "popup": True, "popup_on": "U", "popup_secs": 5,
                                "items": [dict(stat="PL:NAME", player="U:@last", x=300, y=300, size=80)]}])
        alpha = lambda: sg.Image.open(os.path.join(out, "Pop.png")).getchannel("A").getbbox()
        self.step(e, FEED_XML)                                    # first look = baseline: no pop
        e.render_all()
        self.assertIsNone(alpha())
        self.assertEqual(e.pop_live, [])
        self.step(e, self.KILL)                                   # UBCO kill -> on air
        e.render_all()
        self.assertIsNotNone(alpha())
        self.assertEqual(e.pop_live, [0])
        self.assertIsNotNone(e.pop_wake)
        e.pop_t = {k: v - 10 for k, v in e.pop_t.items()}        # 10 s later -> transparent again
        e.render_all()
        self.assertIsNone(alpha())
        fix = self.KILL.replace('<attack k="3" e="0" ta="7" pct=".429"/>', '<attack k="2" e="0" ta="6" pct=".333"/>') \
                       .replace('<attack k="2" e="1" ta="7" pct=".143"/>', '<attack k="3" e="1" ta="7" pct=".143"/>')
        t = dict(e.pop_t)
        self.step(e, fix)                                         # scorekeeper correction: no pop
        self.assertEqual(e.pop_t, t)
        e.popup_test(0)                                           # "Test now"
        e.render_all()
        self.assertIsNotNone(alpha())

    def test_opponent_trigger_ignores_our_points(self):
        e, out = self._engine([{"name": "Opp", "popup": True, "popup_on": "O", "items": [dict(stat="CUSTOM", text="X", x=100, y=100)]}])
        self.step(e, FEED_XML)
        self.step(e, self.KILL)                                   # our kill
        e.render_all()
        self.assertEqual(e.pop_live, [])


class WebImport(unittest.TestCase):
    """Season stats + headshots from SIDEARM team sites (saved pages, served locally: no internet needed)."""
    @staticmethod
    def page(name):
        import gzip
        return gzip.open(os.path.join(FIX, name), "rt", encoding="utf-8").read()

    def test_stats_page(self):
        d = sg.parse_season_html(self.page("web_ufv_mvb_stats_2026.html.gz"), "u")
        self.assertEqual((len(d["players"]), d["record"]), (14, "0-8"))
        keys = [k for k, _ in d["columns"]]
        for k in ("attack.k", "attack.pct", "serve.sa", "dig.dig", "block.bs", "block.ba", "pts", "sp"):
            self.assertIn(k, keys)                              # same keys as the PDF, so PS: items keep working
        sk = next(p for p in d["players"] if p["num"] == "3")
        self.assertEqual(sk["name"], "Skipina, Danilo")
        self.assertEqual((sk["stats"]["attack.k"], sk["stats"]["attack.pct"], sk["stats"]["pts"]), ("40", ".150", "47.5"))
        self.assertEqual(sk["stats"]["serve.re"], sk["stats"]["recept.re"])       # PDF-style alias
        self.assertEqual(d["summary"]["total"]["attack.k"], "253")
        self.assertEqual(d["checks"], [])                       # UFV's numbers add up

    def test_mistakes_are_reported(self):
        d = sg.parse_season_html(self.page("web_brandon_mvb_stats_2026.html.gz"), "u")
        names = [p["name"] for p in d["players"]]
        self.assertIn("Baraniuk, Ethan", names)                 # no doubled "1Baranuik" from the mobile-only copy
        self.assertTrue(any("#1 is listed twice" in c and "split" in c for c in d["checks"]))
        bad = {"players": [{"num": "4", "name": "A", "stats": {"attack.k": "10", "attack.e": "2", "attack.ta": "20",
                                                               "attack.pct": ".500", "block.bs": "1", "block.ba": "2", "block.blk": "5"}}]}
        c = sg.season_checks(bad)
        self.assertTrue(any("hitting" in x for x in c) and any("blocks" in x for x in c))

    def test_urls(self):
        self.assertEqual(sg.sport_urls("gocascades.ca/sports/mens-volleyball/stats/2026"),
                         ("https://gocascades.ca/sports/mens-volleyball/roster", "https://gocascades.ca/sports/mens-volleyball/stats/2026"))
        with self.assertRaises(ValueError):
            sg.sport_urls("https://example.com/whatever")
        self.assertEqual(sg.suggest_site("University of the Fraser Valley", "https://sidearmstats.com/x/mvball/1.xml"),
                         "https://gocascades.ca/sports/mens-volleyball/roster")
        self.assertEqual(sg.suggest_site("University of British Columbia Okanagan", "/mvball/"), "https://goheat.ca/sports/mens-volleyball/roster")
        self.assertEqual(sg.suggest_site("Nowhere U", "/mvball/"), "")

    def test_headshots_download(self):
        import http.server, threading, io as _io
        roster = self.page("web_ufv_mvb_roster.html.gz").encode()
        buf = _io.BytesIO()
        sg.Image.new("RGB", (400, 600), (200, 30, 30)).save(buf, "JPEG")
        jpg = buf.getvalue()

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                body = roster if "/roster" in self.path else jpg if self.path.startswith("/images/") else b""
                self.send_response(200 if body else 404)
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            base = "http://127.0.0.1:%d/sports/mens-volleyball/roster" % srv.server_port
            folder = tempfile.mkdtemp(prefix="statgfx-hs-")
            r = sg.fetch_headshots(base, folder)
            self.assertEqual(len(r["saved"]), 14)
            self.assertTrue(os.path.isfile(os.path.join(folder, "14.jpg")))     # Tucker Cacic
            r = sg.fetch_headshots(base, folder)                                 # second run keeps what's there
            self.assertEqual((len(r["saved"]), len(r["kept"])), (0, 14))
            r = sg.fetch_headshots(base, folder, replace=True)
            self.assertEqual(len(r["saved"]), 14)
            self.assertEqual(len(os.listdir(os.path.join(folder, "_replaced"))), 14)
        finally:
            srv.shutdown()


class HeadshotCropping(unittest.TestCase):
    def setUp(self):
        self.hs = tempfile.mkdtemp(prefix="statgfx-crop-")
        os.makedirs(os.path.join(self.hs, "UFV"))
        im = sg.Image.new("RGB", (400, 600), (255, 255, 255))
        sg.ImageDraw.Draw(im).rectangle((100, 50, 300, 250), fill=(255, 0, 0))       # the "face"
        im.save(os.path.join(self.hs, "UFV", "14.jpg"), quality=95)
        im.save(os.path.join(self.hs, "UFV", "3.jpg"), quality=95)

    def test_crop_keeps_original_and_resets(self):
        f = os.path.join(self.hs, "UFV", "14.jpg")
        sg.crop_headshot(self.hs, "UFV/14.jpg", [0.25, 50 / 600, 0.5, 200 / 600])
        self.assertEqual(sg.Image.open(f).size, (200, 200))
        self.assertTrue(os.path.isfile(os.path.join(self.hs, "UFV", "_original", "14.jpg")))
        sg.crop_headshot(self.hs, "UFV/14.jpg", [0, 0, 1, 0.5])                    # re-crop starts from the original
        self.assertEqual(sg.Image.open(f).size, (400, 300))
        lst = sg.list_headshots(self.hs)
        self.assertEqual([x["folder"] for x in lst], ["UFV"])                      # _original isn't listed
        self.assertEqual([x["name"] for x in lst[0]["files"]], ["3", "14"])        # number order
        self.assertEqual(lst[0]["files"][1]["crop"], [0.0, 0.0, 1.0, 0.5])
        sg.crop_headshot(self.hs, "UFV/14.jpg", None)
        self.assertEqual(sg.Image.open(f).size, (400, 600))
        self.assertIsNone(sg.list_headshots(self.hs)[0]["files"][1]["crop"])

    def test_paths_stay_inside(self):
        for bad in ("../x.jpg", "/etc/passwd", "UFV/nope.jpg", "UFV/../../x.jpg"):
            with self.assertRaises(ValueError):
                sg.hs_file(self.hs, bad)
        with self.assertRaises(ValueError):
            sg.crop_headshot(self.hs, "UFV/3.jpg", [0, 0, 0.01, 0.01])            # too small

    def test_zoom_framing(self):
        src = sg.Image.open(os.path.join(self.hs, "UFV", "14.jpg")).convert("RGBA")
        args = (100, 100, "cover", 0, "rect", 0, 0, (255, 255, 255), 1.0)
        plain = sg.build_tile(src, *args)
        same = sg.build_tile(src, *args, 100, 50)
        self.assertEqual(plain.tobytes(), same.tobytes())                          # defaults = old look
        z = sg.build_tile(src, *args, 200, 50)                                      # 2x, top: mostly the red face
        self.assertGreater(sum(1 for p in z.getdata() if p[0] > 200 and p[1] < 80), 5000)


class PhotoshopBackgrounds(unittest.TestCase):
    """Background removal plumbing, with a fake osascript/Photoshop (the real one only exists on the Mac)."""
    def setUp(self):
        os.environ["STATGFX_OSASCRIPT"] = "%s %s" % (sys.executable, os.path.join(ROOT, "tests", "fake_osascript.py"))
        os.environ.pop("FAKE_PS", None)
        self.d = os.path.join(tempfile.mkdtemp(prefix="statgfx-bg-"), "UFV")
        os.makedirs(self.d)
        for n in ("3", "14"):
            im = sg.Image.new("RGB", (300, 400), (255, 255, 255))
            sg.ImageDraw.Draw(im).ellipse((80, 60, 220, 380), fill=(20, 90, 40))   # the "player" on white
            im.save(os.path.join(self.d, n + ".jpg"), quality=95)

    def tearDown(self):
        os.environ.pop("STATGFX_OSASCRIPT", None)
        os.environ.pop("FAKE_PS", None)

    def test_cutout_and_restore(self):
        sg.crop_headshot(os.path.dirname(self.d), "UFV/14.jpg", [0, 0, 1, 0.9])      # cropped first
        self.assertEqual(sorted(sg.bg_candidates(self.d)), ["14.jpg", "3.jpg"])
        seen = []
        r = sg.photoshop_cutout(self.d, sg.bg_candidates(self.d), lambda n, t: seen.append(n))
        self.assertEqual((sorted(r["done"]), r["failed"]), (["14", "3"], []))
        self.assertTrue(sg.is_cutout(os.path.join(self.d, "14.png")))
        self.assertFalse(os.path.exists(os.path.join(self.d, "14.jpg")))               # .png is the photo now
        self.assertTrue(os.path.isfile(os.path.join(self.d, "_with_background", "14.jpg")))
        self.assertTrue(os.path.isfile(os.path.join(self.d, "_with_background", "14.uncropped.jpg")))
        self.assertFalse(os.path.exists(os.path.join(self.d, "_bgwork")))
        self.assertEqual(sg.bg_candidates(self.d), [])                                  # nothing left to do
        self.assertEqual(sg.restore_backgrounds(self.d), 2)
        self.assertEqual(sorted(f for f in os.listdir(self.d) if "." in f), ["14.jpg", "3.jpg"])
        self.assertTrue(os.path.isfile(os.path.join(self.d, "_original", "14.jpg")))   # crop original back in place

    def test_bad_result_keeps_original(self):
        os.environ["FAKE_PS"] = "opaque"
        r = sg.photoshop_cutout(self.d, ["3.jpg"])
        self.assertEqual(r["done"], [])
        self.assertIn("didn't look right", r["failed"][0])
        self.assertTrue(os.path.isfile(os.path.join(self.d, "3.jpg")))

    def test_permission_message(self):
        os.environ["FAKE_PS"] = "auth"
        with self.assertRaises(ValueError) as cm:
            sg.photoshop_cutout(self.d, ["3.jpg"])
        self.assertIn("Automation", str(cm.exception))
        self.assertTrue(os.path.isfile(os.path.join(self.d, "3.jpg")))

    def test_jsx_is_wellformed(self):
        jsx = sg.PS_JSX % {"files": json.dumps([["/a b/1.jpg", "/w/1.png"]]), "progress": json.dumps("/w/p.txt")}
        for needle in ("removeBackground", "autoCutout", "PNGSaveOptions", "DialogModes.NO", "DONOTSAVECHANGES"):
            self.assertIn(needle, jsx)


class OpponentPhotoFolder(unittest.TestCase):
    def test_chosen_folder(self):
        f = feed()                                                  # opponent = Brandon (BDN)
        hs = tempfile.mkdtemp(prefix="statgfx-opp-")
        for d in ("BDN", "Opposing Team"):
            os.makedirs(os.path.join(hs, d))
        sg.Image.new("RGB", (10, 10)).save(os.path.join(hs, "Opposing Team", "8.jpg"))
        sg.Image.new("RGB", (10, 10)).save(os.path.join(hs, "8.jpg"))              # our #8 (Manuel)
        opp, ours = sg.get_player(f, "O:8"), sg.get_player(f, "U:8")
        self.assertIsNone(sg.find_photo(opp, f, hs))                               # auto: BDN folder is empty
        self.assertTrue(sg.find_photo(opp, f, hs, "Opposing Team").endswith(os.path.join("Opposing Team", "8.jpg")))
        self.assertEqual(sg.find_photo(ours, f, hs, "Opposing Team"), os.path.join(hs, "8.jpg"))   # our team unaffected
        self.assertEqual(sg.opp_photo_dir(f, hs), os.path.join(hs, "BDN"))


class BasketballSeason(unittest.TestCase):
    """Basketball season stats: three columns called AVG, made-attempts pairs, conference-only page, per-game table."""
    def test_pdf(self):
        try:
            d = sg.parse_season_pdf(os.path.join(FIX, "2026_Season_Stats_tru_wbb.pdf"))
        except ValueError as e:
            self.skipTest(str(e))                              # pdfplumber not installed
        keys = [k for k, _ in d["columns"]]
        for k in ("min_avg", "reb_avg", "pts_avg", "fgm", "fga", "3fgm", "3fga", "ftm", "fta", "gp", "gs"):
            self.assertIn(k, keys)
        self.assertFalse(any(k.endswith("_2") for k in keys))  # conference-only page ignored
        self.assertNotIn("avg", keys)
        h = next(p for p in d["players"] if p["num"] == "12")["stats"]
        self.assertEqual((h["min_avg"], h["reb_avg"], h["pts_avg"], h["pts"]), ("36.1", "13.1", "12.9", "103"))
        self.assertEqual((h["fgm"], h["fga"], h["gp"], h["gs"]), ("37", "101", "8", "7"))
        self.assertEqual((h["avg"], h["avg_3"]), ("36.1", "12.9"))   # old keys still work
        self.assertEqual(d["record"], "3-5")
        self.assertEqual(sg.season_checks(d), [])
        bad = {"players": [dict(num="1", name="X", stats=dict(h, fgpct=".500", tot="99"))]}
        c = sg.season_checks(bad)
        self.assertTrue(any("FG%" in x for x in c) and any("rebounds" in x for x in c))

    def test_web_totals_not_overwritten(self):
        d = sg.parse_season_html(WebImport.page("web_ufv_wbb_stats.html.gz"), "u")
        s = next(p for p in d["players"] if p["num"] == "3")["stats"]
        self.assertEqual((s["scoring.pts"], s["avg.pts"], s["ast"], s["avg.ast"]), ("128", "16.0", "25", "3.1"))


if __name__ == "__main__":
    unittest.main()
