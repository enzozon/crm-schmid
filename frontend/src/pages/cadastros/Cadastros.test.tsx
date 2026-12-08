import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from '../../App';

// Só dados fictícios.
const PEDIDO_ID = 'aaaaaaaa-0000-4000-8000-000000000001';
const PAR_ANALISE = 'bbbbbbbb-0000-4000-8000-000000000001';
const PAR_INDET = 'bbbbbbbb-0000-4000-8000-000000000002';

type Papel = 'gestor' | 'administrativo' | 'comercial';

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function par(id: string, seguradora: string, status: string) {
  return {
    id,
    pedido_id: PEDIDO_ID,
    seguradora,
    cnpj: '11444777000161',
    status,
    responsavel_id: null,
    protocolo_seguradora: null,
    corretor_avisado_em: null,
    corretor_avisado_obs: null,
    criado_em: '2026-12-01T12:00:00Z',
    atualizado_em: '2026-12-02T12:00:00Z',
    historico: [
      {
        id: 1,
        par_id: id,
        de: null,
        para: 'pendente',
        usuario_id: null,
        origem: 'portal',
        observacao: null,
        criado_em: '2026-12-01T12:00:00Z',
      },
    ],
  };
}

function pedido(papel: Papel) {
  const interno = papel !== 'comercial';
  return {
    id: PEDIDO_ID,
    protocolo: 'CAD-2026-0001',
    cnpj: '11444777000161',
    razao_social: 'CORRETORA FICTÍCIA DE TESTE LTDA',
    susep: '202012345',
    cep: '29000000',
    logradouro: 'Rua Exemplo',
    numero: '100',
    complemento: null,
    bairro: 'Centro',
    cidade: 'Vitória',
    uf: 'ES',
    contato_nome: 'Fulano de Teste',
    email: 'contato@exemplo.test',
    telefone: '27900000000',
    whatsapp: null,
    multicalculo: [],
    foco: ['auto'],
    producao_ano: null,
    simples: true,
    aliquota_iss: null,
    inscricao_municipal: null,
    origem: 'portal',
    duplicado_de: null,
    autopreenchimento_falhou: false,
    requisitos_versao: {},
    corretor_id: null,
    responsavel_id: null,
    token_expira_em: null,
    token_revogado_em: null,
    criado_em: '2026-12-01T12:00:00Z',
    pares: [par(PAR_ANALISE, 'excelsior', 'em_analise'), par(PAR_INDET, 'axa', 'envio_indeterminado')],
    aceite: interno
      ? {
          id: 'cccccccc-0000-4000-8000-000000000001',
          termo_versao: 'v1',
          itens: [],
          texto_sha256: 'x'.repeat(64),
          seguradoras_ciencia: ['excelsior'],
          aceito_em: '2026-12-01T12:00:00Z',
        }
      : null,
    documentos: interno
      ? [
          {
            id: 'dddddddd-0000-4000-8000-000000000001',
            tipo: 'contrato_social',
            mime: 'application/pdf',
            tamanho: 204800,
            sha256: 'y'.repeat(64),
            situacao: 'ok',
            excluir_em: null,
            criado_em: '2026-12-01T12:00:00Z',
          },
        ]
      : null,
  };
}

const CONFIG = [
  {
    seguradora: 'excelsior',
    requisitos: { campos: ['susep'], documentos: [{ tipo: 'contrato_social', max: 1 }] },
    versao: 3,
    disparo_automatico: false,
    envio_real_ativo: false,
  },
];

interface Opcoes {
  papel: Papel;
  /** Substitui a resposta do GET do pedido. */
  detalhe?: () => Response;
  status?: (body: unknown) => Response;
  aviso?: (body: unknown) => Response;
  bancarios?: () => Response;
  salvarConfig?: () => Response;
  extracoes?: () => Response;
  revisar?: () => Response;
  previa?: () => Response;
  robo?: () => Response;
  finalizacao?: () => Response;
  canario?: unknown;
  confirmar?: () => Response;
  reconciliar?: () => Response;
}

function mockApi({
  papel,
  detalhe,
  status,
  aviso,
  bancarios,
  salvarConfig,
  extracoes,
  revisar,
  previa,
  robo,
  finalizacao,
  canario,
  confirmar,
  reconciliar,
}: Opcoes) {
  return vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const url = typeof input === 'string' ? input : input.toString();
    const method = init?.method ?? 'GET';
    if (url.endsWith('/auth/me')) {
      return json({ id: 'u-1', nome: 'Pessoa Teste', email: 'pessoa@exemplo.test', papel });
    }
    if (url.includes('/cadastros/pares?')) {
      return json({
        itens: [
          {
            par_id: PAR_ANALISE,
            pedido_id: PEDIDO_ID,
            protocolo: 'CAD-2026-0001',
            cnpj: '11444777000161',
            razao_social: 'CORRETORA FICTÍCIA DE TESTE LTDA',
            seguradora: 'excelsior',
            status: 'em_analise',
            atualizado_em: '2026-12-02T12:00:00Z',
            corretor_avisado_em: null,
            duplicado: true,
          },
        ],
        total: 1,
      });
    }
    if (url.endsWith('/previa') && method === 'GET') {
      return previa ? previa() : json(null);
    }
    if (url.endsWith('/finalizacao') && method === 'GET') {
      return finalizacao ? finalizacao() : json(null);
    }
    if (url.includes('/cadastros/robo/canario')) {
      return json(
        canario ?? {
          seguradora: 'excelsior',
          saudavel: true,
          ultima_execucao: {
            situacao: 'ok',
            etapa1_ok: true,
            fixtures_ok: true,
            seletores_falhos: [],
            executado_em: '2026-12-08T11:00:00Z',
          },
        },
      );
    }
    if (url.endsWith('/robo/confirmar') && method === 'POST') {
      return confirmar ? confirmar() : json({}, 500);
    }
    if (url.endsWith('/reconciliar') && method === 'POST') {
      return reconciliar ? reconciliar() : json({}, 500);
    }
    if (url.endsWith('/robo') && method === 'PUT') {
      return json({ seguradora: 'excelsior', versao: 3, envio_real_ativo: false, execucoes_canceladas: 2 });
    }
    if (url.endsWith('/robo') && method === 'POST') {
      return robo ? robo() : json({}, 500);
    }
    if (url.endsWith(`/cadastros/pedidos/${PEDIDO_ID}/extracoes`)) {
      return extracoes ? extracoes() : json([]);
    }
    if (url.includes('/cadastros/extracoes/') && method === 'POST') {
      return revisar ? revisar() : json({}, 500);
    }
    if (url.endsWith(`/cadastros/pedidos/${PEDIDO_ID}/bancarios`)) {
      return bancarios ? bancarios() : json({}, 500);
    }
    if (url.endsWith(`/cadastros/pedidos/${PEDIDO_ID}`)) {
      return detalhe ? detalhe() : json(pedido(papel));
    }
    if (url.includes('/aviso') && method === 'POST') {
      return aviso ? aviso(JSON.parse(String(init?.body))) : json({}, 500);
    }
    if (url.includes('/status') && method === 'POST') {
      return status ? status(JSON.parse(String(init?.body))) : json({}, 500);
    }
    if (url.endsWith('/cadastros/config') && method === 'GET') {
      const base = papel === 'gestor' ? CONFIG.map((c) => ({ ...c, valores_fixos: { origem: 'Google' } })) : CONFIG;
      return json(base);
    }
    if (url.includes('/cadastros/config/') && method === 'PUT') {
      return salvarConfig ? salvarConfig() : json({ versao: 4 });
    }
    return new Response(null, { status: 404 });
  });
}

function renderPedido(opcoes: Opcoes) {
  window.history.replaceState(null, '', `/cadastros/pedidos/${PEDIDO_ID}`);
  const spy = mockApi(opcoes);
  render(<App />);
  return spy;
}

async function abrirPedido(opcoes: Opcoes) {
  const spy = renderPedido(opcoes);
  await screen.findByRole('heading', { name: 'CORRETORA FICTÍCIA DE TESTE LTDA' });
  return spy;
}

function cardDe(nome: string): HTMLElement {
  return screen.getByRole('heading', { name: nome, level: 3 }).closest('section')!;
}

describe('Cadastros — telas internas (spec 017d)', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('lista pares com filtros, selo de duplicado e link no menu', async () => {
    window.history.replaceState(null, '', '/cadastros');
    const spy = mockApi({ papel: 'comercial' });
    render(<App />);

    expect(await screen.findByRole('heading', { name: 'Pedidos recebidos' })).toBeInTheDocument();
    expect(await screen.findByText('CORRETORA FICTÍCIA DE TESTE LTDA')).toBeInTheDocument();
    expect(screen.getByText('Duplicado — revisar')).toBeInTheDocument();
    expect(screen.getByText('11.444.777/0001-61')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Cadastros' })).toHaveAttribute('aria-current', 'page');

    fireEvent.change(screen.getByLabelText('Status'), { target: { value: 'pendente' } });
    await waitFor(() =>
      expect(
        spy.mock.calls.some(([u]) => String(u).includes('status=pendente') && String(u).includes('pagina=1')),
      ).toBe(true),
    );
  });

  it('comercial não vê dados bancários, ações nem aceite', async () => {
    await abrirPedido({ papel: 'comercial' });
    expect(screen.queryByRole('button', { name: /dados bancários/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Mudar status' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Registrar aviso' })).not.toBeInTheDocument();
    expect(screen.getByText(/visíveis só para gestor e administrativo/)).toBeInTheDocument();
  });

  it('oferece só as transições válidas para o par em análise', async () => {
    await abrirPedido({ papel: 'gestor' });
    expect(screen.getByText('contrato_social')).toBeInTheDocument();

    fireEvent.click(within(cardDe('Excelsior')).getByRole('button', { name: 'Mudar status' }));
    const dialogo = await screen.findByRole('dialog');
    const opcoes = within(dialogo)
      .getAllByRole('radio')
      .map((r) => (r as HTMLInputElement).value);
    expect(opcoes).toEqual(['documentacao_incompleta', 'pronto_para_envio', 'recusado', 'cancelado']);
  });

  it('envio indeterminado exige observação e só volta para pronto para envio', async () => {
    const spy = await abrirPedido({ papel: 'administrativo', status: () => json({}, 500) });
    fireEvent.click(within(cardDe('AXA')).getByRole('button', { name: 'Mudar status' }));
    const dialogo = await screen.findByRole('dialog');
    const radios = within(dialogo).getAllByRole('radio');
    expect(radios.map((r) => (r as HTMLInputElement).value)).toEqual(['pronto_para_envio']);

    fireEvent.click(radios[0]!);
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Confirmar' }));
    expect(await within(dialogo).findByRole('alert')).toHaveTextContent(/o que foi visto/);
    expect(spy.mock.calls.some(([u]) => String(u).includes('/status'))).toBe(false);
  });

  it('409 mostra conflito e recarrega o pedido', async () => {
    const spy = await abrirPedido({
      papel: 'gestor',
      status: () => json({ codigo: 'transicao_invalida' }, 409),
    });
    const leiturasAntes = spy.mock.calls.filter(([u]) => String(u).endsWith(`/pedidos/${PEDIDO_ID}`)).length;

    fireEvent.click(within(cardDe('Excelsior')).getByRole('button', { name: 'Mudar status' }));
    const dialogo = await screen.findByRole('dialog');
    fireEvent.click(within(dialogo).getByRole('radio', { name: 'Pronto para envio' }));
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Confirmar' }));

    expect(await within(dialogo).findByRole('alert')).toHaveTextContent(/status mudou/);
    await waitFor(() =>
      expect(
        spy.mock.calls.filter(([u]) => String(u).endsWith(`/pedidos/${PEDIDO_ID}`)).length,
      ).toBeGreaterThan(leiturasAntes),
    );
  });

  it('403 ao mudar status mostra sem permissão', async () => {
    await abrirPedido({ papel: 'administrativo', status: () => json({ detail: 'Sem permissão' }, 403) });
    fireEvent.click(within(cardDe('Excelsior')).getByRole('button', { name: 'Mudar status' }));
    const dialogo = await screen.findByRole('dialog');
    fireEvent.click(within(dialogo).getByRole('radio', { name: 'Recusado' }));
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Confirmar' }));
    expect(await within(dialogo).findByRole('alert')).toHaveTextContent(/não tem permissão/);
  });

  it('dados bancários só são lidos depois de confirmar o aviso de auditoria', async () => {
    const bancarios = vi.fn(() =>
      json({ banco_codigo: '001', agencia: '0000', conta: '12345', digito: '6', pix_tipo: null, pix_chave: null }),
    );
    await abrirPedido({ papel: 'administrativo', bancarios });
    fireEvent.click(screen.getByRole('button', { name: 'Ver dados bancários' }));
    const dialogo = await screen.findByRole('dialog');
    expect(within(dialogo).getByText(/fica registrada na auditoria/)).toBeInTheDocument();
    expect(bancarios).not.toHaveBeenCalled();

    fireEvent.click(within(dialogo).getByRole('button', { name: 'Ver dados e registrar leitura' }));
    expect(await within(dialogo).findByText('12345')).toBeInTheDocument();
    expect(bancarios).toHaveBeenCalledTimes(1);
  });

  it('configuração: comercial só lê; gestor edita e vê valores fixos', async () => {
    window.history.replaceState(null, '', '/cadastros/configuracao');
    mockApi({ papel: 'comercial' });
    const { unmount } = render(<App />);
    expect(await screen.findByRole('heading', { name: 'Excelsior' })).toBeInTheDocument();
    expect(screen.getByText('Versão 3')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Editar' })).not.toBeInTheDocument();
    expect(screen.queryByText('Valores fixos')).not.toBeInTheDocument();
    unmount();
    vi.restoreAllMocks();

    window.history.replaceState(null, '', '/cadastros/configuracao');
    mockApi({ papel: 'gestor', salvarConfig: () => json({ detail: 'Sem permissão' }, 403) });
    render(<App />);
    expect(await screen.findByText('Valores fixos')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Editar' }));
    fireEvent.click(screen.getByRole('button', { name: 'Salvar nova versão' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/não tem permissão/);
  });

  it('configuração recusa JSON inválido sem chamar a API', async () => {
    window.history.replaceState(null, '', '/cadastros/configuracao');
    const spy = mockApi({ papel: 'gestor' });
    render(<App />);
    fireEvent.click(await screen.findByRole('button', { name: 'Editar' }));
    fireEvent.change(screen.getByLabelText('Requisitos (JSON)'), { target: { value: '[1' } });
    fireEvent.click(screen.getByRole('button', { name: 'Salvar nova versão' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/objeto JSON válido/);
    expect(screen.getByLabelText('Requisitos (JSON)')).toHaveAttribute('aria-invalid', 'true');
    expect(spy.mock.calls.some(([, init]) => init?.method === 'PUT')).toBe(false);
  });

  it('404 no detalhe mostra não encontrado com link para a lista', async () => {
    renderPedido({ papel: 'gestor', detalhe: () => json({ detail: 'Não encontrado' }, 404) });
    expect(await screen.findByRole('heading', { name: 'Pedido não encontrado' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Pedidos recebidos' })).toHaveAttribute('href', '/cadastros');
  });

  it('401 no detalhe leva para /entrar', async () => {
    renderPedido({ papel: 'gestor', detalhe: () => json({ detail: 'Sessão expirada' }, 401) });
    await waitFor(() => expect(window.location.pathname).toBe('/entrar'));
  });

  it('par em status final não oferece "Mudar status"', async () => {
    const base = pedido('gestor');
    await abrirPedido({
      papel: 'gestor',
      detalhe: () => json({ ...base, pares: [par(PAR_ANALISE, 'excelsior', 'concluido')] }),
    });
    const card = cardDe('Excelsior');
    expect(within(card).queryByRole('button', { name: 'Mudar status' })).not.toBeInTheDocument();
    expect(within(card).getByRole('button', { name: 'Registrar aviso' })).toBeInTheDocument();
  });

  it('registra o aviso ao corretor e fecha o diálogo', async () => {
    const aviso = vi.fn<(body: unknown) => Response>(() => json(par(PAR_ANALISE, 'excelsior', 'em_analise')));
    await abrirPedido({ papel: 'administrativo', aviso });
    fireEvent.click(within(cardDe('Excelsior')).getByRole('button', { name: 'Registrar aviso' }));
    const dialogo = await screen.findByRole('dialog');
    fireEvent.change(within(dialogo).getByLabelText('Observação (opcional)'), {
      target: { value: 'Avisado por telefone' },
    });
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Registrar aviso' }));

    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(aviso).toHaveBeenCalledTimes(1);
    const corpo = aviso.mock.calls[0]![0] as { em: string; observacao: string };
    expect(corpo.observacao).toBe('Avisado por telefone');
    expect(Number.isNaN(Date.parse(corpo.em))).toBe(false);
  });

  it('422 no aviso aponta o campo sem repetir o valor', async () => {
    await abrirPedido({ papel: 'gestor', aviso: () => json({ detail: { campo: 'em' } }, 422) });
    fireEvent.click(within(cardDe('Excelsior')).getByRole('button', { name: 'Registrar aviso' }));
    const dialogo = await screen.findByRole('dialog');
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Registrar aviso' }));

    expect(await within(dialogo).findByRole('alert')).toHaveTextContent('O campo “Avisado em” está inválido');
    const campo = within(dialogo).getByLabelText('Avisado em');
    expect(campo).toHaveAttribute('aria-invalid', 'true');
    expect(campo).toHaveFocus();
  });

  it('422 na configuração aponta valores fixos', async () => {
    window.history.replaceState(null, '', '/cadastros/configuracao');
    mockApi({ papel: 'gestor', salvarConfig: () => json({ detail: { campo: 'valores_fixos' } }, 422) });
    render(<App />);
    fireEvent.click(await screen.findByRole('button', { name: 'Editar' }));
    fireEvent.click(screen.getByRole('button', { name: 'Salvar nova versão' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('O campo “Valores fixos (JSON)” está inválido');
    const campo = screen.getByLabelText('Valores fixos (JSON)');
    expect(campo).toHaveAttribute('aria-invalid', 'true');
    expect(campo).toHaveFocus();
  });

  it('fechar os dados bancários devolve o foco e descarta os dados', async () => {
    const bancarios = vi.fn(() =>
      json({ banco_codigo: '001', agencia: '0000', conta: '12345', digito: '6', pix_tipo: null, pix_chave: null }),
    );
    await abrirPedido({ papel: 'gestor', bancarios });
    const botao = screen.getByRole('button', { name: 'Ver dados bancários' });
    botao.focus();
    fireEvent.click(botao);
    let dialogo = await screen.findByRole('dialog');
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Ver dados e registrar leitura' }));
    expect(await within(dialogo).findByText('12345')).toBeInTheDocument();

    // O polyfill do jsdom não move o foco: simula o foco dentro do diálogo antes de fechar.
    const fechar = within(dialogo).getByRole('button', { name: 'Fechar' });
    fechar.focus();
    fireEvent.click(fechar);
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(botao).toHaveFocus();
    expect(screen.queryByText('12345')).not.toBeInTheDocument();

    fireEvent.click(botao);
    dialogo = await screen.findByRole('dialog');
    expect(within(dialogo).queryByText('12345')).not.toBeInTheDocument();
    expect(within(dialogo).getByText(/fica registrada na auditoria/)).toBeInTheDocument();
  });
});

const EXTRACAO = {
  id: 'cccccccc-0000-4000-8000-000000000001',
  documento_id: 'dddddddd-0000-4000-8000-000000000001',
  tipo: 'contrato_social',
  situacao: 'concluida',
  motivo: null,
  modelo: 'claude-sonnet-5-5',
  campos: [
    { campo: 'pix_chave', valor: 'outro@exemplo.com', confianca: 0.92, trecho: 'PIX: outro@exemplo.com' },
    { campo: 'whatsapp', valor: '(27) 90000-0000', confianca: 0.8, trecho: 'WhatsApp (27) 90000-0000' },
  ],
  divergencias: [{ campo: 'pix_chave', motivo: 'diferente' }],
  revisado_por_nome: null,
  revisado_em: null,
  criado_em: '2026-12-08T10:00:00Z',
};

describe('Cadastros — conferência por IA (spec 017h)', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('mostra campos, confiança e divergência destacada e marca revisado', async () => {
    const spy = await abrirPedido({
      papel: 'administrativo',
      extracoes: () => json([EXTRACAO]),
      revisar: () =>
        json({ ...EXTRACAO, revisado_por_nome: 'Pessoa Teste', revisado_em: '2026-12-08T11:00:00Z' }),
    });
    const secao = (await screen.findByRole('heading', { name: 'Conferência por IA' })).closest(
      'section',
    )!;
    const linhaPix = (await within(secao).findByRole('rowheader', { name: 'Chave PIX' })).closest('tr')!;
    expect(linhaPix).toHaveAttribute('data-divergente', 'sim');
    expect(within(linhaPix).getByText('Diferente do digitado')).toBeInTheDocument();
    expect(within(linhaPix).getByText('92%')).toBeInTheDocument();
    const linhaZap = within(secao).getByRole('rowheader', { name: 'WhatsApp' }).closest('tr')!;
    expect(linhaZap).not.toHaveAttribute('data-divergente');
    expect(within(linhaZap).getByText('Confere')).toBeInTheDocument();

    fireEvent.click(within(secao).getByRole('button', { name: 'Marcar revisado' }));
    expect(await within(secao).findByText(/Revisado por Pessoa Teste/)).toBeInTheDocument();
    expect(within(secao).queryByRole('button', { name: 'Marcar revisado' })).toBeNull();
    expect(
      spy.mock.calls.some(
        ([url, init]) => String(url).endsWith(`/cadastros/extracoes/${EXTRACAO.id}/revisar`) && init?.method === 'POST',
      ),
    ).toBe(true);
  });

  it('explica a revisão manual por teto do orçamento', async () => {
    await abrirPedido({
      papel: 'gestor',
      extracoes: () => json([{ ...EXTRACAO, situacao: 'revisao_manual', motivo: 'teto', campos: [], divergencias: [] }]),
    });
    expect(await screen.findByText(/orçamento mensal da IA esgotado/)).toBeInTheDocument();
    expect(screen.getByText('Revisão manual')).toBeInTheDocument();
  });

  it('comercial não vê a seção nem chama a API de extrações', async () => {
    const spy = await abrirPedido({ papel: 'comercial', extracoes: () => json([EXTRACAO]) });
    expect(screen.queryByRole('heading', { name: 'Conferência por IA' })).toBeNull();
    expect(spy.mock.calls.some(([url]) => String(url).includes('/extracoes'))).toBe(false);
  });
});

const EXECUCAO = {
  id: 'eeeeeeee-0000-4000-8000-000000000001',
  etapa: 'preparar',
  situacao: 'previa_pronta',
  motivo: null,
  previa: [
    { etapa: 1, campo: 'cnpj', valor: '11444777000161' },
    { etapa: 2, campo: 'pix_chave', valor: 'p•••@exemplo.com' },
    { etapa: 2, campo: 'seguradoras_site', valor: ['Porto'] },
    { etapa: 3, campo: 'termos', valor: true },
  ],
  previa_sha256: 'ab'.repeat(32),
  config_versao: 3,
  expira_em: '2026-12-09T10:00:00Z',
  expirada: false,
  invalidada: false,
  pedido_por_nome: 'Pessoa Teste',
  criado_em: '2026-12-08T10:00:00Z',
  concluido_em: '2026-12-08T10:01:00Z',
};

function pronto(papel: Papel) {
  return () => json({ ...pedido(papel), pares: [par(PAR_ANALISE, 'excelsior', 'pronto_para_envio')] });
}

describe('Cadastros — robô Excelsior (spec 017i)', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('dispara o preparo e mostra o par na fila', async () => {
    let disparado = false;
    const spy = await abrirPedido({
      papel: 'administrativo',
      detalhe: pronto('administrativo'),
      robo: () => {
        disparado = true;
        return json({ id: EXECUCAO.id }, 201);
      },
      previa: () =>
        json(disparado ? { ...EXECUCAO, situacao: 'pendente', previa: null, previa_sha256: null } : null),
    });
    fireEvent.click(await screen.findByRole('button', { name: 'Disparar (preparar)' }));
    expect(await screen.findByText('Na fila')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Disparar (preparar)' })).toBeNull();
    expect(
      spy.mock.calls.some(([url, init]) => String(url).endsWith(`/pares/${PAR_ANALISE}/robo`) && init?.method === 'POST'),
    ).toBe(true);
  });

  it('mostra a prévia como será enviada, sem botão de finalizar', async () => {
    await abrirPedido({ papel: 'gestor', detalhe: pronto('gestor'), previa: () => json(EXECUCAO) });
    expect(await screen.findByText('Prévia pronta')).toBeInTheDocument();
    const linha = screen.getByRole('rowheader', { name: 'pix_chave' }).closest('tr')!;
    expect(within(linha).getByText('p•••@exemplo.com')).toBeInTheDocument();
    expect(screen.getByText('Porto')).toBeInTheDocument();
    expect(screen.getByText(/parou antes de "Finalizar"/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /finalizar/i })).toBeNull();
  });

  it('avisa quando a prévia foi invalidada por mudança nos dados', async () => {
    await abrirPedido({ papel: 'gestor', previa: () => json({ ...EXECUCAO, invalidada: true }) });
    expect(await screen.findByText(/Os dados mudaram depois da prévia/)).toBeInTheDocument();
  });

  it('CNPJ já cadastrado aparece para conferir', async () => {
    await abrirPedido({
      papel: 'gestor',
      previa: () => json({ ...EXECUCAO, situacao: 'ja_cadastrado', motivo: 'ja_cadastrado', previa: null }),
    });
    expect(await screen.findByText('Já cadastrado — conferir')).toBeInTheDocument();
  });

  it('409 sem aceite explica o bloqueio', async () => {
    await abrirPedido({
      papel: 'gestor',
      detalhe: pronto('gestor'),
      robo: () => json({ detail: 'sem_aceite' }, 409),
    });
    fireEvent.click(await screen.findByRole('button', { name: 'Disparar (preparar)' }));
    expect(await screen.findByText(/não tem aceite com a Ciência da Excelsior/)).toBeInTheDocument();
  });

  it('comercial não vê o robô nem chama a prévia', async () => {
    const spy = await abrirPedido({ papel: 'comercial', detalhe: pronto('comercial'), previa: () => json(EXECUCAO) });
    expect(screen.queryByText('Robô Excelsior')).toBeNull();
    expect(spy.mock.calls.some(([url]) => String(url).includes('/previa'))).toBe(false);
  });
});

const FINALIZACAO = {
  id: 'eeeeeeee-0000-4000-8000-000000000002',
  situacao: 'envio_indeterminado',
  motivo: 'sem_protocolo',
  aprovada_em: '2026-12-08T10:05:00Z',
  aprovada_por_nome: 'Pessoa Teste',
  intencao_clique_em: '2026-12-08T10:06:00Z',
  protocolo_seguradora: null,
  reconciliada_em: null,
  criado_em: '2026-12-08T10:05:00Z',
  concluido_em: '2026-12-08T10:07:00Z',
};

describe('Cadastros — confirmar envio e reconciliar (spec 017j)', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('gestor confirma o envio preso ao hash da prévia', async () => {
    const spy = await abrirPedido({
      papel: 'gestor',
      detalhe: pronto('gestor'),
      previa: () => json(EXECUCAO),
      confirmar: () => json({ execucao_id: FINALIZACAO.id }, 202),
    });
    fireEvent.click(await screen.findByRole('button', { name: 'Confirmar envio' }));
    const dialogo = await screen.findByRole('dialog');
    expect(within(dialogo).getByText('abababab')).toBeInTheDocument();
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Confirmar envio' }));
    await waitFor(() =>
      expect(
        spy.mock.calls.some(
          ([url, init]) =>
            String(url).endsWith(`/pares/${PAR_ANALISE}/robo/confirmar`) &&
            init?.method === 'POST' &&
            String(init.body).includes(EXECUCAO.previa_sha256),
        ),
      ).toBe(true),
    );
  });

  it('409 da confirmação explica o motivo', async () => {
    await abrirPedido({
      papel: 'gestor',
      detalhe: pronto('gestor'),
      previa: () => json(EXECUCAO),
      confirmar: () => json({ detail: 'envio_real_desligado' }, 409),
    });
    fireEvent.click(await screen.findByRole('button', { name: 'Confirmar envio' }));
    const dialogo = await screen.findByRole('dialog');
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Confirmar envio' }));
    expect(await within(dialogo).findByText(/envio real da Excelsior está desligado/)).toBeInTheDocument();
  });

  it('administrativo não vê "Confirmar envio"', async () => {
    await abrirPedido({ papel: 'administrativo', detalhe: pronto('administrativo'), previa: () => json(EXECUCAO) });
    expect(await screen.findByText('Prévia pronta')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Confirmar envio' })).toBeNull();
  });

  it('canário falhando bloqueia a confirmação e avisa', async () => {
    await abrirPedido({
      papel: 'gestor',
      detalhe: pronto('gestor'),
      previa: () => json(EXECUCAO),
      canario: { seguradora: 'excelsior', saudavel: false, ultima_execucao: null },
    });
    expect(await screen.findByText(/o canário ainda não rodou/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Confirmar envio' })).toBeNull();
  });

  it('gestor reconcilia o envio indeterminado com relato obrigatório', async () => {
    let enviado = '';
    await abrirPedido({
      papel: 'gestor',
      detalhe: () =>
        json({ ...pedido('gestor'), pares: [par(PAR_ANALISE, 'excelsior', 'envio_indeterminado')] }),
      finalizacao: () => json(FINALIZACAO),
      reconciliar: () => json({}, 200),
    });
    expect(await screen.findByText('Envio indeterminado')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Reconciliar' }));
    const dialogo = await screen.findByRole('dialog');
    fireEvent.click(within(dialogo).getByLabelText(/Não foi enviado/));
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Reconciliar' }));
    expect(await within(dialogo).findByText(/Descreva o que foi conferido/)).toBeInTheDocument();
    const spy = vi.mocked(globalThis.fetch);
    fireEvent.change(within(dialogo).getByLabelText('O que foi conferido na Excelsior'), {
      target: { value: 'Conferi no site: não chegou.' },
    });
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Reconciliar' }));
    await waitFor(() => {
      const chamada = spy.mock.calls.find(([url]) => String(url).endsWith('/reconciliar'));
      enviado = String(chamada?.[1]?.body ?? '');
      expect(enviado).toContain('pronto_para_envio');
    });
    expect(enviado).toContain('não chegou');
  });

  it('configuração: gestor desliga o envio real e vê as canceladas', async () => {
    window.history.replaceState(null, '', '/cadastros/configuracao');
    mockApi({ papel: 'gestor' });
    render(<App />);
    fireEvent.click(await screen.findByRole('button', { name: 'Ligar envio real' }));
    const dialogo = await screen.findByRole('dialog');
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Ligar' }));
    expect(await screen.findByText(/Envios cancelados na fila: 2/)).toBeInTheDocument();
  });

  it('configuração: comercial não vê o liga/desliga', async () => {
    window.history.replaceState(null, '', '/cadastros/configuracao');
    mockApi({ papel: 'comercial' });
    render(<App />);
    expect(await screen.findByRole('heading', { name: 'Excelsior' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /envio real/ })).toBeNull();
  });
});
