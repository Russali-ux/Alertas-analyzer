#!/usr/bin/env python3
"""
fda_rems_monitor.py
REMS (Risk Evaluation and Mitigation Strategies) de la FDA → tabla Supabase public.fda_rems
(sección "REMS" de la pestaña Cambios FDA, cima/fda_rems.js).

1. Listado de REMS vigentes (index.cfm): nombre, principio activo, solicitud, fechas y elementos.
2. Detalle de cada uno: objetivo, obligaciones por participante, productos, materiales e
   historial de cambios ("Update history").
3. CSV oficiales (event=RemsData.page): requisitos ETASU de la versión vigente
   (REMS_Versions) y REMS liberados, es decir, programas que ya no están en vigor.

Son ~70 páginas: cada corrida refresca todos los vigentes. El upsert por rems_id es
idempotente. Si la web cambia de formato termina con error y no toca la tabla.

Uso:  python fda_srlc/fda_rems_monitor.py [--salida filas.json] [--dry-run]
"""

import argparse
import csv
import io
import json
import re
import sys
import time

import requests
from bs4 import BeautifulSoup

import fda_srlc_monitor as base
from fda_srlc_monitor import cabeceras, html_limpio, iso, limpio

URL = "https://www.accessdata.fda.gov/scripts/cder/rems/index.cfm"
TABLA = "fda_rems"
MINIMO_VIGENTES = 40           # hoy son 71; menos que esto indica un cambio de formato

REQUISITOS = {"Prescriber_Certification_Flag": "CERT_PRESCRIPTOR", "Prescriber_Training_Flag": "CAPACITACION",
              "Dispenser_Certification_Flag": "CERT_DISPENSADOR", "Patient_Enrollment_Flag": "INSCRIPCION_PACIENTE"}


def pedir(evento: str = "") -> str:
    error = ""
    for intento in range(4):
        try:
            r = base.http.get(URL + (f"?event={evento}" if evento else ""), timeout=90)
            if r.status_code == 200:
                r.encoding = "utf-8"
                return r.text
            error = f"HTTP {r.status_code}"
        except requests.RequestException as e:
            error = str(e)
        time.sleep(5 * 2 ** intento)
    raise RuntimeError(f"La FDA no respondió ({evento or 'listado'}): {error}")


def https(u: str) -> str:
    return re.sub(r"^http://", "https://", (u or "").strip())


def unicos(xs) -> list:
    return list(dict.fromkeys(x for x in xs if x))


def leer_listado(html: str) -> list[dict]:
    tabla = BeautifulSoup(html, "html.parser").select_one("table#example")
    if tabla is None:
        raise RuntimeError("La página REMS no trae la tabla (¿bloqueo o cambio de formato?)")
    cab = [limpio(th.get_text(" ")) for th in tabla.select("tr th")]
    if not ("REMS Approved" in cab[2] and "Last Updated" in cab[3] and "MG" in cab[4] and "CP" in cab[5]
            and "ETASU" in cab[6] and "IS" in cab[7]):
        raise RuntimeError(f"Cambiaron las columnas del listado REMS: {cab}")
    filas = []
    for tr in tabla.find_all("tr"):
        td = tr.find_all("td")
        a = tr.find("a", href=re.compile(r"REMS=\d+"))
        if len(td) < 8 or not a:
            continue
        evento = re.search(r"event=(\w+)\.page&REMS=(\d+)", a["href"])
        gris = limpio(td[0].find("span").get_text(" ")) if td[0].find("span") else ""
        filas.append({
            "rems_id": int(evento[2]),
            "nombre": limpio(a.get_text(" ")),
            "estado": "vigente",
            "sistema_compartido": "shared system" in gris.lower() or evento[1] == "RemsDetails",
            "principio_activo": ", ".join(unicos(limpio(x) for x in td[1].get_text().split(","))) or None,
            "solicitudes": unicos(re.sub(r"\s*#\s*", " ", x) for x in re.findall(r"(?:NDA|BLA|ANDA)\s*#\s*\d+", gris)),
            "fecha_aprobacion": iso(td[2].get_text()),
            "fecha_actualizacion": iso(td[3].get_text()),
            "fecha_liberacion": None,
            "elementos": [c for c, x in zip(("MG", "CP", "ETASU", "IS"), td[4:8]) if x.get_text(strip=True)],
            "url_detalle": f"{URL}?event={evento[1]}.page&REMS={evento[2]}",
        })
    return filas


def leer_detalle(html: str) -> dict:
    s = BeautifulSoup(html, "html.parser")
    # Las pestañas cambian de número según el tipo de REMS: se ubican por su título
    tabs = {limpio(a.get_text()): s.find(id=a["href"][1:]) for a in s.find_all("a", href=re.compile(r"^#tabs-\d+$"))}
    if not tabs.get("Update history") or not tabs.get("Goals"):
        raise RuntimeError(f"Detalle REMS sin las pestañas esperadas: {list(tabs)}")

    historial = []
    for tr in tabs["Update history"].select("tbody tr"):
        td = tr.find_all("td", recursive=False)
        if len(td) == 2 and iso(td[0].get_text()):
            historial.append({"fecha": iso(td[0].get_text()), "html": html_limpio(td[1].decode_contents())})
    historial.sort(key=lambda x: x["fecha"], reverse=True)

    meta = tabs["Goals"]
    for h in meta.find_all("h3"):
        h.decompose()

    obligaciones, web = [], None
    if resumen := tabs.get("Summary"):
        if a := resumen.find("a", string=re.compile("REMS Website", re.I)):
            web = a["href"].strip()
        if ac := resumen.find(id="accordion"):
            for h3 in ac.find_all("h3"):
                cuerpo = h3.find_next_sibling("div")
                if cuerpo:
                    obligaciones.append({"titulo": limpio(h3.get_text(" ")), "html": html_limpio(cuerpo.decode_contents())})

    materiales = {}
    if tabs.get("REMS Materials"):
        for a in tabs["REMS Materials"].find_all("a", href=re.compile(r"\.pdf", re.I)):
            nombre = limpio(a.get_text(" "))
            if nombre and nombre.upper() != "PDF":
                materiales.setdefault(https(a["href"]), nombre)

    productos = []
    if tabs.get("Products"):
        for tr in tabs["Products"].select("tbody tr"):
            td = [limpio(x.get_text(" ")) for x in tr.find_all("td")]
            if len(td) >= 4:
                productos.append({"nombre": limpio(re.sub(r"\(\s*Info at Drugs@FDA\s*\)", "", td[0])),
                                  "solicitud": td[1], "titular": td[2], "fecha": iso(td[3])})
    return {"historial": historial, "objetivo": html_limpio(meta.decode_contents()) or None,
            "obligaciones": obligaciones, "url_web": web, "productos": productos,
            "materiales": [{"nombre": n, "url": u} for u, n in materiales.items()]}


def leer_csv(evento: str, columnas: set) -> list[dict]:
    filas = list(csv.DictReader(io.StringIO(pedir(evento).lstrip("\ufeff \r\n\t"))))
    filas = [f for f in filas if (f.get("REMSID") or "").strip().isdigit()]
    if not filas or not columnas <= set(filas[0]):
        raise RuntimeError(f"CSV {evento} vacío o con otras columnas")
    return filas


def liberados(vigentes: set[int], versiones: list[dict]) -> list[dict]:
    """REMS que ya no están en vigor (CSV "Released REMS": la columna de solicitudes viene sin comillas)."""
    ultima = {}
    for v in versiones:                                    # sustancia/elementos de la última versión con contenido
        f = iso(v["Version_Date"]) or ""
        if v["Released_Flag"] != "1" and f >= ultima.get(int(v["REMSID"]), ("",))[0]:
            ultima[int(v["REMSID"])] = (f, v)
    sustancias = {}
    for p in leer_csv("csvRemsProduct.page", {"REMSID", "Established_Name", "Application_Type", "Application_Number"}):
        sustancias.setdefault(int(p["REMSID"]), []).append(p)
    out = []
    for m in re.finditer(r'^\s*(\d+),"([^"]*)",([^"]*),"(Yes|No)","([^"]*)","([^"]*)"', pedir("csvReleasedReportRems.page"), re.M):
        idd = int(m[1])
        if idd in vigentes:
            continue
        v = ultima.get(idd, ("", {}))[1]
        prods = sustancias.get(idd, [])
        out.append({
            "rems_id": idd, "nombre": limpio(m[2]), "estado": "liberado", "sistema_compartido": m[4] == "Yes",
            "principio_activo": ", ".join(unicos(limpio(p["Established_Name"]).lower() for p in prods)) or None,
            "solicitudes": unicos(f"{p['Application_Type']} {p['Application_Number'].strip('`')}" for p in prods)
                           or unicos(x.strip() for x in m[3].split(";")),
            "fecha_aprobacion": iso(m[5]), "fecha_actualizacion": iso(m[6]), "fecha_liberacion": iso(m[6]),
            "elementos": [c for c, k in (("MG", "Medication_Guide_Flag"), ("CP", "Communication_Plan_Flag"),
                                         ("ETASU", "Elements_to_Assure_Safe_Use_Flag"), ("IS", "Implementation_System_Flag"))
                          if v.get(k) == "1"],
            "requisitos": [c for k, c in REQUISITOS.items() if v.get(k) == "1"],
            "url_detalle": f"{URL}?event=RemsData.page",
            "objetivo": html_limpio(v.get("REMS_Goals") or "") or None,
            "historial": [], "obligaciones": [], "url_web": None, "productos": [], "materiales": [],
        })
    if len(out) < 50:
        raise RuntimeError(f"Solo {len(out)} REMS liberados: ¿cambió el formato del CSV?")
    return list({f["rems_id"]: f for f in out}.values())


def guardar(filas: list[dict]) -> None:
    url = f"{base.SUPABASE_URL}/rest/v1/{TABLA}"
    for i in range(0, len(filas), 50):
        r = requests.post(f"{url}?on_conflict=rems_id", json=filas[i:i + 50], timeout=120,
                          headers=cabeceras(Prefer="resolution=merge-duplicates,return=minimal"))
        if r.status_code >= 300:
            sys.exit(f"✗ Supabase, lote {i // 50 + 1}: {r.status_code} {r.text[:400]}")
    # Vigentes que salieron del listado y aún no figuran en el CSV de liberados
    ids = ",".join(str(f["rems_id"]) for f in filas)
    r = requests.patch(f"{url}?estado=eq.vigente&rems_id=not.in.({ids})", json={"estado": "liberado"}, timeout=60,
                       headers=cabeceras(Prefer="return=representation"))
    r.raise_for_status()
    for x in r.json():
        print(f"::warning::{x['nombre']} salió del listado de REMS vigentes (sin fecha de liberación publicada)")


def main() -> None:
    ap = argparse.ArgumentParser(description="FDA REMS → Supabase fda_rems")
    ap.add_argument("--pausa", type=float, default=0.7)
    ap.add_argument("--salida", help="guarda además las filas en un JSON")
    ap.add_argument("--dry-run", action="store_true", help="no escribe en Supabase")
    a = ap.parse_args()
    if not a.dry_run and not (base.SUPABASE_URL and base.SUPABASE_KEY):
        sys.exit("Faltan SUPABASE_URL / SUPABASE_SERVICE_ROLE_KEY")

    filas = leer_listado(pedir())
    if len(filas) < MINIMO_VIGENTES:
        sys.exit(f"✗ El listado trae solo {len(filas)} REMS: revisar el sitio de la FDA")
    print(f"→ FDA REMS: {len(filas)} vigentes, {sum('ETASU' in f['elementos'] for f in filas)} con ETASU")

    versiones = leer_csv("csvModification.page", {"Version_Date", "Released_Flag", "REMS_Goals", *REQUISITOS})
    actual = {}
    for v in versiones:
        if v["Current_Approved_Flag"] == "1":
            actual[int(v["REMSID"])] = v
    for f in filas:
        f["requisitos"] = [c for k, c in REQUISITOS.items() if actual.get(f["rems_id"], {}).get(k) == "1"]
        # Un fallo aquí detiene la corrida: es preferible a guardar un REMS vigente sin su historial
        f.update(leer_detalle(pedir(f["url_detalle"].split("event=")[1])))
        for p in f["productos"]:
            if p["solicitud"] not in f["solicitudes"]:
                f["solicitudes"].append(p["solicitud"])
        time.sleep(a.pausa)

    lib = liberados({f["rems_id"] for f in filas}, versiones)
    print(f"  {len(lib)} liberados (ya no están en vigor)")
    filas += lib
    if a.salida:
        with open(a.salida, "w", encoding="utf-8") as fh:
            json.dump(filas, fh, ensure_ascii=False)
    if not a.dry_run:
        guardar(filas)
        print(f"✓ {TABLA}: {len(filas)} filas upsert")


if __name__ == "__main__":
    main()
