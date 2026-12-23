"""Photos -> relief maps -> true-size painting -> GLB (Android, web) and USDZ (iPhone)."""
import json, math, os, struct, tempfile
import cv2
import numpy as np
from PIL import Image, ImageOps

try:
    import pillow_heif
    pillow_heif.register_heif_opener()      # iPhone .heic photos
except ImportError:
    pass

COLOR_PX, NORMAL_PX, ROUGH_PX = 3072, 1536, 512   # the photo is never enlarged
GLOW = 0.14                                  # keeps colours readable in dark rooms
FRAMES = {"black": (.02, .02, .02), "white": (.85, .85, .83), "wood": (.32, .17, .08)}


# ---------- photos ----------
def load(path):
    im = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
    return cv2.cvtColor(np.asarray(im), cv2.COLOR_RGB2BGR)


def fit(img, w_cm, h_cm, px):
    k = px / max(w_cm, h_cm)
    size = (max(1, round(w_cm * k)), max(1, round(h_cm * k)))
    return cv2.resize(img, size, interpolation=cv2.INTER_AREA if img.shape[1] > size[0] else cv2.INTER_CUBIC)


def gray(img):
    return cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)


def align(img, ref):
    """Line a side-light photo up with the front photo. None if they do not match."""
    s = min(1.0, 1800 / max(img.shape[:2]))
    small = cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    sift, eq = cv2.SIFT_create(8000), cv2.createCLAHE(3.0, (8, 8)).apply
    for blur in (1.2, 3.0, 5.0):                    # more blur: paint shapes count more than lamp shadows
        prep = lambda x: eq(cv2.GaussianBlur(gray(x), (0, 0), blur))
        (ka, da), (kb, db) = sift.detectAndCompute(prep(small), None), sift.detectAndCompute(prep(ref), None)
        if da is None or db is None or len(kb) < 2:
            continue
        good = [p[0] for p in cv2.FlannBasedMatcher(dict(algorithm=1, trees=5), dict(checks=80)).knnMatch(da, db, k=2)
                if len(p) == 2 and p[0].distance < .8 * p[1].distance]
        if len(good) < 15:
            continue
        H, mask = cv2.findHomography(np.float32([ka[m.queryIdx].pt for m in good]),
                                     np.float32([kb[m.trainIdx].pt for m in good]), cv2.RANSAC, 4)
        if H is None or mask.sum() < max(15, .15 * len(good)):
            continue
        # the matched points must cover the painting, not one corner of it
        spots = np.float32([kb[m.trainIdx].pt for m, k in zip(good, mask.ravel()) if k])
        if min(np.ptp(spots[:, 0]) / ref.shape[1], np.ptp(spots[:, 1]) / ref.shape[0]) < .4:
            continue
        return cv2.warpPerspective(small, H, (ref.shape[1], ref.shape[0]), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    return None


def to_normal(nx, ny):
    n = np.dstack([nx, ny, np.ones_like(nx)]).astype(np.float32)
    n /= np.linalg.norm(n, axis=2, keepdims=True)
    return cv2.cvtColor(((n * .5 + .5) * 255).astype(np.uint8), cv2.COLOR_RGB2BGR)


def relief_from_light(front, sides):
    """Real relief: compares photos lit from left/right and top/bottom."""
    got = {}
    for name, img in sides.items():
        a = align(img, front)
        if a is None:
            return None, name
        got[name] = gray(a).astype(np.float32) + 4

    def slope(a, b):
        d = (a - b) / (a + b)
        d -= cv2.GaussianBlur(d, (0, 0), front.shape[1] / 14)      # removes uneven lamp light
        return np.clip(cv2.GaussianBlur(d, (0, 0), .8) * 2.0, -1.5, 1.5)
    return to_normal(slope(got["right"], got["left"]), slope(got["top"], got["bottom"])), None


def relief_from_photo(front):
    """Estimated relief from one photo: brush strokes and canvas grain."""
    g = gray(front).astype(np.float32) / 255
    h = cv2.GaussianBlur(g - cv2.GaussianBlur(g, (0, 0), 14), (0, 0), 1.1) + .2 * (g - cv2.GaussianBlur(g, (0, 0), 2.2))
    return to_normal(-cv2.Sobel(h, cv2.CV_32F, 1, 0) * 1.25, cv2.Sobel(h, cv2.CV_32F, 0, 1) * 1.25)


def roughness(front):
    hsv = cv2.cvtColor(front, cv2.COLOR_BGR2HSV).astype(np.float32) / 255
    paint = cv2.GaussianBlur(np.clip((1 - hsv[..., 2]) * .6 + hsv[..., 1] * .6, 0, 1), (0, 0), 2)
    return (np.clip(.88 - .38 * paint, .45, .9) * 255).astype(np.uint8)


# ---------- shape, in metres: x right, y up, z out of the wall, back at z=0 ----------
class Mesh:
    def __init__(self, name, mat):
        self.name, self.mat, self.p, self.n, self.uv, self.i = name, mat, [], [], [], []

    def quad(self, pts, normals, uvs=None):
        b = len(self.p)
        a, c, d = (np.array(pts[k], float) for k in (0, 1, 2))
        flip = np.dot(np.cross(c - a, d - a), np.mean(normals, axis=0)) < 0
        self.p += pts; self.n += normals; self.uv += uvs or [(0, 0)] * 4
        t = [b, b + 1, b + 2, b, b + 2, b + 3]
        self.i += t[::-1] if flip else t

    def box(self, x0, x1, y0, y1, z0, z1):
        for n, pts in [((0, 0, 1), [(x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]),
                       ((0, 0, -1), [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0)]),
                       ((1, 0, 0), [(x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1)]),
                       ((-1, 0, 0), [(x0, y0, z0), (x0, y1, z0), (x0, y1, z1), (x0, y0, z1)]),
                       ((0, 1, 0), [(x0, y1, z0), (x1, y1, z0), (x1, y1, z1), (x0, y1, z1)]),
                       ((0, -1, 0), [(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)])]:
            self.quad(pts, [n] * 4)

    def ring(self, a, b, r0, r1, z0, z1, seg=128, uv=None):
        """Band around the middle. a, b: half width and half height. r: extra radius at each edge."""
        for k in range(seg):
            pts, nor, uvs = [], [], []
            for t, (r, z) in ((k, (r0, z0)), (k + 1, (r0, z0)), (k + 1, (r1, z1)), (k, (r1, z1))):
                c, s = math.cos(2 * math.pi * t / seg), math.sin(2 * math.pi * t / seg)
                x, y = (a + r) * c, (b + r) * s
                pts.append((x, y, z))
                if z0 == z1:
                    nor.append((0, 0, 1 if uv != "back" else -1))
                else:
                    m = np.array([c * (b + r), s * (a + r)]); m /= np.linalg.norm(m)
                    if uv == "in":
                        m = -m
                    nor.append((float(m[0]), float(m[1]), 0))
                uvs.append((.5 + x / (2 * a), .5 - y / (2 * b)))
            self.quad(pts, nor, uvs if uv == "face" else None)


# Cross-section of a carved frame: (how far in from the edge, height), as parts of its width and depth
PROFILE = [(0, .84), (.07, .97), (.2, 1), (.42, .95), (.6, .82), (.7, .7), (.8, .74), (.9, .74), (1, .62)]


def build_own_frame(w_cm, h_cm, depth_cm, frame_cm):
    """A painting whose own frame is in the photo: the frame is raised and the canvas sits inside it."""
    W, H, D = w_cm / 100, h_cm / 100, depth_cm / 100
    l, t, r, b = (v / 100 for v in frame_cm)
    m = Mesh("Painting", "paint")
    uv = lambda x, y: (x / W + .5, .5 - y / H)
    def corners(k):                                     # rectangle at part k of the way in: BL BR TR TL
        x0, x1, y0, y1 = -W / 2 + l * k, W / 2 - r * k, -H / 2 + b * k, H / 2 - t * k
        return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    out = [(0, -1), (1, 0), (0, 1), (-1, 0)]            # which way each side faces: bottom right top left
    width = [b, r, t, l]
    def tilt(i, side):                                  # smooth light across the carved profile
        a, c = PROFILE[max(i - 1, 0)], PROFILE[min(i + 1, len(PROFILE) - 1)]
        g = (c[1] - a[1]) * D / ((c[0] - a[0]) * width[side])
        v = np.array([out[side][0] * g, out[side][1] * g, 1.0])
        return tuple(float(q) for q in v / np.linalg.norm(v))
    for i in range(len(PROFILE) - 1):
        (k0, z0), (k1, z1) = PROFILE[i], PROFILE[i + 1]
        A, B = corners(k0), corners(k1)
        for s in range(4):
            q = [A[s], A[(s + 1) % 4], B[(s + 1) % 4], B[s]]
            z = [z0 * D, z0 * D, z1 * D, z1 * D]
            m.quad([(*xy, zz) for xy, zz in zip(q, z)], [tilt(i, s)] * 2 + [tilt(i + 1, s)] * 2, [uv(*xy) for xy in q])
    canvas, lip, edge = .3 * D, PROFILE[-1][1] * D, PROFILE[0][1] * D
    I, near, A, inside = corners(1), corners(.8), corners(0), corners(.4)   # the paint is mirrored over each edge
    m.quad([(*xy, canvas) for xy in I], [(0, 0, 1)] * 4, [uv(*xy) for xy in I])
    for s in range(4):
        n = (s + 1) % 4
        m.quad([(*I[s], canvas), (*I[n], canvas), (*I[n], lip), (*I[s], lip)], [(-out[s][0], -out[s][1], 0)] * 4,
               [uv(*near[s]), uv(*near[n]), uv(*I[n]), uv(*I[s])])
        m.quad([(*A[s], 0), (*A[n], 0), (*A[n], edge), (*A[s], edge)], [(*out[s], 0)] * 4,
               [uv(*inside[s]), uv(*inside[n]), uv(*A[n]), uv(*A[s])])
    back = Mesh("Back", "canvas")
    back.quad([(*xy, 0) for xy in A], [(0, 0, -1)] * 4)
    return [m, back]


def build(w_cm, h_cm, depth_cm, shape, frame):
    a, b, d = w_cm / 200, h_cm / 200, depth_cm / 100
    z0 = .01 if frame != "none" else 0.0
    z1, bar, gap = z0 + d, .03, .012
    face, body, fr = Mesh("Painting", "paint"), Mesh("Canvas", "canvas"), Mesh("Frame", "frame")
    if shape == "round":
        face.ring(a, b, -min(a, b) * .9999, 0, z1, z1, uv="face")
        body.ring(a, b, 0, 0, z0, z1); body.ring(a, b, -min(a, b) * .9999, 0, z0, z0, uv="back")
        if frame != "none":
            g, o, t = gap, gap + bar, z1 + .005
            fr.ring(a, b, o, o, 0, t); fr.ring(a, b, g, g, .006, t, uv="in"); fr.ring(a, b, g, o, t, t)
            fr.ring(a, b, -min(a, b) * .9999, g, .006, .006); fr.ring(a, b, -min(a, b) * .9999, o, 0, 0, uv="back")
    else:
        face.quad([(-a, -b, z1), (a, -b, z1), (a, b, z1), (-a, b, z1)], [(0, 0, 1)] * 4, [(0, 1), (1, 1), (1, 0), (0, 0)])
        body.box(-a, a, -b, b, z0, z1 - .0005)
        if frame != "none":
            X, Y, t = a + gap + bar, b + gap + bar, z1 + .005
            fr.box(-X, X, -Y, Y, 0, .006)
            fr.box(-X, X, Y - bar, Y, 0, t); fr.box(-X, X, -Y, -Y + bar, 0, t)
            fr.box(X - bar, X, -Y + bar, Y - bar, 0, t); fr.box(-X, -X + bar, -Y + bar, Y - bar, 0, t)
    return [m for m in (face, body, fr) if m.i]


# ---------- GLB ----------
def write_glb(path, meshes, tex, frame):
    binc = bytearray()
    J = {"asset": {"version": "2.0", "generator": "art-ar engine"}, "scene": 0, "scenes": [{"nodes": []}], "nodes": [], "meshes": [],
         "materials": [], "textures": [], "images": [], "samplers": [{"magFilter": 9729, "minFilter": 9987, "wrapS": 33071, "wrapT": 33071}],
         "accessors": [], "bufferViews": [], "buffers": []}

    def view(data, target=None):
        while len(binc) % 4: binc.append(0)
        v = {"buffer": 0, "byteOffset": len(binc), "byteLength": len(data)}
        if target: v["target"] = target
        binc.extend(data); J["bufferViews"].append(v)
        return len(J["bufferViews"]) - 1

    def acc(arr, typ, index=False, mm=False):
        x = np.asarray(arr, np.uint16 if index else np.float32)
        d = {"bufferView": view(x.tobytes(), 34963 if index else 34962), "componentType": 5123 if index else 5126, "count": len(x), "type": typ}
        if mm: d["min"], d["max"] = x.min(0).tolist(), x.max(0).tolist()
        J["accessors"].append(d)
        return len(J["accessors"]) - 1

    for k in ("color", "rough", "normal"):
        J["images"].append({"bufferView": view(tex[k]), "mimeType": "image/jpeg"})
        J["textures"].append({"source": len(J["images"]) - 1, "sampler": 0})
    mats = {"paint": {"name": "Paint", "pbrMetallicRoughness": {"baseColorTexture": {"index": 0}, "metallicRoughnessTexture": {"index": 1}, "metallicFactor": 0, "roughnessFactor": 1},
                      "normalTexture": {"index": 2}, "emissiveTexture": {"index": 0}, "emissiveFactor": [GLOW] * 3},
            "canvas": {"name": "Canvas", "pbrMetallicRoughness": {"baseColorFactor": [.92, .91, .89, 1], "metallicFactor": 0, "roughnessFactor": .95}},
            "frame": {"name": "Frame", "pbrMetallicRoughness": {"baseColorFactor": [*FRAMES.get(frame, (0, 0, 0)), 1], "metallicFactor": 0, "roughnessFactor": .75}}}
    for k, m in enumerate(meshes):
        J["materials"].append(mats[m.mat])
        J["meshes"].append({"name": m.name, "primitives": [{"attributes": {"POSITION": acc(m.p, "VEC3", mm=True), "NORMAL": acc(m.n, "VEC3"), "TEXCOORD_0": acc(m.uv, "VEC2")},
                                                             "indices": acc(m.i, "SCALAR", index=True), "material": k}]})
        J["nodes"].append({"name": m.name, "mesh": k}); J["scenes"][0]["nodes"].append(k)
    while len(binc) % 4: binc.append(0)
    J["buffers"] = [{"byteLength": len(binc)}]
    js = json.dumps(J, separators=(",", ":")).encode(); js += b" " * (-len(js) % 4)
    with open(path, "wb") as f:
        f.write(struct.pack("<III", 0x46546C67, 2, 28 + len(js) + len(binc)) + struct.pack("<II", len(js), 0x4E4F534A) + js
                + struct.pack("<II", len(binc), 0x004E4942) + bytes(binc))


# ---------- USDZ ----------
def write_usdz(path, meshes, tex, frame):
    """iPhone file. Quick Look lays +Y along the wall's normal and -Z up the wall, so the painting
    is turned to match. subdivisionScheme must be none, or newer iPhones round a flat painting off."""
    from pxr import Gf, Sdf, Usd, UsdGeom, UsdShade, UsdUtils, Vt
    path = os.path.abspath(path)
    with tempfile.TemporaryDirectory() as tmp:
        for k in ("color", "rough_gray", "normal"):
            open(os.path.join(tmp, k + ".jpg"), "wb").write(tex[k])
        st = Usd.Stage.CreateNew(os.path.join(tmp, "painting.usdc"))
        UsdGeom.SetStageUpAxis(st, UsdGeom.Tokens.y); UsdGeom.SetStageMetersPerUnit(st, 1.0)
        root = UsdGeom.Xform.Define(st, "/Root"); st.SetDefaultPrim(root.GetPrim())
        root.GetPrim().AddAppliedSchema("Preliminary_AnchoringAPI")
        for name, val in (("preliminary:anchoring:type", "plane"), ("preliminary:planeAnchoring:alignment", "vertical")):
            root.GetPrim().CreateAttribute(name, Sdf.ValueTypeNames.Token, False, Sdf.VariabilityUniform).Set(val)

        def material(kind):
            m = UsdShade.Material.Define(st, f"/Root/Materials/{kind}")
            s = UsdShade.Shader.Define(st, f"/Root/Materials/{kind}/Surface"); s.CreateIdAttr("UsdPreviewSurface")
            m.CreateSurfaceOutput().ConnectToSource(s.ConnectableAPI(), "surface")
            s.CreateInput("metallic", Sdf.ValueTypeNames.Float).Set(0.0)
            if kind != "paint":
                col = (.92, .91, .89) if kind == "canvas" else FRAMES[frame]
                s.CreateInput("diffuseColor", Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(*col))
                s.CreateInput("roughness", Sdf.ValueTypeNames.Float).Set(.95 if kind == "canvas" else .75)
                return m
            rd = UsdShade.Shader.Define(st, f"/Root/Materials/{kind}/UV"); rd.CreateIdAttr("UsdPrimvarReader_float2")
            rd.CreateInput("varname", Sdf.ValueTypeNames.String).Set("st")
            rd.CreateOutput("result", Sdf.ValueTypeNames.Float2)

            def texture(name, file, space, scale=None, bias=None):
                t = UsdShade.Shader.Define(st, f"/Root/Materials/{kind}/{name}"); t.CreateIdAttr("UsdUVTexture")
                t.CreateInput("file", Sdf.ValueTypeNames.Asset).Set(Sdf.AssetPath(file))
                t.CreateInput("st", Sdf.ValueTypeNames.Float2).ConnectToSource(rd.ConnectableAPI(), "result")
                t.CreateInput("sourceColorSpace", Sdf.ValueTypeNames.Token).Set(space)
                for w in ("wrapS", "wrapT"): t.CreateInput(w, Sdf.ValueTypeNames.Token).Set("clamp")
                if scale: t.CreateInput("scale", Sdf.ValueTypeNames.Float4).Set(Gf.Vec4f(*scale))
                if bias: t.CreateInput("bias", Sdf.ValueTypeNames.Float4).Set(Gf.Vec4f(*bias))
                t.CreateOutput("rgb", Sdf.ValueTypeNames.Float3); t.CreateOutput("r", Sdf.ValueTypeNames.Float)
                return t.ConnectableAPI()
            s.CreateInput("diffuseColor", Sdf.ValueTypeNames.Color3f).ConnectToSource(texture("Color", "color.jpg", "sRGB"), "rgb")
            s.CreateInput("emissiveColor", Sdf.ValueTypeNames.Color3f).ConnectToSource(texture("Glow", "color.jpg", "sRGB", (GLOW, GLOW, GLOW, 1)), "rgb")
            s.CreateInput("roughness", Sdf.ValueTypeNames.Float).ConnectToSource(texture("Rough", "rough_gray.jpg", "raw"), "r")
            s.CreateInput("normal", Sdf.ValueTypeNames.Normal3f).ConnectToSource(texture("Normal", "normal.jpg", "raw", (2, 2, 2, 1), (-1, -1, -1, 0)), "rgb")
            return m

        turn = lambda v: Gf.Vec3f(float(v[0]), float(v[2]), float(-v[1]))
        for m in meshes:
            g = UsdGeom.Mesh.Define(st, f"/Root/{m.name}")
            pts = Vt.Vec3fArray([turn(p) for p in m.p])
            g.CreatePointsAttr(pts); g.CreateExtentAttr(UsdGeom.PointBased.ComputeExtent(pts))
            g.CreateFaceVertexCountsAttr([3] * (len(m.i) // 3)); g.CreateFaceVertexIndicesAttr([int(i) for i in m.i])
            g.CreateSubdivisionSchemeAttr(UsdGeom.Tokens.none)
            g.CreateNormalsAttr(Vt.Vec3fArray([turn(n) for n in m.n])); g.SetNormalsInterpolation(UsdGeom.Tokens.vertex)
            UsdGeom.PrimvarsAPI(g).CreatePrimvar("st", Sdf.ValueTypeNames.TexCoord2fArray, UsdGeom.Tokens.vertex).Set(
                Vt.Vec2fArray([Gf.Vec2f(float(u), float(1 - v)) for u, v in m.uv]))
            UsdShade.MaterialBindingAPI.Apply(g.GetPrim()).Bind(material(m.mat))
        st.GetRootLayer().Save()
        here = os.getcwd()
        try:
            os.chdir(tmp)
            if os.path.exists(path): os.remove(path)
            if not UsdUtils.CreateNewUsdzPackage(Sdf.AssetPath("painting.usdc"), path):
                raise RuntimeError("could not write the iPhone file")
        finally:
            os.chdir(here)


def jpg(img, q):
    return cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, q])[1].tobytes()


def make(front, sides, info, out):
    """Writes model.glb, model.usdz and poster.jpg. Returns a note on how the relief was made."""
    w, h = info["width_cm"], info["height_cm"]
    big = max(1024, min(COLOR_PX, max(front.shape[:2])))
    color, ref = fit(front, w, h, big), fit(front, w, h, NORMAL_PX)
    normal, note = None, "relief estimated from one photo"
    if len(sides) == 4:
        normal, bad = relief_from_light(ref, sides)
        note = "real relief from the 4 side-light photos" if normal is not None else \
            f"the light-{bad} photo does not match the front photo, so the relief was estimated from one photo"
    if normal is None:
        normal = relief_from_photo(ref)
    r = roughness(fit(front, w, h, ROUGH_PX)); z = np.zeros_like(r)
    tex = {"color": jpg(color, 88), "normal": jpg(normal, 88), "rough": jpg(cv2.merge([z, r, z]), 85), "rough_gray": jpg(cv2.merge([r, r, r]), 85)}
    meshes = build_own_frame(w, h, info["depth_cm"], info["frame_cm"]) if info["frame"] == "own" else build(w, h, info["depth_cm"], info["shape"], info["frame"])
    write_glb(os.path.join(out, "model.glb"), meshes, tex, info["frame"])
    write_usdz(os.path.join(out, "model.usdz"), meshes, tex, info["frame"])
    open(os.path.join(out, "poster.jpg"), "wb").write(jpg(fit(front, w, h, 900), 82))
    return note
