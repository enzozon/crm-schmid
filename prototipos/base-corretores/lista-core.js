'use strict';

/* =========================================================================
   Motor compartilhado da lista Base de Corretores (Variações A, B e C)
   ========================================================================= */

const BaseLista = (() => {
  function init(config) {
    const dados = SchmidData.getDados();
    const params = new URLSearchParams(window.location.search);

    const state = {
      busca: params.get('q') || '',
      seguradora: params.get('seguradora') || '',
      statusVinculo: params.get('status') || '',
      estadoVinculo: params.get('vinculo') || '', // diverge | confere | nao_verificado
      etapa: params.get('etapa') || '',
      cidade: params.get('cidade') || '',
      responsavel: params.get('responsavel') || '',
      receita: params.get('receita') || '', // ATIVA | inativa | null
      visita: params.get('visita') || '', // atrasada | breve | sem_agenda
      sortKey: 'nome',
      sortDir: 'asc',
      page: 1,
      pageSize: config.defaultPageSize || 15,
      selected: new Set(),
      kbIndex: -1
    };

    // Unique lists for dropdowns
    const cidades = Array.from(new Set(dados.corretores.map(c => c.cidade).filter(Boolean))).sort((a, b) => a.localeCompare(b, 'pt-BR'));
    const responsaveis = Array.from(new Set(dados.corretores.map(c => c.responsavel).filter(Boolean))).sort((a, b) => a.localeCompare(b, 'pt-BR'));

    function populateSelects() {
      const selSeg = document.getElementById('fSeguradora');
      if (selSeg) {
        selSeg.innerHTML = '<option value="">Seguradora: Todas</option>' +
          dados.seguradoras.map(s => `<option value="${SchmidData.escapeHtml(s.codigo)}">${SchmidData.escapeHtml(s.nome)}</option>`).join('');
        selSeg.value = state.seguradora;
      }
      const selStatus = document.getElementById('fStatus');
      if (selStatus) {
        selStatus.innerHTML = '<option value="">Status vínculo: Todos</option>' +
          '<optgroup label="Conferência (portal × planilha)">' +
          '<option value="__diverge">Com divergência (!)</option>' +
          '<option value="__confere">Verificado (confere)</option>' +
          '<option value="__nao_verificado">Não verificado no portal</option>' +
          '</optgroup><optgroup label="Status efetivo">' +
          Object.entries(SchmidData.STATUS_META).map(([k, v]) => `<option value="${k}">${SchmidData.escapeHtml(v.label)}</option>`).join('') +
          '</optgroup>';
        if (state.estadoVinculo) selStatus.value = '__' + state.estadoVinculo;
        else selStatus.value = state.statusVinculo;
      }
      const selCid = document.getElementById('fCidade');
      if (selCid) {
        selCid.innerHTML = '<option value="">Cidade: Todas</option><option value="__sem">Sem cidade</option>' +
          cidades.map(c => `<option value="${SchmidData.escapeHtml(c)}">${SchmidData.escapeHtml(c)}</option>`).join('');
        selCid.value = state.cidade;
      }
      const selResp = document.getElementById('fResponsavel');
      if (selResp) {
        selResp.innerHTML = '<option value="">Responsável: Todos</option>' +
          responsaveis.map(r => `<option value="${SchmidData.escapeHtml(r)}">${SchmidData.escapeHtml(r)}</option>`).join('');
        selResp.value = state.responsavel;
      }
      const selRec = document.getElementById('fReceita');
      if (selRec) selRec.value = state.receita;
      const selVis = document.getElementById('fVisita');
      if (selVis) selVis.value = state.visita;
      const selEtapa = document.getElementById('fEtapa');
      if (selEtapa) selEtapa.value = state.etapa;
      const inpBusca = document.getElementById('fBusca');
      if (inpBusca) inpBusca.value = state.busca;
      const selPageSize = document.getElementById('pageSizeSel');
      if (selPageSize) selPageSize.value = String(state.pageSize);
    }

    function getFiltered() {
      const nq = SchmidData.normStr(state.busca);
      const nqDigits = SchmidData.onlyDigits(state.busca);

      const list = dados.corretores.filter(c => {
        if (nq) {
          const hay = SchmidData.normStr(`${c.nome} ${c.nomeFantasia || ''} ${c.cidade || ''} ${c.bairro || ''} ${c.responsavel || ''}`);
          const docMatch = nqDigits.length >= 3 && (
            SchmidData.onlyDigits(c.cnpj).includes(nqDigits) ||
            SchmidData.onlyDigits(c.susep).includes(nqDigits)
          );
          if (!hay.includes(nq) && !docMatch) return false;
        }

        if (state.etapa && c.etapa !== state.etapa) return false;
        if (state.cidade === '__sem') { if (c.cidade) return false; }
        else if (state.cidade && c.cidade !== state.cidade) return false;

        if (state.responsavel && c.responsavel !== state.responsavel) return false;

        if (state.receita === 'inativa') {
          if (!SchmidData.isReceitaInativa(c)) return false;
        } else if (state.receita === 'nao_consultada') {
          if (c.situacaoReceita) return false;
        } else if (state.receita && c.situacaoReceita !== state.receita) {
          return false;
        }

        if (state.visita === 'atrasada' && !SchmidData.isVisitaAtrasada(c, dados.refDate)) return false;
        if (state.visita === 'breve' && !SchmidData.isVisitaEmBreve(c, dados.refDate)) return false;
        if (state.visita === 'sem_agenda' && c.proximaVisita) return false;

        const targetSegs = state.seguradora
          ? dados.seguradoras.filter(s => s.codigo === state.seguradora)
          : dados.seguradoras;

        if (state.estadoVinculo) {
          const ok = targetSegs.some(s => SchmidData.analisarVinculo(c.vinculos && c.vinculos[s.codigo]).estado === state.estadoVinculo);
          if (!ok) return false;
        } else if (state.statusVinculo) {
          const ok = targetSegs.some(s => SchmidData.analisarVinculo(c.vinculos && c.vinculos[s.codigo]).efetivo === state.statusVinculo);
          if (!ok) return false;
        } else if (state.seguradora) {
          const a = SchmidData.analisarVinculo(c.vinculos && c.vinculos[state.seguradora]);
          if (a.estado === 'sem_vinculo') return false;
        }

        return true;
      });

      const dir = state.sortDir === 'asc' ? 1 : -1;
      list.sort((a, b) => {
        if (state.sortKey === 'nome') return a.nome.localeCompare(b.nome, 'pt-BR') * dir;
        if (state.sortKey === 'cidade') return (a.cidade || 'zzz').localeCompare(b.cidade || 'zzz', 'pt-BR') * dir;
        if (state.sortKey === 'etapa') return (a.etapa || '').localeCompare(b.etapa || '', 'pt-BR') * dir;
        if (state.sortKey === 'visita') return (a.proximaVisita || '9999-99-99').localeCompare(b.proximaVisita || '9999-99-99') * dir;
        if (state.sortKey === 'diverge') {
          const da = SchmidData.contarDivergenciasCorretor(a, dados.seguradoras).diverge;
          const db = SchmidData.contarDivergenciasCorretor(b, dados.seguradoras).diverge;
          return (da - db) * dir;
        }
        return 0;
      });

      return list;
    }

    function renderKpis() {
      const el = document.getElementById('kpiStrip');
      if (!el) return;
      const k = dados.kpis;
      const items = [
        { key: 'all', label: 'Total na base', val: k.total, sub: `${k.ativos} ativos · ${k.prospectos} prospectos`, active: !state.etapa && !state.estadoVinculo && !state.receita && !state.visita },
        { key: 'ativos', label: 'Corretoras ativas', val: k.ativos, sub: 'Vínculo ativo + SUSEP', active: state.etapa === 'ativo' },
        { key: 'verif', label: 'Cobertura verificada', val: `${k.verificadosPct}%`, sub: 'Portais & CSV conferidos', hero: true, pct: k.verificadosPct },
        { key: 'diverge', label: 'Divergências', val: k.divergencias, sub: 'Portal ≠ Planilha (verdade)', active: state.estadoVinculo === 'diverge', danger: k.divergencias > 0 },
        { key: 'inativas', label: 'Inativas Receita', val: k.inativasReceita, sub: 'Baixada / Inapta / Suspensa', active: state.receita === 'inativa' },
        { key: 'visitas', label: 'Visitas atrasadas', val: k.visitasAtrasadas, sub: `${k.semContato} sem contato · ${k.semCidade} sem cidade`, active: state.visita === 'atrasada' }
      ];

      el.innerHTML = items.map(it => `
        <button type="button" class="kpi-card clickable${it.hero ? ' hero-kpi' : ''}${it.active ? ' active-filter' : ''}" data-kpi="${it.key}">
          <span class="kpi-label"><span>${it.label}</span>${it.danger ? '<span class="badge badge-error" style="padding:0 6px;font-size:10px">Atenção</span>' : ''}</span>
          <span class="kpi-value tabular">${it.val}</span>
          <span class="kpi-sub">${it.sub}</span>
          ${it.pct !== undefined ? `<div class="kpi-bar"><span style="width:${Math.min(100, it.pct)}%"></span></div>` : ''}
        </button>
      `).join('');

      el.querySelectorAll('[data-kpi]').forEach(btn => {
        btn.addEventListener('click', () => {
          const k = btn.dataset.kpi;
          resetFilters(false);
          if (k === 'ativos') state.etapa = 'ativo';
          else if (k === 'diverge') state.estadoVinculo = 'diverge';
          else if (k === 'inativas') state.receita = 'inativa';
          else if (k === 'visitas') state.visita = 'atrasada';
          else if (k === 'verif') { window.location.href = 'conferencia.html'; return; }
          populateSelects();
          render();
        });
      });
    }

    function renderActiveChips() {
      const strip = document.getElementById('activeChips');
      if (!strip) return;
      const chips = [];
      if (state.busca) chips.push({ k: 'busca', t: `Busca: "${state.busca}"` });
      if (state.seguradora) {
        const s = dados.seguradoras.find(x => x.codigo === state.seguradora);
        chips.push({ k: 'seguradora', t: `Seguradora: ${s ? s.nome : state.seguradora}` });
      }
      if (state.estadoVinculo) chips.push({ k: 'estadoVinculo', t: `Conferência: ${state.estadoVinculo === 'diverge' ? 'Diverge (!)' : state.estadoVinculo === 'confere' ? 'Confere' : 'Não verificado'}` });
      if (state.statusVinculo) chips.push({ k: 'statusVinculo', t: `Status: ${SchmidData.statusLabel(state.statusVinculo)}` });
      if (state.etapa) chips.push({ k: 'etapa', t: `Etapa: ${(SchmidData.ETAPA_META[state.etapa] || {}).label || state.etapa}` });
      if (state.cidade) chips.push({ k: 'cidade', t: `Cidade: ${state.cidade === '__sem' ? 'Sem cidade' : state.cidade}` });
      if (state.responsavel) chips.push({ k: 'responsavel', t: `Responsável: ${state.responsavel}` });
      if (state.receita) chips.push({ k: 'receita', t: `Receita: ${state.receita === 'inativa' ? 'Inativas' : state.receita}` });
      if (state.visita) chips.push({ k: 'visita', t: `Visita: ${state.visita === 'atrasada' ? 'Atrasadas' : state.visita === 'breve' ? 'Próx. 7 dias' : 'Sem agenda'}` });

      if (!chips.length) {
        strip.innerHTML = '';
        strip.hidden = true;
        return;
      }
      strip.hidden = false;
      strip.innerHTML = chips.map(c =>
        `<button type="button" class="chip active" data-clear="${c.k}">${SchmidData.escapeHtml(c.t)} <span aria-hidden="true">×</span></button>`
      ).join('') + `<button type="button" class="btn btn-ghost btn-sm" id="btnClearAll">Limpar filtros</button>`;

      strip.querySelectorAll('[data-clear]').forEach(b => {
        b.addEventListener('click', () => {
          state[b.dataset.clear] = '';
          state.page = 1;
          populateSelects();
          render();
        });
      });
      const clr = document.getElementById('btnClearAll');
      if (clr) clr.addEventListener('click', () => resetFilters(true));
    }

    function renderBatchBar() {
      const bar = document.getElementById('batchBar');
      if (!bar) return;
      const n = state.selected.size;
      bar.hidden = n === 0;
      if (n === 0) return;
      document.getElementById('batchCount').textContent = `${n} ${n === 1 ? 'corretora selecionada' : 'corretoras selecionadas'}`;
    }

    function openAssignModal() {
      const n = state.selected.size;
      const opts = ['A distribuir', 'Marina Costa', 'Rafael Duarte', 'Camila Rocha', 'Lucas Peixoto', 'Enzo (Gestor)'];
      SchmidShell.openModal(`
        <div class="form-dialog-head">
          <h3 class="form-dialog-title">Atribuir responsável em lote</h3>
          <button type="button" class="icon-btn" onclick="SchmidShell.closeModal()" aria-label="Fechar">${SchmidShell.ICONS.close}</button>
        </div>
        <div class="form-dialog-body">
          <p style="margin:0;color:var(--text-secondary);font-size:13px">Aplicar novo responsável comercial para <strong>${n} corretora(s)</strong> selecionada(s).</p>
          <div class="field">
            <label for="mResp">Responsável</label>
            <select class="select" id="mResp">${opts.map(o => `<option value="${o}">${o}</option>`).join('')}</select>
          </div>
          <p class="hint" style="margin:0;font-size:11.5px;color:var(--text-muted)">Simulação de protótipo — atualiza apenas na sessão atual da tela.</p>
        </div>
        <div class="form-dialog-foot">
          <button type="button" class="btn btn-secondary" onclick="SchmidShell.closeModal()">Cancelar</button>
          <button type="button" class="btn btn-primary" id="btnConfirmAssign">Aplicar em lote</button>
        </div>
      `);
      document.getElementById('btnConfirmAssign').addEventListener('click', () => {
        const novo = document.getElementById('mResp').value;
        dados.corretores.forEach(c => { if (state.selected.has(c.id)) c.responsavel = novo; });
        const count = state.selected.size;
        state.selected.clear();
        SchmidShell.closeModal();
        SchmidShell.toast(`Responsável "${novo}" atribuído a ${count} corretora(s) (simulado).`);
        render();
      });
    }

    function simulateExport(filtered) {
      const qtd = state.selected.size > 0 ? state.selected.size : filtered.length;
      const escopo = state.selected.size > 0 ? 'selecionadas' : 'filtradas';
      SchmidShell.openModal(`
        <div class="form-dialog-head">
          <h3 class="form-dialog-title">Exportar Excel (.xlsx)</h3>
          <button type="button" class="icon-btn" onclick="SchmidShell.closeModal()" aria-label="Fechar">${SchmidShell.ICONS.close}</button>
        </div>
        <div class="form-dialog-body">
          <p style="margin:0;font-size:13px;color:var(--text-secondary)">Pronto para gerar <code>base_digital_corretores_2026-12-02.xlsx</code> com <strong>${qtd} corretoras (${escopo})</strong> e 13 colunas de seguradoras (status verificado + histórico planilha).</p>
          <div style="background:var(--bg-surface-subtle);border:1px solid var(--border-hairline);border-radius:var(--radius-md);padding:10px 12px;font-size:12px;color:var(--text-muted)">
            Abas incluídas no export final: <strong>OFICIAL (Digital)</strong> · <strong>Divergências</strong> · <strong>Contatos</strong>
          </div>
          <p style="margin:0;font-size:11.5px;color:var(--text-muted)">Ação simulada no protótipo HTML estático (sem backend).</p>
        </div>
        <div class="form-dialog-foot">
          <button type="button" class="btn btn-secondary" onclick="SchmidShell.closeModal()">Fechar</button>
          <button type="button" class="btn btn-primary" id="btnDoExport">Confirmar exportação simulada</button>
        </div>
      `);
      document.getElementById('btnDoExport').addEventListener('click', () => {
        SchmidShell.closeModal();
        SchmidShell.toast(`Planilha base_digital_corretores.xlsx (${qtd} linhas) preparada (simulação).`);
      });
    }

    function resetFilters(shouldRender) {
      state.busca = '';
      state.seguradora = '';
      state.statusVinculo = '';
      state.estadoVinculo = '';
      state.etapa = '';
      state.cidade = '';
      state.responsavel = '';
      state.receita = '';
      state.visita = '';
      state.page = 1;
      if (shouldRender) { populateSelects(); render(); }
    }

    let lastFiltered = [];
    let lastPageRows = [];

    function render() {
      const filtered = getFiltered();
      lastFiltered = filtered;
      const totalPages = Math.max(1, Math.ceil(filtered.length / state.pageSize));
      if (state.page > totalPages) state.page = totalPages;
      const start = (state.page - 1) * state.pageSize;
      const rows = filtered.slice(start, start + state.pageSize);
      lastPageRows = rows;

      renderKpis();
      renderActiveChips();
      renderBatchBar();

      config.renderBody({ dados, state, filtered, rows, start, totalPages, render });

      // Pagination bar
      const pInfo = document.getElementById('pagerInfo');
      if (pInfo) {
        pInfo.textContent = filtered.length
          ? `Mostrando ${start + 1}–${Math.min(start + state.pageSize, filtered.length)} de ${filtered.length} corretoras (total na base: ${dados.corretores.length})`
          : 'Nenhuma corretora encontrada com os filtros atuais';
      }
      const pPage = document.getElementById('pagerPage');
      if (pPage) pPage.textContent = `Página ${state.page} de ${totalPages}`;
      const bPrev = document.getElementById('btnPrevPage');
      const bNext = document.getElementById('btnNextPage');
      if (bPrev) bPrev.disabled = state.page <= 1;
      if (bNext) bNext.disabled = state.page >= totalPages;
    }

    // Bind controls
    populateSelects();

    const bind = (id, ev, fn) => { const el = document.getElementById(id); if (el) el.addEventListener(ev, fn); };
    bind('fBusca', 'input', e => { state.busca = e.target.value; state.page = 1; render(); });
    bind('fSeguradora', 'change', e => { state.seguradora = e.target.value; state.page = 1; render(); });
    bind('fStatus', 'change', e => {
      const v = e.target.value;
      if (v.startsWith('__')) { state.estadoVinculo = v.slice(2); state.statusVinculo = ''; }
      else { state.estadoVinculo = ''; state.statusVinculo = v; }
      state.page = 1;
      render();
    });
    bind('fEtapa', 'change', e => { state.etapa = e.target.value; state.page = 1; render(); });
    bind('fCidade', 'change', e => { state.cidade = e.target.value; state.page = 1; render(); });
    bind('fResponsavel', 'change', e => { state.responsavel = e.target.value; state.page = 1; render(); });
    bind('fReceita', 'change', e => { state.receita = e.target.value; state.page = 1; render(); });
    bind('fVisita', 'change', e => { state.visita = e.target.value; state.page = 1; render(); });
    bind('pageSizeSel', 'change', e => { state.pageSize = Number(e.target.value) || 15; state.page = 1; render(); });
    bind('btnPrevPage', 'click', () => { if (state.page > 1) { state.page--; render(); } });
    bind('btnNextPage', 'click', () => { state.page++; render(); });

    bind('btnBatchAssign', 'click', openAssignModal);
    bind('btnBatchExport', 'click', () => simulateExport(lastFiltered));
    bind('btnTopExport', 'click', () => simulateExport(lastFiltered));
    bind('btnBatchClear', 'click', () => { state.selected.clear(); render(); });

    render();

    return {
      state,
      render,
      getPageRows: () => lastPageRows,
      toggleSelectAllPage: (checked) => {
        lastPageRows.forEach(r => checked ? state.selected.add(r.id) : state.selected.delete(r.id));
        render();
      },
      toggleSort: (key) => {
        if (state.sortKey === key) state.sortDir = state.sortDir === 'asc' ? 'desc' : 'asc';
        else { state.sortKey = key; state.sortDir = 'asc'; }
        render();
      }
    };
  }

  return { init };
})();
