#!/usr/bin/env python3
"""
fda_srlc_monitor.py
Cambios de seguridad en fichas técnicas de EE. UU.: FDA "Drug Safety-related
Labeling Changes (SrLC)" → tabla Supabase public.fda_srlc_cambios
(pestaña "Cambios FDA" del módulo Fichas Técnicas, cima/fda_srlc.js).

1. Listado: formulario "Date Search" del sitio (mismo contenido que su botón Excel:
   Drug Name, Active Ingredient, Application Number/Type, Supplement Date,
   Database Updated, Link).
2. Detalle: página de cada medicamento → suplemento, secciones modificadas, texto
   del cambio (lo añadido va subrayado) y PDF de la etiqueta aprobada.

El listado solo muestra el ÚLTIMO suplemento de cada medicamento. Por eso, si al leer
el detalle aparece otro suplemento dentro de la ventana consultada, también se guarda
(en_listado = false) y no se pierde ningún cambio entre dos corridas.

Solo se pide el detalle de lo nuevo o de lo que la FDA actualizó. El upsert por
(drug_name_id, fecha_suplemento) es idempotente. Si el sitio responde algo inesperado
(sin tabla de resultados) termina con error: nunca se confunde con "sin cambios".

Uso:
    python fda_srlc/fda_srlc_monitor.py [--desde 2026-01-01] [--hasta AAAA-MM-DD]
                                        [--salida filas.json] [--dry-run]
"""

import argparse
import json
import os
import re
import sys
import time
from datetime import date, datetime, timedelta

import requests
from bs4 import BeautifulSoup

BASE = "https://www.accessdata.fda.gov/scripts/cder/safetylabelingchanges/index.cfm"
SUPABASE_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SUPABASE_KEY = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "")
TABLA = "fda_srlc_cambios"
INICIO = "2026-01-01"          # primer año cargado
VENTANA_DIAS = 120             # la FDA publica hasta ~7 semanas después del suplemento
LOTE = 50
SECCIONES = ["BW", "C", "WP", "AR", "DI", "USP", "MG"]

# Título de sección en la web → código (los mismos del formulario de la FDA)
CLAVES = [("boxed", "BW"), ("contraindication", "C"), ("warning", "WP"), ("precaution", "WP"),
          ("adverse", "AR"), ("interaction", "DI"), ("population", "USP"),
          ("pci", "MG"), ("patient", "MG"), ("medication guide", "MG")]

http = requests.Session()
http.headers["User-Agent"] = "Mozilla/5.0 (compatible; ConkoSafeIA/1.0; +https://conkomerco.com)"


def limpio(s: str | None) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


def iso(s: str) -> str | None:
    """'08/11/2026' (mes/día/año) → '2026-08-11'."""
    m = re.search(r"\d{1,2}/\d{1,2}/\d{4}", s or "")
    return datetime.strptime(m[0], "%m/%d/%Y").date().isoformat() if m else None


def us(d: str) -> str:
    return date.fromisoformat(d).strftime("%m/%d/%Y")


def pedir(metodo: str, evento: str, **kw) -> str:
    for intento in range(4):
        try:
            r = http.request(metodo, f"{BASE}?event={evento}", timeout=60, **kw)
            if r.status_code == 200:
                return r.text
            error = f"HTTP {r.status_code}"
        except requests.RequestException as e:
            error = str(e)
        time.sleep(5 * 2 ** intento)
    raise RuntimeError(f"La FDA no respondió ({evento}): {error}")


def leer_listado(html: str) -> list[dict]:
    tabla = BeautifulSoup(html, "html.parser").select_one("table#example")
    if tabla is None:
        raise RuntimeError("La página de la FDA no trae la tabla de resultados (¿bloqueo o cambio de formato?)")
    filas = []
    for tr in tabla.select("tbody tr"):
        td = tr.find_all("td")
        a = tr.find("a", href=re.compile(r"DrugNameID=\d+"))
        if len(td) < 6 or not a:
            continue
        idd = re.search(r"DrugNameID=(\d+)", a["href"])[1]
        filas.append({
            "drug_name_id": int(idd),
            "nombre_medicamento": limpio(td[0].get_text(" ")),
            "principio_activo": limpio(td[1].get_text(" ")) or None,
            "numero_solicitud": limpio(td[2].get_text()),
            "tipo_solicitud": limpio(td[3].get_text()),
            "fecha_suplemento": iso(td[4].get_text()),
            "fecha_actualizacion_bd": iso(td[5].get_text()),
            "url_detalle": f"{BASE}?event=searchdetail.page&DrugNameID={idd}",
        })
    malas = [f for f in filas if not (f["nombre_medicamento"] and f["fecha_suplemento"])]
    if malas:
        raise RuntimeError(f"{len(malas)} filas del listado sin nombre o fecha: {malas[:2]}")
    return filas


def codigo_seccion(titulo: str) -> str:
    t = titulo.lower()
    return next((c for k, c in CLAVES if k in t), "OTRA")


ETIQUETAS = {"p", "b", "strong", "i", "em", "u", "ul", "ol", "li", "br", "sub", "sup",
             "table", "thead", "tbody", "tr", "td", "th"}


def html_limpio(nodo) -> str:
    """Conserva solo formato básico (el subrayado marca lo añadido); sin atributos ni scripts."""
    copia = BeautifulSoup(str(nodo), "html.parser")
    for t in copia(["script", "style"]):
        t.decompose()
    for t in copia.find_all(True):
        if t.name not in ETIQUETAS:
            t.unwrap()
        else:
            t.attrs = {k: v for k, v in t.attrs.items() if k in ("colspan", "rowspan")}
    for t in copia.find_all(["p", "u", "b", "i", "li"]):
        if not t.get_text(strip=True).strip("\xa0") and not t.find("br"):
            t.decompose()
    return limpio(str(copia))


def leer_detalle(html: str) -> dict[str, dict]:
    """{fecha_suplemento: {suplemento, url_etiqueta, secciones, detalle}}; une suplementos del mismo día."""
    acordeon = BeautifulSoup(html, "html.parser").select_one("#accordion")
    if acordeon is None:
        raise RuntimeError("Detalle sin acordeón de suplementos")
    out: dict[str, dict] = {}
    for h3 in acordeon.select("h3.accordion-header"):
        fecha = iso(h3.get_text(" "))
        cuerpo = h3.find_next("div", class_="ui-accordion-content")
        if not fecha or cuerpo is None:
            continue
        small = h3.find("small") or h3.find_next("small")
        supl = re.search(r"SUPPL-?\s*\d+", small.get_text() if small else "", re.I)
        x = out.setdefault(fecha, {"suplemento": [], "url_etiqueta": None, "secciones": [], "detalle": []})
        if supl:
            x["suplemento"].append(supl[0].upper())
        pdf = cuerpo.find("a", href=re.compile(r"\.pdf", re.I))
        if pdf and not x["url_etiqueta"]:
            x["url_etiqueta"] = re.sub(r"^http://", "https://", pdf["href"].strip())
        for h4 in cuerpo.find_all("h4", recursive=False):  # dentro del texto también hay <h4>
            titulo = limpio(h4.get_text(" "))
            cod = codigo_seccion(titulo)
            if cod not in x["secciones"]:
                x["secciones"].append(cod)
            sub, bloques = "", []
            for n in h4.find_next_siblings():
                if n.name == "h4":
                    break
                if n.name == "strong":
                    sub = limpio(n.get_text(" "))
                elif n.name == "div":
                    bloques.append({"subtitulo": sub, "html": html_limpio(n.decode_contents())})
                    sub = ""
            x["detalle"].append({"codigo": cod, "titulo": titulo, "bloques": bloques})
    for x in out.values():
        x["suplemento"] = ", ".join(dict.fromkeys(x["suplemento"])) or None
        x["secciones"].sort(key=lambda c: (SECCIONES + ["OTRA"]).index(c))
    return out


def resumir(detalle: list[dict], tope: int = 700) -> str | None:
    """Párrafos que contienen texto añadido (<u>), con su código de sección; si no hay, el primer texto."""
    marcados, otros = [], []
    for s in detalle:
        for b in s["bloques"]:
            for n in BeautifulSoup(b["html"], "html.parser").find_all(["p", "li", "td"]):
                if n.find(["p", "li", "td"]):
                    continue                                   # solo el nivel más interno
                texto = n.get_text(" ", strip=True).strip(" .…\xa0")
                if len(texto) < 3 or re.match(r"\(?additions? and/?\s?or", texto, re.I):
                    continue
                (marcados if n.find("u") else otros).append((s["codigo"], limpio(n.decode_contents())))
    out, largo, previo = [], 0, None
    for cod, h in marcados or otros[:2]:
        if out and largo + len(h) > tope:
            break
        out.append((f"<b>[{cod}]</b> " if cod != previo else "") + h)
        largo, previo = largo + len(h), cod
    return "<br>".join(out) or None


def cabeceras(**extra) -> dict:
    return {"apikey": SUPABASE_KEY, "Authorization": f"Bearer {SUPABASE_KEY}",
            "Content-Type": "application/json", **extra}


def ya_cargados() -> dict[tuple[int, str], str | None]:
    """Filas con detalle ya guardado: {(drug_name_id, fecha_suplemento): fecha_actualizacion_bd}."""
    out, desde = {}, 0
    while True:
        r = requests.get(f"{SUPABASE_URL}/rest/v1/{TABLA}", timeout=60, headers=cabeceras(), params={
            "select": "drug_name_id,fecha_suplemento,fecha_actualizacion_bd", "detalle": "neq.[]",
            "order": "id", "limit": 1000, "offset": desde})
        r.raise_for_status()
        lote = r.json()
        out.update({(f["drug_name_id"], f["fecha_suplemento"]): f["fecha_actualizacion_bd"] for f in lote})
        if len(lote) < 1000:
            return out
        desde += 1000


def upsert(filas: list[dict]) -> None:
    for i in range(0, len(filas), LOTE):
        r = requests.post(f"{SUPABASE_URL}/rest/v1/{TABLA}?on_conflict=drug_name_id,fecha_suplemento",
                          headers=cabeceras(Prefer="resolution=merge-duplicates,return=minimal"),
                          json=filas[i:i + LOTE], timeout=120)
        if r.status_code >= 300:
            sys.exit(f"✗ Supabase, lote {i // LOTE + 1}: {r.status_code} {r.text[:400]}")


def main() -> None:
    hoy = date.today()
    ap = argparse.ArgumentParser(description="FDA SrLC → Supabase fda_srlc_cambios")
    ap.add_argument("--desde", default="", help=f"AAAA-MM-DD (por defecto, {VENTANA_DIAS} días atrás)")
    ap.add_argument("--hasta", default="", help="AAAA-MM-DD (por defecto, hoy)")
    ap.add_argument("--pausa", type=float, default=0.7, help="segundos entre páginas de detalle")
    ap.add_argument("--salida", help="guarda además las filas en un JSON")
    ap.add_argument("--dry-run", action="store_true", help="no lee ni escribe en Supabase")
    a = ap.parse_args()
    desde = a.desde or max(INICIO, (hoy - timedelta(days=VENTANA_DIAS)).isoformat())
    hasta = a.hasta or hoy.isoformat()
    if not a.dry_run and not (SUPABASE_URL and SUPABASE_KEY):
        sys.exit("Faltan SUPABASE_URL / SUPABASE_SERVICE_ROLE_KEY")

    html = pedir("POST", "searchResult.page", data={
        "date_range_from": us(desde), "date_range_to": us(hasta), "section": SECCIONES, "Datesearch": ""})
    listado = leer_listado(html)
    print(f"→ FDA SrLC {desde} a {hasta}: {len(listado)} medicamentos con cambios")
    if not listado:
        sys.exit("✗ El listado vino vacío para la ventana consultada: revisar el sitio de la FDA")

    previos = {} if a.dry_run else ya_cargados()
    pendientes = [f for f in listado
                  if previos.get((f["drug_name_id"], f["fecha_suplemento"]), "-") != f["fecha_actualizacion_bd"]]
    print(f"  {len(listado) - len(pendientes)} ya cargados · {len(pendientes)} nuevos o actualizados")

    filas, fallos = [], []
    vacio = {"suplemento": None, "url_etiqueta": None, "secciones": [], "detalle": []}
    for n, f in enumerate(pendientes, 1):
        try:
            det = leer_detalle(pedir("GET", f"searchdetail.page&DrugNameID={f['drug_name_id']}"))
        except RuntimeError as e:
            fallos.append(f"{f['nombre_medicamento']}: {e}")
            det = {}
        if det and f["fecha_suplemento"] not in det:
            fallos.append(f"{f['nombre_medicamento']}: el detalle no trae el suplemento {f['fecha_suplemento']}")
        filas.append({**f, **det.get(f["fecha_suplemento"], vacio), "en_listado": True})
        for fecha, x in det.items():                       # otros suplementos de la misma ventana
            if desde <= fecha <= hasta and fecha != f["fecha_suplemento"] \
                    and (f["drug_name_id"], fecha) not in previos:
                filas.append({**f, **x, "fecha_suplemento": fecha, "fecha_actualizacion_bd": None,
                              "en_listado": False})
        if n % 50 == 0:
            print(f"  … {n}/{len(pendientes)}", flush=True)
        time.sleep(a.pausa)

    for f in filas:
        f["resumen"] = resumir(f["detalle"])
    extra = sum(not f["en_listado"] for f in filas)
    print(f"  {len(filas)} filas: {len(filas) - extra} del listado + {extra} suplementos anteriores de la ventana")
    for x in fallos:
        print(f"::warning::{x}")
    if a.salida:
        with open(a.salida, "w", encoding="utf-8") as fh:
            json.dump(filas, fh, ensure_ascii=False)
    if not a.dry_run:
        upsert(filas)
        print(f"✓ {TABLA}: {len(filas)} filas upsert")
    if fallos and len(fallos) > len(pendientes) / 2:
        sys.exit("✗ Falló más de la mitad de los detalles: revisar el sitio de la FDA")


if __name__ == "__main__":
    main()
