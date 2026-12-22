import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { App } from '../../App';
import { limparCatalogoEmMemoria } from '../robos/api';

// #109: só dados fictícios.
type Papel = 'gestor' | 'administrativo' | 'comercial';

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
}

const ZERADOS = { na_fila: 0, enviando: 0, concluidos: 0, indeterminados: 0, em_revisao: 0 };
const base = {
  par_id: 'aaaaaaaa-0000-4000-8000-000000000001',
  razao_social: 'Corretora Fictícia de Teste',
  cnpj: '11444777000161',
  seguradora: 'excelsior',
  aprovada_em: '2026-12-08T12:00:00Z',
  aprovada_por_nome: 'Gestora Teste',
  criado_em: '2026-12-08T12:00:00Z',
  concluido_em: null,
  reconciliada_em: null,
  protocolo_seguradora: null,
};
const indeterminado = {
  ...base,
  id: 'bbbbbbbb-0000-4000-8000-000000000001',
  pedido_id: 'cccccccc-0000-4000-8000-000000000001',
  situacao: 'envio_indeterminado',
  motivo: 'sem_protocolo',
  intencao_clique_em: '2026-12-08T12:01:00Z',
};
const enviado = {
  ...base,
  id: 'bbbbbbbb-0000-4000-8000-000000000002',
  pedido_id: 'cccccccc-0000-4000-8000-000000000002',
  razao_social: 'Outra Corretora Fictícia',
  situacao: 'enviado',
  motivo: null,
  intencao_clique_em: '2026-12-08T12:01:00Z',
  protocolo_seguradora: 'EXC-FICT-000123',
};
const CATALOGO = {
  sem_protocolo: {
    robo: 'excelsior',
    tipo: 'tecnico',
    titulo: 'Sem protocolo',
    o_que_aconteceu: 'O site não mostrou o protocolo.',
    como_corrigir: 'Consulte o cadastro na seguradora e reconcilie o envio antes de tentar novamente.',
  },
};

function abrir(papel: Papel, envios: (url: string) => Response) {
  window.history.replaceState(null, '', '/cadastros/robo');
  const spy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
    const url = typeof input === 'string' ? input : input.toString();
    if (url.endsWith('/auth/me')) return json({ id: 'u-1', nome: 'Gestora Teste', email: 'g@exemplo.test', papel });
    if (url.endsWith('/robos/catalogo')) return json(CATALOGO);
    if (url.includes('/cadastros/robo/envios?')) return envios(url);
    return new Response(null, { status: 404 });
  });
  render(<App />);
  return spy;
}

const chamadasEnvios = (spy: ReturnType<typeof abrir>) =>
  spy.mock.calls.filter(([u]) => String(u).includes('/cadastros/robo/envios')).length;

describe('Cadastros — aba Robô (#109)', () => {
  // o catálogo fica em cache no módulo: sem limpar, um teste herda a promessa do anterior
  beforeEach(() => limparCatalogoEmMemoria());
  afterEach(() => {
    cleanup(); // desmonta antes de restaurar o fetch, senão efeitos pendentes chamam a rede real
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it('comercial não vê a aba e a URL direta mostra sem acesso, sem chamar a API', async () => {
    const spy = abrir('comercial', () => json({ detail: 'proibido' }, 403));
    expect(await screen.findByText('Você não tem acesso a esta área.')).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /Robô(?!s)/ })).not.toBeInTheDocument();
    expect(chamadasEnvios(spy)).toBe(0);
  });

  it('gestor vê contadores, link para a ficha e o indeterminado destacado com o texto do catálogo', async () => {
    abrir('gestor', () =>
      json({ itens: [indeterminado, enviado], proximo: null, contadores: { ...ZERADOS, concluidos: 1, indeterminados: 1 } }),
    );
    const nav = await screen.findByRole('navigation', { name: 'Navegação de Cadastros' });
    expect(within(nav).getByRole('link', { name: /Robô/ })).toHaveAttribute('aria-current', 'page');
    const kpis = await screen.findByRole('region', { name: 'Contadores dos envios' });
    expect(within(kpis).getByText('Indeterminados')).toBeInTheDocument();
    expect(within(kpis).getByText('reconciliar')).toBeInTheDocument();
    const tabela = await screen.findByRole('table');
    expect(within(tabela).getByRole('link', { name: 'Corretora Fictícia de Teste' })).toHaveAttribute(
      'href',
      `/cadastros/pedidos/${indeterminado.pedido_id}`,
    );
    const linha = within(tabela).getByText('Envio indeterminado').closest('tr');
    expect(linha).toHaveClass('robo-indeterminado');
    expect(await within(linha!).findByText(/reconcilie o envio antes de tentar novamente/)).toBeInTheDocument();
    expect(within(tabela).getByText('EXC-FICT-000123').closest('tr')).not.toHaveClass('robo-indeterminado');
    expect(screen.queryByText(/atualiza a cada 30 s/)).not.toBeInTheDocument();
  });

  it('filtra por situação e pede de novo a cada 30 s enquanto há envio em andamento', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const spy = abrir('administrativo', (url) =>
      json({
        itens: url.includes('situacao=enviado') ? [enviado] : [],
        proximo: null,
        contadores: { ...ZERADOS, na_fila: 1 },
      }),
    );
    expect(await screen.findByText(/atualiza a cada 30 s/)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Situação'), { target: { value: 'enviado' } });
    expect(await screen.findByText('EXC-FICT-000123')).toBeInTheDocument();
    const antes = chamadasEnvios(spy);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(30_000);
    });
    await waitFor(() => expect(chamadasEnvios(spy)).toBe(antes + 1));
    expect(String(spy.mock.calls.at(-1)?.[0])).toContain('situacao=enviado');
  });
});
