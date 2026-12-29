"""Step 3 of scan.py: lines the 3D model up with the real photos.
Object Capture tells where each photo was taken, but not the lens, and it hands over the model a few millimetres off its own cameras.
So: draw the model as each camera should see it, find the same small details in the photo, and see how far apart they are.
Those distances give the lens and the small move. It looks only at colours and points, so it works for any object."""
import io, math, zipfile
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np
from PIL import Image

LONG = 1400            # px on the long side while comparing
VIEWS = 24             # more photos than this do not make the match better


class Problem(Exception):
    pass


# ---------- the model ----------
def read_model(path, tex=4096):
    """Points, triangles, a place in the colour picture for each corner, and the colour picture."""
    from pxr import Usd, UsdGeom, UsdShade
    V, F, U, n, want = [], [], [], 0, None
    stage = Usd.Stage.Open(str(path))
    for prim in stage.Traverse():
        if prim.IsA(UsdGeom.Mesh):
            mesh = UsdGeom.Mesh(prim); m = np.array(UsdGeom.Xformable(prim).ComputeLocalToWorldTransform(0))
            v = np.array(mesh.GetPointsAttr().Get(), float); f = np.array(mesh.GetFaceVertexIndicesAttr().Get()).reshape(-1, 3)
            st = UsdGeom.PrimvarsAPI(prim).GetPrimvar("st"); uv = np.array(st.ComputeFlattened(), float)
            V.append((np.c_[v, np.ones(len(v))] @ m)[:, :3]); F.append(f + n); U.append((uv[f] if len(uv) == len(v) else uv).reshape(-1, 3, 2)); n += len(v)
        if prim.IsA(UsdShade.Shader) and not want:
            s = UsdShade.Shader(prim); x = s.GetInput("diffuseColor")
            if x and x.HasConnectedSource():
                src = UsdShade.Shader(x.GetConnectedSource()[0].GetPrim()).GetInput("file")
                want = src.Get().path if src and src.Get() else None
    z = zipfile.ZipFile(path); pics = [f for f in z.namelist() if f.lower().endswith((".png", ".jpg", ".jpeg"))]
    name = next((f for f in pics if want and f.endswith(want.split("@")[-1].lstrip("./"))), None) or next((f for f in pics if "tex0" in f or "diffuse" in f), None)
    if not V or not name:
        raise Problem("the model has no colour picture, so it cannot be compared with the photos.")
    Image.MAX_IMAGE_PIXELS = None; im = Image.open(io.BytesIO(z.read(name))).convert("RGB")
    return np.vstack(V), np.vstack(F), np.vstack(U), np.asarray(im.resize((tex, tex), Image.BOX) if max(im.size) > tex else im)


# ---------- drawing ----------
def raster(q, F, w, h):
    """For each pixel the nearest triangle (or -1) and the place in it. q: x, y in pixels, and 1 / distance (bigger is nearer)."""
    a, b, c = q[F[:, 0]], q[F[:, 1]], q[F[:, 2]]; area = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
    x0, y0 = (np.maximum(np.ceil(np.minimum(np.minimum(a[:, k], b[:, k]), c[:, k])), 0) for k in (0, 1))
    nx, ny = (np.minimum(np.floor(np.maximum(np.maximum(a[:, k], b[:, k]), c[:, k])), m - 1) - o + 1 for k, m, o in ((0, w, x0), (1, h, y0)))
    see = np.flatnonzero((np.minimum(np.minimum(a[:, 2], b[:, 2]), c[:, 2]) > 0) & (nx > 0) & (ny > 0) & (np.abs(area) > 1e-12)); side = np.maximum(nx, ny)[see].astype(int)
    depth, tri, bary = np.zeros(w * h), np.full(w * h, -1), np.zeros((w * h, 3), np.float32); start = 0
    for s in sorted({1, 2, 3, 4, 6, 8, 12, 16, 24, 32, 48, 64, 96, 128, 192, 256, 384, 512, 768, 1024, max(w, h)}):      # triangles of about the same size together
        which = see[(side > start) & (side <= s)]; start = s; i, j = (g.ravel() for g in np.meshgrid(np.arange(s), np.arange(s))); block = max(1, 1_000_000 // (s * s))
        for at in range(0, len(which), block):
            f = which[at:at + block]; x, y = x0[f][:, None] + i, y0[f][:, None] + j; A, B, C, S = a[f][:, None], b[f][:, None], c[f][:, None], area[f][:, None]
            u = ((B[..., 0] - x) * (C[..., 1] - y) - (B[..., 1] - y) * (C[..., 0] - x)) / S; v = ((C[..., 0] - x) * (A[..., 1] - y) - (C[..., 1] - y) * (A[..., 0] - x)) / S; t = 1 - u - v
            r, k = np.nonzero((u >= -1e-9) & (v >= -1e-9) & (t >= -1e-9) & (x < w) & (y < h))
            if not len(r):
                continue
            u, v, t, f = u[r, k] * a[f[r], 2], v[r, k] * b[f[r], 2], t[r, k] * c[f[r], 2], f[r]; d = u + v + t; spot = (y[r, k] * w + x[r, k]).astype(int)      # weights that are right in space, not only on the picture
            o = np.argsort(d, kind="stable"); spot, d, u, v, t, f = spot[o], d[o], u[o], v[o], t[o], f[o]; g = d > depth[spot]; spot = spot[g]
            depth[spot] = d[g]; tri[spot] = f[g]; bary[spot] = np.stack([u[g], v[g], t[g]], 1) / d[g][:, None]
    return tri.reshape(h, w), bary.reshape(h, w, 3)


def turned(w):
    a = float(np.linalg.norm(w)); k = np.array([[0, -w[2], w[1]], [w[2], 0, -w[0]], [-w[1], w[0], 0]])
    return np.eye(3) + (math.sin(a) / a * k + (1 - math.cos(a)) / a ** 2 * k @ k if a > 1e-9 else k)


def project(X, cam):
    """Where points land in the photo, in pixels of the photo, and how far away they are. Cameras look along -z, y is up."""
    p = (X - cam["t"]) @ cam["R"]; z = np.where(p[:, 2] < -1e-6, -p[:, 2], np.nan); x, y = p[:, 0] / z, -p[:, 1] / z; bend = 1 + cam["k1"] * (x * x + y * y)
    return cam["w"] / 2 + cam["cx"] + cam["f"] * x * bend, cam["h"] / 2 + cam["cy"] + cam["f"] * y * bend, z


def draw(V, F, U, tex, cam, long=LONG):
    """The model as this camera sees it: colours, which triangle, and where in it."""
    k = long / max(cam["w"], cam["h"]); w, h = round(cam["w"] * k), round(cam["h"] * k); x, y, z = project(V, cam)
    q = np.nan_to_num(np.stack([x * k - .5, y * k - .5, 1 / z], 1), nan=0, posinf=0, neginf=0)
    tri, bary = raster(q, F, w, h); m = tri >= 0; uv = (U[tri[m]] * bary[m][..., None]).sum(1); th, tw = tex.shape[:2]
    out = np.zeros((h, w, 3), np.uint8); out[m] = tex[np.clip(((1 - uv[:, 1]) * th).astype(int), 0, th - 1), np.clip((uv[:, 0] * tw).astype(int), 0, tw - 1)]
    return out, tri, bary


# ---------- the cameras ----------
def cameras(list_, room):
    """From Object Capture's list. The lens comes from the notes of the phone. Without them it starts at a normal lens and is searched."""
    out = []
    for c in list_:
        im = Image.open(room / c["file"]); w, h = im.size; x = im.getexif().get_ifd(0x8769); mm = float(x.get(41989) or 0)
        q = c["rotation_xyzw"]; a, b, g, s = q
        R = np.array([[1 - 2 * (b * b + g * g), 2 * (a * b - g * s), 2 * (a * g + b * s)], [2 * (a * b + g * s), 1 - 2 * (a * a + g * g), 2 * (b * g - a * s)], [2 * (a * g - b * s), 2 * (b * g + a * s), 1 - 2 * (a * a + b * b)]])
        out.append({"photo": c["photo"], "file": c["file"], "w": w, "h": h, "R": R, "t": np.array(c["position"], float), "f": mm / 43.267 * math.hypot(w, h) if mm else 0.0,
                    "cx": 0.0, "cy": 0.0, "k1": 0.0, "lens": (round(mm), str(x.get(42036, "")), max(w, h), min(w, h))})
    return out


def spread(cams, n):
    """n photos that are far from each other."""
    if len(cams) <= n:
        return list(range(len(cams)))
    T = np.array([c["t"] for c in cams]); pick = [0]; far = np.linalg.norm(T - T[0], axis=1)
    while len(pick) < n:
        pick.append(int(far.argmax())); far = np.minimum(far, np.linalg.norm(T - T[pick[-1]], axis=1))
    return sorted(pick)


def photo(room, cam, long=LONG):
    k = long / max(cam["w"], cam["h"]); im = Image.open(room / cam["file"]); im.draft("RGB", (long, long))
    return np.asarray(im.convert("RGB").resize((round(cam["w"] * k), round(cam["h"] * k)), Image.LANCZOS))


def even(g):
    """Grey, with the same contrast everywhere, so a lamp or a shadow does not matter."""
    g = cv2.cvtColor(g, cv2.COLOR_RGB2GRAY).astype(np.float32); m = cv2.GaussianBlur(g, (0, 0), 12); s = np.sqrt(np.maximum(cv2.GaussianBlur((g - m) ** 2, (0, 0), 12), 0))
    return np.clip(128 + (g - m) / (s + 6) * 45, 0, 255).astype(np.uint8)


def pairs(model, cam, real, reach, long=LONG):
    """Small details of the drawing that are also in the photo: the point on the model, and where the photo shows it (in photo pixels)."""
    V, F, U, tex = model; fake, tri, bary = draw(V, F, U, tex, cam, long); m = (tri >= 0).astype(np.uint8)
    solid = cv2.erode(cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((3, 3))), np.ones((21, 21)))
    if solid.sum() < 2000 * (long / LONG) ** 2:
        return None
    a, b = even(fake), even(real); p = cv2.goodFeaturesToTrack(a, 900, .02, 9, mask=solid)
    if p is None:
        return None
    set_ = {"winSize": (25, 25), "maxLevel": reach, "criteria": (3, 40, .003)}
    q, s1, _ = cv2.calcOpticalFlowPyrLK(a, b, p, None, **set_); r, s2, _ = cv2.calcOpticalFlowPyrLK(b, a, q, None, **set_)
    p, q, r = p[:, 0], q[:, 0], r[:, 0]; good = (s1[:, 0] > 0) & (s2[:, 0] > 0) & (np.linalg.norm(p - r, axis=1) < .6)
    x, y = np.round(p[:, 0]).astype(int), np.round(p[:, 1]).astype(int); good &= tri[y, x] >= 0; p, q, x, y = p[good], q[good], x[good], y[good]
    if len(p) < 12:
        return None
    # does it really look the same there?
    same = np.array([cv2.matchTemplate(cv2.getRectSubPix(a, (21, 21), tuple(map(float, i))), cv2.getRectSubPix(b, (21, 21), tuple(map(float, j))), cv2.TM_CCOEFF_NORMED)[0, 0] for i, j in zip(p, q)])
    k = same > .75; t = tri[y[k], x[k]]
    if k.sum() < 12:
        return None
    X = (V[F[t]] * bary[y[k], x[k]][..., None]).sum(1); size = max(cam["w"], cam["h"]) / long
    px, py, _ = project(X, cam)                            # where the drawing has it, plus how far the photo is from the drawing
    return X, np.stack([px, py], 1) + (q[k] - p[k]) * size


# ---------- the match ----------
LENS = ("f", "cx", "cy", "k1")


def solve(found, cams, move, middle, known):
    """The small move of the model, and the lens of each kind of photo, that bring the pairs together. Wrong pairs lose their weight."""
    lenses = sorted({cams[i]["lens"] for i in found}); n = 6 + 4 * len(lenses); scale = {l: max(l[2:]) for l in lenses}
    X = np.concatenate([found[i][0] for i in found]); seen = np.concatenate([found[i][1] for i in found]); who = np.concatenate([np.full(len(found[i][0]), i) for i in found])
    base = {l: next(c for c in cams if c["lens"] == l) for l in lenses}
    def lens_of(p, l):
        f, cx, cy, k1 = p[6 + 4 * lenses.index(l):][:4]; b = base[l]; s = scale[l]
        return {"f": b["f"] * math.exp(f), "cx": b["cx"] + cx * s, "cy": b["cy"] + cy * s, "k1": b["k1"] + k1}
    def off(p):
        Y = place(X, (p[:3], p[3:6], middle)); r = np.zeros((len(X), 2))
        for i in found:
            k = who == i; x, y, _ = project(Y[k], {**cams[i], **lens_of(p, cams[i]["lens"])}); r[k] = (np.stack([x, y], 1) - seen[k]) / scale[cams[i]["lens"]] * LONG
        return np.nan_to_num(r.ravel(), nan=1e3)
    # what is likely before looking: the lens is close to what the phone wrote, its middle is the middle, and it bends little
    calm = np.concatenate([np.zeros(6), *[[1 / (.05 if known else .3), 1 / .01, 1 / .01, 1 / .1] for _ in lenses]]) * 3
    p = np.concatenate([move[0], move[1], np.zeros(4 * len(lenses))]); step = np.concatenate([np.full(3, 1e-5), np.full(3, 1e-5), np.tile([1e-5, 1e-6, 1e-6, 1e-4], len(lenses))])
    for _ in range(12):
        r = off(p); d = np.linalg.norm(r.reshape(-1, 2), axis=1); s = max(.15, 1.4826 * float(np.median(d))); w = np.repeat(1 / (1 + (d / (2 * s)) ** 2) ** 2, 2)
        J = np.stack([(off(p + np.eye(n)[k] * step[k]) - r) / step[k] for k in range(n)], 1)
        A = (J * w[:, None]).T @ J + np.diag(calm ** 2 + 1e-9); go = np.linalg.solve(A, -(J * w[:, None]).T @ r - calm ** 2 * np.concatenate([np.zeros(6), p[6:]])); p = p + go
        if np.abs(go).max() < 1e-7:
            break
    for l in lenses:
        new = lens_of(p, l)
        for c in cams:
            if c["lens"] == l:
                c.update(new)
    return p[:3], p[3:6], middle


def place(V, move):
    """The model where the cameras see it. The model file itself is never changed: this is only the move."""
    turn_, go, middle = move
    return middle + (V - middle) @ turned(np.asarray(turn_)).T + go


def errors(found, cams, move):
    out = {}
    for i, (X, seen) in found.items():
        x, y, z = project(place(X, move), cams[i]); d = np.hypot(x - seen[:, 0], y - seen[:, 1]) * LONG / max(cams[i]["w"], cams[i]["h"])
        out[i] = (float(np.median(d)), len(d), float(np.median(z)))
    return out


def match(model, list_, room, say=lambda t: None):
    """Returns the cameras with their lens, the move of the model, and for each photo how far apart photo and model still are (px at LONG)."""
    V, F, U, tex = model; cams = cameras(list_, room); middle = (V.min(0) + V.max(0)) / 2; move = (np.zeros(3), np.zeros(3), middle)
    use = spread(cams, VIEWS); real = {}
    with ThreadPoolExecutor(3) as pool:
        for i, im in zip(use, pool.map(lambda i: photo(room, cams[i]), use)):
            real[i] = im
        look = lambda ids, reach, mv: {i: r for i, r in zip(ids, pool.map(lambda i: pairs((place(V, mv), F, U, tex), cams[i], real[i], reach), ids)) if r}
        def back(found, mv):                               # pairs are told in the place of the original model
            un = np.linalg.inv(turned(np.asarray(mv[0]))).T
            return {i: ((X - mv[2] - mv[1]) @ un + mv[2], s) for i, (X, s) in found.items()}
        known = all(c["f"] > 0 for c in cams)
        def best_lens():                                   # the phone did not say: try lenses from wide to tele on small pictures, and see which fits
            few = [use[k] for k in np.linspace(0, len(use) - 1, min(4, len(use))).astype(int)]; top, half = (0, None), LONG // 2
            little = {i: cv2.resize(real[i], (round(cams[i]["w"] * half / max(cams[i]["w"], cams[i]["h"])), round(cams[i]["h"] * half / max(cams[i]["w"], cams[i]["h"]))), interpolation=cv2.INTER_AREA) for i in few}
            for mm in np.geomspace(18, 85, 20):
                for c in cams:
                    c["f"] = mm / 43.267 * math.hypot(c["w"], c["h"])
                n = sum(len(r[0]) for r in pool.map(lambda i: pairs(model, cams[i], little[i], 3, half), few) if r)
                if n > top[0]:
                    top = (n, mm)
            if not top[1]:
                raise Problem("the model and the photos could not be matched.")
            for c in cams:
                c["f"] = top[1] / 43.267 * math.hypot(c["w"], c["h"])
        if not known:
            say("the photos do not tell the lens, so I search it"); best_lens()
        found = look(use, 4, move)
        if known and sum(len(r[0]) for r in found.values()) < 30 * len(use):
            known = False; say("the lens in the photos does not fit, so I search it"); best_lens(); found = look(use, 4, move)
        for reach in (3, 2, 2):
            if len(found) < min(3, len(use)):
                raise Problem("the model and the photos could not be matched.")
            move = solve(back(found, move), cams, move, middle, known); found = look(use, reach, move)
        found = back(found, move); move = solve(found, cams, move, middle, known)
    return cams, move, errors(found, cams, move)
