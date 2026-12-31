import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from '../App';

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

const GESTOR_ME = {
  id: 'u-gestor',
  nome: 'Ana Gestora',
  email: 'ana@exemplo.test',
  papel: 'gestor' as const,
};

const COMERCIAL_ME = {
  id: 'u-com',
  nome: 'Bruno Comercial',
  email: 'bruno@exemplo.test',
  papel: 'comercial' as const,
};

const USUARIOS = [
  {
    id: 'u-gestor',
    nome: 'Ana Gestora',
    email: 'ana@exemplo.test',
    papel: 'gestor',
    ativo: true,
    pendente: false,
  },
  {
    id: 'u-com',
    nome: 'Bruno Comercial',
    email: 'bruno@exemplo.test',
    papel: 'comercial',
    ativo: true,
    pendente: false,
  },
];

const PAGINA_1 = {
  pagina: 1,
  tem_proxima: true,
  itens: [
    {
      em: '2026-12-03T14:00:00Z',
      evento: 'papel_alterado',
      ator_usuario_id: 'u-gestor',
      ator_email_mascarado: 'a***@e***.test',
      usuario_id: 'u-com',
      email_mascarado: 'b***@e***.test',
      ip_truncado: '203.0.113.0/24',
    },
    {
      em: '2026-12-02T10:30:00Z',
      evento: 'login_ok',
      ator_usuario_id: null,
      ator_email_mascarado: null,
      usuario_id: 'u-apagado-9999',
      email_mascarado: 'x***@e***.test',
      ip_truncado: '198.51.100.0/24',
    },
  ],
};

const PAGINA_2 = {
  pagina: 2,
  tem_proxima: false,
  itens: [
    {
      em: '2026-12-01T08:15:00Z',
      evento: 'mfa_politica_alterada',
      ator_usuario_id: null,
      ator_email_mascarado: null,
      usuario_id: null,
      email_mascarado: null,
      ip_truncado: null,
    },
  ],
};

describe('AuditoriaPage (/auditoria)', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('lista registros mascarados, aplica filtros de evento/usuário/período e pagina com tem_proxima', async () => {
    window.history.replaceState(null, '', '/auditoria');

    const requestedUrls: string[] = [];

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) {
        return jsonResponse(GESTOR_ME);
      }
      if (url.endsWith('/usuarios')) {
        return jsonResponse(USUARIOS);
      }
      if (url.includes('/auditoria')) {
        requestedUrls.push(url);
        const parsed = new URL(url);
        const pagina = Number(parsed.searchParams.get('pagina') ?? '1');
        const evento = parsed.searchParams.get('evento');

        if (evento === 'mfa_falha') {
          return jsonResponse({ pagina: 1, tem_proxima: false, itens: [] });
        }
        if (pagina === 2) {
          return jsonResponse(PAGINA_2);
        }
        return jsonResponse(PAGINA_1);
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(await screen.findByRole('heading', { name: 'Auditoria' })).toBeInTheDocument();
    await waitFor(() => expect(document.title).toBe('Auditoria · CRM Schmid'));

    // Menu visível para gestor
    expect(screen.getByRole('link', { name: 'Auditoria' })).toHaveAttribute('aria-current', 'page');
    expect(screen.getByRole('link', { name: 'Painel' })).toBeInTheDocument();

    // Tabela com e-mail mascarado e IP truncado (sem vazar e-mail em claro)
    const tabela = await screen.findByRole('table');
    expect(within(tabela).getByText('Papel alterado')).toBeInTheDocument();
    expect(within(tabela).getByText('a***@e***.test')).toBeInTheDocument();
    expect(within(tabela).getByText('b***@e***.test')).toBeInTheDocument();
    expect(within(tabela).getByText('203.0.113.0/24')).toBeInTheDocument();
    expect(within(tabela).getByText('x***@e***.test')).toBeInTheDocument();
    expect(within(tabela).queryByText('bruno@exemplo.test')).not.toBeInTheDocument();

    // Paginação com tem_proxima = true → página 2 → tem_proxima = false
    const btnAnterior = screen.getByRole('button', { name: 'Anterior' });
    const btnProxima = screen.getByRole('button', { name: 'Próxima' });
    expect(btnAnterior).toBeDisabled();
    expect(btnProxima).not.toBeDisabled();

    fireEvent.click(btnProxima);
    expect(await screen.findByText('Política de 2FA alterada')).toBeInTheDocument();
    expect(screen.getByText('Página 2')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Próxima' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Anterior' })).not.toBeDisabled();

    // Filtrar por evento retorna estado vazio e volta para página 1
    fireEvent.change(screen.getByLabelText('Evento'), { target: { value: 'mfa_falha' } });
    expect(await screen.findByText('Nenhum evento encontrado')).toBeInTheDocument();
    expect(requestedUrls.some((u) => u.includes('evento=mfa_falha') && u.includes('pagina=1'))).toBe(
      true,
    );

    // Filtrar por usuário envia usuario_id
    fireEvent.change(screen.getByLabelText('Evento'), { target: { value: '' } });
    fireEvent.change(screen.getByLabelText('Usuário'), { target: { value: 'u-com' } });
    await waitFor(() => {
      expect(requestedUrls.some((u) => u.includes('usuario_id=u-com'))).toBe(true);
    });

    // Período acima de 366 dias mostra alerta de validação
    fireEvent.change(screen.getByLabelText('De'), { target: { value: '2024-01-01' } });
    fireEvent.change(screen.getByLabelText('Até'), { target: { value: '2026-12-03' } });
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'O período máximo de consulta é de 366 dias.',
    );

    // Limite inclusivo: 366 dias corridos passam; 367 (366 dias de diferença) não
    fireEvent.change(screen.getByLabelText('Até'), { target: { value: '2024-12-31' } });
    await waitFor(() => {
      expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    });
    fireEvent.change(screen.getByLabelText('Até'), { target: { value: '2025-01-01' } });
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'O período máximo de consulta é de 366 dias.',
    );
  });

  it('exibe mensagem sem acesso quando /auditoria responde 403', async () => {
    window.history.replaceState(null, '', '/auditoria');

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) {
        return jsonResponse(GESTOR_ME);
      }
      if (url.endsWith('/usuarios')) {
        return jsonResponse(USUARIOS);
      }
      return jsonResponse({ detail: 'Sem permissão' }, 403);
    });

    render(<App />);

    expect(await screen.findByRole('heading', { name: 'Acesso restrito' })).toBeInTheDocument();
    expect(screen.getByText(/não tem permissão para acessar a auditoria/i)).toBeInTheDocument();
  });

  it('oculta menu e bloqueia /auditoria para usuário comercial', async () => {
    window.history.replaceState(null, '', '/auditoria');

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) {
        return jsonResponse(COMERCIAL_ME);
      }
      return new Response(null, { status: 403 });
    });

    render(<App />);

    expect(await screen.findByRole('heading', { name: 'Acesso restrito' })).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Painel' })).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Auditoria' })).not.toBeInTheDocument();
  });

  it('exibe erro quando a consulta falha e permite tentar novamente', async () => {
    window.history.replaceState(null, '', '/auditoria');
    let falhar = true;

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) {
        return jsonResponse(GESTOR_ME);
      }
      if (url.endsWith('/usuarios')) {
        return jsonResponse(USUARIOS);
      }
      if (url.includes('/auditoria')) {
        if (falhar) {
          return jsonResponse({ detail: 'Erro interno' }, 500);
        }
        return jsonResponse(PAGINA_1);
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Não foi possível carregar os registros de auditoria.',
    );

    falhar = false;
    fireEvent.click(screen.getByRole('button', { name: 'Tentar novamente' }));

    expect(await screen.findByText('Papel alterado')).toBeInTheDocument();
  });

  it('troca para Fichas da Pottencial, compartilha filtros, volta à página 1 e pagina na visão nova', async () => {
    window.history.replaceState(null, '', '/auditoria');

    const acessosUrls: string[] = [];
    const pottencialUrls: string[] = [];

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      const parsed = new URL(url);
      if (parsed.pathname.endsWith('/auth/me')) {
        return jsonResponse(GESTOR_ME);
      }
      if (parsed.pathname.endsWith('/usuarios')) {
        return jsonResponse(USUARIOS);
      }
      if (parsed.pathname.endsWith('/auditoria/pottencial')) {
        pottencialUrls.push(url);
        const pagina = Number(parsed.searchParams.get('pagina') ?? '1');
        if (pagina === 2) {
          return jsonResponse({
            pagina: 2,
            tem_proxima: false,
            itens: [
              {
                id: 99,
                em: '2026-12-01T09:00:00Z',
                usuario_id: 'u-com',
                usuario_nome: 'Bruno Comercial',
                pedido_id: 'ped-2',
                razao_social: 'Corretora Segunda Página Ltda',
              },
            ],
          });
        }
        return jsonResponse({
          pagina: 1,
          tem_proxima: true,
          itens: [
            {
              id: 100,
              em: '2026-12-03T15:30:00Z',
              usuario_id: 'u-com',
              usuario_nome: 'Bruno Comercial',
              pedido_id: 'ped-1',
              razao_social: 'Corretora Primeira Página Ltda',
            },
          ],
        });
      }
      if (parsed.pathname.endsWith('/auditoria')) {
        acessosUrls.push(url);
        const pagina = Number(parsed.searchParams.get('pagina') ?? '1');
        return jsonResponse(pagina === 2 ? PAGINA_2 : PAGINA_1);
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(await screen.findByText('Papel alterado')).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: 'Acessos e segurança' })).toHaveAttribute(
      'aria-selected',
      'true',
    );

    // a lista de usuários chega em outra resposta; sem a opção, a troca não tem efeito
    await screen.findByRole('option', { name: /Bruno Comercial/ });
    fireEvent.change(screen.getByLabelText('De'), { target: { value: '2026-11-01' } });
    fireEvent.change(screen.getByLabelText('Até'), { target: { value: '2026-12-03' } });
    fireEvent.change(screen.getByLabelText('Usuário'), { target: { value: 'u-com' } });
    await waitFor(() => {
      expect(acessosUrls.some((u) => u.includes('usuario_id=u-com'))).toBe(true);
    });

    fireEvent.click(screen.getByRole('button', { name: 'Próxima' }));
    expect(await screen.findByText('Página 2')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('tab', { name: 'Fichas da Pottencial' }));

    expect(window.location.search).toBe('?visao=pottencial');
    expect(screen.queryByLabelText('Evento')).not.toBeInTheDocument();
    expect(screen.getByLabelText('De')).toHaveValue('2026-11-01');
    expect(screen.getByLabelText('Até')).toHaveValue('2026-12-03');
    expect(screen.getByLabelText('Usuário')).toHaveValue('u-com');

    const link = await screen.findByRole('link', { name: 'Corretora Primeira Página Ltda' });
    expect(link).toHaveAttribute('href', '/cadastros/pedidos/ped-1');
    expect(screen.getByText('Página 1')).toBeInTheDocument();
    expect(screen.queryByText('Papel alterado')).not.toBeInTheDocument();

    expect(
      pottencialUrls.some(
        (u) =>
          u.includes('de=2026-11-01') &&
          u.includes('ate=2026-12-03') &&
          u.includes('usuario_id=u-com') &&
          u.includes('pagina=1') &&
          !u.includes('evento='),
      ),
    ).toBe(true);

    fireEvent.click(screen.getByRole('button', { name: 'Próxima' }));
    const linkPg2 = await screen.findByRole('link', { name: 'Corretora Segunda Página Ltda' });
    expect(linkPg2).toHaveAttribute('href', '/cadastros/pedidos/ped-2');
    expect(screen.getByText('Página 2')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Próxima' })).toBeDisabled();

    // Volta para Acessos e segurança: retorna à página 1 e mantém período e usuário
    acessosUrls.length = 0;
    fireEvent.click(screen.getByRole('tab', { name: 'Acessos e segurança' }));
    expect(window.location.search).toBe('');
    expect(screen.getByLabelText('Evento')).toBeInTheDocument();
    expect(await screen.findByText('Papel alterado')).toBeInTheDocument();
    expect(screen.getByText('Página 1')).toBeInTheDocument();
    expect(screen.queryByText('Corretora Segunda Página Ltda')).not.toBeInTheDocument();
    expect(
      acessosUrls.some(
        (u) =>
          u.includes('de=2026-11-01') &&
          u.includes('ate=2026-12-03') &&
          u.includes('usuario_id=u-com') &&
          u.includes('pagina=1'),
      ),
    ).toBe(true);
  });

  it('abre direto em /auditoria?visao=pottencial e trata campos nulos sem link quebrado', async () => {
    window.history.replaceState(null, '', '/auditoria?visao=pottencial');

    let chamouAcessos = false;
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      const parsed = new URL(url);
      if (parsed.pathname.endsWith('/auth/me')) {
        return jsonResponse(GESTOR_ME);
      }
      if (parsed.pathname.endsWith('/usuarios')) {
        return jsonResponse(USUARIOS);
      }
      if (parsed.pathname.endsWith('/auditoria/pottencial')) {
        return jsonResponse({
          pagina: 1,
          tem_proxima: false,
          itens: [
            {
              id: 1,
              em: '2026-12-03T14:00:00Z',
              usuario_id: 'u-com',
              usuario_nome: 'Bruno Comercial',
              pedido_id: 'ped-1',
              razao_social: 'Corretora Alfa Ltda',
            },
            {
              id: 2,
              em: '2026-12-03T13:00:00Z',
              usuario_id: null,
              usuario_nome: null,
              pedido_id: 'ped-2',
              razao_social: 'Corretora Beta Ltda',
            },
            {
              id: 3,
              em: '2026-12-03T12:00:00Z',
              usuario_id: 'u-com',
              usuario_nome: 'Bruno Comercial',
              pedido_id: 'ped-sumido',
              razao_social: null,
            },
          ],
        });
      }
      if (parsed.pathname.endsWith('/auditoria')) {
        chamouAcessos = true;
        return jsonResponse(PAGINA_1);
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(await screen.findByRole('tab', { name: 'Fichas da Pottencial' })).toHaveAttribute(
      'aria-selected',
      'true',
    );
    const tabela = await screen.findByRole('table');
    expect(within(tabela).getByRole('columnheader', { name: 'Quando' })).toBeInTheDocument();
    expect(within(tabela).getByRole('columnheader', { name: 'Quem abriu' })).toBeInTheDocument();
    expect(within(tabela).getByRole('columnheader', { name: 'Corretora' })).toBeInTheDocument();

    expect(within(tabela).getByRole('link', { name: 'Corretora Alfa Ltda' })).toHaveAttribute(
      'href',
      '/cadastros/pedidos/ped-1',
    );
    expect(within(tabela).getByRole('link', { name: 'Corretora Beta Ltda' })).toHaveAttribute(
      'href',
      '/cadastros/pedidos/ped-2',
    );
    expect(within(tabela).getByText('Usuário removido')).toBeInTheDocument();
    expect(within(tabela).getByText('Pedido removido')).toBeInTheDocument();
    expect(within(tabela).getAllByRole('link')).toHaveLength(2);
    expect(screen.getByText('Pedidos distintos').nextElementSibling).toHaveTextContent(/^3$/);
    expect(chamouAcessos).toBe(false);
  });

  it('ignora resposta atrasada da visão anterior após trocar de visão', async () => {
    window.history.replaceState(null, '', '/auditoria');

    let resolverAcessos!: (res: Response) => void;
    const promessaAcessos = new Promise<Response>((resolve) => {
      resolverAcessos = resolve;
    });

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      const parsed = new URL(url);
      if (parsed.pathname.endsWith('/auth/me')) {
        return jsonResponse(GESTOR_ME);
      }
      if (parsed.pathname.endsWith('/usuarios')) {
        return jsonResponse(USUARIOS);
      }
      if (parsed.pathname.endsWith('/auditoria/pottencial')) {
        return jsonResponse({
          pagina: 1,
          tem_proxima: false,
          itens: [
            {
              id: 50,
              em: '2026-12-03T16:00:00Z',
              usuario_id: 'u-gestor',
              usuario_nome: 'Ana Gestora',
              pedido_id: 'ped-atual',
              razao_social: 'Corretora Atual Ltda',
            },
          ],
        });
      }
      if (parsed.pathname.endsWith('/auditoria')) {
        return promessaAcessos;
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    const abaPottencial = await screen.findByRole('tab', { name: 'Fichas da Pottencial' });
    fireEvent.click(abaPottencial);

    expect(await screen.findByRole('link', { name: 'Corretora Atual Ltda' })).toBeInTheDocument();

    // Resposta atrasada de /auditoria chega depois da troca de visão
    resolverAcessos(jsonResponse(PAGINA_1));
    await Promise.resolve();
    await Promise.resolve();

    expect(screen.getByRole('link', { name: 'Corretora Atual Ltda' })).toBeInTheDocument();
    expect(screen.queryByText('Papel alterado')).not.toBeInTheDocument();
    expect(screen.queryByText('a***@e***.test')).not.toBeInTheDocument();
  });

  it('volta para o login quando a sessão expira em Fichas da Pottencial', async () => {
    window.history.replaceState(null, '', '/auditoria?visao=pottencial');
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = new URL(input.toString());
      if (url.pathname.endsWith('/auth/me')) return jsonResponse(GESTOR_ME);
      if (url.pathname.endsWith('/usuarios')) return jsonResponse(USUARIOS);
      if (url.pathname.endsWith('/auditoria/pottencial')) return new Response(null, { status: 401 });
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(await screen.findByRole('heading', { name: 'Entrar' })).toBeInTheDocument();
    expect(window.location.pathname).toBe('/entrar');
  });

  it('exibe estados vazio, erro com nova tentativa, 422 e 403 em Fichas da Pottencial', async () => {
    window.history.replaceState(null, '', '/auditoria?visao=pottencial');
    let modo: 'erro500' | 'erro422' | 'vazio' | 'ok' | 'erro403' = 'erro500';

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      const parsed = new URL(url);
      if (parsed.pathname.endsWith('/auth/me')) {
        return jsonResponse(GESTOR_ME);
      }
      if (parsed.pathname.endsWith('/usuarios')) {
        return jsonResponse(USUARIOS);
      }
      if (parsed.pathname.endsWith('/auditoria/pottencial')) {
        if (modo === 'erro500') return jsonResponse({ detail: 'Erro' }, 500);
        if (modo === 'erro422') return jsonResponse({ detail: 'Inválido' }, 422);
        if (modo === 'erro403') return jsonResponse({ detail: 'Proibido' }, 403);
        if (modo === 'vazio') return jsonResponse({ pagina: 1, tem_proxima: false, itens: [] });
        return jsonResponse({
          pagina: 1,
          tem_proxima: false,
          itens: [
            {
              id: 7,
              em: '2026-12-03T11:00:00Z',
              usuario_id: 'u-gestor',
              usuario_nome: 'Ana Gestora',
              pedido_id: 'ped-7',
              razao_social: 'Corretora Recuperada Ltda',
            },
          ],
        });
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Não foi possível carregar as aberturas da ficha da Pottencial.',
    );

    modo = 'erro422';
    fireEvent.click(screen.getByRole('button', { name: 'Tentar novamente' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Filtro inválido. Verifique o período (máximo de 366 dias) e os critérios selecionados.',
    );

    modo = 'vazio';
    fireEvent.click(screen.getByRole('button', { name: 'Tentar novamente' }));
    expect(await screen.findByText('Nenhuma abertura encontrada')).toBeInTheDocument();

    modo = 'ok';
    fireEvent.change(screen.getByLabelText('Usuário'), { target: { value: 'u-gestor' } });
    expect(await screen.findByRole('link', { name: 'Corretora Recuperada Ltda' })).toBeInTheDocument();

    modo = 'erro403';
    fireEvent.change(screen.getByLabelText('Usuário'), { target: { value: '' } });
    expect(await screen.findByRole('heading', { name: 'Acesso restrito' })).toBeInTheDocument();
  });
});

describe('AuditoriaPage: resumo da página e atalhos de período', () => {
  const tzAnterior = process.env.TZ;

  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
    process.env.TZ = tzAnterior;
  });

  function abrir(url = '/auditoria') {
    window.history.replaceState(null, '', url);
    const pedidas: URL[] = [];
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const alvo = typeof input === 'string' ? input : input.toString();
      if (alvo.endsWith('/auth/me')) return jsonResponse(GESTOR_ME);
      if (alvo.endsWith('/usuarios')) return jsonResponse(USUARIOS);
      if (alvo.includes('/auditoria')) {
        pedidas.push(new URL(alvo));
        return jsonResponse(PAGINA_1);
      }
      return new Response(null, { status: 404 });
    });
    render(<App />);
    return pedidas;
  }

  it('conta só a página atual e diz isso na tela', async () => {
    abrir();
    const resumo = await screen.findByRole('region', { name: 'Resumo desta página' });
    expect(within(resumo).getByText('Contagem só dos registros nesta página.')).toBeInTheDocument();
    const valor = (rotulo: string) =>
      within(resumo).getByText(rotulo).parentElement!.querySelector('dd')!.textContent;
    const total = ['Alertas de segurança', 'Gestão de contas', 'Acessos e 2FA']
      .map((r) => Number(valor(r)))
      .reduce((a, b) => a + b, 0);
    expect(total).toBe(PAGINA_1.itens.length);
  });

  it.each([
    ['2026-01-01T02:59:00Z', '2025-12-31', ['2025-12-24', '2025-12-01', '2025-10-02']],
    ['2026-01-01T03:00:00Z', '2026-01-01', ['2025-12-25', '2025-12-02', '2025-10-03']],
  ])('atalhos 7/30/90 seguem o dia de Brasília (%s)', async (agora, hoje, inicios) => {
    process.env.TZ = 'UTC';
    vi.useFakeTimers({ toFake: ['Date'] });
    vi.setSystemTime(new Date(agora));
    const pedidas = abrir();
    await screen.findByRole('table');
    for (const [i, dias] of [7, 30, 90].entries()) {
      fireEvent.click(screen.getByRole('button', { name: `${dias} dias` }));
      expect(screen.getByLabelText('De')).toHaveValue(inicios[i]);
      expect(screen.getByLabelText('Até')).toHaveValue(hoje);
      expect(screen.getByRole('button', { name: `${dias} dias` })).toHaveAttribute('aria-pressed', 'true');
      await waitFor(() => expect(pedidas.at(-1)!.searchParams.get('de')).toBe(inicios[i]));
    }
  });
});
