-- Aplicada en Supabase (ggbnfdaxtsngsjssrwrl) el 25/12/2026 como "ema_terminos_medicos".
-- Términos médicos IME/DME de la EMA (MedDRA PT). Terminología con licencia:
-- solo lectura y SOLO para usuarios con sesión y perfil registrado; nunca anon.
create table if not exists public.ema_terminos_medicos (
  codigo          text primary key,
  pt              text not null,
  soc             text not null,
  soc_es          text not null,
  dme             boolean not null default false,
  nuevo           boolean not null default false,
  cambio_soc      boolean not null default false,
  comentario_ema  text,
  es_orientativo  text,
  version_meddra  text not null,
  actualizado_en  timestamptz not null default now()
);
comment on table public.ema_terminos_medicos is 'Listas IME y DME de la EMA. MedDRA con licencia: no exponer a anon.';

create table if not exists public.ema_terminos_medicos_version (
  id              smallint primary key default 1 check (id = 1),
  version_meddra  text not null,
  total           integer not null,
  ime             jsonb not null,
  dme             jsonb not null,
  eliminados      jsonb not null default '[]'::jsonb,
  actualizado_en  timestamptz not null default now()
);

alter table public.ema_terminos_medicos enable row level security;
alter table public.ema_terminos_medicos_version enable row level security;

revoke all on public.ema_terminos_medicos, public.ema_terminos_medicos_version from anon, authenticated;
grant select on public.ema_terminos_medicos, public.ema_terminos_medicos_version to authenticated;
grant select, insert, update, delete on public.ema_terminos_medicos, public.ema_terminos_medicos_version to service_role;

create policy "lectura registrados ema_terminos_medicos"
  on public.ema_terminos_medicos for select to authenticated
  using ((select exists (select 1 from public.perfiles p where p.id = (select auth.uid()))));

create policy "lectura registrados ema_terminos_medicos_version"
  on public.ema_terminos_medicos_version for select to authenticated
  using ((select exists (select 1 from public.perfiles p where p.id = (select auth.uid()))));
