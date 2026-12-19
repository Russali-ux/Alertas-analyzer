# Cambios FDA (SrLC)

Alimenta la pestaña **🇺🇸 Cambios FDA** del módulo Fichas Técnicas (`cima/fda_srlc.js`).

- **Fuente:** [FDA · Drug Safety-related Labeling Changes](https://www.accessdata.fda.gov/scripts/cder/safetylabelingchanges/index.cfm)
- **Recolector:** `fda_srlc_monitor.py` → tabla `public.fda_srlc_cambios` (`sql/fda_srlc_cambios.sql`)
- **Programación:** `.github/workflows/fda_srlc_monitor.yml`, lunes 05:20 Lima, últimos 120 días.
  Para recargar todo: *Run workflow* con `desde = 2026-01-01`.
- La FDA solo lista el último suplemento de cada medicamento; los anteriores de la ventana se toman del
  detalle y se guardan con `en_listado = false`.

# REMS

Alimenta la sección **REMS** de la misma pestaña (`cima/fda_rems.js`).

- **Fuente:** [FDA · Approved REMS](https://www.accessdata.fda.gov/scripts/cder/rems/index.cfm) y sus CSV (*Reports & Data Files*)
- **Recolector:** `fda_rems_monitor.py` → tabla `public.fda_rems` (`sql/fda_rems.sql`)
- **Programación:** `.github/workflows/fda_rems_monitor.yml`, lunes 05:50 Lima. Refresca todos los vigentes y los liberados.
