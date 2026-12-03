import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from '../App';

function jsonResponse(body: unknown, status = 200, headers?: Record<string, string>): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json', ...headers },
  });
}

describe('LoginPage (/entrar)', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('valida campos obrigatórios ligando erros via aria-invalid e aria-describedby', async () => {
    window.history.replaceState(null, '', '/entrar');
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(null, { status: 401 }));

    render(<App />);

    const submit = await screen.findByRole('button', { name: 'Entrar' });
    fireEvent.click(submit);

    const emailInput = screen.getByLabelText('E-mail');
    expect(emailInput).toHaveAttribute('aria-invalid', 'true');
    expect(emailInput).toHaveAccessibleDescription('Informe seu e-mail.');
    expect(document.activeElement).toBe(emailInput);

    const senhaInput = screen.getByLabelText('Senha');
    expect(senhaInput).toHaveAttribute('aria-invalid', 'true');
    expect(senhaInput).toHaveAccessibleDescription('Informe sua senha.');
  });

  it('exibe erro genérico no 401 e envia cabeçalho CSRF e credentials include', async () => {
    window.history.replaceState(null, '', '/entrar');

    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) {
        return new Response(null, { status: 401 });
      }
      if (url.endsWith('/auth/login')) {
        return new Response(null, { status: 401 });
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    fireEvent.change(await screen.findByLabelText('E-mail'), {
      target: { value: 'comercial@exemplo.test' },
    });
    fireEvent.change(screen.getByLabelText('Senha'), {
      target: { value: 'senha-errada-123' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Entrar' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('E-mail ou senha inválidos.');
    expect(fetchSpy).toHaveBeenCalledWith(
      'http://localhost:8000/auth/login',
      expect.objectContaining({
        method: 'POST',
        credentials: 'include',
        headers: expect.objectContaining({
          'X-Requested-With': 'crm',
          'Content-Type': 'application/json',
        }),
        body: JSON.stringify({
          email: 'comercial@exemplo.test',
          senha: 'senha-errada-123',
          configurar_2fa: false,
        }),
      }),
    );
  });

  it('exibe tempo de espera quando /auth/login retorna 429 com Retry-After', async () => {
    window.history.replaceState(null, '', '/entrar');

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) {
        return new Response(null, { status: 401 });
      }
      if (url.endsWith('/auth/login')) {
        return new Response(null, {
          status: 429,
          headers: { 'Retry-After': '90' },
        });
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    fireEvent.change(await screen.findByLabelText('E-mail'), {
      target: { value: 'bloqueado@exemplo.test' },
    });
    fireEvent.change(screen.getByLabelText('Senha'), {
      target: { value: 'senha-qualquer-123' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Entrar' }));

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Muitas tentativas de acesso. Aguarde 1 minuto e 30 segundos antes de tentar novamente.',
    );
  });

  it('autentica e redireciona para o início após 204 no login', async () => {
    window.history.replaceState(null, '', '/entrar');
    let loggedIn = false;

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) {
        if (!loggedIn) {
          return new Response(null, { status: 401 });
        }
        return jsonResponse({
          id: 'u-2',
          nome: 'Bruno Comercial',
          email: 'bruno@exemplo.test',
          papel: 'comercial',
        });
      }
      if (url.endsWith('/auth/login')) {
        return jsonResponse({ etapa: 'verificar', expira_em: new Date(Date.now() + 600_000).toISOString() }, 202);
      }
      if (url.endsWith('/auth/2fa/verificar')) {
        loggedIn = true;
        return new Response(null, { status: 204 });
      }
      if (url.endsWith('/health')) {
        return jsonResponse({ status: 'ok' });
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    fireEvent.change(await screen.findByLabelText('E-mail'), {
      target: { value: 'bruno@exemplo.test' },
    });
    fireEvent.change(screen.getByLabelText('Senha'), {
      target: { value: 'minha-senha-segura-12' },
    });
    const submit = screen.getByRole('button', { name: 'Entrar' });
    submit.focus();
    fireEvent.click(submit);

    const heading2fa = await screen.findByRole('heading', { name: 'Verifique sua identidade' });
    expect(heading2fa).toHaveAttribute('tabindex', '-1');
    await waitFor(() => expect(heading2fa).toHaveFocus());

    fireEvent.change(screen.getByLabelText('Código do autenticador'), { target: { value: '012345' } });
    fireEvent.click(screen.getByRole('button', { name: 'Confirmar' }));


    expect(await screen.findByRole('heading', { name: 'Olá, Bruno Comercial' })).toBeInTheDocument();
    await waitFor(() => {
      expect(window.location.pathname).toBe('/');
    });
  });

  it('move o foco para o título ao entrar no 2º passo do login e ao cancelar de volta para Entrar', async () => {
    window.history.replaceState(null, '', '/entrar');

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) {
        return new Response(null, { status: 401 });
      }
      if (url.endsWith('/auth/login')) {
        return jsonResponse({ etapa: 'verificar', expira_em: new Date(Date.now() + 600_000).toISOString() }, 202);
      }
      if (url.endsWith('/auth/2fa/cancelar')) {
        return new Response(null, { status: 204 });
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    fireEvent.change(await screen.findByLabelText('E-mail'), {
      target: { value: 'bruno@exemplo.test' },
    });
    fireEvent.change(screen.getByLabelText('Senha'), {
      target: { value: 'minha-senha-segura-12' },
    });
    const entrarBtn = screen.getByRole('button', { name: 'Entrar' });
    entrarBtn.focus();
    fireEvent.click(entrarBtn);

    const heading2fa = await screen.findByRole('heading', { name: 'Verifique sua identidade' });
    expect(heading2fa).toHaveAttribute('tabindex', '-1');
    await waitFor(() => expect(heading2fa).toHaveFocus());

    const cancelarBtn = screen.getByRole('button', { name: 'Cancelar' });
    cancelarBtn.focus();
    fireEvent.click(cancelarBtn);

    const loginHeading = await screen.findByRole('heading', { name: 'Entrar' });
    expect(loginHeading).toHaveAttribute('tabindex', '-1');
    await waitFor(() => expect(loginHeading).toHaveFocus());
  });
});
