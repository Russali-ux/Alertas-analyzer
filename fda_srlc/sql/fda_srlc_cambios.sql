-- FDA · Drug Safety-related Labeling Changes (SrLC): pestaña "Cambios FDA" del módulo Fichas Técnicas.
-- Las primeras columnas son las del Excel que exporta la FDA; el resto sale de la página de detalle.
create table if not exists public.fda_srlc_cambios (
  id                     bigint generated always as identity primary key,
  drug_name_id           integer not null,             -- DrugNameID del enlace de la FDA
  nombre_medicamento     text    not null,             -- Drug Name
  principio_activo       text,                         -- Active Ingredient
  numero_solicitud       text    not null,             -- Application Number (texto: conserva ceros)
  tipo_solicitud         text    not null,             -- NDA | BLA | ANDA
  fecha_suplemento       date    not null,             -- Supplement Date
  fecha_actualizacion_bd date,                         -- Database Updated (null si no está en el listado)
  url_detalle            text    not null,             -- Link
  suplemento             text,                         -- SUPPL-31
  url_etiqueta           text,                         -- Approved Drug Label (PDF)
  secciones              text[]  not null default '{}', -- BW, C, WP, AR, DI, USP, MG, OTRA
  resumen                text,                         -- párrafos con lo añadido (HTML básico)
  detalle                jsonb   not null default '[]', -- [{codigo, titulo, bloques:[{subtitulo, html}]}]
  en_listado             boolean not null default true, -- false: suplemento anterior de la misma ventana
  creado_en              timestamptz not null default now(),
  unique (drug_name_id, fecha_suplemento)
);
create index if not exists fda_srlc_cambios_fecha_idx on public.fda_srlc_cambios (fecha_suplemento desc);

-- Lectura pública (como cima_cambios y ema_pi_cambios); solo escribe service_role (workflow).
alter table public.fda_srlc_cambios enable row level security;
revoke all on public.fda_srlc_cambios from anon, authenticated;
grant select on public.fda_srlc_cambios to anon, authenticated, conkosafe_app, powerbi_lector;
grant all on public.fda_srlc_cambios to service_role;
drop policy if exists "lectura publica fda_srlc_cambios" on public.fda_srlc_cambios;
create policy "lectura publica fda_srlc_cambios" on public.fda_srlc_cambios for select using (true);
