import { fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from '../App';
import { parseSingleApiMarkdown } from './apis/parseApiDocs';

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

const GESTOR_ME = {
  id: 'u-gestor',
  nome: 'Ana Gestora',
  email: 'ana@exemplo.com',
  papel: 'gestor' as const,
};

const ADMIN_ME = {
  id: 'u-admin',
  nome: 'Eva Administrativa',
  email: 'eva@exemplo.com',
  papel: 'administrativo' as const,
};

const COMERCIAL_ME = {
  id: 'u-com',
  nome: 'Bruno Comercial',
  email: 'bruno@exemplo.com',
  papel: 'comercial' as const,
};

function mockAuthMe(me: typeof GESTOR_ME | typeof ADMIN_ME | typeof COMERCIAL_ME) {
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
    const url = typeof input === 'string' ? input : input.toString();
    if (url.endsWith('/auth/me')) {
      return jsonResponse(me);
    }
    return new Response(null, { status: 404 });
  });
}

describe('ApisPage (/apis)', () => {
  it('mantém a primeira âncora e distingue rotas repetidas no mesmo módulo', () => {
    const markdown = '### GET /exemplo\nPrimeiro texto\n### GET /exemplo\nSegundo texto';
    const { routes } = parseSingleApiMarkdown('exemplo.md', markdown);
    expect(routes.map((route) => route.anchorHref)).toEqual([
      '/apis#/apis/exemplo/get-exemplo', '/apis#/apis/exemplo/get-exemplo--2',
    ]);
  });
  afterEach(() => {
    vi.restoreAllMocks();
    window.history.replaceState(null, '', '/');
  });

  it('lista os módulos para gestor e administrativo, navega por âncora e copia exemplo', async () => {
    window.history.replaceState(null, '', '/apis');
    mockAuthMe(ADMIN_ME);

    const writeTextMock = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', {
      value: { writeText: writeTextMock },
      configurable: true,
    });

    render(<App />);

    expect(
      await screen.findByRole('heading', { name: 'Documentação das APIs' }),
    ).toBeInTheDocument();

    // Administrativo vê APIs no menu, mas não itens exclusivos de gestor
    const mainNav = screen.getByRole('navigation', { name: 'Seções do sistema' });
    expect(within(mainNav).getByRole('link', { name: 'APIs' })).toHaveAttribute(
      'aria-current',
      'page',
    );
    expect(within(mainNav).queryByRole('link', { name: 'Usuários' })).not.toBeInTheDocument();

    // Lista módulos carregados de docs/api/*.md com título e resumo
    const moduleList = screen.getByRole('list', { name: 'Lista de módulos da API' });
    expect(within(moduleList).getByRole('button', { name: /^APIs do CRM/ })).toBeInTheDocument();
    expect(within(moduleList).getByRole('button', { name: /^Autenticação/ })).toBeInTheDocument();
    expect(within(moduleList).getByRole('button', { name: /^Corretores/ })).toBeInTheDocument();
    expect(within(moduleList).getByRole('button', { name: /^Produção/ })).toBeInTheDocument();
    expect(
      within(moduleList).getByRole('button', { name: /^Disponibilidade/ }),
    ).toBeInTheDocument();

    // Seleciona o módulo Autenticação e verifica lista de rotas, chips e âncoras
    fireEvent.click(within(moduleList).getByRole('button', { name: /^Autenticação/ }));
    expect(window.location.hash).toBe('#/apis/auth');

    const routeList = screen.getByRole('list', { name: 'Rotas de Autenticação' });
    const loginRouteLink = within(routeList).getByRole('link', { name: /POST\s+\/auth\/login/i });
    expect(loginRouteLink).toHaveAttribute('href', '/apis#/apis/auth/post-auth-login');

    fireEvent.click(loginRouteLink);
    expect(window.location.hash).toBe('#/apis/auth/post-auth-login');

    // Botão Copiar nos exemplos copia o trecho de código
    const loginCard = screen.getByRole('article', { name: 'POST /auth/login' });
    const copyButtons = within(loginCard).getAllByRole('button', { name: 'Copiar' });
    expect(copyButtons.length).toBeGreaterThan(0);
    fireEvent.click(copyButtons[0]!);
    expect(writeTextMock).toHaveBeenCalledWith(expect.stringContaining('POST /api/auth/login'));
  });

  it('restaura o módulo da URL ao voltar e avançar no histórico a partir de /apis', async () => {
    window.history.replaceState(null, '', '/apis');
    mockAuthMe(GESTOR_ME);
    render(<App />);

    const defaultModule = await screen.findByRole('heading', { name: /^APIs do CRM/ });
    expect(defaultModule).toBeInTheDocument();

    const moduleList = screen.getByRole('list', { name: 'Lista de módulos da API' });
    fireEvent.click(within(moduleList).getByRole('button', { name: /^Autenticação/ }));
    expect(screen.getByRole('heading', { name: 'Autenticação' })).toBeInTheDocument();

    window.history.back();
    expect(await screen.findByRole('heading', { name: /^APIs do CRM/ })).toBeInTheDocument();
    expect(window.location.hash).toBe('');

    window.history.forward();
    expect(await screen.findByRole('heading', { name: 'Autenticação' })).toBeInTheDocument();
    expect(window.location.hash).toBe('#/apis/auth');
  });

  it('filtra módulos e rotas pela busca por caminho, método ou texto', async () => {
    window.history.replaceState(null, '', '/apis');
    mockAuthMe(GESTOR_ME);

    render(<App />);

    expect(
      await screen.findByRole('heading', { name: 'Documentação das APIs' }),
    ).toBeInTheDocument();

    const searchInput = screen.getByPlaceholderText('Buscar rota, método ou texto…');

    // Busca por método + caminho específico
    fireEvent.change(searchInput, { target: { value: 'GET /health' } });

    const moduleList = screen.getByRole('list', { name: 'Lista de módulos da API' });
    expect(
      within(moduleList).getByRole('button', { name: /Disponibilidade/i }),
    ).toBeInTheDocument();
    expect(
      within(moduleList).queryByRole('button', { name: /Auditoria/i }),
    ).not.toBeInTheDocument();
    expect(screen.getByRole('article', { name: 'GET /health' })).toBeInTheDocument();

    // Busca sem resultados exibe estado vazio e permite limpar
    fireEvent.change(searchInput, { target: { value: 'rota-inexistente-xyz-999' } });
    const emptySection = screen.getByRole('region', { name: 'Sem resultados' });
    expect(
      within(emptySection).getByRole('heading', { name: 'Nenhuma rota encontrada' }),
    ).toBeInTheDocument();

    fireEvent.click(within(emptySection).getByRole('button', { name: 'Limpar busca' }));
    expect(searchInput).toHaveValue('');
  });

  it('revela LoginIn ao seguir o link da rota com a busca ativa', async () => {
    window.history.replaceState(null, '', '/apis');
    mockAuthMe(GESTOR_ME);
    render(<App />);

    const searchInput = await screen.findByRole('searchbox');
    fireEvent.change(searchInput, { target: { value: 'post /auth/login' } });

    const loginCard = screen.getByRole('article', { name: 'POST /auth/login' });
    expect(screen.queryByRole('region', { name: 'Modelos e regras de Autenticação' }))
      .not.toBeInTheDocument();
    fireEvent.click(within(loginCard).getByRole('link', { name: 'LoginIn' }));

    expect(screen.getByRole('button', { name: 'Campos dos modelos' }))
      .toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByRole('heading', { name: 'LoginIn' })).toBeVisible();
    expect(searchInput).toHaveValue('post /auth/login');
    expect(screen.getAllByRole('article')).toEqual([loginCard]);
  });

  it('esconde item APIs do menu para comercial e exibe 403 ao acessar /apis', async () => {
    window.history.replaceState(null, '', '/apis');
    mockAuthMe(COMERCIAL_ME);

    render(<App />);

    expect(await screen.findByRole('heading', { name: 'Acesso restrito' })).toBeInTheDocument();
    expect(screen.getByText(/403/)).toBeInTheDocument();

    const mainNav = screen.getByRole('navigation', { name: 'Seções do sistema' });
    expect(within(mainNav).queryByRole('link', { name: 'APIs' })).not.toBeInTheDocument();
  });

  it.each([
    ['percent-encoding inválido', '/apis#/apis/auth/%ZZ', 'APIs do CRM'],
    ['rota inexistente', '/apis#/apis/auth/rota-inexistente', 'Autenticação'],
    ['módulo desconhecido', '/apis#/apis/modulo-inexistente', 'APIs do CRM'],
  ])('abre a documentação com %s', async (_scenario, url, moduleTitle) => {
    window.history.replaceState(null, '', url);
    mockAuthMe(GESTOR_ME);
    render(<App />);

    expect(await screen.findByRole('heading', { name: moduleTitle })).toBeInTheDocument();
    if (moduleTitle === 'Autenticação') {
      expect(screen.getByRole('article', { name: 'POST /auth/login' })).not.toHaveClass('highlighted');
    }
  });

  it('expande o bloco Schema com campos, tipos e obrigatórios do openapi.json', async () => {
    window.history.replaceState(null, '', '/apis#/apis/auth/post-auth-login');
    mockAuthMe(GESTOR_ME);

    render(<App />);

    const loginCard = await screen.findByRole('article', { name: 'POST /auth/login' });
    const schemaButton = within(loginCard).getByRole('button', { name: /Schema/i });

    expect(schemaButton).toHaveAttribute('aria-expanded', 'false');
    expect(within(loginCard).queryByRole('columnheader', { name: 'Campo' })).not.toBeInTheDocument();

    fireEvent.click(schemaButton);

    expect(schemaButton).toHaveAttribute('aria-expanded', 'true');
    const panelId = schemaButton.getAttribute('aria-controls');
    expect(panelId).toBeTruthy();
    const schemaPanel = document.getElementById(panelId!) as HTMLElement;
    expect(schemaPanel).not.toBeNull();

    expect(within(schemaPanel).getAllByRole('columnheader', { name: 'Campo' })[0]).toBeInTheDocument();
    expect(within(schemaPanel).getAllByRole('columnheader', { name: 'Tipo' })[0]).toBeInTheDocument();
    expect(
      within(schemaPanel).getAllByRole('columnheader', { name: 'Obrigatório' })[0],
    ).toBeInTheDocument();

    // Campos de LoginIn e EtapaOut vindos do backend/openapi.json
    expect(within(schemaPanel).getByText('LoginIn')).toBeInTheDocument();
    expect(within(schemaPanel).getByText('email')).toBeInTheDocument();
    expect(within(schemaPanel).getByText('senha')).toBeInTheDocument();
    expect(within(schemaPanel).getByText('EtapaOut')).toBeInTheDocument();
    expect(within(schemaPanel).getByText('string (date-time)')).toBeInTheDocument();
    expect(
      within(schemaPanel).getByText('"verificar" | "cadastrar" | "concluido"'),
    ).toBeInTheDocument();
    expect(within(schemaPanel).getAllByText('Sim').length).toBeGreaterThan(0);
    expect(within(schemaPanel).getAllByText('Não').length).toBeGreaterThan(0);
  });

  it('abre a sanfona de modelos ao clicar em âncora interna e navega pela folha e paginação', async () => {
    window.history.replaceState(null, '', '/apis#/apis/auth/post-auth-login');
    mockAuthMe(GESTOR_ME);

    render(<App />);

    const loginCard = await screen.findByRole('article', { name: 'POST /auth/login' });
    const outroSection = screen.getByRole('region', { name: 'Modelos e regras de Autenticação' });
    const modelosBtn = within(outroSection).getByRole('button', { name: 'Campos dos modelos' });
    expect(modelosBtn).toHaveAttribute('aria-expanded', 'false');

    // Clicar em [LoginIn](#loginin) dentro da rota abre a sanfona correspondente
    fireEvent.click(within(loginCard).getByRole('link', { name: 'LoginIn' }));
    expect(modelosBtn).toHaveAttribute('aria-expanded', 'true');

    // Abre a folha de navegação móvel, fecha pelo botão visível e troca módulo pela paginação
    const openSheetBtn = screen.getByRole('button', { name: /Autenticação\s+12 rotas/i });
    fireEvent.click(openSheetBtn);

    const sheet = screen.getByRole('dialog', { name: 'Módulos e rotas da API' });
    expect(within(sheet).getByRole('list', { name: 'Rotas no índice de Autenticação' })).toBeInTheDocument();
    fireEvent.click(within(sheet).getByRole('button', { name: 'Fechar' }));

    const pager = screen.getByRole('navigation', { name: 'Navegação entre módulos' });
    fireEvent.click(within(pager).getByRole('button', { name: /^Próximo:/i }));
    expect(window.location.hash).toBe('#/apis/usuarios');
  });
});
