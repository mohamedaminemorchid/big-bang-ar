/* PaintBurst: a blank canvas, one shot, and the real painting is born from its own paint.
   No library. Needs WebGL2 (iPhone iOS 15+, any recent Chrome). Without it, or with
   "reduce motion" on, nothing is drawn and the normal photo in the page stays visible.

   const burst = await PaintBurst.create(boxElement, { image: 'front.jpg', center: [0.487, 0.436] });
   burst?.play();          // play(.45) = slow motion. Returns a promise, resolved when the paint has landed
   CSS:  [data-burst=on] > img { visibility: hidden }   // the photo, shown when the effect cannot run
   boxElement: the square place of the painting (position: relative). A larger see-through layer
   is put over it, so paint can fly outside the frame. It never blocks taps. */
(() => {
const COMMON = `#version 300 es
precision highp float;
uniform vec2 uC; uniform float uT;
float h1(vec2 p){p=fract(p*vec2(123.34,456.21));p+=dot(p,p+45.32);return fract(p.x*p.y);}
float ns(vec2 p){vec2 i=floor(p),f=fract(p);f=f*f*(3.-2.*f);
  return mix(mix(h1(i),h1(i+vec2(1,0)),f.x),mix(h1(i+vec2(0,1)),h1(i+vec2(1,1)),f.x),f.y);}
float fbm(vec2 p){float s=0.,a=.5;for(int i=0;i<5;i++){s+=a*ns(p);p=mat2(1.6,1.2,-1.2,1.6)*p;a*=.5;}return s;}
// the moment the paint reaches this point of the canvas: centre first, in uneven rays
float landing(vec2 uv){vec2 d=uv-uC;float r=length(d);vec2 q=d/max(r,1e-4);
  float ray=ns(q*4.+7.)*.6+ns(q*11.+3.)*.4;
  return (.27+r*(.42+.62*ray)+.09*ns(uv*16.))*smoothstep(.045,.085,r);}
`;
const CAMERA = `
uniform mat3 uR; uniform vec2 uFit; uniform float uD; uniform vec3 uPush;
vec4 project(vec3 p){p=uR*p+uPush;float w=uD-p.z;return vec4(p.x*uFit.x*uD,p.y*uFit.y*uD,0.,w);}
`;
const FACE_V = COMMON + CAMERA + `
in vec3 aPos; in float aSide; out vec3 vP; out float vS;
void main(){vP=aPos;vS=aSide;gl_Position=project(aPos);}`;
const FACE_F = COMMON + `
in vec3 vP; in float vS; out vec4 o;
uniform sampler2D uImg; uniform float uS,uOpen,uLight,uFlash,uEdge,uIn,uSlit;
void main(){
  vec2 p=vP.xy;
  if(vS<-.5){ // soft shadow on the wall
    vec2 q=abs(p-vec2(.02,-.045))-vec2(uEdge-.05);float d=length(max(q,0.))+min(max(q.x,q.y),0.);
    o=vec4(0,0,0,.62*pow(1.-smoothstep(-.05,.17,d),1.6)*uIn);return;}
  if(vS>.5){o=vec4(vec3(vS>2.5?.085:vS>1.5?.03:.05)*uLight,1.)*uIn;return;}
  float m=max(abs(p.x),abs(p.y));
  if(m>.5){ // floating frame with its dark gap
    float gap=smoothstep(.5,.502,m)*(1.-smoothstep(.512,.514,m));
    float lip=smoothstep(uEdge-.004,uEdge,m)*.05;
    vec3 c=mix(vec3(.105,.1,.095)+lip+.02*(p.y-p.x),vec3(.012),gap);
    o=vec4(c*uLight+vec3(1.,.55,.25)*uFlash*.12,1.)*uIn;return;}
  vec2 uv=vec2(p.x+.5,.5-p.y),d=uv-uC;float r=length(d);
  // the shock runs through the cloth
  float s=max(uS,0.),wave=sin(r*46.-s*30.)*exp(-s*3.4)*exp(-r*2.2)*smoothstep(0.,.03,s)*smoothstep(s*1.9+.03,s*1.9-.12,r);
  vec2 u2=uv+d/max(r,1e-3)*wave*.0045;
  // the cut stays closed until the end
  if(uSlit>.5){float y=(uv.y-.452)/.25,w=.017*sqrt(max(0.,1.-y*y))*(1.-uOpen)*smoothstep(.05,.075,length(d*vec2(1.,1.15)));
    float ax=abs(d.x);u2.x+=sign(d.x)*w*(1.-smoothstep(0.,.07,ax));}
  vec3 img=texture(uImg,u2).rgb;
  float ink=1.-min(img.r,min(img.g,img.b));
  float weave=.5+.25*sin(p.x*1500.)+.25*sin(p.y*1500.);
  vec3 cloth=vec3(.955,.945,.925)-.012*weave-.03*fbm(p*7.);
  float land=smoothstep(0.,.075,uT-landing(uv)+(ink-.55)*.07);
  if(uS<0.)land=0.;
  vec3 c=mix(cloth,img,land);
  float wet=land*(1.-smoothstep(.1,.5,uT-landing(uv)));
  c*=mix(uLight*(1.08-.5*length(p-vec2(-.12,.2))),1.,smoothstep(.72,1.,uLight));
  c*=1.-wave*.55;
  c+=wet*ink*.1*pow(ns(uv*90.),3.);
  c+=vec3(1.,.72,.42)*uFlash*exp(-r*r*16.);
  o=vec4(c,1.)*uIn;
}`;
const PART_V = COMMON + CAMERA + `
in vec2 aQ; in vec4 aP; in vec4 aR; // aP: place on the canvas, size, flies away?
uniform float uBlur,uAsp;
out vec2 vL; out vec2 vUv; out float vA,vZ,vSeed,vSize,vD;
vec3 path(float t,float land,float t0){
  float q=clamp((t-t0)/(land-t0),0.,1.);
  vec3 a=vec3(uC.x-.5,.5-uC.y,.2),b=vec3(aP.x-.5,.5-aP.y,0.);
  float e=1.-pow(1.-q,1.5);
  vec3 p=mix(a,b,e);
  vec2 dir=normalize(b.xy-a.xy+1e-4);
  p.xy+=vec2(-dir.y,dir.x)*(aR.x-.5)*.14*q*(1.-q)*4.;
  if(aP.w>.5){p.xy=a.xy+dir*(.25+aR.y*1.25)*e;p.z=a.z+(aR.z*1.5-.1)*e;p.y-=.5*q*q;}
  else p.z=a.z*(1.-q)*(1.-q)+aR.z*aR.z*.95*4.*q*(1.-q);
  return p;}
void main(){
  float land=max(landing(aP.xy),.2),t0=aR.w*aR.w*.07;
  if(aP.w>.5)land=.95+aR.x*.2;
  float q=(uT-t0)/(land-t0);
  vL=aQ;vUv=aP.xy;vSeed=aR.x*91.+aR.y*17.;vSize=aP.z;vD=aP.w;
  if(q<=0.||q>=1.){gl_Position=vec4(9,9,9,1);vA=0.;vZ=0.;return;}
  vec3 p=path(uT,land,t0),b=path(uT-uBlur,land,t0);
  vZ=p.z;
  float grow=smoothstep(0.,.06,q);
  vA=(aP.w>.5?1.-smoothstep(.55,1.,q):1.-smoothstep(.93,1.,q))*grow;
  float an=(1.-q)*(aR.y-.5)*7.;
  vec2 k=mat2(cos(an),sin(an),-sin(an),cos(an))*aQ*aP.z;
  vec3 v=mix(uR*(p-b),p-b,smoothstep(.72,1.,q));float len=length(v.xy);
  if(len>1e-5){vec2 n=v.xy/len;k+=n*dot(k,n)*min(len/aP.z*.6,9.);}
  // in the air a drop faces the eye; when it lands it lies flat on the cloth
  vec3 off=mix(transpose(uR)*vec3(k,0.),vec3(k,0.),smoothstep(.72,1.,q));
  gl_Position=project(p+off);
}`;
const PART_F = COMMON + `
in vec2 vL; in vec2 vUv; in float vA,vZ,vSeed,vSize,vD; out vec4 o; uniform sampler2D uImg; uniform float uLight,uFlash;
float ink(vec3 c){return 1.-min(c.r,min(c.g,c.b));}
void main(){
  float r=length(vL)*(1.+.9*(ns(vL*2.3+vSeed)-.5)+.5*(ns(vL*6.+vSeed)-.5));
  float soft=mix(.12,.75,smoothstep(.35,.95,vZ));
  float m=1.-smoothstep(1.-soft,1.,r*1.18);
  if(m<.004)discard;
  float lod=smoothstep(.3,.9,vZ)*3.5;
  vec2 u=vUv+vL*vSize;
  vec3 c=textureLod(uImg,u,lod).rgb,c2=textureLod(uImg,u+vec2(-.0035,-.0045),lod).rgb;
  float a=ink(c);
  vec3 col=(c-(1.-a))/max(a,.05);
  a=smoothstep(.22,.62,a)*m;
  float body=0.;
  if(vD>.5){float e=length(vL)*(1.+.55*(ns(vL*1.4+vSeed)-.5));a=1.-smoothstep(1.-soft*1.2,1.,e*1.15);
    vec3 k=textureLod(uImg,vUv,2.).rgb;float w=ink(k);col=(k-(1.-w))/max(w,.05);
    vec2 g=(vL-vec2(-.32,.36))/.3;body=exp(-dot(g,g))*.75+.18*smoothstep(.5,1.,dot(vL,vec2(.6,-.6)));}
  // wet paint: light on the side that faces the lamp, dark on the other
  float slope=vD>.5?dot(vL,vec2(-.3,.4)):ink(c)-ink(c2)+dot(vL,vec2(-.35,.45))*.35;
  col=clamp(col,0.,1.)*(.8+.45*uLight)+vec3(1.,.95,.88)*pow(clamp(slope,0.,1.),1.6)*.55+vec3(1.,.95,.9)*body+vec3(1.,.5,.2)*uFlash*.6;
  col*=.86+.3*clamp(slope,-1.,.3);
  a*=vA;o=vec4(clamp(col,0.,1.)*a,a);
}`;
const FOG_V = COMMON + CAMERA + `in vec2 aQ;out vec2 vL;uniform float uZ;
void main(){vL=aQ;gl_Position=project(vec3(uC.x-.5,.5-uC.y,uZ)+vec3(aQ*1.15,0.));}`;
const FOG_F = COMMON + `in vec2 vL;out vec4 o;uniform float uS,uFlash;
void main(){
  float r=length(vL)*1.15,g=.1+1.0*(1.-exp(-uT*3.2));
  vec2 n=vL/(g+.12);
  float w=fbm(n*2.1+4.),f=fbm(n*3.2+w*1.7+vec2(0.,uT*.5));
  float a=smoothstep(.36,.8,f)*(1.-smoothstep(g*.35,g*.95,r+.22*(w-.5)))*exp(-uT*3.1)*smoothstep(0.,.05,uT)*.95;
  vec3 c=mix(vec3(.86,.25,.1),vec3(.5,.46,.43),smoothstep(.0,.42,r+.25*(f-.5)));
  c=mix(c,vec3(.9,.86,.82),.35*f);
  if(uS<0.)a=0.;
  float fl=uFlash*(exp(-r*r*26.)*1.1+exp(-r*r*5.)*.28);
  o=vec4(c*a,a)+vec4(vec3(1.,.8,.52)*fl,fl*.35);
}`;
const smooth = (a, b, x) => { x = Math.min(1, Math.max(0, (x - a) / (b - a))); return x * x * (3 - 2 * x); };
// clock of the paint: fast, nearly stopped, then home. s = seconds after the shot
const paintTime = s => s <= 0 ? 0 : s < .14 ? .235 * Math.sin(s / .14 * Math.PI / 2) :
  .235 + .075 * Math.min(1, (s - .14) / 1.35) + (s > 1.25 ? .86 * Math.pow(smooth(1.25, 2.75, s), 1.25) : 0);
const WAIT = .75, END = 3.55;

class PaintBurst {
  static async create(box, opts = {}) {
    if (matchMedia('(prefers-reduced-motion: reduce)').matches && !opts.force) return null;
    const canvas = document.createElement('canvas');
    const gl = canvas.getContext('webgl2', { alpha: true, premultipliedAlpha: true, antialias: true, powerPreference: 'high-performance' });
    if (!gl) return null;
    try {
      const img = new Image(); img.src = opts.image; await img.decode();
      return new PaintBurst(box, canvas, gl, img, opts);
    } catch (e) { console.warn('PaintBurst: showing the photo instead.', e); canvas.remove(); return null; }
  }
  constructor(box, canvas, gl, img, o) {
    Object.assign(this, { box, canvas, gl, c: o.center || [.5, .5], frame: o.frame === false ? .5 : .5 + (o.frame ?? .045), slit: o.slit !== false, reach: o.reach || [2.6, 1.9] });
    canvas.setAttribute('aria-hidden', 'true');
    canvas.style.cssText = 'position:absolute;left:50%;top:50%;transform:translate(-50%,-50%);pointer-events:none;display:block;max-width:none;z-index:2';
    const prog = (v, f) => { const p = gl.createProgram();
      for (const [t, s] of [[gl.VERTEX_SHADER, v], [gl.FRAGMENT_SHADER, f]]) { const h = gl.createShader(t); gl.shaderSource(h, s); gl.compileShader(h);
        if (!gl.getShaderParameter(h, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(h)); gl.attachShader(p, h); }
      gl.linkProgram(p); if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p));
      const u = {}; for (let i = 0; i < gl.getProgramParameter(p, gl.ACTIVE_UNIFORMS); i++) { const n = gl.getActiveUniform(p, i).name; u[n] = gl.getUniformLocation(p, n); }
      return { p, u }; };
    this.face = prog(FACE_V, FACE_F); this.part = prog(PART_V, PART_F); this.fog = prog(FOG_V, FOG_F);
    const buf = (p, name, data, size, stride, offset, div) => { if (data) { gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer()); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(data), gl.STATIC_DRAW); }
      const l = gl.getAttribLocation(p.p, name); if (l < 0) return; gl.enableVertexAttribArray(l); gl.vertexAttribPointer(l, size, gl.FLOAT, false, stride, offset); if (div) gl.vertexAttribDivisor(l, 1); };
    // shadow, four sides, front
    const e = this.frame, z = -.055, v = [], quad = (a, b, c, d, s) => [a, b, c, a, c, d].forEach(p => v.push(...p, s));
    quad([-.8, -.85, z], [.85, -.85, z], [.85, .8, z], [-.8, .8, z], -1);
    quad([-e, -e, z], [-e, -e, 0], [-e, e, 0], [-e, e, z], 3); quad([e, -e, 0], [e, -e, z], [e, e, z], [e, e, 0], 1);
    quad([-e, e, 0], [e, e, 0], [e, e, z], [-e, e, z], 3); quad([-e, -e, z], [e, -e, z], [e, -e, 0], [-e, -e, 0], 2);
    quad([-e, -e, 0], [e, -e, 0], [e, e, 0], [-e, e, 0], 0);
    this.va = gl.createVertexArray(); gl.bindVertexArray(this.va); buf(this.face, 'aPos', v, 3, 16, 0); buf(this.face, 'aSide', null, 1, 16, 12); this.nv = v.length / 4;
    // pieces of paint, taken where the painting has paint
    const S = 160, k = document.createElement('canvas'); k.width = k.height = S; const x = k.getContext('2d', { willReadFrequently: true }); x.drawImage(img, 0, 0, S, S);
    const px = x.getImageData(0, 0, S, S).data; let seed = 7; const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
    const P = [], N = o.pieces || 6500;
    for (let n = 0, guard = 0; n < N && guard < N * 40; guard++) { const u = rnd(), w = rnd(), i = ((w * S | 0) * S + (u * S | 0)) * 4;
      const sat = Math.max(px[i], px[i + 1], px[i + 2]) - Math.min(px[i], px[i + 1], px[i + 2]), dark = 255 - Math.min(px[i], px[i + 1], px[i + 2]);
      if (rnd() * 330 > dark * .55 + sat * .75) continue;
      const away = rnd() < .17 && sat + (dark > 235 ? 90 : 0) > 80, big = Math.pow(rnd(), 4.2); P.push(u, w, away ? .0022 + .011 * Math.pow(rnd(), 3) : .004 + .05 * big, away ? 1 : 0, rnd(), rnd(), rnd(), rnd()); n++; }
    this.np = P.length / 8;
    this.vp = gl.createVertexArray(); gl.bindVertexArray(this.vp); buf(this.part, 'aQ', [-1, -1, 1, -1, -1, 1, 1, 1], 2, 8, 0); buf(this.part, 'aP', P, 4, 32, 0, 1); buf(this.part, 'aR', null, 4, 32, 16, 1);
    this.vf = gl.createVertexArray(); gl.bindVertexArray(this.vf); buf(this.fog, 'aQ', [-1, -1, 1, -1, -1, 1, 1, 1], 2, 8, 0);
    gl.bindTexture(gl.TEXTURE_2D, gl.createTexture()); gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, img); gl.generateMipmap(gl.TEXTURE_2D);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    const an = gl.getExtension('EXT_texture_filter_anisotropic'); if (an) gl.texParameterf(gl.TEXTURE_2D, an.TEXTURE_MAX_ANISOTROPY_EXT, 4);
    gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
    box.appendChild(canvas); box.dataset.burst = 'on';
    canvas.addEventListener('webglcontextlost', () => { cancelAnimationFrame(this.id); canvas.remove(); delete box.dataset.burst; this.lost = true; this.done?.(); });
    this.t = END; new ResizeObserver(() => { this.size(); this.draw(this.t); }).observe(box); this.size();
  }
  size() {
    const r = this.box.getBoundingClientRect(), b = r.width, mid = r.left + b / 2, vw = document.documentElement.clientWidth;   // the exact width, not a rounded one: no jump at the end
    this.w = Math.min(b * this.reach[0], 2 * Math.max(mid, vw - mid)); this.h = b * this.reach[1];   // up to the far side of the screen. The section around it cuts the rest (overflow: hidden)
    const d = Math.min(devicePixelRatio || 1, 2); this.canvas.width = this.w * d; this.canvas.height = this.h * d; this.canvas.style.width = this.w + 'px'; this.canvas.style.height = this.h + 'px';
    // the box is the painting with its frame
    this.fit = [b / this.w / this.frame, b / this.h / this.frame];
  }
  // draw one moment: t = seconds after play()
  draw(t) {
    const gl = this.gl, s = t - WAIT, T = paintTime(s), dt = 1 / 50, blur = Math.max(.0004, T - paintTime(s - dt)); this.t = t;
    const orbit = s > 0 ? smooth(.05, 1.5, s) * (1 - smooth(1.45, 2.85, s)) : 0, kick = s > 0 ? Math.exp(-s * 4.6) * Math.sin(s * 23) : 0;
    const yaw = -.54 * orbit + kick * .05, pit = .2 * orbit - kick * .1, near = .05 * smooth(-WAIT, 0, s) * (1 - smooth(2, 2.9, s)) + .1 * orbit;
    const cy = Math.cos(yaw), sy = Math.sin(yaw), cp = Math.cos(pit), sp = Math.sin(pit);
    const R = [cy, sp * sy, -cp * sy, 0, cp, sp, sy, -sp * cy, cp * cy], flash = s > 0 ? Math.exp(-s / .055) : 0;
    const light = .74 + .26 * smooth(1.6, 2.9, s) + .3 * flash;
    gl.viewport(0, 0, this.canvas.width, this.canvas.height); gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT);
    const use = (p, more) => { gl.useProgram(p.p); const u = p.u, f = (n, x) => u[n] && gl.uniform1f(u[n], x);
      gl.uniform2f(u.uC, ...this.c); gl.uniformMatrix3fv(u.uR, false, R); gl.uniform2f(u.uFit, ...this.fit); if (u.uPush) gl.uniform3f(u.uPush, 0, 0, near * 1.6 - (s > 0 ? Math.exp(-s * 9) * .16 : 0));
      f('uD', 2.5); f('uT', T); f('uS', s); f('uLight', light); f('uFlash', flash); for (const n in more) f(n, more[n]); };
    use(this.face, { uOpen: smooth(2.55, 3.05, s) , uEdge: this.frame, uIn: 1, uSlit: this.slit ? 1 : 0 });
    gl.bindVertexArray(this.va); gl.drawArrays(gl.TRIANGLES, 0, this.nv);
    if (s > 0 && T < 1.3) { use(this.part, { uBlur: blur }); gl.bindVertexArray(this.vp); gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, this.np);
      use(this.fog, { uZ: .22 }); gl.bindVertexArray(this.vf); gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4); }
  }
  play(speed = 1) {
    if (this.lost) return Promise.resolve();
    cancelAnimationFrame(this.id); this.done?.();
    return new Promise(ok => { this.done = ok; let t = 0, last = 0;
      const step = now => { t += last ? Math.min(.034, (now - last) / 1000) * speed : 0; last = now;   // a slow phone plays slower, it never skips the shot
        this.draw(Math.min(t, WAIT + END)); if (t < WAIT + END) this.id = requestAnimationFrame(step); else ok(); };
      this.draw(0); this.id = requestAnimationFrame(step); });
  }
}
PaintBurst.END = WAIT + END; self.PaintBurst = PaintBurst;
})();
