-- Aplicada en Supabase (ggbnfdaxtsngsjssrwrl) el 25/12/2026 como "perfiles_acceso_ema_prac".
-- Permiso del módulo EMA PRAC: lo concede un administrador (panel Usuarios). Por defecto, nadie.
alter table public.perfiles add column if not exists acceso_ema_prac boolean not null default false;

create or replace function public.admin_set_acceso_ema_prac(target_id uuid, acceso boolean)
returns void language plpgsql security definer set search_path to 'public'
as $function$
begin
  if not public.es_admin() then
    raise exception 'Solo un administrador puede modificar el acceso al módulo EMA PRAC.';
  end if;
  update public.perfiles set acceso_ema_prac = admin_set_acceso_ema_prac.acceso where id = target_id;
end;
$function$;
revoke all on function public.admin_set_acceso_ema_prac(uuid, boolean) from public, anon;
grant execute on function public.admin_set_acceso_ema_prac(uuid, boolean) to authenticated, service_role;

-- Cuenta técnica de lectura de ConkoSafe: ConkoSafe ya comprueba que el usuario tenga el módulo
update public.perfiles set acceso_ema_prac = true where email ilike '%lector%' and rol = 'usuario';

-- Términos MedDRA: ya no basta con estar registrado; hace falta el permiso (o ser administrador)
drop policy if exists "lectura registrados ema_terminos_medicos" on public.ema_terminos_medicos;
drop policy if exists "lectura registrados ema_terminos_medicos_version" on public.ema_terminos_medicos_version;
create policy "lectura autorizados ema_terminos_medicos"
  on public.ema_terminos_medicos for select to authenticated
  using ((select exists (select 1 from public.perfiles p
    where p.id = (select auth.uid()) and (p.rol = 'admin' or p.acceso_ema_prac))));
create policy "lectura autorizados ema_terminos_medicos_version"
  on public.ema_terminos_medicos_version for select to authenticated
  using ((select exists (select 1 from public.perfiles p
    where p.id = (select auth.uid()) and (p.rol = 'admin' or p.acceso_ema_prac))));
