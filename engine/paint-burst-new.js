/* PaintBurst: a blank canvas, clear bags of paint hanging in front of it, one shot through the bags and the cloth, and the real painting is born from its own paint.
   No library. Needs WebGL2 (iPhone iOS 15+, any recent Chrome). Without it, or with
   "reduce motion" on, nothing is drawn and the normal photo in the page stays visible.

   const burst = await PaintBurst.create(boxElement, { image: 'front.jpg', center: [0.487, 0.436] });
   burst?.play();          // play(.45) = slow motion. Returns a promise, resolved when the paint has landed
   Options: frame: false (no frame), bags: false (no hanging paint), slit: false (no cut in the canvas).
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
  return mix(.05,.12+r*(.42+.62*ray)+.07*ns(uv*16.),smoothstep(.04,.08,r));}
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
uniform sampler2D uImg; uniform float uS,uOpen,uLight,uFlash,uEdge,uIn,uSlit,uJar,uSway,uMuz;
void main(){
  vec2 p=vP.xy;
  if(vS<-.5){ // soft shadow on the wall
    vec2 q=abs(p-vec2(.02,-.045))-vec2(uEdge-.05);float d=length(max(q,0.))+min(max(q.x,q.y),0.);
    o=vec4(0,0,0,.62*pow(1.-smoothstep(-.05,.17,d),1.6));return;}
  if(vS>3.5){o=vec4(vec3(.93,.91,.88)*(vS>5.5?.3:vS>4.5?.42:.62)*uLight+vec3(1.,.7,.4)*uFlash*.3,1.);return;}
  if(vS>.5){o=vec4(vec3(vS>2.5?.085:vS>1.5?.03:.05)*uLight,1.)*uIn;return;}
  float m=max(abs(p.x),abs(p.y));
  if(m>.5){ // floating frame with its dark gap
    if(uIn<.004)discard;
    float gap=smoothstep(.5,.502,m)*(1.-smoothstep(.512,.514,m));
    float lip=smoothstep(uEdge-.004,uEdge,m)*.05;
    vec3 c=mix(vec3(.105,.1,.095)+lip+.02*(p.y-p.x),vec3(.012),gap);
    o=vec4(c*uLight+vec3(1.,.55,.25)*uFlash*.12,1.)*uIn;return;}
  vec2 uv=vec2(p.x+.5,.5-p.y),d=uv-uC;float r=length(d);
  // the shock runs through the cloth
  float s=max(uS-.2,0.),wave=sin(r*46.-s*30.)*exp(-s*3.4)*exp(-r*2.2)*smoothstep(0.,.03,s)*smoothstep(s*1.9+.03,s*1.9-.12,r);
  vec2 u2=uv+d/max(r,1e-3)*wave*.0045;
  // the cut stays closed until the end
  if(uSlit>.5){float y=(uv.y-.452)/.25,w=.017*sqrt(max(0.,1.-y*y))*(1.-uOpen)*smoothstep(.05,.075,length(d*vec2(1.,1.15)));
    float ax=abs(d.x);u2.x+=sign(d.x)*w*(1.-smoothstep(0.,.07,ax));}
  vec3 img=texture(uImg,u2).rgb;
  float ink=1.-min(img.r,min(img.g,img.b));
  float weave=.5+.25*sin(p.x*1500.)+.25*sin(p.y*1500.);
  vec3 cloth=vec3(.955,.945,.925)-.012*weave-.03*fbm(p*7.);
  for(int i=-1;i<2;i++){float j=float(i),z=.28-.12*j;vec2 k=uv-uC-vec2(j*.022-.42*z+uSway*.02,.13*z);
    cloth*=1.-uJar*.3*(1.-smoothstep(-.03,.03+.03*z,max(abs(k.x)-.026,abs(k.y)-.1)));}
  if(uS>.19){ // the hole of the real painting, cut into the empty cloth
    vec2 q=d/max(r,1e-4);float near=1.-smoothstep(.052,.07,length(d*vec2(1.,1.1)));
    vec3 soft=textureLod(uImg,uv,4.2).rgb,photo=texture(uImg,uv).rgb;
    float dark=1.-smoothstep(.3,.52,max(soft.r,max(soft.g,soft.b)));
    float red=smoothstep(.10,.22,photo.r-photo.b);
    float hole=dark*near;
    float lift=(1.-smoothstep(.03,.1,r))*(1.-hole);
    cloth*=1.-.34*lift*(.6-dot(q,vec2(.6,-.6)));cloth+=.08*lift*max(0.,dot(q,vec2(.7,-.7)));
    cloth=mix(cloth,mix(photo,vec3(dot(photo,vec3(.33))*.6),red),hole);}
  cloth+=vec3(1.,.62,.28)*uMuz*(.12+.4*uv.x);
  float land=smoothstep(0.,.075,uT-landing(uv)+(ink-.55)*.07);
  if(uS<0.)land=0.;
  vec3 c=mix(cloth,img,land);
  float wet=land*(1.-smoothstep(.1,.5,uT-landing(uv)));
  c*=mix(uLight*(1.1-.5*length(p-vec2(-.12,.2))),1.,smoothstep(.86,1.,uLight));
  c*=1.-wave*.3;
  c+=wet*ink*.1*pow(ns(uv*90.),3.);
  c+=vec3(1.,.72,.42)*uFlash*exp(-r*r*16.);
  o=vec4(c,1.);
}`;
const PART_V = COMMON + CAMERA + `
in vec2 aQ; in vec4 aP; in vec4 aR; // aP: place on the canvas, size, flies away?
uniform float uBlur,uAsp;
out vec2 vL; out vec2 vUv; out float vA,vZ,vSeed,vSize,vD;
bool flies(){return aP.w-2.*floor(aP.w*.5)>.5||aR.z>.4;}
vec3 path(float t,float land,float t0){
  float q=clamp((t-t0)/(land-t0),0.,1.),jar=floor(aP.w*.5)-1.;
  vec3 a=vec3(uC.x-.5+jar*.022,.5-uC.y+(aR.y-.5)*.19,.28-.12*jar),b=vec3(aP.x-.5,.5-aP.y,0.);
  vec2 dir=normalize(b.xy-vec2(uC.x-.5,.5-uC.y)+1e-4);
  if(flies()){ // back towards the gun, slowed by the air, then down
    float u=t-t0,go=1.-exp(-max(u,0.)*(4.2+3.*aR.x)),far=length(b.xy-a.xy);
    float k=mod(aP.w,2.)>.5?.25+aR.y*.95:far*(.55+.75*aR.y);
    vec3 p=a+vec3(dir*k,0.)*go*(.35+.65*aR.z)+vec3(0.,0.,(aR.z-.22)*1.65*go);
    p.y-=1.5*u*u;return p;}
  float e=1.-pow(1.-q,1.5);vec3 p=mix(a,b,e);
  p.z=a.z*(1.-q)*(1.-q)+aR.z*.9*q*(1.-q);
  return p;}
void main(){
  float jr=floor(aP.w*.5),land=max(landing(aP.xy),.1+.01*jr),t0=.008*jr+aR.w*aR.w*.05;
  if(flies())land=.6+aR.x*.45;
  float q=(uT-t0)/(land-t0);
  vL=aQ;vUv=aP.xy;vSeed=aR.x*91.+aR.y*17.;vSize=aP.z;vD=mod(aP.w,2.);
  if(q<=0.||q>=1.){gl_Position=vec4(9,9,9,1);vA=0.;vZ=0.;return;}
  vec3 p=path(uT,land,t0),b=path(uT-uBlur,land,t0);
  vZ=(uR*p).z;
  float grow=smoothstep(0.,.06,q);
  vA=(flies()?1.-smoothstep(.5,1.,q):1.-smoothstep(.93,1.,q))*grow;
  float an=(1.-q)*(aR.y-.5)*7.;
  vec2 k=mat2(cos(an),sin(an),-sin(an),cos(an))*aQ*aP.z;
  vec3 v=mix(uR*(p-b),p-b,smoothstep(.72,1.,q));float len=length(v.xy);
  if(len>1e-5){vec2 n=v.xy/len;k+=n*dot(k,n)*max(min(len/aP.z*.6,9.),1.25*(1.-smoothstep(.55,.9,q)));}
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
const FOG_V = COMMON + CAMERA + `in vec2 aQ;out vec2 vL;flat out float vK;
void main(){vL=aQ;vK=float(gl_InstanceID);float out_=1.-exp(-uT*9.);
  vec3 c=vec3(uC.x-.5,.5-uC.y,.1+vK*.17*out_);float size=(.62+.1*vK);
  gl_Position=project(c+transpose(uR)*vec3(aQ*size,0.));}`;
const FOG_F = COMMON + `in vec2 vL;flat in float vK;out vec4 o;uniform float uS,uFlash;
void main(){
  float r=length(vL),g=(.1+.76*(1.-exp(-uT*6.5)));vec2 n=vL/g;float s=vK*13.7;
  float w=fbm(n*2.+s),f=fbm(n*2.6+w*2.1+s+vec2(uT*.6,0.)),edge=1.-smoothstep(.42,.93,r/g+.5*(w-.5));
  float life=smoothstep(.025,.1,uT)*(1.-smoothstep(.3,.62,uT));
  float mist=smoothstep(.3,.8,f)*edge*life*(.5-.03*vK);
  float ridge=1.-abs(2.*fbm(n*3.1+vec2(w,-w)*1.5+s*2.)-1.),thin=smoothstep(.945,.985,ridge)*smoothstep(.45,.62,ns(n*2.3+s))*(1.-smoothstep(.34,.66,r/g))*life;
  float ridge2=1.-abs(2.*fbm(n*3.1+vec2(w,-w)*1.5+s*2.+vec2(.012,.02))-1.);
  float hue=ns(n*1.5+s*1.9)+.25*(f-.5);
  vec3 c=mix(vec3(.78,.05,.035),vec3(.95,.34,.04),smoothstep(.35,.62,hue));c=mix(c,vec3(.09,.05,.035),smoothstep(.63,.8,hue));
  vec3 m=c*(.55+.75*f),t=c*.95+vec3(1.,.93,.85)*clamp((ridge-ridge2)*9.,0.,.8);
  float a=mist+thin*(1.-mist);o=vec4((m*mist+t*thin*(1.-mist)),a);
  if(uS<0.)o=vec4(0.);
  if(vK<.5){float q=r*.62,fl=uFlash*(exp(-q*q*26.)*1.1+exp(-q*q*5.)*.28);o+=vec4(vec3(1.,.8,.52)*fl,fl*.35);}
}`;
// thin clear plastic bags of paint on a thread: red, orange, black
const JAR_V = COMMON + CAMERA + `in vec2 aQ;out vec2 vL;flat out int vI;flat out float vHit;uniform float uSway,uS;
void main(){float j=float(gl_InstanceID)-1.;vI=gl_InstanceID;vL=vec2(aQ.x*.075,aQ.y>0.?1.1:-.2);
  vHit=max(0.,uS-.06*(j+1.));
  float w=uSway*(1.+.25*j)+(vHit>0.?1.7*sin(vHit*17.+j)*exp(-vHit*1.7):0.),sw=w*.03*(1.1-vL.y);
  vec3 wide=normalize(mix(vec3(1,0,0),transpose(uR)*vec3(1,0,0),.62)+vec3(0.,0.,.12*sin(j+uSway)));
  gl_Position=project(vec3(uC.x-.5+j*.022,.5-uC.y+vL.y,.28-.12*j-(vHit>0.?sw*.8:0.))+wide*vL.x+vec3(sw,0.,0.));}`;
const JAR_F = COMMON + `in vec2 vL;flat in int vI;flat in float vHit;out vec4 o;uniform float uSway,uLight;
float box(vec2 p,vec2 b,float r){vec2 q=abs(p)-b+r;return length(max(q,0.))+min(max(q.x,q.y),0.)-r;}
float relief(vec2 p,float s){return fbm(vec2(p.x*38.+s,p.y*9.+s))*.7+.3*ns(vec2(p.x*120.+s,p.y*26.));}
void main(){
  float s=float(vI)*7.3;vec3 paint=vI==0?vec3(.80,.035,.04):vI==1?vec3(.93,.25,.02):vec3(.035,.03,.03);
  vec2 p=vL;float px=fwidth(p.y);
  float hit=vHit,push=hit>0.?1.-exp(-hit*26.):0.;
  float tear=length(p*vec2(1.,.75))-push*(.02+hit*1.25)*(.6+.8*ns(p*42.+float(vI)*9.));   // it opens from the bullet hole
  p.x/=1.+push*.55*exp(-p.y*p.y*95.);p.y/=1.+push*.12;                                 // and swells first
  float w=.031+.0022*sin(p.y*38.+s)+.0015*sin(p.y*91.+s);               // soft, uneven sides
  float bag=box(p,vec2(w+.004,.117),.004),in_=box(p-vec2(0.,-.004+.0),vec2(w,.106),.013+.01*ns(vec2(p.y*30.,s)));
  float A=1.-smoothstep(-px,px,bag),F=1.-smoothstep(-px,px*1.5,in_);
  float h=relief(p,s),hx=relief(p+vec2(.0022,0.),s)-h,hy=relief(p+vec2(0.,.005),s)-h,n=p.x/w;
  float round=sqrt(max(0.,1.-n*n));
  vec3 c=vec3(.86,.87,.88);float al=A*.2;                                  // empty plastic
  al+=A*.55*smoothstep(-.004,-.0008,bag);
  vec3 wet=paint*(.5+.75*round)*(.82+.5*h);
  float shine=pow(clamp(.5+hx*4.2-hy*1.6,0.,1.),5.)*1.5+exp(-pow((n+.55+.2*(h-.5))/.085,2.))*.75*smoothstep(.1,.02,abs(p.y-.02)-.05)+exp(-pow((n-.7)/.05,2.))*.35;
  wet+=vec3(1.,.98,.95)*min(shine,1.)*(.35+.4*ns(vec2(p.y*22.,s+p.x*30.)));
  c=mix(c,wet,F);al=mix(al,1.,F);
  c+=A*.35*(1.-smoothstep(.0,.0022,abs(p.y-.111)))+A*.35*(1.-smoothstep(0.,.0018,abs(p.y+.113)));
  if(p.y>.114){float t=1.-smoothstep(.0006,.0006+px,abs(p.x));if(t*.62>al){al=t*.62;c=vec3(.5,.48,.45);}}
  if(hit>0.){float k=smoothstep(-px,px,tear);c+=paint*.8*(1.-smoothstep(0.,.006,tear));al*=k;
    if(p.y<.112)al*=(p.y<.05+.03*ns(vec2(p.x*90.,s)))?1.-smoothstep(.05,.13,hit):1.-smoothstep(1.3,1.7,hit);else al*=1.-smoothstep(1.3,1.7,hit);}
  c*=.42+.68*uLight;o=vec4(clamp(c,0.,1.)*al,al);
}`;
// a lead slug, about 18 mm on an 80 cm canvas, with the air it pushes
const SLUG_V = COMMON + CAMERA + `in vec2 aQ;out vec2 vL;out float vW;uniform float uZ;
void main(){vL=vec2(aQ.x*.5+.5,aQ.y);vec3 eye=transpose(uR)*vec3(0,0,1),side=normalize(cross(vec3(0,0,1),eye)+vec3(0.,1e-4,0.));
  float along=mix(-.03,.95,vL.x);vW=uZ+along;gl_Position=project(vec3(uC.x-.5,.5-uC.y,uZ+along)+side*aQ.y*.075);vL.x=along;}`;
const SLUG_F = COMMON + `in vec2 vL;in float vW;out vec4 o;uniform float uS,uLight;
void main(){
  if(vW<.002)discard;
  float y=vL.y*.075,x=vL.x,px=fwidth(y);
  float hw=x<-.008?.0135*sqrt(max(0.,1.-pow((x+.008)/.02,2.))):.0135;            // round nose
  float body=(1.-smoothstep(hw-px,hw+px,abs(y)))*(1.-smoothstep(.034,.036,x))*step(-.028,x);
  float n=y/.0135,ring=smoothstep(.35,.5,abs(fract(x*110.)-.5))*step(.006,x)*.35;
  vec3 c=vec3(.40,.36,.33)*(.35+.9*sqrt(max(0.,1.-n*n)))*(1.-ring)+vec3(1.,.9,.78)*exp(-pow((n-.45)/.2,2.))*.8+vec3(1.,.5,.2)*.25*smoothstep(.0,.035,x);
  float back=max(x-.03,0.),wide=.008+.05*sqrt(back);
  float wake=exp(-pow(y/wide,2.)*1.6)*exp(-back*3.6)*step(.03,x)*(.35+.65*fbm(vec2(x*26.+uS*60.,y*70.)));
  float cone=abs(abs(y)-(.006+(x+.03)*.42));float bow=(1.-smoothstep(.0007,.0007+px*1.6,cone))*exp(-(x+.03)*15.)*.45;
  float a=max(wake*.55,bow);vec3 k=vec3(.93,.9,.86);
  o=mix(vec4(k*a,a),vec4(c,1.),body);
}`;
const GUN_V = COMMON + CAMERA + `in vec2 aQ;out vec2 vL;
void main(){vL=aQ;gl_Position=project(vec3(uC.x-.5,.5-uC.y,1.62)+transpose(uR)*vec3(aQ*.72,0.));}`;
const GUN_F = COMMON + `in vec2 vL;out vec4 o;uniform float uS,uMuz;
void main(){
  float t=uS+.65;if(t<0.)discard;float r=length(vL);vec2 q=vL/max(r,1e-3);
  float jag=.55+.9*ns(q*5.+3.)*ns(q*13.),fl=uMuz*(exp(-r*r*70./(jag*jag))*1.5+exp(-r*r*7.)*.42)*(1.-smoothstep(.75,1.,r));
  vec2 n=vL/(.25+t*.5)-vec2(-.25*min(t,1.),0.);float f=fbm(n*2.4+7.);
  float sm=smoothstep(.36,.8,f)*(1.-smoothstep(.35,.95,length(n)+.5*(f-.5)))*exp(-t*1.7)*.5*(1.-smoothstep(.75,1.,r));
  vec3 hot=mix(vec3(1.,.42,.1),vec3(1.,.93,.75),clamp(fl,0.,1.));
  o=vec4(vec3(.66,.63,.6)*sm,sm)*(1.-min(fl,1.))+vec4(hot*fl,min(1.,fl*.8));
}`;
// wet paint: three liquid bursts, one per bag, followed ray by ray so they have real shape, light and shine
const WET_V = COMMON + CAMERA + `in vec2 aQ;out vec3 vP;
void main(){vP=vec3(uC.x-.5,.5-uC.y,.36)+transpose(uR)*vec3(aQ*vec2(.9,.72),.1);gl_Position=project(vP);}`;
const WET_F = COMMON + `in vec3 vP;out vec4 o;
uniform mat3 uR;uniform vec3 uPush;uniform float uD,uS,uLight;uniform highp sampler3D uN;
float n3(vec3 p){vec3 i=floor(p),f=fract(p);f=f*f*(3.-2.*f);return texture(uN,(i+f+.5)/32.).r;}
vec3 kW;
float bag(vec3 p,float j){
  float a=uS-.06*j;if(a<=0.)return 9.;
  float g=1.-exp(-a*6.),R=.022+(.20+.015*j)*g+.03*a;
  vec3 c=vec3(uC.x-.5+(j-1.)*.022,.5-uC.y-.16*a*a,.4-.12*j+.03*g);
  vec3 q=p-c;q.y*=.9;float l=length(q);if(l>R*3.4)return l-R*3.;
  vec3 d=q/max(l,1e-4);float s=j*11.3;
  // long towards the gun, wide to the sides, short towards the cloth
  float away=R*(.74+1.75*g*pow(max(d.z,0.),1.6)-.2*max(-d.z,0.)),x=l/away;
  float n=n3(d*3.1+s)*.5+n3(d*7.4+s*1.7)*.36+n3(d*15.+s)*.2,k=l/7.+.004;
  float edge=(x-.2)*.95+(n3(p*24.-d*a*3.+s)-.5)*(.1+.16*g)-n*1.02;               // outline: fingers of paint
  float gap=a<.1?0.:smoothstep(.1,.6,a)*(n3(d*2.3+s*2.+x*.6)*1.5-.42+.55*smoothstep(.5,1.3,a)),env=(edge-.14+.75*gap)*k;
  if(env>.012)return env;
  float open_=smoothstep(.06,.42,a);                                                // the mass opens...
  float core=(edge+.1+.62*open_)*k;
  vec3 P=d*(4.6+1.5*x)+s*1.3;vec2 uv=vec2(n3(P),n3(P+17.7))-.5,uv2=vec2(n3(P*1.9+5.),n3(P*1.9+31.))-.5;
  float bead=n3(d*21.+x*5.+s),w=(.08-.052*smoothstep(.12,.8,a))*(.1+1.8*bead)*(1.3-.5*x);
  float str=min((length(uv)-w)*l/8.,(length(uv2)-w*.8)*l/15.);
  return min(core,max(str,env));
}
float map(vec3 p){
  float a=bag(p,0.),b=bag(p,1.),c=bag(p,2.);
  kW=exp(-vec3(a,b,c)*130.);kW/=kW.x+kW.y+kW.z+1e-6;
  float k=.006,m=min(a,b),h=max(k-abs(a-b),0.)/k;m-=h*h*k*.25;h=max(k-abs(m-c),0.)/k;m=min(m,c)-h*h*k*.25;
  return max(m,.0025-p.z);
}
void main(){
  vec3 eye=transpose(uR)*(vec3(0.,0.,uD)-uPush),rd=normalize(vP-eye),C=vec3(uC.x-.5,.5-uC.y,.34);
  float B=.1+.72*(1.-exp(-uS*6.)),b=dot(eye-C,rd),h=b*b-dot(eye-C,eye-C)+B*B;if(h<0.)discard;h=sqrt(h);
  float t=-b-h,end=-b+h,d=1.;vec3 p;bool hit=false;
  t+=.012*h1(gl_FragCoord.xy);
  for(int i=0;i<44;i++){p=eye+rd*t;d=map(p);if(d<.0016){hit=true;break;}t+=max(d,.0026);if(t>end)break;}
  if(!hit)discard;
  map(p);vec3 w=kW;vec2 e=vec2(1.,-1.)*.0022;
  vec3 n=normalize(e.xyy*map(p+e.xyy)+e.yyx*map(p+e.yyx)+e.yxy*map(p+e.yxy)+e.xxx*map(p+e.xxx));
  vec3 V=-rd,N=uR*n,E=uR*V,L=normalize(vec3(-.35,.75,.62)),H=normalize(L+E),Q=reflect(-E,N);
  vec3 c=w.x*vec3(.80,.022,.028)+w.y*vec3(1.,.29,.012)+w.z*vec3(.028,.022,.021);
  float df=clamp(dot(N,L)*.62+.38,0.,1.),oc=clamp(map(p+n*.022)/.022,0.,1.)*.6+.4;
  float thin=1.-clamp(-map(p-n*.02)/.02,0.,1.);
  vec3 col=c*(.22+1.05*df*df)*oc+c*thin*.28;
  float fr=pow(1.-clamp(dot(N,E),0.,1.),4.);
  float box=smoothstep(.55,.72,Q.y)*smoothstep(-.65,-.3,Q.x)*(1.-smoothstep(.3,.62,Q.x));      // the lamp, seen in the paint
  float side=smoothstep(.72,.86,Q.x)*smoothstep(-.4,.1,Q.y)*.35;
  col+=vec3(1.,.97,.92)*(box*.62+side+pow(max(dot(N,H),0.),90.)*.85)*(.35+.65*oc)+vec3(.55,.52,.5)*fr*.3*oc;
  float fade=1.-smoothstep(.6,1.15,uS);
  o=vec4(clamp(col*(.55+.45*uLight),0.,1.)*fade,fade);
}`;
const LAY_V = `#version 300 es
in vec2 aQ;out vec2 vL;void main(){vL=aQ*.5+.5;gl_Position=vec4(aQ,0.,1.);}`;
const LAY_F = `#version 300 es
precision highp float;in vec2 vL;out vec4 o;uniform sampler2D uImg;void main(){o=texture(uImg,vL);}`;
const smooth = (a, b, x) => { x = Math.min(1, Math.max(0, (x - a) / (b - a))); return x * x * (3 - 2 * x); };
// the bullet touches the first bag at s = 0, the last one at .12, the cloth at .2
const slugAt = s => .4 - 2 * s;
// clock of the paint: the bags open, boom, nearly stopped, then everything lands or falls
const paintTime = s => s <= 0 ? 0 : s < .27 ? 0 : s < .7 ? .215 * (1 - Math.pow(1 - (s - .27) / .43, 2.4)) :
  .215 + .085 * Math.min(1, (s - .7) / 1.02) + (s > 1.6 ? .82 * Math.pow(smooth(1.6, 3.1, s), 1.15) : 0);
const WAIT = 2.6, END = 3.55;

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
    Object.assign(this, { box, canvas, gl, c: o.center || [.5, .5], frame: o.frame === false ? .5 : .5 + (o.frame ?? .045), slit: o.slit !== false, wait: o.bags === false ? .7 : WAIT, jars: o.bags !== false && o.jars !== false, reach: o.reach || [2.6, 1.9] });
    canvas.setAttribute('aria-hidden', 'true');
    canvas.style.cssText = 'position:absolute;left:50%;top:50%;transform:translate(-50%,-50%);pointer-events:none;display:block;max-width:none;z-index:2';
    const prog = (v, f) => { const p = gl.createProgram();
      for (const [t, s] of [[gl.VERTEX_SHADER, v], [gl.FRAGMENT_SHADER, f]]) { const h = gl.createShader(t); gl.shaderSource(h, s); gl.compileShader(h);
        if (!gl.getShaderParameter(h, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(h)); gl.attachShader(p, h); }
      gl.linkProgram(p); if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p));
      const u = {}; for (let i = 0; i < gl.getProgramParameter(p, gl.ACTIVE_UNIFORMS); i++) { const n = gl.getActiveUniform(p, i).name; u[n] = gl.getUniformLocation(p, n); }
      return { p, u }; };
    this.face = prog(FACE_V, FACE_F); this.part = prog(PART_V, PART_F); this.fog = prog(FOG_V, FOG_F); this.jar = prog(JAR_V, JAR_F); this.slug = prog(SLUG_V, SLUG_F); this.gun = prog(GUN_V, GUN_F); this.wet = prog(WET_V, WET_F); this.lay = prog(LAY_V, LAY_F);
    const buf = (p, name, data, size, stride, offset, div) => { if (data) { gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer()); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(data), gl.STATIC_DRAW); }
      const l = gl.getAttribLocation(p.p, name); if (l < 0) return; gl.enableVertexAttribArray(l); gl.vertexAttribPointer(l, size, gl.FLOAT, false, stride, offset); if (div) gl.vertexAttribDivisor(l, 1); };
    // shadow, four sides, front
    const e = this.frame, z = -.055, v = [], quad = (a, b, c, d, s) => [a, b, c, a, c, d].forEach(p => v.push(...p, s));
    quad([-.8, -.85, z], [.85, -.85, z], [.85, .8, z], [-.8, .8, z], -1);
    const c = .5, y = -.05; // edges of the bare canvas, then the frame around it
    quad([-c, -c, y], [-c, -c, 0], [-c, c, 0], [-c, c, y], 4); quad([c, -c, 0], [c, -c, y], [c, c, y], [c, c, 0], 5);
    quad([-c, c, 0], [c, c, 0], [c, c, y], [-c, c, y], 4); quad([-c, -c, y], [c, -c, y], [c, -c, 0], [-c, -c, 0], 6);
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
      const away = rnd() < .17 && sat + (dark > 235 ? 90 : 0) > 80, big = Math.pow(rnd(), 4.2); P.push(u, w, away ? .0022 + .011 * Math.pow(rnd(), 3) : .004 + .05 * big, (away ? 1 : 0) + 2 * (px[i] < 105 ? 2 : px[i + 1] - px[i + 2] > 12 ? 1 : 0), rnd(), rnd(), rnd(), rnd()); n++; }
    this.np = P.length / 8;
    this.vp = gl.createVertexArray(); gl.bindVertexArray(this.vp); buf(this.part, 'aQ', [-1, -1, 1, -1, -1, 1, 1, 1], 2, 8, 0); buf(this.part, 'aP', P, 4, 32, 0, 1); buf(this.part, 'aR', null, 4, 32, 16, 1);
    this.vf = gl.createVertexArray(); gl.bindVertexArray(this.vf); buf(this.fog, 'aQ', [-1, -1, 1, -1, -1, 1, 1, 1], 2, 8, 0);
    this.vj = gl.createVertexArray(); gl.bindVertexArray(this.vj); buf(this.jar, 'aQ', [-1, -1, 1, -1, -1, 1, 1, 1], 2, 8, 0);
    for (const n of ['slug', 'gun', 'wet', 'lay']) { this['v' + n] = gl.createVertexArray(); gl.bindVertexArray(this['v' + n]); buf(this[n], 'aQ', [-1, -1, 1, -1, -1, 1, 1, 1], 2, 8, 0); }
    const M = 32, noise = new Uint8Array(M * M * M).map(() => rnd() * 256);
    gl.activeTexture(gl.TEXTURE1); gl.bindTexture(gl.TEXTURE_3D, gl.createTexture()); gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
    gl.texImage3D(gl.TEXTURE_3D, 0, gl.R8, M, M, M, 0, gl.RED, gl.UNSIGNED_BYTE, noise); gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_MIN_FILTER, gl.LINEAR); gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.pixelStorei(gl.UNPACK_ALIGNMENT, 4); gl.activeTexture(gl.TEXTURE0);
    this.imgTex = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D, this.imgTex); gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, img); gl.generateMipmap(gl.TEXTURE_2D);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    const an = gl.getExtension('EXT_texture_filter_anisotropic'); if (an) gl.texParameterf(gl.TEXTURE_2D, an.TEXTURE_MAX_ANISOTROPY_EXT, 4);
    gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
    box.appendChild(canvas); box.dataset.burst = 'on';
    canvas.addEventListener('webglcontextlost', () => { cancelAnimationFrame(this.id); canvas.remove(); delete box.dataset.burst; this.lost = true; this.done?.(); });
    this.t = this.wait + END; new ResizeObserver(() => { this.size(); this.draw(this.t); }).observe(box); this.size();
    for (const t of [this.wait - .3, this.wait + .1, this.wait + .8, this.t]) this.draw(t);   // prepare everything now, so the first play does not stop
  }
  size() {
    const b = this.box.clientWidth, r = this.box.getBoundingClientRect(), mid = r.left + r.width / 2, vw = document.documentElement.clientWidth;
    this.w = Math.min(b * this.reach[0], 2 * Math.min(mid, vw - mid)); this.h = b * this.reach[1];   // never wider than the screen
    // while it moves, at most this.budget points per picture; the still picture at the end is full quality
    const full = Math.min(devicePixelRatio || 1, 2), d = this.moving ? Math.min(full, Math.sqrt(this.budget / (this.w * this.h))) : full;
    this.canvas.width = this.w * d; this.canvas.height = this.h * d; this.canvas.style.width = this.w + 'px'; this.canvas.style.height = this.h + 'px';
    // smoke, threads and drops fade out before the layer ends, never cut in a line
    const side = this.w < vw - 2 ? 9 : 0, m = `linear-gradient(to right,transparent,#000 ${side}%,#000 ${100 - side}%,transparent),linear-gradient(to bottom,transparent,#000 20%,#000 90%,transparent)`;
    this.canvas.style.webkitMaskImage = this.canvas.style.maskImage = m; this.canvas.style.webkitMaskComposite = 'source-in'; this.canvas.style.maskComposite = 'intersect';
    // the box is the painting with its frame
    this.fit = [b / this.w / this.frame, b / this.h / this.frame];
  }
  // draw one moment: t = seconds after play()
  draw(t) {
    const gl = this.gl, s = t - this.wait, T = paintTime(s), dt = 1 / 50, blur = Math.max(.0004, T - paintTime(s - dt)); this.t = t;
    const orbit = this.jars ? smooth(-1.9, -.8, s) * (1 - smooth(1.55, 2.8, s)) : smooth(.02, 1.05, s) * (1 - smooth(1.55, 2.8, s)), hit = s - .2, kick = hit > 0 ? Math.exp(-hit * 4.6) * Math.sin(hit * 23) : 0;
    const yaw = 1.02 * orbit + kick * .05, pit = .1 * orbit - kick * .1, near = .05 * smooth(-this.wait, 0, s) * (1 - smooth(2, 2.9, s))  - .12 * orbit;
    const cy = Math.cos(yaw), sy = Math.sin(yaw), cp = Math.cos(pit), sp = Math.sin(pit);
    const R = [cy, sp * sy, -cp * sy, 0, cp, sp, sy, -sp * cy, cp * cy], flash = 0, muz = this.jars && s > -.65 ? Math.exp(-(s + .65) / .075) : 0;
    const jars = this.jars && s < 1.9, shade = this.jars ? 1 - smooth(.05, .22, s) : 0, sway = Math.sin(t * 2.3) * .55 * Math.exp(-t * .5);
    const light = .87 + .13 * smooth(1.7, 2.9, s);
    gl.viewport(0, 0, this.canvas.width, this.canvas.height); gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT);
    const use = (p, more) => { gl.useProgram(p.p); const u = p.u; u.uN && gl.uniform1i(u.uN, 1); const f = (n, x) => u[n] && gl.uniform1f(u[n], x);
      gl.uniform2f(u.uC, ...this.c); gl.uniformMatrix3fv(u.uR, false, R); gl.uniform2f(u.uFit, ...this.fit); if (u.uPush) gl.uniform3f(u.uPush, -.36 * orbit * Math.min(1, 1.02 / this.fit[0]), 0, near * 1.6 - (hit > 0 ? Math.exp(-hit * 9) * .1 : 0));
      f('uD', 2.5); f('uT', T); f('uS', s); f('uLight', light); f('uFlash', flash); f('uMuz', muz); for (const n in more) f(n, more[n]); };
    use(this.face, { uOpen: smooth(.5, 1, s) , uEdge: this.frame, uIn: this.frame > .5 ? 1 - smooth(-this.wait - .01, -this.wait + .45, s) + smooth(2.95, 3.45, s) : 0, uSlit: this.slit ? 1 : 0, uJar: shade, uSway: sway });
    gl.bindVertexArray(this.va); gl.drawArrays(gl.TRIANGLES, 0, this.nv);
    const quad = (n, more) => { use(this[n], more); gl.bindVertexArray(this['v' + n]); gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4); };
    if (this.jars && s > -.65 && s < .7) quad('slug', { uZ: slugAt(s) });
    if (jars) { use(this.jar, { uSway: sway }); gl.bindVertexArray(this.vj); gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, 3); }
    if (this.jars && s > -.65 && s < 1.6) quad('gun', {});
    if (s > 0 && T < 1.3) { use(this.part, { uBlur: blur }); gl.bindVertexArray(this.vp); gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, this.np); }
    if (this.jars && s > 0 && s < 1.15) this.drawWet(quad);
    if (s > 0 && T < 1.3) {use(this.fog, {}); gl.bindVertexArray(this.vf); gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, 6); }
  }
  drawWet(quad) {
    const gl = this.gl, k = .6, w = Math.ceil(this.canvas.width * k), h = Math.ceil(this.canvas.height * k);
    if (!this.fbo) { this.fbo = gl.createFramebuffer(); this.fboTex = gl.createTexture(); }
    if (this.fw !== w || this.fh !== h) { this.fw = w; this.fh = h; gl.bindTexture(gl.TEXTURE_2D, this.fboTex); gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, w, h, 0, gl.RGBA, gl.UNSIGNED_BYTE, null);
      for (const [p, v] of [[gl.TEXTURE_MIN_FILTER, gl.LINEAR], [gl.TEXTURE_MAG_FILTER, gl.LINEAR], [gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE]]) gl.texParameteri(gl.TEXTURE_2D, p, v);
      gl.bindFramebuffer(gl.FRAMEBUFFER, this.fbo); gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, this.fboTex, 0); gl.bindTexture(gl.TEXTURE_2D, this.imgTex); }
    gl.bindFramebuffer(gl.FRAMEBUFFER, this.fbo); gl.viewport(0, 0, w, h); gl.clear(gl.COLOR_BUFFER_BIT); quad('wet', {});
    gl.bindFramebuffer(gl.FRAMEBUFFER, null); gl.viewport(0, 0, this.canvas.width, this.canvas.height);
    gl.bindTexture(gl.TEXTURE_2D, this.fboTex); gl.useProgram(this.lay.p); gl.bindVertexArray(this.vlay); gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4); gl.bindTexture(gl.TEXTURE_2D, this.imgTex);
  }
  play(speed = 1) {
    if (this.lost) return Promise.resolve();
    cancelAnimationFrame(this.id); this.done?.();
    return new Promise(ok => { this.done = ok; let t = 0, last = 0, n = 0, sum = 0; this.moving = true; this.budget ??= 1.7e6; this.size();
      const step = now => { t += last ? Math.min(.034, (now - last) / 1000) * speed : 0; 
        if (last && ++n > 6) { sum += now - last; if (n === 24) { if (sum / 18 > 20 && this.budget > 5e5) { this.budget *= .62; this.size(); } n = sum = 0; } }   // too slow: draw fewer points
        last = now;   // a slow phone plays slower, it never skips the shot
        this.draw(Math.min(t, this.wait + END)); if (t < this.wait + END) this.id = requestAnimationFrame(step); else { this.moving = false; this.size(); this.draw(this.wait + END); ok(); } };
      this.draw(0); this.id = requestAnimationFrame(step); });
  }
}
self.PaintBurst = PaintBurst;
})();
