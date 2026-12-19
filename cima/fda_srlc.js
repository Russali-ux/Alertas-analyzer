/**
 * Pestaña "🇺🇸 Cambios FDA" del módulo Fichas Técnicas.
 *
 * Cambios de seguridad en las fichas técnicas (labels) de EE. UU. publicados por la FDA en
 * "Drug Safety-related Labeling Changes (SrLC)" y recogidos cada semana por
 * fda_srlc/fda_srlc_monitor.py → tabla Supabase public.fda_srlc_cambios.
 *
 * Solo lectura. Usa los helpers globales de cima/index.html: sb, $, escH, cargando, DOMPurify, cargarXLSX.
 * El texto del cambio es el original de la FDA, en inglés; lo añadido va subrayado.
 */
(function (global) {
  'use strict';

  const SEC = { BW: 'Advertencia de recuadro (Boxed Warning)', C: 'Contraindicaciones', WP: 'Advertencias y precauciones',
                AR: 'Reacciones adversas', DI: 'Interacciones', USP: 'Poblaciones específicas',
                MG: 'Información para el paciente', OTRA: 'Otros' };
  const SEC_CORTO = { ...SEC, BW: 'Boxed Warning' };
  const MES = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'set', 'oct', 'nov', 'dic'];
  const FUENTE = 'https://www.accessdata.fda.gov/scripts/cder/safetylabelingchanges/index.cfm';

  const st = { filas: [], cargado: false, mostrar: 100, detalle: {}, abiertos: new Set(),
               f: { q: '', dias: '365', campo: 'fecha_suplemento', sec: '', tipo: '', mes: '', pa: '', todos: false } };

  const fd = s => (s ? s.slice(0, 10).split('-').reverse().join('/') : '—');
  const usa = s => (s ? `${s.slice(5, 7)}/${s.slice(8, 10)}/${s.slice(0, 4)}` : '');       // formato del Excel de la FDA
  const hoyMenos = n => { const d = new Date(); d.setDate(d.getDate() - n); return d.toISOString().slice(0, 10); };
  const html = s => DOMPurify.sanitize(s || '', { ALLOWED_TAGS: ['p', 'b', 'strong', 'i', 'em', 'u', 'ul', 'ol', 'li', 'br',
    'sub', 'sup', 'table', 'thead', 'tbody', 'tr', 'td', 'th'], ALLOWED_ATTR: ['colspan', 'rowspan'] });
  const texto = s => { const d = new DOMParser().parseFromString(html((s || '').replace(/<br>/g, '\n')), 'text/html'); return d.body.textContent.trim(); };
  const op = (l, sel) => l.map(([v, t]) => `<option value="${v}"${v === sel ? ' selected' : ''}>${t}</option>`).join('');
  const enlace = (u, t) => /^https:\/\//.test(u || '') ? `<a class="glink" href="${escH(u)}" target="_blank" rel="noopener">${t} ↗</a>` : '';

  const CSS = `
    .fda-dash{display:grid;grid-template-columns:1.15fr 1fr 1fr;gap:12px;margin-bottom:16px}
    .fda-g{border:1px solid var(--border);border-radius:12px;padding:14px 16px;min-width:0}
    .fda-g h3{margin:0 0 10px;font-size:13px;font-weight:600}
    .fda-cols{display:flex;align-items:flex-end;gap:4px;height:180px}
    .fda-cols button{flex:1;min-width:0;height:100%;display:flex;flex-direction:column;justify-content:flex-end;align-items:center;gap:3px;background:none;border:0;padding:0;cursor:pointer;font:11px var(--sora);color:var(--muted)}
    .fda-cols i{display:block;width:100%;max-width:26px;background:var(--accent);border-radius:4px 4px 0 0}
    .fda-bar{display:grid;grid-template-columns:minmax(0,46%) 1fr;gap:8px;align-items:center;width:100%;background:none;border:0;padding:3px 0;cursor:pointer;font:12px var(--sora);color:var(--ink);text-align:left}
    .fda-bar span:first-child{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
    .fda-bar span:last-child{display:flex;align-items:center;gap:6px;color:var(--muted);font-size:11px}
    .fda-bar i{display:block;height:12px;background:var(--accent);border-radius:0 4px 4px 0;min-width:2px}
    .fda-dash button:hover i{filter:brightness(.85)}
    .fda-dash button:focus-visible{outline:2px solid var(--accent);outline-offset:2px;border-radius:4px}
    .fda-dash .con-sel button:not(.on) i{opacity:.3}
    .fda-chips{display:flex;gap:6px;flex-wrap:wrap;margin:0 0 12px}
    .fda-chips button{font:12px var(--sora);border:1px solid var(--accent);color:var(--accent);background:#fff;border-radius:20px;padding:3px 11px;cursor:pointer}
    .fda-sec{display:inline-block;font-size:11px;border:1px solid var(--border);border-radius:6px;padding:1px 7px;margin:1px 3px 1px 0;background:var(--surface)}
    .fda-sec.bw{background:#1a2433;color:#fff;border-color:#1a2433}
    .fda-res{font-size:12px;line-height:1.5;display:-webkit-box;-webkit-line-clamp:5;-webkit-box-orient:vertical;overflow:hidden;overflow-wrap:anywhere}
    .fda-res u,.fda-det u{text-decoration-color:var(--accent);text-decoration-thickness:2px;text-underline-offset:2px}
    .fda-t{table-layout:fixed;min-width:1080px}
    .fda-det{padding:6px 10px 14px;max-width:1000px;font-size:13px}
    .fda-det h4{margin:16px 0 4px;font-size:14px} .fda-det h5{margin:10px 0 2px;font-size:12px}
    .fda-det table{min-width:0;table-layout:auto;width:auto;font-size:12px} .fda-det td,.fda-det th{border:1px solid var(--border);padding:3px 6px}
    .fda-det details{margin:4px 0} .fda-det summary{cursor:pointer;font-weight:600;font-size:12.5px}
    @media(max-width:1000px){.fda-dash{grid-template-columns:1fr}}`;

  async function leerTodo() {
    const out = [];
    for (let desde = 0; ; desde += 1000) {               // PostgREST corta en 1000 filas por respuesta
      const { data, error } = await sb.from('fda_srlc_cambios')
        .select('id,drug_name_id,nombre_medicamento,principio_activo,numero_solicitud,tipo_solicitud,fecha_suplemento,fecha_actualizacion_bd,url_detalle,suplemento,url_etiqueta,secciones,resumen')
        .order('fecha_suplemento', { ascending: false }).order('id').range(desde, desde + 999);
      if (error) throw new Error(error.message);
      out.push(...data);
      if (data.length < 1000) return out;
    }
  }

  async function cargar(force) {
    const caja = $('fdaSrlcCuerpo');
    if (st.cargado && !force) return;
    caja.innerHTML = cargando('Cargando cambios de fichas técnicas de la FDA…');
    try {
      const vistos = new Set();                          // vienen de la más reciente a la más antigua
      st.filas = (await leerTodo()).map(x => {
        const ultimo = !vistos.has(x.drug_name_id);
        vistos.add(x.drug_name_id);
        return { ...x, ultimo, pa: x.principio_activo || x.nombre_medicamento,
          buscar: [x.nombre_medicamento, x.principio_activo, x.numero_solicitud, x.suplemento, texto(x.resumen)].join(' ').toLowerCase() };
      });
      st.cargado = true; st.detalle = {}; st.abiertos.clear();
      pintar();
    } catch (e) {
      caja.innerHTML = `<div class="err" style="display:block">No se pudieron leer los cambios de la FDA: ${escH(e.message)}</div>`;
    }
  }

  // omitir: filtro que un gráfico no se aplica a sí mismo (para poder cambiar de barra)
  function filtradas(omitir) {
    const f = st.f, q = f.q.trim().toLowerCase(), lim = f.dias ? hoyMenos(+f.dias) : '';
    return st.filas.filter(x => {
      const fecha = x[f.campo] || '';
      return (f.todos || x.ultimo) && (!lim || fecha >= lim) && (!q || x.buscar.includes(q)) && (!f.tipo || x.tipo_solicitud === f.tipo) &&
        (omitir === 'sec' || !f.sec || x.secciones.includes(f.sec)) &&
        (omitir === 'mes' || !f.mes || fecha.startsWith(f.mes)) &&
        (omitir === 'pa' || !f.pa || x.pa === f.pa);
    }).sort((a, b) => (b[f.campo] || '').localeCompare(a[f.campo] || '') || a.nombre_medicamento.localeCompare(b.nombre_medicamento));
  }

  function pintar() {
    const caja = $('fdaSrlcCuerpo'), f = st.f;
    caja.innerHTML = `<style>${CSS}</style>
      <div class="controls" style="margin-bottom:12px">
        <div class="ctrl" style="flex:1;min-width:220px"><label for="fsQ">Buscar (medicamento / principio activo / Nº / texto)</label>
          <input type="search" id="fsQ" placeholder="Ej: isotretinoin, Ozempic, 021951, hepatotoxicity" value="${escH(f.q)}"></div>
        <div class="ctrl"><label for="fsDias">Período</label><select id="fsDias">${op([['7', 'Últimos 7 días'], ['30', 'Últimos 30 días'], ['90', 'Últimos 90 días'], ['365', 'Último año'], ['', 'Todo']], f.dias)}</select></div>
        <div class="ctrl"><label for="fsCampo">Según fecha de</label><select id="fsCampo">${op([['fecha_suplemento', 'Aprobación del suplemento'], ['fecha_actualizacion_bd', 'Publicación en la base FDA']], f.campo)}</select></div>
        <div class="ctrl"><label for="fsSec">Sección</label><select id="fsSec">${op([['', 'Todas'], ...Object.entries(SEC)], f.sec)}</select></div>
        <div class="ctrl"><label for="fsTipo">Solicitud</label><select id="fsTipo" style="min-width:110px">${op([['', 'Todas'], ...[...new Set(st.filas.map(x => x.tipo_solicitud))].sort().map(t => [escH(t), escH(t)])], f.tipo)}</select></div>
        <label class="ctrl" style="flex-direction:row;gap:6px;align-items:center" title="La FDA lista solo el último suplemento de cada medicamento"><input type="checkbox" id="fsTodos"${f.todos ? ' checked' : ''}> Incluir cambios anteriores</label>
        <button class="btn ghost" id="fsXls" type="button">⬇ Excel</button>
        <button class="btn ghost" id="fsRecargar" type="button">↻ Actualizar</button>
      </div>
      <div class="meta" id="fsMeta"></div>
      <div class="stats" id="fsStats"></div>
      <div class="fda-dash" id="fsDash"></div>
      <div class="fda-chips" id="fsChips"></div>
      <div class="table-scroll"><table class="fda-t">
        <colgroup><col style="width:120px"><col style="width:200px"><col style="width:190px"><col style="width:170px"><col><col style="width:140px"></colgroup>
        <thead><tr><th>Suplemento</th><th>Medicamento</th><th>Principio activo</th><th>Secciones</th><th>Último cambio</th><th>Documentos</th></tr></thead>
        <tbody id="fsBody"></tbody></table></div>
      <div id="fsMas" style="text-align:center;margin:12px 0"></div>`;

    const on = (id, ev, fn) => $(id).addEventListener(ev, fn);
    const cambia = (k, v) => { st.f[k] = v; st.mostrar = 100; tabla(); };
    on('fsQ', 'input', e => cambia('q', e.target.value));
    on('fsDias', 'change', e => { st.f.mes = ''; cambia('dias', e.target.value); });
    on('fsCampo', 'change', e => { st.f.mes = ''; cambia('campo', e.target.value); });
    on('fsSec', 'change', e => cambia('sec', e.target.value));
    on('fsTipo', 'change', e => cambia('tipo', e.target.value));
    on('fsTodos', 'change', e => cambia('todos', e.target.checked));
    on('fsXls', 'click', excel);
    on('fsRecargar', 'click', () => cargar(true));
    const alternar = e => {
      const b = e.target.closest('button[data-k]');
      if (!b) return;
      const { k, v } = b.dataset;
      cambia(k, st.f[k] === v ? '' : v);
      $('fsSec').value = st.f.sec;
    };
    on('fsDash', 'click', alternar);
    on('fsChips', 'click', alternar);
    on('fsBody', 'click', e => { const b = e.target.closest('button[data-det]'); if (b) verDetalle(+b.dataset.det); });
    const pub = st.filas.map(x => x.fecha_actualizacion_bd || '').sort().pop();
    $('fsMeta').innerHTML = st.filas.length
      ? `Fuente: <a href="${FUENTE}" target="_blank" rel="noopener">FDA · Drug Safety-related Labeling Changes (SrLC)</a> · última publicación ${fd(pub)} · ${st.filas.length} cambios registrados · revisión semanal (lunes) · texto original en inglés, lo añadido va <u>subrayado</u>`
      : 'Aún no hay cambios cargados: corre el workflow “FDA Cambios de ficha técnica”.';
    tabla();
  }

  const contar = (filas, clave) => {
    const m = new Map();
    for (const x of filas) for (const k of [].concat(clave(x))) m.set(k, (m.get(k) || 0) + 1);
    return m;
  };

  const orden = (a, b) => b[1] - a[1] || a[0].localeCompare(b[0]);
  const mesTxt = m => `${MES[+m.slice(5) - 1]} ${m.slice(0, 4)}`;

  // Barras horizontales que filtran: pares = [[valor, n]], k = filtro que cambian, sel = valor activo
  function barras(titulo, k, pares, etiqueta, sel) {
    const max = Math.max(1, ...pares.map(p => p[1]));
    return `<div class="fda-g"><h3>${titulo}</h3><div class="${sel ? 'con-sel' : ''}">${pares.map(([v, n]) =>
      `<button type="button" class="fda-bar${sel === v ? ' on' : ''}" data-k="${k}" data-v="${escH(v)}" aria-pressed="${sel === v}" title="${escH(etiqueta(v))}: ${n}">
        <span>${escH(etiqueta(v))}</span><span><i style="width:${(n / max * 82).toFixed(1)}%"></i>${n}</span></button>`).join('') || '<div class="gnote">Sin datos con estos filtros.</div>'}</div></div>`;
  }

  // Columnas por mes (Map 'AAAA-MM' → n): meses seguidos, también los que están en cero; máximo 13
  function columnas(titulo, k, porMes, sel) {
    const claves = [...porMes.keys()].sort(), meses = [];
    if (claves.length) {
      let [a, m] = claves[0].split('-').map(Number);
      for (let c = claves[0]; c <= claves[claves.length - 1]; c = `${a}-${String(m).padStart(2, '0')}`) {
        meses.push([c, porMes.get(c) || 0]);
        if (++m > 12) { m = 1; a++; }
      }
    }
    const ult = meses.slice(-13), max = Math.max(1, ...ult.map(p => p[1]));
    return `<div class="fda-g"><h3>${titulo}</h3>${ult.length ? `<div class="fda-cols${sel ? ' con-sel' : ''}">${ult.map(([v, n], i) =>
      `<button type="button" class="${sel === v ? 'on' : ''}" data-k="${k}" data-v="${v}" aria-pressed="${sel === v}" title="${mesTxt(v)}: ${n}">
        ${n}<i style="height:${(n / max * 138).toFixed(0)}px"></i><span style="white-space:nowrap">${MES[+v.slice(5) - 1]}${!i || v.endsWith('-01') ? ' ' + v.slice(2, 4) : ''}</span></button>`).join('')}</div>` : '<div class="gnote">Sin datos con estos filtros.</div>'}</div>`;
  }

  function dashboard() {
    const f = st.f;
    $('fsDash').innerHTML =
      columnas('Cambios por mes', 'mes', contar(filtradas('mes').filter(x => x[f.campo]), x => x[f.campo].slice(0, 7)), f.mes) +
      barras('Sección modificada <span class="gnote" style="display:inline;font-weight:400">(un cambio puede tocar varias)</span>', 'sec',
        [...contar(filtradas('sec'), x => x.secciones)].sort(orden), v => SEC_CORTO[v] || v, f.sec) +
      barras('Principios activos con más cambios', 'pa', [...contar(filtradas('pa'), x => x.pa)].sort(orden).slice(0, 8), v => v, f.pa);
    $('fsChips').innerHTML = [['mes', f.mes && mesTxt(f.mes)], ['sec', SEC_CORTO[f.sec]], ['pa', f.pa]]
      .filter(x => x[1]).map(([k, t]) => `<button type="button" data-k="${k}" data-v="${escH(f[k])}" title="Quitar filtro">${escH(t)} ✕</button>`).join('');
  }

  function tabla() {
    const v = filtradas(), n = c => v.filter(x => x.secciones.includes(c)).length;
    $('fsStats').innerHTML = `
      <div class="stat total"><div class="n">${v.length}</div><div class="l">Cambios de ficha técnica</div></div>
      <div class="stat ft"><div class="n">${new Set(v.map(x => x.principio_activo).filter(Boolean)).size}</div><div class="l">Principios activos</div></div>
      <div class="stat ambos"><div class="n">${n('BW')}</div><div class="l">Con Boxed Warning</div></div>
      <div class="stat prosp"><div class="n">${n('C')}</div><div class="l">Con contraindicaciones</div></div>`;
    dashboard();
    $('fsBody').innerHTML = v.slice(0, st.mostrar).map(x => `<tr>
      <td><b>${fd(x.fecha_suplemento)}</b><div class="cmono">${escH(x.suplemento || '')}</div>${x.fecha_actualizacion_bd ? `<div class="cmono" title="Fecha en que la FDA lo publicó en su base">Publ. ${fd(x.fecha_actualizacion_bd)}</div>` : ''}${x.ultimo ? '' : '<div class="cmono">Cambio anterior</div>'}</td>
      <td style="overflow-wrap:anywhere"><b>${escH(x.nombre_medicamento)}</b><div class="cmono">${escH(x.tipo_solicitud)} ${escH(x.numero_solicitud)}</div></td>
      <td style="overflow-wrap:anywhere">${escH(x.principio_activo || '—')}</td>
      <td>${x.secciones.map(s => `<span class="fda-sec${s === 'BW' ? ' bw' : ''}">${escH(SEC_CORTO[s] || s)}</span>`).join('') || '—'}</td>
      <td><div class="fda-res">${html(x.resumen) || '—'}</div>
        <button type="button" class="glink" data-det="${x.id}" aria-expanded="${st.abiertos.has(x.id)}">${st.abiertos.has(x.id) ? '▾ Ocultar cambio completo' : '▸ Ver cambio completo'}</button></td>
      <td>${[enlace(x.url_etiqueta, 'Etiqueta PDF'), enlace(x.url_detalle, 'Detalle FDA')].filter(Boolean).join('<br>')}</td>
    </tr>${st.abiertos.has(x.id) ? `<tr><td colspan="6"><div class="fda-det">${st.detalle[x.id] || cargando('Cargando…')}</div></td></tr>` : ''}`).join('')
      || `<tr><td colspan="6" class="empty">Sin cambios con estos filtros.</td></tr>`;
    $('fsMas').innerHTML = v.length > st.mostrar
      ? `<button class="btn ghost" type="button" id="fsMasBtn">Mostrar más (${v.length - st.mostrar} restantes)</button>` : '';
    if (v.length > st.mostrar) $('fsMasBtn').onclick = () => { st.mostrar += 200; tabla(); };
  }

  async function verDetalle(id) {
    if (st.abiertos.delete(id)) return tabla();
    st.abiertos.add(id); tabla();
    if (st.detalle[id]) return;
    const { data, error } = await sb.from('fda_srlc_cambios').select('detalle').eq('id', id).single();
    if (error) {                                          // no se guarda: al reabrir se reintenta
      st.abiertos.delete(id); tabla();
      alert('No se pudo leer el detalle: ' + error.message);
      return;
    }
    st.detalle[id] = data.detalle.map(s => `<h4>${escH(s.titulo)}</h4>${s.bloques.map(b =>
      `${b.subtitulo ? `<h5>${escH(b.subtitulo)}</h5>` : ''}${html(b.html)}`).join('')}`).join('') || 'La FDA no publicó el texto de este cambio.';
    tabla();
  }

  // Las 7 primeras columnas son las del Excel de la FDA, en el mismo orden y formato
  async function excel() {
    try { await cargarXLSX(); } catch (e) { alert(e.message); return; }
    const aoa = [['Drug Name', 'Active Ingredient', 'Application Number', 'Application Type', 'Supplement Date', 'Database Updated', 'Link',
                  'Suplemento', 'Secciones modificadas', 'Último cambio (extracto)', 'Etiqueta aprobada (PDF)']];
    for (const x of filtradas()) aoa.push([x.nombre_medicamento, x.principio_activo || '', x.numero_solicitud, x.tipo_solicitud,
      usa(x.fecha_suplemento), usa(x.fecha_actualizacion_bd), x.url_detalle, x.suplemento || '',
      x.secciones.map(s => SEC[s] || s).join('; '), texto(x.resumen).slice(0, 32000), x.url_etiqueta || '']);
    const ws = XLSX.utils.aoa_to_sheet(aoa);
    ws['!cols'] = [36, 40, 18, 16, 16, 18, 60, 14, 44, 90, 60].map(wch => ({ wch }));
    ws['!autofilter'] = { ref: ws['!ref'] };
    const wb = XLSX.utils.book_new();
    XLSX.utils.book_append_sheet(wb, ws, 'Cambios FDA');
    XLSX.writeFile(wb, `fda_cambios_ficha_tecnica_${new Date().toISOString().slice(0, 10)}.xlsx`);
  }

  // Secciones de la pestaña: Cambios de ficha técnica · REMS (fda_rems.js)
  function seccion(id) {
    document.querySelectorAll('#fdaSecciones button').forEach(b => b.setAttribute('aria-pressed', b.dataset.sec === id));
    $('fdaSrlcCaja').hidden = id !== 'srlc';
    $('fdaRemsCaja').hidden = id !== 'rems';
    (id === 'rems' ? FdaRems : global.FdaSrlc).cargar();
  }

  global.FdaSrlc = { cargar, seccion,
    util: { fd, html, texto, enlace, contar, orden, barras, columnas, mesTxt, hoyMenos, op, CSS } };
})(window);
