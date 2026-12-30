"""The engine. Reads artworks/<name>/ (photos or a 3D scan, + info.txt) and writes works/<name>/ (page, 3D files, QR code).
Run:  python engine/build.py          only artworks that changed
      python engine/build.py --all    everything"""
import base64, hashlib, html, io, json, math, os, re, shutil, sys
from pathlib import Path
from urllib.parse import quote, urlparse, parse_qs

import qrcode
from PIL import Image
sys.path.insert(0, str(Path(__file__).parent))
import model, sculpture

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
    spot = [float(x) for x in re.findall(r"\d*\.?\d+", raw.get("burst_center", ""))]       # where the shot hit: from the left and from the top, 0 to 1
    if spot and (len(spot) != 2 or max(spot) > 1):
        raise Problem("'burst_center' must be two numbers from 0 to 1, from the left and from the top, like 0.487 0.436")
    if spot and (info["shape"] != "rectangle" or info["width_cm"] != info["height_cm"]):
        notes.append("the shot works only with square paintings, so the page shows the normal photo.")
    elif spot and info["paint_burst"]:
        info["burst_center"] = f"{spot[0]:g} {spot[1]:g}"
    info["touch_light"] = raw.get("touch_light", "no").lower() in ("yes", "true")
    info["looks"] = []                                  # look_1: name | from the left, from the top, in percent | text | the name and the text in Italian
    for k in sorted(k for k in raw if re.fullmatch(r"look_\d+", k)):
        part = [x.strip() for x in raw[k].split("|")]; spot = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", part[1])] if len(part) > 1 else []
        if len(part) not in (3, 5) or len(spot) not in (2, 3) or max(spot) > 100 or len(spot) == 3 and not 1 <= spot[2] <= 5:
            raise Problem(f"'{k}' must look like this: Eyes | 50 41 | One sentence about it. The two numbers are percent from the left and from the top. A third one, from 1 to 5, says how close: 3.3 is normal.")
        info["looks"].append([part[0], *(spot + [3.3])[:3], part[2], *(part[3:] or ["", ""])])
    info["title_it"] = raw.get("title_it", "") or {"untitled": "Senza titolo"}.get(info["title"].lower(), "")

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


def check_sculpture(folder):
    """The same for a sculpture: info.txt with 'type: sculpture', and model.glb, the 3D scan."""
    raw = read_info(folder / "info.txt")
    info = {k: raw.get(k, "") for k in ("title", "artist", "year", "technique", "series", "where", "description")}
    if not info["title"] or not info["artist"]:
        raise Problem("'title' and 'artist' are needed in info.txt.")
    if not (folder / "model.glb").exists():
        raise Problem("the 3D scan is missing. Name it model.glb.")
    info["height_cm"] = number(raw, "height_cm")
    try:
        info["turn"] = float(raw.get("turn") or 0)
    except ValueError:
        raise Problem(f"'turn' must be a number of degrees, but it says '{raw['turn']}'.")
    info["demo"] = raw.get("demo", "yes").lower() not in ("no", "false")
    info["title_it"] = raw.get("title_it", "") or {"untitled": "Senza titolo"}.get(info["title"].lower(), "")
    info["shape"] = "sculpture"
    return info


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
    text = re.sub(r"\{\{>([\w.]+)\}\}", lambda m: (ENGINE / "parts" / m.group(1)).read_text(encoding="utf-8"), text)   # {{>file}} puts in a shared part
    def block(m):                                       # {{#key}} ... {{/key}} is kept only if key has a value
        return m.group(2) if values.get(m.group(1)) else ""
    again = 1
    while again:                                        # blocks can sit inside blocks
        text, again = re.subn(r"\{\{#(\w+)\}\}(.*?)\{\{/\1\}\}", block, text, flags=re.S)
    return re.sub(r"\{\{(\w+)\}\}", lambda m: html.escape(str(values[m.group(1)]), quote=True), text)


def size_text(i):
    if i["shape"] == "sculpture":                       # length, depth, height
        return " × ".join(f"{v:.0f}" for v in i["size_cm"]) + " cm"
    return f"Ø {i['width_cm']:g} cm" if i["shape"] == "round" and i["width_cm"] == i["height_cm"] else f"{i['width_cm']:g} × {i['height_cm']:g} cm"


def seen(slug, info):
    """What walk.webp shows of a sculpture from the front, in cm. Its height is known, so the rest can be measured."""
    pic = Image.open(ROOT / "works" / slug / "walk.webp"); w, h = pic.width // 6, pic.height // 4                      # 24 pictures, 6 in a row
    box = pic.convert("RGBA").getchannel("A").crop((0, 2 * h, w, 3 * h)).point(lambda a: 255 * (a > 60)).getbbox()
    cm = info["height_cm"] / (box[3] - box[1])
    return {"pic_w": w * cm, "pic_h": h * cm, "left": (w / 2 - box[0]) * cm, "right": (box[2] - w / 2) * cm, "under": (h - box[3]) * cm, "ratio": f"{w}/{h}"}


def write_sculpture(slug, info, cfg, out):
    s = seen(slug, info); wide, high = s["left"] + s["right"], info["height_cm"]; view = 1.45 * max(wide, high)       # left and right: from the point it turns around
    v = {**cfg, **info, **asks(info), "size": size_text(info), "tall": f"{high:g}", "small": high <= 60, "large": high > 60, "address_link": quote(cfg.get("address", "")),
         "phone_link": re.sub(r"[^\d+]", "", cfg.get("phone", "")), **{k: f"{s[k]:.2f}" for k in ("pic_w", "pic_h", "left", "under")}, "outer_w": f"{wide:.2f}", "outer_h": f"{high:g}", "axis": f"{s['left'] / wide:.4f}",
         "view_cm": f"{view:.2f}", "mid_x": f"{(s['right'] - s['left']) / 200:.4f}", "mid_y": f"{high / 200:.4f}", "radius_m": f"{view / 100 / (2 * math.tan(math.radians(10))):.4f}"}
    (out / "index.html").write_text(fill("sculpture.html", v), encoding="utf-8")


def asks(info):
    """The WhatsApp messages behind "Make it yours"."""
    en = f'"{info["title"]}"' + (f' ({info["year"]})' if info["year"] else "") + f' by {info["artist"]}'
    it = f'"{info["title_it"] or info["title"]}"' + (f' ({info["year"]})' if info["year"] else "") + f' di {info["artist"]}'
    text = {"price": (f"Hello, what is the price of {en}?", f"Buongiorno, qual è il prezzo di {it}?"),
            "reserve": (f"Hello, I would like to reserve {en}.", f"Buongiorno, vorrei prenotare {it}."),
            "call": (f"Hello, could you show me {en} on a video call?", f"Buongiorno, potete mostrarmi {it} in videochiamata?"),
            "atelier": (f"Hello, I would like to visit the atelier of {info['artist']}.", f"Buongiorno, vorrei visitare l'atelier di {info['artist']}.")}
    return {f"ask_{k}{end}": quote(t) for k, both in text.items() for end, t in zip(("", "_it"), both)}


def cameras(info):
    """Where the 3D view stands, so that the painting on the page is exactly as big as its measurement lines."""
    edge = 0 if info["frame"] in ("none", "own") else 4.2                    # the floating frame, see model.py
    w, h = info["width_cm"] + 2 * edge, info["height_cm"] + 2 * edge
    front = info["depth_cm"] / 100 + (.015 if edge else 0); view = 1.45 * max(w, h); lens = 2 * math.tan(math.radians(10))     # a 20 degree lens
    return {"wide": f"{info['width_cm']:g}", "tall": f"{info['height_cm']:g}", "outer_w": f"{w:g}", "outer_h": f"{h:g}", "view_cm": f"{view:g}", "front_m": f"{front:.4f}", "mid_m": f"{front / 2:.4f}",
            "radius_m": f"{view / 100 / lens + front / 2:.4f}", "near_m": f"{info['width_cm'] / 100 / lens:.4f}"}


def write_page(slug, info, relief, video, cfg, out):
    kind, address = player(info, video)
    real = relief.startswith("real relief")
    v = {**cfg, **info, "size": size_text(info), "framed": info["frame"] not in ("none", "own"), "own_frame": info["frame"] == "own", "address_link": quote(cfg.get("address", "")), "plain": not info["touch_light"],
         **asks(info), **cameras(info), "round": info["shape"] == "round", "frame_it": {"black": "nera", "white": "bianca", "wood": "in legno"}.get(info["frame"], ""),
         "phone_link": re.sub(r"[^\d+]", "", cfg.get("phone", "")), "video_kind": kind, "video_src": address,
         "burst": info.get("burst_center", ""), "edge": f"{(4.2 if info['frame'] not in ('none', 'own') else 0) / info['width_cm']:.5f}",
         "light_note": "" if real else "The relief is estimated from one photo", "light_note_it": "" if real else "Il rilievo è stimato da una sola foto",
         "poster_px": Image.open(out / "poster.jpg").width, "photo_px": Image.open(out / "photo.jpg").width, "byline": info["artist"] + (f", {info['year']}" if info["year"] else "")}
    esc = lambda t: html.escape(str(t), quote=True)
    tabs = "".join(f'<button type="button" aria-pressed="false" data-x="{x:g}" data-y="{y:g}" data-zoom="{zoom:g}" data-tell="{esc(tell)}" data-tell-it="{esc(tell_it)}" data-it="{esc(name_it)}">{esc(name)}</button>' for name, x, y, zoom, tell, name_it, tell_it in info["looks"])
    (out / "index.html").write_text(fill("page.html", v).replace("<!--LOOKS-->", tabs), encoding="utf-8")


def write_qr(slug, info, cfg, out):
    q = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_Q, box_size=24, border=4)
    q.add_data(f"{cfg['site'].rstrip('/')}/works/{slug}/")
    for old in out.glob("qr*.png"):
        old.unlink()
    q.make_image().save(out / ("qr-test.png" if info["demo"] else "qr.png"))


def tiny(path, px, quality):
    """A small copy of a picture that sits inside the page itself, so it shows at once, also on a slow phone."""
    im = Image.open(path).convert("RGBA"); im.thumbnail((px, px), Image.LANCZOS); data = io.BytesIO(); im.save(data, "WEBP", quality=quality, method=6)
    return "data:image/webp;base64," + base64.b64encode(data.getvalue()).decode()


def write_home(done, cfg):
    """The home page: the first painting, then all works on one wall at the same scale, then the artist."""
    def both(tag, en, it, kind=""):
        return f"<{tag}{kind}" + (f' data-it="{html.escape(it)}"' if it and it != en else "") + f">{html.escape(en)}</{tag}>"
    artist = read_info(ENGINE / "artist.txt"); parts = lambda key: [[p.strip() for p in artist[k].split("|")] for k in sorted(artist) if re.fullmatch(key + r"_\d+", k)]
    done = sorted(done, key=lambda d: (d[1]["shape"] == "sculpture", not d[1].get("paint_burst")))       # a burst first, then the paintings, then the sculptures
    bays, sizes = "", []
    for s, i in done:
        solid = i["shape"] == "sculpture"; name = html.escape(f"{i['title']}, {i['artist']}", quote=True)
        if solid:
            look = seen(s, i)
            art = f'<span class="turns" role="img" aria-label="{name}" style="--w:{look["pic_w"]:.1f};aspect-ratio:{look["ratio"]};background-image:url(works/{s}/walk.webp)"></span>'
        else:
            edge = 4.2 if i["frame"] not in ("none", "own") else 0; w, h = i["width_cm"] + 2 * edge, i["height_cm"] + 2 * edge; sizes.append((w, h))
            pw, ph = Image.open(ROOT / "works" / s / "poster.jpg").size
            art = f'<span class="piece" style="--w:{w:g};--h:{h:g}"><img src="works/{s}/poster.jpg" width="{pw}" height="{ph}" alt="{name}"></span>'
        facts = [f'<span class="t">{both("span", i["title"], i["title_it"])}' + (f', {i["year"]}' if i["year"] else "") + "</span>"]
        facts += [f"<span>{html.escape(i['technique'])}</span>"] if i["technique"] else []
        facts += [f'<span>{html.escape(size_text(i))}</span>', both("span", "See it on your table" if solid else "See it on your wall", "Vedila sul tuo tavolo" if solid else "Vedilo sulla tua parete", ' class="go"')]
        kind = ("solid" if solid else "flat") + (f" framed {i['frame']}" if not solid and i["frame"] not in ("none", "own") else "") + (" round" if i["shape"] == "round" else "")
        bays += f'<li class="work {kind}"><a href="works/{s}/">{art}<span class="tag">' + "".join(facts) + "</span></a></li>\n"
    # The first screen: the first painting. If it was made by a shot, the shot plays there first
    boom, burst, flat = "", "", [d for d in done if d[1]["shape"] != "sculpture"]
    if flat:
        s, i = flat[0]; burst = s if i.get("burst_center") else ""; w, h = Image.open(ROOT / "works" / s / "poster.jpg").size
        edge = 4.2 if i["frame"] not in ("none", "own") else 0; ow, oh = i["width_cm"] + 2 * edge, i["height_cm"] + 2 * edge; sharp = Image.open(ROOT / "works" / s / "photo.jpg").width
        shot = f' data-shot="works/{s}/poster.jpg" data-center="{i["burst_center"]}" data-frame="{edge / i["width_cm"]:.5f}"' if burst else ""
        boom = f'<div class="boom{f" framed {i['frame']}" if edge else ""}{" round" if i["shape"] == "round" else ""}" style="--r:{ow / oh:.4f};--w:{i["width_cm"]:g};--h:{i["height_cm"]:g};--ow:{ow:g};--oh:{oh:g}"{shot}><div class="hung"></div><img class="still" src="works/{s}/poster.jpg" {"data-" if burst else ""}srcset="works/{s}/poster.jpg {w}w, works/{s}/photo.jpg {sharp}w" sizes="(min-width:900px) 550px, 400px" alt="{html.escape(i["title"] + ", " + i["artist"], quote=True)}"></div>'
    works = len(done)
    values = {**cfg, **artist, **{k: quote(t) for k, t in (("whatsapp_text", f"Hello, I'm interested in the works of {done[0][1]['artist']}."), ("whatsapp_text_it", f"Buongiorno, mi interessano le opere di {done[0][1]['artist']}."))} } if works else {**cfg, **artist}
    values |= {"only": done[0][0] if works == 1 else "", "many": works > 1, "artist": done[0][1]["artist"] if works else "", "works": works, "burst": burst, "widest": f"{max([w for w, _ in sizes] or [60]):g}", "tallest": f"{max([h for _, h in sizes] or [60]):g}", "demo": any(i["demo"] for _, i in done),
               "address_link": quote(cfg.get("address", "")), "phone_link": re.sub(r"[^\d+]", "", cfg.get("phone", ""))}
    page = fill("home.html", values).replace("../../", "")                  # the shared parts are written for the artwork pages
    series = "".join(f"<li>{both('b', p[0], p[2])}{both('span', p[1], p[3])}</li>" for p in parts("series"))
    shows = "".join(f"<li><span>{html.escape(p[0])}</span><p>{both('b', p[1], p[3])}{both('span', p[2], p[4])}</p></li>" for p in parts("show"))
    (ROOT / "index.html").write_text(page.replace("<!--BOOM-->", boom).replace("<!--SIGN-->", tiny(ROOT / "signature-light.png", 680, 70)).replace("<!--BAYS-->", bays).replace("<!--SERIES-->", series).replace("<!--SHOWS-->", shows), encoding="utf-8")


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
            out = works / slug
            if (folder / "info.txt").exists() and read_info(folder / "info.txt").get("type", "").lower() == "sculpture":
                info = check_sculpture(folder); out.mkdir(exist_ok=True)
                h = hashlib.sha256((ENGINE / "sculpture.py").read_bytes() + json.dumps([info["height_cm"], info["turn"]]).encode() + (folder / "model.glb").read_bytes())
                stamp, mark = out / "build.json", h.hexdigest()[:16]
                old = json.loads(stamp.read_text()) if stamp.exists() else {}
                if "--all" in sys.argv or old.get("mark") != mark or not all((out / n).exists() for n in ("model.glb", "model.usdz", "poster.jpg", "walk.webp")):
                    try:
                        old = {"mark": mark, "size_cm": sculpture.make(folder / "model.glb", info, out)}
                    except sculpture.Unreadable as e:
                        raise Problem(str(e))
                    stamp.write_text(json.dumps(old, indent=1) + "\n")
                info["size_cm"] = old["size_cm"]
                write_sculpture(slug, info, cfg, out); write_qr(slug, info, cfg, out)
                done.append((slug, info))
                say("OK", slug, f"sculpture, {size_text(info)}. Android {(out / 'model.glb').stat().st_size / 1e6:.1f} MB, iPhone {(out / 'model.usdz').stat().st_size / 1e6:.1f} MB.")
                continue
            info, front, sides, video, notes = check(folder)
            out.mkdir(exist_ok=True)
            h = hashlib.sha256((ENGINE / "model.py").read_bytes())
            h.update(json.dumps([info[k] for k in ("width_cm", "height_cm", "depth_cm", "shape", "frame", "frame_cm")]).encode())
            for p in sorted(folder.iterdir()):
                if p.suffix.lower() in PHOTO:
                    h.update(p.name.encode() + p.read_bytes())
            stamp, mark = out / "build.json", h.hexdigest()[:16]
            old = json.loads(stamp.read_text()) if stamp.exists() else {}
            if "--all" in sys.argv or old.get("mark") != mark or not all((out / n).exists() for n in ("model.glb", "model.usdz", "poster.jpg")):
                old = {"mark": mark, "relief": model.make(front, sides, info, out)}; (out / "photo.jpg").unlink(missing_ok=True)
                stamp.write_text(json.dumps(old, indent=1) + "\n")
            if not (out / "photo.jpg").exists():        # the sharp photo, for large screens and "Come closer". Never enlarged
                (out / "photo.jpg").write_bytes(model.jpg(model.fit(front, info["width_cm"], info["height_cm"], min(2048, max(front.shape[:2]))), 82))
            (out / "video.mp4").unlink(missing_ok=True)
            if video:
                shutil.copyfile(video, out / "video.mp4")
            write_page(slug, info, old["relief"], video, cfg, out); write_qr(slug, info, cfg, out)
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
