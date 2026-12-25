#!/usr/bin/env python3
"""
Sube a Supabase las listas oficiales de la EMA de términos médicos (MedDRA PT) que muestra
la pestaña "Términos médicos" de ema_prac/index.html.

  IME  Important Medical Event terms list  (EMA/211097/2026, dos versiones al año)
  DME  Designated Medical Event list       (EMA/326038/2020)

Tablas: ema_terminos_medicos y ema_terminos_medicos_version (solo lectura para usuarios con
sesión). MedDRA es una terminología con licencia y este repo es público: NO guardar aquí los
Excel ni un JSON con los términos.

Uso (requiere requests, openpyxl y SUPABASE_URL / SUPABASE_SERVICE_ROLE_KEY en el entorno):
  python ema_prac/terminos_medicos.py              # descarga de la EMA y sube a Supabase
  python ema_prac/terminos_medicos.py --prueba     # solo descarga y valida
  python ema_prac/terminos_medicos.py --ime ime.xlsx --dme dme.xlsx   # archivos locales
"""
from __future__ import annotations

import argparse
import io
import json
import os
import re
import time
import warnings
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

import openpyxl

BASE = "https://www.ema.europa.eu"
PAGINA_IME = (f"{BASE}/en/human-regulatory-overview/research-development/"
              "pharmacovigilance-research-development/eudravigilance/eudravigilance-system-overview")
URL_IME = f"{BASE}/en/documents/other/meddra-important-medical-event-terms-list-ime-version-291_en.xlsx"
URL_DME = f"{BASE}/en/documents/other/designated-medical-event-dme-list_en.xlsx"
LOTE = 500

SOC_ES = {
    "Blood and lymphatic system disorders": "Trastornos de la sangre y del sistema linfático",
    "Cardiac disorders": "Trastornos cardiacos",
    "Congenital, familial and genetic disorders": "Trastornos congénitos, familiares y genéticos",
    "Ear and labyrinth disorders": "Trastornos del oído y del laberinto",
    "Endocrine disorders": "Trastornos endocrinos",
    "Eye disorders": "Trastornos oculares",
    "Gastrointestinal disorders": "Trastornos gastrointestinales",
    "General disorders and administration site conditions": "Trastornos generales y alteraciones en el lugar de administración",
    "Hepatobiliary disorders": "Trastornos hepatobiliares",
    "Immune system disorders": "Trastornos del sistema inmunológico",
    "Infections and infestations": "Infecciones e infestaciones",
    "Injury, poisoning and procedural complications": "Lesiones traumáticas, intoxicaciones y complicaciones de procedimientos",
    "Investigations": "Exploraciones complementarias",
    "Metabolism and nutrition disorders": "Trastornos del metabolismo y de la nutrición",
    "Musculoskeletal and connective tissue disorders": "Trastornos musculoesqueléticos y del tejido conjuntivo",
    "Neoplasms benign, malignant and unspecified (incl cysts and polyps)": "Neoplasias benignas, malignas y no especificadas (incl. quistes y pólipos)",
    "Nervous system disorders": "Trastornos del sistema nervioso",
    "Pregnancy, puerperium and perinatal conditions": "Embarazo, puerperio y enfermedades perinatales",
    "Product issues": "Problemas relativos a productos",
    "Psychiatric disorders": "Trastornos psiquiátricos",
    "Renal and urinary disorders": "Trastornos renales y urinarios",
    "Reproductive system and breast disorders": "Trastornos del aparato reproductor y de la mama",
    "Respiratory, thoracic and mediastinal disorders": "Trastornos respiratorios, torácicos y mediastínicos",
    "Skin and subcutaneous tissue disorders": "Trastornos de la piel y del tejido subcutáneo",
    "Social circumstances": "Circunstancias sociales",
    "Vascular disorders": "Trastornos vasculares",
}

# Traducción ORIENTATIVA de los 62 DME (no es la versión oficial de MedDRA en español)
DME_ES = {
    "Acute hepatic failure": "Insuficiencia hepática aguda",
    "Acute kidney injury": "Lesión renal aguda",
    "Agranulocytosis": "Agranulocitosis",
    "Anaphylactic reaction": "Reacción anafiláctica (anafilaxia)",
    "Anaphylactic shock": "Shock anafiláctico",
    "Anaphylactoid reaction": "Reacción anafilactoide",
    "Anaphylactoid shock": "Shock anafilactoide",
    "Angioedema": "Angioedema",
    "Aplasia pure red cell": "Aplasia pura de células rojas",
    "Aplastic anaemia": "Anemia aplásica",
    "Autoimmune haemolytic anaemia": "Anemia hemolítica autoinmune",
    "Autoimmune hepatitis": "Hepatitis autoinmune",
    "Autoimmune pancreatitis": "Pancreatitis autoinmune",
    "Azotaemia": "Azoemia",
    "Blindness": "Ceguera",
    "Bone marrow failure": "Insuficiencia de la médula ósea",
    "Deafness": "Sordera",
    "Deafness neurosensory": "Sordera neurosensorial",
    "Deafness permanent": "Sordera permanente",
    "Deafness transitory": "Sordera transitoria",
    "Dermatitis exfoliative": "Dermatitis exfoliativa",
    "Dermatitis exfoliative generalised": "Dermatitis exfoliativa generalizada",
    "Drug reaction with eosinophilia and systemic symptoms": "Reacción a fármaco con eosinofilia y síntomas sistémicos (DRESS)",
    "Drug-induced liver injury": "Lesión hepática inducida por fármacos (DILI)",
    "Erythema multiforme": "Eritema multiforme",
    "Febrile neutropenia": "Neutropenia febril",
    "Granulocytopenia": "Granulocitopenia",
    "Haemolysis": "Hemólisis",
    "Haemolytic anaemia": "Anemia hemolítica",
    "Hepatic failure": "Insuficiencia hepática (falla hepática)",
    "Hepatic infarction": "Infarto hepático",
    "Hepatic necrosis": "Necrosis hepática",
    "Hepatitis fulminant": "Hepatitis fulminante",
    "Immune thrombocytopenia": "Trombocitopenia inmune",
    "Intestinal perforation": "Perforación intestinal",
    "Ischaemic pancreatitis": "Pancreatitis isquémica",
    "Neutropenic colitis": "Colitis neutropénica",
    "Neutropenic infection": "Infección neutropénica",
    "Neutropenic sepsis": "Sepsis neutropénica",
    "Oedematous pancreatitis": "Pancreatitis edematosa",
    "Optic ischaemic neuropathy": "Neuropatía óptica isquémica",
    "Pancreatitis": "Pancreatitis",
    "Pancreatitis acute": "Pancreatitis aguda",
    "Pancytopenia": "Pancitopenia",
    "Product contamination microbial": "Contaminación microbiana del producto",
    "Progressive multifocal leukoencephalopathy": "Leucoencefalopatía multifocal progresiva",
    "Pulmonary arterial hypertension": "Hipertensión arterial pulmonar",
    "Pulmonary fibrosis": "Fibrosis pulmonar",
    "Pulmonary hypertension": "Hipertensión pulmonar",
    "Renal failure": "Insuficiencia renal",
    "Reye's syndrome": "Síndrome de Reye",
    "Rhabdomyolysis": "Rabdomiólisis",
    "Stevens-Johnson syndrome": "Síndrome de Stevens-Johnson",
    "Sudden cardiac death": "Muerte súbita cardiaca",
    "Sudden hearing loss": "Pérdida súbita de audición",
    "Sudden visual loss": "Pérdida súbita de visión",
    "Thrombotic thrombocytopenic purpura": "Púrpura trombocitopénica trombótica",
    "Torsade de pointes": "Torsade de pointes",
    "Toxic epidermal necrolysis": "Necrólisis epidérmica tóxica",
    "Toxic optic neuropathy": "Neuropatía óptica tóxica",
    "Transmission of an infectious agent via product": "Transmisión de un agente infeccioso a través del producto",
    "Ventricular fibrillation": "Fibrilación ventricular",
}


def txt(v) -> str:
    return re.sub(r"\s+", " ", str(v)).strip() if v is not None else ""


def descargar(url: str) -> bytes:
    """La EMA responde 429 si se le pide seguido: se espera y se reintenta."""
    import requests

    for intento in range(5):
        r = requests.get(url, timeout=120)
        if r.status_code != 429:
            r.raise_for_status()
            return r.content
        print(f"  EMA respondió 429; nuevo intento en {60 * (intento + 1)} s")
        time.sleep(60 * (intento + 1))
    raise SystemExit("✗ La EMA sigue limitando las descargas (429). Vuelve a intentarlo más tarde.")


def url_ime_vigente() -> str:
    """La URL lleva la versión (…-version-291_en.xlsx); se toma la enlazada en la página."""
    html = descargar(PAGINA_IME).decode("utf-8", "replace")
    m = re.search(r'href="([^"]*important-medical-event-terms-list[^"]*\.xlsx)"', html)
    if not m:
        print("  Aviso: no se encontró el enlace IME en la página; se usa la última URL conocida")
        return URL_IME
    return m.group(1) if m.group(1).startswith("http") else BASE + m.group(1)


def cabecera(ws, hasta: int) -> dict:
    fecha = ref = titulo = None
    for (v,) in ws.iter_rows(min_row=1, max_row=hasta, max_col=1, values_only=True):
        if isinstance(v, datetime):
            fecha = v.date().isoformat()
        elif re.match(r"EMA/\d+/\d+", txt(v)):
            ref = txt(v)
        elif re.search(r"\blist\b", txt(v), re.I) and not titulo:
            titulo = txt(v)
    return {"fecha": fecha, "referencia": ref, "titulo": titulo}


def leer_ime(datos: bytes) -> tuple[dict, list[dict], list[dict]]:
    wb = openpyxl.load_workbook(io.BytesIO(datos))
    ws = wb.worksheets[0]
    filas = list(ws.iter_rows(values_only=True))
    h = next(i for i, f in enumerate(filas) if txt(f[0]) == "MedDRA Code")
    meta = cabecera(ws, h)
    meta["meddra"] = re.search(r"version ([\d.]+)", meta["titulo"]).group(1)
    terminos = [{
        "codigo": txt(f[0]), "pt": txt(f[1]), "soc": txt(f[2]), "comentario": txt(f[3]),
        "nuevo": bool(txt(f[4])), "cambio_soc": bool(txt(f[5])),
    } for f in filas[h + 1:] if txt(f[0])]
    eliminados = []
    if len(wb.worksheets) > 1:
        eliminados = [{"codigo": txt(f[0]), "pt": txt(f[1]), "soc": txt(f[2]), "comentario": txt(f[3])}
                      for f in wb.worksheets[1].iter_rows(min_row=2, values_only=True) if txt(f[0])]
    return meta, terminos, eliminados


def leer_dme(datos: bytes) -> tuple[dict, list[str]]:
    ws = openpyxl.load_workbook(io.BytesIO(datos)).worksheets[0]
    col = [f[0] for f in ws.iter_rows(max_col=1, values_only=True)]
    h = next(i for i, v in enumerate(col) if txt(v) == "PTs")
    return cabecera(ws, h), [txt(v) for v in col[h + 1:] if txt(v)]


def subir(filas: list[dict], fila_version: dict) -> None:
    import requests

    url = os.environ.get("SUPABASE_URL", "").rstrip("/")
    clave = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "")
    if not url or not clave:
        raise SystemExit("✗ Falta SUPABASE_URL o SUPABASE_SERVICE_ROLE_KEY en el entorno.")
    h = {"apikey": clave, "Authorization": f"Bearer {clave}", "Content-Type": "application/json"}
    fusionar = {**h, "Prefer": "resolution=merge-duplicates,return=minimal"}

    def pedir(metodo: str, ruta: str, cabeceras: dict, datos=None) -> None:
        r = requests.request(metodo, f"{url}/rest/v1/{ruta}", headers=cabeceras,
                             data=json.dumps(datos) if datos is not None else None, timeout=120)
        if r.status_code >= 300:
            raise SystemExit(f"✗ {metodo} {ruta}: {r.status_code} {r.text[:300]}")

    for i in range(0, len(filas), LOTE):
        pedir("POST", "ema_terminos_medicos?on_conflict=codigo", fusionar, filas[i:i + LOTE])
        print(f"  ema_terminos_medicos: {min(i + LOTE, len(filas))}/{len(filas)}")
    # Lo que no venía en la lista vigente (términos eliminados por la EMA) sale de la tabla.
    # Se hace al final: si algo falla antes, no se pierde ninguna fila.
    pedir("DELETE", f"ema_terminos_medicos?actualizado_en=lt.{quote(fila_version['actualizado_en'])}", h)
    pedir("POST", "ema_terminos_medicos_version?on_conflict=id", fusionar, fila_version)
    print(f"✓ Supabase actualizado (MedDRA {fila_version['version_meddra']})")


def main() -> None:
    warnings.simplefilter("ignore")
    ap = argparse.ArgumentParser(description="Listas IME y DME de la EMA → Supabase")
    ap.add_argument("--ime", type=Path)
    ap.add_argument("--dme", type=Path)
    ap.add_argument("--prueba", action="store_true", help="no sube nada a Supabase")
    a = ap.parse_args()

    url_ime = URL_IME if a.ime else url_ime_vigente()
    m_ime, terminos, eliminados = leer_ime(a.ime.read_bytes() if a.ime else descargar(url_ime))
    m_dme, dme = leer_dme(a.dme.read_bytes() if a.dme else descargar(URL_DME))
    if len(terminos) < 5000 or len(dme) < 40:
        raise SystemExit(f"✗ Solo {len(terminos)} IME y {len(dme)} DME: revisar el formato de los Excel")

    por_pt = {t["pt"].lower(): t for t in terminos}
    fuera = [d for d in dme if d.lower() not in por_pt]   # DME que ya no existan como PT en la IME
    for d in dme:
        if d.lower() in por_pt:
            por_pt[d.lower()].update(dme=True, es=DME_ES.get(d, ""))

    sin_es = sorted({t["soc"] for t in terminos} - SOC_ES.keys())
    if sin_es:
        print("  Aviso: SOC sin traducción:", sin_es)
    version = m_ime["meddra"]
    ahora = datetime.now(timezone.utc).isoformat(timespec="seconds")
    filas = [{
        "codigo": t["codigo"], "pt": t["pt"], "soc": t["soc"], "soc_es": SOC_ES.get(t["soc"], t["soc"]),
        "dme": t.get("dme", False), "nuevo": t["nuevo"], "cambio_soc": t["cambio_soc"],
        "comentario_ema": t["comentario"] or None, "es_orientativo": t.get("es") or None,
        "version_meddra": version, "actualizado_en": ahora,
    } for t in terminos]
    fila_version = {
        "id": 1, "version_meddra": version, "total": len(filas),
        "ime": {**m_ime, "url": url_ime}, "dme": {**m_dme, "url": URL_DME, "fuera_de_ime": fuera},
        "eliminados": eliminados, "actualizado_en": ahora,
    }
    print(f"✓ MedDRA {version}: {len(filas)} IME, {len(dme)} DME ({len(fuera)} fuera de la IME), "
          f"{sum(t['nuevo'] for t in terminos)} añadidos, {len(eliminados)} eliminados")
    if a.prueba:
        print("  Modo prueba: no se subió nada")
        return
    subir(filas, fila_version)


if __name__ == "__main__":
    main()
