"""
cima_sync_supabase.py
Sube a Supabase (tabla public.cima_cambios) los cambios de Ficha Técnica /
Prospecto que cima_monitor.py acumula en cima/data/cima_acumulado.json.

- Upsert idempotente por (nregistro, fecha_cambio): se puede correr cuantas
  veces se quiera; la primera vez carga todo el histórico acumulado.
- Requiere SUPABASE_URL y SUPABASE_SERVICE_ROLE_KEY (secrets del repo).

Uso:
    python cima/cima_sync_supabase.py [--data-dir cima/data] [--dry-run]
"""

import argparse
import json
import os
import sys
from datetime import datetime

import requests

SUPABASE_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SUPABASE_KEY = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "")
LOTE = 500

TIPO = {"ft": "Ficha técnica", "prosp": "Prospecto", "both": "Ficha técnica y prospecto"}


def fecha_iso(s: str) -> str | None:
    """'27/11/2026 07:56' -> '2026-11-27'."""
    try:
        return datetime.strptime((s or "")[:10], "%d/%m/%Y").date().isoformat()
    except ValueError:
        return None


def url_y_tipo(html: str | None, pdf: str | None) -> tuple[str | None, str | None]:
    if html:
        return html, "HTML"
    if pdf:
        return pdf, "PDF"
    return None, None


def preparar(registros: list[dict]) -> list[dict]:
    filas = {}
    for r in registros:
        nreg = str(r.get("nreg") or "").strip()
        fecha = fecha_iso(r.get("fecha"))
        nombre = (r.get("nombre") or "").strip()
        if not (nreg and fecha and nombre):
            continue
        ft_url, ft_tipo = url_y_tipo(r.get("ft_html"), r.get("ft_pdf"))
        p_url, p_tipo = url_y_tipo(r.get("p_html"), r.get("p_pdf"))
        filas[(nreg, fecha)] = {  # el último registro del día gana
            "nregistro": nreg,
            "nombre_medicamento": nombre,
            "laboratorio_titular": (r.get("lab") or "").strip() or None,
            "fecha_cambio": fecha,
            # CHECK de la tabla: NUEVO | BAJA | MODIFICADO
            "tipo_cambio": (r.get("tipo") or "MODIFICADO").upper(),
            # qué documento cambió (FT / prospecto / ambos) + lo que CIMA anote en "otros"
            "otros_cambios": " · ".join(x for x in (TIPO.get(r.get("cat"), r.get("cat")),
                                                     (r.get("otros") or "").strip()) if x) or None,
            "tiene_ficha_tecnica": bool(r.get("has_ft")),
            "ficha_tecnica_url": ft_url,
            "ficha_tecnica_tipo": ft_tipo,
            "tiene_prospecto": bool(r.get("has_prosp")),
            "prospecto_url": p_url,
            "prospecto_tipo": p_tipo,
        }
    return list(filas.values())


def upsert(filas: list[dict]) -> int:
    url = f"{SUPABASE_URL}/rest/v1/cima_cambios?on_conflict=nregistro,fecha_cambio"
    headers = {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {SUPABASE_KEY}",
        "Content-Type": "application/json",
        "Prefer": "resolution=merge-duplicates,return=minimal",
    }
    total = 0
    for i in range(0, len(filas), LOTE):
        lote = filas[i:i + LOTE]
        r = requests.post(url, headers=headers, json=lote, timeout=120)
        if r.status_code >= 300:
            print(f"  ✗ lote {i // LOTE + 1}: {r.status_code} {r.text[:300]}", file=sys.stderr)
            sys.exit(1)
        total += len(lote)
    return total


def main() -> None:
    ap = argparse.ArgumentParser(description="Sync CIMA (cima_acumulado.json) -> Supabase cima_cambios")
    ap.add_argument("--data-dir", default=os.path.join(os.path.dirname(__file__), "data"))
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    ruta = os.path.join(args.data_dir, "cima_acumulado.json")
    with open(ruta, encoding="utf-8") as f:
        registros = json.load(f).get("registros") or []
    filas = preparar(registros)
    print(f"→ {len(registros)} registros en el acumulado · {len(filas)} filas únicas (nregistro, fecha)")

    if args.dry_run:
        print(json.dumps(filas[:2], ensure_ascii=False, indent=2))
        return
    if not (SUPABASE_URL and SUPABASE_KEY):
        sys.exit("Faltan SUPABASE_URL / SUPABASE_SERVICE_ROLE_KEY")
    print(f"✓ cima_cambios: {upsert(filas)} filas upsert")


if __name__ == "__main__":
    main()
