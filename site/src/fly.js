export function shade(h,k){const n=parseInt(h.slice(1),16),f=c=>Math.max(0,Math.min(255,k<0?c*(1+k):c+(255-c)*k))|0;return `rgb(${f(n>>16)},${f(n>>8&255)},${f(n&255)})`}
// a Drosophila from above, head up, in a 200-unit box
export function drawFly(c,g,o={}){
 const L=(pts,w,col)=>{c.strokeStyle=col;c.lineWidth=w;c.lineCap=c.lineJoin='round';c.beginPath();pts.forEach((p,i)=>i?c.lineTo(...p):c.moveTo(...p));c.stroke()};
 const el=(x,y,a,b,r,f)=>{c.fillStyle=f;c.beginPath();c.ellipse(x,y,a,b,r,0,7);c.fill()};
 const leg=shade(g.body,-.42);
 for(const s of[-1,1]){const m=p=>p.map(([x,y])=>[x*s,y]);
  L(m([[8,-26],[27,-41],[31,-62],[38,-74]]),3,leg);L(m([[12,-12],[40,-14],[56,4],[66,12]]),3,leg);L(m([[9,2],[34,18],[45,48],[56,64]]),3,leg);
  L(m([[31,-62],[38,-74],[43,-78]]),1.6,leg);L(m([[56,4],[66,12],[72,14]]),1.6,leg);L(m([[45,48],[56,64],[61,72]]),1.6,leg)}
 const ab=c.createRadialGradient(-6,18,2,0,30,34);ab.addColorStop(0,shade(g.body,.3));ab.addColorStop(1,shade(g.body,-.25));
 c.save();c.beginPath();c.ellipse(0,28,17,31,0,0,7);c.clip();c.fillStyle=ab;c.fillRect(-20,-5,40,70);
 for(let i=0;i<g.str;i++){const y=8+i*(46/g.str);c.strokeStyle=shade(g.body,-.78);c.lineWidth=3+i*.9;c.beginPath();c.moveTo(-20,y-1);c.quadraticCurveTo(0,y+7,20,y-1);c.stroke()}
 c.fillStyle=shade(g.body,-.8);c.fillRect(-20,51,40,12);c.restore();
 for(const s of[-1,1]){c.save();c.scale(s,1);c.translate(8,-14);c.rotate(-.30);
  const w=new Path2D('M0 0C10 6 27 24 27 56C27 78 16 92 7 92C-3 92 -8 66 -6 40C-5 20 -4 8 0 0Z');
  const wg=c.createLinearGradient(-8,0,28,90);wg.addColorStop(0,'rgba(255,236,196,.50)');wg.addColorStop(.6,'rgba(255,214,140,.24)');wg.addColorStop(1,'rgba(255,240,210,.42)');
  c.fillStyle=o.stuck?'rgba(70,34,4,.42)':wg;c.fill(w);c.strokeStyle=o.stuck?'rgba(40,18,2,.8)':'rgba(255,226,170,.75)';c.lineWidth=1.1;c.stroke(w);c.lineWidth=.8;
  for(const d of['M1 2C12 22 19 50 15 88','M0 4C6 30 9 60 6 91','M-1 6C0 30 0 56 -4 70','M9 40L16 38','M5 58L12 61'])c.stroke(new Path2D(d));c.restore()}
 const th=c.createRadialGradient(-6,-28,2,0,-18,25);th.addColorStop(0,shade(g.body,.42));th.addColorStop(.6,g.body);th.addColorStop(1,shade(g.body,-.5));
 el(0,-17,17,20,0,th);el(0,1,9,6,0,shade(g.body,-.12));
 for(const x of[-7,-2.5,2.5,7])L([[x,-31],[x*.9,-6]],1.1,shade(g.body,-.45));
 for(const[x,y,a,b]of[[-13,-28,-21,-35],[13,-28,21,-35],[-15,-16,-24,-18],[15,-16,24,-18],[-6,2,-9,12],[6,2,9,12],[-8,-33,-11,-42],[8,-33,11,-42]])L([[x,y],[a,b]],1,shade(g.body,-.75));
 el(0,-43,13,9.5,0,shade(g.body,-.05));
 for(const s of[-1,1]){const e=c.createRadialGradient(s*11-3,-48,1,s*12,-44,11);e.addColorStop(0,shade(g.eye,.55));e.addColorStop(.45,g.eye);e.addColorStop(1,shade(g.eye,-.55));el(s*12,-44,7.6,10.4,s*.22,e);
  L([[s*3,-51],[s*5,-57]],2.4,shade(g.body,-.3));L([[s*5,-57],[s*10,-63]],.9,leg)}
}

export const LOOK={1:{eye:'#b3261a',body:'#c98a3a',str:4},2:{eye:'#e2542a',body:'#a8672a',str:5},3:{eye:'#8c1717',body:'#d9a253',str:3},4:{eye:'#d6321f',body:'#e0982f',str:4},5:{eye:'#f1e4c8',body:'#94602f',str:5},6:{eye:'#7a2413',body:'#c4a06a',str:3},7:{eye:'#c8432b',body:'#6e451f',str:6},8:{eye:'#a81d2e',body:'#b87b34',str:4}};
export const look=id=>LOOK[id]??LOOK[(id-1)%8+1];
export function specimen(cv,id,live){const S=cv.width/420,c=cv.getContext('2d');c.setTransform(1,0,0,1,0,0);c.clearRect(0,0,cv.width,cv.height);c.scale(S,S);c.translate(210,205);c.rotate(((id-1)*37%13-6)/60);c.scale(2.25,2.25);
 const g=c.createRadialGradient(0,0,10,0,0,92);g.addColorStop(0,live?'rgba(255,170,40,.30)':'rgba(255,190,90,.10)');g.addColorStop(1,'rgba(0,0,0,0)');c.fillStyle=g;c.fillRect(-100,-100,200,200);
 c.save();c.shadowColor='rgba(0,0,0,.75)';c.shadowBlur=16*S;c.shadowOffsetY=12*S;c.shadowOffsetX=6*S;drawFly(c,look(id));c.restore();
 c.strokeStyle='#d9d2c2';c.lineWidth=1.3;c.beginPath();c.moveTo(2,-17);c.lineTo(29,-31);c.stroke();const p=c.createRadialGradient(28.5,-33.5,.5,30,-32,5);p.addColorStop(0,'#fff');p.addColorStop(1,live?'#d98200':'#8b7a5c');c.fillStyle=p;c.beginPath();c.arc(30,-32,4.6,0,7);c.fill()}
