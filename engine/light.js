// The lamp on every artwork page. One lamp lights the work, and the shadow falls on the other side.
// "Touch the light" gives the lamp to the finger. What the lamp lights is drawn by painting() here, or by sculpture() in turn.js.
// The colours and the relief come from model.glb, the same file the 3D view uses.
// The wall and the shadow are CSS (parts/look.html). They read --u and --v, the place of the lamp from -1 to 1.
const VERT = `#version 300 es
in vec2 p; out vec2 at; void main() { at = vec2(p.x, -p.y) * .5 + .5; gl_Position = vec4(p, 0., 1.); }`;
const FRAG = `#version 300 es
precision highp float;
in vec2 at; out vec4 result;
uniform sampler2D color, relief;
uniform vec2 size, lamp;      // in short sides of the painting, y down
uniform float power;          // 0..1, how strong the lamp is
const float HEIGHT = .42;     // from the lamp to the canvas
void main() {
  vec2 d = lamp - at * size;
  vec3 paint = pow(texture(color, at).rgb, vec3(2.2)), n = texture(relief, at).rgb * 2. - 1.;
  n = normalize(vec3(n.xy * mix(.7, 1.35, power), n.z)); vec3 l = normalize(vec3(d.x, -d.y, HEIGHT));
  float near = 1. / (1. + dot(d, d) * 1.5), lit = max(dot(n, l), 0.) / mix(l.z, 1., .45);
  float shine = pow(max(dot(n, normalize(l + vec3(0., 0., 1.))), 0.), 36.) * .06;
  vec3 c = paint * (mix(1.02, .42, power) + 1.9 * power * lit * near * vec3(1., .98, .93)) + shine * power * near;
  c = mix(c, 1. - exp(-c), smoothstep(.55, 1.2, max(c.r, max(c.g, c.b))));   // bright paint does not burn out
  result = vec4(pow(c, vec3(1. / 2.2)), 1.);
}`;

async function pictures(src) {
  const r = await fetch(src); if (!r.ok) throw new Error('no model');
  const file = await r.arrayBuffer(), jsonSize = new DataView(file).getUint32(12, true);
  const g = JSON.parse(new TextDecoder().decode(new Uint8Array(file, 20, jsonSize))), start = 28 + jsonSize;
  const m = g.materials.find(x => x.normalTexture);
  return Promise.all([m.pbrMetallicRoughness.baseColorTexture, m.normalTexture].map(t => {
    const i = g.images[g.textures[t.index].source], v = g.bufferViews[i.bufferView];
    return createImageBitmap(new Blob([new Uint8Array(file, start + (v.byteOffset || 0), v.byteLength)], { type: i.mimeType }), { colorSpaceConversion: 'none' });
  }));
}

// The painting: draws one picture for this place and strength of the lamp
async function painting(art, wall) {
  const gl = art.getContext('webgl2', { antialias: false, alpha: false }); if (!gl) throw new Error('no webgl2');
  const pics = await pictures(wall.dataset.src), prog = gl.createProgram();
  for (const [type, code] of [[gl.VERTEX_SHADER, VERT], [gl.FRAGMENT_SHADER, FRAG]]) {
    const s = gl.createShader(type); gl.shaderSource(s, code); gl.compileShader(s); gl.attachShader(prog, s);
  }
  gl.bindAttribLocation(prog, 0, 'p'); gl.linkProgram(prog);
  if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(prog) || 'no shader');
  gl.useProgram(prog); gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
  gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
  const at = Object.fromEntries(['size', 'lamp', 'power', 'color', 'relief'].map(n => [n, gl.getUniformLocation(prog, n)]));
  pics.forEach((pic, i) => {
    gl.activeTexture(gl.TEXTURE0 + i); gl.bindTexture(gl.TEXTURE_2D, gl.createTexture());
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, pic); gl.generateMipmap(gl.TEXTURE_2D);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
    for (const w of [gl.TEXTURE_WRAP_S, gl.TEXTURE_WRAP_T]) gl.texParameteri(gl.TEXTURE_2D, w, gl.CLAMP_TO_EDGE);
    gl.uniform1i(i ? at.relief : at.color, i); pic.close();
  });
  return (lamp, power, s) => {
    if (gl.isContextLost()) return;
    const r = art.getBoundingClientRect(), short = Math.min(r.width, r.height), px = Math.min(3, devicePixelRatio || 1);
    const w = Math.round(r.width * px), h = Math.round(r.height * px); if (art.width !== w || art.height !== h) { art.width = w; art.height = h; }
    gl.viewport(0, 0, w, h); gl.uniform2f(at.size, r.width / short, r.height / short); gl.uniform1f(at.power, power);
    gl.uniform2f(at.lamp, (s.left + s.width * (.5 + lamp.u / 2) - r.left) / short, (s.top + s.height * (.5 + lamp.v / 2) - r.top) / short);
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
  };
}

// make: draws the work. It gives back a function that draws one picture, and says true while the work itself still moves
export async function light(wall, make = painting) {
  const $ = s => wall.querySelector(s), stage = $('.stage'), art = $('.art'), button = $('#lightgo'), slider = $('.turn input'), panel = $('.turn');
  const calm = matchMedia('(prefers-reduced-motion:reduce)').matches, REST = .55;       // the lamp when nobody holds it
  const limit = v => Math.min(1, Math.max(-1, v));
  let show = null, frame = 0, last = 0, on = false, held = false, tour = 0;
  let aim = { u: -.45, v: -.6 }, lamp = { ...aim }, power = REST;

  function draw(now) {
    frame = 0; const dt = last ? Math.min(.05, (now - last) / 1000) : .016; last = now;
    if (tour) {                                          // once, by itself: the lamp goes over the painting and comes back
      const t = Math.min(1, (now - tour) / 3600), a = Math.PI * 2 * t * t * (3 - 2 * t);
      aim = { u: -.45 * Math.cos(a), v: -.6 * Math.cos(a) + .12 * Math.sin(a) }; if (t === 1) tour = 0;
    }
    const f = calm ? 1 : 1 - Math.exp(-dt * 16), goal = on ? 1 : REST;
    lamp.u += (aim.u - lamp.u) * f; lamp.v += (aim.v - lamp.v) * f; power += (goal - power) * (calm ? 1 : 1 - Math.exp(-dt * 7));
    if (Math.abs(goal - power) < .002) power = goal;
    wall.style.setProperty('--u', lamp.u.toFixed(4)); wall.style.setProperty('--v', lamp.v.toFixed(4)); wall.style.setProperty('--dim', ((power - REST) / (1 - REST)).toFixed(3));
    if (tour || held) slider.value = Math.round(Math.atan2(aim.v, aim.u) * 180 / Math.PI + 360) % 360;
    const busy = show?.(lamp, power, stage.getBoundingClientRect(), f);
    if (busy || tour || power !== goal || Math.hypot(aim.u - lamp.u, aim.v - lamp.v) > .0006) wake(); else last = 0;     // sleeps when nothing moves
  }
  const wake = () => { frame ||= requestAnimationFrame(draw); };

  const start = async () => { show = await make(art, wall, wake); };

  function toggle() {
    on = !on; tour = on && !calm ? performance.now() : 0; held = false; if (!on) aim = { ...lamp };
    wall.classList.toggle('lit', on); wall.classList.add('touched');     // from now on the painting is shown in the light of the lamp
    button.setAttribute('aria-pressed', on); panel.hidden = !on;
    button.textContent = on ? T('Leave the light here', 'Lascia la luce qui') : T('Touch the light', 'Tocca la luce');
    wall.dispatchEvent(new CustomEvent('light', { detail: on })); wake();
  }
  const follow = e => {
    const r = stage.getBoundingClientRect(); tour = 0;
    aim = { u: limit((e.clientX - r.left) / r.width * 2 - 1), v: limit((e.clientY - r.top) / r.height * 2 - 1) }; wake();
  };
  stage.addEventListener('pointerdown', e => { if (!on || !e.isPrimary) return; stage.setPointerCapture(e.pointerId); held = true; follow(e); });
  stage.addEventListener('pointermove', e => { if (on && e.isPrimary && (held || e.pointerType === 'mouse')) follow(e); });
  for (const t of ['pointerup', 'pointercancel']) stage.addEventListener(t, () => { held = false; });
  slider.addEventListener('input', () => { const a = slider.value * Math.PI / 180; tour = 0; aim = { u: Math.cos(a) * .86, v: Math.sin(a) * .86 }; wake(); });
  // Phones can drop the graphics while the page is in the background
  art.addEventListener('webglcontextlost', e => { e.preventDefault(); show = null; delete wall.dataset.lamp; wall.classList.remove('shown'); });
  art.addEventListener('webglcontextrestored', () => start().then(() => { wall.dataset.lamp = 1; wall.classList.add('shown'); wake(); }).catch(() => {}));

  try { await start(); } catch { return; }               // without 3D graphics the photo stays and there is no button
  addEventListener('resize', wake); button.addEventListener('click', toggle); button.hidden = false;
  draw(performance.now()); wall.dataset.lamp = 1; if (!wall.classList.contains('turned')) wall.classList.add('shown');
}
