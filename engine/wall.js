// The home page works without this file. It only adds two things: sculptures turn a little while the visitor scrolls past,
// and the buttons of the first screen glide to their place instead of jumping.
if (!matchMedia('(prefers-reduced-motion:reduce)').matches) {
  const turns = [...document.querySelectorAll('.turns')]; let frame = 0;
  const draw = () => {
    frame = 0;
    for (const t of turns) {
      const r = t.getBoundingClientRect(), off = (r.top + r.height / 2) / innerHeight - .5; if (Math.abs(off) > .8) continue;
      const n = Math.round(11.5 + Math.max(-1, Math.min(1, off * 1.6)) * 9); t.style.backgroundPosition = `${n % 6 * 20}% ${Math.floor(n / 6) * 100 / 3}%`;      // 24 pictures, 6 in a row
    }
  };
  const wake = () => { frame ||= requestAnimationFrame(draw); };
  addEventListener('scroll', wake, { passive: true }); addEventListener('resize', wake); wake();
  for (const a of document.querySelectorAll('.first .acts a')) a.addEventListener('click', e => { e.preventDefault(); document.querySelector(a.hash).scrollIntoView({ behavior: 'smooth' }); });
}
