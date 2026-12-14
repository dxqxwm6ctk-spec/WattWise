-- WattWise: durable copies of user data for the optional online deployment.
-- Run in Supabase: SQL Editor > New query > paste > Run.
-- Preserve schedule backups created by the earlier site/data schema when upgrading.
do $$
begin
  if to_regclass('public.wattwise_backup') is not null
     and exists (
       select 1 from information_schema.columns
       where table_schema = 'public' and table_name = 'wattwise_backup'
         and column_name = 'site'
     )
     and not exists (
       select 1 from information_schema.columns
       where table_schema = 'public' and table_name = 'wattwise_backup'
         and column_name = 'table_name'
     ) then
    alter table public.wattwise_backup rename to wattwise_backup_legacy;
  end if;
end $$;

create table if not exists public.wattwise_backup (
  table_name text primary key,
  rows       jsonb not null default '[]'::jsonb,
  row_count  integer not null default 0,
  updated_at timestamptz not null default now()
);

do $$
begin
  if to_regclass('public.wattwise_backup_legacy') is not null then
    insert into public.wattwise_backup (table_name, rows, row_count, updated_at)
    select 'schedules',
           coalesce(jsonb_agg(schedule || jsonb_build_object('site', legacy.site)), '[]'::jsonb),
           count(*)::integer,
           now()
    from public.wattwise_backup_legacy as legacy
    cross join lateral jsonb_array_elements(
      coalesce(legacy.data->'schedules', '[]'::jsonb)
    ) as expanded(schedule)
    having count(*) > 0
    on conflict (table_name) do nothing;
  end if;
end $$;

-- Only the server's secret key can read or write this table.
alter table public.wattwise_backup enable row level security;
