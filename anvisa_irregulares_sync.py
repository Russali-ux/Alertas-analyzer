#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
anvisa_irregulares_sync.py
==========================
ANVISA (Brasil) · Produtos Irregulares → tabla public.pavs_alertas (Monitor PAVS).

Fuente: datos abiertos de ANVISA (CSV público, se regenera a diario, ~100 MB):
  https://dados.anvisa.gov.br/dados/CONSULTAS/EMPRESA_FISCALIZACAO_PRODUTO/
  TA_CONSULTA_PRODUTOS_IRREGULARES_RESULTADO.CSV

El CSV trae una línea por combinación producto × acción × actividad. Aquí se agrupa
en UNA alerta por dossier y fecha de publicación de la medida.

- Incluye medicamentos, insumos farmacéuticos, dispositivos médicos, IVD y cosméticos.
  Excluye alimentos y saneantes (productos de limpieza).
- Solo inserta medidas cuyo (enlace, fecha) no exista ya en pavs_alertas; nunca
  modifica ni borra filas existentes. Se puede correr las veces que haga falta.
- Inserta con la función upsert_pavs_alertas (la misma de la tarea PAVS).

Uso:
  python anvisa_irregulares_sync.py                     # últimos 90 días → Supabase
  python anvisa_irregulares_sync.py --desde 2026-01-01  # carga histórica
  python anvisa_irregulares_sync.py --json salida.json  # solo genera el JSON, no sube

Variables de entorno (no hacen falta con --json):
  SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY
"""

import argparse
import csv
import datetime as dt
import io
import json
import os
import re
import sys
import time
from pathlib import Path

import requests

CSV_URL = ("https://dados.anvisa.gov.br/dados/CONSULTAS/EMPRESA_FISCALIZACAO_PRODUTO/"
           "TA_CONSULTA_PRODUTOS_IRREGULARES_RESULTADO.CSV")
ENLACE = "https://consultas.anvisa.gov.br/#/dossie/{}/"
COLUMNAS = {"CO_SEQ_DOSSIE_INVESTIG_MED", "NU_PROCESSO", "NO_RAZAO_SOCIAL", "DS_TIPO_PRODUTO",
            "NO_EMPRESA_INVESTIGADA", "CO_ASSUNTO", "DT_PUBLICACAO", "ACAO_ATIVIDADE", "PRODUTO"}
LIMA = dt.timezone(dt.timedelta(hours=-5))
LOTE = 100

TIPO_PRODUCTO = {
    "Medicamento": "Farmaco",
    "Insumo Farmacêutico": "Farmaco",
    "Dispositivos Médicos": "Dispositivo Medico",
    "Dispositivos Médicos para Diagnóstico in Vitro": "Dispositivo Medico de diagnostico in vitro",
    "Cosmético": "Cosmetico",
}
EXCLUIDOS = {"Alimento", "Saneantes"}

F, C = "Falsificacion", "Calidad"
SIN_REG = "Producto sin registro de una empresa sin autorización de funcionamiento"
SIN_REG_AFE = "Producto sin registro o indebidamente regularizado"
BPF = "Incumplimiento de las buenas prácticas de fabricación"
# Código de "Assunto" del dossier → (Tipo de Alerta, motivo en español)
ASUNTO = {
    "70247": (C, "Investigación sanitaria"),
    "70282": (C, "Desvío de calidad detectado a partir de una denuncia"),
    "70284": (F, SIN_REG),
    "70285": (F, "Falsificación"),
    "70287": (C, "Retiro voluntario de la empresa"),
    "70288": (F, "Publicidad irregular"),
    "70289": (C, BPF),
    "70303": (F, SIN_REG),
    "70304": (F, "Falsificación"),
    "70306": (C, "Retiro voluntario de la empresa"),
    "70445": (C, "Desvío de calidad"),
    "70446": (C, "Resultado no conforme en análisis de laboratorio"),
    "70447": (F, SIN_REG),
    "70448": (F, SIN_REG_AFE),
    "70449": (F, "Falsificación"),
    "70450": (C, "Otras prácticas irregulares"),
    "70453": (C, BPF),
    "70456": (C, "Resultado no conforme en análisis de laboratorio"),
    "70457": (F, SIN_REG),
    "70458": (F, SIN_REG_AFE),
    "70459": (F, "Falsificación"),
    "70460": (C, "Otras prácticas irregulares"),
    "70461": (C, "Retiro voluntario de la empresa"),
    "70463": (C, BPF),
    "70466": (F, SIN_REG),
    "70569": (C, "Irregularidades en insumos o medicamentos biológicos no sujetos a registro"),
    "70819": (F, SIN_REG + ", ofrecido por internet"),
    "70897": (C, "Irregularidades en farmacias de preparados magistrales"),
    "70898": (C, "Irregularidades en farmacias de preparados magistrales"),
    "70930": (F, "Irregularidades en productos de cannabis"),
}

ACCIONES = {
    "Apreensão": "incautación", "Inutilização": "destrucción", "Interdição cautelar": "inmovilización cautelar",
    "Proibição": "prohibición", "Recolhimento": "retiro del mercado", "Suspensão": "suspensión",
}
ORDEN = ["Recolhimento", "Apreensão", "Interdição cautelar", "Inutilização", "Suspensão", "Proibição"]
ACTIVIDADES = {
    "Armazenamento": "almacenamiento", "Comercialização": "comercialización", "Distribuição": "distribución",
    "Exportação": "exportación", "Fabricação": "fabricación", "Importação": "importación",
    "Manipulação": "preparación magistral", "Propaganda": "publicidad", "Transporte": "transporte", "Uso": "uso",
}


def limpio(s):
    return re.sub(r"\s+", " ", s or "").strip()


def fecha_iso(s):
    """'12/14/2026 00:00:00' (mes/día/año) → '2026-12-14'."""
    m = re.match(r"(\d{2})/(\d{2})/(\d{4})", s or "")
    return f"{m[3]}-{m[1]}-{m[2]}" if m else ""


def unir(partes):
    partes = list(partes)
    if len(partes) < 2:
        return "".join(partes)
    y = "e" if re.match(r"(?i)h?i(?!e)", partes[-1]) else "y"
    return f"{', '.join(partes[:-1])} {y} {partes[-1]}"


def descargar(destino, intentos=3):
    for n in range(1, intentos + 1):
        try:
            with requests.get(CSV_URL, stream=True, timeout=(30, 120),
                              headers={"User-Agent": "Mozilla/5.0 (ConkoSafe IA; monitor PAVS)"}) as r:
                r.raise_for_status()
                with open(destino, "wb") as f:
                    for bloque in r.iter_content(1 << 20):
                        f.write(bloque)
                esperado = int(r.headers.get("Content-Length") or 0)
            tam = os.path.getsize(destino)
            if esperado and tam < esperado and "Content-Encoding" not in r.headers:
                raise IOError(f"descarga incompleta ({tam} de {esperado} bytes)")
            print(f"CSV descargado: {tam / 1e6:.1f} MB")
            return
        except Exception as e:  # noqa: BLE001 — se reintenta cualquier fallo de red
            print(f"  intento {n}/{intentos}: {e}", file=sys.stderr)
            if n == intentos:
                raise
            time.sleep(20 * n)


def leer_medidas(ruta, desde, hasta):
    csv.field_size_limit(10 ** 9)
    medidas, desconocidos, total = {}, set(), 0
    with io.open(ruta, encoding="cp1252", errors="replace", newline="") as f:
        lector = csv.DictReader(f, delimiter=";")
        faltan = COLUMNAS - set(lector.fieldnames or [])
        if faltan:
            raise SystemExit(f"✗ ANVISA cambió el CSV; faltan columnas: {sorted(faltan)}")
        for x in lector:
            total += 1
            fecha = fecha_iso(x["DT_PUBLICACAO"])
            if not (desde <= fecha <= hasta):
                continue
            tipo = limpio(x["DS_TIPO_PRODUTO"])
            if tipo in EXCLUIDOS:
                continue
            if tipo not in TIPO_PRODUCTO:
                desconocidos.add(tipo)
            m = medidas.setdefault((x["CO_SEQ_DOSSIE_INVESTIG_MED"], fecha), {"x": x, "productos": []})
            p = limpio(x["PRODUTO"]).rstrip(" .")
            if p and p not in m["productos"]:
                m["productos"].append(p)
    if total == 0:
        raise SystemExit("✗ El CSV llegó vacío.")
    if desconocidos:
        print(f"⚠ Tipos de producto nuevos (se cargan como 'Otro'): {sorted(desconocidos)}")
    print(f"{total} líneas leídas → {len(medidas)} medidas entre {desde} y {hasta}")
    return medidas


def a_fila(fecha, m, hoy):
    x = m["x"]
    cod = limpio(x["CO_ASSUNTO"])
    texto = limpio(x["ACAO_ATIVIDADE"])
    acc = [a for a in ORDEN if a + ":" in texto]
    act = [es for pt, es in ACTIVIDADES.items() if re.search(rf"\b{pt}\b", texto)]
    voluntario = "Voluntário" in texto

    if cod in ASUNTO:
        tipo_alerta, motivo = ASUNTO[cod]
    else:
        print(f"⚠ Código de asunto nuevo {cod} (dossier {x['NU_PROCESSO']}): revisar clasificación")
        tipo_alerta = C if "Recolhimento" in acc else F
        motivo = "Medida de fiscalización sanitaria"

    empresa = limpio(x["NO_EMPRESA_INVESTIGADA"]) or limpio(x["NO_RAZAO_SOCIAL"])
    sin_empresa = (re.match(r"(?i)^(desconhecid|n[ãa]o identificad|cadastro 1 - ag|n\.?/?a\.?$)", empresa)
                   or not re.search(r"\w", empresa))
    if sin_empresa:
        empresa = "empresa no identificada"

    prods = sorted(m["productos"], key=str.lower)
    prods = ["Todos los productos" if re.fullmatch(r"(?i)todos(\(as\))?", p) else p for p in prods]
    n = len(prods)
    if not n:
        prods, n = ["Producto no especificado"], 1
    principal = prods[0][:110] + (f" y {n - 1} producto{'s' if n > 2 else ''} más" if n > 1 else "")

    ifa, usados = "", 0
    for p in prods:
        if usados and len(ifa) + len(p) > 450:
            break
        ifa += ("; " if ifa else "") + p[:200]
        usados += 1
    if usados < n:
        ifa += f"; y {n - usados} más"
    ifa += f" ({empresa})"

    medidas = unir(ACCIONES[a] for a in acc) or "medida cautelar"
    # La empresa del CSV puede ser el titular legítimo: se aclara que lo irregular es la copia
    causa = " por falsificación" if motivo == "Falsificación" else ""
    detalle = f"{motivo}. Medida: {medidas}" + (f" (alcance: {unir(act)})" if act else "")
    if voluntario and "voluntario" not in motivo:
        detalle += ". Retiro voluntario de la empresa"
    # La fecha va en el texto porque la clave antiduplicados (enlace + título + IFA + reacción)
    # no la incluye, y un mismo dossier puede repetir la misma medida en otra fecha.
    detalle += f". Publicada el {fecha[8:]}/{fecha[5:7]}/{fecha[:4]}"

    return {
        "anio": int(fecha[:4]), "mes": int(fecha[5:7]),
        "fecha_emision": fecha, "fecha_revision": hoy,
        "pais": "Brasil", "agencia": "ANVISA",
        "tipo_alerta": tipo_alerta,
        "titulo_alerta": f"ANVISA Productos Irregulares: {medidas}{causa} - {principal} ({empresa})",
        "tipo_producto": TIPO_PRODUCTO.get(limpio(x["DS_TIPO_PRODUTO"]), "Otro"),
        "ifa": ifa, "reaccion_adversa": detalle,
        "enlace": ENLACE.format(re.sub(r"\D", "", x["NU_PROCESSO"])),
    }


class Supabase:
    def __init__(self):
        self.url = os.environ.get("SUPABASE_URL", "").rstrip("/")
        key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "")
        if not self.url or not key:
            raise SystemExit("✗ Falta SUPABASE_URL o SUPABASE_SERVICE_ROLE_KEY en el entorno.")
        self.h = {"apikey": key, "Authorization": f"Bearer {key}", "Content-Type": "application/json"}

    def existentes(self):
        vistos, desde = set(), 0
        while True:
            r = requests.get(f"{self.url}/rest/v1/pavs_alertas", headers=self.h, timeout=60, params={
                "select": "enlace,fecha_emision", "agencia": "eq.ANVISA", "enlace": "like.*/dossie/*",
                "order": "id", "limit": 1000, "offset": desde})
            r.raise_for_status()
            lote = r.json()
            vistos.update((a["enlace"], a["fecha_emision"]) for a in lote)
            if len(lote) < 1000:
                return vistos
            desde += 1000

    def insertar(self, filas, fuente):
        ins = act = 0
        for i in range(0, len(filas), LOTE):
            r = requests.post(f"{self.url}/rest/v1/rpc/upsert_pavs_alertas", headers=self.h, timeout=120,
                              data=json.dumps({"p_rows": filas[i:i + LOTE], "p_fuente": fuente}))
            if r.status_code >= 300:
                raise SystemExit(f"✗ Supabase {r.status_code}: {r.text[:300]}")
            res = r.json()[0]
            ins, act = ins + res["insertadas"], act + res["actualizadas"]
        return ins, act


def main():
    hoy = dt.datetime.now(LIMA).date()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--desde", default="", help="AAAA-MM-DD (por defecto, hace 90 días)")
    ap.add_argument("--hasta", default="", help="AAAA-MM-DD (por defecto, hoy)")
    ap.add_argument("--csv", default="", help="usar un CSV ya descargado")
    ap.add_argument("--json", default="", help="escribir las filas en este archivo y no subir nada")
    a = ap.parse_args()
    desde = a.desde or (hoy - dt.timedelta(days=90)).isoformat()
    hasta = a.hasta or hoy.isoformat()
    for f in (desde, hasta):
        dt.date.fromisoformat(f)

    ruta = a.csv or "anvisa_irregulares.csv"
    if not a.csv:
        descargar(ruta)
    medidas = leer_medidas(ruta, desde, hasta)
    filas = [a_fila(k[1], m, hoy.isoformat()) for k, m in medidas.items()]
    filas.sort(key=lambda f: (f["fecha_emision"], f["enlace"]), reverse=True)

    if a.json:
        Path(a.json).write_text(json.dumps(filas, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"{len(filas)} filas escritas en {a.json} (no se subió nada)")
        return

    sb = Supabase()
    vistos = sb.existentes()
    nuevas = [f for f in filas if (f["enlace"], f["fecha_emision"]) not in vistos]
    print(f"{len(nuevas)} medidas nuevas ({len(filas) - len(nuevas)} ya estaban)")
    if nuevas:
        ins, act = sb.insertar(nuevas, f"ANVISA Produtos Irregulares - {hoy.isoformat()}")
        print(f"✓ pavs_alertas: insertadas = {ins}, actualizadas = {act}")
        for f in nuevas[:40]:
            print(f"  {f['fecha_emision']} {f['tipo_alerta']:<13} {f['titulo_alerta'][:130]}")


if __name__ == "__main__":
    main()
