import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { Corretor, DadosBancarios, Interacao, ResponsavelOut } from '../api/types';
import { App } from '../App';

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

const COMERCIAL_ME = {
  id: 'u-com-1',
  nome: 'Bruno Comercial',
  email: 'bruno@exemplo.test',
  papel: 'comercial' as const,
};

const ADMIN_ME = {
  id: 'u-adm-1',
  nome: 'Eva Administrativa',
  email: 'eva@exemplo.test',
  papel: 'administrativo' as const,
};

const RESPONSAVEIS: ResponsavelOut[] = [
  { id: 'u-com-1', nome: 'Bruno Comercial' },
  { id: 'u-com-2', nome: 'Carla Comercial' },
];

const CORRETOR_PF: Corretor = {
  id: 'c-1',
  tipo: 'pf',
  nome: 'Lucas Fictício',
  nome_fantasia: null,
  documento: '52998224725',
  susep: null,
  nascimento: '1990-05-14',
  email: 'lucas@exemplo.test',
  telefone: '(11) 90000-0001',
  whatsapp: '(11) 90000-0001',
  cep: '01001000',
  logradouro: 'Rua Fictícia',
  numero: '100',
  complemento: null,
  bairro: 'Centro',
  cidade: 'São Paulo',
  uf: 'SP',
  etapa: 'negociando',
  responsavel: { id: 'u-com-1', nome: 'Bruno Comercial', valido: true },
  fim_parceria_em: null,
  anonimizado_em: null,
  criado_em: '2026-11-01T10:00:00Z',
  atualizado_em: '2026-11-30T10:00:00Z',
};

const CORRETOR_ANONIMIZADO: Corretor = {
  ...CORRETOR_PF,
  id: 'c-anon',
  nome: 'Corretor anonimizado',
  documento: null,
  susep: null,
  nascimento: null,
  email: null,
  telefone: null,
  whatsapp: null,
  cep: null,
  logradouro: null,
  numero: null,
  complemento: null,
  bairro: null,
  cidade: null,
  uf: null,
  etapa: 'encerrado',
  fim_parceria_em: '2021-01-10',
  anonimizado_em: '2026-11-20T09:00:00Z',
};

const DADOS_BANCARIOS_INICIAIS: DadosBancarios = {
  banco: '001',
  agencia: '1234',
  conta: '56789-0',
  tipo_conta: 'corrente',
  pix: 'pix-ficticio@exemplo.test',
  titular_tipo: 'corretor',
  titular_razao_social: null,
  titular_cnpj: null,
  atualizado_em: '2026-11-28T14:30:00Z',
  atualizado_por: { id: 'u-adm-1', nome: 'Eva Administrativa' },
};

describe('CorretorPage (/corretores/:id)', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('comercial NÃO vê aba Bancário nem Trocar responsável, mas registra interação e trata erro ao ativar sem SUSEP', async () => {
    window.history.replaceState(null, '', '/corretores/c-1');

    let interacoesDb: Interacao[] = [
      {
        id: 1,
        tipo: 'ligacao',
        em: '2026-11-29T12:00:00Z',
        resumo: 'Primeiro contato comercial.',
        autor: { id: 'u-com-1', nome: 'Bruno Comercial' },
      },
    ];

    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method ?? 'GET').toUpperCase();

      if (url.endsWith('/auth/me')) {
        return jsonResponse(COMERCIAL_ME);
      }
      if (url.endsWith('/corretores/c-1') && method === 'GET') {
        return jsonResponse(CORRETOR_PF);
      }
      if (url.endsWith('/corretores/c-1') && method === 'PATCH') {
        return jsonResponse(
          { detail: [{ loc: ['body'], msg: 'Value error, SUSEP obrigatória para corretor ativo' }] },
          422,
        );
      }
      if (url.includes('/corretores/c-1/interacoes') && method === 'GET') {
        return jsonResponse({ itens: interacoesDb, total: interacoesDb.length });
      }
      if (url.endsWith('/corretores/c-1/interacoes') && method === 'POST') {
        const nova: Interacao = {
          id: 2,
          tipo: 'whatsapp',
          em: '2026-11-30T11:30:00Z',
          resumo: 'Enviou proposta inicial.',
          autor: { id: 'u-com-1', nome: 'Bruno Comercial' },
        };
        interacoesDb = [nova, ...interacoesDb];
        return jsonResponse(nova, 201);
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(
      await screen.findByRole('heading', { name: 'Lucas Fictício' }, { timeout: 3000 }),
    ).toBeInTheDocument();
    expect(screen.getByText('529.982.247-25')).toBeInTheDocument();

    // Comercial NÃO vê aba Bancário nem Trocar responsável
    expect(screen.queryByRole('tab', { name: 'Bancário' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Trocar responsável' })).not.toBeInTheDocument();

    // Troca rápida de etapa para ativo sem SUSEP exibe erro da API
    fireEvent.change(screen.getByLabelText('Etapa do corretor'), {
      target: { value: 'ativo' },
    });
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'SUSEP obrigatória para corretor ativo',
    );

    // Abre a aba Interações pelo teclado e registra nova interação.
    fireEvent.keyDown(screen.getByRole('tab', { name: 'Dados' }), { key: 'ArrowRight' });
    expect(screen.getByRole('tab', { name: 'Interações', selected: true })).toHaveFocus();
    expect(await screen.findByText('Primeiro contato comercial.')).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText('Tipo de contato'), {
      target: { value: 'whatsapp' },
    });
    fireEvent.change(screen.getByLabelText('Resumo'), {
      target: { value: 'Enviou proposta inicial.' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Registrar interação' }));

    expect(await screen.findByText('Enviou proposta inicial.')).toBeInTheDocument();

    // Nunca consultou dados bancários nem responsáveis
    expect(
      fetchSpy.mock.calls.some(([input]) => {
        const u = typeof input === 'string' ? input : input.toString();
        return u.includes('/dados-bancarios') || u.includes('/usuarios/responsaveis');
      }),
    ).toBe(false);
  });

  it('administrativo vê Trocar responsável e aba Bancário que carrega só ao abrir, com titular corretora e alterado em/por', async () => {
    window.history.replaceState(null, '', '/corretores/c-1');

    let corretorDb = { ...CORRETOR_PF };
    let bancarioGetCount = 0;

    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method ?? 'GET').toUpperCase();

      if (url.endsWith('/auth/me')) {
        return jsonResponse(ADMIN_ME);
      }
      if (url.endsWith('/corretores/c-1') && method === 'GET') {
        return jsonResponse(corretorDb);
      }
      if (url.endsWith('/usuarios/responsaveis') && method === 'GET') {
        return jsonResponse(RESPONSAVEIS);
      }
      if (url.endsWith('/corretores/c-1/responsavel') && method === 'PUT') {
        corretorDb = {
          ...corretorDb,
          responsavel: { id: 'u-com-2', nome: 'Carla Comercial', valido: true },
        };
        return jsonResponse(corretorDb);
      }
      if (url.endsWith('/corretores/c-1/dados-bancarios') && method === 'GET') {
        bancarioGetCount += 1;
        return jsonResponse(DADOS_BANCARIOS_INICIAIS);
      }
      if (url.endsWith('/corretores/c-1/dados-bancarios') && method === 'PUT') {
        const body = JSON.parse(String(init?.body)) as Record<string, unknown>;
        return jsonResponse({
          ...body,
          atualizado_em: '2026-11-30T12:00:00Z',
          atualizado_por: { id: 'u-adm-1', nome: 'Eva Administrativa' },
        });
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(
      await screen.findByRole('heading', { name: 'Lucas Fictício' }, { timeout: 3000 }),
    ).toBeInTheDocument();

    // Administrativo vê aba Bancário e botão Trocar responsável
    const tabBancario = screen.getByRole('tab', { name: 'Bancário' });
    const trocarBtn = screen.getByRole('button', { name: 'Trocar responsável' });
    expect(tabBancario).toBeInTheDocument();
    expect(trocarBtn).toBeInTheDocument();

    // Dados bancários NÃO foram carregados antes de abrir a aba
    expect(bancarioGetCount).toBe(0);

    // Trocar responsável
    fireEvent.click(trocarBtn);
    const respDialog = screen.getByRole('dialog');
    const respSelect = within(respDialog).getByLabelText('Novo responsável comercial');
    await waitFor(() => {
      expect(within(respSelect).getByRole('option', { name: 'Carla Comercial' })).toBeInTheDocument();
    });
    fireEvent.change(respSelect, { target: { value: 'u-com-2' } });
    fireEvent.click(within(respDialog).getByRole('button', { name: 'Confirmar troca' }));

    await waitFor(() => {
      expect(screen.getByText('Carla Comercial')).toBeInTheDocument();
    });

    // Agora abre aba Bancário -> carrega GET /dados-bancarios
    fireEvent.click(tabBancario);

    expect(await screen.findByText(/Alterado em/i)).toHaveTextContent('Eva Administrativa');
    expect(bancarioGetCount).toBe(1);

    // Seleciona titular Corretora (PJ) e preenche razão social + CNPJ com máscara
    fireEvent.click(screen.getByLabelText('Corretora (PJ)'));
    fireEvent.change(screen.getByLabelText('Razão social da corretora'), {
      target: { value: 'Corretora Parceira Fictícia Ltda' },
    });
    const cnpjTitularInput = screen.getByLabelText('CNPJ da corretora');
    fireEvent.change(cnpjTitularInput, { target: { value: '11444777000161' } });
    expect(cnpjTitularInput).toHaveValue('11.444.777/0001-61');

    fireEvent.click(screen.getByRole('button', { name: 'Salvar dados bancários' }));

    expect(await screen.findByText('Dados bancários salvos com sucesso.')).toBeInTheDocument();
    expect(fetchSpy).toHaveBeenCalledWith(
      'http://localhost:8000/corretores/c-1/dados-bancarios',
      expect.objectContaining({
        method: 'PUT',
        credentials: 'include',
        headers: expect.objectContaining({ 'X-Requested-With': 'crm' }),
      }),
    );
    // Não releu após gravar (evita auditoria duplicada)
    expect(bancarioGetCount).toBe(1);
  });

  it('corretor anonimizado fica totalmente somente leitura', async () => {
    window.history.replaceState(null, '', '/corretores/c-anon');

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) {
        return jsonResponse(ADMIN_ME);
      }
      if (url.endsWith('/corretores/c-anon')) {
        return jsonResponse(CORRETOR_ANONIMIZADO);
      }
      if (url.includes('/corretores/c-anon/interacoes')) {
        return jsonResponse({
          itens: [
            {
              id: 10,
              tipo: 'ligacao',
              em: '2021-01-05T10:00:00Z',
              resumo: null,
              autor: { id: 'u-com-1', nome: 'Bruno Comercial' },
            },
          ],
          total: 1,
        });
      }
      if (url.endsWith('/corretores/c-anon/dados-bancarios')) {
        return new Response(null, { status: 204 });
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(await screen.findByRole('heading', { name: 'Corretor anonimizado' })).toBeInTheDocument();
    expect(screen.getByText(/em modo somente leitura/i)).toBeInTheDocument();
    expect(screen.queryByLabelText('Etapa do corretor')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Editar dados' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Trocar responsável' })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('tab', { name: 'Interações' }));
    expect(await screen.findByText('Resumo anonimizado')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Registrar interação' })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('tab', { name: 'Bancário' }));
    expect(
      await screen.findByText('Nenhum dado bancário cadastrado para este corretor.'),
    ).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Salvar dados bancários' })).not.toBeInTheDocument();
  });

  it('exibe tela de não encontrado quando a API responde 404', async () => {
    window.history.replaceState(null, '', '/corretores/c-outra-carteira');

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) {
        return jsonResponse(COMERCIAL_ME);
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(
      await screen.findByRole('heading', { name: 'Corretor não encontrado' }),
    ).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Voltar para a carteira' })).toHaveAttribute(
      'href',
      '/corretores',
    );
  });

  it('exibe seções da ficha (Situação nas seguradoras, Contatos, Agenda de visitas) e botão Voltar à base', async () => {
    window.history.replaceState({ from: '/base-corretores' }, '', '/corretores/c-1');

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) {
        return jsonResponse(COMERCIAL_ME);
      }
      if (url.endsWith('/corretores/c-1')) {
        return jsonResponse({
          ...CORRETOR_PF,
          tipo: 'pj',
          nome: 'ALPHA CORRETORA LTDA',
          documento: '11444777000161',
          susep: '202012345',
        });
      }
      if (url.endsWith('/base-corretores/c-1')) {
        return jsonResponse({
          id: 'c-1',
          situacoes: [
            { seguradora: 'bradesco', situacao: 'cadastrado', fonte: 'portal' },
            { seguradora: 'suhai', situacao: 'em_processo', fonte: null },
            { seguradora: 'mapfre', situacao: null, fonte: null },
          ],
          contatos: [
            {
              id: 'ct-1',
              nome: 'Mariana Sócia',
              telefone: '(27) 99999-0001',
              email: 'mariana@alpha.test',
              cargo: 'Diretora Comercial',
              principal: true,
            },
          ],
          ultima_visita: '2026-11-10',
          intervalo_visita_dias: 30,
          proxima_visita: '2026-12-10',
        });
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(
      await screen.findByRole('heading', { name: 'ALPHA CORRETORA LTDA' }),
    ).toBeInTheDocument();

    // Botão Voltar à base via router state
    const backBtn = screen.getByRole('link', { name: 'Voltar à base' });
    expect(backBtn).toHaveAttribute('href', '/base-corretores');

    // Situação nas seguradoras (logos + chips)
    const sitHeading = await screen.findByRole('heading', { name: 'Situação nas seguradoras' });
    const sitSection = sitHeading.closest('section')!;
    expect(within(sitSection).getByAltText('Bradesco')).toHaveAttribute(
      'src',
      '/seguradoras/bradesco.svg',
    );
    expect(within(sitSection).getByText('Cadastrado')).toHaveStyle({
      backgroundColor: 'rgb(17, 115, 75)',
      color: 'rgb(255, 255, 255)',
    });
    expect(within(sitSection).getByText('Em processo')).toHaveStyle({
      backgroundColor: 'rgb(255, 229, 160)',
      color: 'rgb(71, 56, 34)',
    });
    expect(within(sitSection).getByText('Sem informação')).toBeInTheDocument();

    // Agenda de visitas (última, próxima, intervalo)
    const visitasSection = screen
      .getByRole('heading', { name: 'Agenda de visitas' })
      .closest('section')!;
    expect(within(visitasSection).getByText('10/11/2026')).toBeInTheDocument();
    expect(within(visitasSection).getByText('10/12/2026')).toBeInTheDocument();
    expect(within(visitasSection).getByText('A cada 30 dias')).toBeInTheDocument();

    // Contatos da ficha
    const contatosSection = screen
      .getByRole('heading', { name: /Contatos/i })
      .closest('section')!;
    expect(within(contatosSection).getByText('Mariana Sócia')).toBeInTheDocument();
    expect(within(contatosSection).getByText('Principal')).toBeInTheDocument();
    expect(within(contatosSection).getByText('Diretora Comercial')).toBeInTheDocument();
    expect(within(contatosSection).getByText('(27) 99999-0001')).toBeInTheDocument();
    expect(within(contatosSection).getByText('mariana@alpha.test')).toBeInTheDocument();

    // Identificação existente preservada
    expect(screen.getByRole('heading', { name: 'Identificação' })).toBeInTheDocument();
  });

  it('oculta seções da base sem quebrar a página quando GET /base-corretores/:id retorna 403', async () => {
    window.history.replaceState(null, '', '/corretores/c-1');

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) {
        return jsonResponse(COMERCIAL_ME);
      }
      if (url.endsWith('/corretores/c-1')) {
        return jsonResponse(CORRETOR_PF);
      }
      if (url.endsWith('/base-corretores/c-1')) {
        return new Response(null, { status: 403 });
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(
      await screen.findByRole('heading', { name: 'Lucas Fictício' }),
    ).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Identificação' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Voltar para a carteira' })).toHaveAttribute(
      'href',
      '/corretores',
    );
    expect(
      screen.queryByRole('heading', { name: 'Situação nas seguradoras' }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole('heading', { name: 'Agenda de visitas' }),
    ).not.toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('marca Base de Corretores no menu ao vir da base e restringe botão Editar para comercial fora da carteira', async () => {
    window.history.replaceState({ from: '/base-corretores' }, '', '/corretores/c-1');

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) {
        return jsonResponse(COMERCIAL_ME);
      }
      if (url.endsWith('/corretores/c-1')) {
        return jsonResponse({
          ...CORRETOR_PF,
          tipo: 'pj',
          nome: 'CORRETORA PROPRIA LTDA',
          responsavel: { id: 'u-com-1', nome: 'Bruno Comercial', valido: true },
        });
      }
      return new Response(null, { status: 404 });
    });

    const { unmount } = render(<App />);

    expect(
      await screen.findByRole('heading', { name: 'CORRETORA PROPRIA LTDA' }),
    ).toBeInTheDocument();

    // Menu lateral marca Base de Corretores (e não Carteira)
    const nav = screen.getByRole('navigation', { name: 'Seções do sistema' });
    expect(within(nav).getByRole('link', { name: 'Base de Corretores' })).toHaveAttribute(
      'aria-current',
      'page',
    );
    expect(within(nav).getByRole('link', { name: 'Carteira' })).not.toHaveAttribute('aria-current');

    // Comercial dono vê botão Editar apontando para /base-corretores/c-1/editar
    const editarLink = screen.getByRole('link', { name: 'Editar' });
    expect(editarLink).toHaveAttribute('href', '/base-corretores/c-1/editar');

    unmount();

    // Comercial vendo corretora de OUTRO responsável não vê Editar nem Editar dados
    window.history.replaceState({ from: '/base-corretores' }, '', '/corretores/c-2');
    vi.restoreAllMocks();
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) {
        return jsonResponse(COMERCIAL_ME);
      }
      if (url.endsWith('/corretores/c-2')) {
        return jsonResponse({
          ...CORRETOR_PF,
          id: 'c-2',
          tipo: 'pj',
          nome: 'CORRETORA OUTRO RESPONSAVEL LTDA',
          responsavel: { id: 'u-com-2', nome: 'Carla Comercial', valido: true },
        });
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);
    expect(
      await screen.findByRole('heading', { name: 'CORRETORA OUTRO RESPONSAVEL LTDA' }),
    ).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Editar' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Editar dados' })).not.toBeInTheDocument();
  });

  it('corretor PJ sem CNPJ, PF ou papel comercial não vê "Novo pedido de cadastro"', async () => {
    const casos: Array<{ papel: 'comercial' | 'administrativo'; corretor: Corretor }> = [
      {
        papel: 'comercial',
        corretor: {
          ...CORRETOR_PF,
          id: 'c-pj',
          tipo: 'pj',
          nome: 'CORRETORA FICTÍCIA PJ LTDA',
          documento: '11444777000161',
        },
      },
      {
        papel: 'administrativo',
        corretor: {
          ...CORRETOR_PF,
          id: 'c-sem-cnpj',
          tipo: 'pj',
          nome: 'CORRETORA SEM CNPJ LTDA',
          documento: null,
        },
      },
      {
        papel: 'administrativo',
        corretor: CORRETOR_PF,
      },
    ];

    for (const caso of casos) {
      window.history.replaceState(null, '', `/corretores/${caso.corretor.id}`);
      vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
        const url = typeof input === 'string' ? input : input.toString();
        if (url.endsWith('/auth/me')) {
          return jsonResponse(caso.papel === 'comercial' ? COMERCIAL_ME : ADMIN_ME);
        }
        if (url.endsWith(`/corretores/${caso.corretor.id}`)) {
          return jsonResponse(caso.corretor);
        }
        return new Response(null, { status: 404 });
      });

      const { unmount } = render(<App />);
      await screen.findByRole('heading', { name: caso.corretor.nome });
      expect(
        screen.queryByRole('button', { name: 'Novo pedido de cadastro' }),
      ).not.toBeInTheDocument();
      unmount();
      vi.restoreAllMocks();
    }
  });

  it('gestor/administrativo abre Novo pedido de cadastro, confirma já cadastrada, marca enviada por fora e cria pedido', async () => {
    const corretorPj: Corretor = {
      ...CORRETOR_PF,
      id: 'c-pj-1',
      tipo: 'pj',
      nome: 'CORRETORA ALFA FICTÍCIA LTDA',
      nome_fantasia: 'Alfa Seguros',
      documento: '11444777000161',
      susep: '202099887',
    };
    window.history.replaceState(null, '', '/corretores/c-pj-1');

    let postBody: Record<string, unknown> | null = null;
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method ?? 'GET').toUpperCase();

      if (url.endsWith('/auth/me')) return jsonResponse(ADMIN_ME);
      if (url.endsWith('/corretores/c-pj-1')) return jsonResponse(corretorPj);
      if (url.endsWith('/cadastros/corretores/c-pj-1/novo-pedido') && method === 'GET') {
        return jsonResponse({
          ficha: {
            id: 'c-pj-1',
            razao_social: 'CORRETORA ALFA FICTÍCIA LTDA',
            nome_fantasia: 'Alfa Seguros',
            cnpj: '11444777000161',
            susep: '202099887',
            cep: '29000000',
            logradouro: 'Rua Fictícia',
            numero: '10',
            complemento: null,
            bairro: 'Centro',
            cidade: 'Vitória',
            uf: 'ES',
            email: 'alfa@exemplo.test',
            telefone: '2733330000',
            whatsapp: '27999990000',
            responsavel_id: 'u-com-1',
            responsavel: 'Bruno Comercial',
            situacao_receita: 'ATIVA',
            receita_consultada_em: '2026-12-01T10:00:00Z',
          },
          seguradoras: [
            {
              seguradora: 'excelsior',
              nome: 'Excelsior',
              situacao: 'sem_cadastro',
              situacao_em: '2026-11-15T12:00:00Z',
              marcada: true,
            },
            {
              seguradora: 'mapfre',
              nome: 'MAPFRE',
              situacao: 'cadastrado',
              situacao_em: '2026-10-10T12:00:00Z',
              marcada: false,
            },
            {
              seguradora: 'bradesco',
              nome: 'Bradesco',
              situacao: 'nao_verificado',
              situacao_em: null,
              marcada: true,
            },
          ],
          pedido_aberto: null,
        });
      }
      if (url.endsWith('/cadastros/pedidos') && method === 'POST') {
        postBody = JSON.parse(String(init?.body)) as Record<string, unknown>;
        return jsonResponse({ id: 'ped-novo-1', protocolo: 'EQUIPE001' }, 201);
      }
      if (url.endsWith('/cadastros/pedidos/ped-novo-1') && method === 'GET') {
        return jsonResponse({
          id: 'ped-novo-1',
          protocolo: 'EQUIPE001',
          cnpj: '11444777000161',
          razao_social: 'CORRETORA ALFA FICTÍCIA LTDA',
          susep: '202099887',
          cep: '29000000',
          logradouro: 'Rua Fictícia',
          numero: '10',
          complemento: null,
          bairro: 'Centro',
          cidade: 'Vitória',
          uf: 'ES',
          contato_nome: null,
          email: 'alfa@exemplo.test',
          telefone: '2733330000',
          whatsapp: '27999990000',
          multicalculo: [],
          foco: [],
          producao_ano: null,
          simples: null,
          aliquota_iss: null,
          inscricao_municipal: null,
          origem: 'equipe',
          duplicado_de: null,
          autopreenchimento_falhou: false,
          requisitos_versao: {},
          corretor_id: 'c-pj-1',
          responsavel_id: 'u-com-1',
          token_expira_em: null,
          token_revogado_em: null,
          criado_em: '2026-12-21T12:00:00Z',
          pares: [],
          aceite: null,
          documentos: [],
          socios: [],
        });
      }
      if (url.endsWith('/cadastros/pedidos/ped-novo-1/divergencias')) {
        return jsonResponse([]);
      }
      if (url.endsWith('/cadastros/pedidos/ped-novo-1/extracoes')) {
        return jsonResponse([]);
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);
    const botao = await screen.findByRole('button', { name: 'Novo pedido de cadastro' });
    fireEvent.click(botao);

    const dialogo = within(await screen.findByRole('dialog', { name: 'Novo pedido de cadastro' }));
    expect(await dialogo.findByText('CORRETORA ALFA FICTÍCIA LTDA')).toBeInTheDocument();
    expect(dialogo.getByText('Cadastrado')).toBeInTheDocument();
    expect(dialogo.getByText(/10\/10\/2026/)).toBeInTheDocument();

    // Mapfre vem desmarcada por já constar cadastrada; marcar pede confirmação
    const mapfreCheck = dialogo.getByRole('checkbox', { name: 'Mapfre' });
    expect(mapfreCheck).not.toBeChecked();
    expect(dialogo.getByRole('checkbox', { name: 'Excelsior' })).toBeChecked();

    fireEvent.click(mapfreCheck);
    expect(mapfreCheck).not.toBeChecked();
    const confirmarBtn = await dialogo.findByRole('button', { name: 'Confirmar inclusão' });
    expect(confirmarBtn).toHaveFocus();
    fireEvent.click(confirmarBtn);
    expect(mapfreCheck).toBeChecked();

    // Bradesco: marca "Já enviei por fora" e testa validação de campo com foco no erro
    const bradescoItem = dialogo.getByRole('checkbox', { name: 'Bradesco' }).closest('li')!;
    fireEvent.click(within(bradescoItem).getByRole('checkbox', { name: 'Já enviei por fora' }));
    fireEvent.click(dialogo.getByRole('button', { name: 'Criar pedido' }));

    const protoInput = dialogo.getByLabelText('Protocolo (Bradesco)');
    await waitFor(() => expect(protoInput).toHaveFocus());
    expect(dialogo.getByRole('alert')).toHaveTextContent(/enviadas por fora/);

    fireEvent.change(protoInput, { target: { value: 'PROT-99' } });
    fireEvent.change(dialogo.getByLabelText('Data do envio (Bradesco)'), {
      target: { value: '2026-12-20' },
    });
    fireEvent.click(dialogo.getByRole('button', { name: 'Criar pedido' }));

    await waitFor(() => expect(postBody).not.toBeNull());
    expect(postBody).toEqual({
      corretor_id: 'c-pj-1',
      seguradoras: ['excelsior', 'mapfre'],
      enviadas: [{ seguradora: 'bradesco', protocolo: 'PROT-99', data: '2026-12-20' }],
      confirmar: ['mapfre'],
    });
    expect(await screen.findByText('EQUIPE001')).toBeInTheDocument();
  });

  it('quando já existe pedido em aberto, mostra o link para ele e não deixa criar outro', async () => {
    const corretorPj: Corretor = {
      ...CORRETOR_PF,
      id: 'c-pj-2',
      tipo: 'pj',
      nome: 'CORRETORA COM ABERTO LTDA',
      documento: '11444777000161',
    };
    window.history.replaceState(null, '', '/corretores/c-pj-2');

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) return jsonResponse(ADMIN_ME);
      if (url.endsWith('/corretores/c-pj-2')) return jsonResponse(corretorPj);
      if (url.endsWith('/cadastros/corretores/c-pj-2/novo-pedido')) {
        return jsonResponse({
          ficha: {
            id: 'c-pj-2',
            razao_social: 'CORRETORA COM ABERTO LTDA',
            nome_fantasia: null,
            cnpj: '11444777000161',
            susep: null,
            cep: null,
            logradouro: null,
            numero: null,
            complemento: null,
            bairro: null,
            cidade: null,
            uf: null,
            email: null,
            telefone: null,
            whatsapp: null,
            responsavel_id: 'u-com-1',
            responsavel: 'Bruno Comercial',
            situacao_receita: null,
            receita_consultada_em: null,
          },
          seguradoras: [],
          pedido_aberto: {
            id: 'ped-aberto-9',
            protocolo: 'CAD-ABERTO-9',
            origem: 'equipe',
            criado_em: '2026-12-20T10:00:00Z',
          },
        });
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);
    fireEvent.click(await screen.findByRole('button', { name: 'Novo pedido de cadastro' }));

    const dialogo = within(await screen.findByRole('dialog', { name: 'Novo pedido de cadastro' }));
    expect(await dialogo.findByText(/Já existe um pedido em aberto/)).toBeInTheDocument();
    expect(dialogo.getByRole('link', { name: 'Abrir pedido CAD-ABERTO-9' })).toHaveAttribute(
      'href',
      '/cadastros/pedidos/ped-aberto-9',
    );
    expect(dialogo.queryByRole('button', { name: 'Criar pedido' })).not.toBeInTheDocument();
  });
});
