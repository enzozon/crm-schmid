import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from '../App';

const ATUAL = 'senha-ficticia-atual';
const NOVA = 'senha-ficticia-nova';

function jsonResponse(body: unknown, status = 200, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json', ...headers },
  });
}

function abrir(resposta: () => Response, papel = 'gestor', rota = '/trocar-senha') {
  window.history.replaceState(null, '', rota);
  const corpos: unknown[] = [];
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const url = typeof input === 'string' ? input : input.toString();
    if (url.endsWith('/auth/me')) {
      return jsonResponse({ id: 'u-1', nome: 'Ana Exemplo', email: 'ana@exemplo.test', papel, mfa_dispensado: true });
    }
    if (url.endsWith('/auth/senha')) {
      corpos.push(JSON.parse(String(init?.body)));
      return resposta();
    }
    return new Response(null, { status: 404 });
  });
  render(<App />);
  return corpos;
}

async function preencher(atual = ATUAL, nova = NOVA, confirmacao = nova) {
  fireEvent.change(await screen.findByLabelText('Senha atual'), { target: { value: atual } });
  fireEvent.change(screen.getByLabelText('Nova senha'), { target: { value: nova } });
  fireEvent.change(screen.getByLabelText('Confirmar nova senha'), { target: { value: confirmacao } });
  fireEvent.click(screen.getByRole('button', { name: 'Trocar senha' }));
}

describe('TrocarSenhaPage (/trocar-senha)', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('chega pelo menu do usuário com o título em foco', async () => {
    abrir(() => new Response(null, { status: 204 }), 'gestor', '/');
    fireEvent.click(await screen.findByRole('button', { name: /Ana Exemplo/ }));
    fireEvent.click(screen.getByRole('link', { name: 'Trocar senha' }));
    const titulo = await screen.findByRole('heading', { name: 'Trocar senha' });
    await waitFor(() => expect(titulo).toHaveFocus());
  });

  it('chega por Minha conta, o caminho do portal do corretor', async () => {
    abrir(() => new Response(null, { status: 204 }), 'corretor', '/minha-conta');
    fireEvent.click(await screen.findByRole('link', { name: 'Trocar senha' }));
    await screen.findByRole('heading', { name: 'Trocar senha' });
    expect(screen.getByRole('link', { name: 'Voltar' })).toHaveAttribute('href', '/portal');
  });

  it('troca, avisa que os outros acessos caíram e limpa os campos', async () => {
    const corpos = abrir(() => new Response(null, { status: 204 }));
    await preencher();
    const aviso = await screen.findByText(/Senha trocada/);
    expect(aviso).toHaveTextContent('Os outros acessos abertos foram encerrados.');
    expect(corpos).toEqual([{ senha_atual: ATUAL, senha_nova: NOVA }]);
    expect(screen.getByLabelText('Senha atual')).toHaveValue('');
    expect(screen.getByLabelText('Nova senha')).toHaveValue('');
    expect(screen.getByLabelText('Confirmar nova senha')).toHaveValue('');
  });

  it.each([
    ['curta', [ATUAL, 'curta', 'curta'], 'Nova senha', 'A senha deve ter pelo menos 12 caracteres.'],
    ['igual à atual', [ATUAL, ATUAL, ATUAL], 'Nova senha', 'A senha nova precisa ser diferente da atual.'],
    ['confirmação diferente', [ATUAL, NOVA, 'outra-senha-ficticia'], 'Confirmar nova senha', 'As senhas não conferem.'],
    ['atual vazia', ['', NOVA, NOVA], 'Senha atual', 'Informe a senha atual.'],
  ])('recusa sem chamar a API: %s', async (_nome, [atual, nova, confirmacao], campo, erro) => {
    const corpos = abrir(() => new Response(null, { status: 204 }));
    await preencher(atual, nova, confirmacao);
    const input = screen.getByLabelText(campo);
    expect(input).toHaveFocus();
    expect(input).toHaveAttribute('aria-invalid', 'true');
    expect(input).toHaveAccessibleDescription(expect.stringContaining(erro));
    expect(corpos).toEqual([]);
  });

  it('aponta a senha atual errada no campo dela', async () => {
    abrir(() => jsonResponse({ detail: 'Senha ou código inválido' }, 401));
    await preencher();
    const input = screen.getByLabelText('Senha atual');
    await waitFor(() => expect(input).toHaveFocus());
    expect(input).toHaveAccessibleDescription('Senha atual incorreta.');
  });

  it('avisa o bloqueio por tentativas com o tempo de espera', async () => {
    abrir(() => jsonResponse({ detail: 'x' }, 429, { 'Retry-After': '600' }));
    await preencher();
    expect(await screen.findByRole('alert')).toHaveTextContent('Muitas tentativas. Tente de novo em 10 min.');
  });

  it('volta para a entrada se a sessão acabou', async () => {
    abrir(() => jsonResponse({ detail: 'Não autenticado' }, 401));
    await preencher();
    await waitFor(() => expect(window.location.pathname).toBe('/entrar'));
  });

  it('avisa falha de conexão sem apagar o que foi digitado', async () => {
    abrir(() => {
      throw new TypeError('rede');
    });
    await preencher();
    expect(await screen.findByRole('alert')).toHaveTextContent('Não foi possível trocar a senha agora.');
    expect(screen.getByLabelText('Nova senha')).toHaveValue(NOVA);
  });
});
