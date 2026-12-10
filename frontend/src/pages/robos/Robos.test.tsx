import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { App } from '../../App';
import { limparCatalogoEmMemoria } from './api';

// Só dados fictícios.
type Papel = 'gestor' | 'administrativo' | 'comercial';

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
}

const agora = Date.now();
const iso = (minAtras: number) => new Date(agora - minAtras * 60000).toISOString();

function cartao(robo: string, extra: Record<string, unknown> = {}) {
  return {
    robo,
    estado: 'no_ar',
    ultimo_batimento: iso(0),
    ultima_execucao: iso(5),
    proxima_execucao: iso(-10),
    taxa_7d: 75,
    taxa_30d: null,
    ultimo_erro: null,
    acionavel: robo === 'canario' || robo === 'bradesco',
    pedido_pendente: false,
    ...extra,
  };
}

const CATALOGO = {
  banco_nao_encontrado: {
    robo: 'excelsior',
    tipo: 'dado',
    titulo: 'Banco fora da lista do site',
    o_que_aconteceu: 'O banco do pedido não existe na lista do site.',
    como_corrigir: 'Ajuste o banco do pedido.',
  },
};

const ERRO = {
  codigo: 'banco_nao_encontrado',
  em: iso(30),
  origem: 'execucao',
  id: 'eeeeeeee-0000-4000-8000-000000000001',
  robo: 'excelsior',
  tipo: 'dado',
  titulo: 'Banco fora da lista do site',
  par_id: null,
};

let cartoes: unknown[];
let pedido: () => Response;
let chamadas: string[];
let diagnostico: Record<string, unknown> | null;
const PROPOSTO = {
  execucao_id: 'e-9',
  em: new Date().toISOString(),
  passo: 'empresa',
  seletor_sugerido: '#btnAvancar',
  confianca: 0.85,
  explicacao_pt: 'O botão Próximo mudou de id.',
};

function montar(papel: Papel) {
  window.history.replaceState(null, '', '/robos');
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const url = typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url;
    const metodo = init?.method ?? 'GET';
    chamadas.push(`${metodo} ${url}`);
    if (url.endsWith('/auth/me')) {
      return json({ id: 'u-1', nome: 'Usuária Teste', email: 'teste@exemplo.com', papel });
    }
    if (url.endsWith('/robos')) return json(cartoes);
    if (url.includes('/robos/erros/execucao/')) {
      return json({
        ...ERRO,
        ...CATALOGO.banco_nao_encontrado,
        tentativas: 2,
        seletores_falhos: null,
        passo: diagnostico ? 'empresa' : null,
        diagnostico,
      });
    }
    if (url.includes('/robos/erros')) return json({ itens: [ERRO], proximo: null });
    if (url.endsWith('/robos/catalogo')) return json(CATALOGO);
    if (url.endsWith('/robos/seletores-propostos')) return json([PROPOSTO]);
    if (metodo === 'POST' && url.includes('/pedidos')) return pedido();
    return new Response(null, { status: 404 });
  });
  render(<App />);
}

describe('Saúde dos robôs (/robos)', () => {
  beforeEach(() => {
    limparCatalogoEmMemoria();
    chamadas = [];
    diagnostico = null;
    pedido = () => json({ id: 'p-1', situacao: 'pendente' }, 202);
    cartoes = [
      cartao('excelsior'),
      cartao('canario', { estado: 'com_erro', ultimo_erro: { codigo: 'banco_nao_encontrado', em: iso(30) } }),
      cartao('bradesco', { estado: 'parado' }),
      cartao('backup', { estado: 'sem_dados', ultima_execucao: null, proxima_execucao: null, taxa_7d: null }),
    ];
  });
  afterEach(() => {
    vi.restoreAllMocks();
    window.history.replaceState(null, '', '/');
  });

  it('mostra um cartão por robô com estado em texto e taxas', async () => {
    montar('gestor');
    const canario = await screen.findByRole('article', { name: 'Robô Canário da Excelsior' });
    expect(within(canario).getByText('Com erro')).toBeInTheDocument();
    expect(within(canario).getByText('Banco fora da lista do site (banco_nao_encontrado)', { exact: false })).toBeInTheDocument();
    expect(within(await screen.findByRole('article', { name: 'Robô Excelsior' })).getByText('75 %')).toBeInTheDocument();
    expect(within(screen.getByRole('article', { name: 'Robô Bradesco' })).getByText('Parado')).toBeInTheDocument();
    expect(within(screen.getByRole('article', { name: 'Robô Backup' })).getByText('Sem dados')).toBeInTheDocument();
    expect(within(screen.getByRole('article', { name: 'Robô Backup' })).queryByText(/Sucesso em/)).toBeNull();
  });

  it('gestor vê "Acionar agora" só nos robôs acionáveis; administrativo não vê', async () => {
    montar('gestor');
    await screen.findByRole('article', { name: 'Robô Canário da Excelsior' });
    expect(screen.getAllByRole('button', { name: 'Acionar agora' })).toHaveLength(2);
    expect(within(screen.getByRole('article', { name: 'Robô Excelsior' })).queryByRole('button', { name: 'Acionar agora' })).toBeNull();
  });

  it('administrativo lê a tela sem botão de acionar', async () => {
    montar('administrativo');
    await screen.findByRole('article', { name: 'Robô Canário da Excelsior' });
    expect(screen.queryByRole('button', { name: 'Acionar agora' })).toBeNull();
    expect(screen.getByText(/somente leitura/)).toBeInTheDocument();
  });

  it('confirma e envia o pedido ao acionar', async () => {
    montar('gestor');
    const canario = await screen.findByRole('article', { name: 'Robô Canário da Excelsior' });
    fireEvent.click(within(canario).getByRole('button', { name: 'Acionar agora' }));
    const dialogo = await screen.findByRole('dialog');
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Acionar agora' }));
    await waitFor(() => expect(chamadas.some((c) => c.startsWith('POST') && c.endsWith('/robos/canario/pedidos'))).toBe(true));
  });

  it('mostra a recusa 409 no próprio cartão', async () => {
    pedido = () => new Response(null, { status: 409 });
    montar('gestor');
    const canario = await screen.findByRole('article', { name: 'Robô Canário da Excelsior' });
    fireEvent.click(within(canario).getByRole('button', { name: 'Acionar agora' }));
    fireEvent.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Acionar agora' }));
    expect(await within(canario).findByRole('alert')).toHaveTextContent('Já existe um pedido na fila');
  });

  it('desabilita o botão com pedido pendente', async () => {
    cartoes = [cartao('canario', { pedido_pendente: true })];
    montar('gestor');
    expect(await screen.findByRole('button', { name: 'Pedido na fila' })).toBeDisabled();
  });

  it('abre o detalhe do erro com "o que aconteceu" e "como corrigir"', async () => {
    montar('gestor');
    fireEvent.click(await screen.findByRole('button', { name: /Banco fora da lista do site/ }));
    const dialogo = await screen.findByRole('dialog');
    expect(await within(dialogo).findByText('O banco do pedido não existe na lista do site.')).toBeInTheDocument();
    expect(within(dialogo).getByText('Ajuste o banco do pedido.')).toBeInTheDocument();
  });

  it('mostra "O que a IA viu" no detalhe quando há diagnóstico', async () => {
    diagnostico = { causa: 'layout_mudou', explicacao_pt: 'O botão Próximo mudou de id.', seletor_sugerido: '#btnAvancar', confianca: 0.85 };
    montar('administrativo');
    fireEvent.click(await screen.findByRole('button', { name: /Banco fora da lista do site/ }));
    const dialogo = await screen.findByRole('dialog');
    expect(await within(dialogo).findByRole('heading', { name: 'O que a IA viu' })).toBeInTheDocument();
    expect(within(dialogo).getByText('O botão Próximo mudou de id.')).toBeInTheDocument();
    expect(within(dialogo).getByText('#btnAvancar')).toBeInTheDocument();
    expect(within(dialogo).getByText(/O site mudou de layout/)).toBeInTheDocument();
  });

  it('sem diagnóstico, o detalhe não mostra a seção da IA', async () => {
    montar('gestor');
    fireEvent.click(await screen.findByRole('button', { name: /Banco fora da lista do site/ }));
    const dialogo = await screen.findByRole('dialog');
    await within(dialogo).findByText('Ajuste o banco do pedido.');
    expect(within(dialogo).queryByText('O que a IA viu')).not.toBeInTheDocument();
  });

  it('gestor vê os seletores propostos', async () => {
    montar('gestor');
    const secao = await screen.findByRole('region', { name: 'Seletores propostos' });
    expect(within(secao).getByText('#btnAvancar')).toBeInTheDocument();
    expect(within(secao).getByText(/nunca aplica sozinho/)).toBeInTheDocument();
  });

  it('administrativo nem consulta os seletores propostos', async () => {
    montar('administrativo');
    await screen.findByRole('article', { name: 'Robô Excelsior' });
    expect(chamadas.some((c) => c.includes('seletores-propostos'))).toBe(false);
  });

  it('mostra o vazio e o erro da API na lista de erros', async () => {
    montar('gestor');
    await screen.findByRole('article', { name: 'Robô Excelsior' });
    vi.mocked(globalThis.fetch).mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url;
      if (url.includes('/robos/erros')) return json({ itens: [], proximo: null });
      return json(cartoes);
    });
    fireEvent.change(screen.getByLabelText('Período'), { target: { value: '30' } });
    expect(await screen.findByText('Nenhum erro nos últimos 30 dias.')).toBeInTheDocument();
    vi.mocked(globalThis.fetch).mockImplementation(async () => new Response(null, { status: 500 }));
    fireEvent.change(screen.getByLabelText('Tipo'), { target: { value: 'bloqueio' } });
    expect(await screen.findByText(/Não foi possível carregar os erros/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Tentar de novo' })).toBeInTheDocument();
  });

  it('comercial em /robos vê acesso restrito e nenhuma chamada aos robôs', async () => {
    montar('comercial');
    expect(await screen.findByText(/Acesso restrito/, { selector: 'h1' })).toBeInTheDocument();
    expect(chamadas.some((c) => c.includes('/robos'))).toBe(false);
  });

  it('menu "Saúde dos robôs" existe para gestor e administrativo, não para comercial', async () => {
    montar('comercial');
    await screen.findByRole('navigation', { name: 'Seções do sistema' });
    expect(screen.queryByRole('link', { name: 'Saúde dos robôs' })).toBeNull();
  });
});
