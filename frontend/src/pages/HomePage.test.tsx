import { act, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from '../App';

// Só dados fictícios.
function itemFicticio(n: number) {
  return {
    id: `aaaaaaaa-0000-4000-8000-00000000000${n}`,
    corretor_id: `bbbbbbbb-0000-4000-8000-00000000000${n}`,
    corretor_nome: `Corretora Fictícia ${n}`,
    etapa: 'ativo',
    motivo: 'Receita: BAIXADA',
    seguradoras: [],
    data_pedido: '2026-12-20',
    status: 'pendente',
    criado_por_nome: 'Gestora Fictícia',
    decidido_por_nome: null,
    decidido_em: null,
    motivo_decisao: null,
  };
}

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function mesAtualIso(): string {
  const hoje = new Date();
  return `${hoje.getFullYear()}-${String(hoje.getMonth() + 1).padStart(2, '0')}-01`;
}

function conferenciaFicticia(seguradoras: unknown[], valorTotal: string | null = '1284300.00') {
  return {
    mes: mesAtualIso(),
    percentual: null,
    conferido_em: null,
    valor_total: valorTotal,
    valor_batendo: null,
    seguradoras,
  };
}

function seguradoraFicticia(
  seguradora: string,
  nome: string,
  estado: string,
  valor: string | null,
  dadosAte: string | null = null,
) {
  return {
    seguradora,
    nome,
    estado,
    valor,
    dados_ate: dadosAte,
    nao_enviado_metas: false,
  };
}

function abrirHome(papel: string, respostaInativacoes: () => Response | Promise<Response>) {
  window.history.replaceState(null, '', '/');
  const spy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
    const url = String(input);
    if (url.endsWith('/auth/me')) {
      return json({ id: 'u-1', nome: 'Pessoa Fictícia', email: 'p@exemplo.test', papel });
    }
    if (url.endsWith('/health')) {
      return json({ status: 'ok' });
    }
    if (url.endsWith('/base-corretores/inativacoes?status=pendente')) {
      return respostaInativacoes();
    }
    return new Response(null, { status: 404 });
  });
  render(<App />);
  return spy;
}

describe('HomePage (/) — aviso de inativações', () => {
  afterEach(() => vi.restoreAllMocks());

  it('mostra aviso no plural com link Conferir para gestor com pendências', async () => {
    abrirHome('gestor', () => json([itemFicticio(1), itemFicticio(2), itemFicticio(3)]));

    expect(
      await screen.findByText('3 corretoras com situação irregular na Receita para conferir'),
    ).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Conferir' })).toHaveAttribute(
      'href',
      '/base-corretores/inativacoes',
    );
  });

  it('usa singular quando há 1 corretora pendente', async () => {
    abrirHome('gestor', () => json([itemFicticio(1)]));

    expect(
      await screen.findByText('1 corretora com situação irregular na Receita para conferir'),
    ).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Conferir' })).toHaveAttribute(
      'href',
      '/base-corretores/inativacoes',
    );
  });

  it('mantém uma única região de anúncio e atualiza a quantidade de avisos', async () => {
    let responder!: (resposta: Response) => void;
    const pendencias = new Promise<Response>((resolve) => { responder = resolve; });
    abrirHome('gestor', () => pendencias);

    const status = await screen.findByRole('status', { name: 'Quantidade de avisos' });
    expect(status).toBeEmptyDOMElement();
    expect(status).toHaveClass('sr-only');

    await act(async () => { responder(json([itemFicticio(1), itemFicticio(2)])); });
    const avisos = await screen.findByRole('region', { name: 'Avisos' });
    expect(screen.getByRole('status', { name: 'Quantidade de avisos' })).toBe(status);
    expect(status).toHaveTextContent('1 aviso para você');
    expect(avisos.querySelector('[aria-live], [role="status"]')).toBeNull();
  });

  it('não mostra aviso quando há 0 pendentes', async () => {
    const spy = abrirHome('gestor', () => json([]));

    expect(await screen.findByRole('heading', { name: 'Olá, Pessoa Fictícia' })).toBeInTheDocument();
    await waitFor(() =>
      expect(spy.mock.calls.some(([u]) => String(u).endsWith('/health'))).toBe(true),
    );
    await waitFor(() =>
      expect(
        spy.mock.calls.some(([u]) => String(u).endsWith('/base-corretores/inativacoes?status=pendente')),
      ).toBe(true),
    );
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(screen.queryByText(/situação irregular na Receita/)).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Conferir' })).not.toBeInTheDocument();
  });

  it('não mostra aviso nem atrapalha a tela quando a API falha', async () => {
    const spy = abrirHome('gestor', () => json({ detail: 'erro' }, 500));

    expect(await screen.findByRole('heading', { name: 'Olá, Pessoa Fictícia' })).toBeInTheDocument();
    await waitFor(() =>
      expect(spy.mock.calls.some(([u]) => String(u).endsWith('/health'))).toBe(true),
    );
    await waitFor(() =>
      expect(
        spy.mock.calls.some(([u]) => String(u).endsWith('/base-corretores/inativacoes?status=pendente')),
      ).toBe(true),
    );
    expect(screen.queryByText(/situação irregular na Receita/)).not.toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('outro papel não consulta inativações nem vê o aviso', async () => {
    const spy = abrirHome('comercial', () => json([itemFicticio(1)]));

    expect(await screen.findByRole('heading', { name: 'Olá, Pessoa Fictícia' })).toBeInTheDocument();
    await waitFor(() =>
      expect(spy.mock.calls.some(([u]) => String(u).endsWith('/health'))).toBe(true),
    );
    expect(
      spy.mock.calls.some(([u]) => String(u).includes('/base-corretores/inativacoes')),
    ).toBe(false);
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(screen.queryByText(/situação irregular na Receita/)).not.toBeInTheDocument();
  });
});

describe('HomePage (/) — lembrete da Justos', () => {
  afterEach(() => vi.restoreAllMocks());

  function abrir(resposta: () => Response) {
    window.history.replaceState(null, '', '/');
    const spy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith('/auth/me')) {
        return json({ id: 'u-1', nome: 'Pessoa Fictícia', email: 'p@exemplo.test', papel: 'comercial' });
      }
      if (url.endsWith('/health')) return json({ status: 'ok' });
      if (url.endsWith('/justos/renda/lembrete')) return resposta();
      return new Response(null, { status: 404 });
    });
    render(<App />);
    return spy;
  }

  it('avisa com link para a Justos quando há pendência', async () => {
    abrir(() => json({ pendentes: 1 }));
    expect(await screen.findByText(/ainda não foi publicada nas Metas/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Abrir a Justos' })).toHaveAttribute('href', '/producao/justos');
  });

  it.each([
    ['nada pendente', () => json({ pendentes: 0 })],
    ['erro na consulta', () => json({ detail: 'erro' }, 500)],
    ['sem acesso às Metas', () => json({ detail: 'erro' }, 403)],
  ])('não avisa nem quebra a tela: %s', async (_caso, resposta) => {
    const respondida = vi.fn(resposta);
    const spy = abrir(respondida);
    expect(await screen.findByRole('heading', { name: 'Olá, Pessoa Fictícia' })).toBeInTheDocument();
    await waitFor(() =>
      expect(spy.mock.calls.some(([u]) => String(u).endsWith('/health'))).toBe(true),
    );
    await waitFor(() => expect(respondida).toHaveBeenCalled());
    await act(() => new Promise((r) => setTimeout(r)));
    expect(screen.queryByText(/ainda não foi publicada nas Metas/)).not.toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });
});

describe('HomePage (/) — produção do mês e resiliência', () => {
  afterEach(() => vi.restoreAllMocks());

  function abrirComRotas(papel: string, rotas: Record<string, () => Response | Promise<Response>>) {
    window.history.replaceState(null, '', '/');
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = new URL(String(input));
      if (url.pathname.endsWith('/auth/me')) {
        return json({ id: 'u-1', nome: 'Pessoa Fictícia', email: 'p@exemplo.test', papel });
      }
      for (const [sufixo, responder] of Object.entries(rotas)) {
        if (url.pathname.endsWith(sufixo)) return responder();
      }
      return new Response(null, { status: 404 });
    });
    render(<App />);
  }

  it('gestor vê total, barra e falta da meta do Bradesco, com Suhai e Ezze fora da conta', async () => {
    const mes = mesAtualIso();
    const prefixo = mes.slice(0, 7);
    abrirComRotas('gestor', {
      '/health': () => json({ status: 'ok' }),
      '/producao/conferencia': () =>
        json(
          conferenciaFicticia([
            seguradoraFicticia('justos', 'Justos', 'bate', '222100.00', `${prefixo}-26`),
            seguradoraFicticia('bradesco', 'Bradesco', 'nao_bate', '987650.00', `${prefixo}-24`),
            seguradoraFicticia('youse', 'Youse', 'falta_conferir', '74550.00', `${prefixo}-23`),
            seguradoraFicticia('suhai', 'Suhai', 'fora', null),
            seguradoraFicticia('ezze', 'Ezze', 'fora', null),
          ]),
        ),
      '/producao/visao-geral': () =>
        json({
          ritmo_meta: {
            referencia: `${prefixo}-24`,
            linhas: [{ produto: 'total', realizado: 987650.0, objetivo: 1200000.0 }],
          },
        }),
      '/base-corretores/inativacoes': () => json([]),
      '/justos/renda/lembrete': () => json({ pendentes: 0 }),
      '/alertas/resumo': () => json({ por_tipo: {}, urgencia_alta: 0 }),
    });

    expect(await screen.findByText(/R\$\s*1\.284\.300,00/)).toBeInTheDocument();
    expect(await screen.findByText(/Faltam R\$\s*212\.350,00/)).toBeInTheDocument();
    expect(screen.getByText(/meta do Bradesco, de R\$\s*1\.200\.000,00/)).toBeInTheDocument();
    expect(screen.getByRole('table', { name: 'Valor por seguradora' })).toBeInTheDocument();
    expect(screen.getByText('Fora da conta: Suhai, Ezze.')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Abrir a conferência' })).toHaveAttribute(
      'href',
      '/producao/conferencia',
    );
    expect(document.body).not.toHaveTextContent(/R\$\s*0,00/);
  });

  it('seguradora nova com leitura aparece sem quebrar e sem leitura fica em Fora da conta, nunca zero', async () => {
    const mes = mesAtualIso();
    const prefixo = mes.slice(0, 7);
    abrirComRotas('gestor', {
      '/health': () => json({ status: 'ok' }),
      '/producao/conferencia': () =>
        json(
          conferenciaFicticia(
            [
              seguradoraFicticia('suhai', 'Suhai', 'bate', '50000.00', `${prefixo}-26`),
              seguradoraFicticia('ezze', 'Ezze', 'falta_conferir', null),
              seguradoraFicticia('nova', 'Seguradora Nova', 'novo_estado', '10000.00'),
            ],
            '60000.00',
          ),
        ),
      '/producao/visao-geral': () => json({ ritmo_meta: null }),
    });

    expect(await screen.findByText(/R\$\s*60\.000,00/)).toBeInTheDocument();
    const tabela = within(screen.getByRole('table', { name: 'Valor por seguradora' }));
    expect(tabela.getByRole('row', { name: /Suhai/ })).toBeInTheDocument();
    expect(tabela.getByRole('row', { name: /Seguradora Nova/ })).toHaveTextContent('Falta conferir');
    expect(tabela.queryByRole('row', { name: /Ezze/ })).not.toBeInTheDocument();
    expect(screen.getByText('Fora da conta: Ezze.')).toBeInTheDocument();
    expect(document.body).not.toHaveTextContent(/R\$\s*0,00/);
    expect(document.body).not.toHaveTextContent('sem dado');
  });

  it('comercial vê só a própria linha das Metas', async () => {
    const prefixo = mesAtualIso().slice(0, 7);
    abrirComRotas('comercial', {
      '/health': () => json({ status: 'ok' }),
      '/metas/minhas': () =>
        json({
          data: `${prefixo}-27`,
          linhas: [
            {
              realizado: 14830000,
              seguradoras: [
                { seguradora_codigo: 'bradesco', meta_id: 'm1', realizado: 9210000, alvo: 12000000, percentual: '76.80', percentual_barra: '76.80' },
                { seguradora_codigo: 'justos', meta_id: 'm2', realizado: 4120000, alvo: 4000000, percentual: '103.00', percentual_barra: '100.00' },
              ],
            },
          ],
        }),
      '/metas/configuracao': () =>
        json({
          seguradoras: [
            { codigo: 'bradesco', nome: 'Bradesco' },
            { codigo: 'justos', nome: 'Justos' },
          ],
        }),
    });

    expect(await screen.findByText(/R\$\s*148\.300,00/)).toBeInTheDocument();
    expect(await screen.findByText('Bradesco')).toBeInTheDocument();
    expect(screen.getByText(/76,8% da meta de R\$\s*120\.000,00/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Abrir minhas metas' })).toHaveAttribute('href', '/metas');
    expect(screen.queryByRole('table', { name: 'Valor por seguradora' })).not.toBeInTheDocument();
    expect(screen.queryByText(/meta do Bradesco/i)).not.toBeInTheDocument();
  });

  it.each([
    ['em falha', () => json({ detail: 'erro' }, 500)],
    ['pendente', () => new Promise<Response>(() => {})],
  ])('comercial vê a produção com o código da seguradora se a configuração está %s', async (_caso, configurar) => {
    abrirComRotas('comercial', {
      '/health': () => json({ status: 'ok' }),
      '/metas/minhas': () => json({
        data: mesAtualIso(),
        linhas: [{
          realizado: 12000,
          seguradoras: [{ seguradora_codigo: 'seguradora_teste', realizado: 12000, percentual_barra: '0' }],
        }],
      }),
      '/metas/configuracao': configurar,
    });

    expect(await screen.findByText('seguradora_teste')).toBeInTheDocument();
    expect(screen.getAllByText(/R\$\s*120,00/)).toHaveLength(2);
  });

  it('falha do relatório comercial mostra mensagem para recarregar', async () => {
    abrirComRotas('comercial', {
      '/health': () => json({ status: 'ok' }),
      '/metas/minhas': () => json({ detail: 'erro' }, 500),
      '/metas/configuracao': () => json({ seguradoras: [] }),
    });

    expect(await screen.findByText('Não consegui ler a sua produção. Recarregue a página.')).toBeInTheDocument();
  });

  it('usa o mês do relatório no título quando difere do mês do navegador', async () => {
    const hoje = new Date();
    const mesAnterior = new Date(hoje.getFullYear(), hoje.getMonth() - 1, 27);
    const ano = mesAnterior.getFullYear();
    const mes = String(mesAnterior.getMonth() + 1).padStart(2, '0');
    const nome = mesAnterior.toLocaleDateString('pt-BR', { month: 'long' });
    const titulo = ano === hoje.getFullYear() ? nome : `${nome} de ${ano}`;
    abrirComRotas('comercial', {
      '/health': () => json({ status: 'ok' }),
      '/metas/minhas': () => json({ data: `${ano}-${mes}-27`, linhas: [{ realizado: 12000, seguradoras: [] }] }),
      '/metas/configuracao': () => json({ seguradoras: [] }),
    });

    expect(await screen.findByRole('heading', { name: `Sua produção em ${titulo}` })).toBeInTheDocument();
  });

  it('quem recebe 403 das Metas não vê valor nenhum', async () => {
    abrirComRotas('comercial', {
      '/health': () => json({ status: 'ok' }),
      '/metas/minhas': () => json({ detail: 'Sem acesso' }, 403),
      '/metas/configuracao': () => json({ detail: 'Sem acesso' }, 403),
    });

    expect(
      await screen.findByText('Sem valores das Metas para mostrar no seu acesso.'),
    ).toBeInTheDocument();
    expect(document.body).not.toHaveTextContent(/R\$/);
  });

  it('uma rota em falha não derruba as outras', async () => {
    const prefixo = mesAtualIso().slice(0, 7);
    abrirComRotas('gestor', {
      '/health': () => json({ status: 'ok' }),
      '/producao/conferencia': () =>
        json(
          conferenciaFicticia(
            [seguradoraFicticia('justos', 'Justos', 'bate', '222100.00', `${prefixo}-26`)],
            '222100.00',
          ),
        ),
      '/producao/visao-geral': () => json({ detail: 'erro' }, 500),
      '/base-corretores/inativacoes': () => json([itemFicticio(1)]),
      '/justos/renda/lembrete': () => json({ detail: 'erro' }, 500),
      '/alertas/resumo': () => json({ detail: 'erro' }, 500),
    });

    expect((await screen.findAllByText(/R\$\s*222\.100,00/)).length).toBeGreaterThan(0);
    expect(
      await screen.findByText('1 corretora com situação irregular na Receita para conferir'),
    ).toBeInTheDocument();
    expect(screen.queryByText(/meta do Bradesco/i)).not.toBeInTheDocument();
  });

  it('servidor fora mostra o aviso de erro', async () => {
    abrirComRotas('gestor', {
      '/health': () => json({ detail: 'fora' }, 503),
      '/producao/conferencia': () => json(conferenciaFicticia([], null)),
    });

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Não consegui falar com o sistema. Recarregue a página em alguns minutos.',
    );
  });

  it('sem avisos não mostra o bloco de avisos e sem produção mostra aviso de vazio', async () => {
    abrirComRotas('gestor', {
      '/health': () => json({ status: 'ok' }),
      '/producao/conferencia': () =>
        json(conferenciaFicticia([seguradoraFicticia('suhai', 'Suhai', 'fora', null)], null)),
      '/producao/visao-geral': () => json({ ritmo_meta: null }),
      '/base-corretores/inativacoes': () => json([]),
      '/justos/renda/lembrete': () => json({ pendentes: 0 }),
      '/alertas/resumo': () => json({ por_tipo: {}, urgencia_alta: 0 }),
    });

    expect(await screen.findByText('Sem valor para somar')).toBeInTheDocument();
    expect(screen.getByText('Fora da conta: Suhai.')).toBeInTheDocument();
    await act(() => new Promise((r) => setTimeout(r)));
    expect(screen.queryByRole('region', { name: 'Avisos' })).not.toBeInTheDocument();
  });
});

describe('HomePage (/) — painéis operacionais', () => {
  afterEach(() => vi.restoreAllMocks());

  const rotina = (id: string, nome: string, situacao = 'em_dia') => ({
    id, nome, situacao, ultima_boa: new Date().toISOString(), ultima_tentativa: null,
  });
  const fonte = (s: string, situacao = 'ok') => ({
    id: `leitura_${s}`, grupo: 'leitura', seguradora: s, situacao, ultima_em: new Date().toISOString(),
  });
  const cartao = (robo: string, previa: number) => ({
    robo, etapas: { falta_dado: 0, pronto: 0, previa, esperando: 0 },
  });
  const saudavel: Record<string, unknown> = {
    '/health': { status: 'ok' },
    '/cadastros/dashboard': {
      parados: { dias_limite: 30, total: 0, itens: [] },
      corretoras_sem_producao: { dias_limite: 30, total: 0 },
    },
    '/base-corretores/revisao': { total: 0, abas: {} },
    '/robos/rotinas': [rotina('coleta_youse', 'Coleta de produção · Youse')],
    '/robos/visao': { cartoes: [], fontes: [fonte('suhai')] },
  };

  /** Rota fora do mapa responde 404; valor `FALHA` responde 500. */
  const FALHA = Symbol('falha');
  function abrir(papel: string, rotas: Record<string, unknown> = {}) {
    window.history.replaceState(null, '', '/');
    const todas = { ...saudavel, ...rotas };
    const spy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const { pathname } = new URL(String(input), 'http://localhost');
      if (pathname.endsWith('/auth/me')) {
        return json({ id: 'u-1', nome: 'Pessoa Fictícia', email: 'p@exemplo.test', papel });
      }
      const achada = Object.keys(todas).find((r) => pathname.endsWith(r));
      if (!achada) return new Response(null, { status: 404 });
      return todas[achada] === FALHA ? json({ detail: 'erro' }, 500) : json(todas[achada]);
    });
    render(<App />);
    return spy;
  }
  const painel = (nome: string) => screen.findByRole('region', { name: nome });
  const chamou = (spy: ReturnType<typeof abrir>, rota: string) =>
    spy.mock.calls.some(([u]) => String(u).includes(rota));

  it('com todas as fontes lidas e sem pendência diz que está em dia', async () => {
    abrir('gestor');
    expect(await within(await painel('Cadastros e base')).findByText('Tudo em dia')).toBeInTheDocument();
    expect(await within(await painel('Coletas e robôs')).findByText('Rotinas em dia')).toBeInTheDocument();
  });

  it('comercial não chama as rotas dos painéis', async () => {
    const spy = abrir('comercial');
    await screen.findByText(/Não consegui ler a sua produção/);
    for (const rota of ['/cadastros/dashboard', '/base-corretores/revisao', '/robos/']) {
      expect(chamou(spy, rota)).toBe(false);
    }
  });

  it('administrativo não chama a revisão nem vê aprovar prévias', async () => {
    const spy = abrir('administrativo', {
      '/robos/visao': { cartoes: [cartao('mapfre', 2)], fontes: [fonte('suhai')] },
    });
    expect(await within(await painel('Cadastros e base')).findByText('Tudo em dia')).toBeInTheDocument();
    expect(chamou(spy, '/base-corretores/revisao')).toBe(false);
    expect(screen.queryByRole('link', { name: 'Aprovar prévias' })).not.toBeInTheDocument();
  });

  it('falha parcial não vira zero nem "em dia"', async () => {
    abrir('gestor', { '/base-corretores/revisao': FALHA, '/robos/rotinas': FALHA });
    const cadastros = await painel('Cadastros e base');
    expect(await within(cadastros).findByText('Não consegui ler tudo')).toBeInTheDocument();
    expect(within(cadastros).getByText('Não consegui ler')).toBeInTheDocument();
    const robos = await painel('Coletas e robôs');
    expect(await within(robos).findByText('Não consegui ler tudo')).toBeInTheDocument();
    expect(screen.queryByText(/Tudo em dia|Rotinas em dia/)).not.toBeInTheDocument();
  });

  it('manutenção e sem leitura aparecem; Justos restrita tem estado próprio; diz quantas faltam', async () => {
    abrir('gestor', {
      '/robos/rotinas': [
        rotina('coleta_bradesco', 'Coleta de produção · Bradesco', 'manutencao'),
        rotina('coleta_youse', 'Coleta de produção · Youse'),
        rotina('leitura_ezze', 'Leitura de corretoras · Ezze', 'sem_registro'),
      ],
      '/robos/visao': {
        cartoes: [],
        fontes: [
          { id: 'coleta_justos', grupo: 'coleta', seguradora: 'justos', situacao: 'restrito' },
          ...['suhai', 'zurich', 'mapfre', 'ezze'].map((s) => fonte(s)),
        ],
      },
    });
    const robos = within(await painel('Coletas e robôs'));
    expect(await robos.findByText('1 em manutenção · 1 sem leitura')).toBeInTheDocument();
    expect(robos.getByText('sem acesso')).toBeInTheDocument();
    expect(robos.getByText('Mais 2 fontes não aparecem aqui.')).toBeInTheDocument();
  });

  it('mostra a coleta de produção da Youse junto das leituras', async () => {
    abrir('gestor');
    const robos = within(await painel('Coletas e robôs'));
    expect(await robos.findByText('Coleta de produção · Youse')).toBeInTheDocument();
  });

  it('conta prévias sem Youse e Zurich, aponta para a etapa e rotula os parados', async () => {
    abrir('gestor', {
      '/robos/visao': {
        cartoes: [cartao('mapfre', 2), cartao('youse', 5), cartao('zurich', 7)],
        fontes: [fonte('suhai')],
      },
    });
    expect(await screen.findByText('2 prévias para aprovar')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Aprovar prévias' })).toHaveAttribute(
      'href',
      '/robos/pedidos?etapa=previa',
    );
    expect(screen.getByText('Parados (30 dias ou mais)')).toBeInTheDocument();
  });

  it('corretora com dois alertas conta uma vez e cada período é dito', async () => {
    const alerta = { corretor_id: 'c-1', chave_origem: 'x', nome: 'Corretora Fictícia 1' };
    abrir('gestor', {
      '/producao/conferencia': conferenciaFicticia([
        seguradoraFicticia('bradesco', 'Bradesco', 'bate', '100.00'),
      ]),
      '/producao/visao-geral': {
        referencia: '2025-11-24',
        competencia_pa: '2025-10-01',
        ritmo_meta: null,
        alertas: [
          { ...alerta, tipo: 'producao_negativa' },
          { ...alerta, tipo: 'queda_premio_aceito' },
        ],
      },
    });
    expect(await screen.findByText('1 corretora pede atenção')).toBeInTheDocument();
    expect(screen.getByText(/produção negativa até 24\/11 · queda de prêmio em outubro/)).toBeInTheDocument();
  });
});
