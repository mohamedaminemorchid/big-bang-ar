"""EXAMPLE ONLY: how the mask photo (untitled-2017) was straightened and joined from 1 full and 4 close photos.
Corner positions, sizes and file paths below are for that painting. To reuse it: change U, L(...), O, I, W, H.
O = the 4 outer corners of the frame in the full photo, I = the 4 corners of the opening (top left, top right, bottom right, bottom left)."""
import cv2,numpy as np
U='/mnt/user-data/uploads/'
L=lambda n: cv2.imread(U+n+'-image.jpg')
full=L('133846f3'); parts=dict(tl=L('ed18d95a'),tr=L('58180f07'),br=L('5184632a'),bl=L('5c71f8e6'))
O=np.float32([[113,434],[1382,426],[1308,1884],[181,1870]]); I=np.float32([[286,595],[1207,596],[1165,1731],[326,1714.5]])
# proportions recovered from perspective (principal point at the middle)
def aspect(q,f,W=1512,H=2016):
    HH=cv2.getPerspectiveTransform(np.float32([[0,0],[1,0],[1,1],[0,1]]),q-np.float32([W/2,H/2])); K=np.diag([1/f,1/f,1]); a,b=K@HH[:,0],K@HH[:,1]
    return np.linalg.norm(a)/np.linalg.norm(b), abs(a@b)/np.linalg.norm(a)/np.linalg.norm(b)
for f in (1400,1500,1600,1700): print(f,'outer w/h %.3f skew %.3f'%aspect(O,f),'inner %.3f skew %.3f'%aspect(I,f))
print('measured outer',42/52,'inner',34/43)
S=50; W,H=42*S,52*S                                   # 50 px per cm
rect=lambda x0,y0,x1,y1: np.float32([[x0,y0],[x1,y0],[x1,y1],[x0,y1]])
Hf=cv2.getPerspectiveTransform(O,rect(0,0,W,H))
inn=cv2.perspectiveTransform(I[None],Hf)[0]; print('opening in frame coords cm',np.round(inn/S,2).tolist())
x0,y0=np.round((inn[0]+inn[3])[0]/2),np.round((inn[0]+inn[1])[1]/2); x1,y1=np.round((inn[1]+inn[2])[0]/2),np.round((inn[2]+inn[3])[1]/2)
open_=tuple(int(v) for v in (x0,y0,x1,y1)); print('opening px',open_,'cm',(x1-x0)/S,(y1-y0)/S)
Hi=cv2.getPerspectiveTransform(I,rect(*open_))
def warp(im,M): return cv2.warpPerspective(im,M,(W,H),flags=cv2.INTER_CUBIC,borderMode=cv2.BORDER_REPLICATE)
inner=np.zeros((H,W),np.uint8); inner[open_[1]:open_[3],open_[0]:open_[2]]=255
refF,refI=warp(full,Hf),warp(full,Hi)
np.save('open.npy',np.array(open_)); 
sift=cv2.SIFT_create(12000); g=lambda x: cv2.createCLAHE(3,(8,8)).apply(cv2.cvtColor(x,cv2.COLOR_BGR2GRAY))
def register(im,ref,mask):
    ka,da=sift.detectAndCompute(g(im),None); r=cv2.GaussianBlur(g(ref),(0,0),1.2); kb,db=sift.detectAndCompute(r,mask)
    m=[p[0] for p in cv2.FlannBasedMatcher(dict(algorithm=1,trees=5),dict(checks=80)).knnMatch(da,db,k=2) if p[0].distance<.75*p[1].distance]
    M,k=cv2.findHomography(np.float32([ka[x.queryIdx].pt for x in m]),np.float32([kb[x.trainIdx].pt for x in m]),cv2.RANSAC,6)
    return M,int(k.sum()),len(m)
def fuse(ref,mask):
    """Each spot comes from the one close photo that shows it best, so highlights are never doubled."""
    dis=cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM); gr=cv2.GaussianBlur(g(ref),(0,0),2)
    yy,xx=np.mgrid[0:H,0:W].astype(np.float32); R=ref.astype(np.float32); low=cv2.GaussianBlur(R,(0,0),14); D,Q=[R-low],[np.full((H,W),.02,np.float32)]
    for n,im in parts.items():
        M,k,t=register(im,ref,mask); q=cv2.warpPerspective(im,M,(W,H),flags=cv2.INTER_CUBIC)
        e=np.zeros(im.shape[:2],np.uint8); e[20:-20,20:-20]=255; v=(cv2.warpPerspective(e,M,(W,H))>250).astype(np.uint8)
        fl=cv2.GaussianBlur(dis.calc(gr,cv2.GaussianBlur(g(q),(0,0),2),None),(0,0),12); mag=np.linalg.norm(fl,axis=2)
        q=cv2.remap(q,xx+fl[...,0],yy+fl[...,1],cv2.INTER_CUBIC,borderMode=cv2.BORDER_REPLICATE).astype(np.float32); v=cv2.remap(v,xx+fl[...,0],yy+fl[...,1],cv2.INTER_NEAREST)
        D.append(q-cv2.GaussianBlur(q,(0,0),14)); d=np.minimum(cv2.distanceTransform(v,cv2.DIST_L2,5),700)/700
        jac=np.abs(cv2.Sobel(fl[...,0],cv2.CV_32F,1,0)/8)+np.abs(cv2.Sobel(fl[...,1],cv2.CV_32F,0,1)/8)      # stretched = not trusted
        hi=lambda z: cv2.GaussianBlur(np.maximum(z,0).mean(2),(0,0),8); glare=hi(D[-1])/(hi(R-low)+2.5)       # sparkle that the full photo does not have
        good=cv2.erode(((mag<14)&(jac<.12)).astype(np.uint8),np.ones((25,25)))
        Q.append(cv2.GaussianBlur((np.where(good>0,d,0)/np.clip(glare,1,None)**2.5).astype(np.float32),(0,0),9))
    best=np.argmax(np.stack(Q),0); w=[cv2.GaussianBlur((best==k).astype(np.float32),(0,0),5) for k in range(len(D))]; tot=sum(w)
    return np.clip(low+sum(d*(x/tot)[...,None] for d,x in zip(D,w)),0,255).astype(np.uint8)
frame_mask=cv2.bitwise_not(inner)
F=fuse(refF,frame_mask); C=fuse(refI,inner)
out=np.where(inner[...,None]>0,C,F)
# soften the lamp's hard shadow inside the frame (75% of the step)
lin=(out.astype(np.float32)/255)**2.2; X0,Y0,X1,Y1=open_; can=lin[Y0:Y1,X0:X1]; lum=can.mean(2); h_,w_=lum.shape
def step(prof,lo,hi):
    p=cv2.GaussianBlur(np.log(prof+1e-4)[:,None].astype(np.float32),(0,0),3)[:,0]; d=np.gradient(p); k=lo+int(np.argmax(np.abs(d[lo:hi]))); return k
rowp=np.median(lum[:, int(w_*.15):int(w_*.8)],1); colp=np.median(lum[int(h_*.2):int(h_*.6)],0)
e1=step(rowp,15,90); e2=step(rowp,e1+40,260); c1=step(colp,int(w_*.85),w_-15); print('shadow edges: top',e1,e2,'right',w_-c1)
m=lambda p,a,b: float(np.median(p[a:b])); g2=np.log(m(rowp,e2+15,e2+60)/m(rowp,e2-60,e2-15)); g1=np.log(m(rowp,e1+12,e1+45)/m(rowp,max(3,e1-30),e1-10))+g2; gc=np.log(m(colp,c1-70,c1-15)/m(colp,c1+15,min(w_-4,c1+70)))
print('steps x',[round(float(np.exp(v)),2) for v in (g1,g2,gc)])
G=np.zeros_like(lum); G[:e2]=max(g2,0); G[:e1]=max(g1,0); G[:,c1:]=np.maximum(G[:,c1:],max(gc,0)); G=cv2.GaussianBlur(G,(0,0),6)*.75
can*=np.exp(np.minimum(G,1.4))[...,None]
v=lin**(1/2.2); v=np.clip(v,0,1)**.86; out=(np.clip(v,0,1)*255).astype(np.uint8); cv2.imwrite('front_raw.png',out); cv2.imwrite('ref.png',np.where(inner[...,None]>0,refI,refF))
r=cv2.imread('ref.png'); a=np.hstack([cv2.resize(r,None,fx=.38,fy=.38,interpolation=3),cv2.resize(out,None,fx=.38,fy=.38,interpolation=3)]); cv2.imwrite('st_a.jpg',a)
z=lambda x,y: np.hstack([r[y:y+480,x:x+640],out[y:y+480,x:x+640]]); cv2.imwrite('st_b.jpg',np.vstack([z(500,900),z(0,0),z(1450,2100)]))
