"""The engine. Reads artworks/<name>/ (photos + info.txt) and writes works/<name>/ (page, 3D files, QR code).
Run:  python engine/build.py          only artworks that changed
      python engine/build.py --all    everything"""
import hashlib, html, json, os, re, shutil, sys
from pathlib import Path
from urllib.parse import quote, urlparse, parse_qs

import qrcode
sys.path.insert(0, str(Path(__file__).parent))
import model

ENGINE = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("ART_ROOT", ENGINE.parent)).resolve()
PHOTO = (".jpg", ".jpeg", ".png", ".heic", ".heif", ".webp")
LIGHTS = ("left", "right", "top", "bottom")
VIDEO_MB = 60


class Problem(Exception):
    pass


def read_info(path):
    out = {}
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        if line.strip() and not line.lstrip().startswith("#") and ":" in line:
            k, v = line.split(":", 1)
            out[re.sub(r"[\s-]+", "_", k.strip().lower())] = v.strip()
    return out


def number(info, key, default=None):
    raw = re.sub(r"(?i)\s*cm$", "", info.get(key, "")).replace(",", ".")
    if not raw:
        if default is not None:
            return default
        raise Problem(f"'{key}' is missing in info.txt. The size on the wall depends on it.")
    try:
        v = float(raw)
    except ValueError:
        raise Problem(f"'{key}' must be a number in cm, but it says '{info[key]}'.")
    if not .5 <= v <= 1000:
        raise Problem(f"'{key}' is {v:g} cm, which does not look right.")
    return v


def find(folder, stem, kinds):
    hits = sorted(p for p in folder.iterdir() if p.stem.lower() == stem and p.suffix.lower() in kinds)
    return hits[0] if hits else None


def check(folder):
    """Returns (info, front photo, side photos, video) or raises Problem with a plain explanation."""
    notes, f = [], folder / "info.txt"
    if not f.exists():
        raise Problem("info.txt is missing.")
    raw = read_info(f)
    info = {k: raw.get(k, "") for k in ("title", "artist", "year", "technique", "series", "where", "video", "description")}
    if not info["title"] or not info["artist"]:
        raise Problem("'title' and 'artist' are needed in info.txt.")
    info["shape"] = {"": "rectangle", "square": "rectangle", "circle": "round"}.get(raw.get("shape", "").lower(), raw.get("shape", "").lower())
    if info["shape"] not in ("rectangle", "round"):
        raise Problem("'shape' must be rectangle or round.")
    info["frame"] = raw.get("frame", "").lower() or "none"
    if info["frame"] not in ("none", "own", *model.FRAMES):
        raise Problem("'frame' must be one of: none, own, " + ", ".join(model.FRAMES) + ".")
    if info["shape"] == "round" and raw.get("diameter_cm"):
        info["width_cm"] = info["height_cm"] = number(raw, "diameter_cm")
    else:
        info["width_cm"], info["height_cm"] = number(raw, "width_cm"), number(raw, "height_cm")
    info["depth_cm"] = number(raw, "depth_cm", 4.0)
    info["frame_cm"] = []
    if info["frame"] == "own":
        if info["shape"] != "rectangle":
            raise Problem("'frame: own' works only with rectangle paintings.")
        part = [number({"frame_width_cm": x.strip()}, "frame_width_cm") for x in re.split(r"[;\s]+", raw.get("frame_width_cm", "").strip()) if x.strip(" ,")]
        if len(part) not in (1, 4):
            raise Problem("'frame: own' needs 'frame_width_cm': one number, or four for left, top, right and bottom, like 5.6 5.4 5.6 6")
        info["frame_cm"] = part * 4 if len(part) == 1 else part
        if info["frame_cm"][0] + info["frame_cm"][2] > .9 * info["width_cm"] or info["frame_cm"][1] + info["frame_cm"][3] > .9 * info["height_cm"]:
            raise Problem("'frame_width_cm' is too large for this painting.")
    info["demo"] = raw.get("demo", "yes").lower() not in ("no", "false")
    info["paint_burst"] = raw.get("paint_burst", "yes").lower() not in ("no", "false")

    p = find(folder, "front", PHOTO)
    if not p:
        raise Problem("the main photo is missing. Name it front.jpg.")
    front = model.load(p)
    h, w = front.shape[:2]
    if max(w, h) < 900:
        raise Problem(f"the photo is too small ({w} x {h} px). Use at least 2000 px on the long side.")
    if max(w, h) < 2000:
        notes.append(f"the photo is {w} x {h} px. 2000 px or more looks sharper up close.")
    off = abs((w / h) / (info["width_cm"] / info["height_cm"]) - 1)
    if off > .12:
        raise Problem(f"the photo shape ({w} x {h} px) does not match {info['width_cm']:g} x {info['height_cm']:g} cm. "
                      "Crop the photo to the edges of the painting, or check that width and height are not swapped.")
    if off > .02:
        notes.append(f"the photo shape is {off:.0%} off the size in info.txt, so the picture is stretched a little. Check the crop.")
    sides = {n: find(folder, f"light-{n}", PHOTO) for n in LIGHTS}
    have = [n for n in LIGHTS if sides[n]]
    if have and len(have) < 4:
        notes.append("real relief needs all 4 photos. Missing: " + ", ".join(f"light-{n}" for n in LIGHTS if not sides[n]) + ".")
    sides = {n: model.load(sides[n]) for n in have} if len(have) == 4 else {}
    video = find(folder, "video", (".mp4",))
    if video and video.stat().st_size > VIDEO_MB * 1e6:
        raise Problem(f"video.mp4 is over {VIDEO_MB} MB. Make it shorter, or put a YouTube link in info.txt.")
    if info["video"] and not info["video"].startswith("https://"):
        raise Problem("'video' must be a link that starts with https://")
    return info, front, sides, video, notes


def player(info, video):
    """What the video button opens: ('file' | 'embed' | 'link', address)."""
    if video:
        return "file", "video.mp4"
    u = urlparse(info["video"])
    host = (u.hostname or "").removeprefix("www.").removeprefix("m.")
    vid = u.path.strip("/") if host == "youtu.be" else parse_qs(u.query).get("v", [""])[0] or (u.path.split("/")[2] if u.path.startswith("/shorts/") else "")
    if host in ("youtu.be", "youtube.com") and re.fullmatch(r"[\w-]{6,20}", vid):
        return "embed", f"https://www.youtube-nocookie.com/embed/{vid}?autoplay=1&playsinline=1&rel=0"
    if host == "vimeo.com" and u.path.strip("/").isdigit():
        return "embed", f"https://player.vimeo.com/video/{u.path.strip('/')}?autoplay=1"
    return ("link", info["video"]) if info["video"] else ("", "")


def fill(template, values):
    text = (ENGINE / template).read_text(encoding="utf-8")
    def block(m):                                       # {{#key}} ... {{/key}} is kept only if key has a value
        return m.group(2) if values.get(m.group(1)) else ""
    text = re.sub(r"\{\{#(\w+)\}\}(.*?)\{\{/\1\}\}", block, text, flags=re.S)
    return re.sub(r"\{\{(\w+)\}\}", lambda m: html.escape(str(values[m.group(1)]), quote=True), text)


def size_text(i):
    return f"Ø {i['width_cm']:g} cm" if i["shape"] == "round" and i["width_cm"] == i["height_cm"] else f"{i['width_cm']:g} × {i['height_cm']:g} cm"


def write_page(slug, info, video, cfg, out):
    kind, address = player(info, video)
    hello = f'Hello, I\'m interested in "{info["title"]}"' + (f' ({info["year"]})' if info["year"] else "") + f' by {info["artist"]}.'
    v = {**cfg, **info, "size": size_text(info), "framed": info["frame"] not in ("none", "own"), "own_frame": info["frame"] == "own", "whatsapp_text": quote(hello),
         "phone_link": re.sub(r"[^\d+]", "", cfg.get("phone", "")), "video_kind": kind, "video_src": address,
         "video_slot": info["demo"] and not kind and info["paint_burst"], "burst": "yes" if info["paint_burst"] else "",
         "byline": info["artist"] + (f" · {info['year']}" if info["year"] else "")}
    (out / "index.html").write_text(fill("page.html", v), encoding="utf-8")


def write_qr(slug, info, cfg, out):
    q = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_Q, box_size=24, border=4)
    q.add_data(f"{cfg['site'].rstrip('/')}/works/{slug}/")
    for old in out.glob("qr*.png"):
        old.unlink()
    q.make_image().save(out / ("qr-test.png" if info["demo"] else "qr.png"))


def write_home(done, cfg):
    cards = "".join(f'<a class="card" href="works/{s}/"><img src="works/{s}/poster.jpg" alt="" loading="lazy"><b>{html.escape(i["title"])}</b>'
                    f'<span>{html.escape(size_text(i))}</span></a>\n' for s, i in done)
    page = fill("home.html", {**cfg, "only": done[0][0] if len(done) == 1 else "", "many": len(done) > 1, "demo": any(i["demo"] for _, i in done)})
    (ROOT / "index.html").write_text(page.replace("<!--CARDS-->", cards), encoding="utf-8")


def main():
    cfg = read_info(ENGINE / "settings.txt")
    works = ROOT / "works"; works.mkdir(exist_ok=True)
    folders = sorted(p for p in (ROOT / "artworks").iterdir() if p.is_dir() and not p.name.startswith(("_", ".")))
    done, failed, report = [], 0, []
    def say(level, slug, text):
        report.append(f"- {level} **{slug}**: {text}")
        print(f"{level:8}{slug}: {text}")
        if os.environ.get("GITHUB_ACTIONS") and level != "OK":
            print(f"::{'error' if level == 'PROBLEM' else 'warning'} title={slug}::{text}")
    for folder in folders:
        slug = folder.name
        try:
            if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", slug):
                raise Problem("the folder name becomes the web address. Use only small letters, numbers and -")
            info, front, sides, video, notes = check(folder)
            out = works / slug; out.mkdir(exist_ok=True)
            h = hashlib.sha256((ENGINE / "model.py").read_bytes())
            h.update(json.dumps([info[k] for k in ("width_cm", "height_cm", "depth_cm", "shape", "frame", "frame_cm")]).encode())
            for p in sorted(folder.iterdir()):
                if p.suffix.lower() in PHOTO:
                    h.update(p.name.encode() + p.read_bytes())
            stamp, mark = out / "build.json", h.hexdigest()[:16]
            old = json.loads(stamp.read_text()) if stamp.exists() else {}
            if "--all" in sys.argv or old.get("mark") != mark or not all((out / n).exists() for n in ("model.glb", "model.usdz", "poster.jpg")):
                old = {"mark": mark, "relief": model.make(front, sides, info, out)}
                stamp.write_text(json.dumps(old, indent=1) + "\n")
            (out / "video.mp4").unlink(missing_ok=True)
            if video:
                shutil.copyfile(video, out / "video.mp4")
            write_page(slug, info, video, cfg, out); write_qr(slug, info, cfg, out)
            done.append((slug, info))
            for n in notes:
                say("CHECK", slug, n)
            mb = lambda n: f"{(out / n).stat().st_size / 1e6:.1f} MB"
            say("OK", slug, f"{size_text(info)}, {old['relief']}. Android {mb('model.glb')}, iPhone {mb('model.usdz')}.")
        except Problem as e:
            failed += 1
            say("PROBLEM", slug, str(e))
    names = {p.name for p in folders}
    for p in works.iterdir():
        if p.is_dir() and p.name not in names:
            shutil.rmtree(p)
    if done:
        write_home(done, cfg)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        Path(os.environ["GITHUB_STEP_SUMMARY"]).write_text("## Artworks\n" + "\n".join(report) + "\n", encoding="utf-8")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
