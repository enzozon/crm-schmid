import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from '../../App';

// Só dados fictícios.
const PEDIDO_ID = 'aaaaaaaa-0000-4000-8000-000000000010';
const PAR_AGUARDANDO = 'bbbbbbbb-0000-4000-8000-000000000011';
const PAR_POR_FORA = 'bbbbbbbb-0000-4000-8000-000000000012';
const DOC_CARTAO = 'dddddddd-0000-4000-8000-000000000011';
const DOC_SUSEP = 'dddddddd-0000-4000-8000-000000000012';
const DOC_CONTRATO = 'dddddddd-0000-4000-8000-000000000013';
const DOC_BANCARIO = 'dddddddd-0000-4000-8000-000000000014';
const DOC_FOTO = 'dddddddd-0000-4000-8000-000000000015';
const DOC_SOCIOS = 'dddddddd-0000-4000-8000-000000000016';
const SOCIO_1 = 'eeeeeeee-0000-4000-8000-000000000001';
const SOCIO_2 = 'eeeeeeee-0000-4000-8000-000000000002';

type Papel = 'gestor' | 'administrativo' | 'comercial';

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function pedidoEquipe(papel: Papel) {
  const interno = papel !== 'comercial';
  return {
    id: PEDIDO_ID,
    protocolo: 'EQP-2026-01',
    cnpj: '11444777000161',
    razao_social: 'CORRETORA FICTÍCIA EQUIPE LTDA',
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
    telefone: '2733330000',
    whatsapp: '27999990000',
    multicalculo: [],
    foco: [],
    producao_ano: null,
    simples: null,
    aliquota_iss: null,
    inscricao_municipal: null,
    origem: 'equipe' as const,
    duplicado_de: null,
    autopreenchimento_falhou: false,
    requisitos_versao: {},
    corretor_id: 'c-1',
    responsavel_id: 'u-com-1',
    token_expira_em: null,
    token_revogado_em: null,
    criado_em: '2026-12-20T12:00:00Z',
    pares: [
      {
        id: PAR_AGUARDANDO,
        pedido_id: PEDIDO_ID,
        seguradora: 'excelsior',
        cnpj: '11444777000161',
        status: 'em_analise',
        responsavel_id: null,
        protocolo_seguradora: null,
        corretor_avisado_em: null,
        corretor_avisado_obs: null,
        criado_em: '2026-12-20T12:00:00Z',
        atualizado_em: '2026-12-20T12:00:00Z',
        trava: 'sem_aceite',
        enviado_por_fora_em: null,
        historico: [
          {
            id: 1,
            par_id: PAR_AGUARDANDO,
            de: null,
            para: 'pendente',
            usuario_id: null,
            origem: 'interno',
            observacao: 'pedido criado pela equipe',
            criado_em: '2026-12-20T12:00:00Z',
          },
        ],
      },
      {
        id: PAR_POR_FORA,
        pedido_id: PEDIDO_ID,
        seguradora: 'bradesco',
        cnpj: '11444777000161',
        status: 'em_analise',
        responsavel_id: null,
        protocolo_seguradora: 'PROT-FORA-123',
        corretor_avisado_em: null,
        corretor_avisado_obs: null,
        criado_em: '2026-12-20T12:00:00Z',
        atualizado_em: '2026-12-20T12:00:00Z',
        trava: 'enviado_por_fora',
        enviado_por_fora_em: '2026-12-19',
        historico: [
          {
            id: 2,
            par_id: PAR_POR_FORA,
            de: null,
            para: 'em_analise',
            usuario_id: null,
            origem: 'interno',
            observacao: 'enviado por fora do CRM em 19/12/2026, protocolo PROT-FORA-123',
            criado_em: '2026-12-20T12:00:00Z',
          },
        ],
      },
    ],
    aceite: null,
    documentos: interno
      ? [
          {
            id: DOC_CARTAO,
            tipo: 'cartao_cnpj',
            mime: 'application/pdf',
            tamanho: 102400,
            sha256: 'a'.repeat(64),
            situacao: 'ok',
            excluir_em: null,
            criado_em: '2026-12-20T12:00:00Z',
            socio_id: null,
          },
          {
            id: DOC_SUSEP,
            tipo: 'comprovante_susep',
            mime: 'application/pdf',
            tamanho: 102400,
            sha256: 'b'.repeat(64),
            situacao: 'ok',
            excluir_em: null,
            criado_em: '2026-12-20T12:00:00Z',
            socio_id: null,
          },
          {
            id: DOC_CONTRATO,
            tipo: 'contrato_social',
            mime: 'application/pdf',
            tamanho: 102400,
            sha256: 'c'.repeat(64),
            situacao: 'ok',
            excluir_em: null,
            criado_em: '2026-12-20T12:00:00Z',
            socio_id: null,
          },
          {
            id: DOC_BANCARIO,
            tipo: 'comprovante_bancario',
            mime: 'application/pdf',
            tamanho: 102400,
            sha256: 'd'.repeat(64),
            situacao: 'ok',
            excluir_em: null,
            criado_em: '2026-12-20T12:00:00Z',
            socio_id: null,
          },
          {
            id: DOC_FOTO,
            tipo: 'cartao_cnpj',
            mime: 'image/png',
            tamanho: 102400,
            sha256: 'e'.repeat(64),
            situacao: 'ok',
            excluir_em: null,
            criado_em: '2026-12-20T12:00:00Z',
            socio_id: null,
          },
        ]
      : null,
    socios: interno ? [] : null,
  };
}

function cardDe(nome: string) {
  return screen.getByRole('heading', { name: nome }).closest('section')!;
}

describe('Pedido equipe, leitura local, divergências e documento_socios (spec 044)', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('mostra origem Equipe, faixa Aguardando aceite, gera e copia o link, e par enviado por fora não oferece robô', async () => {
    const writeText = vi.fn(async () => undefined);
    Object.defineProperty(navigator, 'clipboard', {
      value: { writeText },
      configurable: true,
    });

    window.history.replaceState(null, '', `/cadastros/pedidos/${PEDIDO_ID}`);
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method ?? 'GET').toUpperCase();

      if (url.endsWith('/auth/me')) {
        return json({ id: 'u-1', nome: 'Eva Administrativa', email: 'eva@exemplo.test', papel: 'administrativo' });
      }
      if (url.endsWith(`/cadastros/pedidos/${PEDIDO_ID}`) && method === 'GET') {
        return json(pedidoEquipe('administrativo'));
      }
      if (url.endsWith(`/cadastros/pedidos/${PEDIDO_ID}/divergencias`) && method === 'GET') {
        return json([]);
      }
      if (url.endsWith(`/cadastros/pedidos/${PEDIDO_ID}/extracoes`)) {
        return json([]);
      }
      if (url.endsWith('/previa')) return json(null);
      if (url.endsWith('/finalizacao')) return json(null);
      if (url.includes('/cadastros/robo/canario')) return json({ seguradora: 'excelsior', saudavel: true, ultima_execucao: null });
      if (url.endsWith(`/cadastros/pedidos/${PEDIDO_ID}/link`) && method === 'POST') {
        return json({ link: 'https://portal.exemplo.test/cadastro/completar#tok-123', expira_em: '2026-12-28T12:00:00Z' }, 201);
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);
    expect(await screen.findByText('Equipe')).toBeInTheDocument();

    const excelsior = within(cardDe('Excelsior'));
    expect(excelsior.getByText('Aguardando aceite da corretora')).toBeInTheDocument();
    expect(excelsior.getByText('Robô Excelsior')).toBeInTheDocument();

    const bradesco = within(cardDe('Bradesco'));
    expect(bradesco.getByText(/Enviado por fora do CRM/)).toBeInTheDocument();
    expect(bradesco.getByText('PROT-FORA-123')).toBeInTheDocument();
    expect(bradesco.getByText('19/12/2026')).toBeInTheDocument();
    expect(bradesco.queryByText('Robô Bradesco')).not.toBeInTheDocument();

    // Bradesco enviado por fora oferece "Concluído" e não oferece "Pronto para envio"
    fireEvent.click(bradesco.getByRole('button', { name: 'Mudar status' }));
    const dialogoStatus = within(await screen.findByRole('dialog', { name: /Mudar status — Bradesco/ }));
    expect(dialogoStatus.getByRole('radio', { name: 'Concluído' })).toBeInTheDocument();
    expect(dialogoStatus.queryByRole('radio', { name: 'Pronto para envio' })).not.toBeInTheDocument();
    fireEvent.click(dialogoStatus.getByRole('button', { name: 'Cancelar' }));

    // Gerar e copiar link
    const secaoAceite = within(screen.getByRole('region', { name: 'Aceite' }));
    fireEvent.click(secaoAceite.getByRole('button', { name: 'Gerar link para aceite' }));

    const campoLink = await secaoAceite.findByLabelText('Link para aceite da corretora');
    expect(campoLink).toHaveValue('https://portal.exemplo.test/cadastro/completar#tok-123');
    expect(writeText).toHaveBeenCalledWith('https://portal.exemplo.test/cadastro/completar#tok-123');
    const botaoCopiar = secaoAceite.getByRole('button', { name: 'Copiado' });
    fireEvent.click(botaoCopiar);
    await waitFor(() => expect(writeText).toHaveBeenCalledTimes(2));
  });

  it.each([
    ['sem_aceite', /aguarda o aceite da corretora/],
    ['enviado_por_fora', /enviado por fora/],
    ['divergencia_bloqueia', /divergência de CNPJ ou situação/],
  ] as const)('409 %s na mudança de status exibe mensagem clara', async (codigo, padrao) => {
    window.history.replaceState(null, '', `/cadastros/pedidos/${PEDIDO_ID}`);
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method ?? 'GET').toUpperCase();
      if (url.endsWith('/auth/me')) {
        return json({ id: 'u-1', nome: 'Gestor Teste', email: 'gestor@exemplo.test', papel: 'gestor' });
      }
      if (url.endsWith(`/cadastros/pedidos/${PEDIDO_ID}`)) return json(pedidoEquipe('gestor'));
      if (url.endsWith(`/cadastros/pedidos/${PEDIDO_ID}/divergencias`)) return json([]);
      if (url.endsWith(`/cadastros/pedidos/${PEDIDO_ID}/extracoes`)) return json([]);
      if (url.endsWith('/previa')) return json(null);
      if (url.endsWith('/finalizacao')) return json(null);
      if (url.includes('/cadastros/robo/canario')) return json({ seguradora: 'excelsior', saudavel: true, ultima_execucao: null });
      if (url.endsWith(`/cadastros/pares/${PAR_AGUARDANDO}/status`) && method === 'POST') {
        return json({ codigo }, 409);
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);
    fireEvent.click(within(await screen.findByRole('heading', { name: 'Excelsior' }).then((h) => h.closest('section')!)).getByRole('button', { name: 'Mudar status' }));
    const dialogo = within(await screen.findByRole('dialog', { name: /Mudar status — Excelsior/ }));
    fireEvent.click(dialogo.getByRole('radio', { name: 'Pronto para envio' }));
    fireEvent.click(dialogo.getByRole('button', { name: 'Confirmar' }));

    expect(await dialogo.findByRole('alert')).toHaveTextContent(padrao);
  });

  it('papel comercial não vê gerar link, ler documento nem divergências', async () => {
    window.history.replaceState(null, '', `/cadastros/pedidos/${PEDIDO_ID}`);
    const spy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) {
        return json({ id: 'u-com', nome: 'Comercial', email: 'com@exemplo.test', papel: 'comercial' });
      }
      if (url.endsWith(`/cadastros/pedidos/${PEDIDO_ID}`)) return json(pedidoEquipe('comercial'));
      return new Response(null, { status: 404 });
    });

    render(<App />);
    await screen.findByText('CORRETORA FICTÍCIA EQUIPE LTDA');

    expect(screen.queryByRole('button', { name: 'Gerar link para aceite' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Ler documento' })).not.toBeInTheDocument();
    expect(screen.queryByRole('region', { name: 'Divergências' })).not.toBeInTheDocument();
    expect(spy.mock.calls.some(([u]) => String(u).includes('/divergencias'))).toBe(false);
  });

  it('leitura de documento exibe botão só para PDF legível, permite marcar campos e salva pela edição sem gravar sozinho', async () => {
    window.history.replaceState(null, '', `/cadastros/pedidos/${PEDIDO_ID}`);
    let patchBody: Record<string, unknown> | null = null;
    let lerCalls = 0;

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method ?? 'GET').toUpperCase();
      if (url.endsWith('/auth/me')) {
        return json({ id: 'u-1', nome: 'Gestor', email: 'gestor@exemplo.test', papel: 'gestor' });
      }
      if (url.endsWith(`/cadastros/pedidos/${PEDIDO_ID}`) && method === 'GET') {
        return json(pedidoEquipe('gestor'));
      }
      if (url.endsWith(`/cadastros/pedidos/${PEDIDO_ID}`) && method === 'PATCH') {
        patchBody = JSON.parse(String(init?.body)) as Record<string, unknown>;
        return json({ campos_alterados: Object.keys(patchBody) });
      }
      if (url.endsWith(`/cadastros/pedidos/${PEDIDO_ID}/divergencias`)) return json([]);
      if (url.endsWith(`/cadastros/pedidos/${PEDIDO_ID}/extracoes`)) return json([]);
      if (url.endsWith('/previa')) return json(null);
      if (url.endsWith('/finalizacao')) return json(null);
      if (url.includes('/cadastros/robo/canario')) return json({ seguradora: 'excelsior', saudavel: true, ultima_execucao: null });
      if (url.endsWith(`/cadastros/pedidos/${PEDIDO_ID}/ler-documento/${DOC_CARTAO}`) && method === 'POST') {
        lerCalls += 1;
        return json({
          campos: [
            { campo: 'cnpj', valor: '11444777000161', trecho: 'CNPJ 11.444.777/0001-61', pagina: 1 },
            { campo: 'cidade', valor: 'SERRA', trecho: 'MUNICÍPIO SERRA', pagina: 1 },
            { campo: 'cep', valor: '29160000', trecho: 'CEP 29.160-000', pagina: 2 },
          ],
        });
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);
    const docsSecao = within(await screen.findByRole('region', { name: 'Documentos' }));
    // 3 PDFs legíveis (cartao_cnpj, comprovante_susep, contrato_social); comprovante_bancario e PNG não têm botão
    const botoesLer = docsSecao.getAllByRole('button', { name: 'Ler documento' });
    expect(botoesLer).toHaveLength(3);

    fireEvent.click(botoesLer[0]!);
    const dialogo = within(await screen.findByRole('dialog', { name: /Leitura do documento/ }));
    expect(await dialogo.findByText('SERRA')).toBeInTheDocument();
    expect(dialogo.getByText('Vitória')).toBeInTheDocument();
    expect(dialogo.getByText(/MUNICÍPIO SERRA/)).toBeInTheDocument();
    expect(dialogo.getByText('Página 2')).toBeInTheDocument();
    expect(dialogo.getByText('Apenas conferência')).toBeInTheDocument();

    // Nada começa marcado nem foi gravado sozinho
    const checkCidade = dialogo.getByRole('checkbox', { name: 'Cidade' });
    const checkCep = dialogo.getByRole('checkbox', { name: 'CEP' });
    expect(checkCidade).not.toBeChecked();
    expect(checkCep).not.toBeChecked();
    expect(patchBody).toBeNull();
    expect(lerCalls).toBe(1);

    // Marca só Cidade e aplica
    fireEvent.click(checkCidade);
    fireEvent.click(dialogo.getByRole('button', { name: 'Aplicar campos marcados' }));

    await waitFor(() => expect(patchBody).toEqual({ cidade: 'SERRA' }));
  });

  it.each([
    ['sem_texto', /não tem texto selecionável/],
    ['documento_ilegivel', /protegido por senha, corrompido ou acima do limite/],
    ['tipo_nao_lido', /não possui leitura automática/],
  ] as const)('422 %s na leitura de documento exibe mensagem clara', async (codigo, padrao) => {
    window.history.replaceState(null, '', `/cadastros/pedidos/${PEDIDO_ID}`);
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method ?? 'GET').toUpperCase();
      if (url.endsWith('/auth/me')) return json({ id: 'u-1', nome: 'Gestor', email: 'g@exemplo.test', papel: 'gestor' });
      if (url.endsWith(`/cadastros/pedidos/${PEDIDO_ID}`)) return json(pedidoEquipe('gestor'));
      if (url.endsWith(`/cadastros/pedidos/${PEDIDO_ID}/divergencias`)) return json([]);
      if (url.endsWith(`/cadastros/pedidos/${PEDIDO_ID}/extracoes`)) return json([]);
      if (url.endsWith('/previa')) return json(null);
      if (url.endsWith('/finalizacao')) return json(null);
      if (url.includes('/cadastros/robo/canario')) return json({ seguradora: 'excelsior', saudavel: true, ultima_execucao: null });
      if (url.includes('/ler-documento/') && method === 'POST') return json({ detail: codigo }, 422);
      return new Response(null, { status: 404 });
    });

    render(<App />);
    const botoesLer = await screen.findAllByRole('button', { name: 'Ler documento' });
    fireEvent.click(botoesLer[0]!);
    const dialogo = within(await screen.findByRole('dialog', { name: /Leitura do documento/ }));
    expect(await dialogo.findByRole('alert')).toHaveTextContent(padrao);
  });

  it('divergências destaca as que bloqueiam sem botão e permite marcar as outras como conferidas', async () => {
    window.history.replaceState(null, '', `/cadastros/pedidos/${PEDIDO_ID}`);
    let conferida = false;

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method ?? 'GET').toUpperCase();
      if (url.endsWith('/auth/me')) return json({ id: 'u-1', nome: 'Eva Adm', email: 'eva@exemplo.test', papel: 'administrativo' });
      if (url.endsWith(`/cadastros/pedidos/${PEDIDO_ID}`)) return json(pedidoEquipe('administrativo'));
      if (url.endsWith(`/cadastros/pedidos/${PEDIDO_ID}/extracoes`)) return json([]);
      if (url.endsWith('/previa')) return json(null);
      if (url.endsWith('/finalizacao')) return json(null);
      if (url.includes('/cadastros/robo/canario')) return json({ seguradora: 'excelsior', saudavel: true, ultima_execucao: null });
      if (url.endsWith(`/cadastros/pedidos/${PEDIDO_ID}/divergencias`) && method === 'GET') {
        return json([
          {
            campo: 'situacao',
            valores: [{ fonte: 'receita', valor: 'INAPTA' }],
            bloqueia: true,
            conferida_por: null,
            conferida_em: null,
          },
          {
            campo: 'cidade',
            valores: [
              { fonte: 'documento', valor: 'SERRA', documento_id: DOC_CARTAO, documento_tipo: 'cartao_cnpj', trecho: 'MUNICÍPIO SERRA', pagina: 1 },
              { fonte: 'ficha', valor: 'Vitória' },
            ],
            bloqueia: false,
            conferida_por: conferida ? 'Eva Adm' : null,
            conferida_em: conferida ? '2026-12-21T14:00:00Z' : null,
          },
        ]);
      }
      if (url.endsWith(`/cadastros/pedidos/${PEDIDO_ID}/divergencias/cidade/conferir`) && method === 'POST') {
        conferida = true;
        return new Response(null, { status: 204 });
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);
    const divSecao = within(await screen.findByRole('region', { name: 'Divergências' }));
    const itemSituacao = (await divSecao.findByText('Situação na Receita')).closest('li')!;
    expect(itemSituacao).toHaveClass('cad-div-bloqueia');
    expect(within(itemSituacao).getByText('Bloqueia o preparo')).toBeInTheDocument();
    expect(within(itemSituacao).getByText(/corrija a ficha ou remova o documento errado/)).toBeInTheDocument();
    expect(within(itemSituacao).queryByRole('button')).not.toBeInTheDocument();

    const itemCidade = divSecao.getByText('Cidade').closest('li')!;
    expect(within(itemCidade).getByText('SERRA')).toBeInTheDocument();
    expect(within(itemCidade).getByText('Vitória')).toBeInTheDocument();

    fireEvent.click(within(itemCidade).getByRole('button', { name: 'Marcar como conferida' }));
    expect(await divSecao.findByText(/Conferida por/)).toHaveTextContent(/Eva Adm/);
  });

  it('pedido importado com documento_socios exibe aviso Suhai/Bradesco e atalhos para anexar RG/CPF no sócio certo', async () => {
    window.history.replaceState(null, '', `/cadastros/pedidos/${PEDIDO_ID}`);
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method ?? 'GET').toUpperCase();
      if (url.endsWith('/auth/me')) return json({ id: 'u-1', nome: 'Gestor', email: 'g@exemplo.test', papel: 'gestor' });
      if (url.endsWith(`/cadastros/pedidos/${PEDIDO_ID}`) && method === 'GET') {
        return json({
          ...pedidoEquipe('gestor'),
          origem: 'importado',
          pares: [],
          socios: [
            { id: SOCIO_1, ordem: 1, tipo: 'responsavel_tecnico', responsavel: true, nome: 'Ana Sócia', quota: '5000.00', susep: '12345' },
            { id: SOCIO_2, ordem: 2, tipo: 'sem_susep', responsavel: false, nome: 'Beto Sócio', quota: '5000.00', susep: null },
          ],
          documentos: [
            {
              id: DOC_SOCIOS,
              tipo: 'documento_socios',
              mime: 'application/pdf',
              tamanho: 50000,
              sha256: 'f'.repeat(64),
              situacao: 'ok',
              excluir_em: null,
              criado_em: '2026-12-20T12:00:00Z',
              socio_id: null,
            },
          ],
        });
      }
      if (url.endsWith(`/cadastros/pedidos/${PEDIDO_ID}/divergencias`)) return json([]);
      if (url.endsWith(`/cadastros/pedidos/${PEDIDO_ID}/extracoes`)) return json([]);
      if (url.endsWith(`/cadastros/pedidos/${PEDIDO_ID}/documentos/tipos`)) {
        return json([
          { tipo: 'contrato_social', max: 1, usados: 0 },
          { tipo: 'socio_rg', max: 2, usados: 0 },
          { tipo: 'socio_cpf', max: 2, usados: 0 },
        ]);
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);
    const docsSecao = within(await screen.findByRole('region', { name: 'Documentos' }));
    expect(await docsSecao.findByText(/Suhai e Bradesco exigem RG e CPF/)).toBeInTheDocument();

    const atalhoCpfBeto = docsSecao.getByRole('button', { name: 'Anexar CPF — Beto Sócio' });
    fireEvent.click(atalhoCpfBeto);

    const dialogo = within(await screen.findByRole('dialog', { name: 'Anexar documento' }));
    const selectTipo = await dialogo.findByLabelText('Tipo de documento');
    expect(selectTipo).toHaveValue('socio_cpf');
    const selectSocio = dialogo.getByLabelText('Sócio');
    expect(selectSocio).toHaveValue(SOCIO_2);
  });

  it('pedido equipe permite remover documento com confirmação e recarrega pedido e divergências', async () => {
    window.history.replaceState(null, '', `/cadastros/pedidos/${PEDIDO_ID}`);
    let removido = false;
    let pedidoGets = 0;
    let divGets = 0;

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method ?? 'GET').toUpperCase();
      if (url.endsWith('/auth/me')) {
        return json({ id: 'u-1', nome: 'Eva Adm', email: 'eva@exemplo.test', papel: 'administrativo' });
      }
      if (url.endsWith(`/cadastros/pedidos/${PEDIDO_ID}`) && method === 'GET') {
        pedidoGets += 1;
        const base = pedidoEquipe('administrativo');
        return json({
          ...base,
          documentos: removido
            ? base.documentos!.filter((d) => d.id !== DOC_CARTAO)
            : base.documentos,
        });
      }
      if (url.endsWith(`/cadastros/pedidos/${PEDIDO_ID}/divergencias`) && method === 'GET') {
        divGets += 1;
        return json(
          removido
            ? []
            : [
                {
                  campo: 'cnpj',
                  valores: [
                    { fonte: 'documento', valor: '99999999000199', documento_id: DOC_CARTAO, documento_tipo: 'cartao_cnpj' },
                    { fonte: 'pedido', valor: '11444777000161' },
                  ],
                  bloqueia: true,
                  conferida_por: null,
                  conferida_em: null,
                },
              ],
        );
      }
      if (url.endsWith(`/cadastros/pedidos/${PEDIDO_ID}/extracoes`)) return json([]);
      if (url.endsWith('/previa')) return json(null);
      if (url.endsWith('/finalizacao')) return json(null);
      if (url.includes('/cadastros/robo/canario')) {
        return json({ seguradora: 'excelsior', saudavel: true, ultima_execucao: null });
      }
      if (url.endsWith(`/cadastros/pedidos/${PEDIDO_ID}/documentos/${DOC_CARTAO}`) && method === 'DELETE') {
        removido = true;
        return new Response(null, { status: 204 });
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);
    const docsSecao = within(await screen.findByRole('region', { name: 'Documentos' }));
    expect(docsSecao.getAllByRole('button', { name: 'Remover' })).toHaveLength(5);

    const divSecao = within(screen.getByRole('region', { name: 'Divergências' }));
    expect(await divSecao.findByText('Bloqueia o preparo')).toBeInTheDocument();

    // Cancela antes de remover
    fireEvent.click(docsSecao.getAllByRole('button', { name: 'Remover' })[0]!);
    const dialogoCancelar = within(await screen.findByRole('dialog', { name: 'Remover documento' }));
    fireEvent.click(dialogoCancelar.getByRole('button', { name: 'Cancelar' }));
    expect(removido).toBe(false);

    // Confirma remoção e verifica recarga de pedido e divergências
    const getsAntes = pedidoGets;
    const divsAntes = divGets;
    fireEvent.click(docsSecao.getAllByRole('button', { name: 'Remover' })[0]!);
    const dialogoConfirmar = within(await screen.findByRole('dialog', { name: 'Remover documento' }));
    fireEvent.click(dialogoConfirmar.getByRole('button', { name: 'Confirmar remoção' }));

    await waitFor(() => expect(removido).toBe(true));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    await waitFor(() => expect(docsSecao.getAllByRole('button', { name: 'Remover' })).toHaveLength(4));
    expect(pedidoGets).toBeGreaterThan(getsAntes);
    expect(divGets).toBeGreaterThan(divsAntes);
    expect(await divSecao.findByText('Nenhuma divergência encontrada.')).toBeInTheDocument();
  });

  it.each([
    [404, 'Sem permissão', 'O documento já não está no pedido.'],
    [409, 'par_liberado', 'Este documento já valeu para uma seguradora liberada e não pode ser removido.'],
    [409, 'robo_em_execucao', 'O robô está usando o pedido. Tente quando ele terminar.'],
  ] as const)('remoção de documento com erro %i %s exibe mensagem clara', async (status, detail, esperado) => {
    window.history.replaceState(null, '', `/cadastros/pedidos/${PEDIDO_ID}`);
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method ?? 'GET').toUpperCase();
      if (url.endsWith('/auth/me')) return json({ id: 'u-1', nome: 'Gestor', email: 'g@exemplo.test', papel: 'gestor' });
      if (url.endsWith(`/cadastros/pedidos/${PEDIDO_ID}`)) return json(pedidoEquipe('gestor'));
      if (url.endsWith(`/cadastros/pedidos/${PEDIDO_ID}/divergencias`)) return json([]);
      if (url.endsWith(`/cadastros/pedidos/${PEDIDO_ID}/extracoes`)) return json([]);
      if (url.endsWith('/previa')) return json(null);
      if (url.endsWith('/finalizacao')) return json(null);
      if (url.includes('/cadastros/robo/canario')) return json({ seguradora: 'excelsior', saudavel: true, ultima_execucao: null });
      if (url.includes(`/cadastros/pedidos/${PEDIDO_ID}/documentos/`) && method === 'DELETE') {
        return json({ detail }, status);
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);
    const docsSecao = within(await screen.findByRole('region', { name: 'Documentos' }));
    fireEvent.click(docsSecao.getAllByRole('button', { name: 'Remover' })[0]!);
    const dialogo = within(await screen.findByRole('dialog', { name: 'Remover documento' }));
    fireEvent.click(dialogo.getByRole('button', { name: 'Confirmar remoção' }));

    expect(await dialogo.findByRole('alert')).toHaveTextContent(esperado);
  });

  it.each(['portal', 'importado'] as const)('botão Remover não aparece em pedido de origem %s', async (origem) => {
    window.history.replaceState(null, '', `/cadastros/pedidos/${PEDIDO_ID}`);
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) return json({ id: 'u-1', nome: 'Gestor', email: 'g@exemplo.test', papel: 'gestor' });
      if (url.endsWith(`/cadastros/pedidos/${PEDIDO_ID}`)) {
        return json({ ...pedidoEquipe('gestor'), origem });
      }
      if (url.endsWith(`/cadastros/pedidos/${PEDIDO_ID}/divergencias`)) return json([]);
      if (url.endsWith(`/cadastros/pedidos/${PEDIDO_ID}/extracoes`)) return json([]);
      if (url.endsWith('/previa')) return json(null);
      if (url.endsWith('/finalizacao')) return json(null);
      if (url.includes('/cadastros/robo/canario')) return json({ seguradora: 'excelsior', saudavel: true, ultima_execucao: null });
      return new Response(null, { status: 404 });
    });

    render(<App />);
    const docsSecao = within(await screen.findByRole('region', { name: 'Documentos' }));
    await docsSecao.findAllByRole('button', { name: 'Baixar' });
    expect(docsSecao.queryByRole('button', { name: 'Remover' })).not.toBeInTheDocument();
  });

  it('503 ocupado exibe mensagem de outra leitura em andamento em status, robô, ler documento, divergências e conferir', async () => {
    const ocupadoMsg = 'Outra leitura de documento está em andamento. Tente de novo em alguns segundos.';
    let falharDivergencias = true;

    window.history.replaceState(null, '', `/cadastros/pedidos/${PEDIDO_ID}`);
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method ?? 'GET').toUpperCase();
      if (url.endsWith('/auth/me')) return json({ id: 'u-1', nome: 'Gestor', email: 'g@exemplo.test', papel: 'gestor' });
      if (url.endsWith(`/cadastros/pedidos/${PEDIDO_ID}`) && method === 'GET') {
        const base = pedidoEquipe('gestor');
        return json({
          ...base,
          pares: base.pares.map((p) =>
            p.id === PAR_AGUARDANDO ? { ...p, status: 'pronto_para_envio', trava: null } : p,
          ),
        });
      }
      if (url.endsWith(`/cadastros/pedidos/${PEDIDO_ID}/extracoes`)) return json([]);
      if (url.endsWith('/previa')) return json(null);
      if (url.endsWith('/finalizacao')) return json(null);
      if (url.includes('/cadastros/robo/canario')) return json({ seguradora: 'excelsior', saudavel: true, ultima_execucao: null });
      if (url.endsWith(`/cadastros/pedidos/${PEDIDO_ID}/divergencias`) && method === 'GET') {
        if (falharDivergencias) return json({ detail: 'ocupado' }, 503);
        return json([
          {
            campo: 'cidade',
            valores: [{ fonte: 'documento', valor: 'SERRA', documento_id: DOC_CARTAO, documento_tipo: 'cartao_cnpj' }, { fonte: 'ficha', valor: 'Vitória' }],
            bloqueia: false,
            conferida_por: null,
            conferida_em: null,
          },
        ]);
      }
      if (url.endsWith(`/cadastros/pedidos/${PEDIDO_ID}/divergencias/cidade/conferir`) && method === 'POST') {
        return json({ detail: 'ocupado' }, 503);
      }
      if (url.endsWith(`/cadastros/pares/${PAR_AGUARDANDO}/status`) && method === 'POST') {
        return json({ detail: 'ocupado' }, 503);
      }
      if (url.endsWith(`/cadastros/pares/${PAR_AGUARDANDO}/robo`) && method === 'POST') {
        return json({ detail: 'ocupado' }, 503);
      }
      if (url.includes('/ler-documento/') && method === 'POST') {
        return json({ detail: 'ocupado' }, 503);
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    // 1. Divergências GET 503 ocupado
    const divSecao = within(await screen.findByRole('region', { name: 'Divergências' }));
    expect(await divSecao.findByText(ocupadoMsg)).toBeInTheDocument();

    // Recarrega divergências e testa 2. Conferir POST 503 ocupado
    falharDivergencias = false;
    fireEvent.click(divSecao.getByRole('button', { name: 'Tentar novamente' }));
    fireEvent.click(await divSecao.findByRole('button', { name: 'Marcar como conferida' }));
    expect(await divSecao.findByText(ocupadoMsg)).toBeInTheDocument();

    // 3. Robô POST 503 ocupado
    const excelsior = within(cardDe('Excelsior'));
    fireEvent.click(excelsior.getByRole('button', { name: 'Disparar (preparar)' }));
    expect(await excelsior.findByText(ocupadoMsg)).toBeInTheDocument();

    // 4. Status POST 503 ocupado
    fireEvent.click(excelsior.getByRole('button', { name: 'Mudar status' }));
    const dialogStatus = within(await screen.findByRole('dialog', { name: /Mudar status — Excelsior/ }));
    fireEvent.click(dialogStatus.getByRole('radio', { name: 'Em análise' }));
    fireEvent.click(dialogStatus.getByRole('button', { name: 'Confirmar' }));
    expect(await dialogStatus.findByRole('alert')).toHaveTextContent(ocupadoMsg);
    fireEvent.click(dialogStatus.getByRole('button', { name: 'Cancelar' }));

    // 5. Ler documento POST 503 ocupado
    const docsSecao = within(screen.getByRole('region', { name: 'Documentos' }));
    fireEvent.click(docsSecao.getAllByRole('button', { name: 'Ler documento' })[0]!);
    const dialogLeitura = within(await screen.findByRole('dialog', { name: /Leitura do documento/ }));
    expect(await dialogLeitura.findByRole('alert')).toHaveTextContent(ocupadoMsg);
  });
});
