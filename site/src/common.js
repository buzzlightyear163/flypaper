import GENES from './genes.json';
export const REPO='https://github.com/buzzlightyear163/flypaper';
export const $=(s,r=document)=>r.querySelector(s);
export const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
export const name=i=>'FLY-'+String(i).padStart(2,'0');
export const pct=(v,d=1)=>{if(v==null||!isFinite(v))return '–';const x=v*100,r=Math.abs(x).toFixed(d);return (+r===0?'':x<0?'−':'+')+r+'%'};
export const cls=v=>v==null||Math.abs(v)<.0005?'':v<0?'l':'w';
export const sol=(v,d=3)=>v==null?'–':(v<0?'−':'')+Math.abs(v).toLocaleString('en-US',{minimumFractionDigits:d,maximumFractionDigits:d});
export const hm=t=>new Date(t).toISOString().slice(11,16);
export const day=t=>new Date(t).toLocaleDateString('en-GB',{day:'numeric',month:'short',timeZone:'UTC'});
export const ago=t=>{const s=Math.max(0,(Date.now()-new Date(t))/1000);return s<60?'just now':s<3600?(s/60|0)+' min ago':s<86400?(s/3600|0)+' h ago':(s/86400|0)+' d ago'};
export const short=a=>a?a.slice(0,4)+'…'+a.slice(-4):'';
export const tx=(sig,t)=>sig?`<a class="tx" href="https://solscan.io/tx/${encodeURIComponent(sig)}" target="_blank" rel="noopener">${esc(t)}</a>`:'';
export const coin=t=>`<a href="https://dexscreener.com/solana/${encodeURIComponent(t.mint)}" target="_blank" rel="noopener">${esc(t.symbol||short(t.mint))}</a>`;
export const EXIT={time:'held its time',crash:'crash exit',take_profit:'took profit',dead_bag:'could not be sold',operator:'sold by hand'};
export const flies=d=>Object.keys(GENES).map(id=>{const f=d?.flies?.find(x=>x.id==id);return {id:+id,genes:GENES[id],closed:0,closed24:0,wins:0,open:0,lessons:0,ret24:null,ret:null,...f,none:!f||(!f.closed&&!f.open)}});
export const holder=d=>d?.treasury?.live?d.treasury.holder:null;
export const status=(d,f)=>holder(d)===f.id?'LIVE':f.halted?'RESTING':'PAPER';
export function stage(d){ // one true sentence about what the engine is doing now
 const e=d?.engine,b=e?.backfill;
 if(!d?.at)return 'The flies are in the jar. Paper trading begins when the engine has read its market history.';
 if(Date.now()-new Date(d.at)>6e5)return `The engine last reported at ${hm(d.at)} UTC.`;
 if(!e?.minute){return b?.state==='running'?`Reading market history: ${b.hours_done??0} of ${b.hours_total} hours.`:'Collecting the first day of market history.'}
 if(!e.trading)return 'The market feed is behind. No fly buys or sells until it catches up.';
 return `${e.eligible} coins scored at ${hm(e.minute)} UTC.`}
let last=null;
export function live(fn){let t;const go=async()=>{clearTimeout(t);try{const r=await fetch('/api/live');if(r.ok){last=await r.json();fn(last);head(last)}}catch{}t=setTimeout(go,document.hidden?6e4:15e3)};fn(null);head(null);go();document.addEventListener('visibilitychange',()=>document.hidden||go())}
function head(d){const b=$('#buy'),ca=d?.ca;if(b&&ca){b.href='https://pump.fun/coin/'+encodeURIComponent(ca);b.textContent='Buy $FLYPAPER';b.target='_blank';b.rel='noopener'}
 const c=$('#ca');if(c&&ca&&c.dataset.v!==ca){c.dataset.v=ca;c.innerHTML=`<span class="mono">${esc(ca)}</span><button type="button" class="copy-b">Copy address</button>`;copy(c,ca)}}
export function copy(el,v){const b=$('button',el);b.onclick=async()=>{try{await navigator.clipboard.writeText(v);b.textContent='Copied';setTimeout(()=>b.textContent='Copy address',1500)}catch{b.textContent='Select and copy'}}}
export const rowTrade=(t,withFly)=>`<tr><td class="mono">${t.closed_at?day(t.closed_at)+' '+hm(t.closed_at):'open'}</td>${withFly?`<td><a class="mono" href="/fly/${t.fly}">${name(t.fly)}</a></td>`:''}<td>${coin(t)}</td><td class="mono num ${cls(t.pct)}">${pct(t.pct)}</td><td class="hide-s">${t.live?'<b class="chip on">LIVE</b>':'<span class="chip">PAPER</span>'}</td><td class="hide-s">${t.closed_at?EXIT[t.exit]??esc(t.exit):'holding since '+hm(t.opened_at)}</td><td class="num">${t.live?[tx(t.buy_tx,'buy'),tx(t.sell_tx,'sell')].filter(Boolean).join(' ')||'–':''}</td></tr>`;
export const tradeHead=f=>`<thead><tr><th>Closed (UTC)</th>${f?'<th>Fly</th>':''}<th>Coin</th><th class="num">Result</th><th class="hide-s">Book</th><th class="hide-s">Exit</th><th class="num">Tx</th></tr></thead>`;
