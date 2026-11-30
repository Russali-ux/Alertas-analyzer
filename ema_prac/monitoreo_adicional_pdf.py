#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
monitoreo_adicional_pdf.py
==========================
Parser del PDF "List of medicinal products under additional monitoring" de la EMA
(EMA/245297/2013, revisión mensual, ~400 productos con el triángulo negro ▼).

El PDF es una exportación de Excel SIN bordes de tabla, así que no sirve
find_tables(): las columnas se ubican por la posición x de los encabezados
(texto blanco sobre la banda azul) y las filas se arman anclando cada bloque de
texto a la celda "Date of inclusion" más cercana (las celdas van centradas en
vertical y cada fila tiene exactamente una fecha).

Además del texto, el PDF codifica dos marcas visuales que se conservan:
  - Fuente ROJA  → producto añadido a la lista en el mes de la revisión
                   (o solo una parte de la celda en rojo → dato modificado).
  - TACHADO      → producto retirado de la lista (se muestra tachado un mes
                   y luego desaparece del PDF).

Uso:
  from monitoreo_adicional_pdf import parsear_pdf
  datos = parsear_pdf("list.pdf")   # {"meta": {...}, "productos": [...]}
"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

import pymupdf

ROJO = 0xFF0000
# Encabezados (texto en minúsculas, prefijo) → clave de columna
ENCABEZADOS = (
    ("product name", "producto"),
    ("active substance", "principio_activo"),
    ("reason", "motivo"),
    ("marketing authorisation", "titular"),
    ("link to product", "enlace"),
    ("date of inclusion", "fecha"),
)
COLUMNAS = [c for _, c in ENCABEZADOS]
# Fallback si una página no trae encabezados (coordenadas de la Rev. 149, nov-2026)
X_DEFAULT = [19.0, 143.0, 270.0, 493.0, 691.0, 985.0]
MESES = {m: i for i, m in enumerate(
    ("january february march april may june july august september october november december").split(), 1)}


def _limpiar(t: str) -> str:
    return re.sub(r"\s+", " ", (t or "").replace("\t", " ")).strip()


def _fecha_mes(texto: str) -> str | None:
    """'November 2026' → '2026-11-01' (el PDF solo da mes y año)."""
    m = re.search(r"([A-Za-z]+)\s+(\d{4})", texto or "")
    if not m or m.group(1).lower() not in MESES:
        return None
    return f"{m.group(2)}-{MESES[m.group(1).lower()]:02d}-01"


def _columnas_pagina(page) -> tuple[list[float], float]:
    """x de inicio de cada columna y y inferior de la fila de encabezados."""
    xs: dict[str, float] = {}
    y_head = 0.0
    for b in page.get_text("dict")["blocks"]:
        for l in b.get("lines", []):
            for s in l["spans"]:
                if s["color"] != 0xFFFFFF:
                    continue
                t = s["text"].strip().lower()
                for pref, col in ENCABEZADOS:
                    if t.startswith(pref) and col not in xs:
                        xs[col] = s["bbox"][0]
                        y_head = max(y_head, s["bbox"][3])
    if len(xs) < len(COLUMNAS):
        return X_DEFAULT, y_head
    return [xs[c] for c in COLUMNAS], y_head


def _lineas_tachado(page) -> list[tuple[float, float, float]]:
    """Segmentos horizontales finos (x0, x1, y) — candidatos a tachado o subrayado."""
    out = []
    for d in page.get_drawings():
        r = d["rect"]
        if r.height <= 1.5 and r.width >= 8:
            out.append((r.x0, r.x1, (r.y0 + r.y1) / 2))
    return out


def _tachado(bbox, segmentos) -> bool:
    """Un segmento que cruza la línea de texto por su zona media (no el subrayado inferior)."""
    x0, y0, x1, y1 = bbox
    h = y1 - y0
    for sx0, sx1, sy in segmentos:
        if y0 + 0.25 * h <= sy <= y1 - 0.25 * h and sx0 < x1 - 2 and sx1 > x0 + 2:
            return True
    return False


def _col(x: float, xs: list[float]) -> int:
    idx = 0
    for i, xc in enumerate(xs):
        if x >= xc - 4:
            idx = i
    return idx


def _parsear_pagina(page) -> list[dict]:
    xs, y_head = _columnas_pagina(page)
    segmentos = _lineas_tachado(page)
    ancho_col = [(xs[i + 1] if i + 1 < len(xs) else page.rect.width) - xs[i] for i in range(len(xs))]

    # 1) Líneas de texto por columna: (y0, y1, texto, rojo, tachado, nº de bloque)
    #    PyMuPDF agrupa en un mismo bloque las líneas de una celda que se parte en
    #    varias líneas (y a veces celdas vecinas de la MISMA fila), nunca filas distintas;
    #    por eso celda = (bloque, columna).
    lineas: dict[int, list[list]] = {i: [] for i in range(len(xs))}
    for b in page.get_text("rawdict")["blocks"]:
        for l in b.get("lines", []):
            # Una misma línea (e incluso un mismo span, cuando el texto de una celda de Excel
            # desborda hacia la siguiente) puede abarcar varias columnas: se parte carácter
            # a carácter según la x de cada uno.
            por_col: dict[int, list] = {}
            for s in l["spans"]:
                for ch in s.get("chars", []):
                    c = _col(ch["bbox"][0], xs)
                    seg = por_col.setdefault(c, [])
                    if not seg or seg[-1]["span"] is not s:
                        seg.append({"span": s, "texto": "", "bbox": list(ch["bbox"])})
                    seg[-1]["texto"] += ch["c"]
                    bb = seg[-1]["bbox"]
                    bb[0], bb[1] = min(bb[0], ch["bbox"][0]), min(bb[1], ch["bbox"][1])
                    bb[2], bb[3] = max(bb[2], ch["bbox"][2]), max(bb[3], ch["bbox"][3])
            for c, segs in por_col.items():
                segs = [g for g in segs if g["texto"].strip()]
                if not segs:
                    continue
                x0 = min(g["bbox"][0] for g in segs)
                x1 = max(g["bbox"][2] for g in segs)
                y0 = min(g["bbox"][1] for g in segs)
                y1 = max(g["bbox"][3] for g in segs)
                if y1 < y_head + 3 or any(g["span"]["color"] == 0xFFFFFF for g in segs):
                    continue
                if x1 - x0 > ancho_col[c] + 60:   # texto que cruza columnas = nota/pie de página
                    continue
                texto = "".join(g["texto"] for g in segs)
                rojo = [g for g in segs if g["span"]["color"] == ROJO]
                lineas[c].append([y0, y1, texto,
                                  "todo" if len(rojo) == len(segs) else ("parte" if rojo else ""),
                                  _tachado((x0, y0, x1, y1), segmentos), b["number"]])

    # 2) Anclas = celdas de fecha (una por fila)
    anclas = [ln for ln in sorted(lineas[5]) if _fecha_mes(ln[2])]
    if not anclas:
        return []
    y_max = anclas[-1][1] + 30
    centros = [(a[0] + a[1]) / 2 for a in anclas]
    filas: list[dict[int, list]] = [{i: [] for i in range(len(xs))} for _ in anclas]
    for i, a in enumerate(anclas):
        filas[i][5].append(a)

    # 3) Celdas (bloque, columna) → fila cuya fecha tiene el centro vertical más cercano
    for c in range(len(xs) - 1):
        celdas: dict[int, list[list]] = {}
        for ln in lineas[c]:
            if ln[0] <= y_max:
                celdas.setdefault(ln[5], []).append(ln)
        for ls in celdas.values():
            cy = (min(l[0] for l in ls) + max(l[1] for l in ls)) / 2
            i = min(range(len(centros)), key=lambda k: abs(centros[k] - cy))
            filas[i][c].extend(ls)

    out = []
    for f in filas:
        cel = {}
        for i, col in enumerate(COLUMNAS):
            ls = sorted(f[i])
            if col == "enlace":   # las URL se parten en varias líneas sin espacio
                url = "".join(l[2].strip() for l in ls)
                # el "_" queda oculto por el subrayado del hipervínculo y sale como espacio
                if "ema.europa.eu" in url:
                    url = re.sub(r"\s+", "_", url)
                if url.startswith("http"):
                    url = re.sub(r"\s+", "", url)
                    url = re.sub(r"(\.pdf)(?:X+|N/A)$", r"\1", url)          # restos de celdas vecinas
                    url = re.sub(r"product-information_?en[._]pdf$", "product-information_en.pdf", url)
                    cel[col] = url
                else:
                    cel[col] = _limpiar(url)
            else:
                cel[col] = _limpiar(" ".join(l[2] for l in ls))
            cel[col + "_rojo"] = [l[3] for l in ls]
            cel[col + "_tachado"] = [l[4] for l in ls]
        out.append(cel)
    return out


def _nota(texto: str) -> tuple[str, list[str]]:
    """Separa las llamadas a nota ¹ ² del texto: ('PASS', ['1'])."""
    texto = re.sub(r"\bPASS\s?1\b", "PASS¹", texto)   # a veces el superíndice viene como "1" normal
    notas = re.findall(r"[¹²³⁴#]", texto)
    mapa = {"¹": "1", "²": "2", "³": "3", "⁴": "4", "#": "#"}
    return _limpiar(re.sub(r"[¹²³⁴]", "", texto)), [mapa[n] for n in notas]


def parsear_pdf(ruta: str | Path) -> dict:
    doc = pymupdf.open(str(ruta))
    texto0 = doc[0].get_text()
    m_fecha = re.search(r"(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})", texto0)
    fecha_rev = None
    if m_fecha and m_fecha.group(2).lower() in MESES:
        fecha_rev = f"{m_fecha.group(3)}-{MESES[m_fecha.group(2).lower()]:02d}-{int(m_fecha.group(1)):02d}"
    m_rev = re.search(r"EMA/\d+/\d+\s+Rev\.?\s*(\d+)", texto0)
    meta = {
        "referencia": "EMA/245297/2013",
        "revision": int(m_rev.group(1)) if m_rev else None,
        "fecha_revision": fecha_rev,
        "paginas": doc.page_count,
    }

    productos: list[dict] = []
    for page in doc:
        for c in _parsear_pagina(page):
            nombre, notas_n = _nota(c["producto"])
            if not nombre:
                continue
            motivo, notas_m = _nota(c["motivo"])
            enlace = c["enlace"]
            if not enlace.lower().startswith("http"):
                enlace = None
            rojos = [r for k in COLUMNAS for r in c[k + "_rojo"]]
            productos.append({
                "producto": nombre,
                "principio_activo": c["principio_activo"] or None,
                "motivo": motivo or None,
                "pass": bool(re.search(r"\bPASS\b", motivo)),
                "nuevo_principio_activo": "new active substance" in motivo.lower(),
                "nuevo_biologico": "new biological" in motivo.lower(),
                "autorizacion_condicional": "conditional" in motivo.lower(),
                "circunstancias_excepcionales": "exceptional circumstances" in motivo.lower(),
                "suspendido": "2" in notas_n + notas_m,
                "titular": c["titular"] or None,
                "enlace_ficha": enlace,
                "fecha_inclusion": _fecha_mes(c["fecha"]),
                "fecha_inclusion_texto": c["fecha"] or None,
                # Marcas visuales del PDF en ESTA revisión
                "nuevo_en_revision": bool(c["producto_rojo"]) and all(r == "todo" for r in c["producto_rojo"]),
                "cambio_en_revision": (not (c["producto_rojo"] and all(r == "todo" for r in c["producto_rojo"]))
                                       and any(rojos)),
                "retirado_en_revision": bool(c["producto_tachado"]) and all(c["producto_tachado"]),
                "pagina": page.number + 1,
            })
    return {"meta": meta, "productos": productos}


if __name__ == "__main__":
    import json
    import sys
    r = parsear_pdf(sys.argv[1])
    print(json.dumps(r["meta"], ensure_ascii=False))
    print(f"{len(r['productos'])} productos")
