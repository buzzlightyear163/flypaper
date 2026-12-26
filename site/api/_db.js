// The database's public, read-only address and key (row-level security allows reading only).
export const URL_='https://eubbnwnrtwbtjljottdq.supabase.co',KEY='sb_publishable_TGD7zxe3ukRBCDJ8ncpb0g_CsWohKYb';
export async function rpc(fn,args,res,cache){try{const r=await fetch(`${URL_}/rest/v1/rpc/${fn}`,{method:'POST',headers:{apikey:KEY,'content-type':'application/json'},body:JSON.stringify(args),signal:AbortSignal.timeout(8000)});
 if(!r.ok)throw 0;const d=await r.json();res.setHeader('Cache-Control',`public, s-maxage=${cache}, stale-while-revalidate=60`);res.status(200).json(d)}catch{res.setHeader('Cache-Control','no-store');res.status(503).json({error:'data is not reachable right now'})}}
