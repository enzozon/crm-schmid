import { readFileSync } from 'node:fs';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from '../../App';
import { SEGURADORAS_DISPONIVEIS } from './modelosSeguradoras';

// Só dados fictícios.
const PEDIDO_ID = 'aaaaaaaa-0000-4000-8000-000000000001';
const PAR_ANALISE = 'bbbbbbbb-0000-4000-8000-000000000001';
const PAR_INDET = 'bbbbbbbb-0000-4000-8000-000000000002';

const DOCUMENTO_ID = 'dddddddd-0000-4000-8000-000000000001';
const CAMINHO_DOWNLOAD = '/cadastros/documentos/baixar/token-ficticio';

type Papel = 'gestor' | 'administrativo' | 'comercial' | 'corretor';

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
            id: DOCUMENTO_ID,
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
  config?: () => Response;
  salvarConfig?: (url: string, body: unknown) => Response;
  linkDocumento?: () => Response;
  download?: () => Response;
  tiposDocumento?: () => Response;
  anexarDocumento?: (url: string, init?: RequestInit) => Response | Promise<Response>;
  extracoes?: () => Response;
  divergencias?: () => Response;
  revisar?: () => Response;
  previa?: () => Response;
  robo?: () => Response;
  robos?: () => Response;
  finalizacao?: () => Response;
  canario?: unknown;
  confirmar?: () => Response;
  reconciliar?: () => Response;
  jaCadastrados?: unknown[];
}

const ROBOS_MOCK = new Set(['excelsior', 'mapfre', 'suhai', 'bradesco', 'zurich', 'youse']);

function mockApi({
  papel,
  detalhe,
  status,
  aviso,
  bancarios,
  config,
  salvarConfig,
  linkDocumento,
  download,
  tiposDocumento,
  anexarDocumento,
  extracoes,
  divergencias,
  revisar,
  previa,
  robo,
  robos,
  finalizacao,
  canario,
  confirmar,
  reconciliar,
  jaCadastrados = [],
}: Opcoes) {
  let paresPedido = pedido(papel).pares;
  return vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const url = typeof input === 'string' ? input : input.toString();
    const method = init?.method ?? 'GET';
    if (url.endsWith('/auth/me')) {
      return json({ id: 'u-1', nome: 'Pessoa Teste', email: 'pessoa@exemplo.test', papel });
    }
    if (url.includes('/cadastros/acompanhamento?')) {
      const query = new URL(url, 'http://localhost').searchParams;
      const combina = !query.has('q') || query.get('q') === 'fictícia';
      return json({
        itens: combina ? [{
          pedido_id: PEDIDO_ID,
          razao_social: 'Corretora Fictícia',
          cnpj: '11444777000161',
          comercial: 'Comercial Teste',
          sem_producao: true,
          pares: {
            excelsior: { par_id: PAR_ANALISE, status: query.get('grupo') === 'pendente' ? 'solicitado' : 'em_analise', dias_no_status: 31, robo: { situacao: 'revisao_manual', motivo: 'timeout' } },
            axa: { par_id: PAR_INDET, status: 'recusado', dias_no_status: 1, robo: null },
          },
        }] : [],
        total: combina ? 1 : 0,
        seguradoras: [
          'bradesco', 'suhai', 'ezze', 'excelsior', 'justos', 'mapfre', 'pottencial',
          'darwin', 'sompo', 'youse', 'zurich', 'axa', 'metlife',
        ],
        totais_por_seguradora: combina ? [{ seguradora: 'excelsior', status: 'em_analise', total: 1 }] : [],
        comerciais: [{ id: 'u-2', nome: 'Comercial Teste' }],
        ja_cadastrados: jaCadastrados,
      });
    }
    if (url.includes('/cadastros/dashboard?')) {
      return json({
        funil_portal: {
          taxas: { envio_sobre_landing: 0.25, inicio_sobre_landing: 0.5, envio_sobre_inicio: 0.5 },
          totais: { abriu_landing: 12, comecou_cadastro: 6, enviou_cadastro: 3 },
        },
        pedidos: { total: 3, novos: 3, duplicados: 0 },
        por_status_seguradora: [{ seguradora: 'excelsior', status: 'em_analise', total: 2 }],
        tempo_ate_envio: { geral: { amostra: 4, media_horas: 6, mediana_horas: 5, p90_horas: 8 } },
        parados: {
          dias_limite: 30,
          total: 1,
          itens: [{ seguradora: 'excelsior', status: 'em_analise', total: 1, mais_antigo_em: new Date(Date.now() - 31 * 86_400_000).toISOString() }],
        },
        corretoras_sem_producao: { dias_limite: 30, total: 0 },
        motivos_recusa: [{ seguradora: 'axa', motivo: 'fora_do_perfil', total: 1 }],
      });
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
    if (url.endsWith(`/cadastros/pedidos/${PEDIDO_ID}/divergencias`) && method === 'GET') {
      return divergencias ? divergencias() : json([]);
    }
    if (url.includes('/cadastros/extracoes/') && method === 'POST') {
      return revisar ? revisar() : json({}, 500);
    }
    if (url.endsWith(`/cadastros/pedidos/${PEDIDO_ID}/documentos/tipos`) && method === 'GET') {
      return tiposDocumento ? tiposDocumento() : json([{ tipo: 'contrato_social', max: 1, usados: 0 }]);
    }
    if (url.includes(`/cadastros/pedidos/${PEDIDO_ID}/documentos?`) && method === 'POST') {
      return anexarDocumento ? anexarDocumento(url, init) : json({ id: 'dddddddd-0000-4000-8000-000000000099' }, 201);
    }
    if (url.endsWith(`/cadastros/pedidos/${PEDIDO_ID}/bancarios`)) {
      return bancarios ? bancarios() : json({}, 404);
    }
    if (url.endsWith(`/cadastros/pedidos/${PEDIDO_ID}/robos`) && method === 'GET') {
      if (robos) return robos();
      const respPrevia = previa ? previa() : json(null);
      if (!respPrevia.ok) return respPrevia;
      const previaBody = (await respPrevia.json()) as typeof EXECUCAO | null;
      const respFin = finalizacao ? finalizacao() : json(null);
      if (!respFin.ok) return respFin;
      const finBody = (await respFin.json()) as typeof FINALIZACAO | null;
      const paresRobo = paresPedido.filter((p) => ROBOS_MOCK.has(p.seguradora));
      const canarios = Object.fromEntries(
        [...new Set(paresRobo.map((p) => p.seguradora))].map((seg) => [
          seg,
          canario
            ? { ...(canario as Record<string, unknown>), seguradora: seg }
            : {
                seguradora: seg,
                saudavel: true,
                ultima_execucao: {
                  situacao: 'ok',
                  etapa1_ok: true,
                  fixtures_ok: true,
                  seletores_falhos: [],
                  executado_em: '2026-12-08T11:00:00Z',
                },
              },
        ]),
      );
      return json({
        pares: paresRobo.map((p) => ({
          par_id: p.id,
          seguradora: p.seguradora,
          previa: previaBody
            ? {
                situacao: previaBody.situacao,
                motivo: previaBody.motivo ?? null,
                execucao_id:
                  previaBody.situacao === 'pendente' || previaBody.situacao === 'rodando'
                    ? null
                    : previaBody.id,
                valida:
                  previaBody.situacao === 'previa_pronta'
                    ? !previaBody.invalidada && !previaBody.expirada
                    : null,
              }
            : null,
          finalizacao: finBody,
        })),
        canarios,
      });
    }
    if (url.endsWith(`/cadastros/pedidos/${PEDIDO_ID}`)) {
      const resp = detalhe ? detalhe() : json(pedido(papel));
      if (resp.ok) {
        const body = (await resp.clone().json()) as { pares?: typeof paresPedido };
        if (Array.isArray(body.pares)) paresPedido = body.pares;
      }
      return resp;
    }
    if (url.endsWith(`/cadastros/documentos/${DOCUMENTO_ID}/link`) && method === 'POST') {
      return linkDocumento ? linkDocumento() : json({ caminho: CAMINHO_DOWNLOAD, expira_em_segundos: 300 });
    }
    if (url.endsWith(CAMINHO_DOWNLOAD) && method === 'GET') {
      return download ? download() : new Response('Arquivo fictício');
    }
    if (url.includes('/aviso') && method === 'POST') {
      return aviso ? aviso(JSON.parse(String(init?.body))) : json({}, 500);
    }
    if (url.includes('/status') && method === 'POST') {
      return status ? status(JSON.parse(String(init?.body))) : json({}, 500);
    }
    if (url.endsWith('/cadastros/config') && method === 'GET') {
      if (config) return config();
      const base = papel === 'gestor' ? CONFIG.map((c) => ({ ...c, valores_fixos: { origem: 'Google' } })) : CONFIG;
      return json(base);
    }
    if (url.includes('/cadastros/config/') && method === 'PUT') {
      return salvarConfig ? salvarConfig(url, JSON.parse(String(init?.body))) : json({ versao: 4 });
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
    window.history.replaceState(null, '', '/cadastros/pedidos');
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
    await abrirPedido({ papel: 'comercial', detalhe: () => json(pedido('gestor')) });
    expect(screen.queryByRole('region', { name: 'Documentos' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Baixar' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /dados bancários/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Mudar status' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Registrar aviso' })).not.toBeInTheDocument();
    expect(screen.getByText(/visíveis só para gestor e administrativo/)).toBeInTheDocument();
  });

  it.each([
    ['em_analise', 1],
    ['concluido', 0],
  ])('comercial: botão da Pottencial no par %s (spec 065)', async (status, total) => {
    const pares = [par(PAR_ANALISE, 'pottencial', status), par(PAR_INDET, 'axa', 'em_analise')];
    await abrirPedido({ papel: 'comercial', detalhe: () => json({ ...pedido('comercial'), pares }) });
    expect(within(cardDe('Pottencial')).queryAllByRole('button', { name: 'Cadastrar na Pottencial' })).toHaveLength(total);
    expect(screen.queryAllByRole('button', { name: 'Cadastrar na Pottencial' })).toHaveLength(total);
  });

  it('lista tipo, tamanho e data dos documentos', async () => {
    await abrirPedido({ papel: 'gestor' });
    const documentos = within(screen.getByRole('region', { name: 'Documentos' }));
    expect(documentos.getByText('Contrato social')).toBeInTheDocument();
    expect(documentos.getByText(/200 KB · 01\/12\/2026/)).toBeInTheDocument();
    expect(documentos.getByRole('button', { name: 'Baixar' })).toBeEnabled();
  });

  it('pede o link com CSRF, usa-o uma vez e inicia o download pelo navegador', async () => {
    const criarUrl = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:documento-teste');
    const clique = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
    const spy = await abrirPedido({ papel: 'administrativo' });
    fireEvent.click(screen.getByRole('button', { name: 'Baixar' }));

    await waitFor(() => expect(clique).toHaveBeenCalledTimes(1));
    const ancora = clique.mock.contexts[0] as HTMLAnchorElement;
    expect(ancora.href).toBe('blob:documento-teste');
    expect(ancora.download).toBe('contrato_social.pdf');
    expect(criarUrl).toHaveBeenCalledTimes(1);

    const link = spy.mock.calls.find(([url]) => String(url).endsWith(`/documentos/${DOCUMENTO_ID}/link`));
    expect(link?.[1]).toMatchObject({
      method: 'POST',
      credentials: 'include',
      headers: { 'X-Requested-With': 'crm' },
    });
    const downloads = spy.mock.calls.filter(([url]) => String(url).endsWith(CAMINHO_DOWNLOAD));
    expect(downloads).toHaveLength(1);
    expect(downloads[0]?.[1]).toMatchObject({ method: 'GET', credentials: 'include' });
    expect(String(downloads[0]?.[0]).split(CAMINHO_DOWNLOAD)[0]).toBe(
      String(link?.[0]).split(`/cadastros/documentos/${DOCUMENTO_ID}/link`)[0],
    );
  });

  it('mostra falta de permissão quando a emissão retorna 403', async () => {
    const spy = await abrirPedido({ papel: 'gestor', linkDocumento: () => json({}, 403) });
    fireEvent.click(screen.getByRole('button', { name: 'Baixar' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/não tem permissão/);
    expect(spy.mock.calls.some(([url]) => String(url).endsWith(CAMINHO_DOWNLOAD))).toBe(false);
  });

  for (const status of [404, 410]) {
    it(`mostra a falha do download após receber ${status}`, async () => {
      const clique = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
      await abrirPedido({ papel: 'gestor', download: () => json({}, status) });
      fireEvent.click(screen.getByRole('button', { name: 'Baixar' }));
      expect(await screen.findByRole('alert')).toHaveTextContent(/link (?:de download )?venceu/);
      expect(screen.getByRole('button', { name: 'Baixar' })).toBeEnabled();
      expect(clique).not.toHaveBeenCalled();
    });
  }

  it('oferece só as transições válidas para o par em análise', async () => {
    await abrirPedido({ papel: 'gestor' });
    expect(screen.getByText('Contrato social')).toBeInTheDocument();

    fireEvent.click(within(cardDe('Excelsior')).getByRole('button', { name: 'Mudar status' }));
    const dialogo = await screen.findByRole('dialog');
    const opcoes = within(dialogo)
      .getAllByRole('radio')
      .map((r) => (r as HTMLInputElement).value);
    expect(opcoes).toEqual(['documentacao_incompleta', 'pronto_para_envio', 'recusado', 'cancelado']);
  });

  const comEzze = (papel: Papel) => () =>
    json({
      ...pedido(papel),
      pares: [
        par(PAR_ANALISE, 'excelsior', 'pronto_para_envio'),
        par('bbbbbbbb-0000-4000-8000-0000000000aa', 'ezze', 'pronto_para_envio'),
      ],
    });

  it('comercial não vê Mudar status no par sem robô (#240)', async () => {
    await abrirPedido({ papel: 'comercial', detalhe: comEzze('comercial') });
    expect(within(cardDe('Ezze')).queryByRole('button', { name: 'Mudar status' })).not.toBeInTheDocument();
  });

  it('seguradora sem robô pronta para envio: marca Enviado à mão; Excelsior não (#232)', async () => {
    const spy = await abrirPedido({ papel: 'gestor', detalhe: comEzze('gestor') });
    expect(within(cardDe('Ezze')).queryByRole('button', { name: /Disparar/ })).not.toBeInTheDocument();

    fireEvent.click(within(cardDe('Ezze')).getByRole('button', { name: 'Mudar status' }));
    let dialogo = await screen.findByRole('dialog');
    const valores = (d: HTMLElement) =>
      within(d).getAllByRole('radio').map((r) => (r as HTMLInputElement).value);
    expect(valores(dialogo)).toEqual(['em_analise', 'cancelado', 'enviado']);
    // revisão #240: envio manual exige observação
    fireEvent.click(within(dialogo).getByRole('radio', { name: 'Enviado' }));
    expect(within(dialogo).getByLabelText('Observação (obrigatória)')).toBeRequired();
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Confirmar' }));
    expect(await within(dialogo).findByRole('alert')).toHaveTextContent(/o que foi visto/);
    expect(spy.mock.calls.some(([u]) => String(u).includes('/status'))).toBe(false);
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Cancelar' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());

    fireEvent.click(within(cardDe('Excelsior')).getByRole('button', { name: 'Mudar status' }));
    dialogo = await screen.findByRole('dialog');
    expect(valores(dialogo)).toEqual(['em_analise', 'cancelado']);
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

  it.each([
    ['', /Escolha o motivo da recusa/],
    ['outro', /Descreva o motivo da recusa/],
  ])('bloqueia a recusa com motivo "%s" sem detalhe', async (motivo, mensagem) => {
    const status = vi.fn(() => json({}));
    await abrirPedido({ papel: 'gestor', status });
    fireEvent.click(within(cardDe('Excelsior')).getByRole('button', { name: 'Mudar status' }));
    const dialogo = within(await screen.findByRole('dialog'));
    fireEvent.click(dialogo.getByRole('radio', { name: 'Recusado' }));
    fireEvent.change(dialogo.getByLabelText('Motivo da recusa'), { target: { value: motivo } });
    if (motivo === 'outro') {
      fireEvent.change(dialogo.getByLabelText('Detalhe do motivo'), { target: { value: '   ' } });
    }
    fireEvent.click(dialogo.getByRole('button', { name: 'Confirmar' }));

    expect(dialogo.getByRole('alert')).toHaveTextContent(mensagem);
    expect(status).not.toHaveBeenCalled();
  });

  it.each([
    ['susep_irregular', {}],
    ['outro', { motivo_recusa_texto: 'Motivo fictício' }],
  ])('envia o motivo "%s" ao recusar e exibe a resposta 422', async (motivo, detalhe) => {
    const campo = motivo === 'outro' ? 'motivo_recusa_texto' : 'motivo_recusa';
    const status = vi.fn(() => json({ detail: { campo } }, 422));
    await abrirPedido({ papel: 'gestor', status });
    fireEvent.click(within(cardDe('Excelsior')).getByRole('button', { name: 'Mudar status' }));
    const dialogo = within(await screen.findByRole('dialog'));
    fireEvent.click(dialogo.getByRole('radio', { name: 'Recusado' }));
    const seletor = dialogo.getByLabelText('Motivo da recusa');
    fireEvent.change(seletor, { target: { value: motivo } });
    const campoTexto = dialogo.queryByLabelText('Detalhe do motivo');
    if (campoTexto) {
      fireEvent.change(campoTexto, { target: { value: '  Motivo fictício  ' } });
    }
    fireEvent.click(dialogo.getByRole('button', { name: 'Confirmar' }));

    expect(await dialogo.findByRole('alert')).toHaveTextContent(
      motivo === 'outro' ? /Detalhe do motivo.*inválido/ : /Motivo da recusa.*inválido/,
    );
    expect(campoTexto ?? seletor).toHaveAttribute('aria-invalid', 'true');
    expect(status).toHaveBeenCalledExactlyOnceWith({
      para: 'recusado',
      observacao: null,
      motivo_recusa: motivo,
      ...detalhe,
    });
  });

  it('403 ao mudar status mostra sem permissão', async () => {
    await abrirPedido({ papel: 'administrativo', status: () => json({ detail: 'Sem permissão' }, 403) });
    fireEvent.click(within(cardDe('Excelsior')).getByRole('button', { name: 'Mudar status' }));
    const dialogo = await screen.findByRole('dialog');
    fireEvent.click(within(dialogo).getByRole('radio', { name: 'Recusado' }));
    fireEvent.change(within(dialogo).getByLabelText('Motivo da recusa'), {
      target: { value: 'fora_do_perfil' },
    });
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Confirmar' }));
    expect(await within(dialogo).findByRole('alert')).toHaveTextContent(/não tem permissão/);
  });

  it.each(['administrativo', 'gestor'] as const)('%s vê os dados bancários ao abrir o pedido', async (papel) => {
    const bancarios = vi.fn(() =>
      json({ banco_codigo: '001', agencia: '0000', conta: '12345', digito: '6', pix_tipo: null, pix_chave: null }),
    );
    await abrirPedido({ papel, bancarios });
    expect(await screen.findByText('12345')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Ver dados bancários' })).not.toBeInTheDocument();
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
    expect(screen.getByRole('link', { name: 'Pedidos recebidos' })).toHaveAttribute('href', '/cadastros/pedidos');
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

  it('comercial não vê nem solicita dados bancários', async () => {
    const bancarios = vi.fn(() => json({ conta: '12345' }, 403));
    await abrirPedido({ papel: 'comercial', bancarios });
    expect(screen.queryByRole('heading', { name: 'Dados bancários' })).not.toBeInTheDocument();
    expect(screen.queryByText('12345')).not.toBeInTheDocument();
    expect(bancarios).not.toHaveBeenCalled();
  });

  it('corretor é redirecionado ao portal antes de solicitar dados bancários', async () => {
    const bancarios = vi.fn(() => json({ conta: '12345' }, 403));
    renderPedido({ papel: 'corretor', bancarios });
    await waitFor(() => expect(window.location.pathname).toBe('/portal'));
    expect(screen.queryByRole('heading', { name: 'Dados bancários' })).not.toBeInTheDocument();
    expect(screen.queryByText('12345')).not.toBeInTheDocument();
    expect(bancarios).not.toHaveBeenCalled();
  });

  it('habilitar seguradora: gestor vê o botão no estado vazio e no topo; administrativo não vê', async () => {
    window.history.replaceState(null, '', '/cadastros/configuracao');
    mockApi({ papel: 'administrativo', config: () => json([]) });
    const { unmount: unmountAdminVazio } = render(<App />);
    expect(await screen.findByRole('heading', { name: 'Nenhuma seguradora configurada' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Habilitar seguradora' })).not.toBeInTheDocument();
    unmountAdminVazio();
    vi.restoreAllMocks();

    window.history.replaceState(null, '', '/cadastros/configuracao');
    mockApi({ papel: 'administrativo' });
    const { unmount: unmountAdminLista } = render(<App />);
    expect(await screen.findByRole('heading', { name: 'Excelsior' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Habilitar seguradora' })).not.toBeInTheDocument();
    unmountAdminLista();
    vi.restoreAllMocks();

    window.history.replaceState(null, '', '/cadastros/configuracao');
    mockApi({ papel: 'gestor', config: () => json([]) });
    const { unmount: unmountGestorVazio } = render(<App />);
    expect(await screen.findByRole('heading', { name: 'Nenhuma seguradora configurada' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Habilitar seguradora' })).toBeInTheDocument();
    unmountGestorVazio();
    vi.restoreAllMocks();

    window.history.replaceState(null, '', '/cadastros/configuracao');
    mockApi({ papel: 'gestor' });
    render(<App />);
    expect(await screen.findByRole('heading', { name: 'Excelsior' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Habilitar seguradora' })).toBeInTheDocument();
  });

  it('habilitar seguradora: modal envia PUT com o modelo da Excelsior e recarrega a lista', async () => {
    const modeloExcelsior = SEGURADORAS_DISPONIVEIS.find((s) => s.codigo === 'excelsior')!;
    let configuracoes: unknown[] = [];
    const salvarConfig = vi.fn<(url: string, body: unknown) => Response>((_url, body) => {
      const dados = body as { requisitos: Record<string, unknown>; valores_fixos: Record<string, unknown> };
      configuracoes = [
        {
          seguradora: 'excelsior',
          requisitos: dados.requisitos,
          valores_fixos: dados.valores_fixos,
          versao: 1,
          disparo_automatico: false,
          envio_real_ativo: false,
        },
      ];
      return json({ versao: 1 });
    });

    window.history.replaceState(null, '', '/cadastros/configuracao');
    mockApi({ papel: 'gestor', config: () => json(configuracoes), salvarConfig });
    render(<App />);

    fireEvent.click(await screen.findByRole('button', { name: 'Habilitar seguradora' }));
    const dialogo = await screen.findByRole('dialog');
    const seletor = within(dialogo).getByLabelText('Seguradora');
    expect(within(seletor).getAllByRole('option')).toHaveLength(13);
    fireEvent.change(seletor, { target: { value: 'excelsior' } });

    fireEvent.click(within(dialogo).getByRole('button', { name: 'Salvar configuração' }));

    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(salvarConfig).toHaveBeenCalledTimes(1);
    const [url, body] = salvarConfig.mock.calls[0]!;
    expect(url).toMatch(/\/cadastros\/config\/excelsior$/);
    expect(body).toEqual({
      requisitos: modeloExcelsior.requisitos,
      valores_fixos: modeloExcelsior.valores_fixos,
    });

    expect(await screen.findByRole('heading', { name: 'Excelsior' })).toBeInTheDocument();
    expect(screen.getByText('Versão 1')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Editar' })).toBeInTheDocument();
  });

  it('habilitar seguradora sem robô: Ezze vai com o modelo padrão e fica sem envio real (#232)', async () => {
    const modelo = SEGURADORAS_DISPONIVEIS.find((s) => s.codigo === 'ezze')!;
    let configuracoes: unknown[] = [];
    const salvarConfig = vi.fn<(url: string, body: unknown) => Response>((_url, body) => {
      const dados = body as { requisitos: Record<string, unknown>; valores_fixos: Record<string, unknown> };
      configuracoes = [
        {
          seguradora: 'ezze',
          requisitos: dados.requisitos,
          valores_fixos: dados.valores_fixos,
          versao: 1,
          disparo_automatico: false,
          envio_real_ativo: false,
        },
      ];
      return json({ versao: 1 });
    });

    window.history.replaceState(null, '', '/cadastros/configuracao');
    mockApi({ papel: 'gestor', config: () => json(configuracoes), salvarConfig });
    render(<App />);

    fireEvent.click(await screen.findByRole('button', { name: 'Habilitar seguradora' }));
    const dialogo = await screen.findByRole('dialog');
    fireEvent.change(within(dialogo).getByLabelText('Seguradora'), { target: { value: 'ezze' } });
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Salvar configuração' }));

    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    const [url, body] = salvarConfig.mock.calls[0]!;
    expect(url).toMatch(/\/cadastros\/config\/ezze$/);
    expect(body).toEqual({ requisitos: modelo.requisitos, valores_fixos: modelo.valores_fixos });
    expect(modelo.requisitos).toEqual(SEGURADORAS_DISPONIVEIS.find((s) => s.codigo === 'excelsior')!.requisitos);

    expect(await screen.findByRole('heading', { name: 'Ezze' })).toBeInTheDocument();
    expect(screen.getByText('Disparo automático desligado')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Ligar envio real' })).not.toBeInTheDocument();
  });

  it('Suhai (spec 027) vem com os valores fixos do robô, sem dado real', () => {
    const modelo = SEGURADORAS_DISPONIVEIS.find((s) => s.codigo === 'suhai')!;
    expect(modelo.valores_fixos).toEqual({ como_conheceu: 'Assessoria', assessoria_nome: '', assessoria_email: '' });
    expect(modelo.requisitos).toEqual(SEGURADORAS_DISPONIVEIS.find((s) => s.codigo === 'excelsior')!.requisitos);
  });

  it('habilitar seguradora: erro 422 aparece na tela e marca o campo inválido', async () => {
    window.history.replaceState(null, '', '/cadastros/configuracao');
    mockApi({
      papel: 'gestor',
      config: () => json([]),
      salvarConfig: () => json({ detail: { campo: 'requisitos' } }, 422),
    });
    render(<App />);

    fireEvent.click(await screen.findByRole('button', { name: 'Habilitar seguradora' }));
    const dialogo = await screen.findByRole('dialog');
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Salvar configuração' }));

    expect(await within(dialogo).findByRole('alert')).toHaveTextContent(
      'O campo “Requisitos (JSON)” está inválido',
    );
    const campo = within(dialogo).getByLabelText('Requisitos (JSON)');
    expect(campo).toHaveAttribute('aria-invalid', 'true');
    expect(campo).toHaveFocus();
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
    { campo: 'whatsapp', valor: '(27) 90000-0000', confianca: 0.8, trecho: 'WhatsApp (27) 90000-0000', verificado: true },
    { campo: 'socio', valor: 'Sócio Fictício', confianca: 0.9, trecho: 'Sócio Fictício' },
    { campo: 'agencia', valor: '0123', confianca: 0.9, trecho: 'Agência 0123', verificado: false },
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
      extracoes: () => json([
        EXTRACAO,
        {
          ...EXTRACAO,
          id: 'cccccccc-0000-4000-8000-000000000002',
          documento_id: 'dddddddd-0000-4000-8000-000000000002',
          tipo: 'comprovante_bancario',
          campos: [],
          divergencias: [],
        },
      ]),
      revisar: () =>
        json({ ...EXTRACAO, revisado_por_nome: 'Pessoa Teste', revisado_em: '2026-12-08T11:00:00Z' }),
    });
    const secao = (await screen.findByRole('heading', { name: 'Conferência por IA' })).closest(
      'section',
    )!;
    const linhaPix = (await within(secao).findByRole('rowheader', { name: 'Chave PIX' })).closest('tr')!;
    expect(linhaPix).toHaveAttribute('data-divergente', 'sim');
    expect(within(linhaPix).getByText('Diverge · Diferente do digitado')).toBeInTheDocument();
    expect(within(linhaPix).getByText('92%')).toBeInTheDocument();
    const linhaZap = within(secao).getByRole('rowheader', { name: 'WhatsApp' }).closest('tr')!;
    expect(linhaZap).not.toHaveAttribute('data-divergente');
    expect(within(linhaZap).getByText('Confere')).toBeInTheDocument();

    for (const nome of ['Sócio', 'Agência']) {
      const linha = within(secao).getByRole('rowheader', { name: nome }).closest('tr')!;
      expect(within(linha).getByText('Sem comparação')).toBeInTheDocument();
    }

    const primeiro = within(secao).getAllByRole('button', { name: 'Marcar revisado' })[0]!;
    const segundo = within(secao).getAllByRole('button', { name: 'Marcar revisado' })[1]!;
    fireEvent.click(primeiro);
    expect(segundo).toBeDisabled();
    expect(await within(secao).findByText(/Revisado por Pessoa Teste/)).toBeInTheDocument();
    expect(within(secao).getByRole('button', { name: 'Marcar revisado' })).toBe(segundo);
    expect(segundo).toBeEnabled();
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

  it('acompanha a fila até a prévia ficar pronta e para de consultar', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      let disparado = false;
      let leituras = 0;
      const spy = await abrirPedido({
        papel: 'administrativo',
        detalhe: pronto('administrativo'),
        robo: () => {
          disparado = true;
          return json({ id: EXECUCAO.id }, 201);
        },
        previa: () => {
          if (!disparado) return json(null);
          leituras += 1;
          return json(
            leituras < 3 ? { ...EXECUCAO, situacao: 'pendente', previa: null, previa_sha256: null } : EXECUCAO,
          );
        },
      });
      fireEvent.click(await screen.findByRole('button', { name: 'Disparar (preparar)' }));
      expect(await screen.findByText('Na fila')).toBeInTheDocument();
      const pedidos = () => spy.mock.calls.filter(([url]) => String(url).endsWith(`/pedidos/${PEDIDO_ID}`)).length;
      const chamadasPrevia = () => spy.mock.calls.filter(([url]) => String(url).endsWith('/previa')).length;
      const pedidosAntes = pedidos();
      expect(chamadasPrevia()).toBe(0);
      await vi.advanceTimersByTimeAsync(3000);
      expect(screen.getByText('Na fila')).toBeInTheDocument();
      expect(chamadasPrevia()).toBe(0);
      await vi.advanceTimersByTimeAsync(6000);
      expect(await screen.findByText('Prévia pronta')).toBeInTheDocument();
      expect(chamadasPrevia()).toBe(1);
      await waitFor(() => expect(pedidos()).toBeGreaterThan(pedidosAntes));
      const total = leituras;
      await vi.advanceTimersByTimeAsync(60000);
      expect(leituras).toBe(total);
      expect(chamadasPrevia()).toBe(1);
    } finally {
      vi.useRealTimers();
    }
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

  it('revisão manual explica o porquê e mostra os prints da falha ao gestor', async () => {
    const spy = await abrirPedido({
      papel: 'gestor',
      previa: () =>
        json({
          ...EXECUCAO,
          situacao: 'revisao_manual',
          motivo: 'susep_consulta_lenta',
          previa: null,
          previa_sha256: null,
          expira_em: null,
          prints: ['documento', 'falha'],
          diagnostico: {
            causa: 'lentidao',
            explicacao_pt: 'O campo SUSEP ainda mostrava a consulta em andamento.',
            seletor_sugerido: null,
            confianca: 0.4,
          },
        }),
    });
    expect(screen.queryByText(/Provável:/)).toBeNull(); // execução antiga, sem o campo
    const falha = within(await screen.findByRole('region', { name: 'Por que o robô parou' }));
    expect(falha.getByText(/A consulta da SUSEP no site da Excelsior demorou mais que 120 s/)).toBeInTheDocument();
    expect(
      falha.getByText('Análise automática: O campo SUSEP ainda mostrava a consulta em andamento.'),
    ).toBeInTheDocument();
    const prints = within(falha.getByRole('region', { name: 'Prints da falha' }));
    expect(await prints.findByText(/Etapa 2 · Tela no momento da falha/)).toBeInTheDocument();
    await waitFor(() =>
      expect(spy.mock.calls.some(([url]) => String(url).endsWith(`/robos/execucoes/${EXECUCAO.id}/prints/2`))).toBe(
        true,
      ),
    );
    expect(screen.queryByRole('button', { name: 'Confirmar envio' })).toBeNull();
  });

  it.each([
    [{ nome: 'Continuar', tipo: 'botao', alerta_envio: false }, 'Provável: botão «Continuar». Confira no portal antes de clicar.'],
    [
      { nome: 'Enviar cadastro', tipo: 'botao', alerta_envio: true },
      'Provável: botão «Enviar cadastro». Confira no portal antes de clicar: pode enviar a proposta.',
    ],
  ])('mostra o elemento provável sem oferecer ação (%o)', async (elemento_provavel, texto) => {
    await abrirPedido({
      papel: 'gestor',
      previa: () =>
        json({
          ...EXECUCAO,
          situacao: 'revisao_manual',
          motivo: 'seletor',
          previa: null,
          previa_sha256: null,
          expira_em: null,
          prints: null,
          diagnostico: { causa: 'layout_mudou', explicacao_pt: 'A página mudou.', confianca: 0.9, elemento_provavel },
        }),
    });
    const falha = await screen.findByRole('region', { name: 'Por que o robô parou' });
    expect(falha).toHaveTextContent(texto);
    expect(within(falha).queryByRole('button')).toBeNull();
    expect(within(falha).queryByRole('link')).toBeNull();
  });

  it.each(['bloqueado', 'erro'])('mostra o print do motivo da parada em %s', async (situacao) => {
    await abrirPedido({
      papel: 'gestor',
      previa: () =>
        json({
          ...EXECUCAO,
          situacao,
          motivo: 'status_invalido',
          previa: null,
          prints: ['parada'],
        }),
    });

    const falha = within(await screen.findByRole('region', { name: 'Por que o robô parou' }));
    expect(await falha.findByText(/Motivo da parada/)).toBeInTheDocument();
  });

  it('revisão manual sem prints nem diagnóstico ainda explica o motivo', async () => {
    await abrirPedido({
      papel: 'administrativo',
      previa: () =>
        json({ ...EXECUCAO, situacao: 'revisao_manual', motivo: 'site_fora', previa: null, previa_sha256: null }),
    });
    const falha = within(await screen.findByRole('region', { name: 'Por que o robô parou' }));
    expect(falha.getByText(/O site da Excelsior não respondeu/)).toBeInTheDocument();
    expect(falha.queryByRole('region', { name: 'Prints da falha' })).toBeNull();
  });

  it('revisão manual com campos diz qual campo corrigir e qual é o problema (#362)', async () => {
    const campo = { campo: 'inscricao', rotulo: 'Inscrição municipal', problema: 'só letras e números.', como_corrigir: 'Corrija em Editar dados.' };
    await abrirPedido({
      papel: 'administrativo',
      previa: () =>
        json({ ...EXECUCAO, situacao: 'revisao_manual', motivo: 'formato_invalido', previa: null, previa_sha256: null, campos: [campo] }),
    });
    const falha = within(await screen.findByRole('region', { name: 'Por que o robô parou' }));
    expect(falha.getByRole('listitem')).toHaveTextContent(
      'Inscrição municipal: só letras e números. Corrija em Editar dados.',
    );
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

  it.each([
    [{ detail: 'falta_dado', faltas: [{ rotulo: 'Telefone' }, { rotulo: 'CEP' }] }, 409, 'Falta completar ou conferir: Telefone, CEP.'],
    [{ detail: 'conferencia_indisponivel' }, 503, 'Não foi possível conferir o pedido agora. Tente de novo.'],
  ])('disparo recusado mostra mensagem clara (%#)', async (corpo, status, texto) => {
    await abrirPedido({ papel: 'gestor', detalhe: pronto('gestor'), robo: () => json(corpo, status) });
    fireEvent.click(await screen.findByRole('button', { name: 'Disparar (preparar)' }));
    expect(await screen.findByText(texto)).toBeInTheDocument();
  });

  it('409 robo_pausado no disparo explica a pausa', async () => {
    await abrirPedido({
      papel: 'gestor',
      detalhe: pronto('gestor'),
      robo: () => json({ detail: 'robo_pausado' }, 409),
    });
    fireEvent.click(await screen.findByRole('button', { name: 'Disparar (preparar)' }));
    expect(await screen.findByText(/disparo deste robô está pausado/)).toBeInTheDocument();
  });

  it('409 robo_parado no disparo explica que o serviço está desligado', async () => {
    await abrirPedido({
      papel: 'gestor',
      detalhe: pronto('gestor'),
      robo: () => json({ detail: 'robo_parado' }, 409),
    });
    fireEvent.click(await screen.findByRole('button', { name: 'Disparar (preparar)' }));
    expect(await screen.findByText(/serviço deste robô está desligado/)).toBeInTheDocument();
  });

  it('comercial não vê o robô nem chama a prévia ou o resumo', async () => {
    const spy = await abrirPedido({ papel: 'comercial', detalhe: pronto('comercial'), previa: () => json(EXECUCAO) });
    expect(screen.queryByText('Robô Excelsior')).toBeNull();
    expect(spy.mock.calls.some(([url]) => String(url).includes('/previa'))).toBe(false);
    expect(spy.mock.calls.some(([url]) => String(url).endsWith(`/cadastros/pedidos/${PEDIDO_ID}/robos`))).toBe(false);
  });

  it('P8: pedido com 6 robôs usa 1 chamada de resumo, só lê prévia ao abrir/mudar e pausa com aba escondida', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const segs = ['excelsior', 'mapfre', 'suhai', 'bradesco', 'zurich', 'youse'] as const;
      const pares6 = segs.map((s, idx) => par(`00000000-0000-4000-8000-00000000001${idx}`, s, 'pronto_para_envio'));
      let fase: 'inicial' | 'pronta' = 'inicial';
      const spy = await abrirPedido({
        papel: 'gestor',
        detalhe: () => json({ ...pedido('gestor'), pares: pares6 }),
        robos: () =>
          json({
            pares: pares6.map((p, idx) => ({
              par_id: p.id,
              seguradora: p.seguradora,
              previa:
                idx === 0
                  ? {
                      situacao: fase === 'inicial' ? 'rodando' : 'previa_pronta',
                      motivo: null,
                      execucao_id: fase === 'inicial' ? null : EXECUCAO.id,
                      valida: fase === 'inicial' ? null : true,
                    }
                  : null,
              finalizacao: null,
            })),
            canarios: Object.fromEntries(
              segs.map((s) => [s, { seguradora: s, saudavel: true, ultima_execucao: null }]),
            ),
          }),
        previa: () => json(EXECUCAO),
      });

      expect(await screen.findByText('Preenchendo')).toBeInTheDocument();
      const chamadas = (sufixo: string) =>
        spy.mock.calls.filter(([url]) => String(url).endsWith(sufixo)).length;
      expect(chamadas(`/cadastros/pedidos/${PEDIDO_ID}/robos`)).toBe(1);
      expect(chamadas('/previa')).toBe(0);
      expect(chamadas('/finalizacao')).toBe(0);
      expect(spy.mock.calls.some(([url]) => String(url).includes('/cadastros/robo/canario'))).toBe(false);

      // Aba escondida não consulta; ao voltar, atualiza na hora
      let escondida = true;
      const descOriginal = Object.getOwnPropertyDescriptor(Document.prototype, 'hidden');
      Object.defineProperty(document, 'hidden', { configurable: true, get: () => escondida });
      try {
        document.dispatchEvent(new Event('visibilitychange'));
        await vi.advanceTimersByTimeAsync(15_000);
        expect(chamadas(`/cadastros/pedidos/${PEDIDO_ID}/robos`)).toBe(1);

        fase = 'pronta';
        escondida = false;
        document.dispatchEvent(new Event('visibilitychange'));
        expect(await screen.findByText('Prévia pronta')).toBeInTheDocument();
        expect(chamadas(`/cadastros/pedidos/${PEDIDO_ID}/robos`)).toBe(2);
        expect(chamadas('/previa')).toBe(1);
      } finally {
        if (descOriginal) Object.defineProperty(Document.prototype, 'hidden', descOriginal);
        delete (document as unknown as { hidden?: boolean }).hidden;
      }
    } finally {
      vi.useRealTimers();
    }
  });

  it('recarrega o pedido quando um robô termina com outro ainda rodando, com um só ciclo de leitura', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const pares2 = (['excelsior', 'suhai'] as const).map((s, idx) =>
        par(`00000000-0000-4000-8000-00000000002${idx}`, s, 'pronto_para_envio'),
      );
      let terminou = false;
      let segurar: Promise<void> | null = null;
      const spy = await abrirPedido({
        papel: 'gestor',
        detalhe: () => json({ ...pedido('gestor'), pares: pares2 }),
        robos: () => {
          const corpo = {
            pares: pares2.map((p, idx) => ({
              par_id: p.id,
              seguradora: p.seguradora,
              previa:
                idx === 0 && terminou
                  ? { situacao: 'previa_pronta', motivo: null, execucao_id: EXECUCAO.id, valida: true }
                  : { situacao: 'rodando', motivo: null, execucao_id: null, valida: null },
              finalizacao: null,
            })),
            canarios: {},
          };
          const espera = segurar;
          return (espera ? espera.then(() => json(corpo)) : json(corpo)) as Response;
        },
        previa: () => json(EXECUCAO),
      });
      expect(await screen.findAllByText('Preenchendo')).toHaveLength(2);
      const chamadas = (sufixo: string) =>
        spy.mock.calls.filter(([url]) => String(url).endsWith(sufixo)).length;
      const resumo = `/cadastros/pedidos/${PEDIDO_ID}/robos`;
      const detalhes = chamadas(`/cadastros/pedidos/${PEDIDO_ID}`);

      // leitura em andamento: voltar à aba não abre outra
      let liberar = () => {};
      segurar = new Promise<void>((ok) => {
        liberar = ok;
      });
      await vi.advanceTimersByTimeAsync(5_000);
      const emVoo = chamadas(resumo);
      document.dispatchEvent(new Event('visibilitychange'));
      document.dispatchEvent(new Event('visibilitychange'));
      expect(chamadas(resumo)).toBe(emVoo);

      terminou = true;
      segurar = null;
      liberar();
      await vi.advanceTimersByTimeAsync(40_000);
      expect(await screen.findByText('Prévia pronta')).toBeInTheDocument();
      expect(screen.getByText('Preenchendo')).toBeInTheDocument();
      expect(chamadas(`/cadastros/pedidos/${PEDIDO_ID}`)).toBe(detalhes + 1);
    } finally {
      vi.useRealTimers();
    }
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

  it('Zurich mostra prévia documental sem liberar envio mesmo com canário saudável', async () => {
    const spy = await abrirPedido({
      papel: 'gestor',
      detalhe: () => json({ ...pedido('gestor'), pares: [par(PAR_ANALISE, 'zurich', 'pronto_para_envio')] }),
      previa: () => json({ ...EXECUCAO, previa: [{ etapa: 'documental', campo: 'portal_homologado', valor: false }] }),
      canario: { seguradora: 'zurich', saudavel: true, ultima_execucao: null },
    });
    expect(await screen.findByText(/preparação documental/i)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Confirmar envio' })).toBeNull();
    expect(spy.mock.calls.some(([url, init]) => String(url).endsWith('/robo/confirmar') && init?.method === 'POST')).toBe(false);
  });

  it('Youse exibe documentos pendentes e só permite reconciliar como enviado', async () => {
    await abrirPedido({
      papel: 'gestor',
      detalhe: () => json({ ...pedido('gestor'), pares: [par(PAR_ANALISE, 'youse', 'pronto_para_envio')] }),
      previa: () => json(EXECUCAO),
      finalizacao: () => json({ ...FINALIZACAO, situacao: 'faltam_documentos' }),
      canario: { seguradora: 'youse', saudavel: true, ultima_execucao: null },
    });
    expect(await screen.findByText('Cadastrada, faltam documentos')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Confirmar envio' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Reconciliar' }));
    const dialogo = await screen.findByRole('dialog');
    expect(within(dialogo).getAllByRole('radio')).toHaveLength(1);
    expect(within(dialogo).getByRole('radio', { name: 'Confirmar que foi enviado' })).toBeInTheDocument();
  });

  it('Youse reenvia só os anexos que faltam pela mesma rota do disparo', async () => {
    let situacao = 'faltam_documentos';
    const spy = await abrirPedido({
      papel: 'gestor',
      detalhe: () => json({ ...pedido('gestor'), pares: [par(PAR_ANALISE, 'youse', 'pronto_para_envio')] }),
      previa: () => json(EXECUCAO),
      finalizacao: () => json({ ...FINALIZACAO, situacao }),
      canario: { seguradora: 'youse', saudavel: true, ultima_execucao: null },
      robo: () => {
        situacao = 'pendente';
        return json({ execucao_id: FINALIZACAO.id }, 201);
      },
    });
    const botao = await screen.findByRole('button', { name: 'Reenviar anexos que faltam' });
    expect(screen.queryByRole('button', { name: 'Disparar (preparar)' })).toBeNull();
    fireEvent.click(botao);
    expect(await screen.findByText('Envio confirmado — na fila')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Reenviar anexos que faltam' })).toBeNull();
    const disparos = spy.mock.calls.filter(
      ([url, init]) => String(url).endsWith(`/cadastros/pares/${PAR_ANALISE}/robo`) && init?.method === 'POST',
    );
    expect(disparos).toHaveLength(1);
  });

  it('Youse mantém o envio bloqueado quando a prévia está pronta e o canário está saudável', async () => {
    await abrirPedido({
      papel: 'gestor',
      detalhe: () => json({ ...pedido('gestor'), pares: [par(PAR_ANALISE, 'youse', 'pronto_para_envio')] }),
      previa: () => json(EXECUCAO),
      canario: { seguradora: 'youse', saudavel: true, ultima_execucao: null },
    });
    expect(await screen.findByText(/parou antes de "PRÓXIMO"/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Confirmar envio' })).toBeNull();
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

  it('409 robo_pausado na confirmação explica a pausa', async () => {
    await abrirPedido({
      papel: 'gestor',
      detalhe: pronto('gestor'),
      previa: () => json(EXECUCAO),
      confirmar: () => json({ detail: 'robo_pausado' }, 409),
    });
    fireEvent.click(await screen.findByRole('button', { name: 'Confirmar envio' }));
    const dialogo = await screen.findByRole('dialog');
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Confirmar envio' }));
    expect(await within(dialogo).findByText(/disparo deste robô está pausado/)).toBeInTheDocument();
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
    const robo = await screen.findByLabelText('Robô Excelsior');
    expect(await within(robo).findByText('Envio indeterminado')).toBeInTheDocument();
    fireEvent.click(within(robo).getByRole('button', { name: 'Reconciliar' }));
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

  it('mostra "Reconciliar" se a execução segue indeterminada, mesmo com o par já pronto para envio', async () => {
    await abrirPedido({ papel: 'gestor', detalhe: pronto('gestor'), finalizacao: () => json(FINALIZACAO) });
    const robo = await screen.findByLabelText('Robô Excelsior');
    expect(await within(robo).findByRole('button', { name: 'Reconciliar' })).toBeInTheDocument();
  });

  it('esconde "Reconciliar" depois que a execução foi reconciliada', async () => {
    await abrirPedido({
      papel: 'gestor',
      detalhe: pronto('gestor'),
      finalizacao: () => json({ ...FINALIZACAO, reconciliada_em: '2026-12-08T11:00:00Z' }),
    });
    expect(await screen.findByText(/reconciliado em/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Reconciliar' })).toBeNull();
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

  it('configuração: gestor vê o liga/desliga do envio real da MAPFRE (#306)', async () => {
    window.history.replaceState(null, '', '/cadastros/configuracao');
    mockApi({
      papel: 'gestor',
      config: () => json([{ ...CONFIG[0], seguradora: 'mapfre', valores_fixos: {} }]),
    });
    render(<App />);
    expect(await screen.findByRole('button', { name: 'Ligar envio real' })).toBeInTheDocument();
  });

  it('configuração: comercial não vê o liga/desliga', async () => {
    window.history.replaceState(null, '', '/cadastros/configuracao');
    mockApi({ papel: 'comercial' });
    render(<App />);
    expect(await screen.findByRole('heading', { name: 'Excelsior' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /envio real/ })).toBeNull();
  });
});


describe('Cadastros — acompanhamento', () => {
  it('renderiza logos das 13 seguradoras, os cartões, a legenda, o progresso e o rodapé', async () => {
    mockApi({ papel: 'gestor' });
    window.history.replaceState(null, '', '/cadastros');
    render(<App />);

    const tabela = await screen.findByRole('table', { name: 'Matriz por corretora e seguradora' });
    expect(within(tabela).getAllByRole('columnheader')).toHaveLength(15);
    expect(within(tabela).queryByRole('columnheader', { name: /Swiss Re/i })).not.toBeInTheDocument();
    expect(within(tabela).getByRole('img', { name: 'Bradesco' })).toHaveAttribute('src', '/seguradoras/bradesco.svg');
    expect(within(tabela).getByText('Bradesco', { selector: '.acomp-th-seguradora-nome' })).toBeInTheDocument();
    expect(within(tabela).getByText('11.444.777/0001-61')).toBeInTheDocument();
    expect(within(tabela).getByText('0/13', { selector: '.acomp-progresso-fracao' })).toBeInTheDocument();
    expect(within(tabela).getByText('31d')).toBeInTheDocument();
    expect(within(tabela).getByText('0 prod.')).toHaveAttribute('title', 'Sem produção no Bradesco há 30 dias');
    const lista = screen.getByLabelText('Lista de corretoras e status por seguradora');
    for (const visao of [lista, tabela]) {
      expect(within(visao).getByTitle('Robô · Revisão manual · timeout')).toBeInTheDocument();
    }
    expect(within(lista).getByText('0 prod.')).toBeInTheDocument();
    expect(within(tabela).getByRole('button', { name: /Excelsior · Em análise · parado há 31 dias/ }))
      .toHaveTextContent('ANÁ');
    expect(within(tabela).getByText('Total por seguradora')).toBeInTheDocument();
    const legenda = screen.getByRole('group', { name: /Legenda de status/ });
    expect(within(legenda).getByRole('button', { name: /Em análise\s*\(1\)/ })).toBeInTheDocument();
    expect(within(legenda).getByText('(12)')).toBeInTheDocument();
    const cartoes = await screen.findByRole('region', { name: 'Indicadores do dashboard de cadastro' });
    expect(within(cartoes).getByText('25%')).toBeInTheDocument();
    expect(within(cartoes).getByText('n=4')).toBeInTheDocument();
    expect(within(cartoes).getByRole('button', { name: /Parados/ })).toHaveAttribute('aria-pressed', 'false');
  });

  it('aplica filtros e pesquisa a partir da primeira página', async () => {
    const fetch = mockApi({ papel: 'gestor' });
    window.history.replaceState(null, '', '/cadastros');
    render(<App />);
    await screen.findByRole('table');
    expect(screen.getByRole('button', { name: '90d' })).toHaveAttribute('aria-pressed', 'true');
    fireEvent.change(screen.getByLabelText('Seguradora'), { target: { value: 'excelsior' } });
    fireEvent.click(screen.getByRole('checkbox', { name: 'Só parados >' }));
    fireEvent.click(screen.getByRole('button', { name: '30d' }));
    const busca = screen.getByRole('searchbox', { name: 'Corretora ou CNPJ' });
    fireEvent.change(busca, { target: { value: 'outra' } });
    fireEvent.submit(busca);
    expect(await screen.findByText('Nenhuma corretora encontrada para a combinação atual de filtros.')).toBeInTheDocument();
    expect(fetch.mock.calls.some(([url]) => {
      const query = new URL(String(url), 'http://localhost').searchParams;
      return query.get('seguradora') === 'excelsior' && query.get('dias_parado') === '30'
        && query.get('q') === 'outra' && query.get('pagina') === '1' && query.has('desde');
    })).toBe(true);
  });

  it('filtra pelo grupo da legenda: Pendente inclui pares solicitados (#234)', async () => {
    const fetch = mockApi({ papel: 'gestor' });
    window.history.replaceState(null, '', '/cadastros');
    render(<App />);
    await screen.findByRole('table');
    fireEvent.change(screen.getByLabelText('Status do par'), { target: { value: 'pendente' } });
    const tabela = await screen.findByRole('table');
    const solicitado = await within(tabela).findByRole('button', { name: /Corretora Fictícia · .* · Solicitado/ });
    expect(solicitado).not.toHaveClass('is-esmaecida');
    expect(within(tabela).getByRole('button', { name: /Corretora Fictícia · .* · Recusado/ })).toHaveClass('is-esmaecida');
    const legenda = screen.getByRole('group', { name: /Legenda de status/ });
    expect(within(legenda).getByRole('button', { name: /Pendente/ })).toHaveAttribute('aria-pressed', 'true');
    const ultima = new URL(String(fetch.mock.calls.filter(([u]) => String(u).includes('/acompanhamento?')).at(-1)?.[0]), 'http://localhost');
    expect(ultima.searchParams.get('grupo')).toBe('pendente');
    expect(ultima.searchParams.has('status')).toBe(false);
  });

  it('abre o painel da célula com histórico, recusa e link para o pedido', async () => {
    mockApi({
      papel: 'gestor',
      detalhe: () => json({
        ...pedido('gestor'),
        pares: [{ ...par(PAR_INDET, 'axa', 'recusado'), motivo_recusa: 'fora_do_perfil' }],
      }),
    });
    window.history.replaceState(null, '', '/cadastros');
    render(<App />);
    const tabela = await screen.findByRole('table', { name: 'Matriz por corretora e seguradora' });
    fireEvent.click(within(tabela).getByRole('button', { name: 'Corretora Fictícia · AXA · Recusado' }));

    const painel = screen.getByRole('dialog', { name: 'AXA' });
    expect(await within(painel).findByText('Fora do perfil da seguradora')).toBeInTheDocument();
    expect(within(painel).getByRole('list', { name: 'Histórico do par' })).toBeInTheDocument();
    expect(within(painel).getByRole('link', { name: 'Abrir pedido' }))
      .toHaveAttribute('href', `/cadastros/pedidos/${PEDIDO_ID}`);
    fireEvent.click(within(painel).getByRole('button', { name: 'Fechar diálogo' }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('exibe lista de decisão para pares já cadastrados, abre painel e filtra na matriz (D14)', async () => {
    const fetch = mockApi({
      papel: 'gestor',
      jaCadastrados: [
        {
          par_id: PAR_ANALISE,
          pedido_id: PEDIDO_ID,
          protocolo: 'ABCD1234',
          razao_social: 'Corretora Fictícia',
          cnpj: '11444777000161',
          seguradora: 'excelsior',
          status: 'pronto_para_envio',
          origem_sinal: 'robo',
          detectado_em: '2026-12-21T12:00:00Z',
        },
      ],
    });
    window.history.replaceState(null, '', '/cadastros');
    render(<App />);

    const lista = await screen.findByRole('region', { name: 'Pares já cadastrados para decisão' });
    expect(within(lista).getByText('Já cadastrado — decidir (1)')).toBeInTheDocument();
    expect(within(lista).getByText('Pronto para envio')).toBeInTheDocument();
    expect(within(lista).getByRole('link', { name: 'Abrir pedido' }))
      .toHaveAttribute('href', `/cadastros/pedidos/${PEDIDO_ID}`);

    fireEvent.click(screen.getByRole('button', { name: '30d' }));
    fireEvent.click(within(lista).getByRole('button', { name: 'Filtrar na matriz' }));
    expect(fetch.mock.calls.some(([u]) => new URL(String(u), 'http://localhost').searchParams.get('ja_cadastrado') === 'true')).toBe(true);
    const consultas = () => fetch.mock.calls.map(([u]) => new URL(String(u), 'http://localhost'))
      .filter((u) => u.pathname.endsWith('/cadastros/acompanhamento'));
    expect(consultas().at(-1)!.searchParams.has('desde')).toBe(false);
    expect(consultas().at(-1)!.searchParams.has('ate')).toBe(false);
    fireEvent.click(within(lista).getByRole('button', { name: 'Mostrando só já cadastrados' }));
    await waitFor(() => expect(consultas().at(-1)!.searchParams.has('ja_cadastrado')).toBe(false));
    expect(consultas().at(-1)!.searchParams.has('desde')).toBe(true);
    // volta ao período escolhido antes, não ao padrão
    expect(screen.getByRole('button', { name: '30d' })).toHaveAttribute('aria-pressed', 'true');

    fireEvent.click(within(lista).getByRole('button', { name: 'Decidir' }));
    expect(await screen.findByRole('dialog', { name: 'Excelsior' })).toBeInTheDocument();
  });
});

const PREVIA_MAPFRE = {
  ...EXECUCAO,
  previa: [
    { etapa: 1, campo: 'de', valor: 'remetente@exemplo.invalid' },
    { etapa: 1, campo: 'para', valor: 'cadastro@exemplo.invalid' },
    { etapa: 1, campo: 'assunto', valor: 'Solicitação de cadastro de corretora' },
    { etapa: 1, campo: 'corpo', valor: 'Bom dia, Fulana!\n\nTexto fictício do e-mail.' },
    { etapa: 2, campo: 'razao_social', valor: 'CORRETORA FICTÍCIA DE TESTE LTDA' },
    { etapa: 3, campo: 'cnpj', valor: '11.444.777/0001-61', rotulo: 'CNPJ' },
    { etapa: 4, campo: 'formulario_mapfre.xlsx', valor: 'cd'.repeat(32), mime: 'application/vnd.ms-excel', tamanho: 5120 },
    { etapa: 4, campo: 'cartao_cnpj.pdf', valor: 'ef'.repeat(32), mime: 'application/pdf', tamanho: 2 * 1024 * 1024 },
  ],
};

function prontoMapfre(papel: Papel) {
  return () => json({ ...pedido(papel), pares: [par(PAR_ANALISE, 'mapfre', 'pronto_para_envio')] });
}

describe('Cadastros — robô MAPFRE (spec 025)', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('mostra o e-mail, a ficha e os anexos da prévia e consulta o canário da MAPFRE', async () => {
    const spy = await abrirPedido({ papel: 'gestor', detalhe: prontoMapfre('gestor'), previa: () => json(PREVIA_MAPFRE) });
    const painel = await screen.findByLabelText('Robô MAPFRE');
    const email = await within(painel).findByLabelText('E-mail para a MAPFRE');
    expect(within(email).getByText('cadastro@exemplo.invalid')).toBeInTheDocument();
    expect(within(email).getByText(/Texto fictício do e-mail/)).toBeInTheDocument();
    const anexos = within(painel).getByRole('table', { name: 'Anexos do e-mail' });
    expect(within(anexos).getByText('cartao_cnpj.pdf')).toBeInTheDocument();
    expect(within(anexos).getByText('2,0 MB')).toBeInTheDocument();
    expect(within(anexos).getByText(`${'ef'.repeat(8)}…`)).toBeInTheDocument();
    const ficha = within(painel).getByRole('table', { name: /Ficha MAPFRE/ });
    expect(within(ficha).getByRole('rowheader', { name: 'CNPJ' })).toBeInTheDocument();
    expect(within(painel).getByRole('button', { name: 'Aprovar e enviar e-mail' })).toBeInTheDocument();
    expect(spy.mock.calls.some(([url]) => String(url).endsWith(`/cadastros/pedidos/${PEDIDO_ID}/robos`))).toBe(true);
    expect(spy.mock.calls.some(([url]) => String(url).includes('/cadastros/robo/canario'))).toBe(false);
  });

  it('explica o motivo da revisão manual pelo catálogo da MAPFRE', async () => {
    await abrirPedido({
      papel: 'gestor',
      detalhe: prontoMapfre('gestor'),
      previa: () => json({ ...EXECUCAO, situacao: 'revisao_manual', motivo: 'config_incompleta', previa: null, previa_sha256: null }),
    });
    const painel = await screen.findByLabelText('Robô MAPFRE');
    expect((await within(painel).findAllByText(/config_incompleta/)).length).toBeGreaterThan(0);
    expect(within(painel).queryByLabelText('E-mail para a MAPFRE')).toBeNull();
  });

  it('envio indeterminado mostra o Message-ID e as buscas em Enviados', async () => {
    await abrirPedido({
      papel: 'gestor',
      detalhe: prontoMapfre('gestor'),
      previa: () => json(PREVIA_MAPFRE),
      finalizacao: () =>
        json({
          ...FINALIZACAO,
          motivo: 'envio_sem_confirmacao',
          reconciliacao_busca: [
            { em: '2026-12-08T10:08:00Z', achado: false },
            { em: '2026-12-08T10:12:00Z', achado: null },
          ],
        }),
    });
    expect(await screen.findByText(/Buscas do e-mail em Enviados: não achado às .* · sem resposta às/)).toBeInTheDocument();
  });
});

const PREVIA_BRADESCO = {
  ...EXECUCAO,
  previa: [
    { etapa: 'sucursal', campo: 'sucursal', valor: '617 - SUCURSAL FICTICIA' },
    { etapa: 'empresa', campo: 'razao_social', valor: 'Corretora Ficticia Ltda' },
    { etapa: 'socio_1', campo: 'socio_nome', valor: 'Socio Ficticio Um' },
    { etapa: 'anexo', campo: 'CNPJ', valor: 'ab'.repeat(32), nome: 'cartao_cnpj.pdf', tamanho: 1024 },
  ],
};

function prontoBradesco(papel: Papel, extra: Record<string, unknown> = {}) {
  return () =>
    json({ ...pedido(papel), pares: [{ ...par(PAR_ANALISE, 'bradesco', 'pronto_para_envio'), ...extra }] });
}

describe('Cadastros — robô Bradesco de cadastro (spec 028)', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('mostra a prévia por seção e sócio, o botão de aprovar e o selo da sondagem', async () => {
    const spy = await abrirPedido({
      papel: 'gestor',
      detalhe: prontoBradesco('gestor', { sondagem_resultado: 'em_andamento', sondagem_em: '2026-12-14T13:00:00Z' }),
      previa: () => json(PREVIA_BRADESCO),
    });
    const painel = await screen.findByLabelText('Robô Bradesco');
    const campos = await within(painel).findByRole('table', { name: 'Formulário do Bradesco como será enviado' });
    expect(within(campos).getByText('Sócio 1')).toBeInTheDocument();
    expect(within(painel).getByText(/parou antes de "Validar"/)).toBeInTheDocument();
    expect(within(painel).getByRole('button', { name: 'Aprovar e enviar ao Bradesco' })).toBeInTheDocument();
    expect(screen.getByText('cadastro em andamento')).toBeInTheDocument();
    expect(spy.mock.calls.some(([url]) => String(url).endsWith(`/cadastros/pedidos/${PEDIDO_ID}/robos`))).toBe(true);
    expect(spy.mock.calls.some(([url]) => String(url).includes('/cadastros/robo/canario'))).toBe(false);
  });

  it('usa o catálogo bradesco_cadastro e mostra as sondagens do envio indeterminado', async () => {
    await abrirPedido({
      papel: 'gestor',
      detalhe: prontoBradesco('gestor'),
      previa: () => json(PREVIA_BRADESCO),
      finalizacao: () =>
        json({
          ...FINALIZACAO,
          motivo: 'envio_sem_confirmacao',
          reconciliacao_busca: [
            { em: '2026-12-08T10:08:00Z', achado: true },
            { em: '2026-12-08T10:33:00Z', achado: null },
          ],
        }),
    });
    expect(
      await screen.findByText(/Sondagens do CNPJ no Bradesco: em andamento ou cadastrado às .* · consulta falhou às/),
    ).toBeInTheDocument();
  });
});

const SOCIO_COM_SUSEP = {
  id: '11111111-0000-4000-8000-000000000001',
  ordem: 1,
  tipo: 'com_susep' as const,
  responsavel: true,
  nome: 'Maria Sócia Fictícia',
  quota: '60000.00',
  susep: '202099999',
};

const SOCIO_SEM_SUSEP = {
  id: '11111111-0000-4000-8000-000000000002',
  ordem: 2,
  tipo: 'sem_susep' as const,
  responsavel: false,
  nome: 'João Sócio Fictício',
  quota: '40000.00',
  susep: null,
};

describe('Cadastros — anexar documento pelo CRM (spec 032)', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('botão "Anexar documento" aparece para gestor e administrativo, mas não para comercial', async () => {
    window.history.replaceState(null, '', `/cadastros/pedidos/${PEDIDO_ID}`);
    mockApi({ papel: 'gestor' });
    const { unmount } = render(<App />);
    await screen.findByRole('heading', { name: 'CORRETORA FICTÍCIA DE TESTE LTDA' });
    expect(
      within(screen.getByRole('region', { name: 'Documentos' })).getByRole('button', {
        name: 'Anexar documento',
      }),
    ).toBeInTheDocument();
    unmount();
    vi.restoreAllMocks();

    await abrirPedido({ papel: 'comercial', detalhe: () => json(pedido('gestor')) });
    expect(screen.queryByRole('button', { name: 'Anexar documento' })).not.toBeInTheDocument();
  });

  it('administrativo vê "Anexar documento" e pedido sem sócios omite tipos de sócio, ordenando faltantes antes e cheios desabilitados', async () => {
    await abrirPedido({
      papel: 'administrativo',
      tiposDocumento: () =>
        json([
          { tipo: 'cartao_cnpj', max: 1, usados: 1 },
          { tipo: 'contrato_social', max: 2, usados: 1 },
          { tipo: 'comprovante_susep', max: 1, usados: 0 },
          { tipo: 'socio_rg', max: 2, usados: 0 },
          { tipo: 'socio_cpf', max: 1, usados: 0 },
          { tipo: 'socio_susep', max: 1, usados: 0 },
        ]),
    });

    fireEvent.click(screen.getByRole('button', { name: 'Anexar documento' }));
    const dialogo = await screen.findByRole('dialog', { name: 'Anexar documento' });
    const selectTipo = await within(dialogo).findByLabelText('Tipo de documento');
    const opcoes = within(selectTipo).getAllByRole('option') as HTMLOptionElement[];

    expect(opcoes.map((o) => o.value)).toEqual(['comprovante_susep', 'contrato_social', 'cartao_cnpj']);
    expect(opcoes[0]).toBeEnabled();
    expect(opcoes[1]).toBeEnabled();
    expect(opcoes[2]).toBeDisabled();
    expect(opcoes[2]!.textContent).toContain('já enviado');
    expect((selectTipo as HTMLSelectElement).value).toBe('comprovante_susep');
    expect(within(dialogo).queryByLabelText('Sócio')).not.toBeInTheDocument();
  });

  it('exige sócio só para socio_rg, socio_cpf e socio_susep (filtrando sem_susep em socio_susep) e envia sócio na query', async () => {
    const anexarDocumento = vi.fn<(url: string, init?: RequestInit) => Response>(() =>
      json({ id: 'dddddddd-0000-4000-8000-000000000099' }, 201),
    );
    await abrirPedido({
      papel: 'gestor',
      detalhe: () => json({ ...pedido('gestor'), socios: [SOCIO_COM_SUSEP, SOCIO_SEM_SUSEP] }),
      tiposDocumento: () =>
        json([
          { tipo: 'contrato_social', max: 1, usados: 0 },
          { tipo: 'socio_rg', max: 4, usados: 0 },
          { tipo: 'socio_cpf', max: 2, usados: 0 },
          { tipo: 'socio_susep', max: 1, usados: 0 },
        ]),
      anexarDocumento,
    });

    fireEvent.click(screen.getByRole('button', { name: 'Anexar documento' }));
    const dialogo = await screen.findByRole('dialog', { name: 'Anexar documento' });
    const selectTipo = await within(dialogo).findByLabelText('Tipo de documento');

    // Tipo sem sócio
    expect(within(dialogo).queryByLabelText('Sócio')).not.toBeInTheDocument();

    // socio_susep filtra sócio sem_susep
    fireEvent.change(selectTipo, { target: { value: 'socio_susep' } });
    let selectSocio = within(dialogo).getByLabelText('Sócio');
    expect(within(selectSocio).queryByText(/João Sócio Fictício/)).not.toBeInTheDocument();
    expect(within(selectSocio).getByText(/Maria Sócia Fictícia/)).toBeInTheDocument();

    // socio_rg e socio_cpf exibem todos os sócios
    fireEvent.change(selectTipo, { target: { value: 'socio_cpf' } });
    selectSocio = within(dialogo).getByLabelText('Sócio');
    expect(within(selectSocio).getByText(/João Sócio Fictício/)).toBeInTheDocument();

    fireEvent.change(selectTipo, { target: { value: 'socio_rg' } });
    selectSocio = within(dialogo).getByLabelText('Sócio');
    expect(within(selectSocio).getByText(/João Sócio Fictício/)).toBeInTheDocument();

    const arquivo = new File(['%PDF-1.4'], 'rg.pdf', { type: 'application/pdf' });
    fireEvent.change(within(dialogo).getByLabelText('Arquivo'), { target: { files: [arquivo] } });
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Anexar' }));
    expect(await within(dialogo).findByRole('alert')).toHaveTextContent('Escolha o sócio.');
    expect(anexarDocumento).not.toHaveBeenCalled();

    fireEvent.change(selectSocio, { target: { value: SOCIO_SEM_SUSEP.id } });
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Anexar' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());

    expect(anexarDocumento).toHaveBeenCalledTimes(1);
    const [url, init] = anexarDocumento.mock.calls[0]!;
    const query = new URL(url, 'http://localhost').searchParams;
    expect(query.get('tipo')).toBe('socio_rg');
    expect(query.get('extensao')).toBe('pdf');
    expect(query.get('socio')).toBe(SOCIO_SEM_SUSEP.id);
    expect(init?.body).toBe(arquivo);
  });

  it('valida extensão, arquivo vazio e limite de 10 MB antes de chamar a API', async () => {
    const anexarDocumento = vi.fn(() => json({ id: 'x' }, 201));
    await abrirPedido({ papel: 'gestor', anexarDocumento });

    fireEvent.click(screen.getByRole('button', { name: 'Anexar documento' }));
    const dialogo = await screen.findByRole('dialog', { name: 'Anexar documento' });
    await within(dialogo).findByLabelText('Tipo de documento');
    const inputArquivo = within(dialogo).getByLabelText('Arquivo');

    // Extensão inválida
    fireEvent.change(inputArquivo, {
      target: { files: [new File(['conteudo'], 'contrato.txt', { type: 'text/plain' })] },
    });
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Anexar' }));
    expect(await within(dialogo).findByRole('alert')).toHaveTextContent(/PDF, JPG ou PNG/);
    expect(anexarDocumento).not.toHaveBeenCalled();

    // Arquivo vazio
    fireEvent.change(inputArquivo, {
      target: { files: [new File([], 'vazio.pdf', { type: 'application/pdf' })] },
    });
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Anexar' }));
    expect(await within(dialogo).findByRole('alert')).toHaveTextContent(/vazio/);
    expect(anexarDocumento).not.toHaveBeenCalled();

    // Maior que 10 MB
    const grande = new File(['a'], 'grande.jpg', { type: 'image/jpeg' });
    Object.defineProperty(grande, 'size', { value: 10 * 1024 * 1024 + 1 });
    fireEvent.change(inputArquivo, { target: { files: [grande] } });
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Anexar' }));
    expect(await within(dialogo).findByRole('alert')).toHaveTextContent(/10 MB/);
    expect(anexarDocumento).not.toHaveBeenCalled();
  });

  it('envia corpo bruto sem multipart, trava com "Enviando…", atualiza lista, anuncia em aria-live e devolve foco', async () => {
    let docsAtuais = pedido('gestor').documentos!;
    let resolverPost!: (res: Response) => void;
    const anexarDocumento = vi.fn<(url: string, init?: RequestInit) => Promise<Response>>(
      () =>
        new Promise((resolve) => {
          resolverPost = resolve;
        }),
    );

    const spy = await abrirPedido({
      papel: 'gestor',
      detalhe: () => json({ ...pedido('gestor'), documentos: docsAtuais }),
      tiposDocumento: () => json([{ tipo: 'declaracao_simples', max: 1, usados: 0 }]),
      anexarDocumento,
    });

    const botaoAbrir = screen.getByRole('button', { name: 'Anexar documento' });
    botaoAbrir.focus();
    fireEvent.click(botaoAbrir);

    const dialogo = await screen.findByRole('dialog', { name: 'Anexar documento' });
    await within(dialogo).findByLabelText('Tipo de documento');

    const arquivo = new File(['%PDF-1.4 ficticio'], 'simples.PDF', { type: 'application/pdf' });
    fireEvent.change(within(dialogo).getByLabelText('Arquivo'), { target: { files: [arquivo] } });
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Anexar' }));

    const botaoEnviando = await within(dialogo).findByRole('button', { name: 'Enviando…' });
    expect(botaoEnviando).toBeDisabled();
    expect(within(dialogo).getByRole('button', { name: 'Cancelar' })).toBeDisabled();

    // Esc não fecha enquanto envia
    fireEvent.keyDown(dialogo, { key: 'Escape' });
    expect(screen.getByRole('dialog', { name: 'Anexar documento' })).toBeInTheDocument();

    expect(anexarDocumento).toHaveBeenCalledTimes(1);
    const [url, init] = anexarDocumento.mock.calls[0]!;
    expect(url).toContain(`/cadastros/pedidos/${PEDIDO_ID}/documentos?`);
    const query = new URL(url, 'http://localhost').searchParams;
    expect(query.get('tipo')).toBe('declaracao_simples');
    expect(query.get('extensao')).toBe('pdf');
    expect(query.has('socio')).toBe(false);
    expect(init?.body).toBe(arquivo);
    expect(init?.body).not.toBeInstanceOf(FormData);
    expect(init?.headers).toMatchObject({ 'X-Requested-With': 'crm' });

    docsAtuais = [
      ...docsAtuais,
      {
        id: 'dddddddd-0000-4000-8000-000000000099',
        tipo: 'declaracao_simples',
        mime: 'application/pdf',
        tamanho: 2048,
        sha256: 'z'.repeat(64),
        situacao: 'quarentena',
        excluir_em: null,
        criado_em: '2026-12-15T12:00:00Z',
      },
    ];
    resolverPost(json({ id: 'dddddddd-0000-4000-8000-000000000099' }, 201));

    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(botaoAbrir).toHaveFocus();

    const secaoDocs = screen.getByRole('region', { name: 'Documentos' });
    expect(await within(secaoDocs).findByText('Declaração do Simples')).toBeInTheDocument();
    const live = secaoDocs.querySelector('[aria-live="polite"]');
    expect(live).toHaveTextContent('Documento Declaração do Simples anexado.');
    expect(
      spy.mock.calls.filter(([u]) => String(u).endsWith(`/cadastros/pedidos/${PEDIDO_ID}`)).length,
    ).toBeGreaterThanOrEqual(2);
  });

  it.each([
    [403, {}, /permissão/],
    [404, {}, /não encontrado/i],
    [408, {}, /demorou/],
    [409, { detail: 'pedido_encerrado' }, /encerrado/],
    [413, {}, /10 MB/],
    [422, { detail: { campo: 'arquivo' } }, /PDF, JPG ou PNG válido/],
    [422, { detail: { campo: 'cota' } }, /limite de arquivos/],
    [422, { detail: { campo: 'duplicado' } }, /mesmo arquivo já está anexado/],
    [503, {}, /indisponível/],
  ])('erro %i exibe mensagem em português no diálogo e preserva o arquivo escolhido', async (status, corpo, padrao) => {
    let falhar = true;
    const anexarDocumento = vi.fn<(url: string, init?: RequestInit) => Response>(() =>
      falhar ? json(corpo, status) : json({ id: 'dddddddd-0000-4000-8000-000000000099' }, 201),
    );
    await abrirPedido({
      papel: 'gestor',
      tiposDocumento: () => json([{ tipo: 'contrato_social', max: 1, usados: 0 }]),
      anexarDocumento,
    });

    fireEvent.click(screen.getByRole('button', { name: 'Anexar documento' }));
    const dialogo = await screen.findByRole('dialog', { name: 'Anexar documento' });
    await within(dialogo).findByLabelText('Tipo de documento');

    const arquivo = new File(['conteudo-png'], 'comprovante.png', { type: 'image/png' });
    fireEvent.change(within(dialogo).getByLabelText('Arquivo'), { target: { files: [arquivo] } });
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Anexar' }));

    expect(await within(dialogo).findByRole('alert')).toHaveTextContent(padrao);
    expect(within(dialogo).getByText(/Selecionado: comprovante\.png/)).toBeInTheDocument();
    if ('detail' in corpo && typeof corpo.detail === 'object' && corpo.detail.campo === 'arquivo') {
      expect(within(dialogo).getByLabelText('Arquivo')).toHaveFocus();
    }

    // Reenvia o mesmo arquivo sem escolher de novo
    falhar = false;
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Anexar' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(anexarDocumento).toHaveBeenCalledTimes(2);
    expect(anexarDocumento.mock.calls[1]![1]?.body).toBe(arquivo);
  });

  it('prende foco no diálogo com Tab/Shift+Tab, fecha com Esc e devolve o foco ao botão', async () => {
    await abrirPedido({
      papel: 'administrativo',
      tiposDocumento: () => json([{ tipo: 'contrato_social', max: 1, usados: 0 }]),
    });

    const botao = screen.getByRole('button', { name: 'Anexar documento' });
    botao.focus();
    fireEvent.click(botao);

    const dialogo = await screen.findByRole('dialog', { name: 'Anexar documento' });
    await within(dialogo).findByLabelText('Tipo de documento');

    const fechar = within(dialogo).getByRole('button', { name: 'Fechar diálogo' });
    const enviar = within(dialogo).getByRole('button', { name: 'Anexar' });

    expect(dialogo.contains(document.activeElement)).toBe(true);

    // Tab no último elemento volta ao primeiro dentro do diálogo
    enviar.focus();
    fireEvent.keyDown(enviar, { key: 'Tab' });
    expect(fechar).toHaveFocus();

    // Shift+Tab no primeiro elemento vai ao último dentro do diálogo
    fireEvent.keyDown(fechar, { key: 'Tab', shiftKey: true });
    expect(enviar).toHaveFocus();

    // Esc fecha e devolve o foco ao botão
    fireEvent.keyDown(enviar, { key: 'Escape' });
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(botao).toHaveFocus();
  });
});

describe('Cadastros — cartão Perguntas do cadastro (spec 039)', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  function lerCampoPerguntas(rotulo: string) {
    const secao = screen.getByRole('region', { name: 'Perguntas do cadastro' });
    return within(secao).getByText(rotulo).closest('.detail-field')!.querySelector('dd');
  }

  it('exibe "Não respondida" quando todas as perguntas estão em aberto', async () => {
    await abrirPedido({
      papel: 'gestor',
      detalhe: () =>
        json({
          ...pedido('gestor'),
          relacao_youse: null,
          relacao_youse_tipo: null,
          relacao_youse_nome: null,
          relacao_youse_area: null,
          producao_zurich: null,
          ranking_seguradoras: null,
          patrimonio_liquido: null,
        }),
    });

    expect(lerCampoPerguntas('Relacionamento com funcionário da Youse ou da CNP')).toHaveTextContent('Não respondida');
    expect(lerCampoPerguntas('Produção anual na Zurich')).toHaveTextContent('Não respondida');
    expect(lerCampoPerguntas('Ranking de seguradoras')).toHaveTextContent('Não respondida');
    expect(lerCampoPerguntas('Patrimônio líquido')).toHaveTextContent('Não respondida');
    expect(
      within(screen.getByRole('region', { name: 'Perguntas do cadastro' })).getByRole('button', {
        name: 'Responder perguntas',
      }),
    ).toBeInTheDocument();
  });

  it('exibe respostas preenchidas e detalha relacionamento e ranking', async () => {
    await abrirPedido({
      papel: 'comercial',
      detalhe: () =>
        json({
          ...pedido('comercial'),
          relacao_youse: true,
          relacao_youse_tipo: 'Parentesco fictício',
          relacao_youse_nome: 'Pessoa Fictícia',
          relacao_youse_area: 'Área Fictícia',
          producao_zurich: '50000.00',
          ranking_seguradoras: [
            { seguradora: 'Seguradora A', percentual: 66.67 },
            { seguradora: 'Seguradora B', percentual: 33.33 },
          ],
          patrimonio_liquido: '1234.56',
        }),
    });

    expect(lerCampoPerguntas('Relacionamento com funcionário da Youse ou da CNP')).toHaveTextContent(
      'Sim · Parentesco fictício · Pessoa Fictícia · Área Fictícia',
    );
    expect(lerCampoPerguntas('Produção anual na Zurich')).toHaveTextContent('R$ 50.000,00');
    expect(lerCampoPerguntas('Ranking de seguradoras')).toHaveTextContent('Seguradora A 66,67 %, Seguradora B 33,33 %');
    expect(lerCampoPerguntas('Patrimônio líquido')).toHaveTextContent('R$ 1.234,56');
    expect(screen.queryByRole('button', { name: 'Responder perguntas' })).not.toBeInTheDocument();
  });

  it('exibe false, lista vazia e 0 como respostas (não como "Não respondida")', async () => {
    await abrirPedido({
      papel: 'administrativo',
      detalhe: () =>
        json({
          ...pedido('administrativo'),
          relacao_youse: false,
          producao_zurich: '0.00',
          ranking_seguradoras: [],
          patrimonio_liquido: '0.00',
        }),
    });

    expect(lerCampoPerguntas('Relacionamento com funcionário da Youse ou da CNP')).toHaveTextContent('Não');
    expect(lerCampoPerguntas('Produção anual na Zurich')).toHaveTextContent('R$ 0,00');
    expect(lerCampoPerguntas('Ranking de seguradoras')).toHaveTextContent('Ainda não tem');
    expect(lerCampoPerguntas('Patrimônio líquido')).toHaveTextContent('R$ 0,00');
  });
});

describe('Cadastros — descarte da marca "já cadastrado" (#550)', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  const MARCA = 'marca-ficticia-1';
  const BOTAO = 'Descartar marca';
  const MOTIVO = 'Conferido no portal ficticio';

  async function abrirDialogo(resposta: () => Response, papel: Papel = 'gestor') {
    let atual: Record<string, unknown> = {
      marca_ja_cadastrado: MARCA,
      sondagem_resultado: 'ja_cadastrado',
    };
    const envios: unknown[] = [];
    const spy = await abrirPedido({
      papel,
      detalhe: () => prontoBradesco(papel, atual)(),
    });
    const base = spy.getMockImplementation()!;
    spy.mockImplementation(async (input, init) => {
      if (String(input).endsWith('/ja-cadastrado/descartar')) {
        envios.push(JSON.parse(String(init?.body)));
        atual = { sondagem_resultado: 'ja_cadastrado', sondagem_descartada: true };
        return resposta();
      }
      return base(input, init);
    });
    fireEvent.click(within(cardDe('Bradesco')).getByRole('button', { name: BOTAO }));
    return { envios, dialogo: await screen.findByRole('dialog') };
  }

  const escrever = async (dialogo: HTMLElement, motivo: string) => {
    const campo = within(dialogo).getByLabelText(/Motivo/);
    fireEvent.change(campo, { target: { value: motivo } });
    fireEvent.click(within(dialogo).getByRole('button', { name: BOTAO }));
  };

  it.each(['gestor', 'administrativo'] as const)(
    '%s descarta a marca vista e o selo some depois de recarregar',
    async (papel) => {
      const { envios, dialogo } = await abrirDialogo(() => new Response(null, { status: 204 }), papel);
      await escrever(dialogo, `  ${MOTIVO}  `);
      expect(await screen.findByText('marca descartada')).toBeInTheDocument();
      expect(envios).toEqual([{ motivo: MOTIVO, marca: MARCA }]);
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
      expect(screen.queryByRole('button', { name: BOTAO })).not.toBeInTheDocument();
      expect(screen.queryByText('já cadastrado — confirmar concluído')).not.toBeInTheDocument();
    },
  );

  it('não envia motivo curto', async () => {
    const { envios, dialogo } = await abrirDialogo(() => new Response(null, { status: 204 }));
    await escrever(dialogo, ' abcd ');
    expect(within(dialogo).getByRole('alert')).toHaveTextContent('5 a 300 caracteres');
    expect(within(dialogo).getByLabelText(/Motivo/)).toHaveAttribute('maxlength', '300');
    expect(envios).toEqual([]);
  });

  it.each([
    [409, 'marca_mudou', 'A marca mudou enquanto você decidia'],
    [409, 'execucao_em_andamento', 'Há um robô em execução'],
    [409, 'sem_marca_ja_cadastrado', 'não tem mais a marca'],
    [403, 'Sem permissão', 'não tem permissão'],
  ])('recusa %i %s explica, recarrega e não deixa repetir', async (status, detail, texto) => {
    const { dialogo } = await abrirDialogo(() => json({ detail }, status));
    await escrever(dialogo, MOTIVO);
    expect(await screen.findByText('marca descartada')).toBeInTheDocument();
    const aberto = screen.getByRole('dialog');
    expect(within(aberto).getByRole('alert')).toHaveTextContent(texto);
    expect(within(aberto).queryByRole('button', { name: BOTAO })).not.toBeInTheDocument();
    expect(within(aberto).getByText('Fechar', { selector: '.btn' })).toHaveFocus();
  });

  it.each([
    ['comercial', MARCA],
    ['gestor', null],
  ] as const)('%s com marca %s não vê o botão', async (papel, marca) => {
    await abrirPedido({ papel, detalhe: prontoBradesco(papel, { marca_ja_cadastrado: marca }) });
    expect(cardDe('Bradesco')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: BOTAO })).not.toBeInTheDocument();
  });

  it.each([
    [true, 'Marca “já cadastrado” sem efeito'],
    [false, 'Já cadastrado — conferir'],
  ])('robô com robo_sem_marca=%s mostra %s', async (semMarca, texto) => {
    await abrirPedido({
      papel: 'gestor',
      detalhe: prontoBradesco('gestor', { robo_sem_marca: semMarca }),
      previa: () => json({ ...EXECUCAO, situacao: 'ja_cadastrado', motivo: 'ja_cadastrado' }),
    });
    const painel = await screen.findByLabelText('Robô Bradesco');
    expect(await within(painel).findByText(texto)).toBeInTheDocument();
  });
});

describe('Cadastros — ajustes da tela aprovada (#127)', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  const regras = (consulta: string) => readFileSync('src/pages/cadastros/proposta.css', 'utf8').split('@media ').filter((bloco) => bloco.startsWith(consulta)).join('');

  it('mostra o rótulo da busca de pedidos', async () => {
    mockApi({ papel: 'gestor' });
    window.history.replaceState(null, '', '/cadastros/pedidos');
    render(<App />);
    const rotulo = await screen.findByText('Buscar por CNPJ, razão social ou protocolo', { selector: 'label' });
    expect(rotulo).not.toHaveClass('sr-only');
    expect(screen.getByRole('searchbox', { name: 'Buscar por CNPJ, razão social ou protocolo' })).toBeInTheDocument();
  });

  it('o campo de busca não herda a altura do flex-basis global', () => {
    expect(readFileSync('src/pages/cadastros/proposta.css', 'utf8'))
      .toMatch(/\.cad-pedidos-filtros \.search-wrap \{\s*flex: none/);
  });

  it('avisa a falha do acompanhamento e dos indicadores em cartão', async () => {
    mockApi({ papel: 'gestor' });
    const original = globalThis.fetch;
    vi.stubGlobal('fetch', vi.fn((url: RequestInfo | URL, init?: RequestInit) => (
      /\/cadastros\/(acompanhamento|dashboard)/.test(String(url))
        ? Promise.resolve(new Response('{}', { status: 500 }))
        : original(url, init))));
    window.history.replaceState(null, '', '/cadastros');
    render(<App />);
    expect((await screen.findByText('Indicadores indisponíveis para este período.'))).toHaveClass('cad-mensagem');
    expect((await screen.findByText('Não foi possível carregar o acompanhamento.')).parentElement).toHaveClass('cad-mensagem');
  });

  it('no celular, o cartão da fila envolve o botão "Filtrar na matriz"', () => {
    const celular = regras('(max-width: 820px)');
    expect(celular).toMatch(/\.cad-decisoes \{[^}]*border: 1px solid/);
    expect(celular).toMatch(/\.cad-decisoes \.peca-decisoes \{[^}]*border: 0/);
  });

  it('no computador, o topo é compacto para a matriz subir', () => {
    const computador = regras('(min-width: 821px)');
    expect(computador).toMatch(/\.cad-indicadores \{[^}]*grid-template-columns: auto/);
    expect(computador).toMatch(/\.cad-decisoes \.peca-decisao-dentro \{[^}]*display: grid/);
  });

  it('não exibe estado vazio quando a lista de pedidos falha', async () => {
    mockApi({ papel: 'gestor' });
    const original = globalThis.fetch;
    vi.stubGlobal('fetch', vi.fn((url: RequestInfo | URL, init?: RequestInit) => (
      String(url).includes('/cadastros/pares?') ? Promise.resolve(new Response('{}', { status: 500 })) : original(url, init))));
    window.history.replaceState(null, '', '/cadastros/pedidos');
    render(<App />);
    expect(await screen.findByText('Não foi possível carregar os pedidos.')).toBeInTheDocument();
    expect(screen.queryByText('Nenhum pedido encontrado')).not.toBeInTheDocument();
  });

  it('indicadores do período começam recolhidos e comercial não vê decisões nem indicadores', async () => {
    const spy = mockApi({ papel: 'comercial', jaCadastrados: [{ par_id: PAR_ANALISE, pedido_id: PEDIDO_ID, protocolo: 'CAD-1', razao_social: 'Corretora Fictícia', cnpj: '11444777000161', seguradora: 'excelsior', status: 'pronto_para_envio', origem_sinal: 'robo', detectado_em: '2026-12-21T12:00:00Z' }] });
    window.history.replaceState(null, '', '/cadastros');
    const { unmount } = render(<App />);
    expect(await screen.findByRole('table', { name: 'Matriz por corretora e seguradora' })).toBeInTheDocument();
    expect(screen.queryByRole('region', { name: 'Pares já cadastrados para decisão' })).not.toBeInTheDocument();
    expect(screen.queryByRole('region', { name: 'Indicadores do dashboard de cadastro' })).not.toBeInTheDocument();
    expect(screen.queryByLabelText('Comercial')).not.toBeInTheDocument();
    expect(spy.mock.calls.some(([u]) => String(u).includes('/cadastros/dashboard'))).toBe(false);
    unmount();
    vi.restoreAllMocks();
    mockApi({ papel: 'gestor' });
    render(<App />);
    const resumo = await screen.findByText(/Indicadores do período/);
    expect(resumo.closest('details')).not.toHaveAttribute('open');
    fireEvent.click(resumo);
    expect(resumo.closest('details')).toHaveAttribute('open');
  });
});
