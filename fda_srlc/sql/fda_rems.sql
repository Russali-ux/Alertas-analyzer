-- FDA · REMS (Risk Evaluation and Mitigation Strategies): sección "REMS" de la pestaña Cambios FDA.
-- La llena fda_srlc/fda_rems_monitor.py cada semana.
create table if not exists public.fda_rems (
  rems_id             integer primary key,              -- REMS=<id> del enlace de la FDA
  nombre              text    not null,
  estado              text    not null check (estado in ('vigente', 'liberado')),  -- liberado = ya no está en vigor
  sistema_compartido  boolean not null default false,   -- Shared System REMS
  principio_activo    text,
  solicitudes         text[]  not null default '{}',    -- 'NDA 022549'
  fecha_aprobacion    date,
  fecha_actualizacion date,
  fecha_liberacion    date,
  elementos           text[]  not null default '{}',    -- MG, CP, ETASU, IS
  requisitos          text[]  not null default '{}',    -- CERT_PRESCRIPTOR, CAPACITACION, CERT_DISPENSADOR, INSCRIPCION_PACIENTE
  objetivo            text,                             -- HTML básico
  historial           jsonb   not null default '[]',    -- [{fecha, html}] de la más reciente a la más antigua
  obligaciones        jsonb   not null default '[]',    -- [{titulo, html}] por participante
  productos           jsonb   not null default '[]',    -- [{nombre, solicitud, titular, fecha}] (sistemas compartidos)
  materiales          jsonb   not null default '[]',    -- [{nombre, url}]
  url_detalle         text    not null,
  url_web             text,
  creado_en           timestamptz not null default now()
);
alter table public.fda_rems enable row level security;
revoke all on public.fda_rems from anon, authenticated;
grant select on public.fda_rems to anon, authenticated, conkosafe_app, powerbi_lector;
grant all on public.fda_rems to service_role;
drop policy if exists "lectura publica fda_rems" on public.fda_rems;
create policy "lectura publica fda_rems" on public.fda_rems for select using (true);
