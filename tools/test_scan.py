"""Quick checks for engine/scan.py, with made-up photos and shapes. No Object Capture, a few seconds.  Run: python tools/test_scan.py"""
import math, struct, subprocess, sys, tempfile
from pathlib import Path
import cv2, numpy as np, pillow_heif
from PIL import Image
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "engine"))
import scan

bad = 0
has = lambda lines, level, word: any(l == level and word in t for l, t in lines)
def ok(name, good, more=""):
    global bad; bad += not good
    print(("ok    " if good else "WRONG ") + name + (f"  ({more})" if more != "" else ""))

rng = np.random.default_rng(1)
def picture(w=2400, h=1800, light=1.0):
    g = np.full((h, w, 3), 120, np.uint8)
    for _ in range(500):
        x, y = rng.integers(0, w), rng.integers(0, h); a, b = rng.integers(8, 160, 2)
        cv2.ellipse(g, (int(x), int(y)), (int(a), int(b)), int(rng.integers(0, 180)), 0, 360, [int(v) for v in rng.integers(20, 235, 3)], -1, cv2.LINE_AA)
    return np.clip(g * light, 0, 255).astype(np.uint8)
def apple_note(v):                                      # the part of an iPhone photo that holds the pull of gravity
    head = b"Apple iOS\0\0\1MM" + struct.pack(">H", 1); at = len(head) + 12 + 4
    return head + struct.pack(">HHII", 8, 10, 3, at) + b"\0" * 4 + b"".join(struct.pack(">ii", round(x * 1000), 1000) for x in v)

# ---- the pictures ----
def sharp(g): k = 1600 / max(g.shape[:2]); return scan.sharpness(cv2.resize(cv2.cvtColor(g, 6), None, fx=k, fy=k, interpolation=3).astype(np.float32))
p = picture(); shake = lambda n, deg: cv2.warpAffine(np.pad(np.full((1, n), 1 / n, np.float32), ((n // 2, n // 2), (0, 0))), cv2.getRotationMatrix2D((n // 2, n // 2), deg, 1), (n, n))
ok("sharp photo", sharp(p) >= scan.SOFT, f"{sharp(p):.2f}")
ok("out of focus", sharp(cv2.GaussianBlur(p, (0, 0), 5)) < scan.BLURRY, f"{sharp(cv2.GaussianBlur(p, (0, 0), 5)):.2f}")
for deg in (0, 30, 90): s = sharp(cv2.filter2D(p, -1, shake(25, deg))); ok(f"shaken hand {deg} degrees", s < scan.BLURRY, f"{s:.2f}")
ok("a dark photo is not called blurry", sharp(picture(light=.25)) >= scan.SOFT)
for v, want in (((0, -1, 0), 0), ((0, 0, -1), 90), ((0, -.87, -.5), 30), ((-.7, -.5, -.5), 30), ((0, -.9, .3), -18)):
    t = scan.tilt_of({37500: apple_note(v)}); ok(f"tilt {want}", abs(t - want) < 1.5, f"{t:.0f}")
ok("no tilt in other phones", scan.tilt_of({37500: b"Samsung"}) is None and scan.tilt_of({}) is None and scan.tilt_of({37500: b"Apple iOS\0\0\1MM\0\5"}) is None)

# ---- the folder ----
pillow_heif.register_heif_opener()
with tempfile.TemporaryDirectory() as d:
    d = Path(d); im = Image.fromarray(p); im.save(d / "a b.jpg"); im.rotate(90, expand=True).save(d / "10.png", format="HEIF"); im.save(d / "IMG_2.HEIC", format="PNG", compress_level=1)
    (d / "same.jpg").write_bytes((d / "a b.jpg").read_bytes()); (d / "live.MOV").write_bytes(b"x"); (d / "notes.pdf").write_bytes(b"x"); (d / "cut.jpg").write_bytes((d / "a b.jpg").read_bytes()[:3000]); (d / "info.txt").write_text("type: object\n")
    Image.fromarray(np.dstack([p, np.full(p.shape[:2], 255, np.uint8)])).save(d / "see through.heic", format="HEIF"); e = Image.Exif(); e[274] = 6; im.rotate(5).save(d / "side.jpg", exif=e.tobytes())
    photos, other, twice = scan.read_photos(d); names = {x["name"] for x in photos}
    ok("opens photos whatever the name says", names == {"a b.jpg", "10.png", "IMG_2.HEIC", "see through.heic", "side.jpg"}, names)
    ok("copies, films and other files", len(twice) == 1 and sorted(other) == ["cut.jpg", "notes.pdf"], (twice, other))
    scan.stage(d, photos, d / "3d" / "photos"); made = {x["name"]: Image.open(d / "3d/photos" / x["staged"]) for x in photos}
    ok("clean upright JPG copies", len(list((d / "3d/photos").iterdir())) == 5 and all(i.format == "JPEG" and i.mode == "RGB" and i.getexif().get(274, 1) == 1 for i in made.values()) and made["side.jpg"].size == (1800, 2400))
    ok("'object' is a type", scan.read_folder(d)["height"] == 0)
    for text, word in (("type: painting", "build.py"), ("title: x", "build.py"), ("type: car", "type:"), ("type: object\nheight_cm: tall", "number")):
        (d / "info.txt").write_text(text)
        try: scan.read_folder(d); ok(f"refuses '{text}'", False)
        except scan.Problem as e: ok("refuses " + repr(text), word in str(e))
    subprocess.run(["git", "init", "-q", str(d)]); (d / "info.txt").write_text("type: object")
    try: scan.read_folder(d); ok("refuses a folder that would be published", False)
    except scan.Problem as e: ok("refuses a folder that would be published", "published" in str(e))

with tempfile.TemporaryDirectory() as d:                # the object alone on a white or a black backdrop
    for name, back, light, want in (("white backdrop", 246, 1, "GOOD"), ("black backdrop", 4, 1, "GOOD"), ("dark room", 60, .25, "STOP"), ("burnt", 255, 1, "STOP")):
        g = np.full((1800, 2400, 3), back, np.uint8); g[500:1300, 800:1600] = p[500:1300, 800:1600]; f = Path(d) / "x.jpg"; Image.fromarray(np.clip(g * light, 0, 255).astype(np.uint8)).save(f, quality=92); x = scan.look(f)
        lines = scan.judge_pictures([{**x, "name": str(i)} for i in range(45)], [], []); level = "GOOD" if has(lines, "GOOD", "The light") else next((l for l, t in lines if "Too dark" in t or "Too bright" in t), "?")
        ok(name, (level == "GOOD") == (want == "GOOD"), f"{x['light']} {x['burnt']}")

# ---- the words ----
def shots(n, **k): return [{"name": f"{i}.heic", "px": 4032, "sharp": 1.8, "light": 210, "burnt": .02, "tilt": [5, 30, 60][i % 3], **k} for i in range(n)]
def cams(places):
    out = []
    for i, (deg, down) in enumerate(places):
        a, e = math.radians(deg), math.radians(down); back = np.array([math.cos(e) * math.sin(a), math.sin(e), math.cos(e) * math.cos(a)]); x = np.cross([0, 1, 0], back); x /= np.linalg.norm(x); m = np.stack([x, np.cross(back, x), back], 1)
        w = math.sqrt(max(1e-9, 1 + np.trace(m))) / 2; q = [(m[2, 1] - m[1, 2]) / (4 * w), (m[0, 2] - m[2, 0]) / (4 * w), (m[1, 0] - m[0, 1]) / (4 * w), w]
        out.append({"photo": f"{i}.heic", "position": (np.array([3, 1, -2]) + back * 2).tolist(), "rotation_xyzw": [float(v) for v in q]})
    return out
ok("few photos", has(scan.judge_pictures(shots(5), [], []), "STOP", "Too few") and has(scan.judge_pictures(shots(12), [], []), "FIX", "Few") and has(scan.judge_pictures(shots(45), [], []), "GOOD", "45"))
ok("no photos at all", has(scan.judge_pictures([], [], []), "STOP", "Too few"))
ok("dark, bright, blurry, small", all(has(scan.judge_pictures(shots(30)[:-1] + shots(1, **k), [], []), "FIX", w) for k, w in (({"light": 60}, "Too dark"), ({"burnt": .7}, "Too bright"), ({"sharp": 1.2}, "Blurry"), ({"px": 1000}, "Too small"))))
ok("all blurry stops", has(scan.judge_pictures(shots(30, sharp=1.2), [], []), "STOP", "Blurry"))
ring = [(i * 15 + 3, [5, 30, 60][i % 3]) for i in range(24)]; c = cams(ring); aim, spots = scan.where(c)
ok("finds the middle and the angles", np.allclose(aim, [3, 1, -2], atol=1e-3) and all(abs(s["round"] - r) < .1 and abs(s["down"] - e) < .1 for s, (r, e) in zip(spots, ring)))
r = scan.judge_places(shots(24), c); ok("a full round is good", {l for l, _ in r} == {"GOOD"}, r if {l for l, _ in r} != {"GOOD"} else "")
half = scan.judge_places(shots(12), cams(ring[:12])); ok("half a round is not", has(half, "FIX", "One side is missing"))
ok("no low angles, from the phone and from the places", has(scan.judge_places(shots(24, tilt=35), c), "FIX", "No low") and has(scan.judge_places(shots(24, tilt=None), cams([(a, 35) for a, _ in ring])), "FIX", "No low"))
ok("photos that do not fit", has(scan.judge_places(shots(24), c[:20]), "FIX", "did not fit") and has(scan.judge_places(shots(60), c), "STOP", "fit together"))

# ---- finding the object, whatever it is ----
def sheet(a, b, n):                                     # a grid of points on two directions
    u, v = np.meshgrid(np.linspace(0, 1, n), np.linspace(0, 1, n)); i = np.arange(n * n).reshape(n, n); q = [i[:-1, :-1], i[:-1, 1:], i[1:, 1:], i[1:, :-1]]
    return lambda f: (f(u.ravel(), v.ravel()), np.concatenate([np.stack([q[0], q[1], q[2]], -1).reshape(-1, 3), np.stack([q[0], q[2], q[3]], -1).reshape(-1, 3)]))
def plane(w, d, y=0, n=60): return sheet(0, 0, n)(lambda u, v: np.stack([(v - .5) * w, np.full_like(u, y), (u - .5) * d], 1))
def egg(c, r, n=30): return sheet(0, 0, n)(lambda u, v: np.stack([c[0] + r[0] * np.sin(v * np.pi) * np.sin(u * 2 * np.pi), c[1] + r[1] * np.cos(v * np.pi), c[2] + r[2] * np.sin(v * np.pi) * np.cos(u * 2 * np.pi)], 1))
def wall(x, h, d, n=40): return sheet(0, 0, n)(lambda u, v: np.stack([np.full_like(u, x), .02 * h + v * h, (u - .5) * d], 1))
def scene(*parts):
    V, F, n = [], [], 0
    for v, f in parts: V.append(v + rng.normal(0, .0007, v.shape)); F.append(f + n); n += len(v)
    return np.vstack(V), np.vstack(F)
def tilted(V, deg): a = math.radians(deg); return V @ np.array([[1, 0, 0], [0, math.cos(a), math.sin(a)], [0, -math.sin(a), math.cos(a)]])
for name, parts, want, lean in (
    ("a tall thin figure", [plane(2, 2), egg((.1, .5, 0), (.08, .5, .08))], ((.02, 1.0, -.08), (.18, 1.0, .08)), 0),
    ("a wide flat bowl", [plane(2, 2), egg((0, .08, .1), (.45, .08, .45))], ((-.45, .16, -.35), (.45, .16, .55)), 0),
    ("a flat top is not the ground", [plane(1.6, 1.6), plane(1.0, 1.0, .5), *[egg((x, .25, z), (.05, .25, .05)) for x in (-.4, .4) for z in (-.4, .4)]], ((-.5, .5, -.5), (.5, .5, .5)), 0),
    ("a loose part comes along", [plane(2, 2), egg((0, .2, 0), (.2, .2, .2)), egg((.12, .5, 0), (.05, .06, .05))], ((-.2, .56, -.2), (.2, .56, .2)), 0),
    ("a wall and another thing far away do not", [plane(3, 3), egg((0, .2, 0), (.15, .2, .15)), wall(-1.4, 1.5, 3), egg((1.2, .3, 1.2), (.2, .3, .2))], ((-.15, .4, -.15), (.15, .4, .15)), 0),
    ("a table that leans a little", [plane(2, 2), egg((0, .25, 0), (.15, .25, .1))], ((-.15, .5, -.1), (.15, .5, .1)), 4)):
    V, F = scene(*parts); V = tilted(V, lean); b = scan.find_object(V, F, np.array([.03, .2, -.02])); lo, hi = want; size = np.linalg.norm(np.subtract(hi, (lo[0], 0, lo[2])))
    good = b is not None and all(b[k] <= lo[k] + .01 for k in (0, 2)) and all(b[3 + k] >= hi[k] - .01 for k in range(3)) and b[1] <= .01 and all(b[k] >= min(lo[k], 0 if k == 1 else 9) - .1 * size and b[3 + k] <= hi[k] + .1 * size for k in range(3))
    ok(name, good, b if not good else "")
V, F = scene(egg((0, 0, 0), (.3, .4, .3))); ok("no ground: the whole scene is made", scan.find_object(V, F, np.zeros(3)) is None)

# ---- lining up: photos drawn with a known lens, and a model that is a little off ----
import match
V1, F1 = scene(plane(3, 3, n=90), egg((0, .4, 0), (.35, .4, .25), 60)); n1 = 2 * 89 ** 2; cell = 1 / 1024; tex = cv2.resize(picture(2048, 2048), (2048, 2048))
def corners(u, v): return np.stack([u, v], -1)
grid = lambda n, x0: (lambda f: corners(x0 + .5 * (f % n) / (n - 1) * .98 + .005, (f // n) / (n - 1) * .98 + .01))
U1 = np.concatenate([grid(90, 0)(F1[:n1]), grid(60, .5)(F1[n1:] - 8100)])
with tempfile.TemporaryDirectory() as d:
    d, list_ = Path(d), cams([(i * 45 + 7, [12, 35, 55][i % 3]) for i in range(8)]); mm = 27.5; e = Image.Exif(); e.get_ifd(0x8769)[41989] = 26
    for c in list_:
        c["position"] = (np.array(c["position"]) - [3, 1, -2] + [0, .3, 0]).tolist(); c["file"] = c["photo"].replace("heic", "jpg"); Image.new("RGB", (1800, 2400)).save(d / c["file"], exif=e.tobytes())
    for c, k in zip(match.cameras(list_, d), list_):
        im, tri, _ = match.draw(V1, F1, U1, tex, {**c, "f": mm / 43.267 * 3000}, 2400); im[tri < 0] = 90; Image.fromarray(np.clip(cv2.GaussianBlur(im, (0, 0), .8) * .8 + 12, 0, 255).astype(np.uint8)).save(d / k["file"], quality=95, exif=e.tobytes())
    wrong = (V1 - V1.mean(0)) @ match.turned(np.radians([.3, -.5, .2])).T + V1.mean(0) + [.012, -.008, .015]
    found, move, apart = match.match((wrong, F1, U1, tex), list_, d); left = np.linalg.norm(match.place(wrong, move) - V1, axis=1).max(); lens = found[0]["f"] / 3000 * 43.267
    ok("finds the small move and the lens", left < .0015 and abs(lens - mm) < .15 and max(a[0] for a in apart.values()) < 1, f"was {np.linalg.norm(wrong - V1, axis=1).max():.4f} off, now {left:.4f}; lens {lens:.2f}")
    other_, _ = scene(plane(3, 3, n=90), egg((0, .4, 0), (.35, .4, .25), 60)); blank = np.full_like(tex, 128)
    try: match.match((other_, F1, U1, blank), list_, d); ok("nothing to compare: says so", False)
    except match.Problem as e: ok("nothing to compare: says so", "could not be matched" in str(e))

# ---- a frozen Object Capture ----
import time
real, scan.tool, scan.FROZEN = scan.tool, lambda: "/bin/sh", 1
with tempfile.TemporaryDirectory() as d:
    t = time.time()
    try: scan.capture(["-c", "echo @progress 5; sleep 60"], Path(d) / "log", "x"); ok("a frozen run is stopped", False)
    except scan.Problem as e: ok("a frozen run is stopped", "frozen" in str(e) and time.time() - t < 30)
    got, code, _ = scan.capture(["-c", "echo @cameras 3; echo noise; exit 1"], Path(d) / "log", "x"); ok("reads the lines of the tool", got == [("cameras", "3")] and code == 1)
scan.tool, scan.FROZEN = real, 180

# ---- the whole command, with a stand-in for Object Capture ----
import contextlib, io, json
from pxr import Usd, UsdGeom
def usdz(path, V, F):
    from pxr import UsdUtils
    with tempfile.TemporaryDirectory() as t:
        st = Usd.Stage.CreateNew(t + "/m.usdc"); m = UsdGeom.Mesh.Define(st, "/m"); m.CreatePointsAttr(V.astype(np.float32)); m.CreateFaceVertexCountsAttr(np.full(len(F), 3)); m.CreateFaceVertexIndicesAttr(F.ravel()); UsdGeom.SetStageUpAxis(st, "Y"); st.Save(); UsdUtils.CreateNewUsdzPackage(t + "/m.usdc", str(path))
asked, fail, tight, seen_tight = [], set(), [], []
def clip(V, F, lo, hi): F = F[((V[F] >= np.array(lo) - .03) & (V[F] <= np.array(hi) + .03)).all((1, 2))]; return np.clip(V, lo, hi), F
def pretend(words, log, title):
    asked.append(words); room, work = Path(words[1]), Path(words[2]); files = sorted(f.name for f in room.iterdir())
    if words[0] == "look":
        (work / "cameras.json").write_text(json.dumps([{**c, "photo": f} for c, f in zip(cams([(i * 360 / len(files), [5, 30, 60][i % 3]) for i in range(len(files))]), files)])); return [("box", "0 0 -5 6 2 1")], 0, 0
    if words[4] in fail: return [("failed", "memory")], 1, 0
    V, F = scene(plane(6, 6), egg((3, .5, -2), (.3, .5, .3))); b = np.array(words[5:], float)
    if not len(b): V = V - [V[:, 0].mean() + 1, 0, 0]       # like the real one: without a box the model is moved
    elif len(asked) < 4 and tight: V, F = clip(V, F, b[:3] + [.15, 0, 0], b[3:]); words[5] += .15; seen_tight.append(1)
    else: V, F = clip(V, F, b[:3], b[3:])
    usdz(work / "model.usdz", V, F); return [("model", "")], 0, 0
scan.capture = pretend; lined = []
scan.line_up = lambda home, mark, big: (lined.append(mark), ({"apart_px": .4, "apart_of_object": .001, "compared": 20, "do_not_fit": []}, True))[1]
scan.judge = lambda home, mark, aim: (judged.append(mark), ({"before": [80, 10, 10], "after": [90, 2, 9], "honest": [89, 3, 9], "kept": True, "no_outline": []}, True))[1]; judged = []
def go(*a):
    asked.clear(); t = io.StringIO()
    with contextlib.redirect_stdout(t): code = scan.main([str(a[0]), *a[1:]])
    return code, t.getvalue()
with tempfile.TemporaryDirectory() as d:
    d = Path(d); (d / "info.txt").write_text("type: object\nheight_cm: 30")
    small = cv2.resize(p, (1200, 900)); before = {}
    def add(a, b):
        for i in range(a, b): g = small.copy(); g[:20, :20] = i; Image.fromarray(cv2.resize(g, (2400, 1800), interpolation=0)).save(d / f"IMG {i}.jpg", quality=80)
    add(0, 5); code, text = go(d); ok("too few photos: stops, no model", code == 2 and "No model was made" in text and not (d / "3d/original.usdz").exists() and not asked)
    add(5, 24); code, text = go(d, "--check"); ok("--check makes no model", code == 0 and all(w[0] == "look" for w in asked) and not (d / "3d/original.usdz").exists())
    code, text = go(d); keep = d / "3d/original.usdz"; first = keep.read_bytes() if keep.exists() else b""; boxes = [w for w in asked if w[0] == "make"]
    ok("makes a rough model, then full quality in the box", code == 0 and [w[4] for w in boxes] == ["preview", "preview", "full"] and all(len(w) == 11 for w in boxes) and boxes[2][5] < 2.7 and boxes[2][8] > 3.3, text if code else "")
    ok("the original is locked, the photos keep their names", (keep.stat().st_mode & 0o222) == 0 and {c["photo"] for c in json.loads((d / "3d/original-cameras.json").read_text())} == {f"IMG {i}.jpg" for i in range(24)})
    code, text = go(d); ok("same photos: nothing is made again", "already there" in text and not asked and len(lined) == 2 and keep.read_bytes() == first)
    add(24, 25); fail |= {"full", "medium"}
    try: go(d); ok("a failed run keeps the original", False)
    except scan.Problem as e: ok("a failed run keeps the original", keep.read_bytes() == first and "could not make" in str(e))
    fail.discard("medium"); code, text = go(d); old = [f for f in (d / "3d").glob("original-*.usdz")]
    ok("new photos: new original, the old one is kept", code == 0 and "medium quality" in text and len(old) == 1 and old[0].read_bytes() == first and keep.exists())
    ok("the photos were not touched", all((d / f"IMG {i}.jpg").exists() for i in range(25)) and not (d / "3d/work").exists())

V, F = scene(plane(3, 3), egg((0, .4, 0), (.3, .4, .2))); aim = np.array([0, .3, 0])
for name, b, want in (("the whole object is in the box", [-.4, -.1, -.3, .4, .9, .3], None), ("one side cut off: the box grows there", [-.4, -.1, -.3, .1, .9, .3], [3]), ("top and back cut off", [-.4, -.1, -.05, .4, .6, .3], [2, 4])):
    W, G_ = clip(V, F, b[:3], b[3:]); new = scan.grow(W, G_, aim, b); ok(name, (new is None) if want is None else new is not None and [k for k in range(6) if new[k] != b[k]] == want, new)

print("\nAll good" if not bad else f"\n{bad} wrong"); sys.exit(bad > 0)
