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
});
