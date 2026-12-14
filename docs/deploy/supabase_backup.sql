-- WattWise: the small table that keeps the schedules safe when Render restarts.
-- Run once in Supabase: SQL Editor > New query > paste > Run.
create table if not exists public.wattwise_backup (
  site        text primary key,          -- home / building / lab
  data        jsonb not null,            -- {"schedules": [...]} (device id, times, days, enabled)
  updated_ts  double precision           -- when the server last sent it (unix seconds)
);
-- Lock it: with RLS on and no policies, the public (anon) key can neither read nor write.
-- Only the server, with the SECRET key, can.
alter table public.wattwise_backup enable row level security;
