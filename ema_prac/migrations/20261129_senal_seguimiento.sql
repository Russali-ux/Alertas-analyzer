-- =====================================================================
-- Alertas-analyzer · Paso 1 GVP IX Rev 2
-- Seguimiento señal -> ruta -> plazo -> actualización de FT (UE / Perú)
-- Proyecto Supabase: ggbnfdaxtsngsjssrwrl
-- Solo aditiva: no modifica ni borra tablas existentes.
-- =====================================================================

-- 1) Permiso: admin o usuarios con acceso a CIMA / EMA ePI
--    (perfiles.acceso_ema_prac nunca se creó; se reutilizan columnas existentes)
create or replace function public.tiene_acceso_senales()
returns boolean
language sql stable security definer
set search_path to 'public'
as $$
  select exists(
    select 1 from public.perfiles
    where id = auth.uid()
      and (rol = 'admin' or acceso_cima = true or acceso_ema_epi = true)
  );
$$;

-- 2) Tabla de seguimiento (1 fila por señal PRAC/HALMED)
create table if not exists public.senal_seguimiento (
  id                    bigint generated always as identity primary key,
  halmed_dedupe_key     text not null unique
                        references public.ema_prac_halmed_senales(dedupe_key)
                        on update cascade on delete cascade,
  -- GVP IX Rev 2 (IX.C.4): ruta procedimental
  ruta                  text not null default 'variacion'
                        check (ruta in ('variacion','psur_psusa','problema_emergente','sin_accion','por_definir')),
  -- IX.C.4.1: importante = 3 meses, otro = 6 meses
  tipo_riesgo           text not null default 'por_definir'
                        check (tipo_riesgo in ('importante','otro','por_definir')),
  plazo_meses_manual    smallint check (plazo_meses_manual between 0 and 24),
  -- Cierre en la UE (CIMA / EMA ePI)
  estado_ft_eu          text not null default 'pendiente'
                        check (estado_ft_eu in ('pendiente','actualizada','no_aplica')),
  fecha_ft_eu           date,
  evidencia_ft_eu       text,          -- URL CIMA/ePI o id de ema_epi_cambios
  -- Cierre en Perú (modificatoria DIGEMID del titular)
  estado_peru           text not null default 'por_evaluar'
                        check (estado_peru in ('por_evaluar','no_comercializado','pendiente','presentada','aprobada','no_aplica')),
  fecha_peru            date,
  notas                 text,
  creado_en             timestamptz not null default now(),
  actualizado_en        timestamptz not null default now(),
  actualizado_por       uuid references auth.users(id)
);

create index if not exists senal_seguimiento_estado_idx
  on public.senal_seguimiento (estado_ft_eu, estado_peru);

-- updated_at automático
create or replace function public.tg_senal_seguimiento_touch()
returns trigger language plpgsql
set search_path to 'public'
as $$
begin
  new.actualizado_en := now();
  new.actualizado_por := coalesce(auth.uid(), new.actualizado_por);
  return new;
end $$;

drop trigger if exists senal_seguimiento_touch on public.senal_seguimiento;
create trigger senal_seguimiento_touch
  before update on public.senal_seguimiento
  for each row execute function public.tg_senal_seguimiento_touch();

-- 3) RLS (mismo patrón que ema_epi_cima_vinculo)
alter table public.senal_seguimiento enable row level security;

create policy "lectura senal_seguimiento"
  on public.senal_seguimiento for select
  to authenticated using ((select public.tiene_acceso_senales()));

create policy "editar senal_seguimiento"
  on public.senal_seguimiento for update
  to authenticated
  using ((select public.tiene_acceso_senales()))
  with check ((select public.tiene_acceso_senales()));

-- 4) Carga inicial (etapa 1): señales HALMED con "Acción para Titular" = Sí desde 2025
insert into public.senal_seguimiento (halmed_dedupe_key, ruta)
select h.dedupe_key, 'variacion'
from public.ema_prac_halmed_senales h
where h.accion_titular = 'Sí'
  and h.reunion_inicio >= date '2025-01-01'
on conflict (halmed_dedupe_key) do nothing;

-- Nuevas señales con acción se agregan solas cuando el sync semanal hace upsert
create or replace function public.tg_halmed_a_seguimiento()
returns trigger language plpgsql security definer
set search_path to 'public'
as $$
begin
  if new.accion_titular = 'Sí' and new.reunion_inicio >= date '2025-01-01' then
    insert into public.senal_seguimiento (halmed_dedupe_key, ruta)
    values (new.dedupe_key, 'variacion')
    on conflict (halmed_dedupe_key) do nothing;
  end if;
  return new;
end $$;

drop trigger if exists halmed_a_seguimiento on public.ema_prac_halmed_senales;
create trigger halmed_a_seguimiento
  after insert or update of accion_titular on public.ema_prac_halmed_senales
  for each row execute function public.tg_halmed_a_seguimiento();

-- 5) Vista para el dashboard: plazo, fecha límite y semáforo
create or replace view public.v_senal_seguimiento
with (security_invoker = true) as
select
  s.id,
  h.inn,
  h.senal,
  h.reunion,
  h.reunion_inicio                                   as fecha_recomendacion,
  h.accion_raw,
  h.fuente_url,
  s.ruta,
  s.tipo_riesgo,
  coalesce(s.plazo_meses_manual,
           case s.tipo_riesgo when 'importante' then 3
                              when 'otro'       then 6 end) as plazo_meses,
  (h.reunion_inicio + make_interval(months =>
      coalesce(s.plazo_meses_manual,
               case s.tipo_riesgo when 'importante' then 3
                                  when 'otro'       then 6 end)))::date
                                                     as fecha_limite_ue,
  s.estado_ft_eu, s.fecha_ft_eu, s.evidencia_ft_eu,
  s.estado_peru,  s.fecha_peru,
  s.notas, s.actualizado_en,
  case
    when s.estado_ft_eu in ('actualizada','no_aplica')
         and s.estado_peru in ('aprobada','no_aplica','no_comercializado') then 'cerrada'
    when s.tipo_riesgo = 'por_definir' and s.plazo_meses_manual is null   then 'clasificar'
    when current_date > (h.reunion_inicio + make_interval(months =>
          coalesce(s.plazo_meses_manual,
                   case s.tipo_riesgo when 'importante' then 3 else 6 end)))::date
                                                                          then 'vencida'
    when current_date > (h.reunion_inicio + make_interval(months =>
          coalesce(s.plazo_meses_manual,
                   case s.tipo_riesgo when 'importante' then 3 else 6 end)))::date - 30
                                                                          then 'por_vencer'
    else 'en_plazo'
  end as semaforo
from public.senal_seguimiento s
join public.ema_prac_halmed_senales h on h.dedupe_key = s.halmed_dedupe_key;

grant select on public.v_senal_seguimiento to authenticated;
