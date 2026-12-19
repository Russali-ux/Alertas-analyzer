"""Carga a pavs_alertas las alertas sanitarias de ANVISA ya traducidas (datos/anvisa_alertas/*.json).

El portal consultas.anvisa.gov.br exige navegador, por eso el contenido se lee a mano
y se versiona aquí. Repetir la carga no duplica: upsert_pavs_alertas concilia por clave.
"""
import glob
import json

from anvisa_irregulares_sync import Supabase

filas = [f for ruta in sorted(glob.glob("datos/anvisa_alertas/*.json")) for f in json.load(open(ruta, encoding="utf-8"))]
enlaces = [f["enlace"] for f in filas]
assert len(enlaces) == len(set(enlaces)), "enlaces repetidos"
ins, act = Supabase().insertar(filas, "ANVISA - carga 2026")
print(f"{len(filas)} alertas: insertadas={ins}, actualizadas={act}")
