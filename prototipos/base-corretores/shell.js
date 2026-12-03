'use strict';

/* =========================================================================
   SCHMID CRM · BASE DE CORRETORES — Shell, Domínio & Utilitários Compartilhados
   ========================================================================= */

(function initThemeEarly() {
  var saved = null;
  try { saved = localStorage.getItem('schmid-bc-theme'); } catch (e) {}
  document.documentElement.setAttribute('data-theme', saved === 'light' ? 'light' : 'dark');
})();

const SchmidData = (() => {
  const STATUS_META = {
    cadastrado:        { label: 'Cadastrado',        short: 'CAD',  positivo: true },
    filial:            { label: 'Filial',            short: 'FIL',  positivo: true },
    produtor:          { label: 'Produtor',          short: 'PRD',  positivo: true },
    em_processo:       { label: 'Em processo',       short: 'PROC', positivo: false },
    outra_assessoria:  { label: 'Outra assessoria',  short: 'OUTR', positivo: false },
    nao_tem_interesse: { label: 'Sem interesse',     short: 'N/I',  positivo: false },
    sem_cadastro:      { label: 'Sem cadastro',      short: '—',    positivo: false },
    nao_aprovado:      { label: 'Não aprovado',      short: 'N/A',  positivo: false },
    nao_verificado:    { label: 'Não verificado',    short: '?',    positivo: false }
  };

  const ETAPA_META = {
    ativo:      { label: 'Ativo',      cls: 'badge-success' },
    prospecto:  { label: 'Prospecto',  cls: 'badge-info' },
    em_contato: { label: 'Em contato', cls: 'badge-warn' },
    negociando: { label: 'Negociando', cls: 'badge-warn' },
    inativo:    { label: 'Inativo',    cls: 'badge-error' },
    encerrado:  { label: 'Encerrado',  cls: 'badge-neutral' },
    perdido:    { label: 'Perdido',    cls: 'badge-neutral' }
  };

  const TIPO_FILA_META = {
    match_nome:           { label: 'Match por nome',         cls: 'badge-warn' },
    divergencia_status:   { label: 'Divergência de status',  cls: 'badge-error' },
    inativar_receita:     { label: 'Inativar (Receita)',     cls: 'badge-error' },
    divergencia_susep:    { label: 'Divergência SUSEP',      cls: 'badge-warn' },
    susep_faltando:       { label: 'SUSEP faltando',         cls: 'badge-info' },
    duplicado:            { label: 'CNPJ duplicado',         cls: 'badge-error' },
    sem_cnpj:             { label: 'Sem CNPJ',               cls: 'badge-neutral' },
    cnpj_invalido:        { label: 'CNPJ inválido',          cls: 'badge-error' },
    contato_sem_corretor: { label: 'Contato sem corretora',  cls: 'badge-info' },
    divergencia_receita:  { label: 'Divergência Receita',    cls: 'badge-warn' },
    divergencia_planilha: { label: 'Divergência planilha',   cls: 'badge-info' }
  };

  const SEG_SIGLA = {
    bradesco: 'BRA', suhai: 'SUH', ezze: 'EZZ', excelsior: 'EXC',
    justos: 'JUS', mapfre: 'MAP', pottencial: 'POT', darwin: 'DAR',
    sompo: 'SOM', youse: 'YOU', zurich: 'ZUR', axa: 'AXA', metlife: 'MET'
  };

  function escapeHtml(str) {
    return String(str ?? '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function normStr(str) {
    return String(str || '')
      .normalize('NFD')
      .replace(/[\u0300-\u036f]/g, '')
      .toLowerCase()
      .trim();
  }

  function onlyDigits(str) {
    return String(str || '').replace(/\D/g, '');
  }

  function fmtCNPJ(val) {
    const d = onlyDigits(val).slice(0, 14);
    if (d.length <= 2) return d;
    if (d.length <= 5) return d.slice(0, 2) + '.' + d.slice(2);
    if (d.length <= 8) return d.slice(0, 2) + '.' + d.slice(2, 5) + '.' + d.slice(5);
    if (d.length <= 12) return d.slice(0, 2) + '.' + d.slice(2, 5) + '.' + d.slice(5, 8) + '/' + d.slice(8);
    return d.slice(0, 2) + '.' + d.slice(2, 5) + '.' + d.slice(5, 8) + '/' + d.slice(8, 12) + '-' + d.slice(12, 14);
  }

  function validarCNPJ(cnpj) {
    const d = onlyDigits(cnpj);
    if (d.length !== 14 || /^(\d)\1+$/.test(d)) return false;
    const calc = (base, weights) => {
      let sum = 0;
      for (let i = 0; i < weights.length; i++) sum += Number(base[i]) * weights[i];
      const rem = sum % 11;
      return rem < 2 ? 0 : 11 - rem;
    };
    const d1 = calc(d, [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]);
    const d2 = calc(d, [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]);
    return d1 === Number(d[12]) && d2 === Number(d[13]);
  }

  function fmtDate(iso) {
    if (!iso) return '—';
    const parts = String(iso).slice(0, 10).split('-');
    if (parts.length !== 3) return iso;
    return `${parts[2]}/${parts[1]}/${parts[0]}`;
  }

  function fmtDateTime(iso) {
    if (!iso) return '—';
    const [d, t] = String(iso).split('T');
    return t ? `${fmtDate(d)} às ${t.slice(0, 5)}` : fmtDate(d);
  }

  function getInitials(name) {
    const parts = String(name || '').trim().split(/\s+/).filter(Boolean);
    if (!parts.length) return 'SC';
    if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
    return (parts[0][0] + parts[1][0]).toUpperCase();
  }

  function getRefDate(dados) {
    const g = dados && dados.geradoEm ? String(dados.geradoEm).slice(0, 10) : '2026-12-02';
    return g;
  }

  function isReceitaInativa(c) {
    const s = String(c && c.situacaoReceita || '').toUpperCase();
    return s === 'BAIXADA' || s === 'INAPTA' || s === 'SUSPENSA' || s === 'NULA';
  }

  function isVisitaAtrasada(c, refDate) {
    if (!c || !c.proximaVisita) return false;
    return String(c.proximaVisita).slice(0, 10) < (refDate || getRefDate(window.DADOS));
  }

  function isVisitaEmBreve(c, refDate) {
    if (!c || !c.proximaVisita) return false;
    const ref = new Date((refDate || getRefDate(window.DADOS)) + 'T00:00:00');
    const prox = new Date(String(c.proximaVisita).slice(0, 10) + 'T00:00:00');
    const diff = (prox - ref) / 86400000;
    return diff >= 0 && diff <= 7;
  }

  function statusLabel(st) {
    return (STATUS_META[st] && STATUS_META[st].label) || (st ? String(st) : 'Sem vínculo');
  }

  function statusShort(st) {
    return (STATUS_META[st] && STATUS_META[st].short) || '—';
  }

  function etapaBadge(etapa) {
    const m = ETAPA_META[etapa] || { label: etapa || '—', cls: 'badge-neutral' };
    return `<span class="badge ${m.cls}"><span class="badge-dot"></span>${escapeHtml(m.label)}</span>`;
  }

  function receitaBadge(sit) {
    const s = String(sit || '').toUpperCase();
    if (s === 'ATIVA') return '<span class="badge badge-success">Receita: ATIVA</span>';
    if (!s) return '<span class="badge badge-neutral">Receita: não consultada</span>';
    return `<span class="badge badge-error">Receita: ${escapeHtml(s)}</span>`;
  }

  function susepBadge(sit, num) {
    const s = String(sit || '').toUpperCase();
    if (s === 'ATIVO') return `<span class="badge badge-success">SUSEP regular${num ? ' · ' + escapeHtml(num) : ''}</span>`;
    if (s === 'SUSPENSO') return `<span class="badge badge-error">SUSEP suspensa${num ? ' · ' + escapeHtml(num) : ''}</span>`;
    return `<span class="badge badge-warn">${num ? 'SUSEP não confirmada · ' + escapeHtml(num) : 'Sem SUSEP'}</span>`;
  }

  /**
   * Regra de negócio central:
   * - Status verificado no portal é a verdade; planilha é histórico.
   * - Quando os dois existem e diferem -> estado 'diverge', destacando o verificado.
   */
  function analisarVinculo(v) {
    if (!v) {
      return { estado: 'sem_vinculo', efetivo: null, planilha: null, verificado: null, fonte: null, codigo: null, verificadoEm: null };
    }
    const p = v.planilha || null;
    const ver = v.verificado || null;

    if (ver && ver !== 'nao_verificado') {
      if (p && p !== 'nao_verificado' && p !== ver) {
        return { estado: 'diverge', efetivo: ver, planilha: p, verificado: ver, fonte: v.fonte, codigo: v.codigo, verificadoEm: v.verificadoEm };
      }
      if (ver === 'sem_cadastro' && (!p || p === 'sem_cadastro' || p === 'nao_verificado')) {
        return { estado: 'sem_vinculo', efetivo: ver, planilha: p, verificado: ver, fonte: v.fonte, codigo: v.codigo, verificadoEm: v.verificadoEm };
      }
      return { estado: 'confere', efetivo: ver, planilha: p, verificado: ver, fonte: v.fonte, codigo: v.codigo, verificadoEm: v.verificadoEm };
    }

    if (p && p !== 'sem_cadastro' && p !== 'nao_verificado') {
      return { estado: 'nao_verificado', efetivo: p, planilha: p, verificado: null, fonte: v.fonte || 'planilha', codigo: v.codigo, verificadoEm: null };
    }

    return { estado: 'sem_vinculo', efetivo: p, planilha: p, verificado: null, fonte: v.fonte || null, codigo: v.codigo || null, verificadoEm: null };
  }

  function contarDivergenciasCorretor(c, segs) {
    let div = 0, conf = 0, nv = 0;
    const vinculos = (c && c.vinculos) || {};
    (segs || []).forEach(s => {
      const a = analisarVinculo(vinculos[s.codigo]);
      if (a.estado === 'diverge') div++;
      else if (a.estado === 'confere') conf++;
      else if (a.estado === 'nao_verificado') nv++;
    });
    return { diverge: div, confere: conf, naoVerificado: nv };
  }

  function renderVinculoChip(v, segNome, opts) {
    const a = analisarVinculo(v);
    const showName = opts && opts.showName;
    const label = a.estado === 'sem_vinculo' ? '—' : statusShort(a.efetivo);
    const prefix = showName ? `<span style="opacity:.78;font-weight:600">${escapeHtml(showName)}</span> ` : '';
    const excl = a.estado === 'diverge' ? '!' : '';

    let tip = `${segNome}: `;
    if (a.estado === 'diverge') {
      tip += `DIVERGE · Verificado (verdade): ${statusLabel(a.verificado)} | Planilha (histórico): ${statusLabel(a.planilha)}`;
    } else if (a.estado === 'confere') {
      tip += `Confere · Verificado: ${statusLabel(a.verificado)}`;
    } else if (a.estado === 'nao_verificado') {
      tip += `Não verificado no portal · Planilha: ${statusLabel(a.planilha)}`;
    } else {
      tip += 'Sem vínculo';
    }
    if (a.fonte) tip += ` · Fonte: ${a.fonte}`;
    if (a.codigo) tip += ` · Cód: ${a.codigo}`;
    if (a.verificadoEm) tip += ` · Em: ${fmtDate(a.verificadoEm)}`;

    return `<span class="vchip ${a.estado}" title="${escapeHtml(tip)}">${prefix}${escapeHtml(label)}${excl ? '<span aria-hidden="true">!</span>' : ''}</span>`;
  }

  function getDados() {
    const d = window.DADOS || { geradoEm: '', seguradoras: [], kpis: {}, corretores: [], fila: [] };
    const segs = Array.isArray(d.seguradoras) ? [...d.seguradoras].sort((a, b) => (a.ordem || 99) - (b.ordem || 99)) : [];
    const corretores = Array.isArray(d.corretores) ? d.corretores : [];
    const fila = Array.isArray(d.fila) ? d.fila : [];
    const refDate = getRefDate(d);

    // Computa totais reais se kpis vier incompleto ou zerado
    let divTotal = 0, verifTotal = 0, vinculosComStatus = 0;
    let ativos = 0, prospectos = 0, inativasRec = 0, semContato = 0, semCidade = 0, visitasAtr = 0;
    corretores.forEach(c => {
      if (c.etapa === 'ativo') ativos++;
      if (c.etapa === 'prospecto') prospectos++;
      if (isReceitaInativa(c)) inativasRec++;
      if (!c.contatos || !c.contatos.length) semContato++;
      if (!c.cidade) semCidade++;
      if (isVisitaAtrasada(c, refDate)) visitasAtr++;
      segs.forEach(s => {
        const a = analisarVinculo(c.vinculos && c.vinculos[s.codigo]);
        if (a.estado === 'diverge') { divTotal++; verifTotal++; vinculosComStatus++; }
        else if (a.estado === 'confere') { verifTotal++; vinculosComStatus++; }
        else if (a.estado === 'nao_verificado') { vinculosComStatus++; }
      });
    });

    const calcPct = vinculosComStatus ? Math.round((verifTotal / vinculosComStatus) * 100) : 0;
    const rawK = d.kpis || {};
    const kpis = {
      total: rawK.total || corretores.length,
      ativos: rawK.ativos ?? ativos,
      prospectos: rawK.prospectos ?? prospectos,
      verificadosPct: rawK.verificadosPct ?? calcPct,
      divergencias: rawK.divergencias ?? divTotal,
      inativasReceita: rawK.inativasReceita ?? inativasRec,
      semContato: rawK.semContato ?? semContato,
      semCidade: rawK.semCidade ?? semCidade,
      visitasAtrasadas: rawK.visitasAtrasadas ?? visitasAtr,
      filaAberta: rawK.filaAberta ?? fila.length
    };

    return { geradoEm: d.geradoEm, refDate, seguradoras: segs, corretores, fila, kpis, isExemplo: Boolean(d._exemplo) };
  }

  function copyText(text, label) {
    if (!text) return;
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(() => {
        window.SchmidShell && SchmidShell.toast(`${label || 'Texto'} copiado: ${text}`);
      }).catch(() => {});
    } else {
      window.SchmidShell && SchmidShell.toast(`${label || 'Texto'}: ${text}`);
    }
  }

  return {
    STATUS_META, ETAPA_META, TIPO_FILA_META, SEG_SIGLA,
    escapeHtml, normStr, onlyDigits, fmtCNPJ, validarCNPJ,
    fmtDate, fmtDateTime, getInitials, getRefDate,
    isReceitaInativa, isVisitaAtrasada, isVisitaEmBreve,
    statusLabel, statusShort, etapaBadge, receitaBadge, susepBadge,
    analisarVinculo, contarDivergenciasCorretor, renderVinculoChip,
    getDados, copyText
  };
})();

const SchmidShell = (() => {
  const ICONS = {
    sun: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/></svg>',
    moon: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79Z"/></svg>',
    search: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="7"/><line x1="20" y1="20" x2="16.2" y2="16.2"/></svg>',
    close: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>',
    sidebar: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="16" rx="2"/><line x1="9" y1="4" x2="9" y2="20"/></svg>',
    menu: '<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"><line x1="4" y1="7" x2="20" y2="7"/><line x1="4" y1="12" x2="20" y2="12"/><line x1="4" y1="17" x2="20" y2="17"/></svg>',
    chart: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="7" height="9" rx="1"/><rect x="14" y="3" width="7" height="5" rx="1"/><rect x="14" y="12" width="7" height="9" rx="1"/><rect x="3" y="16" width="7" height="5" rx="1"/></svg>',
    grid: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/></svg>',
    users: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/></svg>',
    inbox: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><polyline points="22 12 16 12 14 15 10 15 8 12 2 12"/><path d="M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z"/></svg>',
    file: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8Z"/><polyline points="14 2 14 8 20 8"/><line x1="8" y1="13" x2="16" y2="13"/><line x1="8" y1="17" x2="13" y2="17"/></svg>',
    plus: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg>',
    alert: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>',
    clock: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><polyline points="12 7 12 12 15 15"/></svg>',
    shield: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10Z"/></svg>'
  };

  let cmdIndex = 0;
  let cmdList = [];
  let gKeyPending = false;
  let gKeyTimer = null;

  function getTheme() {
    return document.documentElement.getAttribute('data-theme') === 'light' ? 'light' : 'dark';
  }

  function toggleTheme() {
    const next = getTheme() === 'dark' ? 'light' : 'dark';
    document.documentElement.setAttribute('data-theme', next);
    try { localStorage.setItem('schmid-bc-theme', next); } catch (e) {}
    updateThemeIcon();
    window.dispatchEvent(new CustomEvent('schmid:theme-change', { detail: { theme: next } }));
    toast(`Tema alterado para ${next === 'dark' ? 'Escuro (Grafite Pro)' : 'Claro'}`);
  }

  function updateThemeIcon() {
    const wrap = document.getElementById('themeIconWrap');
    if (wrap) wrap.innerHTML = getTheme() === 'dark' ? ICONS.sun : ICONS.moon;
  }

  function toast(msg) {
    const stack = document.getElementById('toastStack');
    if (!stack) return;
    const el = document.createElement('div');
    el.className = 'toast';
    el.innerHTML = `<span class="toast-accent" aria-hidden="true"></span><span>${SchmidData.escapeHtml(msg)}</span>`;
    stack.appendChild(el);
    setTimeout(() => {
      el.style.opacity = '0';
      el.style.transform = 'translateY(6px)';
      el.style.transition = 'opacity 180ms ease, transform 180ms ease';
      setTimeout(() => el.remove(), 200);
    }, 3400);
  }

  function openModal(html) {
    const bd = document.getElementById('actionBackdrop');
    const dg = document.getElementById('actionDialog');
    if (!bd || !dg) return;
    dg.innerHTML = html;
    bd.classList.add('open');
    const firstInput = dg.querySelector('input, select, textarea, button');
    if (firstInput) setTimeout(() => firstInput.focus(), 30);
  }

  function closeModal() {
    const bd = document.getElementById('actionBackdrop');
    if (bd) bd.classList.remove('open');
  }

  function openCmd() {
    const bd = document.getElementById('cmdBackdrop');
    const inp = document.getElementById('cmdInput');
    if (!bd || !inp) return;
    bd.classList.add('open');
    inp.value = '';
    cmdIndex = 0;
    renderCmdResults('');
    setTimeout(() => inp.focus(), 20);
  }

  function closeCmd() {
    const bd = document.getElementById('cmdBackdrop');
    if (bd) bd.classList.remove('open');
  }

  function buildCmdItems(q) {
    const dados = SchmidData.getDados();
    const nq = SchmidData.normStr(q);
    const items = [];

    const navs = [
      { group: 'Telas', title: 'Base de Corretores (Variação A · Tabela)', sub: 'Lista com chips por seguradora', href: 'index.html', icon: ICONS.users, kbd: 'G B' },
      { group: 'Telas', title: 'Base de Corretores (Variação B · Planilha densa)', sub: 'Grade operacional compacta', href: 'index-b.html', icon: ICONS.users },
      { group: 'Telas', title: 'Base de Corretores (Variação C · Cards)', sub: 'Visualização em cartões', href: 'index-c.html', icon: ICONS.grid },
      { group: 'Telas', title: 'Fila de Revisão (Variação A · Foco no item)', sub: `${dados.kpis.filaAberta} pendentes · atalhos A/T/N/I`, href: 'revisao.html', icon: ICONS.inbox, kbd: 'G R' },
      { group: 'Telas', title: 'Fila de Revisão (Variação B · Duas colunas)', sub: 'Lista + inspetor lado a lado', href: 'revisao-b.html', icon: ICONS.inbox },
      { group: 'Telas', title: 'Fila de Revisão (Variação C · Lote pré-aprovados)', sub: 'Aprovação em lote para score ≥ 92', href: 'revisao-c.html', icon: ICONS.inbox },
      { group: 'Telas', title: 'Conferência & Divergências', sub: 'Heatmap ECharts, KPIs e listas de ação', href: 'conferencia.html', icon: ICONS.chart, kbd: 'G C' },
      { group: 'Telas', title: 'Cadastro / Edição de Corretora', sub: 'Consulta de CNPJ simulada', href: 'cadastro.html', icon: ICONS.plus, kbd: 'G N' },
      { group: 'Telas', title: 'Galeria de Variações (Q11)', sub: 'Comparativo visual para aprovação', href: 'variacoes.html', icon: ICONS.grid, kbd: 'G V' }
    ];

    navs.forEach(n => {
      if (!nq || SchmidData.normStr(n.title + ' ' + n.sub).includes(nq)) items.push(n);
    });

    const corrs = dados.corretores.filter(c => {
      if (!nq) return false;
      return SchmidData.normStr(`${c.nome} ${c.nomeFantasia || ''} ${c.cnpj || ''} ${c.susep || ''} ${c.cidade || ''}`).includes(nq);
    }).slice(0, 8);

    if (!nq) {
      dados.corretores.slice(0, 4).forEach(c => {
        items.push({
          group: 'Corretoras (atalho rápido)',
          title: c.nome,
          sub: `${c.cnpj || 'Sem CNPJ'} · ${c.cidade || 'Sem cidade'}/${c.uf || 'ES'}`,
          href: `ficha.html?id=${encodeURIComponent(c.id)}`,
          icon: ICONS.file
        });
      });
    } else {
      corrs.forEach(c => {
        items.push({
          group: 'Corretoras',
          title: c.nome,
          sub: `${c.cnpj || 'Sem CNPJ'} · SUSEP ${c.susep || '—'} · ${c.cidade || 'Sem cidade'}`,
          href: `ficha.html?id=${encodeURIComponent(c.id)}`,
          icon: ICONS.file
        });
      });
    }

    const actions = [
      { group: 'Ações', title: 'Alternar tema Claro / Escuro', sub: 'Grafite Pro dark ↔ light', action: toggleTheme, icon: ICONS.sun },
      { group: 'Ações', title: 'Recolher / expandir barra lateral', sub: 'Atalho [', action: toggleSidebar, icon: ICONS.sidebar }
    ];
    actions.forEach(a => {
      if (!nq || SchmidData.normStr(a.title + ' ' + a.sub).includes(nq)) items.push(a);
    });

    return items;
  }

  function renderCmdResults(q) {
    const box = document.getElementById('cmdResults');
    if (!box) return;
    cmdList = buildCmdItems(q);
    if (!cmdList.length) {
      box.innerHTML = '<div class="empty-state" style="padding:26px"><h3>Nenhum resultado</h3><p>Tente buscar por nome, CNPJ, SUSEP ou nome da tela.</p></div>';
      return;
    }
    if (cmdIndex >= cmdList.length) cmdIndex = 0;
    let html = '';
    let lastGroup = '';
    cmdList.forEach((it, idx) => {
      if (it.group !== lastGroup) {
        html += `<div class="cmd-group-title">${SchmidData.escapeHtml(it.group)}</div>`;
        lastGroup = it.group;
      }
      html += `<button type="button" class="cmd-item${idx === cmdIndex ? ' selected' : ''}" data-cmd-idx="${idx}" role="option">
        <span class="cmd-item-left">${it.icon}<span><div>${SchmidData.escapeHtml(it.title)}</div><div class="cmd-item-sub">${SchmidData.escapeHtml(it.sub || '')}</div></span></span>
        ${it.kbd ? `<kbd class="kbd">${SchmidData.escapeHtml(it.kbd)}</kbd>` : ''}
      </button>`;
    });
    box.innerHTML = html;
    box.querySelectorAll('.cmd-item').forEach(btn => {
      btn.addEventListener('mouseenter', () => {
        cmdIndex = Number(btn.dataset.cmdIdx);
        box.querySelectorAll('.cmd-item').forEach((b, i) => b.classList.toggle('selected', i === cmdIndex));
      });
      btn.addEventListener('click', () => runCmd(Number(btn.dataset.cmdIdx)));
    });
  }

  function runCmd(idx) {
    const it = cmdList[idx];
    if (!it) return;
    closeCmd();
    if (it.href) window.location.href = it.href;
    else if (it.action) it.action();
  }

  function toggleSidebar() {
    const shell = document.getElementById('appShell');
    if (!shell) return;
    const collapsed = shell.classList.toggle('sidebar-collapsed');
    const expBtn = document.getElementById('btnExpandSidebar');
    if (expBtn) expBtn.style.display = collapsed ? 'inline-grid' : 'none';
    try { localStorage.setItem('schmid-bc-sidebar', collapsed ? '1' : '0'); } catch (e) {}
  }

  function renderVariantSwitch(group, activeFile) {
    const list = group === 'lista'
      ? [
          { href: 'index.html', label: 'A · Tabela' },
          { href: 'index-b.html', label: 'B · Planilha densa' },
          { href: 'index-c.html', label: 'C · Cards' }
        ]
      : [
          { href: 'revisao.html', label: 'A · Foco' },
          { href: 'revisao-b.html', label: 'B · 2 Colunas' },
          { href: 'revisao-c.html', label: 'C · Lote' }
        ];
    return `<div class="variant-switch" role="navigation" aria-label="Alternar variação de layout">
      ${list.map(v => `<a href="${v.href}" class="${v.href === activeFile ? 'active' : ''}">${v.label}</a>`).join('')}
      <a href="variacoes.html" title="Ver índice de variações" style="border-left:1px solid var(--border-hairline);margin-left:2px;padding-left:8px;">Q11</a>
    </div>`;
  }

  function mount(opts) {
    const dados = SchmidData.getDados();
    const activeNav = opts.activeNav || 'base';
    const firstCorrId = dados.corretores[0] ? encodeURIComponent(dados.corretores[0].id) : '';
    const crumbs = opts.breadcrumb || [{ label: 'Base de Corretores' }];
    const crumbHtml = ['<a href="index.html" class="crumb-link">Schmid</a>']
      .concat(crumbs.map((c, i) => {
        const isLast = i === crumbs.length - 1;
        if (c.href && !isLast) return `<span class="crumb-sep">/</span><a href="${c.href}" class="crumb-link">${SchmidData.escapeHtml(c.label)}</a>`;
        return `<span class="crumb-sep">/</span><span class="${isLast ? 'crumb-current' : 'crumb-muted'}">${SchmidData.escapeHtml(c.label)}</span>`;
      }))
      .join('');

    const isExemplo = dados.isExemplo;
    const footerHints = opts.footerHints || '<span><kbd class="kbd">Ctrl K</kbd> Comandos</span><span><kbd class="kbd">G</kbd> + <kbd class="kbd">B/R/C/N/V</kbd> Telas</span><span><kbd class="kbd">[</kbd> Sidebar</span>';

    const root = document.getElementById('appRoot');
    const innerContent = root ? root.innerHTML : '';

    document.body.innerHTML = `
      <div class="app-shell" id="appShell">
        <div class="mobile-backdrop" id="mobileBackdrop" aria-hidden="true"></div>
        <aside class="sidebar" id="sidebar" aria-label="Navegação principal">
          <div class="sidebar-head">
            <a href="index.html" class="brand-link" aria-label="Schmid CRM — Base de Corretores">
              <img class="brand-mark" src="../assets/logo-schmid.jpg" alt="Schmid" width="26" height="26" />
              <span class="brand-text">
                <span class="brand-name">Schmid CRM</span>
                <span class="brand-sub">Base de Corretores</span>
              </span>
            </a>
            <button type="button" class="icon-btn collapse-btn" id="btnCollapseSidebar" aria-label="Recolher barra lateral" title="Recolher barra lateral ([)">${ICONS.sidebar}</button>
          </div>

          <div class="sidebar-search-wrap">
            <button type="button" class="cmd-trigger" id="btnOpenCmd" aria-label="Abrir paleta de comandos (Ctrl+K)">
              <span class="cmd-trigger-left">${ICONS.search}<span>Buscar ou comando…</span></span>
              <kbd class="kbd">Ctrl K</kbd>
            </button>
          </div>

          <nav class="sidebar-nav" aria-label="Seções do portal">
            <div>
              <div class="nav-group-label">Portal</div>
              <div class="nav-list">
                <a href="conferencia.html" class="nav-item${activeNav === 'conferencia' ? ' active' : ''}">
                  <span class="nav-item-left">${ICONS.chart}<span class="nav-label">Conferência</span></span>
                  <span class="nav-badge tabular">${dados.kpis.verificadosPct}%</span>
                </a>
                <a href="variacoes.html" class="nav-item${activeNav === 'variacoes' ? ' active' : ''}">
                  <span class="nav-item-left">${ICONS.grid}<span class="nav-label">Variações (Q11)</span></span>
                </a>
              </div>
            </div>

            <div>
              <div class="nav-group-label">Operação</div>
              <div class="nav-list">
                <a href="index.html" class="nav-item${activeNav === 'base' ? ' active' : ''}">
                  <span class="nav-item-left">${ICONS.users}<span class="nav-label">Base de Corretores</span></span>
                  <span class="nav-badge tabular">${dados.kpis.total}</span>
                </a>
                <a href="revisao.html" class="nav-item${activeNav === 'revisao' ? ' active' : ''}">
                  <span class="nav-item-left">${ICONS.inbox}<span class="nav-label">Fila de Revisão</span></span>
                  <span class="nav-badge accent tabular" id="navFilaCount">${dados.kpis.filaAberta}</span>
                </a>
                <a href="ficha.html${firstCorrId ? '?id=' + firstCorrId : ''}" class="nav-item${activeNav === 'ficha' ? ' active' : ''}">
                  <span class="nav-item-left">${ICONS.file}<span class="nav-label">Ficha da Corretora</span></span>
                </a>
                <a href="cadastro.html" class="nav-item${activeNav === 'cadastro' ? ' active' : ''}">
                  <span class="nav-item-left">${ICONS.plus}<span class="nav-label">Novo Cadastro</span></span>
                </a>
              </div>
            </div>

            <div>
              <div class="nav-group-label">Atalhos</div>
              <div class="nav-list">
                <a href="index.html?vinculo=diverge" class="nav-item">
                  <span class="nav-item-left">${ICONS.alert}<span class="nav-label">Divergências</span></span>
                  <span class="nav-badge danger tabular">${dados.kpis.divergencias}</span>
                </a>
                <a href="index.html?receita=inativa" class="nav-item">
                  <span class="nav-item-left">${ICONS.shield}<span class="nav-label">Inativas Receita</span></span>
                  <span class="nav-badge tabular">${dados.kpis.inativasReceita}</span>
                </a>
                <a href="index.html?visita=atrasada" class="nav-item">
                  <span class="nav-item-left">${ICONS.clock}<span class="nav-label">Visitas atrasadas</span></span>
                  <span class="nav-badge tabular">${dados.kpis.visitasAtrasadas}</span>
                </a>
              </div>
            </div>
          </nav>

          <div class="sidebar-foot">
            <div class="user-chip">
              <div class="user-avatar" aria-hidden="true">EZ</div>
              <div class="user-meta">
                <div class="user-name">Enzo · Gestor</div>
                <div class="user-role">Schmid Assessoria</div>
              </div>
            </div>
            <button type="button" class="icon-btn" id="btnExpandSidebar" aria-label="Expandir barra lateral" title="Expandir barra lateral ([)" style="display:none;">${ICONS.sidebar}</button>
          </div>
        </aside>

        <div class="main-col">
          <header class="topbar">
            <div class="topbar-left">
              <button type="button" class="icon-btn mobile-menu-btn" id="btnMobileMenu" aria-label="Abrir menu lateral">${ICONS.menu}</button>
              <div class="breadcrumb" aria-label="Localização atual">${crumbHtml}</div>
            </div>
            <div class="topbar-right">
              <button type="button" class="btn btn-secondary btn-sm" id="btnTopCmd" aria-label="Abrir paleta de comandos">
                ${ICONS.search}<span>Comandos</span><kbd class="kbd">Ctrl K</kbd>
              </button>
              <button type="button" class="icon-btn" id="btnThemeToggle" aria-label="Alternar tema claro e escuro" title="Alternar tema claro/escuro">
                <span id="themeIconWrap"></span>
              </button>
              <a href="cadastro.html" class="btn btn-primary btn-sm">${ICONS.plus}<span>Nova corretora</span></a>
            </div>
          </header>

          <main class="viewport" id="viewport" tabindex="-1">
            <div class="page-container${opts.wide ? ' wide' : ''}" id="pageContainer">${innerContent}</div>
          </main>

          <footer class="statusbar">
            <div class="status-left">
              <span class="status-dot${isExemplo ? '' : ' real'}" aria-hidden="true"></span>
              <span>Spec 011 · Grafite Pro · ${isExemplo ? 'dados fictícios (dados.exemplo.js)' : 'base local carregada (dados.js)'} · gerado em ${SchmidData.fmtDateTime(dados.geradoEm)}</span>
            </div>
            <div class="status-right">${footerHints}</div>
          </footer>
        </div>
      </div>

      <div class="modal-backdrop" id="cmdBackdrop" role="dialog" aria-modal="true" aria-labelledby="cmdDialogTitle">
        <div class="cmd-dialog">
          <h2 id="cmdDialogTitle" class="sr-only">Paleta de comandos</h2>
          <div class="cmd-input-row">
            <span style="color:var(--text-muted);display:inline-flex">${ICONS.search}</span>
            <input type="text" id="cmdInput" placeholder="Buscar corretora (nome, CNPJ, SUSEP), tela ou ação…" autocomplete="off" aria-label="Buscar comandos e corretoras" />
            <kbd class="kbd">ESC</kbd>
          </div>
          <div class="cmd-results" id="cmdResults" role="listbox"></div>
          <div class="cmd-foot">
            <span><kbd class="kbd">↑</kbd> <kbd class="kbd">↓</kbd> navegar · <kbd class="kbd">Enter</kbd> abrir</span>
            <span>Schmid · Grafite Pro</span>
          </div>
        </div>
      </div>

      <div class="modal-backdrop" id="actionBackdrop" role="dialog" aria-modal="true">
        <div class="form-dialog" id="actionDialog"></div>
      </div>

      <div class="toast-stack" id="toastStack" aria-live="polite" aria-atomic="true"></div>
    `;

    updateThemeIcon();

    try {
      if (localStorage.getItem('schmid-bc-sidebar') === '1') {
        document.getElementById('appShell').classList.add('sidebar-collapsed');
        document.getElementById('btnExpandSidebar').style.display = 'inline-grid';
      }
    } catch (e) {}

    document.getElementById('btnThemeToggle').addEventListener('click', toggleTheme);
    document.getElementById('btnCollapseSidebar').addEventListener('click', toggleSidebar);
    document.getElementById('btnExpandSidebar').addEventListener('click', toggleSidebar);
    document.getElementById('btnOpenCmd').addEventListener('click', openCmd);
    document.getElementById('btnTopCmd').addEventListener('click', openCmd);

    const mobileBtn = document.getElementById('btnMobileMenu');
    const mobileBd = document.getElementById('mobileBackdrop');
    const sidebar = document.getElementById('sidebar');
    mobileBtn.addEventListener('click', () => {
      sidebar.classList.toggle('mobile-open');
      mobileBd.classList.toggle('open');
    });
    mobileBd.addEventListener('click', () => {
      sidebar.classList.remove('mobile-open');
      mobileBd.classList.remove('open');
    });

    const cmdBd = document.getElementById('cmdBackdrop');
    const cmdInp = document.getElementById('cmdInput');
    cmdBd.addEventListener('click', e => { if (e.target === cmdBd) closeCmd(); });
    cmdInp.addEventListener('input', () => { cmdIndex = 0; renderCmdResults(cmdInp.value); });
    cmdInp.addEventListener('keydown', e => {
      if (e.key === 'ArrowDown') { e.preventDefault(); cmdIndex = (cmdIndex + 1) % Math.max(1, cmdList.length); renderCmdResults(cmdInp.value); }
      else if (e.key === 'ArrowUp') { e.preventDefault(); cmdIndex = (cmdIndex - 1 + Math.max(1, cmdList.length)) % Math.max(1, cmdList.length); renderCmdResults(cmdInp.value); }
      else if (e.key === 'Enter') { e.preventDefault(); runCmd(cmdIndex); }
      else if (e.key === 'Escape') { e.preventDefault(); closeCmd(); }
    });

    const actBd = document.getElementById('actionBackdrop');
    actBd.addEventListener('click', e => { if (e.target === actBd) closeModal(); });

    document.addEventListener('keydown', e => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        if (cmdBd.classList.contains('open')) closeCmd();
        else openCmd();
        return;
      }
      if (e.key === 'Escape') {
        if (cmdBd.classList.contains('open')) { closeCmd(); return; }
        if (actBd.classList.contains('open')) { closeModal(); return; }
      }
      const tag = (e.target && e.target.tagName) || '';
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || e.ctrlKey || e.metaKey || e.altKey) return;

      if (e.key === '[') { e.preventDefault(); toggleSidebar(); return; }
      const k = e.key.toLowerCase();
      if (gKeyPending) {
        gKeyPending = false;
        clearTimeout(gKeyTimer);
        if (k === 'b') window.location.href = 'index.html';
        else if (k === 'r') window.location.href = 'revisao.html';
        else if (k === 'c') window.location.href = 'conferencia.html';
        else if (k === 'n') window.location.href = 'cadastro.html';
        else if (k === 'v') window.location.href = 'variacoes.html';
        return;
      }
      if (k === 'g') {
        gKeyPending = true;
        gKeyTimer = setTimeout(() => { gKeyPending = false; }, 900);
      }
    });
  }

  return { mount, toast, openModal, closeModal, openCmd, closeCmd, toggleTheme, getTheme, renderVariantSwitch, ICONS };
})();
