"""Quick checks for engine/score.py: a made-up shape with mistakes put in on purpose. Works on any computer.  Run: python tools/test_score.py"""
import math, sys, tempfile
from pathlib import Path
import numpy as np
from PIL import Image
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "engine"))

bad = 0; rng = np.random.default_rng(1)
def ok(name, good, more=""):
    global bad; bad += not good
    print(("ok    " if good else "WRONG ") + name + (f"  ({more})" if more != "" else ""))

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

# ---- the score and the cut: a made-up shape with mistakes put in on purpose ----
import score
def views(n, d):                                        # cameras in a ring, some low and some high, that look at the middle
    out = []
    for i in range(n):
        t, e = i / n * 2 * math.pi, math.radians((12, 35, 60)[i % 3]); at = np.array([0, .4, 0]); T = at + 2.6 * np.array([math.cos(e) * math.sin(t), math.sin(e), math.cos(e) * math.cos(t)])
        z = (T - at) / np.linalg.norm(T - at); x = np.cross([0, 1, 0], z); x /= np.linalg.norm(x); out.append({"photo": f"{i}.heic", "file": f"{i}.jpg", "w": 900, "h": 900, "f": 1300., "cx": 0., "cy": 0., "k1": 0., "R": np.stack([x, np.cross(z, x), z], 1), "t": T})
    return out
def paper(V, F, cs, d):                                 # the photos and the outlines of the true shape
    for c in cs:
        m = score.seen_as(V, F, c) >= 0; g = np.zeros((*m.shape, 3), np.uint8) + 60; g[m] = (210, 120, 40); Image.fromarray(g).save(Path(d) / c["file"], quality=95); Image.fromarray((m * 255).astype(np.uint8)).save(Path(d) / (c["file"][:-4] + "-1.png"))
def sheet_at(x0, x1, y0, y1, z, n=14): return sheet(0, 0, n)(lambda u, v: np.stack([x0 + (x1 - x0) * u, y0 + (y1 - y0) * v, np.full_like(u, z)], 1))
with tempfile.TemporaryDirectory() as d:
    d = Path(d); body = egg((0, .42, 0), (.3, .42, .22), 60); cs = views(12, d); true = scene(body); paper(*true, cs, d); tex = np.full((64, 64, 3), (200, 118, 45), np.uint8); hi = lambda V: (V[:, 1], .004)
    fin, crumb = sheet_at(.27, .55, .4, .6, .02), egg((-.6, .7, 0), (.05, .05, .05), 10)
    V, F = scene(body, fin, crumb, plane(1.6, 1.6)); U = np.full((len(F), 3, 2), .5); r = score.work(V, F, U, tex, cs, d, d, hi(V)); n = r["numbers"]
    ok("a wrong sheet and a loose piece go, and the score rises", r["cut"] is not None and n["before"][1] > 5 and n["honest"][0] > n["before"][0] and n["after"][0] > 97 and n["after"][1] < 1.5, (n["before"], n["honest"], n["after"]))
    P, T = r["cut"][:2]; hull = np.linalg.norm((P[np.unique(T)] - [0, .42, 0]) / [.3, .42, .22], axis=1); ok("nothing is added outside the true shape", hull.max() < 1.06, f"{hull.max():.3f}")
    good = V[:len(body[0])]; high = good[:, 1] > .1; ok("the right shape did not move", np.linalg.norm(P[:len(good)] - good, axis=1)[high].max() < .012, f"{np.linalg.norm(P[:len(good)] - good, axis=1)[high].max():.4f}")
    ok("the ground is gone", np.abs(P[np.unique(T)][:, [0, 2]]).max() < .4)
    pic = r["cut"][3]; ok("changed parts get the colour of the photos", len(pic) > 64 and np.abs(np.median(pic[64:][pic[64:].any(2)], 0) - (200, 118, 45)).max() < 25, len(pic))
    m = np.asarray(Image.open(d / "3-1.png")).copy(); m[:, :m.shape[1] // 2] = 0; Image.fromarray(m).save(d / "3-1.png"); V, F = scene(body, plane(1.6, 1.6)); r = score.work(V, F, np.full((len(F), 3, 2), .5), tex, cs, d, d, hi(V)); P = r["cut"][0] if r["cut"] else V
    ok("one wrong outline cannot cut a good model", np.linalg.norm(P[:len(good)] - good, axis=1)[high].max() < .012)
    for f in d.glob("*-1.png"): Image.fromarray(np.zeros((900, 900), np.uint8)).save(f)
    try: score.work(V, F, np.full((len(F), 3, 2), .5), tex, cs, d, d, hi(V)); ok("no outlines: says so", False)
    except score.Problem as e: ok("no outlines: says so", "fewer than 3" in str(e))

print("\nAll good" if not bad else f"\n{bad} wrong"); sys.exit(bad > 0)
