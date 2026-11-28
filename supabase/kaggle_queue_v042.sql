-- V0.4.2: run once in existing Supabase SQL Editor. No existing tables are changed.
begin;
create table if not exists public.kaggle_batches (
 id uuid primary key default gen_random_uuid(),
 owner_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
 project_id uuid not null references public.projects(id) on delete cascade,
 payload jsonb not null check(jsonb_typeof(payload)='object'),
 status text not null default 'queued' check(status in ('queued','running','completed','failed','needs_review','cancelled')),
 detail text not null default '',
 created_at timestamptz not null default now(),
 updated_at timestamptz not null default now()
);
create index if not exists kaggle_batches_owner_status_idx on public.kaggle_batches(owner_id,status,created_at);
create unique index if not exists kaggle_batches_one_active on public.kaggle_batches(project_id) where status in ('queued','running','needs_review');
alter table public.kaggle_batches enable row level security;
revoke all on public.kaggle_batches from anon,authenticated;
grant select,insert on public.kaggle_batches to authenticated;
grant update(status,detail,updated_at) on public.kaggle_batches to authenticated;
drop policy if exists batch_select on public.kaggle_batches;
create policy batch_select on public.kaggle_batches for select to authenticated using(owner_id=auth.uid());
drop policy if exists batch_insert on public.kaggle_batches;
create policy batch_insert on public.kaggle_batches for insert to authenticated with check(owner_id=auth.uid() and status='queued' and exists(select 1 from public.projects p where p.id=project_id and p.owner_id=auth.uid()));
drop policy if exists batch_update on public.kaggle_batches;
create policy batch_update on public.kaggle_batches for update to authenticated using(owner_id=auth.uid()) with check(owner_id=auth.uid());
commit;
