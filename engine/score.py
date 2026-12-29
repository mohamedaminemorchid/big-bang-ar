"""Steps 4 and 5 of scan.py: how well does the 3D model agree with the real photos, and cut away what the photos prove wrong.
macOS finds the outline of the object in each photo (outline.swift). The model is drawn as the same camera sees it, and the two outlines are compared.
Cutting only takes away: a piece goes if several photos show background where the piece should be. Nothing is ever added, except a flat lid on the small hole where a piece was.
It looks only at outlines, so it works for any object."""
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np
from PIL import Image

import match
from shapes import pieces

LONG = match.LONG
SLACK = 4              # px that an outline may be wrong
VOTES = .1             # part of the photos that must agree before something is cut, and never less than 2 photos
FOLDS = 4              # the photos in 4 groups: each group judges a cut that was made without it
VIEWS = 24             # more photos than this do not make the score better


class Problem(Exception):
    pass


# ---------- the outlines ----------
def small(cam):
    k = LONG / max(cam["w"], cam["h"]); return round(cam["w"] * k), round(cam["h"] * k)


def seen_as(V, F, cam):
    """Which triangle each pixel of the photo shows, or -1."""
    k = LONG / max(cam["w"], cam["h"]); w, h = small(cam); x, y, z = match.project(V, cam)
    return match.raster(np.nan_to_num(np.stack([x * k - .5, y * k - .5, 1 / z], 1), nan=0, posinf=0, neginf=0), F, w, h)[0]


def outlines(folder, cams, V, F, body):
    """For each photo the outline of the object: the things in the photo that lie mostly on the model. None if the photo has no clear one."""
    def one(i):
        w, h = small(cams[i]); name = cams[i]["file"].rsplit(".", 1)[0]; tri = seen_as(V, F, cams[i]); on = (tri >= 0) & body[np.maximum(tri, 0)]; out = np.zeros((h, w), np.float32)
        for f in sorted(folder.glob(glob_safe(name) + "-*.png")):
            m = np.asarray(Image.open(f).convert("L").resize((w, h), Image.BILINEAR), np.float32) / 255; big = m > .5
            if big.any() and (big & on).sum() > .5 * big.sum():
                out = np.maximum(out, m)
        m = out > .5
        return m if on.any() and (m & on).sum() > .5 * on.sum() else None
    with ThreadPoolExecutor(3) as pool:
        return list(pool.map(one, range(len(cams))))


def glob_safe(name):
    return "".join(f"[{c}]" if c in "*?[]" else c for c in name)


# ---------- the score ----------
def compare(shape, real, skip):
    """Same outline = 100. Also how much of the model sticks out, and how much of the object is missing, in percent of the object."""
    shape, real = shape & ~skip, real & ~skip; n = max(int(real.sum()), 1); both = int((shape & real).sum())
    return 100 * both / max(int((shape | real).sum()), 1), 100 * int((shape & ~real).sum()) / n, 100 * int((real & ~shape).sum()) / n


# ---------- the cut ----------
def beyond(V, cams, real):
    """For each photo and each point: how many px it lies outside the outline. nan where the photo does not show it."""
    out = np.full((len(cams), len(V)), np.nan, np.float32)
    for i, (c, m) in enumerate(zip(cams, real)):
        if m is None:
            continue
        k = LONG / max(c["w"], c["h"]); h, w = m.shape; x, y, _ = match.project(V, c); x, y = np.nan_to_num(x * k - .5, nan=-1e6), np.nan_to_num(y * k - .5, nan=-1e6)
        far = cv2.distanceTransform((~m).astype(np.uint8), cv2.DIST_L2, 5) if m.any() else np.full(m.shape, 1e3, np.float32)
        ok = (x >= 0) & (y >= 0) & (x <= w - 1) & (y <= h - 1); out[i, ok] = far[np.round(y[ok]).astype(int), np.round(x[ok]).astype(int)]
    return out


def wrong(far):
    """Points that enough photos show outside the object."""
    sees = (~np.isnan(far)).sum(0); return (np.nan_to_num(far) > SLACK).sum(0) >= np.maximum(2, np.ceil(VOTES * sees))


def pull(V, F, far, cams, real, bad, rounds=16):
    """Presses the wrong points back until they lie on the outlines. They move straight across the view of each photo that shows them outside, so only wrong shape goes."""
    V = V.copy(); ids = np.flatnonzero(bad)
    if not len(ids):
        return V
    near = []
    for c, m in zip(cams, real):                           # for each pixel outside the outline, the nearest pixel inside
        if m is None or not m.any():
            near.append(None); continue
        d, lab = cv2.distanceTransformWithLabels((~m).astype(np.uint8), cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
        spot = np.zeros((lab.max() + 1, 2), np.float32); yy, xx = np.nonzero(m); spot[lab[yy, xx]] = np.stack([xx, yy], 1); near.append((d, lab, spot))
    edge = np.vstack([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]]); edge = np.vstack([edge, edge[:, ::-1]]); edge = edge[bad[edge[:, 0]]]; count = np.bincount(edge[:, 0], minlength=len(V))
    for turn in range(rounds):
        if turn:                                           # neighbours stay together
            s = np.stack([np.bincount(edge[:, 0], V[edge[:, 1], k], len(V)) for k in range(3)], 1)[ids] / np.maximum(count[ids], 1)[:, None]; V[ids] = V[ids] * .6 + s * .4
        for i, (c, n) in enumerate(zip(cams, near)):
            if n is None:
                continue
            k = LONG / max(c["w"], c["h"]); h, w = n[0].shape; x, y, z = match.project(V[ids], c); x, y = np.nan_to_num(x * k - .5, nan=-1e6), np.nan_to_num(y * k - .5, nan=-1e6)
            ok = np.flatnonzero((x >= 0) & (y >= 0) & (x <= w - 1) & (y <= h - 1)); px, py = np.round(x[ok]).astype(int), np.round(y[ok]).astype(int); out = n[0][py, px] > 1; ok, px, py = ok[out], px[out], py[out]
            if len(ok):
                to = n[2][n[1][py, px]]; step = np.stack([to[:, 0] - x[ok], y[ok] - to[:, 1]], 1) * (z[ok] / (c["f"] * k))[:, None]
                V[ids[ok]] += step @ c["R"][:, :2].T
    return V


def cut(V, F, cams, real, floor):
    """floor: how high each point is over the ground, and up to where the ground is still rough. Returns the new points, and which triangles stay."""
    high, rough = floor; far = beyond(V, cams, real); bad = wrong(far)
    ground = bad & (np.abs(high) < 2 * rough); low = float(np.percentile(high[ground], 98)) if ground.sum() > 50 else 0.0      # how rough the ground really is, learned where no photo shows the object
    stay = ~(high[F] < low).all(1); V = V.copy(); T = F[stay]                # a clean edge at the ground: points below it slide up along the object
    e = np.vstack([T[:, [0, 1]], T[:, [1, 2]], T[:, [2, 0]]]); e = np.vstack([e, e[:, ::-1]]); e = e[(high[e[:, 0]] < low) & (high[e[:, 1]] >= low)]; n = np.bincount(e[:, 0], minlength=len(V)); ids = np.flatnonzero(n)
    if len(ids):
        up = np.stack([np.bincount(e[:, 0], V[e[:, 1], k], len(V)) for k in range(3)], 1)[ids] / n[ids][:, None]; h = np.bincount(e[:, 0], high[e[:, 1]], len(V))[ids] / n[ids]
        V[ids] += (up - V[ids]) * ((low - high[ids]) / np.maximum(h - high[ids], 1e-9))[:, None]
    far = beyond(V, cams, real); bad = wrong(far); used = np.zeros(len(V), bool); used[T] = True
    now = pull(V, T, far, cams, real, bad & used)
    stay &= ~wrong(beyond(now[F].mean(1), cams, real)) & ~wrong(beyond(now, cams, real))[F].all(1)
    lab = pieces(F[stay], len(V))[F[stay][:, 0]]; names, size = np.unique(lab, return_counts=True); stay[np.flatnonzero(stay)[~np.isin(lab, names[size > .02 * size.max()])]] = False      # crumbs that hang on nothing
    return now, stay, low


def lids(V, F, low_edge, most):
    """Closes small holes with a flat lid. Not the big opening at the bottom, where the object stood on the ground. Returns the new points and triangles."""
    e = np.vstack([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]]); n = len(V); code = e[:, 0].astype(np.int64) * n + e[:, 1]; back = e[:, 1].astype(np.int64) * n + e[:, 0]
    open_ = e[~np.isin(code, back)]; after = {}
    for a, b in open_:
        after.setdefault(int(a), []).append(int(b))
    points, tris = [], []
    while after:
        start = next(iter(after)); path, at = [start], start
        while at in after:
            at_ = after[at].pop(); after[at] or after.pop(at); at = at_
            if at == start:
                break
            path.append(at)
        if at != start or len(path) < 3:
            continue
        P = V[path]
        if np.linalg.norm(P - np.roll(P, 1, 0), axis=1).sum() > most or (low_edge[path]).mean() > .3:
            continue
        mid = n + len(points); points.append(P.mean(0)); tris += [(b, a, mid) for a, b in zip(path, path[1:] + path[:1])]
    return (np.vstack([V, points]) if points else V), np.array(tris, int).reshape(-1, 3)


def paint(V, F, fresh, U, tex, cams, real, room, cell=10):
    """The changed triangles get their colour from the photo that looks at them best, each on its own small tile under the old colour picture."""
    ids = np.flatnonzero(fresh)
    if not len(ids):
        return U, tex
    n = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]]); n /= np.maximum(np.linalg.norm(n, axis=1), 1e-15)[:, None]; mid = V[F].mean(1); fit, tone, gain = np.zeros((len(cams), len(ids))), np.zeros((len(cams), len(ids))), np.ones((len(cams), 3))
    for i, (c, m) in enumerate(zip(cams, real)):
        if m is None:
            continue
        k = LONG / max(c["w"], c["h"]); h, w = m.shape; x, y, z = match.project(mid[ids], c); x, y = np.nan_to_num(x * k - .5, nan=-9), np.nan_to_num(y * k - .5, nan=-9); ok = (x >= 2) & (y >= 2) & (x < w - 2) & (y < h - 2); X, Y = np.where(ok, x, 0).astype(int), np.where(ok, y, 0).astype(int)
        tri = seen_as(V, F, c); hit = tri[Y, X]; to = c["t"] - mid[ids]; far = np.linalg.norm(to, axis=1); there = np.linalg.norm(mid[np.maximum(hit, 0)] - c["t"], axis=1)
        ok &= (hit >= 0) & (there > far * .985) & (cv2.erode(m.astype(np.uint8), np.ones((5, 5)))[Y, X] > 0); fit[i] = np.where(ok, np.maximum((n[ids] * to).sum(1) / far, .02), 0)
        im = match.photo(room, c); tone[i] = im[Y, X].mean(1); d, t2, _ = match.draw(V, F, U, tex, c); same = (t2 >= 0) & m & ~fresh[np.maximum(t2, 0)]      # each photo has its own light: bring it to the light of the model
        if same.sum() > 500:
            gain[i] = np.clip(np.median(d[same], 0) / np.maximum(np.median(im[same], 0), 1), .5, 2)
    tone *= gain.mean(1)[:, None]; good = fit > .4 * np.maximum(fit.max(0), 1e-9); which = np.full(len(ids), -1)                  # of the photos that look straight at it, the one in the middle, not the one with a shine
    for j in np.flatnonzero(good.any(0)):
        c_ = np.flatnonzero(good[:, j]); which[j] = c_[np.argsort(tone[c_, j])[(len(c_) - 1) // 2]]
    th, tw = tex.shape[:2]; row = tw // cell; tall = -(-len(ids) // row) * cell; more = np.zeros((tall, tw, 3), np.uint8); U = U.copy(); old = U[ids].copy(); U[..., 1] = 1 - (1 - U[..., 1]) * th / (th + tall)
    g = (np.arange(cell) - 1.5) / (cell - 4); gx, gy = np.meshgrid(g, g); corner = np.array([[1.5, 1.5], [cell - 2.5, 1.5], [1.5, cell - 2.5]]) + .5
    for i in np.unique(which):                             # corner 1 is at the left top of its tile, 2 to the right, 3 below
        j = np.flatnonzero(which == i); f = F[ids[j]]
        if i < 0:                                          # no photo sees it: its old colour stays
            uv = old[j].mean(1); col = tex[np.clip(((1 - uv[:, 1]) * th).astype(int), 0, th - 1), np.clip((uv[:, 0] * tw).astype(int), 0, tw - 1)]; tiles = np.broadcast_to(col[:, None, None], (len(j), cell, cell, 3))
        else:
            im = np.clip(match.photo(room, cams[i], LONG * 2) * gain[i], 0, 255).astype(np.uint8); k = LONG * 2 / max(cams[i]["w"], cams[i]["h"]); P = V[f][:, 0, None, None] + gx[None, ..., None] * (V[f][:, 1] - V[f][:, 0])[:, None, None] + gy[None, ..., None] * (V[f][:, 2] - V[f][:, 0])[:, None, None]
            x, y, _ = match.project(P.reshape(-1, 3), cams[i]); s = np.float32(x * k - .5).reshape(-1, cell), np.float32(y * k - .5).reshape(-1, cell); tiles = cv2.remap(im, *s, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE).reshape(len(j), cell, cell, 3) if len(s[0]) < 32000 else np.concatenate([cv2.remap(im, s[0][q:q + 32000], s[1][q:q + 32000], cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE) for q in range(0, len(s[0]), 32000)]).reshape(len(j), cell, cell, 3)
        for q, t in zip(j, tiles):
            a, b = q // row * cell, q % row * cell; more[a:a + cell, b:b + cell] = t
    a, b = np.arange(len(ids)) // row * cell, np.arange(len(ids)) % row * cell; U[ids] = np.stack([(b[:, None] + corner[:, 0]) / tw, 1 - (th + a[:, None] + corner[:, 1]) / (th + tall)], 2)
    return U, np.vstack([tex, more])


# ---------- both steps ----------
def remove(V, F, cams, real, floor):
    """The cut with its lids. Returns points, triangles, for each the old triangle (or -1 for a lid), and which triangles are changed."""
    P, stay, low = cut(V, F, cams, real, floor); T = F[stay]; old = np.flatnonzero(stay); high = floor[0]; tall = float(high[T].max())
    P, lid = lids(P, T, high < low + .04 * tall, .5 * tall); moved = np.zeros(len(P), bool); moved[:len(V)] = np.linalg.norm(P[:len(V)] - V, axis=1) > 1e-9
    return P, np.vstack([T, lid]), np.r_[old, np.full(len(lid), -1)], np.r_[moved[T].any(1), np.ones(len(lid), bool)]


def work(V, F, U, tex, cams, folder, room, floor):
    if floor is None:                                      # no ground in the model: everything is the object
        up = V[:, 1] - V[:, 1].min(); floor = (up + 1e3, 0.0)
    high, rough = floor; body = (high[F] > 2 * rough).all(1); cams = [cams[i] for i in match.spread(cams, 60)]; real = outlines(folder, cams, V, F, body); lost = [c["photo"] for c, r in zip(cams, real) if r is None]
    cams, real = [c for c, r in zip(cams, real) if r is not None], [r for r in real if r is not None]
    if len(cams) < 3:
        raise Problem("I found a clear outline in fewer than 3 photos, so there is no score. Use a calmer background behind the object.")
    judges = match.spread(cams, VIEWS); fold = lambda i: judges.index(i) % FOLDS; pool = ThreadPoolExecutor(3); first, skip = {}, {}
    def original(i):                                       # the ground is not counted, and the last mm over it neither
        t = seen_as(V, F, cams[i]); on = t >= 0; low = on & ~body[np.maximum(t, 0)]; return on & ~low, low & real[i]
    for i, (shape, s) in zip(judges, pool.map(original, judges)):
        skip[i] = s; first[i] = compare(shape, real[i], s)
    after = lambda made, ids: pool.map(lambda i: compare(seen_as(made[0], made[1], cams[i]) >= 0, real[i], skip[i]), ids); honest = []
    for k in range(FOLDS):
        out = [i for i in judges if fold(i) == k]
        if out:
            honest += after(remove(V, F, cams, [None if i in out else r for i, r in enumerate(real)], floor), out)
    made = remove(V, F, cams, real, floor); last = dict(zip(judges, after(made, judges))); mean = lambda x: [round(float(v), 1) for v in np.mean(list(x), 0)]
    before, now, fair = mean(first.values()), mean(last.values()), mean(honest); keep = fair[0] > before[0]
    P, T, old, fresh = made; uv = U[np.maximum(old, 0)]
    if keep:
        uv, pic = paint(P, T, fresh, uv, tex, cams, real, room)
    show = sorted(judges, key=lambda i: first[i][0]); show = [show[k] for k in np.unique(np.linspace(0, len(show) - 1, min(4, len(show))).astype(int))]      # from the worst to the best photo
    rows = [picture(cams[i], real[i], room, [(V, F[body], U[body], tex)] + ([(P, T, uv, pic)] if keep else [])) for i in show]
    return {"cut": (P, T, uv, pic) if keep else None, "picture": np.vstack(rows),
            "numbers": {"before": before, "after": now, "honest": fair, "photos": {cams[i]["photo"]: [round(v, 1) for v in (*first[i], *last[i])] for i in judges}, "no_outline": lost}}


def picture(cam, real, room, models, side=640):
    """One row: the photo, and each model in the same view. Red: too much. Blue: missing."""
    im = match.photo(room, cam); ys, xs = np.nonzero(real); k = int(max(np.ptp(xs), np.ptp(ys)) * 1.15); h, w = real.shape; cx, cy = (xs.min() + xs.max()) // 2, (ys.min() + ys.max()) // 2; k = min(k, w, h) if k > min(w, h) else k
    x0, y0 = int(np.clip(cx - k // 2, 0, w - k)), int(np.clip(cy - k // 2, 0, h - k)); part = lambda a: cv2.resize(a[y0:y0 + k, x0:x0 + k], (side, side), interpolation=cv2.INTER_AREA); row = [part(im)]
    for V, F, U, tex in models:
        d, tri, _ = match.draw(V, F, U, tex, cam); on = tri >= 0; a = np.full_like(im, 24); a[on] = d[on]; b = (im * .4).astype(np.uint8); b[on & real] = d[on & real]; b[on & ~real] = (255, 40, 40); b[real & ~on] = (30, 120, 255); row += [part(a), part(b)]
    return np.hstack(row)
