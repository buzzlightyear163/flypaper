-- FLYPAPER's website database. The bot writes through the `ingest` function; the public can only read.
create table public.flies (id int primary key, genes jsonb not null, wealth double precision, ret24 double precision, ret double precision, closed int, closed24 int, wins int, open int,
  drawdown double precision, halted boolean default false, line double precision, lessons int default 0, learned double precision default 0, updated_at timestamptz default now());
create table public.trades (id bigint primary key, fly int, live boolean not null default false, mint text not null, symbol text, opened_at timestamptz not null, closed_at timestamptz,
  sol double precision, pnl_sol double precision, pct double precision, exit text, why text, buy_tx text, sell_tx text);
create index trades_closed on public.trades (closed_at desc nulls last); create index trades_opened on public.trades (opened_at desc); create index trades_fly on public.trades (fly, opened_at desc);
create table public.equity (fly int not null, ts timestamptz not null, wealth double precision not null, primary key (fly, ts));
create table public.picks (at timestamptz primary key, fly int, ret24 double precision, note text);
create table public.money (id bigint primary key, kind text not null, at timestamptz not null, day date, sol double precision, tokens numeric, tx text);
create table public.arena (id int primary key default 1 check (id = 1), at timestamptz, engine jsonb, treasury jsonb);
create table public.coin (id int primary key default 1 check (id = 1), ca text);          -- the one place the coin's address is filled in
insert into public.arena (id) values (1); insert into public.coin (id) values (1);
create schema if not exists private;
create table private.tokens (hash text primary key);
insert into private.tokens values ('HASH_OF_THE_BOTS_TOKEN');
create table private.commands (id bigserial primary key, cmd text not null check (cmd in ('pause','resume','clear_stop')), created_at timestamptz default now(), done_at timestamptz);
do $$ declare t text; begin
  foreach t in array array['flies','trades','equity','picks','money','arena','coin'] loop
    execute format('alter table public.%I enable row level security', t);
    execute format('create policy "public read" on public.%I for select to anon, authenticated using (true)', t);
    execute format('revoke insert, update, delete, truncate on public.%I from anon, authenticated', t);
    execute format('grant select on public.%I to anon, authenticated', t);
  end loop; end $$;
insert into storage.buckets (id, name, public) values ('brain', 'brain', true) on conflict do nothing;

-- one call writes a whole minute; only the service role may run it
create or replace function public.ingest_minute(b jsonb, token_hash text) returns jsonb language plpgsql security definer set search_path = '' as $$
declare t timestamptz := (b->>'at')::timestamptz;
begin
  if not exists (select 1 from private.tokens where hash = token_hash) then raise exception 'denied' using errcode = '28000'; end if;
  insert into public.flies (id, genes, wealth, ret24, ret, closed, closed24, wins, open, drawdown, halted, line, lessons, learned, updated_at)
    select x.id, x.genes, x.wealth, x.ret24, x.ret, x.closed, x.closed24, x.wins, x.open, x.drawdown, x.halted, x.line, x.lessons, x.learned, t
    from jsonb_to_recordset(b->'flies') as x(id int, genes jsonb, wealth float8, ret24 float8, ret float8, closed int, closed24 int, wins int, open int, drawdown float8, halted boolean, line float8, lessons int, learned float8)
    on conflict (id) do update set genes = excluded.genes, wealth = excluded.wealth, ret24 = excluded.ret24, ret = excluded.ret, closed = excluded.closed, closed24 = excluded.closed24, wins = excluded.wins,
      open = excluded.open, drawdown = excluded.drawdown, halted = excluded.halted, line = excluded.line, lessons = excluded.lessons, learned = excluded.learned, updated_at = excluded.updated_at;
  insert into public.equity (fly, ts, wealth) select x.id, date_bin('10 minutes', t, 'epoch'), x.wealth from jsonb_to_recordset(b->'flies') as x(id int, wealth float8) where x.wealth is not null
    on conflict (fly, ts) do update set wealth = excluded.wealth;
  insert into public.trades select x.* from jsonb_to_recordset(b->'trades') as x(id bigint, fly int, live boolean, mint text, symbol text, opened_at timestamptz, closed_at timestamptz, sol float8, pnl_sol float8, pct float8, exit text, why text, buy_tx text, sell_tx text)
    on conflict (id) do update set fly = excluded.fly, symbol = excluded.symbol, closed_at = excluded.closed_at, sol = excluded.sol, pnl_sol = excluded.pnl_sol, pct = excluded.pct, exit = excluded.exit, buy_tx = excluded.buy_tx, sell_tx = excluded.sell_tx;
  insert into public.picks select x.* from jsonb_to_recordset(b->'picks') as x(at timestamptz, fly int, ret24 float8, note text) on conflict (at) do nothing;
  insert into public.money select x.* from jsonb_to_recordset(b->'money') as x(id bigint, kind text, at timestamptz, day date, sol float8, tokens numeric, tx text)
    on conflict (id) do update set sol = excluded.sol, tokens = excluded.tokens, tx = excluded.tx;
  update public.arena set at = t, engine = b->'engine', treasury = b->'treasury' where id = 1;
  update private.commands set done_at = now() where done_at is null and id in (select (jsonb_array_elements_text(b->'acks'))::bigint);
  delete from public.equity where ts < now() - interval '30 days';
  return jsonb_build_object('ca', (select ca from public.coin where id = 1),
    'commands', coalesce((select jsonb_agg(jsonb_build_object('id', id, 'cmd', cmd) order by id) from private.commands where done_at is null), '[]'::jsonb));
end $$;
revoke all on function public.ingest_minute(jsonb, text) from public, anon, authenticated; grant execute on function public.ingest_minute(jsonb, text) to service_role;

-- everything the site shows, in one read
create or replace function public.snapshot() returns jsonb language sql stable set search_path = '' as $$
  select jsonb_build_object('now', now(), 'at', a.at, 'engine', a.engine, 'treasury', a.treasury, 'ca', (select ca from public.coin where id = 1),
    'flies', coalesce((select jsonb_agg(to_jsonb(f) order by f.id) from public.flies f), '[]'),
    'closed', coalesce((select jsonb_agg(to_jsonb(x)) from (select * from public.trades where closed_at is not null order by closed_at desc limit 80) x), '[]'),
    'open', coalesce((select jsonb_agg(to_jsonb(x)) from (select * from public.trades where closed_at is null order by opened_at desc limit 80) x), '[]'),
    'live', coalesce((select jsonb_agg(to_jsonb(x)) from (select * from public.trades where live order by opened_at desc limit 60) x), '[]'),
    'picks', coalesce((select jsonb_agg(to_jsonb(p)) from (select * from public.picks order by at desc limit 14) p), '[]'),
    'money', coalesce((select jsonb_agg(to_jsonb(m)) from (select * from public.money order by at desc limit 60) m), '[]'),
    'totals', (select jsonb_build_object('fees', coalesce(sum(sol) filter (where kind = 'fees'), 0), 'buyback', coalesce(sum(sol) filter (where kind = 'buyback'), 0), 'tokens', coalesce(sum(tokens) filter (where kind = 'buyback'), 0)) from public.money),
    'live_pnl', (select coalesce(sum(pnl_sol), 0) from public.trades where live and closed_at is not null))
  from public.arena a where a.id = 1 $$;
create or replace function public.fly_detail(fly_id int) returns jsonb language sql stable set search_path = '' as $$
  select jsonb_build_object('trades', coalesce((select jsonb_agg(to_jsonb(x)) from (select * from public.trades where fly = fly_id order by coalesce(closed_at, 'infinity') desc, opened_at desc limit 100) x), '[]'),
    'equity', coalesce((select jsonb_agg(jsonb_build_array(extract(epoch from e.ts)::bigint, round(e.wealth::numeric, 5)) order by e.ts) from public.equity e where e.fly = fly_id and e.ts > now() - interval '7 days'), '[]')) $$;
grant execute on function public.snapshot() to anon, authenticated; grant execute on function public.fly_detail(int) to anon, authenticated;
