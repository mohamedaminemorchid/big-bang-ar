"""Normal iPhone photos of any sculpture or object -> a check in plain English -> a 3D model -> lined up with the photos
-> a score -> wrong parts cut away, if that makes the score better. Needs a Mac with Apple Object Capture.
Run:  python engine/scan.py <folder>            all steps. What is already done is not done again
      python engine/scan.py <folder> --check    only check the photos
      add --anyway to go on when the photos are not good enough
The folder holds the photos and info.txt. Everything made goes into <folder>/3d/. The photos are never changed.
Nothing here knows what the object is: it only looks at the photos, where they were taken from, and points in space."""
import datetime, hashlib, io, json, math, os, queue, re, shutil, struct, subprocess, sys, threading, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps
import pillow_heif

ENGINE = Path(__file__).resolve().parent
sys.path.insert(0, str(ENGINE))
from shapes import pieces
pillow_heif.register_heif_opener()
KINDS = ("HEIF", "JPEG", "MPO", "PNG", "TIFF")
TYPES = ("sculpture", "object")

# What counts as good. The numbers are for any object; tools/test_scan.py checks them.
FEW, ENOUGH, GOOD = 8, 20, 40          # photos: cannot work, may work, works well
SMALL = 2000                           # px on the long side
BLURRY, SOFT = 1.38, 1.5               # see sharpness()
DARK, DIM, BURNT = 85, 125, .4         # the light of the brightest parts, 0 to 255, so a black backdrop is fine. And the share that is pure white
LOW, HIGH, SOME = 15, 45, 3            # camera looks down by less / more than this many degrees, in at least this many photos
HOLE = 60                              # degrees around the object without any photo
FREE_GB = 5
FROZEN = 180                           # seconds without a word and without work


class Problem(Exception):
    pass


# ---------- one photo ----------
def tilt_of(exif):
    """How many degrees the camera looked down. An iPhone writes the pull of gravity into every photo (Apple note, tag 8)."""
    m = exif.get(37500)
    try:
        if not m or m[:9] != b"Apple iOS":
            return None
        for k in range(struct.unpack(">H", m[14:16])[0]):
            tag, kind, n, at = struct.unpack(">HHII", m[16 + 12 * k:28 + 12 * k])
            if tag == 8 and kind == 10 and n == 3:
                v = [a / b for a, b in (struct.unpack(">ii", m[at + 8 * i:at + 8 * i + 8]) for i in range(3))]
                return math.degrees(math.asin(max(-1, min(1, -v[2] / math.sqrt(sum(x * x for x in v))))))
    except (struct.error, ZeroDivisionError):
        pass
    return None


def sharpness(g):
    """How much the best edges lose when the photo is blurred a little more. A sharp photo loses a lot, a blurry one has nothing to lose.
    It compares the photo with itself, so it does not matter what is in it. Each direction alone, because a shaken hand blurs only one."""
    a, worst = cv2.GaussianBlur(g, (0, 0), .8), 9.0
    b = cv2.GaussianBlur(a, (0, 0), 1.6)
    d = lambda x: (cv2.Sobel(x, cv2.CV_32F, 1, 0), cv2.Sobel(x, cv2.CV_32F, 0, 1))
    (ax, ay), (bx, by) = d(a), d(b); t = 80; h, w = (v // t * t for v in g.shape)
    for deg in (0, 45, 90, 135):
        c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
        cut = lambda x, y: np.partition(np.abs(c * x + s * y)[:h, :w].reshape(h // t, t, w // t, t).transpose(0, 2, 1, 3).reshape(-1, t * t), -128, 1)[:, -128:].mean(1)
        p, q = cut(ax, ay), cut(bx, by); k = np.argsort(-p)[:max(6, len(p) // 8)]
        worst = min(worst, float(np.percentile(p[k] / np.maximum(q[k], 1e-6), 75)))
    return worst


def look(path):
    """Everything one photo tells, or None if it is not a photo."""
    raw = path.read_bytes()
    try:
        im = Image.open(io.BytesIO(raw))
        if im.format not in KINDS:
            return None
        exif, size = dict(im.getexif().get_ifd(0x8769)), im.size
        im.draft("L", (1600, 1600))                        # a big JPG opens faster at half size
        im = ImageOps.exif_transpose(im).convert("L")
    except Exception:
        return None
    k = 1600 / max(im.size); g = np.asarray(im.resize((round(im.width * k), round(im.height * k)), Image.LANCZOS) if k != 1 else im, np.float32)
    mid = g[g.shape[0] // 8:-g.shape[0] // 8, g.shape[1] // 8:-g.shape[1] // 8]
    return {"name": path.name, "px": max(size), "sharp": round(sharpness(g), 2), "light": round(float(np.percentile(mid, 95))), "burnt": round(float((mid >= 253).mean()), 2),
            "tilt": tilt_of(exif), "mark": hashlib.sha256(raw).hexdigest()}


# ---------- the folder ----------
def read_folder(folder):
    if not folder.is_dir():
        raise Problem(f"there is no folder {folder}")
    if not (folder / "info.txt").exists():
        raise Problem("info.txt is missing. Copy it from artworks/_TEMPLATE_SCULPTURE.")
    import build                                           # the same reader as for the pages
    info = build.read_info(folder / "info.txt"); kind = info.get("type", "").lower()
    if kind not in TYPES:
        raise Problem("info.txt needs 'type: sculpture' or 'type: object'." + (" Paintings do not need this step: use engine/build.py." if kind in ("", "painting") else ""))
    try:
        info["height"] = build.number(info, "height_cm", 0)
    except build.Problem as e:
        raise Problem(str(e))
    # photos can show people and private rooms, and this project is public
    git = subprocess.run(["git", "-C", str(folder), "check-ignore", "-q", str(folder)], capture_output=True)
    if git.returncode == 1 and subprocess.run(["git", "-C", str(folder), "rev-parse"], capture_output=True).returncode == 0:
        raise Problem("this folder is in a project that is published. Put the photos in scans/, which stays on this Mac, or outside the project.")
    return info


def read_photos(folder):
    files = sorted((p for p in folder.iterdir() if p.is_file() and not p.name.startswith(".") and p.suffix.lower() not in (".txt", ".md", ".json")),
                   key=lambda p: [int(x) if x.isdigit() else x.lower() for x in re.split(r"(\d+)", p.name)])
    photos, other, twice = [], [], []
    files = [p for p in files if p.suffix.lower() not in (".mov", ".mp4", ".aae")]      # a Live Photo brings a small film with it
    with ThreadPoolExecutor(4) as pool:
        seen = list(pool.map(look, files))
    for p, r in zip(files, seen):
        if not r:
            other.append(p.name)
        elif any(r["mark"] == q["mark"] for q in photos):
            twice.append(p.name)
        else:
            photos.append(r)
    return photos, other, twice


# ---------- Object Capture ----------
def apple_chip():
    return subprocess.run(["sysctl", "-n", "hw.optional.arm64"], capture_output=True, text=True).stdout.strip() == "1"


def native():
    """Python can be an Intel program on an Apple chip. Object Capture must not run that way: it is much slower."""
    return ["/usr/bin/arch", "-arm64"] if apple_chip() else []


def tool(name="capture"):
    """Builds the small Swift program once, and again only when it changes."""
    if sys.platform != "darwin":
        raise Problem("this step needs a Mac. The pages can still be made anywhere with engine/build.py.")
    if not shutil.which("swiftc"):
        raise Problem("Xcode is missing. Install it from the App Store, open it once, and try again.")
    src = ENGINE / f"{name}.swift"; home = Path.home() / "Library/Caches/art-ar"
    chip = "arm64" if apple_chip() else "x86_64"
    exe = home / f"{name}-{chip}-{hashlib.sha256(src.read_bytes()).hexdigest()[:12]}"
    if not exe.exists():
        home.mkdir(parents=True, exist_ok=True)
        r = subprocess.run([*native(), "swiftc", "-O", "-target", f"{chip}-apple-macosx14.0", str(src), "-o", str(exe)], capture_output=True, text=True)
        if r.returncode:
            raise Problem("the Mac tool could not be built:\n" + r.stderr[-1500:])
    return exe


def worked(pid):
    """Seconds of work a program has done, or None if it is gone."""
    t = subprocess.run(["ps", "-o", "time=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return sum(float(x) * 60 ** k for k, x in enumerate(reversed(re.split(r"[:-]", t)))) if t else None


def capture(words, log, title):
    """Runs the tool, shows how far it is, and returns its lines as (word, rest)."""
    got, start, live, lines = [], time.time(), sys.stdout.isatty(), queue.Queue()
    p = subprocess.Popen([*native(), str(tool()), *map(str, words)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
    def read():
        for line in p.stdout:
            lines.put(line)
        lines.put(None)
    threading.Thread(target=read, daemon=True).start()
    done, since = 0.0, time.time()
    try:
        with open(log, "w") as f:
            while True:
                try:
                    line = lines.get(timeout=10)
                except queue.Empty:                        # silent: is it still working, or frozen?
                    now = worked(p.pid)
                    if now is not None and now > done + 1:
                        done, since = now, time.time()
                    elif time.time() - since > FROZEN:
                        raise Problem("Object Capture is frozen, so I stopped it. Restart the Mac and try again.")
                    continue
                if line is None:
                    break
                since = time.time(); f.write(line)
                if line.startswith("@"):
                    word, _, rest = line[1:].strip().partition(" "); got.append((word, rest))
                    if word == "progress" and live:
                        print(f"\r{title} {rest}%  ", end="", flush=True)
        p.wait()
    finally:
        if p.poll() is None:
            p.kill()
    if live:
        print("\r" + " " * (len(title) + 8) + "\r", end="")
    for word, rest in got:
        if word == "error" and rest.startswith("storage"):
            raise Problem(f"the disk is too full. Object Capture asks for {int(rest.split()[1]) / 1e9:.0f} GB.")
        if word == "error" and rest == "unsupported":
            raise Problem("this Mac cannot run Object Capture. It needs an Apple chip (M1 or newer), or a strong graphics card.")
    return got, p.returncode, time.time() - start


def turn(q):
    x, y, z, w = q
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)], [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def where(cameras):
    """From the camera positions alone: the point they all look at, and for each photo how far round it is and how much it looks down."""
    T = np.array([c["position"] for c in cameras]); D = np.array([-turn(c["rotation_xyzw"])[:, 2] for c in cameras])
    A = [np.eye(3) - np.outer(d, d) for d in D]
    aim = np.linalg.lstsq(sum(A), sum(a @ t for a, t in zip(A, T)), rcond=None)[0]
    v = T - aim
    return aim, [{"name": c["photo"], "round": math.degrees(math.atan2(x, z)) % 360, "down": math.degrees(math.asin(np.clip(-d[1], -1, 1)))} for c, (x, _, z), d in zip(cameras, v, D)]


# ---------- plain English ----------
def names(list_, most=6):
    n = [x["name"] if isinstance(x, dict) else x for x in list_]
    return ", ".join(n[:most]) + (f" and {len(n) - most} more" if len(n) > most else "")


def some(n, what="photo"):
    return f"{n} {what}" + ("" if n == 1 else "s")


def judge_pictures(photos, other, twice):
    """What the pictures alone tell. STOP: cannot work. FIX: the model will suffer. NOTE: good to know. GOOD."""
    out, n = [], len(photos)
    say = lambda level, text: out.append((level, text))
    if other:
        say("NOTE", f"{names(other)}: not a photo I can open, so I left it out.")
    if twice:
        say("NOTE", f"{names(twice)}: the same photo twice, so I left the copy out.")
    if n < FEW:
        say("STOP", f"Too few photos: {n}. The computer needs to see each side from many places. Take {GOOD} to {GOOD + 20}, and walk around the object slowly.")
    elif n < ENOUGH:
        say("FIX", f"Few photos: {n}. It can work, but {GOOD} to {GOOD + 20} give a better shape.")
    elif n < GOOD:
        say("NOTE", f"{n} photos. That can work. {GOOD} to {GOOD + 20} is better.")
    else:
        say("GOOD", f"{n} photos.")
    if not n:
        return out
    small = [p for p in photos if p["px"] < SMALL]
    if small:
        say("STOP" if len(small) > n / 2 and max(p["px"] for p in small) < 1000 else "FIX", f"Too small: {names(small)}. Send the original photos, not from WhatsApp and not screenshots.")
    dark, dim, bright = [p for p in photos if p["light"] < DARK], [p for p in photos if DARK <= p["light"] < DIM], [p for p in photos if p["burnt"] > BURNT]
    if dark:
        say("STOP" if len(dark) > n / 2 else "FIX", f"Too dark: {names(dark)}. Turn on more lamps, or go near a window. Do not use the flash.")
    if dim:
        say("NOTE", f"A little dark: {names(dim)}. More light shows more detail.")
    if bright:
        say("FIX", f"Too bright: {names(bright)}. Tap on the object before the photo, and slide down to make it darker.")
    if not dark and not dim and not bright:
        say("GOOD", "The light is fine.")
    blurry, soft = [p for p in photos if p["sharp"] < BLURRY], [p for p in photos if BLURRY <= p["sharp"] < SOFT]
    if blurry:
        say("STOP" if len(blurry) > n / 2 else "FIX", f"Blurry: {names(blurry)}. Take them again. Stop walking, hold the phone with two hands, then press.")
    if soft:
        say("NOTE", f"A little soft: {names(soft)}.")
    if not blurry and not soft:
        say("GOOD", "All photos are sharp.")
    return out


def judge_places(photos, cameras):
    """What the places tell: high, low and all the way round. Without camera positions, only the tilt that the phone wrote."""
    out = []; say = lambda level, text: out.append((level, text))
    down = {p["name"]: p["tilt"] for p in photos if p["tilt"] is not None}
    spots = where(cameras)[1] if len(cameras) >= 3 else []
    if cameras:
        lost = [p for p in photos if p["name"] not in {c["photo"] for c in cameras}]
        if len(lost) >= len(photos) / 2:
            say("STOP", f"Only {len(photos) - len(lost)} of {len(photos)} photos fit together. Put the object on a newspaper or a cloth with a busy pattern, do not move it, and take small steps between photos.")
        elif lost:
            say("FIX", f"{names(lost)}: did not fit with the others, so the model does not use {'it' if len(lost) == 1 else 'them'}. Take smaller steps between photos.")
        else:
            say("GOOD", "All photos fit together.")
    for s in spots:
        down.setdefault(s["name"], s["down"])
    if down:
        low, high = [k for k, v in down.items() if v <= LOW], [k for k, v in down.items() if v >= HIGH]
        if len(low) < SOME:
            say("FIX", (f"No low angles. The lowest photo looks down by {max(0, min(down.values())):.0f}°." if not low else f"Only {some(len(low), 'low photo')}.")
                + " Walk around once more with the phone at the height of the object, so it sees under the parts that stick out.")
        if len(high) < SOME:
            say("NOTE" if high else "FIX", ("No photos from above." if not high else f"Only {some(len(high))} from above.") + " Walk around once more with the phone high, looking down.")
        if len(low) >= SOME and len(high) >= SOME:
            say("GOOD", "There are low and high angles.")
    else:
        say("NOTE", "I could not tell if there are low angles.")
    if len(spots) >= 3:
        r = sorted(spots, key=lambda s: s["round"]); holes = []
        for a, b in zip(r, r[1:] + r[:1]):
            gap = (b["round"] - a["round"]) % 360
            if gap > HOLE:
                holes.append((gap, a["name"], b["name"]))
        for gap, a, b in sorted(holes, reverse=True):
            say("FIX", f"One side is missing: a {'very big' if gap > 120 else 'big'} gap ({gap:.0f}° of the circle) between {a} and {b}. Take {math.ceil(gap / 15) - 1} photos there.")
        if not holes:
            say("GOOD", "The photos go all the way round.")
    return out


SIGN = {"STOP": "✗ STOP ", "FIX": "! FIX  ", "NOTE": "· NOTE ", "GOOD": "✓ GOOD "}


def show(lines):
    for level in ("STOP", "FIX", "NOTE", "GOOD"):
        for l, text in lines:
            if l == level:
                print(SIGN[l] + text)


# ---------- the object in the rough model ----------
def read_usdz(path):
    from pxr import Usd, UsdGeom
    V, F, n = [], [], 0
    stage = Usd.Stage.Open(str(path))
    for prim in stage.Traverse():
        if prim.IsA(UsdGeom.Mesh):
            mesh = UsdGeom.Mesh(prim); m = np.array(UsdGeom.Xformable(prim).ComputeLocalToWorldTransform(0))
            v = np.array(mesh.GetPointsAttr().Get(), float); f = np.array(mesh.GetFaceVertexIndicesAttr().Get()).reshape(-1, 3)
            V.append((np.c_[v, np.ones(len(v))] @ m)[:, :3]); F.append(f + n); n += len(v)
    if not V:
        raise Problem("Object Capture made an empty model.")
    return np.vstack(V), np.vstack(F)


def standing(V, F, aim):
    """The ground, and the parts that stand on it, the main one first. None if there is no clear ground."""
    n = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]]); area = np.linalg.norm(n, axis=1) / 2; n /= np.maximum(2 * area, 1e-15)[:, None]
    c, size = V[F].mean(1), float(np.linalg.norm(np.ptp(V, axis=0))); near = size * .006
    flat = np.flatnonzero(n[:, 1] > .93)
    if len(flat) < 50:
        return None
    rng, found = np.random.default_rng(0), []
    for i in rng.choice(flat, 400, p=area[flat] / area[flat].sum()):         # try the plane of many small triangles, keep the ones with much surface
        on = flat[(np.abs((c[flat] - c[i]) @ n[i]) < near) & (n[flat] @ n[i] > .97)]
        found.append((area[on].sum(), i, on))
    big, _, on = max(found, key=lambda f: f[0]); level = lambda t: np.average(c[t, 1], weights=area[t])
    if big < .08 * area.sum():
        return None
    lower = [f for f in found if f[0] > .35 * big and level(f[2]) < level(on) - 4 * near]
    if lower:                                                                 # the biggest one was a flat top, and there is ground under it
        on = max(lower, key=lambda f: f[0])[2]
    for _ in range(4):                                                        # settle on the exact plane
        o = np.average(c[on], axis=0, weights=area[on]); up = np.linalg.svd((c[on] - o) * np.sqrt(area[on])[:, None], full_matrices=False)[2][2]; up *= np.sign(up[1])
        on = flat[(np.abs((c[flat] - o) @ up) < near) & (n[flat] @ up > .97)]
        if len(on) < 50:
            return None
    high = (V - o) @ up; above = F[(high[F] > 2 * near).all(1)]
    if len(above) < 50:
        return None
    label = pieces(above, len(V)); mark = label[above[:, 0]]; a = np.linalg.norm(np.cross(V[above[:, 1]] - V[above[:, 0]], V[above[:, 2]] - V[above[:, 0]]), axis=1) / 2
    parts = []
    for k in np.unique(mark):
        p = V[np.unique(above[mark == k])]; far = np.linalg.norm((p - aim)[:, [0, 2]], axis=1).min() / size; big = a[mark == k].sum()
        parts.append((big * math.exp(-(far / .12) ** 2), big, p))
    return o, up, sorted(parts, key=lambda p: -p[0])


def find_object(V, F, aim):
    """The box around what stands on the ground where the photos look. None if there is no clear ground: then the whole scene is made."""
    found = standing(V, F, aim)
    if not found:
        return None
    o, up, parts = found; main = parts[0][1]; low, top = parts[0][2].min(0), parts[0][2].max(0); lo, hi = low.copy(), top.copy(); wide = top - low; side = [0, 2]
    for _, big, p in parts[1:]:                                               # a part that came loose still belongs to it: over it or close by, and not bigger
        l, h = p.min(0), p.max(0); mid = (l + h) / 2
        if big > .004 * main and (h - l <= .8 * wide).all() and (mid[side] > low[side] - .05 * wide[side]).all() and (mid[side] < top[side] + .05 * wide[side]).all() and l[1] < top[1] + .25 * wide[1]:
            lo, hi = np.minimum(lo, l), np.maximum(hi, h)
    pad = .06 * float(np.linalg.norm(hi - lo)); lo, hi = lo - pad, hi + pad
    ground = min(float(o[1] - (up[0] * (x - o[0]) + up[2] * (z - o[2])) / up[1]) for x in (lo[0], hi[0]) for z in (lo[2], hi[2]))
    lo[1] = ground - pad * .8                                                  # a little of the ground stays, to see where the object ends
    return [round(float(v), 5) for v in (*lo, *hi)]


def grow(V, F, aim, box):
    """If the object touches a wall of the box, a piece of it is cut off. Then the box gets bigger there. Returns the new box, or None if all is well."""
    found = standing(V, F, aim)
    if not found:
        return None
    o, up, parts = found; p = parts[0][2]; b = np.array(box); size = b[3:] - b[:3]; tall = max(float(((p - o) @ up).max()), 1e-9); p = p[(p - o) @ up > .05 * tall]; new = b.copy()
    for k, way in ((0, -1), (2, -1), (3, 1), (4, 1), (5, 1)):                 # not the bottom: the ground is there
        if (np.abs(p[:, k % 3] - b[k]) < .008 * size.max()).sum() >= 3:
            new[k] += way * .35 * size.max()
    return [round(float(v), 5) for v in new] if (new != b).any() else None


# ---------- the command ----------
def stage(folder, photos, room):
    """Clean, upright JPG copies with the notes of the phone. Some HEIC photos (with a see-through layer, or with the wrong name) make Object Capture freeze."""
    shutil.rmtree(room, ignore_errors=True); room.mkdir(parents=True); used = set()
    for p in photos:
        stem = re.sub(r"[^\w.-]+", "_", Path(p["name"]).stem); name, k = stem, 1
        while name.lower() in used:
            k += 1; name = f"{stem}_{k}"
        used.add(name.lower()); p["staged"] = name + ".jpg"
    def copy(p):
        im = ImageOps.exif_transpose(Image.open(folder / p["name"])); exif = im.getexif(); exif[274] = 1; icc = im.info.get("icc_profile")
        im.convert("RGB").save(room / p["staged"], quality=97, subsampling=0, exif=exif.tobytes(), **({"icc_profile": icc} if icc else {}))
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(copy, photos))


def find_cameras(photos, room, work):
    """Where each photo was taken, and the box around everything. First with the whole scene, and if many photos do not fit, with the object alone (for a turning table)."""
    best, cut, all_ = [], 0, None
    for mask in (0, 1):
        f = work / "cameras.json"; f.unlink(missing_ok=True)
        lines, _, _ = capture(["look", room, work, mask], work / f"look-{mask}.log", "Finding where each photo was taken")
        got = json.loads(f.read_text()) if f.exists() else []
        if len(got) > len(best):
            best, cut, all_ = got, mask, next(([float(v) for v in r.split()] for w, r in lines if w == "box"), None)
        if len(best) >= .8 * len(photos):
            break
    real = {p["staged"]: p["name"] for p in photos}
    for c in best:
        c["file"], c["photo"] = c["photo"], real.get(c["photo"], c["photo"])
    return best, cut, all_


def make_model(room, work, cut, aim, all_):
    """Rough model -> where the object is -> full quality only there. Returns the file and what was done."""
    out = work / "model.usdz"
    def run(quality, box=(), title=""):
        out.unlink(missing_ok=True)
        got, code, _ = capture(["make", room, work, cut, quality, *box], work / f"{quality}.log", title)
        return out.exists() and any(w == "model" for w, _ in got), got
    box = None
    # Without a box, Object Capture moves the model to the middle, and then its places mean nothing. So it always gets one.
    if all_ and run("preview", all_, "Rough model")[0]:
        box = find_object(*read_usdz(out), aim)
        for _ in range(3):                                 # is the whole object in it?
            if not box or not run("preview", box, "Rough model")[0]:
                break
            more = grow(*read_usdz(out), aim, box)
            if not more:
                break
            box = more
    for quality in ("full", "medium"):
        ok, got = run(quality, box or all_ or (), "Best quality model")
        if ok and box and (more := grow(*read_usdz(out), aim, box)):
            box = more; ok, got = run(quality, box, "Best quality model, bigger box")
        if ok:
            return out, {"quality": quality, "box": box, "cut_off": bool(box and grow(*read_usdz(out), aim, box)), "photos_made_smaller": any(w == "smaller" for w, _ in got)}
    raise Problem("Object Capture could not make a model. " + next((r for w, r in got if w in ("failed", "error")), "") + f" The details are in {work / 'medium.log'}")


def line_up(home, mark, big):
    """Step 3: the lens of each photo and the small move of the model, in match.json. The original stays as it is."""
    import match
    to, code = home / "match.json", hashlib.sha256((ENGINE / "match.py").read_bytes()).hexdigest()[:12]
    if to.exists() and (old := json.loads(to.read_text())).get("mark") == mark and old.get("code") == code:
        return old, False
    print("Lining the model up with the photos ...", flush=True)
    model_, list_ = match.read_model(home / "original.usdz"), json.loads((home / "original-cameras.json").read_text())
    try:
        cams, move, apart = match.match(model_, list_, home / "photos", lambda t: print("· " + t[:1].upper() + t[1:] + "."))
    except match.Problem as e:
        raise Problem(str(e))
    px = [a[0] for a in apart.values()]; typical = float(np.median(px)); bad = [cams[i]["photo"] for i, a in apart.items() if a[0] > max(3.0, 4 * typical)]
    size = [px_ * far / (cams[i]["f"] * match.LONG / max(cams[i]["w"], cams[i]["h"])) for i, (px_, _, far) in apart.items()]
    new = {"mark": mark, "code": code, "apart_px": round(typical, 2), "apart_of_object": round(float(np.median(size)) / big, 5) if big else None, "compared": len(px), "do_not_fit": bad,
           "move": {"turn": move[0].tolist(), "go": move[1].tolist(), "middle": move[2].tolist()},
           "cameras": [{"photo": c["photo"], "file": c["file"], "w": c["w"], "h": c["h"], **{k: round(float(c[k]), 6) for k in ("f", "cx", "cy", "k1")}, "R": c["R"].tolist(), "t": c["t"].tolist()} for c in cams]}
    to.write_text(json.dumps(new, indent=1) + "\n")
    return new, True


def tell_match(m, new):
    n = m["apart_px"]; part = f", or {m['apart_of_object']:.2%} of its size" if m["apart_of_object"] else ""
    print(f"{'✓' if n < 2 else '!'} The model and the photos " + ("line up" if n < 2 else "do not line up well") + f": {n:.1f} pixels apart in {some(m['compared'])}{part}." + ("" if new else " (done before)"))
    if m["do_not_fit"]:
        print(f"· {names(m['do_not_fit'])}: does not match the model, so I will not trust it later.")


def judge(home, mark, aim):
    """Steps 4 and 5: the score, and the cut if it helps. Writes score.json, compare.jpg and, if the cut is better, cut.glb. The original stays as it is."""
    import match, score, sculpture
    note, better, code = home / "score.json", home / "cut.glb", hashlib.sha256(b"".join((ENGINE / f).read_bytes() for f in ("score.py", "match.py", "outline.swift"))).hexdigest()[:12]
    if note.exists() and (old := json.loads(note.read_text())).get("mark") == mark and old.get("code") == code and better.exists() == old["kept"]:
        return old, False
    print("Comparing the model with the photos ...", flush=True); lines = home / "outlines"; shutil.rmtree(lines, ignore_errors=True); lines.mkdir()
    done = subprocess.run([*native(), str(tool("outline")), str(home / "photos"), str(lines)], capture_output=True, text=True, timeout=600)
    if "@done" not in done.stdout:
        raise Problem("the Mac could not find the outlines in the photos.\n" + (done.stdout + done.stderr)[-500:])
    m = json.loads((home / "match.json").read_text()); V, F, U, tex = match.read_model(home / "original.usdz"); V = match.place(V, tuple(np.array(m["move"][k]) for k in ("turn", "go", "middle")))
    cams = [{**c, "R": np.array(c["R"]), "t": np.array(c["t"])} for c in m["cameras"] if c["photo"] not in m["do_not_fit"]]; ground = standing(V, F, aim)
    try:
        made = score.work(V, F, U, tex, cams, lines, home / "photos", ((V - ground[0]) @ ground[1], float(np.linalg.norm(np.ptp(V, axis=0))) * .006) if ground else None)
    except score.Problem as e:
        raise Problem(str(e))
    better.unlink(missing_ok=True); kept = made["cut"] is not None
    if kept:
        P, T, uv, pic = made["cut"]; n = np.cross(P[T[:, 1]] - P[T[:, 0]], P[T[:, 2]] - P[T[:, 0]]); N = np.zeros_like(P)
        for k in range(3):
            np.add.at(N, T[:, k], n)
        N /= np.maximum(np.linalg.norm(N, axis=1), 1e-15)[:, None]; uv = np.stack([uv[..., 0], 1 - uv[..., 1]], 2).reshape(-1, 2)
        _, one, key = np.unique(np.c_[T.reshape(-1), np.round(uv * 1e6)], axis=0, return_index=True, return_inverse=True); key = key.reshape(-1, 3)
        sculpture.write_glb(better, P[T.reshape(-1)[one]], N[T.reshape(-1)[one]], uv[one], key, cv2.imencode(".jpg", pic[:, :, ::-1], [cv2.IMWRITE_JPEG_QUALITY, 92])[1].tobytes(), .45, 0.0)
    cv2.imwrite(str(home / "compare.jpg"), made["picture"][:, :, ::-1], [cv2.IMWRITE_JPEG_QUALITY, 88])
    new = {"mark": mark, "code": code, "kept": kept, **made["numbers"]}; note.write_text(json.dumps(new, indent=1) + "\n")
    return new, True


def tell_score(s, new, home):
    a, b = s["before"], s["after"]; line = lambda x: f"{x[0]:.0f} out of 100. {x[1]:.0f}% too much, {x[2]:.0f}% missing"
    print(f"{'✓' if a[0] >= 95 else '!'} Score of the original: {line(a)}." + ("" if new else " (done before)"))
    if s["kept"]:
        print(f"✓ Score after the cut: {line(b)}. Each photo was judged on a cut made without it: {s['honest'][0]:.0f}.\n  {home / 'cut.glb'}")
    else:
        print("· Cutting did not make the score better, so I threw the cut away. The original is the best model from these photos.")
    if (b if s["kept"] else a)[2] > 4:
        print("· Cutting cannot bring back what is missing. For that, take more photos of the sides with a gap, and low photos.")
    if s["no_outline"]:
        print(f"· {names(s['no_outline'])}: no clear outline, so I left {'it' if len(s['no_outline']) == 1 else 'them'} out.")
    print(f"  Side by side with the photos: {home / 'compare.jpg'}")


def main(argv):
    words = [a for a in argv if not a.startswith("--")]
    if len(words) != 1:
        print(__doc__); return 1
    folder = Path(words[0]).expanduser().resolve(); info = read_folder(folder); began = time.time()
    home = folder / "3d"; work, room, keep, note = home / "work", home / "photos", home / "original.usdz", home / "original.json"
    print(f"Checking the photos in {folder.name} ...", flush=True)
    photos, other, twice = read_photos(folder); lines, cameras, cut, all_ = judge_pictures(photos, other, twice), [], 0, None
    if not info["height"]:
        lines.append(("NOTE", "'height_cm' is empty in info.txt. The shape does not need it, but the real size in AR does. Measure it from the ground to the highest point."))
    mark = hashlib.sha256("".join(sorted(p["mark"] for p in photos)).encode() + (ENGINE / "capture.swift").read_bytes()).hexdigest()[:16]
    facts = json.loads(note.read_text()) if keep.exists() and note.exists() else {}
    ready = facts.get("mark") == mark and (home / "original-cameras.json").exists()
    if len(photos) >= 3 and (ready or not any(l == "STOP" for l, _ in lines)):
        if ready:
            cameras = json.loads((home / "original-cameras.json").read_text())
            if not all((room / c["file"]).exists() for c in cameras):
                stage(folder, photos, room)
        else:
            if shutil.disk_usage(folder).free < FREE_GB * 1e9:
                raise Problem(f"the disk is almost full. Free at least {FREE_GB} GB first.")
            work.mkdir(parents=True, exist_ok=True); stage(folder, photos, room); cameras, cut, all_ = find_cameras(photos, room, work)
        if not cameras:
            lines.append(("STOP", "The photos do not fit together at all. Put the object on a newspaper or a cloth with a busy pattern, do not move it, and take small steps between photos."))
    lines += judge_places(photos, cameras)
    print(); show(lines); stopped, fixes = any(l == "STOP" for l, _ in lines), sum(l == "FIX" for l, _ in lines)
    print("\n" + ("These photos are not good enough yet." if stopped else f"The photos can be used, but {some(fixes, 'thing')} would make the model better." if fixes else "Good photos."))
    if "--check" in argv or not cameras or (stopped and not ready and "--anyway" not in argv):
        if stopped and "--check" not in argv:
            print("No model was made." + (" To try with these photos all the same, add --anyway" if cameras else ""))
        shutil.rmtree(work, ignore_errors=True)
        return 2 if stopped else 0

    if ready:
        print(f"\n✓ The model from these photos is already there: {keep}")
    else:
        print("\nMaking the model. This takes some minutes.", flush=True)
        made, facts = make_model(room, work, cut, where(cameras)[0], all_); V, F = read_usdz(made)
        if keep.exists():                                  # made from other photos: it is never deleted
            old = datetime.datetime.fromtimestamp(keep.stat().st_mtime).strftime("%Y-%m-%d-%H%M%S")
            for f in (keep, note, home / "original-cameras.json", home / "match.json"):
                if f.exists():
                    f.rename(f.with_name(f"{f.stem}-{old}{f.suffix}"))
        os.replace(made, keep); keep.chmod(0o444)
        (home / "original-cameras.json").write_text(json.dumps(cameras, indent=1) + "\n")      # the places that belong to this model
        note.write_text(json.dumps({"mark": mark, "photos": len(photos), "photos_used": len(cameras), "triangles": len(F), **facts}, indent=1) + "\n")
        print(f"✓ Model ready in {(time.time() - began) / 60:.0f} minutes: {len(F):,} triangles, {facts['quality']} quality, " + ("only the object and a little ground." if facts["box"] else "the whole scene, because I found no clear ground.")
              + ("\n· The Mac used smaller copies of the photos, because its memory is small." if facts["photos_made_smaller"] else "") + f"\n  {keep}\n  This original is locked and will not be changed. Double-click it to look at it.", flush=True)
    if facts.get("cut_off"):
        print("! A piece of the object may be cut off at the side. Look at the model before you use it.")
    shutil.rmtree(work, ignore_errors=True)
    box = facts.get("box"); tell_match(*line_up(home, mark, float(np.linalg.norm(np.subtract(box[3:], box[:3]))) if box else 0)); tell_score(*judge(home, mark, where(cameras)[0]), home)
    return 0

if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Problem as e:
        print(f"✗ {str(e)[:1].upper() + str(e)[1:]}"); sys.exit(1)
    except KeyboardInterrupt:
        print("\nStopped."); sys.exit(1)
