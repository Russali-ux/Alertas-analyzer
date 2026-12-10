/**
 * Pestaña "🇪🇺 Cambios EMA" del módulo CIMA.
 *
 * Cambios de Información de Producto (FT/SmPC + Anexo II + etiquetado + prospecto)
 * de los medicamentos de autorización centralizada, detectados por el repo
 * EMA-APi (scripts/ema_pi_monitor.py) a partir de los JSON data files de la web
 * de la EMA → tabla Supabase public.ema_pi_cambios. Equivalente EMA de la pestaña
 * "Cambios CIMA (monitor)".
 *
 * Solo lectura. Usa los helpers globales de cima/index.html: sb, $, escH, cargando.
 */
(function (global) {
  'use strict';

  const st = { filas: [], cargado: false, mostrar: 200,
               f: { q: '', dias: '30', tipo: '', tc: false, adicional: false } };

  // 'YYYY-MM-DD' -> 'DD/MM/YYYY' sin pasar por Date (evita el desfase UTC → Lima)
  const fd = s => (s ? s.slice(0, 10).split('-').reverse().join('/') : '—');
  const hoyMenos = n => { const d = new Date(); d.setDate(d.getDate() - n); return d.toISOString().slice(0, 10); };

  async function leerTodo() {
    const out = [];
    for (let desde = 0; ; desde += 1000) {               // PostgREST corta en 1000 filas por respuesta
      const { data, error } = await sb.from('ema_pi_cambios').select('*')   // '*': tolera que falte pi_cambios_actualizado_en
        .order('pi_actualizado_en', { ascending: false }).range(desde, desde + 999);
      if (error) throw new Error(error.message);
      out.push(...data);
      if (data.length < 1000) return out;
    }
  }

  /**
   * Algunos EPAR (p. ej. Abilify) no enlazan el PDF de PI sino un Excel genérico con
   * las webs de los Estados miembros, que la EMA regenera a menudo: cada regeneración
   * parecía un cambio. Para esos casos queda una sola fila por procedimiento + revisión,
   * fechada en la decisión de la CE. Los PDF no se tocan: la EMA puede republicar una
   * PI con la misma revisión (p. ej. Ebvallo) y eso sí es un cambio.
   */
  function depurar(filas) {
    const esPdf = x => /\.pdf([?#]|$)/i.test(x.url_pi_en || '');
    const vistos = new Set(), out = [];
    for (const x of [...filas].sort((a, b) => a.pi_actualizado_en < b.pi_actualizado_en ? -1 : 1)) {
      if (!x.url_pi_en || esPdf(x)) { out.push(x); continue; }
      const k = [x.ema_product_number, x.procedimiento, x.revision].join('|');
      if (vistos.has(k)) continue;
      vistos.add(k);
      out.push({ ...x, fecha_cambio: x.fecha_decision_ce || x.fecha_cambio });
    }
    return out.sort((a, b) => a.fecha_cambio === b.fecha_cambio
      ? (a.pi_actualizado_en < b.pi_actualizado_en ? 1 : -1) : (a.fecha_cambio < b.fecha_cambio ? 1 : -1));
  }

  /**
   * Estado del documento con control de cambios. La EMA mantiene una única URL por
   * producto y no siempre la renueva con la PI (Tecentriq: control de cambios del
   * 28/04/2026, PI del 08/12/2026). '' = no hay; 'vigente' = publicado con esta PI;
   * 'otra' = de otra versión; 'sin_verificar' = aún no se conoce su fecha.
   */
  const TOLERANCIA_MS = 2 * 86400000;
  function marcarControlCambios(filas) {
    const ultima = {};
    for (const x of filas) {
      const n = x.ema_product_number;
      if (!ultima[n] || x.pi_actualizado_en > ultima[n]) ultima[n] = x.pi_actualizado_en;
    }
    for (const x of filas) {
      x.tc_estado = !x.url_pi_cambios ? ''
        : x.pi_actualizado_en !== ultima[x.ema_product_number] ? 'otra'
        : !x.pi_cambios_actualizado_en ? 'sin_verificar'
        : new Date(x.pi_cambios_actualizado_en) >= new Date(x.pi_actualizado_en) - TOLERANCIA_MS ? 'vigente' : 'otra';
    }
    st.tcVerificable = filas.some(x => x.pi_cambios_actualizado_en);
    return filas;
  }
  // Mientras el recolector no envíe la fecha, se mantienen los no verificados (rotulados)
  const conTc = x => x.tc_estado === 'vigente' || (!st.tcVerificable && x.tc_estado === 'sin_verificar');
  const enlaceTc = x => {
    if (!x.tc_estado) return '';
    const f = x.pi_cambios_actualizado_en ? ' del ' + fd(x.pi_cambios_actualizado_en) : '';
    const nota = x.tc_estado === 'otra' ? ` <span class="cmono" title="No corresponde a esta versión de la PI">⚠ otra versión${f}</span>`
      : x.tc_estado === 'sin_verificar' ? ' <span class="cmono" title="Puede ser de una versión anterior: compruebe la fecha en el EPAR">(fecha sin verificar)</span>' : '';
    return `<a class="glink" href="${escH(x.url_pi_cambios)}" target="_blank" rel="noopener">Control de cambios ↗</a>${nota}<br>`;
  };

  async function cargar(force) {
    const caja = $('emaPiCuerpo');
    if (st.cargado && !force) return;
    caja.innerHTML = cargando('Cargando cambios de Información de Producto de la EMA…');
    try {
      st.filas = marcarControlCambios(depurar(await leerTodo())).map(x => ({ ...x,
        buscar: [x.nombre_medicamento, x.inn, x.principio_activo, x.titular, x.ema_product_number, x.atc]
          .join(' ').toLowerCase() }));
      st.cargado = true;
      pintar();
    } catch (e) {
      caja.innerHTML = `<div class="err" style="display:block">No se pudo leer <code>ema_pi_cambios</code>: ${escH(e.message)}.
        Verifique que se aplicó <code>sql/003_ema_pi_cambios.sql</code> del repo EMA-APi y que corrió el workflow
        “EMA Información de Producto”.</div>`;
    }
  }

  function filtradas() {
    const f = st.f, q = f.q.trim().toLowerCase(), lim = f.dias ? hoyMenos(+f.dias) : '';
    return st.filas.filter(x =>
      (!lim || x.fecha_cambio >= lim) &&
      (!q || x.buscar.includes(q)) &&
      (!f.tipo || (f.tipo === 'generico' ? x.generico : f.tipo === 'biosimilar' ? x.biosimilar : !x.generico && !x.biosimilar)) &&
      (!f.tc || conTc(x)) &&
      (!f.adicional || x.seguimiento_adicional));
  }

  function pintar() {
    const caja = $('emaPiCuerpo');
    const ult = st.filas[0];
    caja.innerHTML = `
      <div class="controls" style="margin-bottom:12px">
        <div class="ctrl" style="flex:1;min-width:220px"><label>Buscar (medicamento / INN / titular / Nº EMA / ATC)</label>
          <input type="search" id="epQ" placeholder="Ej: semaglutide, Ozempic, Pfizer, EMEA/H/C/004174" value="${escH(st.f.q)}"></div>
        <div class="ctrl"><label>Período</label><select id="epDias">
          ${[['7', 'Últimos 7 días'], ['30', 'Últimos 30 días'], ['90', 'Últimos 90 días'], ['365', 'Último año'], ['', 'Todo']]
            .map(([v, t]) => `<option value="${v}"${v === st.f.dias ? ' selected' : ''}>${t}</option>`).join('')}</select></div>
        <div class="ctrl"><label>Tipo</label><select id="epTipo">
          ${[['', 'Todos'], ['innovador', 'Innovador'], ['generico', 'Genérico'], ['biosimilar', 'Biosimilar']]
            .map(([v, t]) => `<option value="${v}"${v === st.f.tipo ? ' selected' : ''}>${t}</option>`).join('')}</select></div>
        <label class="ctrl" style="flex-direction:row;gap:6px;align-items:center"><input type="checkbox" id="epTc"${st.f.tc ? ' checked' : ''}> Con control de cambios</label>
        <label class="ctrl" style="flex-direction:row;gap:6px;align-items:center"><input type="checkbox" id="epAd"${st.f.adicional ? ' checked' : ''}> ▼ Seguimiento adicional</label>
        <button class="btn ghost" id="epCsv" type="button">⬇ CSV</button>
        <button class="btn ghost" id="epRecargar" type="button">↻ Actualizar</button>
      </div>
      <div class="meta" id="epMeta"></div>
      <div class="stats" id="epStats"></div>
      <div class="table-scroll"><table>
        <thead><tr><th>Fecha PI</th><th>Medicamento</th><th>INN / principio activo</th><th>Titular</th>
          <th>Procedimiento</th><th>Documentos</th></tr></thead>
        <tbody id="epBody"></tbody></table></div>
      <div id="epMas" style="text-align:center;margin:12px 0"></div>`;

    const on = (id, ev, fn) => $(id).addEventListener(ev, fn);
    on('epQ', 'input', e => { st.f.q = e.target.value; st.mostrar = 200; tabla(); });
    on('epDias', 'change', e => { st.f.dias = e.target.value; st.mostrar = 200; tabla(); });
    on('epTipo', 'change', e => { st.f.tipo = e.target.value; st.mostrar = 200; tabla(); });
    on('epTc', 'change', e => { st.f.tc = e.target.checked; tabla(); });
    on('epAd', 'change', e => { st.f.adicional = e.target.checked; tabla(); });
    on('epCsv', 'click', csv);
    on('epRecargar', 'click', () => cargar(true));
    $('epMeta').textContent = ult
      ? `Fuente: JSON data files de la EMA (Medicine pages + EPAR documents) · última PI actualizada ${fd(ult.fecha_cambio)} · ${st.filas.length} cambios registrados`
      : 'Aún no hay cambios cargados: corre el workflow “EMA Información de Producto” del repo EMA-APi.';
    tabla();
  }

  function tabla() {
    const v = filtradas();
    const n = c => v.filter(c).length;
    $('epStats').innerHTML = `
      <div class="stat total"><div class="n">${v.length}</div><div class="l">Cambios de PI</div></div>
      <div class="stat ft"><div class="n">${new Set(v.map(x => x.ema_product_number)).size}</div><div class="l">Medicamentos</div></div>
      <div class="stat prosp"><div class="n">${n(conTc)}</div><div class="l">Con control de cambios${st.tcVerificable ? '' : ' (sin verificar)'}</div></div>
      <div class="stat ambos"><div class="n">${n(x => x.seguimiento_adicional)}</div><div class="l">▼ Seguimiento adicional</div></div>`;
    const tipo = x => x.biosimilar ? 'Biosimilar' : x.generico ? 'Genérico' : '';
    $('epBody').innerHTML = v.slice(0, st.mostrar).map(x => `<tr>
      <td style="white-space:nowrap">${fd(x.fecha_cambio)}${x.fecha_decision_ce ? `<div class="cmono">Decisión CE ${fd(x.fecha_decision_ce)}</div>` : ''}</td>
      <td><b>${escH(x.nombre_medicamento)}</b>${x.seguimiento_adicional ? ' <span title="Seguimiento adicional">▼</span>' : ''}
        <div class="cmono">${escH(x.ema_product_number)}${tipo(x) ? ' · ' + tipo(x) : ''}${x.estado_medicamento && x.estado_medicamento !== 'Authorised' ? ' · ' + escH(x.estado_medicamento) : ''}</div></td>
      <td>${escH(x.inn || x.principio_activo || '—')}${x.atc ? `<div class="cmono">ATC ${escH(x.atc)}</div>` : ''}</td>
      <td>${escH(x.titular || '—')}</td>
      <td class="cmono">${escH(x.procedimiento || '—')}${x.revision ? `<div>Rev. ${escH(x.revision)}</div>` : ''}</td>
      <td style="white-space:nowrap">
        ${x.url_pi_es ? `<a class="glink" href="${escH(x.url_pi_es)}" target="_blank" rel="noopener">FT/Prospecto ES ↗</a><br>` : ''}
        ${x.url_pi_en ? `<a class="glink" href="${escH(x.url_pi_en)}" target="_blank" rel="noopener">Product information EN ↗</a><br>` : ''}
        ${enlaceTc(x)}
        ${x.url_medicamento ? `<a class="glink" href="${escH(x.url_medicamento)}" target="_blank" rel="noopener">EPAR ↗</a>` : ''}</td>
    </tr>`).join('') || `<tr><td colspan="6" class="empty">Sin cambios con estos filtros.</td></tr>`;
    $('epMas').innerHTML = v.length > st.mostrar
      ? `<button class="btn ghost" type="button" id="epMasBtn">Mostrar más (${v.length - st.mostrar} restantes)</button>` : '';
    if (v.length > st.mostrar) $('epMasBtn').onclick = () => { st.mostrar += 300; tabla(); };
  }

  function csv() {
    const cols = ['fecha_cambio', 'nombre_medicamento', 'ema_product_number', 'inn', 'principio_activo', 'titular', 'atc',
                  'procedimiento', 'revision', 'fecha_decision_ce', 'generico', 'biosimilar', 'seguimiento_adicional',
                  'url_pi_es', 'url_pi_en', 'url_pi_cambios', 'tc_estado', 'url_medicamento'];
    const q = v => `"${String(v ?? '').replace(/"/g, '""')}"`;
    const out = [cols.join(','), ...filtradas().map(x => cols.map(k => q(x[k])).join(','))].join('\r\n');
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob(['﻿' + out], { type: 'text/csv;charset=utf-8' }));
    a.download = `ema_cambios_pi_${new Date().toISOString().slice(0, 10)}.csv`;
    a.click();
  }

  global.EmaPi = { cargar };
})(window);
