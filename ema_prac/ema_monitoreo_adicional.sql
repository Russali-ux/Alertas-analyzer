-- Medicamentos bajo seguimiento adicional (▼) de la EMA para el módulo ema_prac
-- Fuente: "List of medicinal products under additional monitoring" (EMA/245297/2013, PDF mensual)
-- Proyecto Supabase: ggbnfdaxtsngsjssrwrl · ejecutar una sola vez en el SQL Editor
create table if not exists public.ema_monitoreo_adicional (
  id                            bigint generated always as identity primary key,
  producto                      text not null,          -- Product name
  principio_activo              text,                   -- Active substance (s)
  motivo                        text,                   -- Reason (s) on list (texto original EMA)
  pass                          boolean not null default false,  -- PASS (estudio post-autorización)
  nuevo_principio_activo        boolean not null default false,
  nuevo_biologico               boolean not null default false,
  autorizacion_condicional      boolean not null default false,
  circunstancias_excepcionales  boolean not null default false,
  suspendido                    boolean not null default false,  -- nota ² (suspendido por arbitraje Art. 20)
  titular                       text,                   -- Marketing authorisation holder (s)
  enlace_ficha                  text,                   -- Link to product information (null = "Not available")
  fecha_inclusion               date,                   -- Date of inclusion (día 1 del mes)
  fecha_inclusion_texto         text,                   -- "November 2026"
  nuevo_en_revision             boolean not null default false,  -- fuente roja en el PDF
  cambio_en_revision            boolean not null default false,  -- parte de la fila en rojo (dato modificado)
  retirado_en_revision          boolean not null default false,  -- fila tachada en el PDF
  estado                        text not null,          -- Nuevo / Vigente / Retirado
  en_lista                      boolean not null default true,
  revision                      integer,                -- Rev. N del PDF
  fecha_revision                date,
  primera_deteccion             date,                   -- primera corrida del monitor que lo vio
  fecha_salida                  date,                   -- corrida en que se detectó su retiro
  dedupe_key                    text not null unique,   -- md5(lower(producto))
  updated_at                    timestamptz not null default now()
);

create index if not exists ema_monitoreo_adicional_inclusion_idx on public.ema_monitoreo_adicional (fecha_inclusion desc);
create index if not exists ema_monitoreo_adicional_estado_idx on public.ema_monitoreo_adicional (estado);

alter table public.ema_monitoreo_adicional enable row level security;

drop policy if exists "ema_monitoreo_adicional lectura anon" on public.ema_monitoreo_adicional;
create policy "ema_monitoreo_adicional lectura anon"
  on public.ema_monitoreo_adicional for select
  to anon, authenticated
  using (true);
