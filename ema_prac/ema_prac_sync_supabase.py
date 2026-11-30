#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ema_prac_sync_supabase.py
==========================
Sube (upsert) los JSON generados por scraper_ema_prac.py a Supabase.

- Lee ema_prac/data/ema_prac_minutas.json          -> tabla public.ema_prac_minutas
- Lee ema_prac/data/ema_prac_recomendaciones.json  -> tabla public.ema_prac_recomendaciones
- Lee ema_prac/data/ema_prac_halmed_senales.json   -> tabla public.ema_prac_halmed_senales
- Lee ema_prac/data/ema_prac_senales.json          -> tabla public.ema_prac_senales
  (INN / Señal / Acción para el titular, desde la lista acumulada de HALMED)
- Lee ema_prac/data/ema_noticias.json              -> tabla public.ema_noticias
  (News JSON data file de EMA, refrescado cada 5 días)
- Lee ema_prac/data/ema_arbitrajes.json            -> tabla public.ema_arbitrajes
  (Referrals JSON data file de EMA, refrescado a diario)
- Lee ema_prac/data/ema_monitoreo_adicional.json   -> tabla public.ema_monitoreo_adicional
  (lista ▼ de medicamentos bajo seguimiento adicional, refrescada cada mes)

Usa la SERVICE_ROLE key (bypassa RLS) y hace upsert idempotente con
on_conflict=dedupe_key + Prefer: resolution=merge-duplicates (mismo patrón
que india_sync_supabase.py y fda_aems_sync_from_json.py), así que se puede
correr cuantas veces quieras sin duplicar filas.

Variables de entorno requeridas (GitHub Secrets):
  SUPABASE_URL                 ej. https://ggbnfdaxtsngsjssrwrl.supabase.co
  SUPABASE_SERVICE_ROLE_KEY    service_role key (secreta, NUNCA en el cliente)

Uso local:
  python3 ema_prac/ema_prac_sync_supabase.py                    # todo
  python3 ema_prac/ema_prac_sync_supabase.py --fuente prac      # minutas/recom/HALMED
  python3 ema_prac/ema_prac_sync_supabase.py --fuente noticias  # solo ema_noticias
  python3 ema_prac/ema_prac_sync_supabase.py --fuente arbitrajes  # solo ema_arbitrajes
  python3 ema_prac/ema_prac_sync_supabase.py --fuente monitoreo   # solo ema_monitoreo_adicional
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent
LOTE = 100  # los contenido_md pueden pesar varios KB cada uno; lotes chicos son más seguros

SUPABASE_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SERVICE_KEY = (
    os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
    or os.environ.get("SUPABASE_SERVICE_KEY")  # nombre alterno por compatibilidad
)

if not SUPABASE_URL or not SERVICE_KEY:
    print("✗ Falta SUPABASE_URL o SUPABASE_SERVICE_ROLE_KEY en el entorno.", file=sys.stderr)
    sys.exit(1)


def cargar(nombre: str) -> list[dict]:
    ruta = ROOT / "data" / nombre
    if not ruta.exists():
        print(f"  (sin {nombre}, se omite)")
        return []
    return json.loads(ruta.read_text(encoding="utf-8"))


def deduplicar(filas: list[dict]) -> list[dict]:
    """Postgres rechaza un INSERT...ON CONFLICT si dos filas del MISMO lote
    comparten la clave de conflicto ('ON CONFLICT DO UPDATE command cannot
    affect row a second time', código 21000). Nos quedamos con la última
    aparición de cada dedupe_key (la más reciente en el JSON) antes de subir."""
    por_key: dict[str, dict] = {}
    for fila in filas:
        por_key[fila["dedupe_key"]] = fila
    descartadas = len(filas) - len(por_key)
    if descartadas:
        print(f"  ⚠️  {descartadas} fila(s) duplicada(s) por dedupe_key, se conserva solo la última")
    return list(por_key.values())


def upsert(tabla: str, filas: list[dict], lote: int = LOTE) -> int:
    filas = deduplicar(filas)
    if not filas:
        print(f"  {tabla}: nada que subir")
        return 0
    url = f"{SUPABASE_URL}/rest/v1/{tabla}?on_conflict=dedupe_key"
    headers = {
        "apikey": SERVICE_KEY,
        "Authorization": f"Bearer {SERVICE_KEY}",
        "Content-Type": "application/json",
        "Prefer": "resolution=merge-duplicates,return=minimal",
    }
    total = 0
    for i in range(0, len(filas), lote):
        chunk = filas[i:i + lote]
        r = requests.post(url, headers=headers, data=json.dumps(chunk), timeout=120)
        if r.status_code not in (200, 201, 204):
            print(f"  ✗ {tabla} lote {i // lote + 1}: {r.status_code} {r.text[:300]}", file=sys.stderr)
            r.raise_for_status()
        total += len(chunk)
        print(f"  {tabla}: {total}/{len(filas)} upsert")
    return total


def borrar(tabla: str, filtro: str) -> None:
    """DELETE con filtros PostgREST "campo=op.valor&campo2=op.valor2"."""
    from urllib.parse import quote
    partes = []
    for f in filtro.split("&"):
        campo, valor = f.split("=", 1)
        partes.append(f"{campo}={quote(valor, safe='.,()')}")
    r = requests.delete(f"{SUPABASE_URL}/rest/v1/{tabla}?{'&'.join(partes)}",
                        headers={"apikey": SERVICE_KEY, "Authorization": f"Bearer {SERVICE_KEY}"}, timeout=60)
    if r.status_code >= 300:
        print(f"  ⚠️  no se pudo limpiar {tabla} ({r.status_code}): {r.text[:200]}")


def preparar_minutas(regs: list[dict]) -> list[dict]:
    out = []
    for r in regs:
        titulo = (r.get("titulo") or "").strip()
        if not titulo or not r.get("dedupe_key"):
            continue
        out.append({
            "tipo_documento": r.get("tipo_documento"),
            "titulo": titulo,
            "fecha_reunion": r.get("fecha_reunion"),
            "referencia": r.get("referencia"),
            "fecha_publicacion": r.get("fecha_publicacion"),
            "url_pdf": r.get("url_pdf"),
            "contenido_md": r.get("contenido_md"),
            "dedupe_key": r["dedupe_key"],
        })
    return out


def preparar_recomendaciones(regs: list[dict]) -> list[dict]:
    out = []
    for r in regs:
        titulo = (r.get("titulo") or "").strip()
        if not titulo or not r.get("dedupe_key"):
            continue
        out.append({
            "titulo": titulo,
            "fecha_reunion": r.get("fecha_reunion"),
            "referencia": r.get("referencia"),
            "fecha_publicacion": r.get("fecha_publicacion"),
            "url_pdf": r.get("url_pdf"),
            "contenido_md": r.get("contenido_md"),
            "dedupe_key": r["dedupe_key"],
        })
    return out


CAMPOS_HALMED = (
    "inn", "senal", "reunion_texto", "reunion", "reunion_inicio", "accion_titular",
    "accion_raw", "nota_texto", "fuente_archivo", "fuente_url", "fuente_actualizado", "dedupe_key",
)


def preparar_halmed(regs: list[dict]) -> list[dict]:
    return [
        {k: r.get(k) for k in CAMPOS_HALMED}
        for r in regs
        if r.get("dedupe_key") and r.get("inn") and r.get("senal")
    ]


CAMPOS_NOTICIAS = (
    "titulo", "nota_prensa", "medicamentos", "categorias", "temas", "resumen",
    "fecha_publicacion", "fecha_actualizacion", "url", "primera_deteccion",
    "fuente_timestamp", "dedupe_key",
)


def preparar_noticias(regs: list[dict]) -> list[dict]:
    return [
        {k: r.get(k) for k in CAMPOS_NOTICIAS}
        for r in regs
        if r.get("dedupe_key") and (r.get("titulo") or "").strip()
    ]


CAMPOS_ARBITRAJES = (
    "nombre", "principios_activos", "categoria", "tipo", "estado", "en_curso", "arbitraje_seguridad",
    "nombres_centralizados", "nombres_nacionales", "clase", "referencia", "modelo_decision",
    "evaluado_por_prac", "modelo_autorizacion", "resultado_prac", "fecha_inicio",
    "fecha_recomendacion_prac", "fecha_posicion_cmdh", "fecha_opinion_comite", "fecha_decision_ce",
    "fecha_publicacion", "fecha_actualizacion", "url", "primera_deteccion", "estado_anterior",
    "fecha_cambio_estado", "fuente_timestamp", "dedupe_key",
)


def preparar_arbitrajes(regs: list[dict]) -> list[dict]:
    return [
        {k: r.get(k) for k in CAMPOS_ARBITRAJES}
        for r in regs
        if r.get("dedupe_key") and (r.get("nombre") or "").strip()
    ]


CAMPOS_MONITOREO = (
    "producto", "principio_activo", "motivo", "pass", "nuevo_principio_activo", "nuevo_biologico",
    "autorizacion_condicional", "circunstancias_excepcionales", "suspendido", "titular",
    "enlace_ficha", "fecha_inclusion", "fecha_inclusion_texto", "nuevo_en_revision",
    "cambio_en_revision", "retirado_en_revision", "estado", "en_lista", "revision",
    "fecha_revision", "primera_deteccion", "fecha_salida", "dedupe_key",
)


def preparar_monitoreo(regs: list[dict]) -> list[dict]:
    return [
        {k: r.get(k) for k in CAMPOS_MONITOREO}
        for r in regs
        if r.get("dedupe_key") and (r.get("producto") or "").strip()
    ]


def main() -> None:
    ap = argparse.ArgumentParser(description="Sync EMA PRAC + Noticias a Supabase")
    ap.add_argument("--fuente", choices=("todo", "prac", "noticias", "arbitrajes", "monitoreo"), default="todo")
    fuente = ap.parse_args().fuente
    print(f"→ Sincronizando módulo EMA a Supabase (fuente: {fuente})")
    resumen = []

    if fuente in ("todo", "prac"):
        minutas = preparar_minutas(cargar("ema_prac_minutas.json"))
        recomendaciones = preparar_recomendaciones(cargar("ema_prac_recomendaciones.json"))
        n1 = upsert("ema_prac_minutas", minutas)
        n2 = upsert("ema_prac_recomendaciones", recomendaciones)
        halmed = preparar_halmed(cargar("ema_prac_halmed_senales.json"))
        # Señales provisionales extraídas del PDF de EMA: se borran SOLO las de reuniones que HALMED ya
        # publicó (sus filas oficiales las reemplazan). Las demás se actualizan por dedupe_key sin cambiar
        # de id, así no se pierde el vínculo en Producto y Titular (alertas_producto_titular.alerta_ema_id).
        cubiertas = sorted({r["reunion_inicio"] for r in halmed
                            if r.get("reunion_inicio") and r.get("fuente_archivo") != "EMA PDF (texto extraído)"})
        for i in range(0, len(cubiertas), 50):
            lista = ",".join(cubiertas[i:i + 50])
            borrar("ema_prac_halmed_senales",
                   f"fuente_archivo=eq.EMA PDF (texto extraído)&reunion_inicio=in.({lista})")
        n3 = upsert("ema_prac_halmed_senales", halmed)
        # Señales extraídas de las tablas de los PDF de recomendaciones (scraper_ema_prac.py ya
        # genera ema_prac_senales.json; antes no se subía y la tabla quedó congelada en julio 2026)
        senales = [r for r in cargar("ema_prac_senales.json") if r.get("dedupe_key")]
        n3b = upsert("ema_prac_senales", senales)
        resumen.append(f"Minutas/Agendas: {n1} · Recomendaciones: {n2} · Señales HALMED: {n3} · Señales PDF: {n3b}")

    if fuente in ("todo", "noticias"):
        # Filas livianas (sin contenido_md): lotes de 500 bastan y aceleran ~3900 filas
        n4 = upsert("ema_noticias", preparar_noticias(cargar("ema_noticias.json")), lote=500)
        resumen.append(f"Noticias EMA: {n4}")

    if fuente in ("todo", "arbitrajes"):
        n5 = upsert("ema_arbitrajes", preparar_arbitrajes(cargar("ema_arbitrajes.json")), lote=500)
        resumen.append(f"Arbitrajes EMA: {n5}")

    if fuente in ("todo", "monitoreo"):
        n6 = upsert("ema_monitoreo_adicional", preparar_monitoreo(cargar("ema_monitoreo_adicional.json")), lote=500)
        resumen.append(f"Seguimiento adicional ▼: {n6}")

    print("\n✓ Listo — " + " · ".join(resumen))


if __name__ == "__main__":
    main()
