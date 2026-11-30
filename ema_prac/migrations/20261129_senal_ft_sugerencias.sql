-- =====================================================================
-- Alertas-analyzer · Cruce señal PRAC -> cambios de ficha técnica en CIMA
-- Sugiere, para cada señal en seguimiento, las FT de CIMA modificadas
-- DESPUÉS de la reunión del PRAC cuyo nombre contiene el principio activo.
-- El usuario confirma la sugerencia en la pestaña "Seguimiento de señales".
-- Proyecto Supabase: ggbnfdaxtsngsjssrwrl · solo aditiva.
-- =====================================================================

-- 1) Raíz en español a partir del INN en inglés (reglas simples):
--    ph->f, th->t, y->i, ll->l, -ium->-i, sin 'e' final.
--    Lithium->liti(o) · Cefpodoxime->cefpodoxim(a) · Oxacillin->oxacilin(a)
create or replace function public.fn_inn_raiz(p text)
returns text language sql immutable
set search_path to 'public', 'extensions'
as $$
  select regexp_replace(regexp_replace(
           replace(replace(replace(replace(lower(extensions.unaccent(p)),
             'ph','f'),'th','t'),'y','i'),'ll','l'),
           'ium$','i'), 'e$','');
$$;

-- 2) Equivalencias manuales (marcas o nombres que no siguen la regla).
--    Si el INN completo de la señal está aquí, se usan estos términos en su lugar.
--    Ej.: insert into inn_equivalencia values ('Axicabtagene ciloleucel', '{yescarta}');
create table if not exists public.inn_equivalencia (
  inn_en      text primary key,
  terminos_es text[] not null,
  notas       text,
  creado_en   timestamptz not null default now()
);
alter table public.inn_equivalencia enable row level security;
create policy "lectura inn_equivalencia" on public.inn_equivalencia
  for select to authenticated using (true);
create policy "editar inn_equivalencia" on public.inn_equivalencia
  for all to authenticated
  using ((select public.tiene_acceso_senales()))
  with check ((select public.tiene_acceso_senales()));

-- 3) Grupos de raíces por INN.
--    ';' separa principios activos alternativos (basta que coincida uno);
--    ',' o ' and ' separa los de una combinación (deben estar todos);
--    las palabras dentro de cada parte son sinónimos (basta una).
create or replace function public.fn_inn_grupos(p_inn text)
returns table (componente int, parte int, raices text[])
language plpgsql immutable
set search_path to 'public', 'extensions'
as $$
declare
  stop text[] := array['pegylated','liposomal','hydrochloride','sulfate','sulphate','acetate',
    'vaccine','live','device','intrauterine','related','substances','contrast','agents','beta',
    'drops','suspension','ointment','transdermal','patch','measles','mumps','rubella','topical',
    'oral','acid','sodium'];
  s text; comp text; sub text; ci int := 0; si int; rs text[];
begin
  s := lower(extensions.unaccent(regexp_replace(coalesce(p_inn,''), '\([^)]*\)', '', 'g')));
  s := regexp_replace(s, '^[^:;]*:', '');          -- "X-ray contrast agents: ..." -> "..."
  foreach comp in array string_to_array(s, ';') loop
    ci := ci + 1; si := 0;
    foreach sub in array regexp_split_to_array(comp, ',| and ') loop
      select array_agg(distinct public.fn_inn_raiz(w)) into rs
      from regexp_split_to_table(sub, '[^a-z]+') w
      where length(w) >= 4 and not (w = any(stop)) and length(public.fn_inn_raiz(w)) >= 4;
      if rs is not null then
        si := si + 1; componente := ci; parte := si; raices := rs; return next;
      end if;
    end loop;
  end loop;
end $$;

-- 4) Vista de sugerencias (una fila por señal + cambio de FT en CIMA).
--    CTE materializados: las raíces se calculan una vez por señal (antes se
--    recalculaban por fila de CIMA y la consulta excedía el timeout).
create or replace view public.v_senal_ft_sugerencias with (security_invoker = true) as
with seg as materialized (
  select s.id as senal_id, h.inn, h.reunion_inicio as desde
  from public.senal_seguimiento s join public.ema_prac_halmed_senales h on h.dedupe_key = s.halmed_dedupe_key
  where s.estado_ft_eu = 'pendiente'),
grp as materialized (
  select seg.senal_id, seg.desde, g.componente, g.parte, unnest(g.raices) as raiz
  from seg left join public.inn_equivalencia e on lower(e.inn_en) = lower(seg.inn)
  cross join lateral (
    select 1 as componente, 1 as parte, array(select public.fn_inn_raiz(t) from unnest(e.terminos_es) t) as raices where e.inn_en is not null
    union all
    select * from public.fn_inn_grupos(seg.inn) where e.inn_en is null) g),
partes as materialized (
  select senal_id, componente, count(distinct parte) as n from grp group by 1, 2),
cima as materialized (
  select c.id, c.fecha_cambio, lower(extensions.unaccent(c.nombre_medicamento)) as nombre_norm
  from public.cima_cambios c
  where c.tiene_ficha_tecnica and c.fecha_cambio >= (select min(desde) from seg)),
hits as (
  select g.senal_id, g.componente, c.id as cid, count(distinct g.parte) as n
  from grp g join cima c on c.fecha_cambio >= g.desde and c.nombre_norm ~ ('\m' || g.raiz)
  group by 1, 2, 3),
ok as (
  select distinct h.senal_id, h.cid
  from hits h join partes p on p.senal_id = h.senal_id and p.componente = h.componente and p.n = h.n)
select ok.senal_id, c.nregistro, c.nombre_medicamento, c.laboratorio_titular, c.fecha_cambio, c.otros_cambios, c.ficha_tecnica_url
from ok join public.cima_cambios c on c.id = ok.cid;

grant select on public.v_senal_ft_sugerencias to authenticated;

-- 5) (29/11/2026) La vista suma la fuente EMA (public.ema_pi_cambios, repo EMA-APi):
--    columna nueva `fuente` = 'CIMA' | 'EMA'; para EMA, nregistro = Nº EMEA/H/C.
drop view if exists public.v_senal_ft_sugerencias;
create view public.v_senal_ft_sugerencias with (security_invoker = true) as
with seg as materialized (
  select s.id as senal_id, h.inn, h.reunion_inicio as desde
  from public.senal_seguimiento s join public.ema_prac_halmed_senales h on h.dedupe_key = s.halmed_dedupe_key
  where s.estado_ft_eu = 'pendiente'),
grp as materialized (
  select seg.senal_id, seg.desde, g.componente, g.parte, unnest(g.raices) as raiz
  from seg left join public.inn_equivalencia e on lower(e.inn_en) = lower(seg.inn)
  cross join lateral (
    select 1 as componente, 1 as parte, array(select public.fn_inn_raiz(t) from unnest(e.terminos_es) t) as raices where e.inn_en is not null
    union all
    select * from public.fn_inn_grupos(seg.inn) where e.inn_en is null) g),
partes as materialized (
  select senal_id, componente, count(distinct parte) as n from grp group by 1, 2),
-- Candidatos de las dos fuentes: CIMA (AEMPS, nombre en español) y EMA (medicamentos
-- centralizados; se compara contra INN + principio activo + nombre, normalizados con
-- las mismas reglas ph->f, th->t, y->i, ll->l para que la raíz coincida).
cand as materialized (
  select 'CIMA'::text as fuente, c.id::text as cid, c.fecha_cambio, c.nregistro as codigo,
         c.nombre_medicamento, c.laboratorio_titular as titular, c.otros_cambios as detalle,
         c.ficha_tecnica_url as url,
         lower(extensions.unaccent(c.nombre_medicamento)) as texto
  from public.cima_cambios c
  where c.tiene_ficha_tecnica and c.fecha_cambio >= (select min(desde) from seg)
  union all
  select 'EMA', e.id::text, e.fecha_cambio, e.ema_product_number,
         e.nombre_medicamento, e.titular,
         concat_ws(' · ', e.inn, e.procedimiento),
         coalesce(e.url_pi_es, e.url_pi_en),
         replace(replace(replace(replace(lower(extensions.unaccent(
           concat_ws(' ', e.inn, e.principio_activo, e.nombre_medicamento))),
           'ph','f'),'th','t'),'y','i'),'ll','l')
  from public.ema_pi_cambios e
  where e.fecha_cambio >= (select min(desde) from seg)),
hits as (
  select g.senal_id, g.componente, c.fuente, c.cid, count(distinct g.parte) as n
  from grp g join cand c on c.fecha_cambio >= g.desde and c.texto ~ ('\m' || g.raiz)
  group by 1, 2, 3, 4),
ok as (
  select distinct h.senal_id, h.fuente, h.cid
  from hits h join partes p on p.senal_id = h.senal_id and p.componente = h.componente and p.n = h.n)
select ok.senal_id, c.fuente, c.codigo as nregistro, c.nombre_medicamento, c.titular as laboratorio_titular,
       c.fecha_cambio, c.detalle as otros_cambios, c.url as ficha_tecnica_url
from ok join cand c on c.fuente = ok.fuente and c.cid = ok.cid;
grant select on public.v_senal_ft_sugerencias to authenticated;
