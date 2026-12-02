'use strict';

/* =========================================================================
   Motor compartilhado da Fila de Revisão (Variações A, B e C)
   ========================================================================= */

const FilaRevisao = (() => {
  const DECISAO_META = {
    aprovar: { label: 'Aprovado', cls: 'badge-success' },
    trocar:  { label: 'Trocado',  cls: 'badge-warn' },
    nova:    { label: 'Criar nova', cls: 'badge-info' },
    ignorar: { label: 'Ignorado', cls: 'badge-neutral' }
  };

  function scoreClass(sc) {
    if (sc >= 92) return '';
    if (sc >= 75) return 'mid';
    return 'low';
  }

  function renderDetailCard(item, opts) {
    const dados = opts.dados;
    const dec = opts.decision;
    const selectedCandId = opts.selectedCandId;
    const tm = SchmidData.TIPO_FILA_META[item.tipo] || { label: item.tipo, cls: 'badge-neutral' };
    const cands = item.candidatos || [];
    const linkedCorr = item.corretorId ? dados.corretores.find(c => c.id === item.corretorId) : null;

    const decBanner = dec
      ? `<div style="display:flex;align-items:center;justify-content:space-between;gap:10px;padding:9px 12px;border-radius:var(--radius-sm);background:var(--bg-surface-subtle);border:1px solid var(--border-subtle);margin-bottom:12px">
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
            <span class="badge ${(DECISAO_META[dec.acao] || {}).cls || 'badge-neutral'}">${SchmidData.escapeHtml((DECISAO_META[dec.acao] || {}).label || dec.acao)}</span>
            <span style="font-size:12.5px;color:var(--text-secondary)">${SchmidData.escapeHtml(dec.detalhe || '')}</span>
          </div>
          <button type="button" class="btn btn-ghost btn-sm" data-undo-item="${item.id}">Desfazer (Z)</button>
        </div>`
      : '';

    const candHtml = cands.length
      ? `<div class="cand-list">${cands.map((cd, i) => {
          const isSel = selectedCandId ? cd.corretorId === selectedCandId : i === 0;
          const sc = Number(cd.score || 0);
          const refC = dados.corretores.find(x => x.id === cd.corretorId);
          return `<div class="cand-card${isSel ? ' selected' : ''}" data-pick-cand="${SchmidData.escapeHtml(cd.corretorId || '')}">
            <div style="display:flex;align-items:flex-start;justify-content:space-between;gap:10px">
              <div style="min-width:0">
                <div style="font-weight:700;font-size:13px;color:var(--text-primary)">${SchmidData.escapeHtml(cd.nome)}</div>
                <div style="font-size:11.5px;color:var(--text-muted);display:flex;gap:8px;flex-wrap:wrap;margin-top:2px">
                  <span class="mono">${SchmidData.escapeHtml(cd.cnpj || '—')}</span>
                  ${refC && refC.cidade ? `<span>${SchmidData.escapeHtml(refC.cidade)}/${SchmidData.escapeHtml(refC.uf || 'ES')}</span>` : ''}
                  ${refC ? `<span>SUSEP ${SchmidData.escapeHtml(refC.susep || '—')}</span>` : ''}
                </div>
              </div>
              <div style="display:flex;align-items:center;gap:6px;flex-shrink:0">
                ${i === 0 && item.preAprovar ? '<span class="badge badge-success" style="font-size:10px">Pré-aprovado</span>' : ''}
                ${cd.corretorId ? `<a href="ficha.html?id=${encodeURIComponent(cd.corretorId)}" class="btn btn-ghost btn-sm" style="height:22px;padding:0 6px;font-size:11px" target="_blank" onclick="event.stopPropagation()">Ficha ↗</a>` : ''}
              </div>
            </div>
            <div class="score-row">
              <div class="score-bar"><div class="score-fill ${scoreClass(sc)}" style="width:${Math.min(100, sc)}%"></div></div>
              <span class="score-val tabular" style="color:${sc >= 92 ? 'var(--success-text)' : (sc >= 75 ? 'var(--warn-text)' : 'var(--error-text)')}">${sc.toFixed(1)}%</span>
            </div>
          </div>`;
        }).join('')}</div>`
      : `<div style="padding:18px;border:1px dashed var(--border-subtle);border-radius:var(--radius-md);font-size:12.5px;color:var(--text-muted)">
          Nenhum candidato automático com score ≥ 60 na base. Use <strong>Trocar (T)</strong> para vincular manualmente por CNPJ ou <strong>Criar nova (N)</strong>.
        </div>`;

    return `
      ${decBanner}
      <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap">
        <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap">
          <span class="badge badge-neutral mono">#${item.id}</span>
          <span class="badge ${tm.cls}">${SchmidData.escapeHtml(tm.label)}</span>
          ${item.seguradora ? `<span class="badge badge-info">${SchmidData.escapeHtml(item.seguradora)}</span>` : '<span class="badge badge-neutral">Base / Receita / SUSEP</span>'}
          ${item.preAprovar ? '<span class="badge badge-success">★ Pré-aprovado sugerido</span>' : ''}
        </div>
        ${linkedCorr ? `<a href="ficha.html?id=${encodeURIComponent(linkedCorr.id)}" class="btn btn-secondary btn-sm">Abrir ficha atual →</a>` : ''}
      </div>

      <div class="review-compare">
        <div class="review-box source">
          <div class="review-box-label">Dado vindo da seguradora / fonte externa</div>
          <div style="font-size:15px;font-weight:700;color:var(--text-primary);line-height:1.35;margin-bottom:8px">${SchmidData.escapeHtml(item.resumo)}</div>
          ${item.motivo ? `<p style="margin:0 0 10px;font-size:12.5px;color:var(--text-secondary)">${SchmidData.escapeHtml(item.motivo)}</p>` : ''}
          <div style="display:flex;gap:8px;flex-wrap:wrap;font-size:11.5px;color:var(--text-muted)">
            <span>Origem: <strong style="color:var(--text-primary)">${SchmidData.escapeHtml(item.seguradora || 'Carga / Enriquecimento')}</strong></span>
            <span>•</span>
            <span>Regra: <strong style="color:var(--text-primary)">Nenhum dado entra sem aprovação</strong></span>
          </div>
        </div>

        <div class="review-box">
          <div class="review-box-label">Candidatos da base (${cands.length}) · clique para escolher</div>
          ${candHtml}
        </div>
      </div>

      <div class="review-actions-bar">
        <div class="review-actions-main">
          <button type="button" class="btn btn-primary" data-act="aprovar"><kbd class="kbd" style="background:rgba(0,0,0,.15);color:inherit;border-color:rgba(0,0,0,.25)">A</kbd> Aprovar</button>
          <button type="button" class="btn btn-secondary" data-act="trocar"><kbd class="kbd">T</kbd> Trocar</button>
          <button type="button" class="btn btn-secondary" data-act="nova"><kbd class="kbd">N</kbd> Criar nova</button>
          <button type="button" class="btn btn-ghost" data-act="ignorar"><kbd class="kbd">I</kbd> Ignorar</button>
        </div>
        <div style="display:flex;align-items:center;gap:6px">
          <button type="button" class="btn btn-secondary btn-sm" data-nav="prev" ${opts.disablePrev ? 'disabled' : ''}>← Anterior</button>
          <button type="button" class="btn btn-secondary btn-sm" data-nav="next" ${opts.disableNext ? 'disabled' : ''}>Próximo →</button>
        </div>
      </div>
    `;
  }

  function openTrocarModal(item, dados, onConfirm) {
    SchmidShell.openModal(`
      <div class="form-dialog-head">
        <h3 class="form-dialog-title">Trocar vínculo / informar CNPJ ou SUSEP</h3>
        <button type="button" class="icon-btn" onclick="SchmidShell.closeModal()" aria-label="Fechar">${SchmidShell.ICONS.close}</button>
      </div>
      <div class="form-dialog-body">
        <p style="margin:0;font-size:12.5px;color:var(--text-secondary)">Item <strong>#${item.id}</strong>: ${SchmidData.escapeHtml(item.resumo)}</p>
        <div class="field">
          <label for="mSearchCorr">Buscar corretora na base (nome ou CNPJ)</label>
          <input type="text" id="mSearchCorr" class="input" placeholder="Digite para filtrar…" autocomplete="off" />
        </div>
        <div id="mCorrList" style="max-height:190px;overflow-y:auto;border:1px solid var(--border-hairline);border-radius:var(--radius-sm);padding:4px"></div>
        <div class="field">
          <label for="mManualCode">Ou informe CNPJ / número SUSEP manualmente (<code>trocar:&lt;valor&gt;</code>)</label>
          <input type="text" id="mManualCode" class="input mono" placeholder="00.000.000/0000-00" />
        </div>
      </div>
      <div class="form-dialog-foot">
        <button type="button" class="btn btn-secondary" onclick="SchmidShell.closeModal()">Cancelar</button>
        <button type="button" class="btn btn-primary" id="btnConfirmTrocar">Confirmar troca</button>
      </div>
    `);

    let picked = null;
    const listBox = document.getElementById('mCorrList');
    const inpSearch = document.getElementById('mSearchCorr');
    const inpManual = document.getElementById('mManualCode');

    function drawList(q) {
      const nq = SchmidData.normStr(q);
      const matches = dados.corretores.filter(c => !nq || SchmidData.normStr(`${c.nome} ${c.cnpj || ''} ${c.cidade || ''}`).includes(nq)).slice(0, 10);
      listBox.innerHTML = matches.map(c => `
        <button type="button" class="cmd-item${picked && picked.id === c.id ? ' selected' : ''}" data-cid="${SchmidData.escapeHtml(c.id)}">
          <span><strong style="font-size:12.5px">${SchmidData.escapeHtml(c.nome)}</strong><div class="cmd-item-sub mono">${SchmidData.escapeHtml(c.cnpj || '—')} · ${SchmidData.escapeHtml(c.cidade || '—')}</div></span>
        </button>
      `).join('') || '<div style="padding:10px;font-size:12px;color:var(--text-muted)">Nenhuma corretora encontrada.</div>';

      listBox.querySelectorAll('[data-cid]').forEach(b => {
        b.addEventListener('click', () => {
          picked = dados.corretores.find(x => x.id === b.dataset.cid);
          if (picked) inpManual.value = picked.cnpj || '';
          drawList(inpSearch.value);
        });
      });
    }

    drawList('');
    inpSearch.addEventListener('input', () => drawList(inpSearch.value));
    document.getElementById('btnConfirmTrocar').addEventListener('click', () => {
      const val = inpManual.value.trim();
      if (!val && !picked) { SchmidShell.toast('Selecione uma corretora ou informe um valor.'); return; }
      const detalhe = picked ? `trocar:${picked.cnpj} (${picked.nome})` : `trocar:${val}`;
      SchmidShell.closeModal();
      onConfirm(detalhe);
    });
  }

  return { DECISAO_META, scoreClass, renderDetailCard, openTrocarModal };
})();
