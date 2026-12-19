/**
 * Sección "REMS" de la pestaña "🇺🇸 Cambios FDA" (módulo Fichas Técnicas).
 *
 * Estrategias de evaluación y mitigación de riesgos (REMS) aprobadas por la FDA, recogidas cada
 * semana por fda_srlc/fda_rems_monitor.py → tabla Supabase public.fda_rems.
 *
 * Solo lectura. Usa los helpers de cima/index.html (sb, $, escH, cargando, cargarXLSX) y los de
 * fda_srlc.js (FdaSrlc.util). Los textos son los originales de la FDA, en inglés.
 */
(function (global) {
  'use strict';

  const { fd, html, texto, enlace, contar, orden, barras, columnas, mesTxt, hoyMenos, op, CSS } = FdaSrlc.util;
  const ELEM = { ETASU: 'ETASU · elementos de uso seguro', IS: 'Sistema de implementación', CP: 'Plan de comunicación', MG: 'Guía de medicación' };
  const ELEM_CORTO = { ...ELEM, ETASU: 'ETASU' };
  const REQ = { CERT_DISPENSADOR: 'Certificación del dispensador', CERT_PRESCRIPTOR: 'Certificación del prescriptor',
                CAPACITACION: 'Capacitación del prescriptor', INSCRIPCION_PACIENTE: 'Inscripción del paciente' };
  const FUENTE = 'https://www.accessdata.fda.gov/scripts/cder/rems/index.cfm';

  const st = { filas: [], cargado: false, mostrar: 100, abiertos: new Set(),
               f: { q: '', estado: 'vigente', dias: '', elem: '', req: '', mes: '', comp: false } };

  async function cargar(force) {
    const caja = $('fdaRemsCuerpo');
    if (st.cargado && !force) return;
    caja.innerHTML = cargando('Cargando REMS de la FDA…');
    try {
      const { data, error } = await sb.from('fda_rems').select('*').order('fecha_actualizacion', { ascending: false }).order('nombre').range(0, 999);
      if (error) throw new Error(error.message);
      st.filas = data.map(x => ({ ...x,
        meses: [...new Set(x.historial.map(h => h.fecha.slice(0, 7)).concat(x.fecha_liberacion ? x.fecha_liberacion.slice(0, 7) : []))],
        buscar: [x.nombre, x.principio_activo, x.solicitudes.join(' '), x.productos.map(p => p.titular).join(' '),
                 texto(x.objetivo), x.historial.map(h => texto(h.html)).join(' ')].join(' ').toLowerCase() }));
      st.cargado = true; st.abiertos.clear();
      pintar();
    } catch (e) {
      caja.innerHTML = `<div class="err" style="display:block">No se pudieron leer los REMS de la FDA: ${escH(e.message)}</div>`;
    }
  }

  // omitir: filtro que un gráfico no se aplica a sí mismo (para poder cambiar de barra)
  function filtradas(omitir) {
    const f = st.f, q = f.q.trim().toLowerCase(), lim = f.dias ? hoyMenos(+f.dias) : '';
    return st.filas.filter(x => (!f.estado || x.estado === f.estado) && (!q || x.buscar.includes(q)) &&
      (!lim || (x.fecha_actualizacion || '') >= lim) && (!f.comp || x.sistema_compartido) &&
      (omitir === 'elem' || !f.elem || x.elementos.includes(f.elem)) &&
      (omitir === 'req' || !f.req || x.requisitos.includes(f.req)) &&
      (omitir === 'mes' || !f.mes || x.meses.includes(f.mes)));
  }

  function pintar() {
    const f = st.f;
    $('fdaRemsCuerpo').innerHTML = `<style>${CSS}</style>
      <div class="controls" style="margin-bottom:12px">
        <div class="ctrl" style="flex:1;min-width:220px"><label for="frQ">Buscar (REMS / principio activo / Nº / riesgo)</label>
          <input type="search" id="frQ" placeholder="Ej: isotretinoin, bosentan, 022549, hepatotoxicity" value="${escH(f.q)}"></div>
        <div class="ctrl"><label for="frEstado">Estado</label><select id="frEstado">${op([['vigente', 'Vigentes'], ['liberado', 'Liberados (ya sin REMS)'], ['', 'Todos']], f.estado)}</select></div>
        <div class="ctrl"><label for="frDias">Actualizados en</label><select id="frDias">${op([['', 'Cualquier fecha'], ['30', 'Últimos 30 días'], ['90', 'Últimos 90 días'], ['365', 'Último año']], f.dias)}</select></div>
        <div class="ctrl"><label for="frElem">Elemento</label><select id="frElem">${op([['', 'Todos'], ...Object.entries(ELEM)], f.elem)}</select></div>
        <label class="ctrl" style="flex-direction:row;gap:6px;align-items:center" title="Un mismo REMS para varios titulares"><input type="checkbox" id="frComp"${f.comp ? ' checked' : ''}> Sistema compartido</label>
        <button class="btn ghost" id="frXls" type="button">⬇ Excel</button>
        <button class="btn ghost" id="frRecargar" type="button">↻ Actualizar</button>
      </div>
      <div class="meta" id="frMeta"></div>
      <div class="stats" id="frStats"></div>
      <div class="fda-dash" id="frDash"></div>
      <div class="fda-chips" id="frChips"></div>
      <div class="table-scroll"><table class="fda-t">
        <colgroup><col style="width:130px"><col style="width:210px"><col style="width:170px"><col style="width:190px"><col><col style="width:140px"></colgroup>
        <thead><tr><th>Actualización</th><th>REMS</th><th>Principio activo</th><th>Elementos y requisitos</th><th>Último cambio</th><th>Documentos</th></tr></thead>
        <tbody id="frBody"></tbody></table></div>
      <div id="frMas" style="text-align:center;margin:12px 0"></div>`;

    const on = (id, ev, fn) => $(id).addEventListener(ev, fn);
    const cambia = (k, v) => { st.f[k] = v; st.mostrar = 100; tabla(); };
    on('frQ', 'input', e => cambia('q', e.target.value));
    on('frEstado', 'change', e => cambia('estado', e.target.value));
    on('frDias', 'change', e => cambia('dias', e.target.value));
    on('frElem', 'change', e => cambia('elem', e.target.value));
    on('frComp', 'change', e => cambia('comp', e.target.checked));
    on('frXls', 'click', excel);
    on('frRecargar', 'click', () => cargar(true));
    const alternar = e => {
      const b = e.target.closest('button[data-k]');
      if (!b) return;
      cambia(b.dataset.k, st.f[b.dataset.k] === b.dataset.v ? '' : b.dataset.v);
      $('frElem').value = st.f.elem;
    };
    on('frDash', 'click', alternar);
    on('frChips', 'click', alternar);
    on('frBody', 'click', e => {
      const b = e.target.closest('button[data-det]');
      if (!b) return;
      const id = +b.dataset.det;
      if (!st.abiertos.delete(id)) st.abiertos.add(id);
      tabla();
    });
    const vig = st.filas.filter(x => x.estado === 'vigente');
    $('frMeta').innerHTML = st.filas.length
      ? `Fuente: <a href="${FUENTE}" target="_blank" rel="noopener">FDA · Approved Risk Evaluation and Mitigation Strategies (REMS)</a> · última actualización ${fd(vig.map(x => x.fecha_actualizacion || '').sort().pop())} · ${vig.length} vigentes y ${st.filas.length - vig.length} liberados · revisión semanal (lunes) · texto original en inglés`
      : 'Aún no hay REMS cargados: corre el workflow “FDA REMS”.';
    tabla();
  }

  function tabla() {
    const f = st.f, v = filtradas(), n = c => v.filter(c).length, anio = hoyMenos(365);
    $('frStats').innerHTML = `
      <div class="stat total"><div class="n">${v.length}</div><div class="l">${{ vigente: 'REMS vigentes', liberado: 'REMS liberados' }[f.estado] || 'REMS'}</div></div>
      <div class="stat ambos"><div class="n">${n(x => x.elementos.includes('ETASU'))}</div><div class="l">Con ETASU (uso restringido)</div></div>
      <div class="stat ft"><div class="n">${n(x => x.sistema_compartido)}</div><div class="l">Sistemas compartidos</div></div>
      <div class="stat prosp"><div class="n">${n(x => (x.fecha_actualizacion || '') >= anio)}</div><div class="l">${f.estado === 'liberado' ? 'Liberados' : 'Actualizados'} en el último año</div></div>`;

    const desde = hoyMenos(365).slice(0, 7);
    const orde = (m, claves) => claves.filter(k => m.has(k)).map(k => [k, m.get(k)]).sort(orden);
    $('frDash').innerHTML =
      columnas(f.estado === 'liberado' ? 'REMS liberados por mes' : 'REMS con cambios por mes', 'mes',
        contar(filtradas('mes'), x => x.meses.filter(m => m >= desde)), f.mes) +
      barras('Elementos del REMS', 'elem', orde(contar(filtradas('elem'), x => x.elementos), Object.keys(ELEM)), k => ELEM_CORTO[k], f.elem) +
      barras('Requisitos para usar el medicamento', 'req', orde(contar(filtradas('req'), x => x.requisitos), Object.keys(REQ)), k => REQ[k], f.req);
    $('frChips').innerHTML = [['mes', f.mes && mesTxt(f.mes)], ['elem', ELEM_CORTO[f.elem]], ['req', REQ[f.req]]].filter(x => x[1])
      .map(([k, t]) => `<button type="button" data-k="${k}" data-v="${escH(f[k])}" title="Quitar filtro">${escH(t)} ✕</button>`).join('');

    $('frBody').innerHTML = v.slice(0, st.mostrar).map(x => {
      const ab = st.abiertos.has(x.rems_id), doc = x.materiales.find(m => /^REMS Document/i.test(m.nombre));
      return `<tr>
        <td><b>${fd(x.fecha_actualizacion)}</b><div class="cmono" title="Aprobación del REMS">Aprob. ${fd(x.fecha_aprobacion)}</div></td>
        <td style="overflow-wrap:anywhere"><b>${escH(x.nombre)}</b><div class="cmono">${escH(x.solicitudes.slice(0, 3).join(' · '))}${x.solicitudes.length > 3 ? ` y ${x.solicitudes.length - 3} más` : ''}</div>${
          x.sistema_compartido ? '<div class="cmono">Sistema compartido</div>' : ''}${x.estado === 'liberado' ? '<span class="fda-sec">Liberado</span>' : ''}</td>
        <td style="overflow-wrap:anywhere">${escH(x.principio_activo || '—')}</td>
        <td>${x.elementos.map(k => `<span class="fda-sec${k === 'ETASU' ? ' bw' : ''}" title="${escH(ELEM[k])}">${escH(ELEM_CORTO[k])}</span>`).join('') || '—'}
          ${x.requisitos.map(k => `<div class="cmono">✓ ${escH(REQ[k])}</div>`).join('')}</td>
        <td>${x.historial.length ? `<div class="fda-res">${html(x.historial[0].html)}</div>`
          : x.estado === 'liberado' ? `La FDA retiró la exigencia de REMS${x.fecha_liberacion ? ` el ${fd(x.fecha_liberacion)}` : ''}.` : '—'}
          <button type="button" class="glink" data-det="${x.rems_id}" aria-expanded="${ab}">${ab ? '▾ Ocultar detalle' : `▸ Ver objetivo${x.historial.length ? ', obligaciones e historial' : ''}`}</button></td>
        <td>${[doc && enlace(doc.url, 'Documento REMS'), enlace(x.url_detalle, x.estado === 'liberado' ? 'Datos FDA' : 'Detalle FDA'), enlace(x.url_web, 'Sitio del REMS')].filter(Boolean).join('<br>')}</td>
      </tr>${ab ? `<tr><td colspan="6"><div class="fda-det">${detalle(x)}</div></td></tr>` : ''}`;
    }).join('') || `<tr><td colspan="6" class="empty">Sin REMS con estos filtros.</td></tr>`;
    $('frMas').innerHTML = v.length > st.mostrar
      ? `<button class="btn ghost" type="button" id="frMasBtn">Mostrar más (${v.length - st.mostrar} restantes)</button>` : '';
    if (v.length > st.mostrar) $('frMasBtn').onclick = () => { st.mostrar += 200; tabla(); };
  }

  function detalle(x) {
    const plegable = (t, c) => `<details><summary>${t}</summary>${c}</details>`;
    return `<h4>Objetivo</h4>${html(x.objetivo) || 'La FDA no publica el objetivo de este REMS.'}
      ${x.historial.length ? `<h4>Historial de cambios</h4>${x.historial.map(h => `<h5>${fd(h.fecha)}</h5>${html(h.html)}`).join('')}` : ''}
      ${x.obligaciones.length ? `<h4>Obligaciones por participante</h4>${x.obligaciones.map(o => plegable(escH(o.titulo), html(o.html))).join('')}` : ''}
      ${x.productos.length ? `<h4>Productos incluidos</h4>${plegable(`${x.productos.length} productos`, `<table><tr><th>Producto</th><th>Solicitud</th><th>Titular</th><th>Incorporado</th></tr>${
        x.productos.map(p => `<tr><td>${escH(p.nombre)}</td><td>${escH(p.solicitud)}</td><td>${escH(p.titular)}</td><td>${fd(p.fecha)}</td></tr>`).join('')}</table>`)}` : ''}
      ${x.materiales.length ? `<h4>Materiales</h4><ul>${x.materiales.map(m => `<li>${enlace(m.url, escH(m.nombre))}</li>`).join('')}</ul>` : ''}`;
  }

  async function excel() {
    try { await cargarXLSX(); } catch (e) { alert(e.message); return; }
    const v = filtradas(), corta = s => s.slice(0, 32000);
    const hoja = (aoa, anchos) => {
      const ws = XLSX.utils.aoa_to_sheet(aoa);
      ws['!cols'] = anchos.map(wch => ({ wch }));
      ws['!autofilter'] = { ref: ws['!ref'] };
      return ws;
    };
    const wb = XLSX.utils.book_new();
    XLSX.utils.book_append_sheet(wb, hoja([['REMS', 'Estado', 'Principio activo', 'Solicitudes', 'Sistema compartido', 'Aprobación', 'Última actualización', 'Liberación',
      'Elementos', 'Requisitos', 'Objetivo', 'Último cambio', 'Enlace FDA', 'Sitio del REMS'],
      ...v.map(x => [x.nombre, x.estado, x.principio_activo || '', corta(x.solicitudes.join('; ')), x.sistema_compartido ? 'Sí' : 'No',
        x.fecha_aprobacion ? fd(x.fecha_aprobacion) : '', x.fecha_actualizacion ? fd(x.fecha_actualizacion) : '', x.fecha_liberacion ? fd(x.fecha_liberacion) : '',
        x.elementos.map(k => ELEM[k]).join('; '), x.requisitos.map(k => REQ[k]).join('; '), corta(texto(x.objetivo)),
        x.historial.length ? corta(texto(x.historial[0].html)) : '', x.url_detalle, x.url_web || ''])],
      [36, 10, 34, 30, 12, 12, 14, 12, 40, 50, 80, 80, 60, 36]), 'REMS');
    XLSX.utils.book_append_sheet(wb, hoja([['REMS', 'Principio activo', 'Fecha', 'Cambio'],
      ...v.flatMap(x => x.historial.map(h => [x.nombre, x.principio_activo || '', fd(h.fecha), corta(texto(h.html))]))], [36, 34, 12, 120]), 'Historial de cambios');
    XLSX.writeFile(wb, `fda_rems_${new Date().toISOString().slice(0, 10)}.xlsx`);
  }

  global.FdaRems = { cargar };
})(window);
