"""A 3D scan of a sculpture -> real size, standing on the ground -> GLB (Android, web), USDZ (iPhone) and a poster.
The scan is a normal .glb file, the kind that scan apps export: one object with one colour picture."""
import json, math, os, struct, tempfile
import cv2
import numpy as np

MAX_TRIANGLES, MAX_PX = 300_000, 4096
KIND = {5120: np.int8, 5121: np.uint8, 5122: np.int16, 5123: np.uint16, 5125: np.uint32, 5126: np.float32}
WIDE = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}


class Unreadable(Exception):
    pass


# ---------- reading the scan ----------
def read_glb(path):
    """Returns points, normals, uv, triangles, the colour picture (BGR), roughness and metalness."""
    raw = open(path, "rb").read()
    if raw[:4] != b"glTF":
        raise Unreadable("model.glb is not a GLB file. Export the scan as GLB.")
    size = struct.unpack_from("<I", raw, 12)[0]
    g, data = json.loads(raw[20:20 + size]), raw[28 + size:]
    packed = [e for e in g.get("extensionsRequired", []) if "draco" in e or "meshopt" in e or "quantization" in e or "basisu" in e]
    if packed:
        raise Unreadable("model.glb is compressed (" + ", ".join(packed) + "). Export it again without compression.")

    def view(i, start=0, count=None):
        v = g["bufferViews"][i]; a = v.get("byteOffset", 0) + start
        return data[a:v.get("byteOffset", 0) + v["byteLength"]] if count is None else data[a:a + count]

    def numbers(i):
        a = g["accessors"][i]; t = KIND[a["componentType"]]; n = WIDE[a["type"]]; row = np.dtype(t).itemsize * n
        step = g["bufferViews"][a["bufferView"]].get("byteStride") or row
        b = np.frombuffer(view(a["bufferView"], a.get("byteOffset", 0), step * (a["count"] - 1) + row), np.uint8)
        x = np.lib.stride_tricks.as_strided(b, (a["count"], row), (step, 1)).copy().view(t).reshape(a["count"], n)
        return x.astype(np.float64) / np.iinfo(t).max if a.get("normalized") else x

    def place(n):                                       # where a part stands
        if "matrix" in n:
            return np.array(n["matrix"], float).reshape(4, 4).T
        x, y, z, w = n.get("rotation", (0, 0, 0, 1)); m = np.eye(4)
        m[:3, :3] = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)], [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                              [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]]) * np.array(n.get("scale", (1, 1, 1)), float)
        m[:3, 3] = n.get("translation", (0, 0, 0))
        return m

    parts = []
    def walk(i, m):
        n = g["nodes"][i]; m = m @ place(n)
        if "mesh" in n:
            parts.extend((p, m) for p in g["meshes"][n["mesh"]]["primitives"])
        for c in n.get("children", []):
            walk(c, m)
    for i in g["scenes"][g.get("scene", 0)]["nodes"]:
        walk(i, np.eye(4))
    P, N, U, I, used, at = [], [], [], [], set(), 0
    for p, m in parts:
        a = p["attributes"]
        if p.get("mode", 4) != 4 or "TEXCOORD_0" not in a or "material" not in p:
            raise Unreadable("model.glb has a part without a colour picture. An iPhone would show it grey. Export the scan with its texture.")
        used.add(p["material"]); x = numbers(a["POSITION"]).astype(float)
        i = numbers(p["indices"]).reshape(-1, 3).astype(np.int64) if "indices" in p else np.arange(len(x)).reshape(-1, 3)
        flip = np.linalg.det(m[:3, :3]) < 0
        P.append(x @ m[:3, :3].T + m[:3, 3]); U.append(numbers(a["TEXCOORD_0"]).astype(float)); I.append((i[:, ::-1] if flip else i) + at); at += len(x)
        N.append(numbers(a["NORMAL"]).astype(float) @ np.linalg.inv(m[:3, :3]) if "NORMAL" in a else None)
    if len(used) != 1:
        raise Unreadable(f"model.glb must have one colour picture, and it has {len(used)}. Join them into one in the scan app.")
    mat = g["materials"][used.pop()].get("pbrMetallicRoughness", {})
    if "baseColorTexture" not in mat:
        raise Unreadable("model.glb has no colour picture. Export the scan with its texture.")
    pic = g["images"][g["textures"][mat["baseColorTexture"]["index"]]["source"]]
    color = cv2.imdecode(np.frombuffer(view(pic["bufferView"]), np.uint8), cv2.IMREAD_COLOR) if "bufferView" in pic else None
    if color is None:
        raise Unreadable("the colour picture in model.glb cannot be opened. Export it with a JPG or PNG texture inside.")
    P, U, I = np.concatenate(P), np.concatenate(U), np.concatenate(I)
    if len(I) > MAX_TRIANGLES:
        raise Unreadable(f"model.glb is too heavy for phones ({len(I):,} triangles). Export it with less than {MAX_TRIANGLES:,}.")
    if any(n is None for n in N):
        f = np.cross(P[I[:, 1]] - P[I[:, 0]], P[I[:, 2]] - P[I[:, 0]])
        N = [np.stack([sum(np.bincount(I[:, q], f[:, d], len(P)) for q in range(3)) for d in range(3)], 1)]
    N = np.concatenate(N); N /= np.maximum(np.linalg.norm(N, axis=1, keepdims=True), 1e-12)
    # without a texture for it, glTF's own defaults would be full metal, which is never right for a scan
    return P, N, U, I, color, float(mat.get("roughnessFactor", .6)), float(mat.get("metallicFactor", 0)) if "metallicRoughnessTexture" not in mat else 0.0


def stand(P, N, height_cm, turn):
    """Real size, its good side to the front (+Z), standing on the ground at the middle."""
    a = math.radians(turn); c, s = math.cos(a), math.sin(a)
    m = np.array([[c, 0, -s], [0, 1, 0], [s, 0, c]])
    P, N = P @ m.T, N @ m.T
    lo, hi = P.min(0), P.max(0)
    return (P - [(lo[0] + hi[0]) / 2, lo[1], (lo[2] + hi[2]) / 2]) * (height_cm / 100 / (hi[1] - lo[1])), N


# ---------- writing ----------
def write_glb(path, P, N, U, I, color, rough, metal):
    parts = [P.astype("<f4"), N.astype("<f4"), U.astype("<f4"), I.astype("<u4").ravel()]
    blobs, views, at = [x.tobytes() for x in parts] + [color], [], 0
    for k, b in enumerate(blobs):
        views.append({"buffer": 0, "byteOffset": at, "byteLength": len(b), **({"target": 34963 if k == 3 else 34962} if k < 4 else {})}); at += len(b) + -len(b) % 4
    data = b"".join(b + b"\0" * (-len(b) % 4) for b in blobs)
    acc = [{"bufferView": k, "componentType": 5125 if k == 3 else 5126, "count": len(parts[k]), "type": t} for k, t in enumerate(("VEC3", "VEC3", "VEC2", "SCALAR"))]
    acc[0].update(min=parts[0].min(0).tolist(), max=parts[0].max(0).tolist())
    J = {"asset": {"version": "2.0", "generator": "art-ar engine"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"name": "Sculpture", "mesh": 0}],
         "meshes": [{"primitives": [{"attributes": {"POSITION": 0, "NORMAL": 1, "TEXCOORD_0": 2}, "indices": 3, "material": 0}]}],
         "materials": [{"name": "Surface", "pbrMetallicRoughness": {"baseColorTexture": {"index": 0}, "metallicFactor": metal, "roughnessFactor": rough}}],
         "textures": [{"source": 0, "sampler": 0}], "samplers": [{"magFilter": 9729, "minFilter": 9987}], "images": [{"bufferView": 4, "mimeType": "image/jpeg"}],
         "accessors": acc, "bufferViews": views, "buffers": [{"byteLength": len(data)}]}
    js = json.dumps(J, separators=(",", ":")).encode(); js += b" " * (-len(js) % 4)
    with open(path, "wb") as f:
        f.write(struct.pack("<III", 0x46546C67, 2, 28 + len(js) + len(data)) + struct.pack("<II", len(js), 0x4E4F534A) + js + struct.pack("<II", len(data), 0x004E4942) + data)


def write_usdz(path, P, N, U, I, color, rough, metal):
    """iPhone file. A sculpture stands on a table or the floor: horizontal anchoring, and no turning like a painting needs."""
    from pxr import Gf, Sdf, Usd, UsdGeom, UsdShade, UsdUtils, Vt
    path = os.path.abspath(path)
    with tempfile.TemporaryDirectory() as tmp:
        open(os.path.join(tmp, "color.jpg"), "wb").write(color)
        st = Usd.Stage.CreateNew(os.path.join(tmp, "sculpture.usdc"))
        UsdGeom.SetStageUpAxis(st, UsdGeom.Tokens.y); UsdGeom.SetStageMetersPerUnit(st, 1.0)
        root = UsdGeom.Xform.Define(st, "/Root"); st.SetDefaultPrim(root.GetPrim())
        root.GetPrim().AddAppliedSchema("Preliminary_AnchoringAPI")
        for name, val in (("preliminary:anchoring:type", "plane"), ("preliminary:planeAnchoring:alignment", "horizontal")):
            root.GetPrim().CreateAttribute(name, Sdf.ValueTypeNames.Token, False, Sdf.VariabilityUniform).Set(val)
        T, base = Sdf.ValueTypeNames, "/Root/Materials/Surface"
        m = UsdShade.Material.Define(st, base); s = UsdShade.Shader.Define(st, base + "/Surface"); s.CreateIdAttr("UsdPreviewSurface")
        m.CreateSurfaceOutput().ConnectToSource(s.ConnectableAPI(), "surface")
        rd = UsdShade.Shader.Define(st, base + "/UV"); rd.CreateIdAttr("UsdPrimvarReader_float2")
        rd.CreateInput("varname", T.String).Set("st"); rd.CreateOutput("result", T.Float2)
        t = UsdShade.Shader.Define(st, base + "/Color"); t.CreateIdAttr("UsdUVTexture")
        t.CreateInput("file", T.Asset).Set(Sdf.AssetPath("color.jpg")); t.CreateInput("sourceColorSpace", T.Token).Set("sRGB")
        t.CreateInput("st", T.Float2).ConnectToSource(rd.ConnectableAPI(), "result"); t.CreateOutput("rgb", T.Float3)
        for w in ("wrapS", "wrapT"): t.CreateInput(w, T.Token).Set("repeat")
        s.CreateInput("diffuseColor", T.Color3f).ConnectToSource(t.ConnectableAPI(), "rgb")
        s.CreateInput("roughness", T.Float).Set(rough); s.CreateInput("metallic", T.Float).Set(metal)
        g = UsdGeom.Mesh.Define(st, "/Root/Sculpture")
        pts = Vt.Vec3fArray.FromNumpy(P.astype(np.float32))
        g.CreatePointsAttr(pts); g.CreateExtentAttr(UsdGeom.PointBased.ComputeExtent(pts))
        g.CreateFaceVertexCountsAttr(Vt.IntArray.FromNumpy(np.full(len(I), 3, np.int32))); g.CreateFaceVertexIndicesAttr(Vt.IntArray.FromNumpy(I.astype(np.int32).ravel()))
        g.CreateSubdivisionSchemeAttr(UsdGeom.Tokens.none)
        g.CreateNormalsAttr(Vt.Vec3fArray.FromNumpy(N.astype(np.float32))); g.SetNormalsInterpolation(UsdGeom.Tokens.vertex)
        UsdGeom.PrimvarsAPI(g).CreatePrimvar("st", T.TexCoord2fArray, UsdGeom.Tokens.vertex).Set(Vt.Vec2fArray.FromNumpy(np.c_[U[:, 0], 1 - U[:, 1]].astype(np.float32)))
        UsdShade.MaterialBindingAPI.Apply(g.GetPrim()).Bind(m)
        st.GetRootLayer().Save()
        here = os.getcwd()
        try:
            os.chdir(tmp)
            if os.path.exists(path): os.remove(path)
            if not UsdUtils.CreateNewUsdzPackage(Sdf.AssetPath("sculpture.usdc"), path):
                raise RuntimeError("could not write the iPhone file")
        finally:
            os.chdir(here)


def poster(P, N, U, I, color, px=900, angle=0., clear=False):
    """A lit picture of the front, on the dark of the page. Drawn as many small dots, the nearest one wins.
    angle: turned by so many degrees. clear: no background, and the light of a bright room, for the wall on the home page."""
    big, tilt = px * 3 // 2, math.radians(10)
    lo, hi = P.min(0), P.max(0); k = .84 * big / max(hi[0] - lo[0], hi[1] - lo[1]) if not clear else .97 * big / (2 * np.hypot(P[:, 0], P[:, 2]).max()); mid = np.array([0, (hi[1] - lo[1]) / 2, 0])
    turn = np.array([[1, 0, 0], [0, math.cos(tilt), -math.sin(tilt)], [0, math.sin(tilt), math.cos(tilt)]])
    if angle:
        c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle)); turn = turn @ np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])
    q, n = (P - mid) @ turn.T * k, N @ turn.T
    edge = np.linalg.norm(np.stack([q[I[:, 1]] - q[I[:, 0]], q[I[:, 2]] - q[I[:, 1]], q[I[:, 0]] - q[I[:, 2]]]), axis=2).max(0)
    depth, tri, bar = np.full(big * big, -1e9), np.zeros(big * big, np.int64), np.zeros((big * big, 3), np.float32)
    steps = np.maximum(1, np.ceil(edge * 1.2)).astype(int); steps = 2 ** np.ceil(np.log2(steps)).astype(int)
    for s in np.unique(steps):
        a, b = np.meshgrid(np.arange(s + 1), np.arange(s + 1)); keep = a + b <= s; w = np.stack([a[keep], b[keep], s - a[keep] - b[keep]], 1) / s
        which = np.flatnonzero(steps == s); block = max(1, 2_000_000 // len(w))
        for at in range(0, len(which), block):
            f = which[at:at + block]; p = np.einsum("wc,fcd->fwd", w, q[I[f]]).reshape(-1, 3)
            x, y = np.round(p[:, 0] + big / 2).astype(int), np.round(big / 2 - p[:, 1]).astype(int); ok = (x >= 0) & (x < big) & (y >= 0) & (y < big)
            spot, z = (y * big + x)[ok], p[ok, 2]; o = np.argsort(z, kind="stable"); spot, z = spot[o], z[o]
            better = z > depth[spot]; ids = np.flatnonzero(ok)[o][better]; spot = spot[better]
            depth[spot] = z[better]; tri[spot] = f[ids // len(w)]; bar[spot] = w[ids % len(w)]
    seen = np.flatnonzero(depth > -1e8); t, w = I[tri[seen]], bar[seen][..., None]
    uv, nn = (U[t] * w).sum(1) % 1, (n[t] * w).sum(1); nn /= np.maximum(np.linalg.norm(nn, axis=1, keepdims=True), 1e-9)
    h, wd = color.shape[:2]; c = (color[(uv[:, 1] * (h - 1)).astype(int), (uv[:, 0] * (wd - 1)).astype(int)] / 255.0) ** 2.2
    lamp = np.array([-.45, .6, .66]); lit = np.maximum(nn @ lamp, 0)[:, None]; half = lamp + [0, 0, 1]; shine = np.maximum(nn @ (half / np.linalg.norm(half)), 0)[:, None] ** 60 * .25
    img = np.tile(np.array([9, 10, 11], np.float32) / 255, (big * big, 1)); img[seen] = np.clip(c * (.1 + 1.25 * lit) + shine, 0, 1) ** (1 / 2.2)
    if clear:
        up = nn[:, 1:2] * .5 + .5; img[:] = 0; img[seen] = np.clip(c * (.36 + .4 * up + .72 * lit) + shine, 0, 1) ** (1 / 2.2)
        a = np.zeros((big * big, 1), np.float32); a[seen] = 1; small = cv2.resize(np.concatenate([img, a], 1).reshape(big, big, 4), (px, px), interpolation=cv2.INTER_AREA)
        small[..., :3] /= np.maximum(small[..., 3:], 1e-4); return (np.clip(small, 0, 1) * 255).astype(np.uint8)
    return cv2.resize((img.reshape(big, big, 3) * 255).astype(np.uint8), (px, px), interpolation=cv2.INTER_AREA)


def walk(P, N, U, I, color, px=460):
    """24 pictures without background, 6 in a row, from 57.5 degrees on one side to 57.5 on the other: the sculpture as you walk past it."""
    pics = [poster(P, N, U, I, color, px, a, True) for a in np.linspace(-57.5, 57.5, 24)]
    rows = np.flatnonzero(np.max([p[..., 3].max(1) for p in pics], 0) > 8); pics = [p[rows[0]:rows[-1] + 1] for p in pics]
    return np.vstack([np.hstack(pics[r:r + 6]) for r in range(0, 24, 6)])


def make(src, info, out):
    """Writes model.glb, model.usdz, poster.jpg and walk.webp. Returns the real size in cm: length, depth, height."""
    P, N, U, I, color, rough, metal = read_glb(src)
    P, N = stand(P, N, info["height_cm"], info["turn"])
    if max(color.shape[:2]) > MAX_PX:
        s = MAX_PX / max(color.shape[:2]); color = cv2.resize(color, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    pic = cv2.imencode(".jpg", color, [cv2.IMWRITE_JPEG_QUALITY, 90])[1].tobytes()
    write_glb(os.path.join(out, "model.glb"), P, N, U, I, pic, rough, metal)
    write_usdz(os.path.join(out, "model.usdz"), P, N, U, I, pic, rough, metal)
    cv2.imwrite(os.path.join(out, "poster.jpg"), poster(P, N, U, I, color), [cv2.IMWRITE_JPEG_QUALITY, 86])
    cv2.imwrite(os.path.join(out, "walk.webp"), walk(P, N, U, I, color), [cv2.IMWRITE_WEBP_QUALITY, 82])
    sides = cv2.minAreaRect((P[:, [0, 2]] * 100).astype(np.float32))[1]      # its own length and depth, however it is turned
    return [round(max(sides), 1), round(min(sides), 1), round(float(P[:, 1].max()) * 100, 1)]
