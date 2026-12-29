// The sculpture on its page: it stands on a table in the warm room, and one lamp lights it, with a real shadow.
// A sideways drag turns it. light.js moves the lamp ("Touch the light") and calls the function that sculpture() gives back.
// The shape and the colours come from model.glb, the same file the 3D view uses. 1 = the height of the sculpture.
const VERT = `#version 300 es
in vec3 p, n; in vec2 t; uniform mat4 cam, sun; uniform mat3 turn; out vec3 at, nor; out vec2 uv; out vec4 sp;
void main() { at = turn * p; nor = turn * n; uv = t; sp = sun * vec4(at + normalize(nor) * .014, 1.); gl_Position = cam * vec4(at, 1.); }`;
const FRAG = `#version 300 es
precision highp float; precision highp sampler2DShadow;
in vec3 at, nor; in vec2 uv; in vec4 sp; out vec4 result;
uniform sampler2D color; uniform sampler2DShadow dark; uniform vec3 lamp, eye; uniform float hand, ground, gloss;   // hand: 0 = the light of the room, 1 = the visitor holds the lamp
void main() {
  vec3 l = lamp - at; float d2 = dot(l, l); l = normalize(l);
  vec3 n = normalize(nor), v = normalize(eye - at), h = normalize(l + v); float open1 = 0.;
  vec3 q = sp.xyz / sp.w * .5 + .5; float a = fract(sin(dot(gl_FragCoord.xy, vec2(12.9898, 78.233))) * 43758.5453) * 6.283;
  if (sp.w <= 0. || q.x < 0. || q.x > 1. || q.y < 0. || q.y > 1.) open1 = 1.;
  else for (int i = 0; i < 16; i++) { float r = sqrt((float(i) + .5) / 16.) * mix(.004, mix(.022, .011, hand), ground), b = a + float(i) * 2.39996; open1 += texture(dark, vec3(q.xy + r * vec2(cos(b), sin(b)), q.z - .0012)) / 16.; }
  float near = 3. / (1. + d2 * .75), grain = (fract(a * 91.7) - .5) / 200.; vec3 warm = vec3(1., .94, .85);
  if (ground > .5) {                                        // the table is CSS. Here only the shadow, and a little light from the lamp
    float fade = smoothstep(1.7, .45, length(at.xz * vec2(1., 1.4)));
    result = vec4(warm * max(l.y, 0.) * near * open1 * fade * mix(.03, .09, hand) + grain * fade, (1. - open1) * fade * mix(.62, .82, hand)); return;
  }
  vec3 base = pow(texture(color, uv).rgb, vec3(2.2)); float up = n.y * .5 + .5, lit = max(dot(n, l), 0.) * open1, shine = pow(max(dot(n, h), 0.), mix(12., 180., gloss)) * open1;
  vec3 room = base * (mix(.26, .62, up) + 1.02 * lit) + shine * mix(.03, .3, gloss);
  vec3 held = base * (mix(.03, .075, up) + near * lit * warm) + near * warm * shine * mix(.05, .5, gloss) + pow(1. - max(dot(n, v), 0.), 3.) * vec3(.03, .028, .026);
  vec3 c = mix(room, held, hand); c = mix(c, 1. - exp(-c), smoothstep(.5, 1.2, max(c.r, max(c.g, c.b))));              // bright places do not burn out
  result = vec4(pow(c, vec3(1. / 2.2)) + grain, 1.);
}`;
const FLAT = `#version 300 es
in vec3 p; uniform mat4 cam; uniform mat3 turn; void main() { gl_Position = cam * vec4(turn * p, 1.); }`;
const NONE = `#version 300 es
precision mediump float; void main() {}`;

async function read(src) {
  const r = await fetch(src); if (!r.ok) throw new Error('no model');
  const file = await r.arrayBuffer(), jsonSize = new DataView(file).getUint32(12, true);
  const g = JSON.parse(new TextDecoder().decode(new Uint8Array(file, 20, jsonSize))), start = 28 + jsonSize;
  const part = (i, T, n) => { const a = g.accessors[i], v = g.bufferViews[a.bufferView]; return new T(file, start + (v.byteOffset || 0) + (a.byteOffset || 0), a.count * n); };
  const m = g.meshes[0].primitives[0], look = g.materials[m.material].pbrMetallicRoughness, pic = g.images[0], v = g.bufferViews[pic.bufferView];
  return { p: part(m.attributes.POSITION, Float32Array, 3), n: part(m.attributes.NORMAL, Float32Array, 3), t: part(m.attributes.TEXCOORD_0, Float32Array, 2), i: part(m.indices, Uint32Array, 1), gloss: 1 - look.roughnessFactor,
    pic: await createImageBitmap(new Blob([new Uint8Array(file, start + (v.byteOffset || 0), v.byteLength)], { type: pic.mimeType }), { colorSpaceConversion: 'none' }) };
}

const times = (a, b) => { const o = new Float32Array(16); for (let c = 0; c < 4; c++) for (let r = 0; r < 4; r++) for (let k = 0; k < 4; k++) o[c * 4 + r] += a[k * 4 + r] * b[c * 4 + k]; return o; };
const minus = (a, b) => a.map((v, i) => v - b[i]), dot = (a, b) => a.reduce((s, v, i) => s + v * b[i], 0), unit = a => { const l = Math.hypot(...a); return a.map(v => v / l); };
const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
function lookAt(from, to) {
  const z = unit(minus(from, to)), x = unit(cross(Math.abs(z[1]) > .98 ? [0, 0, -1] : [0, 1, 0], z)), y = cross(z, x);
  return new Float32Array([x[0], y[0], z[0], 0, x[1], y[1], z[1], 0, x[2], y[2], z[2], 0, -dot(x, from), -dot(y, from), -dot(z, from), 1]);
}

function program(gl, vert, frag, names) {
  const id = gl.createProgram();
  for (const [type, code] of [[gl.VERTEX_SHADER, vert], [gl.FRAGMENT_SHADER, frag]]) { const s = gl.createShader(type); gl.shaderSource(s, code); gl.compileShader(s); gl.attachShader(id, s); }
  ['p', 'n', 't'].forEach((name, i) => gl.bindAttribLocation(id, i, name)); gl.linkProgram(id);
  if (!gl.getProgramParameter(id, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(id) || 'no shader');
  return { id, ...Object.fromEntries(names.map(n => [n, gl.getUniformLocation(id, n)])) };
}
function shape(gl, arrays, index) {
  const id = gl.createVertexArray(); gl.bindVertexArray(id);
  arrays.forEach(([a, n], i) => { gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer()); gl.bufferData(gl.ARRAY_BUFFER, a, gl.STATIC_DRAW); gl.enableVertexAttribArray(i); gl.vertexAttribPointer(i, n, gl.FLOAT, false, 0, 0); });
  if (index) { gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, gl.createBuffer()); gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, index, gl.STATIC_DRAW); }
  return id;
}

const FAR = 6, LAMP = 1.25, SHADOW = 1024, TILT = 10 * Math.PI / 180;             // the eye stands 6 away and looks down 10 degrees. LAMP: how far in front the lamp hangs
const calm = matchMedia('(prefers-reduced-motion:reduce)').matches, REST = .55;   // REST: the lamp when nobody holds it, as in light.js

// A sideways drag turns the sculpture. While the visitor holds the lamp, the finger moves the lamp
function dragged(wall, wake) {
  const stage = wall.querySelector('.stage'), spin = { goal: 0, now: 0 }; let drag = null;
  stage.addEventListener('pointerdown', e => { if (!e.isPrimary || wall.classList.contains('lit')) return; if (e.pointerType === 'mouse') stage.setPointerCapture(e.pointerId); drag = { x: e.clientX, from: spin.goal }; });
  stage.addEventListener('pointermove', e => { if (!drag || !e.isPrimary) return; spin.goal = drag.from + (e.clientX - drag.x) / 390 * Math.PI * 1.2; wake(); });
  for (const t of ['pointerup', 'pointercancel']) stage.addEventListener(t, () => { drag = null; });
  return spin;
}
const spins = new WeakMap();

export async function sculpture(art, wall, wake) {
  const gl = art.getContext('webgl2', { antialias: true }); if (!gl) throw new Error('no webgl2');
  const m = await read(wall.dataset.src), box = wall.querySelector('.box'), axis = +wall.dataset.axis; let tall = 0, far = 0;            // axis: where it turns around, as a part of the width of the box
  for (let i = 0; i < m.p.length; i += 3) { tall = Math.max(tall, m.p[i + 1]); far = Math.max(far, Math.hypot(m.p[i], m.p[i + 2])); }
  const p = m.p.map(v => v / tall), wide = 2 * far / tall, count = m.i.length;
  const paint = program(gl, VERT, FRAG, ['cam', 'sun', 'turn', 'color', 'dark', 'lamp', 'eye', 'hand', 'ground', 'gloss']), shade = program(gl, FLAT, NONE, ['cam', 'turn']);
  const solid = shape(gl, [[p, 3], [m.n, 3], [m.t, 2]], m.i);
  const floor = shape(gl, [[new Float32Array([-3, 0, -3, 3, 0, -3, -3, 0, 3, 3, 0, 3]), 3], [new Float32Array([0, 1, 0, 0, 1, 0, 0, 1, 0, 0, 1, 0]), 3], [new Float32Array(8), 2]]); gl.bindVertexArray(null);
  gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, gl.createTexture()); gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, m.pic); m.pic.close(); gl.generateMipmap(gl.TEXTURE_2D);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
  const map = gl.createTexture(); gl.activeTexture(gl.TEXTURE1); gl.bindTexture(gl.TEXTURE_2D, map); gl.texImage2D(gl.TEXTURE_2D, 0, gl.DEPTH_COMPONENT24, SHADOW, SHADOW, 0, gl.DEPTH_COMPONENT, gl.UNSIGNED_INT, null);
  for (const [k, v] of [[gl.TEXTURE_MIN_FILTER, gl.LINEAR], [gl.TEXTURE_MAG_FILTER, gl.LINEAR], [gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE], [gl.TEXTURE_COMPARE_MODE, gl.COMPARE_REF_TO_TEXTURE], [gl.TEXTURE_COMPARE_FUNC, gl.LEQUAL]]) gl.texParameteri(gl.TEXTURE_2D, k, v);
  const frameBuffer = gl.createFramebuffer(); gl.bindFramebuffer(gl.FRAMEBUFFER, frameBuffer); gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.DEPTH_ATTACHMENT, gl.TEXTURE_2D, map, 0); gl.drawBuffers([gl.NONE]); gl.readBuffer(gl.NONE);
  if (gl.checkFramebufferStatus(gl.FRAMEBUFFER) !== gl.FRAMEBUFFER_COMPLETE) throw new Error('no shadow');
  gl.bindFramebuffer(gl.FRAMEBUFFER, null); gl.useProgram(paint.id); gl.uniform1i(paint.color, 0); gl.uniform1i(paint.dark, 1); gl.uniform1f(paint.gloss, m.gloss);
  if (!spins.has(wall)) spins.set(wall, dragged(wall, wake)); const spin = spins.get(wall);

  return (lamp, power, stage, step) => {
    if (gl.isContextLost()) return;
    const W = stage.width, H = stage.height, px = Math.min(devicePixelRatio || 1, 2), w = Math.round(W * px), h = Math.round(H * px); if (art.width !== w || art.height !== h) { art.width = w; art.height = h; }
    const r = box.getBoundingClientRect(), k = r.height, x = r.left - stage.left + r.width * axis, y = r.top - stage.top + k / 2;                  // k: px for its height. x, y: its middle on the screen
    spin.now += (spin.goal - spin.now) * (calm ? 1 : step * .7);
    const c = Math.cos(TILT), sn = Math.sin(TILT), eye = [0, .5 + FAR * sn, FAR * c], reach = k * FAR;
    const lens = new Float32Array([2 * reach / W, 0, 0, 0, 0, 2 * reach / H, 0, 0, 1 - 2 * x / W, 2 * y / H - 1, -(FAR + 4 + 1) / (FAR + 4 - 1), -1, 0, 0, -2 * (FAR + 4) / (FAR + 4 - 1), 0]);
    const cam = times(lens, lookAt(eye, [0, .5, 0])), lx = (W * (.5 + lamp.u / 2) - x) / k, ly = (y - H * (.5 + lamp.v / 2)) / k;
    const at = [lx, Math.max(.08, .5 + ly * c + LAMP * sn), LAMP * c - ly * sn], away = Math.hypot(at[0], at[1] - .5, at[2]), ball = Math.hypot(wide / 2, .5) * 1.04;
    const n1 = Math.max(.05, away - ball), f1 = away + ball + 1.5, zoom = 1 / Math.tan(Math.asin(Math.min(.92, ball / away)));
    const sun = times(new Float32Array([zoom, 0, 0, 0, 0, zoom, 0, 0, 0, 0, -(f1 + n1) / (f1 - n1), -1, 0, 0, -2 * f1 * n1 / (f1 - n1), 0]), lookAt(at, [0, .5, 0]));
    const ca = Math.cos(spin.now), sa = Math.sin(spin.now), turn = new Float32Array([ca, 0, -sa, 0, 1, 0, sa, 0, ca]);

    gl.enable(gl.DEPTH_TEST); gl.bindFramebuffer(gl.FRAMEBUFFER, frameBuffer); gl.viewport(0, 0, SHADOW, SHADOW); gl.clear(gl.DEPTH_BUFFER_BIT);
    gl.useProgram(shade.id); gl.uniformMatrix4fv(shade.cam, false, sun); gl.uniformMatrix3fv(shade.turn, false, turn); gl.bindVertexArray(solid); gl.drawElements(gl.TRIANGLES, count, gl.UNSIGNED_INT, 0);
    gl.bindFramebuffer(gl.FRAMEBUFFER, null); gl.viewport(0, 0, w, h); gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    gl.useProgram(paint.id); gl.uniformMatrix4fv(paint.cam, false, cam); gl.uniformMatrix4fv(paint.sun, false, sun); gl.uniform3fv(paint.lamp, at); gl.uniform3fv(paint.eye, eye); gl.uniform1f(paint.hand, Math.max(0, (power - REST) / (1 - REST)));
    gl.uniform1f(paint.ground, 1); gl.uniformMatrix3fv(paint.turn, false, new Float32Array([1, 0, 0, 0, 1, 0, 0, 0, 1])); gl.bindVertexArray(floor); gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
    gl.uniform1f(paint.ground, 0); gl.uniformMatrix3fv(paint.turn, false, turn); gl.bindVertexArray(solid); gl.drawElements(gl.TRIANGLES, count, gl.UNSIGNED_INT, 0);
    return Math.abs(spin.goal - spin.now) > .001;
  };
}
