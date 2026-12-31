import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from '../App';

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

describe('ContaPage (/minha-conta)', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('move o foco para o título em cada etapa da troca de autenticador e ao voltar para Minha conta', async () => {
    window.history.replaceState(null, '', '/minha-conta');

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) {
        return jsonResponse({
          id: 'u-1',
          nome: 'Ana Gestora',
          email: 'ana@exemplo.test',
          papel: 'gestor',
          mfa_ativo: true,
          mfa_pendente: false,
          mfa_dispensado: false,
        });
      }
      if (url.endsWith('/auth/2fa/troca/iniciar')) {
        return jsonResponse(
          { etapa: 'trocar', expira_em: new Date(Date.now() + 600_000).toISOString() },
          202,
        );
      }
      if (url.endsWith('/auth/2fa/cadastro/iniciar')) {
        return jsonResponse({
          uri_otpauth: 'otpauth://totp/Ficticio',
          chave_manual: 'CHAVEFICTICIA',
        });
      }
      if (url.endsWith('/auth/2fa/cadastro/confirmar')) {
        return jsonResponse({ codigos_recuperacao: ['CODIGO-FICTICIO-1'] });
      }
      if (url.endsWith('/auth/2fa/cancelar')) {
        return new Response(null, { status: 204 });
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    const contaHeading = await screen.findByRole('heading', { name: 'Minha conta' });
    expect(contaHeading).toHaveAttribute('tabindex', '-1');
    await waitFor(() => expect(contaHeading).toHaveFocus());

    // Inicia troca de autenticador
    fireEvent.change(screen.getByLabelText('Senha atual'), {
      target: { value: 'minha-senha-segura-12' },
    });
    fireEvent.change(screen.getByLabelText('Código do autenticador'), {
      target: { value: '123456' },
    });
    const trocarBtn = screen.getByRole('button', { name: 'Trocar autenticador' });
    trocarBtn.focus();
    fireEvent.click(trocarBtn);

    const configHeading = await screen.findByRole('heading', {
      name: 'Configure seu autenticador',
    });
    expect(configHeading).toHaveAttribute('tabindex', '-1');
    await waitFor(() => expect(configHeading).toHaveFocus());

    // Mostra QR e chave manual (botão acionado sai do DOM)
    const mostrarQrBtn = screen.getByRole('button', { name: 'Mostrar QR e chave manual' });
    mostrarQrBtn.focus();
    fireEvent.click(mostrarQrBtn);

    const novoCodigoInput = await screen.findByLabelText('Código do autenticador');
    await waitFor(() => {
      expect(
        screen.getByRole('heading', { name: 'Configure seu autenticador' }),
      ).toHaveFocus();
    });

    // Confirma cadastro e exibe códigos de recuperação
    fireEvent.change(novoCodigoInput, { target: { value: '654321' } });
    const confirmarBtn = screen.getByRole('button', { name: 'Confirmar' });
    confirmarBtn.focus();
    fireEvent.click(confirmarBtn);

    const codigosHeading = await screen.findByRole('heading', {
      name: 'Códigos de recuperação',
    });
    expect(codigosHeading).toHaveAttribute('tabindex', '-1');
    await waitFor(() => expect(codigosHeading).toHaveFocus());

    // Conclui e volta para Minha conta
    const continuarBtn = screen.getByRole('button', { name: 'Continuar' });
    continuarBtn.focus();
    fireEvent.click(continuarBtn);

    const contaHeadingVolta = await screen.findByRole('heading', { name: 'Minha conta' });
    await waitFor(() => expect(contaHeadingVolta).toHaveFocus());

    // Inicia troca novamente e cancela de volta para Minha conta
    fireEvent.change(screen.getByLabelText('Senha atual'), {
      target: { value: 'minha-senha-segura-12' },
    });
    fireEvent.change(screen.getByLabelText('Código do autenticador'), {
      target: { value: '123456' },
    });
    const trocarBtn2 = screen.getByRole('button', { name: 'Trocar autenticador' });
    trocarBtn2.focus();
    fireEvent.click(trocarBtn2);

    const configHeading2 = await screen.findByRole('heading', {
      name: 'Configure seu autenticador',
    });
    await waitFor(() => expect(configHeading2).toHaveFocus());

    const cancelarBtn = screen.getByRole('button', { name: 'Cancelar' });
    cancelarBtn.focus();
    fireEvent.click(cancelarBtn);

    const contaHeadingAposCancelar = await screen.findByRole('heading', { name: 'Minha conta' });
    await waitFor(() => expect(contaHeadingAposCancelar).toHaveFocus());
  });
  it('com 2FA pendente oferece configurar pela tela de entrada, sem pedir senha nem código aqui', async () => {
    window.history.replaceState(null, '', '/minha-conta');
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) {
        return jsonResponse({
          id: 'u-1', nome: 'Ana Gestora', email: 'ana@exemplo.test', papel: 'gestor',
          mfa_ativo: false, mfa_pendente: true, mfa_dispensado: false,
        });
      }
      return new Response(null, { status: 404 });
    });

    render(<App />);

    await screen.findByRole('heading', { name: 'Minha conta' });
    expect(screen.getByRole('heading', { name: 'Autenticação em dois fatores' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Senha' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Configurar 2FA com minha senha' })).toHaveAttribute(
      'href',
      '/entrar?configurar-2fa',
    );
    expect(screen.queryByLabelText('Senha atual')).not.toBeInTheDocument();
    expect(screen.queryByRole('textbox', { name: /código/i })).not.toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Trocar senha' })).toHaveAttribute('href', '/trocar-senha');
  });

  it('mostra o erro da troca de autenticador em alerta e mantém os campos rotulados', async () => {
    window.history.replaceState(null, '', '/minha-conta');
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) {
        return jsonResponse({
          id: 'u-1', nome: 'Ana Gestora', email: 'ana@exemplo.test', papel: 'gestor',
          mfa_ativo: true, mfa_pendente: false, mfa_dispensado: false,
        });
      }
      if (url.endsWith('/auth/2fa/troca/iniciar')) return jsonResponse({ detail: 'x' }, 401);
      return new Response(null, { status: 404 });
    });

    render(<App />);

    fireEvent.change(await screen.findByLabelText('Senha atual'), { target: { value: 'minha-senha-segura-12' } });
    fireEvent.click(screen.getByLabelText('Usar código de recuperação'));
    fireEvent.change(screen.getByLabelText('Código de recuperação'), { target: { value: 'ABCD-1234' } });
    fireEvent.click(screen.getByRole('button', { name: 'Trocar autenticador' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('Dados inválidos ou etapa expirada');
    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringMatching(/\/auth\/2fa\/troca\/iniciar$/),
      expect.objectContaining({
        method: 'POST',
        body: JSON.stringify({ senha: 'minha-senha-segura-12', codigo: 'ABCD-1234', tipo: 'recuperacao' }),
      }),
    );
  });
});
