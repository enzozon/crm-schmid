import type {
  ComparativoProducao,
  ConsultaParcelasResponse,
  EvolucaoProducao,
  FichaCorretoraProducao,
  ListaCorretorasProducao,
  ListaImportacoes,
  NaoVinculadoItem,
  PreviaImportacao,
  RamoInternoItem,
  ReferenciasProducao,
  VinculoProducao,
  VisaoGeralProducao,
} from '../../api/producao';

/**
 * Fixtures 100% fictícias para testes das telas de Produção Bradesco.
 */

export const GESTOR_ME = {
  id: 'u-gestor-1',
  nome: 'Helena Gestora',
  email: 'helena@exemplo.test',
  papel: 'gestor' as const,
};

export const ADMIN_ME = {
  id: 'u-admin-1',
  nome: 'Eva Administrativa',
  email: 'eva@exemplo.test',
  papel: 'administrativo' as const,
};

export const COMERCIAL_ME = {
  id: 'u-com-1',
  nome: 'Bruno Comercial',
  email: 'bruno@exemplo.test',
  papel: 'comercial' as const,
};

export const REFERENCIAS_VAZIAS: ReferenciasProducao = {
  mapa: [],
  bi: [],
  premio: [],
  atual: null,
};

export const REFERENCIAS_SO_PA: ReferenciasProducao = {
  mapa: [],
  bi: [],
  premio: [
    // a API devolve a lista em ordem decrescente
    { competencia: '2026-10-01', importado_em: '2026-11-02T10:00:00Z' },
    { competencia: '2026-09-01', importado_em: '2026-10-02T10:00:00Z' },
  ],
  atual: null,
};

export const REFERENCIAS_ATIVAS: ReferenciasProducao = {
  mapa: [{ referencia: '2026-11-25', fonte: 'mapa_pdf', importado_em: '2026-11-25T18:00:00Z' }],
  bi: [{ referencia: '2026-11-25', fonte: 'bi_xlsx', importado_em: '2026-11-25T18:05:00Z' }],
  premio: [
    // a API devolve a lista em ordem decrescente
    { competencia: '2026-10-01', importado_em: '2026-11-02T10:00:00Z' },
    { competencia: '2026-09-01', importado_em: '2026-10-02T10:00:00Z' },
  ],
  atual: { referencia: '2026-11-25', fonte: 'mapa_pdf', importado_em: '2026-11-25T18:00:00Z' },
};

export const VISAO_GERAL_FIXTURE: VisaoGeralProducao = {
  referencia: '2026-11-25',
  atualizado_ate: '2026-11-25',
  periodo: 'mes',
  competencia_pa: '2026-10-01',
  escopo: 'grupo',
  tem_pel: true,
  tem_pa: true,
  kpis: {
    realizado: { valor: 480000, fonte: 'mapa_pdf' },
    objetivo: { valor: 416000, fonte: 'mapa_pdf' },
    pct_real_obj: { valor: 115.4, fonte: 'mapa_pdf' },
    itens: { valor: 320, fonte: 'bi_xlsx' },
    ticket_medio: 1500,
    corretoras_ativas: 2,
    corretoras_total: 3,
    corretoras_negativas: 1,
    premio_aceito: 210000,
    premio_aceito_variacao_pct: 12.5,
    premio_aceito_anterior_competencia: '2026-09-01',
    total_competencias_pa: 2,
    total_parcelas_pa: 148,
  },
  ranking: [
    {
      corretor_id: 'corr-alpha',
      chave_origem: 'ALPHA CORRETORA FICTICIA LTDA',
      nome: 'Alpha Corretora Fictícia Ltda',
      vinculado: true,
      auto: 220000,
      residencial: 65000,
      demais_re: 45000,
      total: 330000,
      itens: 210,
      fonte: 'mapa_pdf',
    },
    {
      corretor_id: 'corr-beta',
      chave_origem: 'BETA SEGUROS FICTICIA',
      nome: 'Beta Seguros Fictícia',
      vinculado: true,
      auto: 120000,
      residencial: 30000,
      demais_re: 15000,
      total: 165000,
      itens: 115,
      fonte: 'bi_xlsx',
    },
    {
      corretor_id: 'corr-gama',
      chave_origem: 'GAMA CORRETORA FICTICIA',
      nome: 'Gama Corretora Fictícia',
      vinculado: true,
      auto: -15000,
      residencial: 0,
      demais_re: 0,
      total: -15000,
      itens: -5,
      fonte: 'mapa_pdf',
    },
  ],
  mix: [
    { produto: 'auto', valor: 325000, pct: 67.7, fonte: 'mapa_pdf' },
    { produto: 'residencial', valor: 95000, pct: 19.8, fonte: 'mapa_pdf' },
    { produto: 'demais_re', valor: 60000, pct: 12.5, fonte: 'mapa_pdf' },
  ],
  pareto: {
    n80: 2,
    total_positivas: 2,
    pontos: [
      { ordem: 1, corretor_id: 'corr-alpha', nome: 'Alpha Corretora Fictícia Ltda', acumulado_pct: 66.7 },
      { ordem: 2, corretor_id: 'corr-beta', nome: 'Beta Seguros Fictícia', acumulado_pct: 100 },
    ],
  },
  heatmap: [
    {
      corretor_id: 'corr-alpha',
      nome: 'Alpha Corretora Fictícia Ltda',
      auto: 220000,
      residencial: 65000,
      demais_re: 45000,
    },
    {
      corretor_id: 'corr-beta',
      nome: 'Beta Seguros Fictícia',
      auto: 120000,
      residencial: 30000,
      demais_re: 15000,
    },
  ],
  treemap: [
    {
      produto: 'auto',
      total: 340000,
      itens: [
        { corretor_id: 'corr-alpha', nome: 'Alpha Corretora Fictícia Ltda', valor: 220000 },
        { corretor_id: 'corr-beta', nome: 'Beta Seguros Fictícia', valor: 120000 },
      ],
    },
  ],
  insights: [
    {
      codigo: 'lider',
      icone: '1',
      texto: 'Alpha Corretora Fictícia Ltda lidera com R$ 330 mil (68,8% do total).',
    },
    {
      codigo: 'negativa',
      icone: '▼',
      texto: '1 corretora com produção negativa no período.',
    },
  ],
  alertas: [
    {
      corretor_id: 'corr-gama',
      chave_origem: 'GAMA CORRETORA FICTICIA',
      nome: 'Gama Corretora Fictícia',
      tipo: 'producao_negativa',
      valor: -15000,
      detalhe: 'mês · -5 itens',
      severidade: 'bad',
    },
  ],
};

export const VISAO_GERAL_SO_PA_FIXTURE: VisaoGeralProducao = {
  ...VISAO_GERAL_FIXTURE,
  referencia: null,
  atualizado_ate: null,
  tem_pel: false,
  tem_pa: true,
  kpis: {
    ...VISAO_GERAL_FIXTURE.kpis,
    realizado: null,
    objetivo: null,
    pct_real_obj: null,
    itens: null,
    ticket_medio: null,
    corretoras_ativas: 0,
    corretoras_negativas: 0,
  },
  ranking: [],
  mix: [],
  pareto: { n80: 0, total_positivas: 0, pontos: [] },
  heatmap: [],
  treemap: [],
  insights: [],
  alertas: [],
};

export const EVOLUCAO_FIXTURE: EvolucaoProducao = {
  serie: [
    { competencia: '2026-09-01', auto: 120000, re: 66000 },
    { competencia: '2026-10-01', auto: 140000, re: 70000 },
  ],
};

export const CORRETORAS_PRODUCAO_FIXTURE: ListaCorretorasProducao = {
  referencia: '2026-11-25',
  periodo: 'mes',
  competencia_pa: '2026-10-01',
  tem_pel: true,
  tem_pa: true,
  usa_pct_grupo_bi: false,
  total: 3,
  itens: [
    {
      corretor_id: 'corr-alpha',
      chave_origem: 'ALPHA CORRETORA FICTICIA LTDA',
      nome: 'Alpha Corretora Fictícia Ltda',
      documento_mascarado: '11.***.***/0001-**',
      vinculado: true,
      tem_pel: true,
      auto: 220000,
      residencial: 65000,
      demais_re: 45000,
      total: 330000,
      itens: 210,
      pct_real_obj: 118.2,
      pct_obj_grupo_bi: null,
      fonte_pel: 'mapa_pdf',
      fontes: { realizado: 'mapa_pdf', itens: 'bi_xlsx', pct_real_obj: 'mapa_pdf' },
      premio_aceito: 130000,
      sparkline: [95000, 110000, 130000],
      status: 'normal',
    },
    {
      corretor_id: 'corr-beta',
      chave_origem: 'BETA SEGUROS FICTICIA',
      nome: 'Beta Seguros Fictícia',
      documento_mascarado: '22.***.***/0001-**',
      vinculado: true,
      tem_pel: true,
      auto: 120000,
      residencial: 30000,
      demais_re: 15000,
      total: 165000,
      itens: 115,
      pct_real_obj: 94.0,
      pct_obj_grupo_bi: 28.4,
      fonte_pel: 'bi_xlsx',
      fontes: { realizado: 'bi_xlsx', itens: 'bi_xlsx', pct_obj_grupo_bi: 'bi_xlsx' },
      premio_aceito: 80000,
      sparkline: [85000, 82000, 80000],
      status: 'normal',
    },
    {
      corretor_id: null,
      chave_origem: 'PENDENTE FICTICIA',
      nome: 'Pendente Fictícia Sem Vínculo',
      documento_mascarado: null,
      vinculado: false,
      tem_pel: true,
      auto: -15000,
      residencial: 0,
      demais_re: 0,
      total: -15000,
      itens: -5,
      pct_real_obj: null,
      pct_obj_grupo_bi: null,
      fonte_pel: 'mapa_pdf',
      fontes: { realizado: 'mapa_pdf', itens: 'mapa_pdf' },
      premio_aceito: null,
      sparkline: [],
      status: 'nao_vinculada',
    },
  ],
};

export const FICHA_CORRETORA_FIXTURE: FichaCorretoraProducao = {
  corretor_id: 'corr-alpha',
  nome: 'Alpha Corretora Fictícia Ltda',
  documento: '11.***.***/0001-**',
  posicao_ranking: 1,
  total_ranking: 12,
  referencia: '2026-11-25',
  fonte_pel: 'mapa_pdf',
  tem_pel: true,
  tem_pa: true,
  kpis: {
    realizado_mes: 330000,
    realizado_ano: 3100000,
    itens_mes: 210,
    itens_ano: 2150,
    pct_real_obj_mes: 118.2,
    pct_real_obj_ano: 109.5,
    premio_aceito_atual: 130000,
    competencia_pa_atual: '2026-10-01',
    premio_aceito_acumulado: 1240000,
    total_competencias_pa: 10,
  },
  por_produto: [
    {
      produto: 'auto',
      mes: 220000,
      ano: 2100000,
      fonte: 'mapa_pdf',
      fonte_mes: 'mapa_pdf',
      fonte_ano: 'mapa_pdf',
    },
    {
      produto: 'residencial',
      mes: null,
      ano: 620000,
      fonte: 'bi_xlsx',
      fonte_mes: null,
      fonte_ano: 'bi_xlsx',
    },
    {
      produto: 'demais_re',
      mes: 45000,
      ano: 380000,
      fonte: 'mapa_pdf',
      fonte_mes: 'mapa_pdf',
      fonte_ano: 'mapa_pdf',
    },
  ],
};

export const PARCELAS_FIXTURE: ConsultaParcelasResponse = {
  total: 2,
  pagina: 1,
  por_pagina: 50,
  resumo: {
    parcelas: 2,
    apolices: 2,
    premio_total: 4250.5,
  },
  itens: [
    {
      id: 101,
      apolice: '000987654',
      item: '1',
      endosso: '0',
      ramo: 'AUT',
      ramo_interno: '531',
      parcela: '1',
      segurado_nome: 'SEGURADO-MARCADOR-TESTE',
      premio: 2500.0,
    },
    {
      id: 102,
      apolice: '000987655',
      item: '1',
      endosso: '0',
      ramo: 'RE',
      ramo_interno: '114',
      parcela: '2',
      segurado_nome: 'Segurado Fictício Dois',
      premio: 1750.5,
    },
  ],
};

export const COMPARATIVO_FIXTURE: ComparativoProducao = {
  referencia: '2026-11-25',
  ano_anterior: 2025,
  ano_atual: 2026,
  modo: 'proporcional',
  permite_ano_cheio: true,
  usa_crescimento_oficial: true,
  base_fonte: 'crescimento_oficial',
  base_referencia: null,
  fator_estimativa: null,
  nota_metodo: 'Mesmo período: base 2025 calculada pelo % de crescimento oficial do Mapa.',
  escopo: 'grupo',
  contagens: {
    cresceu: 1,
    caiu: 1,
    nova: 0,
    parou: 0,
    indisponivel: 1,
  },
  kpis: {
    realizado_atual: 4800000,
    realizado_atual_fonte: 'grupo',
    realizado_base: 4100000,
    variacao_pct: 17.1,
    variacao_fonte: 'grupo',
    variacao_estimada: false,
    comparaveis_atual: 4700000,
    comparaveis_base: 4100000,
    comparaveis_variacao_pct: 14.6,
    comparaveis_qtd: 2,
    realizado_ano_anterior_cheio: 4500000,
    pct_atingido_ano_anterior: 106.7,
    realizado_mes_atual: 480000,
    variacao_mes_pct: 9.4,
    itens_atual: 3200,
    itens_base: 2900,
    variacao_itens_pct: 10.3,
    pct_real_obj_atual: 112.0,
    pct_real_obj_mes: 115.4,
    pct_real_obj_anterior: 101.2,
  },
  por_produto: [
    { produto: 'auto', valor_base: 2800000, valor_atual: 3300000, variacao_pct: 17.9, fonte: 'comparaveis' },
    { produto: 'residencial', valor_base: 800000, valor_atual: 950000, variacao_pct: 18.8, fonte: 'comparaveis' },
    { produto: 'demais_re', valor_base: 500000, valor_atual: 550000, variacao_pct: 10.0, fonte: 'comparaveis' },
  ],
  altas_quedas: [
    {
      corretor_id: 'corr-alpha',
      nome: 'Alpha Corretora Fictícia Ltda',
      valor_base: 2600000,
      valor_atual: 3100000,
      diferenca: 500000,
      variacao_pct: 19.2,
      base_estimada: false,
    },
    {
      corretor_id: 'corr-beta',
      nome: 'Beta Seguros Fictícia',
      valor_base: 1500000,
      valor_atual: 1400000,
      diferenca: -100000,
      variacao_pct: -6.7,
      base_estimada: true,
    },
  ],
  linhas: [
    {
      corretor_id: 'corr-alpha',
      chave_origem: 'ALPHA CORRETORA FICTICIA LTDA',
      nome: 'Alpha Corretora Fictícia Ltda',
      vinculado: true,
      valor_anterior_cheio: 2900000,
      valor_base: 2600000,
      valor_atual: 3100000,
      diferenca: 500000,
      variacao_pct: 19.2,
      itens_atual: 2150,
      base_estimada: false,
      base_indisponivel: false,
      status: 'cresceu',
    },
    {
      corretor_id: 'corr-beta',
      chave_origem: 'BETA SEGUROS FICTICIA',
      nome: 'Beta Seguros Fictícia',
      vinculado: true,
      valor_anterior_cheio: 1600000,
      valor_base: 1500000,
      valor_atual: 1400000,
      diferenca: -100000,
      variacao_pct: -6.7,
      itens_atual: 950,
      base_estimada: true,
      base_indisponivel: false,
      status: 'caiu',
    },
    {
      corretor_id: 'corr-gama',
      chave_origem: 'GAMA CORRETORA FICTICIA',
      nome: 'Gama Corretora Fictícia',
      vinculado: true,
      valor_anterior_cheio: null,
      valor_base: null,
      valor_atual: -15000,
      diferenca: null,
      variacao_pct: null,
      itens_atual: -5,
      base_estimada: false,
      base_indisponivel: true,
      status: null,
    },
  ],
};

export const PREVIA_DIVERGENTE_FIXTURE: PreviaImportacao = {
  id: 'imp-prev-1',
  fonte: 'mapa_pdf',
  referencia: '2026-11-25',
  arquivo_nome: 'Mapa_Producao_Ficticio.pdf',
  arquivo_bytes: 245760,
  contagens: { corretoras: 3, linhas: 12, parcelas: 0 },
  soma: 480000,
  total_confere: [
    {
      periodo: 'mes',
      produto: 'total',
      soma_corretores: 480000,
      total_grupo: 485000,
      confere: false,
    },
    {
      periodo: 'ano',
      produto: 'total',
      soma_corretores: 4800000,
      total_grupo: 4800000,
      confere: true,
    },
  ],
  estrutura_completa: true,
  substitui: {
    id: 'imp-ativo-antigo',
    referencia: '2026-11-25',
    importado_em: '2026-11-24T15:00:00Z',
    arquivo_nome: 'Mapa_Anterior.pdf',
  },
  expira_em: '2026-12-01T18:00:00Z',
  nao_vinculados: [
    {
      linha_origem: 7,
      chave_origem: 'DELTA CORRETORA FICTICIA',
      nome_origem: 'Delta Corretora Fictícia',
      documento: null,
      motivo: 'Prefixo de 32 caracteres ambíguo',
      candidatos: [{ corretor_id: 'corr-alpha', nome: 'Alpha Corretora Fictícia Ltda' }],
    },
  ],
  duplicatas: 0,
  avisos: ['De-para em conflito para 1 ocorrência'],
};

export const HISTORICO_FIXTURE: ListaImportacoes = {
  total: 2,
  pagina: 1,
  por_pagina: 25,
  itens: [
    {
      id: 'imp-hist-1',
      fonte: 'mapa_pdf',
      referencia: '2026-11-25',
      situacao: 'ativo',
      arquivo_nome: 'Mapa_2026_11_25.pdf',
      arquivo_bytes: 245760,
      importado_por_nome: 'Helena Gestora',
      importado_em: '2026-11-25T18:00:00Z',
      confirmado_em: '2026-11-25T18:01:00Z',
      forcar_motivo: 'Diferença de centavos validada com a assessoria',
      resumo: { corretoras: 3, linhas: 12, parcelas: 0, soma: 480000 },
    },
    {
      id: 'imp-hist-2',
      fonte: 'premio_aceito_xls',
      referencia: '2026-10-01',
      situacao: 'ativo',
      arquivo_nome: 'PremioAceito_2026-10.xls',
      arquivo_bytes: 184320,
      importado_por_nome: 'Eva Administrativa',
      importado_em: '2026-11-02T10:00:00Z',
      confirmado_em: '2026-11-02T10:02:00Z',
      forcar_motivo: null,
      resumo: { corretoras: 3, linhas: 148, parcelas: 148, soma: 210000 },
    },
  ],
};

export const PREVIA_BI_SEM_REF_FIXTURE: PreviaImportacao = {
  id: 'imp-prev-bi-1',
  fonte: 'bi_xlsx',
  referencia: null,
  arquivo_nome: 'Export_BI_Ficticio.xlsx',
  arquivo_bytes: 98304,
  contagens: { corretoras: 3, linhas: 6, parcelas: 0 },
  soma: 480000,
  total_confere: [
    {
      periodo: 'ano',
      produto: 'total',
      soma_corretores: 480000,
      total_grupo: 480000,
      confere: true,
    },
  ],
  estrutura_completa: true,
  substitui: null,
  expira_em: '2026-12-01T18:00:00Z',
  nao_vinculados: [],
  duplicatas: 0,
  avisos: [],
};

export const PREVIA_BI_COM_SUBSTITUI_FIXTURE: PreviaImportacao = {
  ...PREVIA_BI_SEM_REF_FIXTURE,
  id: 'imp-prev-bi-2',
  referencia: '2026-11-25',
  substitui: {
    id: 'imp-bi-ativo-1',
    referencia: '2026-11-25',
    importado_em: '2026-11-24T12:00:00Z',
    arquivo_nome: 'Export_BI_Anterior.xlsx',
  },
};

export const NAO_VINCULADOS_FIXTURE: NaoVinculadoItem[] = [
  {
    chave_origem: 'DELTA CORRETORA FICTICIA',
    linha_origem: 7,
    nome_origem: 'Delta Corretora Fictícia',
    documento: null,
    realizado_ano: 125000,
    premio_pa: null,
  },
  {
    chave_origem: 'pa:19',
    linha_origem: 19,
    nome_origem: 'Corretora não vinculada',
    documento: '11.***.***/0001-**',
    realizado_ano: null,
    premio_pa: 18450.75,
  },
];

export const VINCULOS_FIXTURE: VinculoProducao[] = [
  {
    chave_origem: 'ALPHA CORRETORA FICTICIA LTDA',
    corretor_id: 'corr-alpha',
    corretor_nome: 'Alpha Corretora Fictícia Ltda',
    criado_em: '2026-11-20T14:30:00Z',
  },
];

export const RAMOS_INTERNOS_FIXTURE: RamoInternoItem[] = [
  { codigo: 114, produto: 'residencial' },
  { codigo: 531, produto: 'auto' },
];
