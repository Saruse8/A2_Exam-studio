-- Run once in Supabase: Project → SQL Editor → New query → paste → Run.
-- One row per student and data record (results, attempt log, plan, …).

create table if not exists public.user_data (
    user_id    text        not null,
    name       text        not null,
    data       jsonb,
    updated_at timestamptz not null default now(),
    primary key (user_id, name)
);

-- Only the app's server key (service_role) may read or write.
-- With row level security on and no policies, the public anon key has no access.
alter table public.user_data enable row level security;

-- Needed when the project does not grant API access to new tables itself.
grant select, insert, update on table public.user_data to service_role;
