// The bot's only way in: one POST a minute with its own token. Writes the minute, stores the brain's activity, answers with
// the coin address and the operator's commands.
import { createClient } from "npm:@supabase/supabase-js@2";
const db = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!, { auth: { persistSession: false } });
Deno.serve(async (req) => {
  const token = req.headers.get("x-arena-token") ?? "";
  if (req.method !== "POST" || token.length < 20) return new Response("denied", { status: 401 });
  const hash = Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(token)))).map((x) => x.toString(16).padStart(2, "0")).join("");
  const raw = await req.text();
  if (raw.length > 4_000_000) return new Response("too large", { status: 413 });
  let body; try { body = JSON.parse(raw); } catch { return new Response("bad json", { status: 400 }); }
  const brain = body.brain; delete body.brain;
  const { data, error } = await db.rpc("ingest_minute", { b: body, token_hash: hash });
  if (error) { if (error.code !== "28000") console.error(error.message); return new Response("refused", { status: error.code === "28000" ? 401 : 500 }); }
  if (brain) {
    const bytes = Uint8Array.from(atob(brain), (c) => c.charCodeAt(0));
    if (bytes.length === 41756) await db.storage.from("brain").upload("latest.bin", bytes, { upsert: true, contentType: "application/octet-stream", cacheControl: "30" });
  }
  return Response.json(data);
});
