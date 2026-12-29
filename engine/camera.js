// Camera view for phones without AR: the painting over the live camera, sized from the distance to the wall.
export function cameraView(box) {
  const $ = s => box.querySelector(s), video = $('video'), stage = $('.stage'), art = $('.art'), photo = $('.wallphoto'),
        dist = $('.dist'), label = $('.dlabel'), msg = $('.cmsg'), d = box.dataset;
  const cm = { w: +d.width, h: +d.height }, round = d.shape === 'round', bar = { black: '#0b0b0b', white: '#dcdcd6', wood: '#52311a' }[d.frame];
  const pad = bar ? 4.2 : 0, full = { w: cm.w + 2 * pad, h: cm.h + 2 * pad };
  const LENS = .78;                                  // usual main phone camera: focal length / long side of the picture
  let stream, gyro, timer, x = 0, y = 0, turn = 0, metres = 2, light = 1, fingers = new Map(), pinch = 0;

  // the painting with its frame, drawn once
  const img = new Image();
  img.onload = () => {
    const k = 1000 / Math.max(full.w, full.h), c = art.getContext('2d'), W = full.w * k, H = full.h * k, p = pad * k;
    art.width = W; art.height = H;
    const shape = m => { c.beginPath(); round ? c.ellipse(W / 2, H / 2, W / 2 - m, H / 2 - m, 0, 0, 7) : c.rect(m, m, W - 2 * m, H - 2 * m); };
    if (bar) { c.fillStyle = bar; shape(0); c.fill(); c.fillStyle = '#000'; shape(3 * k); c.fill(); }
    c.save(); shape(p); c.clip(); c.drawImage(img, p, p, W - 2 * p, H - 2 * p); c.restore();
  };
  img.src = d.src;

  const source = () => photo.hidden ? { el: video, w: video.videoWidth, h: video.videoHeight } : { el: photo, w: photo.naturalWidth, h: photo.naturalHeight };
  const focal = () => { const s = source(); return s.w ? LENS * Math.max(s.w, s.h) * Math.max(stage.clientWidth / s.w, stage.clientHeight / s.h) : stage.clientHeight * LENS; };
  function draw() {
    const w = focal() * full.w / 100 / metres;
    art.style.width = w + 'px';
    art.style.transform = `translate(-50%,-50%) translate(${x}px,${y}px) rotate(${turn}rad)`;
    art.style.filter = `brightness(${light.toFixed(2)}) drop-shadow(0 ${w * .02}px ${w * .03}px rgba(0,0,0,.55))`;
    dist.value = metres; label.textContent = document.documentElement.lang === 'it' ? `Sei a ${metres.toFixed(1).replace('.', ',')} m dalla parete` : `You are ${metres.toFixed(1)} m from the wall`;
  }
  // match the light of the room
  const tiny = document.createElement('canvas'); tiny.width = tiny.height = 12; const tc = tiny.getContext('2d', { willReadFrequently: true });
  function readLight() {
    const s = source(); if (!s.w) return;
    tc.drawImage(s.el, 0, 0, 12, 12); const p = tc.getImageData(0, 0, 12, 12).data; let sum = 0;
    for (let i = 0; i < p.length; i += 4) sum += .3 * p[i] + .59 * p[i + 1] + .11 * p[i + 2];
    light += (Math.min(1.12, Math.max(.55, .6 + sum / 144 / 255 * .85)) - light) * .4; draw();
  }
  // hold the painting in place while the phone turns, on phones that have a gyroscope
  function hold() {
    if (!('Gyroscope' in window)) return;
    try {
      let last = 0; gyro = new Gyroscope({ frequency: 60, referenceFrame: 'screen' });
      gyro.onreading = () => {
        const dt = last ? Math.min(.1, (gyro.timestamp - last) / 1000) : 0; last = gyro.timestamp;
        if (!photo.hidden || fingers.size) return;
        const q = v => Math.abs(v) < .012 ? 0 : v * dt, f = focal(), a = q(gyro.z), nx = x * Math.cos(a) - y * Math.sin(a), ny = x * Math.sin(a) + y * Math.cos(a);
        x = nx + f * q(gyro.y); y = ny + f * q(gyro.x); turn += a; draw();
      };
      gyro.onerror = () => {}; gyro.start();
    } catch { gyro = null; }
  }
  async function open() {
    box.hidden = false; document.body.style.overflow = 'hidden'; x = y = turn = 0; metres = 2; photo.hidden = true; msg.hidden = true; $('.close').focus(); draw();
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: false, video: { facingMode: { ideal: 'environment' }, width: { ideal: 1280 }, height: { ideal: 720 } } });
      if (box.hidden) return stop();
      video.srcObject = stream; await video.play(); draw(); hold(); timer = setInterval(readLight, 700);
    } catch { if (!box.hidden) msg.hidden = false; }
  }
  function stop() { stream?.getTracks().forEach(t => t.stop()); stream = null; video.srcObject = null; clearInterval(timer); try { gyro?.stop(); } catch {} gyro = null; }
  function close() { stop(); box.hidden = true; document.body.style.overflow = ''; }

  const far = v => { metres = Math.min(6, Math.max(.6, v)); draw(); };
  const gap = () => { const [a, b] = [...fingers.values()]; return Math.hypot(a.x - b.x, a.y - b.y); };
  stage.addEventListener('pointerdown', e => { stage.setPointerCapture(e.pointerId); fingers.set(e.pointerId, { x: e.clientX, y: e.clientY }); if (fingers.size === 2) pinch = gap(); });
  stage.addEventListener('pointermove', e => {
    const f = fingers.get(e.pointerId); if (!f) return;
    const dx = e.clientX - f.x, dy = e.clientY - f.y; f.x = e.clientX; f.y = e.clientY;
    x += dx / fingers.size; y += dy / fingers.size;
    if (fingers.size === 2) { const g = gap(); if (pinch) far(metres * pinch / g); pinch = g; }
    draw();
  });
  for (const t of ['pointerup', 'pointercancel']) stage.addEventListener(t, e => { fingers.delete(e.pointerId); pinch = 0; });
  dist.addEventListener('input', () => far(+dist.value));
  $('.level').addEventListener('click', () => { x = y = turn = 0; draw(); });
  $('.close').addEventListener('click', close);
  addEventListener('keydown', e => { if (e.key === 'Escape' && !box.hidden) close(); });
  addEventListener('resize', () => { if (!box.hidden) draw(); });
  document.addEventListener('visibilitychange', () => { if (document.hidden && !box.hidden) close(); });
  $('.pick').addEventListener('change', e => {
    const file = e.target.files[0]; if (!file) return;
    photo.onload = () => { stop(); photo.hidden = false; msg.hidden = true; readLight(); draw(); }; photo.src = URL.createObjectURL(file);
  });
  $('.snap').addEventListener('click', () => {
    const s = source(); if (!s.w) return;
    const W = stage.clientWidth, H = stage.clientHeight, k = Math.min(3, 1600 / Math.max(W, H)), c = document.createElement('canvas'), g = c.getContext('2d');
    c.width = W * k; c.height = H * k; g.scale(k, k);
    const z = Math.max(W / s.w, H / s.h); g.drawImage(s.el, (W - s.w * z) / 2, (H - s.h * z) / 2, s.w * z, s.h * z);
    const w = art.offsetWidth, h = w * art.height / art.width;
    g.translate(W / 2 + x, H / 2 + y); g.rotate(turn); g.filter = `brightness(${light})`; g.shadowColor = 'rgba(0,0,0,.55)'; g.shadowBlur = w * .05 * k; g.shadowOffsetY = w * .02 * k; g.drawImage(art, -w / 2, -h / 2, w, h);
    c.toBlob(async b => {
      const file = new File([b], 'on-my-wall.jpg', { type: 'image/jpeg' });
      if (navigator.canShare?.({ files: [file] })) { try { await navigator.share({ files: [file] }); return; } catch (e) { if (e.name === 'AbortError') return; } }
      const a = document.createElement('a'); a.href = URL.createObjectURL(b); a.download = file.name; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 5000);
    }, 'image/jpeg', .9);
  });
  return { open, close };
}
