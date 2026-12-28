import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from '../App';

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

describe('InvitePage (/convite)', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('lê token de #t=, limpa o fragmento da URL, valida senha < 12 e aceita com CSRF', async () => {
    window.history.replaceState(null, '', '/convite#t=token-ficticio-seguro');
    const replaceSpy = vi.spyOn(window.history, 'replaceState');

    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/convites/preview')) {
        return jsonResponse({ nome: 'Carla Administrativa' });
      }
      if (url.endsWith('/auth/convites/aceitar')) {
        return jsonResponse({ etapa: 'cadastrar', expira_em: new Date(Date.now() + 600_000).toISOString() }, 202);
      }
      if (url.endsWith('/auth/2fa/cadastro/iniciar')) {
        return jsonResponse({ uri_otpauth: 'otpauth://totp/Ficticio', chave_manual: 'CHAVEFICTICIA' });
      }
      if (url.endsWith('/auth/2fa/cadastro/confirmar')) {
        return jsonResponse({ codigos_recuperacao: ['CODIGO-FICTICIO'] });
      }
      if (url.endsWith('/auth/me')) {
        return jsonResponse({
          id: 'u-3',
          nome: 'Carla Administrativa',
          email: 'carla@exemplo.test',
          papel: 'administrativo',
        });
      }
      if (url.endsWith('/health')) {
        return jsonResponse({ status: 'ok' });
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    expect(
      await screen.findByRole('heading', { name: 'Olá, Carla Administrativa' }),
    ).toBeInTheDocument();
    expect(document.title).toBe('Aceitar convite · CRM Schmid');
    expect(window.location.hash).toBe('');
    expect(replaceSpy).toHaveBeenCalledWith(null, '', '/convite');

    expect(fetchSpy).toHaveBeenCalledWith(
      'http://localhost:8000/auth/convites/preview',
      expect.objectContaining({
        method: 'POST',
        credentials: 'include',
        headers: expect.objectContaining({
          'X-Requested-With': 'crm',
          'Content-Type': 'application/json',
        }),
        body: JSON.stringify({ token: 'token-ficticio-seguro' }),
      }),
    );

    // Senha curta (< 12) deve bloquear envio e associar erro acessível
    const novaSenhaInput = screen.getByLabelText('Nova senha');
    const confirmarInput = screen.getByLabelText('Confirmar senha');

    fireEvent.change(novaSenhaInput, { target: { value: 'curta12345' } });
    fireEvent.change(confirmarInput, { target: { value: 'curta12345' } });
    fireEvent.click(screen.getByRole('button', { name: 'Definir senha e entrar' }));

    expect(novaSenhaInput).toHaveAttribute('aria-invalid', 'true');
    expect(screen.getByText('A senha deve ter pelo menos 12 caracteres.')).toBeInTheDocument();
    expect(fetchSpy).not.toHaveBeenCalledWith(
      'http://localhost:8000/auth/convites/aceitar',
      expect.anything(),
    );

    // Confirmação divergente bloqueia envio
    fireEvent.change(novaSenhaInput, { target: { value: 'frase-secreta-bem-longa' } });
    fireEvent.change(confirmarInput, { target: { value: 'outra-senha-bem-longa' } });
    fireEvent.click(screen.getByRole('button', { name: 'Definir senha e entrar' }));
    expect(confirmarInput).toHaveAttribute('aria-invalid', 'true');
    expect(screen.getByText('As senhas não conferem.')).toBeInTheDocument();

    // Senha válida >= 12 caracteres aceita convite e entra no app
    fireEvent.change(confirmarInput, { target: { value: 'frase-secreta-bem-longa' } });
    const definirBtn = screen.getByRole('button', { name: 'Definir senha e entrar' });
    definirBtn.focus();
    fireEvent.click(definirBtn);

    const cadastroHeading = await screen.findByRole('heading', { name: 'Configure seu autenticador' });
    expect(cadastroHeading).toHaveAttribute('tabindex', '-1');
    await waitFor(() => expect(cadastroHeading).toHaveFocus());

    const mostrarQrBtn = screen.getByRole('button', { name: 'Mostrar QR e chave manual' });
    mostrarQrBtn.focus();
    fireEvent.click(mostrarQrBtn);

    const codigoInput = await screen.findByLabelText('Código do autenticador');
    await waitFor(() => {
      expect(screen.getByRole('heading', { name: 'Configure seu autenticador' })).toHaveFocus();
    });

    fireEvent.change(codigoInput, { target: { value: '012345' } });
    const confirmarBtn = screen.getByRole('button', { name: 'Confirmar' });
    confirmarBtn.focus();
    fireEvent.click(confirmarBtn);

    const codigosHeading = await screen.findByRole('heading', { name: 'Códigos de recuperação' });
    expect(codigosHeading).toHaveAttribute('tabindex', '-1');
    await waitFor(() => expect(codigosHeading).toHaveFocus());
    expect(screen.getByText('CODIGO-FICTICIO')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Continuar' }));

    await waitFor(() => {
      expect(window.location.pathname).toBe('/');
    });
    expect(await screen.findByText('Schmid Corretora · Administrativo')).toBeInTheDocument();
    expect(
      screen.getByRole('heading', { name: 'Olá, Carla Administrativa' }),
    ).toBeInTheDocument();
    await waitFor(() => {
      expect(fetchSpy).toHaveBeenCalledWith(
        'http://localhost:8000/health',
        expect.objectContaining({ method: 'GET', credentials: 'include' }),
      );
    });
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();

    expect(fetchSpy).toHaveBeenCalledWith(
      'http://localhost:8000/auth/convites/aceitar',
      expect.objectContaining({
        method: 'POST',
        credentials: 'include',
        headers: expect.objectContaining({
          'X-Requested-With': 'crm',
        }),
        body: JSON.stringify({
          token: 'token-ficticio-seguro',
          senha: 'frase-secreta-bem-longa',
        }),
      }),
    );
  });

  it('exibe mensagem de convite inválido quando o preview devolve 404', async () => {
    window.history.replaceState(null, '', '/convite#t=token-expirado');

    vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(null, { status: 404 }));

    render(<App />);

    expect(await screen.findByRole('heading', { name: 'Convite inválido' })).toBeInTheDocument();
    expect(screen.getByRole('alert')).toHaveTextContent(
      'Peça um novo convite ao gestor da corretora.',
    );
    expect(window.location.hash).toBe('');
  });

  it('exibe convite inválido sem chamar API quando falta o fragmento #t=', async () => {
    window.history.replaceState(null, '', '/convite');
    const fetchSpy = vi.spyOn(globalThis, 'fetch');

    render(<App />);

    expect(await screen.findByRole('heading', { name: 'Convite inválido' })).toBeInTheDocument();
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it('move o foco para o título de Entrar ao cancelar o cadastro de 2FA do convite', async () => {
    window.history.replaceState(null, '', '/convite#t=token-cancelar-2fa');

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/convites/preview')) {
        return jsonResponse({ nome: 'Carla Administrativa' });
      }
      if (url.endsWith('/auth/convites/aceitar')) {
        return jsonResponse(
          { etapa: 'cadastrar', expira_em: new Date(Date.now() + 600_000).toISOString() },
          202,
        );
      }
      if (url.endsWith('/auth/2fa/cancelar')) {
        return new Response(null, { status: 204 });
      }
      if (url.endsWith('/auth/me')) {
        return new Response(null, { status: 401 });
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    await screen.findByRole('heading', { name: 'Olá, Carla Administrativa' });
    fireEvent.change(screen.getByLabelText('Nova senha'), {
      target: { value: 'frase-secreta-bem-longa' },
    });
    fireEvent.change(screen.getByLabelText('Confirmar senha'), {
      target: { value: 'frase-secreta-bem-longa' },
    });
    const definirBtn = screen.getByRole('button', { name: 'Definir senha e entrar' });
    definirBtn.focus();
    fireEvent.click(definirBtn);

    const cadastroHeading = await screen.findByRole('heading', {
      name: 'Configure seu autenticador',
    });
    await waitFor(() => expect(cadastroHeading).toHaveFocus());

    const cancelarBtn = screen.getByRole('button', { name: 'Cancelar' });
    cancelarBtn.focus();
    fireEvent.click(cancelarBtn);

    const loginHeading = await screen.findByRole('heading', { name: 'Entrar' });
    expect(loginHeading).toHaveAttribute('tabindex', '-1');
    await waitFor(() => expect(loginHeading).toHaveFocus());
  });
});
