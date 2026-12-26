import {WebGLRenderer,Scene,OrthographicCamera,BufferGeometry,BufferAttribute,ShaderMaterial,Points,Mesh,PlaneGeometry,MeshBasicMaterial,CanvasTexture,AdditiveBlending,DoubleSide,Matrix4,Vector3,SRGBColorSpace} from 'three';
import POPS from './pops.json';
import {drawFly} from './fly.js';
import {$,esc,pct,name} from './common.js';
const cv=$('#stage'),still=matchMedia('(prefers-reduced-motion:reduce)').matches,R=new WebGLRenderer({canvas:cv,antialias:true,alpha:true}),scene=new Scene(),cam=new OrthographicCamera(0,1,0,-1,-2000,2000);
let W,H,M,rib={x:0,w:130,y0:0},bx=0,by=0,bs=1;
// brain
const buf=await(await fetch('/brain.bin')).arrayBuffer(),raw=new Int16Array(buf),N=raw.length/3,pos=new Float32Array(N*3),st=new Float32Array(N*2);
for(let i=0;i<N;i++){pos[i*3]=raw[i*3]/32767;pos[i*3+1]=-raw[i*3+1]/32767;pos[i*3+2]=-raw[i*3+2]/32767;st[i*2]=.62;st[i*2+1]=Math.random()*.55}
// the order a signal really travels: senses, projection cells, Kenyon cells, output cells, descending
const STAGE={ORN_DANGER:.02,ORN_FOOD:.04,GRN_SWEET:.03,GRN_BITTER:.03,GRN_OTHER:.03,MECH_JO:.05,MECH_BRISTLE:.06,MECH_OTHER:.06,THERMO_WARM:.04,THERMO_COOL:.04,THERMO_OTHER:.04,ALLN:.14,ALPN:.17,LH:.27,KC:.34,MBON_APP:.46,MBON_AV:.46,MBON_OTHER:.47,DAN_PAM:.55,DAN_PPL1:.55,DAN_OTHER:.55,CX:.6,DESCENDING:.72};
for(const k in STAGE)if(POPS[k])for(let i=POPS[k][0];i<POPS[k][1];i++)st[i*2]=STAGE[k];
const bg=new BufferGeometry();bg.setAttribute('position',new BufferAttribute(pos,3));bg.setAttribute('s',new BufferAttribute(st,2));
const bm=new ShaderMaterial({transparent:true,depthTest:false,depthWrite:false,blending:AdditiveBlending,uniforms:{t:{value:0},o:{value:new Vector3()},k:{value:1},d:{value:1},ry:{value:0},m:{value:new Vector3()},g:{value:.35}},
 vertexShader:`attribute vec2 s;uniform float t,k,d,ry,g;uniform vec3 o,m;varying vec3 c;
 void main(){vec3 p=position;float a=cos(ry),b=sin(ry);p=vec3(p.x*a+p.z*b,p.y,-p.x*b+p.z*a);float q=1./(1.-p.z*.28);
 float ph=fract(t/9.)-s.x-.06*s.y;float f=(exp(-pow(ph/.045,2.))*smoothstep(.12,.5,s.y)+.35*exp(-max(ph,0.)*9.)*step(0.,ph)*s.y)*g;
 float dep=smoothstep(-.7,.7,p.z);c=mix(vec3(.20,.085,.01),vec3(.62,.32,.05),dep*(.4+.6*s.y))*1.25+vec3(1.,.66,.18)*f*1.15+vec3(.4,.32,.2)*f*f;float sx=o.x+p.x*k*q;c*=mix(m.z,1.,smoothstep(m.x,m.y,sx))*smoothstep(-.86,-.74,p.y);
 gl_Position=projectionMatrix*vec4(o.x+p.x*k*q,o.y+p.y*k*q,0.,1.);gl_PointSize=d*(1.05+dep*1.0+f*2.1)*q*clamp(k/430.,.55,1.25);}`,
 fragmentShader:`varying vec3 c;void main(){float r=length(gl_PointCoord-.5);gl_FragColor=vec4(c*smoothstep(.5,.12,r),1.);}`});
const brain=new Points(bg,bm);brain.frustumCulled=false;brain.renderOrder=0;scene.add(brain);
// the strip
const SEG=260,CR=10,rg=new BufferGeometry(),uv=new Float32Array((SEG+1)*(CR+1)*2),rp=new Float32Array((SEG+1)*(CR+1)*3),ix=[];
for(let i=0;i<=SEG;i++)for(let j=0;j<=CR;j++){const n=i*(CR+1)+j;uv[n*2]=j/CR*2-1;uv[n*2+1]=i/SEG;if(i<SEG&&j<CR)ix.push(n,n+1,n+CR+1,n+1,n+CR+2,n+CR+1)}
rg.setAttribute('position',new BufferAttribute(rp,3));rg.setAttribute('q',new BufferAttribute(uv,2));rg.setIndex(ix);
const TW=s=>5.1*Math.exp(-s/88),ang=(s,t)=>TW(s)+.34*Math.sin(s*.0058+t*.42)+.1*Math.sin(s*.013-t*.3),cx=(s,t)=>Math.sin(t*.42+s*.0022)*s*.012;
const GL=`float ang(float s,float t){return 5.1*exp(-s/88.)+.34*sin(s*.0058+t*.42)+.1*sin(s*.013-t*.3);}`;
const rm=new ShaderMaterial({transparent:true,side:DoubleSide,uniforms:{t:{value:0},x:{value:0},w:{value:1},h:{value:1},y:{value:0}},
 vertexShader:`attribute vec2 q;uniform float t,x,w,h,y;varying vec2 v;varying float a;${GL}
 void main(){float s=q.y*h;a=ang(s,t);v=vec2(q.x,s);float X=x+sin(t*.42+s*.0022)*s*.012+q.x*w*cos(a);gl_Position=projectionMatrix*vec4(X,-y-s,q.x*w*sin(a),1.);}`,
 fragmentShader:`varying vec2 v;varying float a;uniform float t,w;
 float hs(vec2 p){return fract(sin(dot(p,vec2(127.1,311.7)))*43758.5);}float ns(vec2 p){vec2 i=floor(p),f=fract(p);f=f*f*(3.-2.*f);return mix(mix(hs(i),hs(i+vec2(1,0)),f.x),mix(hs(i+vec2(0,1)),hs(i+vec2(1,1)),f.x),f.y);}
 void main(){vec2 p=vec2(v.x*w,v.y);float n=ns(p*.022)*.6+ns(p*.06)*.3+ns(p*.12)*.1;float c=abs(cos(a));
 float e=smoothstep(.80,1.,abs(v.x));vec3 col=mix(vec3(.60,.27,.015),vec3(1.,.63,.10),n*.95+.08);col*=.42+.62*c;
 float sp=pow(max(0.,cos(a*2.-.9+v.x*1.1+n*.6)),9.);col+=vec3(1.,.82,.45)*sp*.36;col=mix(col,vec3(.42,.17,.01),e*.65);col+=vec3(1.,.72,.25)*smoothstep(.965,1.,abs(v.x))*.55;
 gl_FragColor=vec4(pow(col,vec3(.92)),.95);}`});
const ribbon=new Mesh(rg,rm);ribbon.frustumCulled=false;ribbon.renderOrder=1;scene.add(ribbon);
// cartridge the strip is pulled out of
const cc=document.createElement('canvas');cc.width=256;cc.height=256;{const c=cc.getContext('2d');let g=c.createLinearGradient(40,0,216,0);g.addColorStop(0,'#5a4a30');g.addColorStop(.3,'#eadfc4');g.addColorStop(.6,'#cdbf9f');g.addColorStop(1,'#4b3c25');c.fillStyle=g;c.fillRect(40,0,176,222);c.fillStyle='#d98a10';c.fillRect(40,58,176,84);g=c.createLinearGradient(40,0,216,0);g.addColorStop(0,'#0009');g.addColorStop(.35,'#0000');g.addColorStop(1,'#000b');c.fillStyle=g;c.fillRect(40,58,176,84);c.fillStyle='#241a0c';c.font='800 27px Archivo';c.textAlign='center';c.fillText('FLYPAPER',128,110);c.fillStyle='#2c2112';c.beginPath();c.ellipse(128,222,88,15,0,0,7);c.fill()}
const tex=c=>{const t=new CanvasTexture(c);t.colorSpace=SRGBColorSpace;t.anisotropy=8;return t};
const cap=new Mesh(new PlaneGeometry(1,1),new MeshBasicMaterial({map:tex(cc),transparent:true,depthTest:false}));cap.renderOrder=4;scene.add(cap);
const flyTex=win=>{const c=document.createElement('canvas');c.width=c.height=256;const x=c.getContext('2d');x.translate(128,122);x.scale(1.32,1.32);
 const g=x.createRadialGradient(0,4,18,0,4,66);if(win){g.addColorStop(0,'rgba(255,236,170,.95)');g.addColorStop(.62,'rgba(255,214,110,.6)');g.addColorStop(1,'rgba(255,200,80,0)')}else{g.addColorStop(0,'rgba(70,14,0,.9)');g.addColorStop(.6,'rgba(90,20,0,.55)');g.addColorStop(1,'rgba(90,24,0,0)')}
 x.fillStyle=g;x.fillRect(-97,-93,194,194);drawFly(x,win?{body:'#5a3210',eye:'#c42713',str:4}:{body:'#2c1406',eye:'#5e1509',str:4},{stuck:1});return tex(c)};
const TX=[flyTex(0),flyTex(1)],pg=new PlaneGeometry(1,1),items=[],tags=$('#tags');
function add(d,k,fresh){const win=d[1]>0,m=new Mesh(pg,new MeshBasicMaterial({map:TX[+win],transparent:true,depthTest:false,side:DoubleSide}));m.renderOrder=2;m.matrixAutoUpdate=false;scene.add(m);
 const el=document.createElement('div');el.className='tag';el.innerHTML=`<b class="${win?'w':'l'}">${pct(d[1]/100)}</b><span>${name(d[0])}</span><small>${esc(d[2].length>14?d[2].slice(0,13)+'…':d[2])}</small>`;tags.append(el);
 const it={m,el,off:(Math.abs(d[1]*7.3)%1-.5)*.42,rot:(win?0:Math.PI)+(Math.abs(d[1]*3.7)%1-.5)*.9,s:null,k,land:fresh?0:1};return it}

// until the first trade sticks: a note that says what the strip is, and three flies circling it
const bt=(()=>{const c=document.createElement('canvas');c.width=c.height=256;const x=c.getContext('2d');x.translate(128,122);x.scale(1.3,1.3);drawFly(x,{body:'#c98a35',eye:'#d8341c',str:4});return tex(c)})();
const buzz=[0,1,2].map(i=>{const m=new Mesh(pg,new MeshBasicMaterial({map:bt,transparent:true,depthTest:false,side:DoubleSide}));m.renderOrder=3;m.matrixAutoUpdate=false;scene.add(m);return m});
const note=document.createElement('div');note.className='tag note';note.innerHTML='<b class="w">Flypaper</b><small>Closed trades stick here.<br>Nothing has stuck yet.</small>';tags.append(note);
const fly=(i,t)=>{const a=t*(.5+i*.13)+i*2.1,r=1.75+.3*Math.sin(t*.37+i);return[rib.x+Math.cos(a)*rib.w*(M?1.1:r),rib.y0+rib.s0+(H-rib.y0-rib.s0)*(M?.28+i*.22:.2+i*.27)+Math.sin(a*2)*rib.w*.7]};
function waiting(t){const on=!items.length;note.style.display=on?'':'none';buzz.forEach((m,i)=>{m.visible=on;if(!on)return;const[x,y]=fly(i,t),[u,v]=fly(i,t+.05),r=Math.atan2(u-x,-(v-y)),q=rib.w*.9,c=Math.cos(r),s=-Math.sin(r);m.matrix.set(c*q,-s*q,0,x, s*q,c*q,0,-y, 0,0,1,0, 0,0,0,1)});
 if(on){const tx=M?rib.x-rib.w-12:rib.x+rib.w+12;note.style.width=M?'':Math.min(250,W-tx-12)+'px';note.style.transform=`translate(${tx}px,${rib.y0+rib.s0-34}px)`+(M?' translateX(-100%)':'')}}

let act=0;
// the engine's last scored minute, neuron by neuron (int8 rates); it is replayed as a wave from the senses to the output cells
export async function brainLive(at){if(!at||at===act)return;try{const r=await fetch('/api/brain?t='+encodeURIComponent(at));if(!r.ok)return;const h=new Int8Array(await r.arrayBuffer());if(h.length!==N)return;act=at;
 const v=Array.from(h.filter((_,i)=>i%7===0),Math.abs).sort((a,b)=>a-b),hi=Math.max(3,v[v.length*.985|0]);const a=bg.getAttribute('s');for(let i=0;i<N;i++)a.array[i*2+1]=Math.min(1,Math.abs(h[i])/hi);a.needsUpdate=true;bm.uniforms.g.value=1}catch{}}
let first=true;
export function strip(trades){const want=trades.slice(0,10),have=new Set(items.map(i=>i.id));
 const fresh=want.filter(t=>!have.has(t.id)).reverse();fresh.forEach(t=>{const it=add([t.fly,(t.pct??0)*100,t.symbol||t.mint.slice(0,4)],0,!first);it.id=t.id;items.unshift(it)});
 while(items.length>10){const o=items.pop();scene.remove(o.m);o.m.material.dispose();o.el.remove()}if(want.length)first=false;if(still)frame(2)}

function size(){const r=cv.getBoundingClientRect();W=r.width;H=r.height;M=innerWidth<=860;const d=Math.min(devicePixelRatio,2);R.setPixelRatio(d);R.setSize(W,H,false);cam.right=W;cam.bottom=-H;cam.updateProjectionMatrix();bm.uniforms.d.value=d;
 if(M){const top=H-540;rib={x:W-62,w:42,y0:top+112,s0:140,gap:66};bx=W*.41;by=top+300;bs=W*.50;bm.uniforms.m.value.set(0,1,1)}else{const x=Math.min(W*.765,W/2+390),L=$('h1').getBoundingClientRect().left;bm.uniforms.m.value.set(L+$('h1').offsetWidth*.72,L+$('h1').offsetWidth*1.12,.16);rib={x,w:Math.min(68,W*.05),y0:70,s0:182,gap:Math.max(86,(H-250)/6)};bx=x-Math.min(W*.265,H*.5)*1.03-rib.w*.4;by=H*.50;bs=Math.min(W*.265,H*.5)}
 bm.uniforms.o.value.set(bx,-by,0);bm.uniforms.k.value=bs;const u=rm.uniforms;u.x.value=rib.x;u.w.value=rib.w;u.y.value=rib.y0;u.h.value=H-rib.y0+60;
 const cw=rib.w*2.15;cap.scale.set(cw*256/176,cw*256/176,1);cap.position.set(rib.x,-rib.y0+cw*.5,0)}
size();addEventListener('resize',()=>{size();if(still)frame(2)});document.fonts.ready.then(size);
const A=new Vector3(),B=new Vector3(),C=new Vector3();
function frame(t){bm.uniforms.t.value=t+4.2;bm.uniforms.ry.value=.42*Math.sin(t*.16);rm.uniforms.t.value=t;
 items.forEach((it,i)=>{const g=rib.s0+i*rib.gap;it.s=it.s==null?(it.land<1?rib.s0:g):it.s+(g-it.s)*.07;it.land=Math.min(1,it.land+.022);const e=1-Math.pow(1-it.land,3),a=ang(it.s,t),c=Math.cos(a),X=rib.x+cx(it.s,t)+it.off*rib.w*c,Y=rib.y0+it.s,z=rib.w*1.16;
  const fx=(1-e)*-260,fy=(1-e)*-120*Math.sin(it.land*7),r=it.rot+(1-e)*5,cr=Math.cos(r),sr=Math.sin(r),q=z*(1+(1-e)*.6),cc=c+(1-c)*(1-e);
  it.m.matrix.set(cr*q*cc,-sr*q*cc,0,X+fx, sr*q,cr*q,0,-Y+fy, 0,0,1,0, 0,0,0,1);it.m.visible=Y<H+80;
  const tx=M?rib.x-rib.w-12:rib.x+rib.w+12;it.el.style.transform=`translate(${tx}px,${Y-12}px)`+(M?' translateX(-100%)':'');it.el.style.opacity=(it.land<1?e:1)*Math.max(0,Math.min(1,(H-Y-34)/40))});
 waiting(t);R.render(scene,cam)}
let t0=null;function loop(n){t0??=n;if(cv.getBoundingClientRect().bottom>0&&!document.hidden)frame((n-t0)/1000);requestAnimationFrame(loop)}
if(still)frame(2);else requestAnimationFrame(loop);
