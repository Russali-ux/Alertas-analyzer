/*
 * control.js — Control de versiones y control de cambios de documentos
 * generados (FT / Inserto / Etiqueta). Esquema: cima/sql/control_versiones.sql
 *
 * Toda escritura va por la RPC guardar_version_documento: el servidor asigna
 * códigos, número de versión, fecha/hora, usuario y hashes SHA-256, y calcula
 * qué secciones cambiaron. Aquí solo se arma el contenido, se muestran las
 * diferencias (informativas) y se consultan historial e integridad.
 *
 * Usa globals de cima/index.html: sb, escH, abrirPanel, cargando, mostrarTab,
 * y de otros módulos: Segmentador, Generador, Plantillas, Diff (jsdiff).
 */
(function (global) {
  'use strict';

  const esc = s => escH(s);
  const TZ = 'America/Lima';
  const fechaHora = iso => iso ? new Date(iso).toLocaleString('es-PE', {
    timeZone: TZ, day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false }) : '—';
  const corto = h => h ? h.slice(0, 12) + '…' : '—';

  // ── Texto plano de un HTML (mismo criterio de bloques que el segmentador) ──
  function htmlATexto(html) {
    if (!html) return '';
    return global.Segmentador._bloquesDesdeHTML(html).map(b => b.texto).join('\n').trim();
  }
  const normal = t => (t || '').replace(/\s+/g, ' ').trim();

  // ── Diferencias palabra a palabra (solo visual; lo que vale es el servidor) ─
  function diffHTML(antes, despues) {
    const a = antes || '', b = despues || '';
    if (!global.Diff) return `<p class="gnote">No se pudo cargar el comparador.</p>`;
    // En textos muy largos se compara por líneas para no bloquear el navegador.
    const partes = (a.length + b.length > 60000) ? global.Diff.diffLines(a, b) : global.Diff.diffWordsWithSpace(a, b);
    return partes.map(p => {
      const t = esc(p.value).replace(/\n/g, '<br>');
      return p.added ? `<ins>${t}</ins>` : p.removed ? `<del>${t}</del>` : `<span>${t}</span>`;
    }).join('');
  }

  /** Compara secciones actuales vs base por clave. Devuelve {porClave, eliminadas, agregadas, modificadas}. */
  function compararConBase(secciones, base) {
    const porClave = {};
    let ag = 0, mod = 0;
    const vistas = new Set();
    for (const s of secciones) {
      vistas.add(s.clave);
      const b = base.secciones[s.clave];
      const actual = htmlATexto(s.html);
      if (!b) { porClave[s.clave] = { tipo: 'AGREGADA', antes: '', despues: actual }; ag++; continue; }
      const igual = normal(b.texto) === normal(actual);
      porClave[s.clave] = { tipo: igual ? 'SIN_CAMBIOS' : 'MODIFICADA', antes: b.texto, despues: actual };
      if (!igual) mod++;
    }
    const eliminadas = Object.values(base.secciones).filter(b => !vistas.has(b.clave));
    return { porClave, eliminadas, agregadas: ag, modificadas: mod, total: ag + mod + eliminadas.length };
  }

  // ════════════════════════════════════════════════════════════════════════
  // API (Supabase)
  // ════════════════════════════════════════════════════════════════════════
  async function guardarVersion(doc, motivo) {
    const L = doc.idioma;
    const secciones = doc.secciones.map((s, i) => ({
      orden: i + 1, clave: s.clave, titulo: s.def.titulo[L], critica: !!s.def.critica,
      estado: s.editado ? 'editado' : s.estado, html: s.html || '', texto: htmlATexto(s.html),
    }));
    const { data, error } = await sb.rpc('guardar_version_documento', {
      p_documento_id: doc.familia ? doc.familia.documentoId : null,
      p_version_base_id: doc.base ? doc.base.versionId : null,
      p_tipo_documento: doc.tipo, p_pais: doc.pais, p_idioma: doc.idioma,
      p_producto: doc.producto, p_nregistro: doc.fuenteNreg || null,
      p_norma: doc.plantilla.norma[L],
      p_referencia_segmentado_id: doc.referenciaId || null,
      p_referencia_descripcion: doc.fuente,
      p_motivo: motivo, p_secciones: secciones,
      p_medicamento_id: doc.registro ? doc.registro.id : null,
    });
    if (error) throw new Error(error.message);
    return data;
  }

  async function cargarVersion(versionId) {
    const { data: v, error } = await sb.from('documento_versiones').select('*').eq('id', versionId).single();
    if (error) throw new Error(error.message);
    const [{ data: d, error: e1 }, { data: secs, error: e2 }, { data: cc, error: e3 }] = await Promise.all([
      sb.from('v_documentos_controlados').select('*').eq('id', v.documento_id).single(),
      sb.from('documento_version_secciones').select('*').eq('version_id', versionId).order('orden'),
      sb.from('control_cambios').select('codigo, tipo').eq('version_id', versionId).maybeSingle(),
    ]);
    if (e1 || e2 || e3) throw new Error((e1 || e2 || e3).message);
    return { version: v, documento: d, secciones: secs || [], control: cc };
  }

  /** Base de comparación a partir de una versión guardada. */
  function baseDesde(cv) {
    return {
      versionId: cv.version.id, version: cv.version.version, codigoVersion: cv.version.codigo_version,
      medicamentoId: cv.version.medicamento_id || null, rsNumero: cv.version.rs_numero || null,
      secciones: Object.fromEntries(cv.secciones.map(s => [s.clave, { clave: s.clave, titulo: s.titulo, texto: s.texto, html: s.html }])),
    };
  }

  /** Versiones controladas que usan cada documento segmentado como referencia. */
  async function versionesPorReferencia(ids) {
    if (!ids.length) return {};
    const { data, error } = await sb.from('documento_versiones')
      .select('id, version, codigo_version, referencia_segmentado_id, documento_id, medicamento_id, rs_numero, rs_producto, rs_principio_activo')
      .in('referencia_segmentado_id', ids);
    if (error) throw new Error(error.message);
    const docIds = [...new Set((data || []).map(v => v.documento_id))];
    const { data: docs, error: e2 } = docIds.length
      ? await sb.from('v_documentos_controlados').select('id, codigo, version_vigente, codigo_version_vigente, total_versiones, total_cambios').in('id', docIds)
      : { data: [] };
    if (e2) throw new Error(e2.message);
    const porDoc = Object.fromEntries((docs || []).map(d => [d.id, d]));
    const out = {};
    for (const v of data || []) (out[v.referencia_segmentado_id] ||= []).push({ ...v, documento: porDoc[v.documento_id] });
    return out;
  }

  async function registrarEvento(versionId, evento) {
    try { await sb.rpc('registrar_evento_documento', { p_version_id: versionId, p_evento: evento }); }
    catch (e) { console.warn('No se registró el evento', evento, e); }
  }

  // ════════════════════════════════════════════════════════════════════════
  // Modal: guardar versión controlada
  // ════════════════════════════════════════════════════════════════════════
  function abrirGuardar(doc, alGuardar) {
    const esNueva = !!doc.familia;
    const cmp = doc.base ? compararConBase(doc.secciones, doc.base) : null;
    const vigente = doc.familia && doc.familia.versionVigente;
    const baseNoVigente = doc.base && vigente && doc.base.version !== vigente;
    // Cambiar el registro sanitario asociado también es un cambio controlado.
    const rsCambio = !!doc.base && (doc.base.medicamentoId || null) !== (doc.registro ? doc.registro.id : null);
    const sinCambios = cmp && cmp.total === 0 && !rsCambio;
    const rsTexto = doc.registro ? `${doc.registro.nro} · ${doc.registro.producto}` : '— sin asociar';

    const lista = cmp ? [
      ...doc.secciones.filter(s => cmp.porClave[s.clave].tipo !== 'SIN_CAMBIOS')
        .map(s => `<li><span class="ctipo ${cmp.porClave[s.clave].tipo.toLowerCase()}">${cmp.porClave[s.clave].tipo}</span> ${esc(s.num)}. ${esc(s.def.titulo[doc.idioma])}</li>`),
      ...cmp.eliminadas.map(b => `<li><span class="ctipo eliminada">ELIMINADA</span> ${esc(b.titulo)}</li>`),
    ].join('') : '';

    abrirPanel(esNueva ? 'Guardar nueva versión controlada' : 'Guardar versión controlada (emisión inicial)',
      `${doc.producto}`, `
      <div class="cgrid">
        <div><label>Documento</label><b>${esNueva ? esc(doc.familia.codigo) : 'Se asignará al guardar (CKS-…)'}</b>
          ${doc.registro ? `<small>identificado por el RS ${esc(doc.registro.nro)}</small>` : ''}</div>
        <div><label>Versión a crear</label><b>${esNueva ? 'V' + String((vigente || 0) + 1).padStart(2, '0') : 'V01'}</b><small>el servidor asigna el número definitivo</small></div>
        <div><label>Versión base</label><b>${doc.base ? esc(doc.base.codigoVersion) : '— (emisión inicial)'}</b></div>
        <div><label>Referencia</label><span>${esc(doc.fuente)}</span></div>
        <div><label>Registro sanitario</label><b>${esc(rsTexto)}</b>${doc.registro && doc.registro.titular ? `<small>${esc(doc.registro.titular)}</small>` : ''}</div>
      </div>
      ${baseNoVigente ? `<div class="gaviso">⚠ La versión base (V${String(doc.base.version).padStart(2, '0')}) no es la vigente (V${String(vigente).padStart(2, '0')}). La nueva versión quedará registrada como derivada de la base elegida.</div>` : ''}
      ${cmp ? `<div class="cresumen"><b>Cambios respecto de ${esc(doc.base.codigoVersion)}:</b>
          ${cmp.agregadas} agregada(s) · ${cmp.modificadas} modificada(s) · ${cmp.eliminadas.length} eliminada(s)
          ${rsCambio ? ` · registro sanitario ${esc(doc.base.rsNumero || '—')} → ${esc(doc.registro ? doc.registro.nro : '—')}` : ''}
          ${lista || rsCambio ? `<ul>${lista}${rsCambio ? `<li><span class="ctipo modificada">MODIFICADA</span> Registro sanitario asociado: ${esc(doc.base.rsNumero || '—')} → ${esc(doc.registro ? doc.registro.nro : '—')}</li>` : ''}</ul>` : ''}</div>` : ''}
      ${sinCambios ? `<div class="err" style="display:block">No hay cambios respecto de la versión base: no se puede crear una versión nueva.</div>` : `
      <label class="clabel" for="ctlMotivo">Motivo del cambio <span class="req">*</span></label>
      <textarea id="ctlMotivo" class="ctextarea" rows="3" maxlength="1000"
        placeholder="${esNueva ? 'Ej.: Actualización de la sección c.4 según nueva ficha técnica de CIMA del 23/09/2026.' : 'Ej.: Emisión inicial de la ficha técnica para registro en DIGEMID.'}"></textarea>
      <div class="ccontador" id="ctlContador">0 / 10 caracteres mínimos</div>
      <label class="ccheck"><input type="checkbox" id="ctlConfirmo"> Declaro que revisé el contenido y que este registro es exacto y completo.</label>
      <p class="gnote">Se registrarán automáticamente: su usuario, la fecha y hora del servidor, el hash SHA-256 del contenido y un código de control de cambio.
        <b>Las versiones guardadas no se pueden modificar ni eliminar</b>; cualquier corrección se hace con una nueva versión.</p>
      <div class="bar"><button type="button" class="btn" id="ctlGuardar" disabled>💾 Guardar versión</button>
        <span class="cfalta" id="ctlFalta"></span>
        <span class="estado" id="ctlEstado"></span></div>`}`);

    if (sinCambios) return;
    const motivo = document.getElementById('ctlMotivo'), chk = document.getElementById('ctlConfirmo'), btn = document.getElementById('ctlGuardar');
    const contador = document.getElementById('ctlContador'), falta = document.getElementById('ctlFalta');
    // El motivo es un requisito de auditoría: se explica en pantalla qué falta en lugar de solo bloquear el botón.
    const validar = () => {
      const n = motivo.value.trim().length;
      contador.textContent = n >= 10 ? `✓ ${n} caracteres` : `${n} / 10 caracteres mínimos`;
      contador.classList.toggle('ok', n >= 10);
      const faltan = [];
      if (n < 10) faltan.push(`escriba un motivo descriptivo (faltan ${10 - n} caracteres)`);
      if (!chk.checked) faltan.push('marque la declaración de revisión');
      falta.textContent = faltan.length ? 'Para guardar: ' + faltan.join(' y ') + '.' : '';
      btn.disabled = faltan.length > 0;
    };
    motivo.oninput = validar; chk.onchange = validar;
    validar();
    motivo.focus();
    btn.onclick = async () => {
      btn.disabled = true; document.getElementById('ctlEstado').textContent = '⏳ Guardando…';
      try {
        const r = await guardarVersion(doc, motivo.value.trim());
        alGuardar(r);
        document.getElementById('segCuerpo').innerHTML = `
          <div class="estado ok" style="display:inline-block">✓ Versión controlada guardada</div>
          ${r.vinculado_por_rs ? `<p class="gnote">El registro sanitario ${esc(r.rs_numero || '')} ya tenía el documento ${esc(r.codigo)}:
            se registró como su nueva versión (base ${esc(r.version_base_codigo || '')}).</p>` : ''}
          <div class="cgrid" style="margin-top:14px">
            <div><label>Código interno</label><b>${esc(r.codigo_version)}</b></div>
            <div><label>Versión</label><b>V${String(r.version).padStart(2, '0')}</b></div>
            <div><label>Fecha y hora (Lima)</label><b>${fechaHora(r.creado_en)}</b></div>
            <div><label>Control de cambio</label><b>${esc(r.control_codigo)}</b><small>${r.tipo_control === 'EMISION_INICIAL' ? 'Emisión inicial' : `+${r.agregadas} ~${r.modificadas} −${r.eliminadas}`}</small></div>
            <div><label>Usuario</label><span>${esc(r.creado_por_email || '')}</span></div>
            <div><label>Registro sanitario</label><b>${esc(r.rs_numero || '— sin asociar')}</b>${r.rs_titular ? `<small>${esc(r.rs_titular)}</small>` : ''}</div>
            <div><label>SHA-256 contenido</label><code class="chash">${esc(r.hash_contenido)}</code></div>
          </div>`;
      } catch (e) {
        document.getElementById('ctlEstado').innerHTML = `<span style="color:#a11">⚠ ${esc(e.message)}</span>`;
        validar();
      }
    };
  }

  // ════════════════════════════════════════════════════════════════════════
  // Historial de un documento controlado
  // ════════════════════════════════════════════════════════════════════════
  async function abrirHistorial(documentoId) {
    abrirPanel('Historial de versiones', '', cargando('Cargando historial…'));
    try {
      const [{ data: d, error: e1 }, { data: vs, error: e2 }, { data: ccs, error: e3 }] = await Promise.all([
        sb.from('v_documentos_controlados').select('*').eq('id', documentoId).single(),
        sb.from('documento_versiones').select('id, version, codigo_version, version_base_id, referencia_descripcion, hash_contenido, hash_cadena, creado_por_email, creado_por_nombre, creado_en, rs_numero, rs_titular').eq('documento_id', documentoId).order('version', { ascending: false }),
        sb.from('control_cambios').select('*, control_cambios_detalle(clave, titulo, tipo_cambio)').eq('documento_id', documentoId),
      ]);
      if (e1 || e2 || e3) throw new Error((e1 || e2 || e3).message);
      // Huella del texto por versión (todas las secciones) para detectar versiones con el mismo contenido.
      const { data: hs } = await sb.from('documento_version_secciones').select('version_id, clave, hash_texto').in('version_id', vs.map(v => v.id));
      const huella = {};
      for (const h of hs || []) (huella[h.version_id] ||= []).push(h.clave + ':' + h.hash_texto);
      for (const k in huella) huella[k] = huella[k].sort().join('|');
      const igualA = {};   // version_id → versión anterior con idéntico texto
      [...vs].sort((x, y) => x.version - y.version).forEach((v, i, arr) => {
        const prev = arr.slice(0, i).reverse().find(p => huella[p.id] && huella[p.id] === huella[v.id]);
        if (prev) igualA[v.id] = prev;
      });
      const ccPorVersion = Object.fromEntries((ccs || []).map(c => [c.version_id, c]));
      const codPorId = Object.fromEntries(vs.map(v => [v.id, v.codigo_version]));
      const tipoNom = { FT: 'Ficha técnica', INSERTO: 'Inserto', ETIQUETA: 'Etiqueta' }[d.tipo_documento] || d.tipo_documento;
      // Duplicado del mismo RS creado antes de la regla "el RS identifica al documento".
      let avisoDup = '';
      if (d.documento_principal_rs_id && d.documento_principal_rs_id !== d.id) {
        const { data: pr } = await sb.from('v_documentos_controlados').select('codigo').eq('id', d.documento_principal_rs_id).maybeSingle();
        avisoDup = `<div class="gaviso">⚠ <b>Duplicado anterior a la regla</b>: el registro sanitario ${esc(d.rs_numero || '')} ya tiene como documento
          principal <b>${esc(pr ? pr.codigo : '—')}</b>. Las nuevas versiones de este RS se registran allí; este documento se conserva sin cambios.</div>`;
      }

      abrirPanel(`Historial · ${d.codigo}`, `${d.producto} · ${tipoNom} · ${d.pais} · ${d.idioma.toUpperCase()}`, `
        ${avisoDup}
        <div class="cstats">
          <div><b>${d.total_versiones}</b><span>versiones</span></div>
          <div><b>${d.total_cambios}</b><span>controles de cambio (actualizaciones)</span></div>
          <div><b>V${String(d.version_vigente).padStart(2, '0')}</b><span>vigente desde ${fechaHora(d.ultima_fecha)}</span></div>
          <div><b>${esc(d.creado_por_email || '—')}</b><span>emitió el ${fechaHora(d.creado_en)}</span></div>
        </div>
        <div class="bar">
          <button type="button" class="btn" id="ctlActualizar">🔄 Nueva versión (actualizar)</button>
          <button type="button" class="btn ghost" id="ctlComparar">⇄ Comparar versiones</button>
          <button type="button" class="btn ghost" id="ctlVerificar">🛡 Verificar integridad</button>
          <span class="estado" id="ctlVerEstado"></span>
        </div>
        <div id="ctlZona"></div>
        <div class="table-scroll"><table class="hist ctimeline"><thead><tr>
          <th>Versión</th><th>Fecha y hora (Lima)</th><th>Usuario</th><th>Control de cambio</th><th class="med">Motivo</th><th>Secciones</th><th>SHA-256</th><th class="acc">Acciones</th>
        </tr></thead><tbody>
        ${vs.map(v => {
          const c = ccPorVersion[v.id] || {};
          const det = (c.control_cambios_detalle || []).map(x => `<li><span class="ctipo ${x.tipo_cambio.toLowerCase()}">${x.tipo_cambio}</span> ${esc(x.clave)} · ${esc(x.titulo)}</li>`).join('');
          return `<tr data-v="${esc(v.id)}">
            <td><b>V${String(v.version).padStart(2, '0')}</b>${v.version === d.version_vigente ? ' <span class="gchip">vigente</span>' : ''}<div class="cmono">${esc(v.codigo_version)}</div>${igualA[v.id] ? `<div class="cmono" style="color:#0a5e2a" title="El texto de todas las secciones es idéntico al de ${esc(igualA[v.id].codigo_version)}">= mismo texto que V${String(igualA[v.id].version).padStart(2, '0')}</div>` : ''}</td>
            <td class="nreg">${fechaHora(v.creado_en)}</td>
            <td>${esc(v.creado_por_nombre || '')}<div class="cmono">${esc(v.creado_por_email || '')}</div></td>
            <td><b>${esc(c.codigo || '—')}</b><div class="cmono">${c.tipo === 'EMISION_INICIAL' ? 'Emisión inicial' : `Base: ${esc(codPorId[c.version_base_id] || '—')}`}</div></td>
            <td class="med">${esc(c.motivo || '')}${det ? `<details class="cdet"><summary>Ver secciones</summary><ul>${det}</ul></details>` : ''}<div class="cmono">Ref.: ${esc(v.referencia_descripcion || '—')}</div><div class="cmono">RS: ${esc(v.rs_numero || '—')}${v.rs_titular ? ' · ' + esc(v.rs_titular) : ''}</div></td>
            <td class="nreg">${c.tipo === 'ACTUALIZACION' ? `+${c.secciones_agregadas} ~${c.secciones_modificadas} −${c.secciones_eliminadas}` : '—'}</td>
            <td><code class="chash" title="Contenido: ${esc(v.hash_contenido)}&#10;Cadena: ${esc(v.hash_cadena)}">${corto(v.hash_contenido)}</code></td>
            <td class="acc"><button type="button" class="mini abrir" data-abrir="${esc(v.id)}">Abrir</button></td>
          </tr>`;
        }).join('')}
        </tbody></table></div>`);

      const zona = document.getElementById('ctlZona');
      document.querySelectorAll('[data-abrir]').forEach(b => b.onclick = () => abrirVersionEnGenerador(b.dataset.abrir));

      document.getElementById('ctlVerificar').onclick = async () => {
        const est = document.getElementById('ctlVerEstado');
        est.textContent = '⏳ Recalculando hashes…'; est.className = 'estado';
        const { data, error } = await sb.rpc('verificar_integridad_documento', { p_documento_id: documentoId });
        if (error) { est.textContent = '⚠ ' + error.message; est.className = 'estado warn'; return; }
        const malas = data.filter(r => !(r.secciones_ok && r.contenido_ok && r.cadena_ok && r.asociacion_ok !== false));
        est.className = 'estado ' + (malas.length ? 'warn' : 'ok');
        est.textContent = malas.length
          ? `⚠ Integridad comprometida en: ${malas.map(r => r.codigo_version).join(', ')}`
          : `✓ Integridad verificada: ${data.length} versión(es), hashes y cadena correctos (${fechaHora(new Date().toISOString())})`;
      };

      const opts = sel => vs.map(v => `<option value="${esc(v.id)}"${v.id === sel ? ' selected' : ''}>V${String(v.version).padStart(2, '0')} · ${fechaHora(v.creado_en)}</option>`).join('');

      document.getElementById('ctlComparar').onclick = () => {
        zona.innerHTML = `<div class="czona"><b>Comparar versiones</b>
          <div class="bar"><select id="cmpA">${opts(vs[1] ? vs[1].id : vs[0].id)}</select> → <select id="cmpB">${opts(vs[0].id)}</select>
          <button type="button" class="btn" id="cmpIr">Comparar</button>
          <button type="button" class="btn ghost" id="cmpWord" disabled title="Primero pulse Comparar">⬇ Exportar comparación a Word</button>
          <label class="glink"><input type="checkbox" id="cmpTodo" checked> Incluir secciones sin cambios</label></div><div id="cmpRes"></div></div>`;
        let ultima = null;
        const bWord = document.getElementById('cmpWord');
        document.getElementById('cmpIr').onclick = async () => {
          const res = document.getElementById('cmpRes');
          res.innerHTML = cargando('Comparando…'); bWord.disabled = true; ultima = null;
          try {
            const [a, b] = await Promise.all([cargarVersion(document.getElementById('cmpA').value), cargarVersion(document.getElementById('cmpB').value)]);
            res.innerHTML = htmlComparacion(a, b);
            ultima = { a, b }; bWord.disabled = false; bWord.title = '';
          } catch (e) { res.innerHTML = `<div class="err" style="display:block">${esc(e.message)}</div>`; }
        };
        bWord.onclick = async () => {
          if (!ultima) return;
          const txt = bWord.textContent; bWord.disabled = true; bWord.textContent = '⏳ Generando…';
          try { await exportarComparacionWord(d, ultima.a, ultima.b, document.getElementById('cmpTodo').checked); }
          catch (e) { alert('No se pudo exportar la comparación: ' + e.message); }
          finally { bWord.disabled = false; bWord.textContent = txt; }
        };
      };

      document.getElementById('ctlActualizar').onclick = () => {
        zona.innerHTML = `<div class="czona"><b>Nueva versión (actualización)</b>
          <ol class="cpasos">
            <li>Versión anterior (base): <select id="actBase">${opts(vs[0].id)}</select></li>
            <li>Nueva versión de referencia:
              <div class="bar">
                <label class="btn ghost" for="actArchivo">⬆ Subir ficha técnica / prospecto</label>
                <input type="file" id="actArchivo" accept=".pdf,.docx,.html,.htm" hidden>
                ${d.nregistro ? `<button type="button" class="btn ghost" id="actCima">☁ Usar la versión vigente en CIMA (Nº ${esc(d.nregistro)})</button>` : ''}
              </div></li>
            <li>Se ejecuta la separación y se muestran las diferencias contra la base. Revise, edite y guarde la nueva versión.</li>
          </ol><div id="actEstado" class="gnote"></div></div>`;
        const base = () => document.getElementById('actBase').value;
        const est = document.getElementById('actEstado');
        const correr = async fn => {
          est.textContent = '⏳ Ejecutando separación…';
          try { await fn(); } catch (e) { est.innerHTML = `<span style="color:#a11">⚠ ${e.message.includes('<a ') ? e.message : esc(e.message)}</span>`; }
        };
        document.getElementById('actArchivo').onchange = e => {
          const f = e.target.files[0];
          if (f) correr(() => global.Generador.actualizarVersion({ documento: d, baseVersionId: base(), archivo: f }));
        };
        const bc = document.getElementById('actCima');
        if (bc) bc.onclick = () => correr(() => global.Generador.actualizarVersion({ documento: d, baseVersionId: base(), nregistro: d.nregistro }));
      };
    } catch (e) {
      document.getElementById('segCuerpo').innerHTML = `<div class="err" style="display:block">${esc(e.message)}</div>`;
    }
  }

  function htmlComparacion(a, b) {
    const A = Object.fromEntries(a.secciones.map(s => [s.clave, s]));
    const B = Object.fromEntries(b.secciones.map(s => [s.clave, s]));
    const claves = [...new Set([...a.secciones.map(s => s.clave), ...b.secciones.map(s => s.clave)])];
    const cambios = claves.map(k => {
      const x = A[k], y = B[k];
      const tipo = !x ? 'AGREGADA' : !y ? 'ELIMINADA' : x.hash_texto !== y.hash_texto ? 'MODIFICADA' : null;
      return tipo && { k, tipo, titulo: (y || x).titulo, antes: x ? x.texto : '', despues: y ? y.texto : '' };
    }).filter(Boolean);
    const ca = a.version.codigo_version, cb = b.version.codigo_version;
    if (!cambios.length) return `<p class="gnote">${esc(ca)} y ${esc(cb)} tienen el mismo contenido.</p>`;
    return `<p class="gnote">${cambios.length} sección(es) con diferencias entre <b>${esc(ca)}</b> y <b>${esc(cb)}</b>
        (<del>eliminado</del> · <ins>agregado</ins>).</p>
      ${cambios.map(c => `<details class="cdiff" open><summary><span class="ctipo ${c.tipo.toLowerCase()}">${c.tipo}</span> ${esc(c.k)} · ${esc(c.titulo)}</summary>
        <div class="cdiff-b">${diffHTML(c.antes, c.despues)}</div></details>`).join('')}`;
  }

  // ════════════════════════════════════════════════════════════════════════
  // Exportar comparación a Word: agregado en verde, eliminado en rojo tachado
  // ════════════════════════════════════════════════════════════════════════
  const VERDE = '0A5E2A', ROJO = 'AA1111';

  /** Convierte el diff en párrafos de Word con runs coloreados. */
  function parrafosDiff(antes, despues, D) {
    const a = antes || '', b = despues || '';
    const partes = (a.length + b.length > 60000) ? global.Diff.diffLines(a, b) : global.Diff.diffWordsWithSpace(a, b);
    const parrafos = []; let runs = [];
    const cerrar = () => { parrafos.push(new D.Paragraph({ spacing: { after: 80 }, children: runs.length ? runs : [new D.TextRun('')] })); runs = []; };
    for (const p of partes) {
      const estilo = p.added ? { color: VERDE, underline: { type: D.UnderlineType.SINGLE, color: VERDE }, shading: { type: D.ShadingType.CLEAR, fill: 'D9F7E3', color: 'auto' } }
                   : p.removed ? { color: ROJO, strike: true, shading: { type: D.ShadingType.CLEAR, fill: 'FDE2E2', color: 'auto' } } : {};
      p.value.split('\n').forEach((trozo, i) => {
        if (i > 0) cerrar();
        if (trozo) runs.push(new D.TextRun({ text: trozo, ...estilo }));
      });
    }
    if (runs.length) cerrar();
    return parrafos;
  }

  async function exportarComparacionWord(d, a, b, incluirTodo) {
    if (!global.Diff) throw new Error('No se pudo cargar el comparador.');
    await global.Generador.cargarDocx();
    const D = global.docx;
    const A = Object.fromEntries(a.secciones.map(s => [s.clave, s]));
    const B = Object.fromEntries(b.secciones.map(s => [s.clave, s]));
    // Orden: el de la versión nueva; las eliminadas se insertan donde estaban en la anterior.
    const claves = b.secciones.map(s => s.clave);
    a.secciones.forEach((s, i) => { if (!B[s.clave]) claves.splice(Math.min(i, claves.length), 0, s.clave); });
    const filas = claves.map(k => {
      const x = A[k], y = B[k];
      const tipo = !x ? 'AGREGADA' : !y ? 'ELIMINADA' : x.hash_texto !== y.hash_texto ? 'MODIFICADA' : 'SIN CAMBIOS';
      return { k, tipo, titulo: (y || x).titulo, antes: x ? x.texto : '', despues: y ? y.texto : '' };
    });
    const cambios = filas.filter(f => f.tipo !== 'SIN CAMBIOS');
    const ca = a.version.codigo_version, cb = b.version.codigo_version;
    const gris = (t, o = {}) => new D.Paragraph({ children: [new D.TextRun({ text: t, color: '555555', size: 18, ...o })] });
    const colorTipo = { AGREGADA: VERDE, MODIFICADA: 'B45309', ELIMINADA: ROJO, 'SIN CAMBIOS': '666666' };
    const celda = (t, o = {}) => new D.TableCell({ children: [new D.Paragraph({ children: [new D.TextRun({ text: t, size: 18, ...o })] })] });
    const tipoNom = { FT: 'Ficha técnica', INSERTO: 'Inserto', ETIQUETA: 'Etiqueta' }[d.tipo_documento] || d.tipo_documento;

    const hijos = [
      gris(`${d.codigo} · ${tipoNom} · ${d.pais} · ${(d.idioma || '').toUpperCase()}`, { bold: true, color: '1A3A5C' }),
      new D.Paragraph({ heading: D.HeadingLevel.TITLE, children: [new D.TextRun({ text: d.producto, bold: true })] }),
      new D.Paragraph({ heading: D.HeadingLevel.HEADING_2, children: [new D.TextRun(`Comparación de versiones: ${ca} → ${cb}`)] }),
      gris(`Versión anterior: V${String(a.version.version).padStart(2, '0')} · ${fechaHora(a.version.creado_en)} · Ref.: ${a.version.referencia_descripcion || '—'}`),
      gris(`Versión nueva: V${String(b.version.version).padStart(2, '0')} · ${fechaHora(b.version.creado_en)} · Ref.: ${b.version.referencia_descripcion || '—'}`),
      gris(`Generado: ${fechaHora(new Date().toISOString())} (Lima) · Documento informativo, no reemplaza a la versión controlada.`),
      new D.Paragraph({ spacing: { before: 120, after: 120 }, children: [
        new D.TextRun({ text: 'Leyenda: ', bold: true, size: 18 }),
        new D.TextRun({ text: 'texto agregado', size: 18, color: VERDE, underline: { type: D.UnderlineType.SINGLE, color: VERDE }, shading: { type: D.ShadingType.CLEAR, fill: 'D9F7E3', color: 'auto' } }),
        new D.TextRun({ text: '   ', size: 18 }),
        new D.TextRun({ text: 'texto eliminado', size: 18, color: ROJO, strike: true, shading: { type: D.ShadingType.CLEAR, fill: 'FDE2E2', color: 'auto' } }),
        new D.TextRun({ text: `   ·   ${cambios.length} sección(es) con cambios de ${filas.length}`, size: 18 }),
      ] }),
      new D.Table({
        width: { size: 100, type: D.WidthType.PERCENTAGE },
        rows: [
          new D.TableRow({ tableHeader: true, children: [celda('Sección', { bold: true }), celda('Título', { bold: true }), celda('Cambio', { bold: true })] }),
          ...filas.map(f => new D.TableRow({ children: [celda(f.k), celda(f.titulo || ''), celda(f.tipo, { bold: true, color: colorTipo[f.tipo] })] })),
        ],
      }),
    ];

    for (const f of (incluirTodo ? filas : cambios)) {
      const tit = [new D.TextRun(`${f.k} · ${f.titulo || ''}`)];
      if (f.tipo !== 'SIN CAMBIOS') tit.push(new D.TextRun({ text: `  [${f.tipo}]`, color: colorTipo[f.tipo], size: 18 }));
      hijos.push(new D.Paragraph({ heading: D.HeadingLevel.HEADING_2, spacing: { before: 240 }, children: tit }));
      const ps = f.tipo === 'SIN CAMBIOS'
        ? (f.despues || '').split('\n').map(t => new D.Paragraph({ spacing: { after: 80 }, children: [new D.TextRun(t)] }))
        : parrafosDiff(f.antes, f.despues, D);
      hijos.push(...(ps.length ? ps : [new D.Paragraph({ children: [new D.TextRun({ text: '[Sin contenido]', italics: true, color: '999999' })] })]));
    }

    const documento = new D.Document({
      creator: 'ConkoSafe IA', title: `Comparación ${ca} → ${cb}`,
      styles: { default: { document: { run: { font: 'Arial', size: 20 } } } },
      sections: [{
        footers: { default: new D.Footer({ children: [new D.Paragraph({ alignment: D.AlignmentType.CENTER, children: [
          new D.TextRun({ text: `Comparación ${ca} → ${cb} · Página `, size: 16, color: '666666' }),
          new D.TextRun({ children: [D.PageNumber.CURRENT], size: 16, color: '666666' }),
          new D.TextRun({ text: ' de ', size: 16, color: '666666' }),
          new D.TextRun({ children: [D.PageNumber.TOTAL_PAGES], size: 16, color: '666666' }),
        ] })] }) },
        children: hijos,
      }],
    });
    const blob = await D.Packer.toBlob(documento);
    registrarEvento(b.version.id, 'EXPORTAR_WORD');
    const nombre = `Comparacion_${ca}_vs_V${String(b.version.version).padStart(2, '0')}_${d.producto}`
      .normalize('NFD').replace(/[̀-ͯ]/g, '').replace(/[^\w\-]+/g, '_').replace(/_+/g, '_').slice(0, 90) + '.docx';
    const el = document.createElement('a');
    el.href = URL.createObjectURL(blob); el.download = nombre;
    document.body.appendChild(el); el.click(); el.remove();
    setTimeout(() => URL.revokeObjectURL(el.href), 5000);
  }

  async function abrirVersionEnGenerador(versionId) {
    document.getElementById('segCuerpo').innerHTML = cargando('Abriendo versión…');
    try {
      const cv = await cargarVersion(versionId);
      global.Generador.abrirVersion(cv);
      cerrarPanel();
    } catch (e) {
      document.getElementById('segCuerpo').innerHTML = `<div class="err" style="display:block">${esc(e.message)}</div>`;
    }
  }

  global.Control = {
    htmlATexto, diffHTML, compararConBase, guardarVersion, cargarVersion, baseDesde,
    versionesPorReferencia, registrarEvento, abrirGuardar, abrirHistorial, fechaHora,
  };
})(window);
