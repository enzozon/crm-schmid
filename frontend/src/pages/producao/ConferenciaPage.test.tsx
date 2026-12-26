import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from '../../App';
import { repartir } from '../../components/producao/conferencia/BarraValor';
import { frase, mesesDaLista, type Conferencia, type DetalheConferencia, type Seguradora } from '../../components/producao/conferencia/textos';

const seg = (seguradora: string, nome: string, estado: Seguradora['estado'], valor: string | null, extra: Partial<Seguradora> = {}): Seguradora => ({
  seguradora, nome, estado, valor, portal: valor, crm: valor, metas: valor, motivo_metas: null, onde: null, falta: null,
  motivo: null, dados_de: '2026-12-01T10:42:00Z', dados_ate: null, nao_enviado_metas: false, acao: null, ...extra,
});
const JUSTOS = seg('justos', 'Justos', 'nao_bate', '1000.00', {
  metas: '900.00', onde: 'metas', falta: '100.00', motivo: 'metas_diferente',
});
const BRADESCO = seg('bradesco', 'Bradesco', 'nao_bate', '500.00', {
  portal: null, metas: '450.00', onde: 'metas', falta: '50.00', motivo: 'acumulado_de_dia_anterior',
});
const YOUSE = seg('youse', 'Youse', 'bate', '1500.00', { metas: null, motivo_metas: 'fora_das_metas' });
const MAPFRE = seg('mapfre', 'MAPFRE', 'falta_conferir', '300.00', { motivo: 'sem_conferencia' });
const TOKIO = seg('tokio', 'Tokio', 'fora', '80.00', { motivo: 'mes_incompleto', dados_ate: '2026-11-24' });
const ZURICH = seg('zurich', 'Zurich', 'fora', null, { motivo: 'sem_dado' });

const lista = (seguradoras: Seguradora[], extra: Partial<Conferencia> = {}): Conferencia => ({
  mes: '2026-11-01', percentual: '45.4', conferido_em: '2026-12-01T10:42:00Z', valor_total: '3300.00', valor_batendo: '1500.00',
  seguradoras, ...extra,
});
const detalhe = (s: Seguradora, extra: Partial<DetalheConferencia> = {}): DetalheConferencia => ({
  ...s, corretoras: null, corretoras_batem: null, motivo_sem_corretoras: 'origem_sem_corretora', ...extra,
});
const json = (corpo: unknown, status = 200) =>
  new Response(JSON.stringify(corpo), { status, headers: { 'Content-Type': 'application/json' } });

type Rota = (url: URL, corpo?: unknown) => Response | Promise<Response>;
function abrir(rotas: Record<string, Rota>) {
  const chamadas: { rota: string; corpo?: unknown }[] = [];
  vi.stubGlobal('fetch', vi.fn(async (entrada: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(entrada));
    if (url.pathname.endsWith('/auth/me')) return json({ id: 'u', nome: 'Pessoa Teste', email: 'p@exemplo.test', papel: 'gestor' });
    const i = url.pathname.indexOf('/producao/conferencia');
    if (i < 0) return json({});
    const rota = `${init?.method ?? 'GET'} ${url.pathname.slice(i + '/producao/conferencia'.length)}`;
    const corpo: unknown = init?.body ? JSON.parse(String(init.body)) : undefined;
    chamadas.push({ rota, corpo });
    return rotas[rota]?.(url, corpo) ?? json({ detail: `sem rota ${rota}` }, 500);
  }));
  window.history.replaceState(null, '', '/producao/conferencia');
  render(<App />);
  return chamadas;
}
const verOnde = (nome: string) => screen.findByRole('button', { name: `Ver onde em ${nome}` });

describe('Conferência de valores', () => {
  afterEach(() => { vi.unstubAllGlobals(); });

  it('mostra o percentual do servidor, quem não bate e o resto na sanfona', async () => {
    abrir({ 'GET ': () => json(lista([JUSTOS, YOUSE, MAPFRE, TOKIO, ZURICH])) });
    expect(await screen.findByText('45,4%')).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: '1 precisa de você' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: /^Justos: faltam R\$\s100,00 nas Metas$/ })).toBeInTheDocument();
    const tabela = screen.getByRole('table', { name: 'Valor por seguradora' });
    expect(within(tabela).queryByText('Tokio')).not.toBeInTheDocument();
    const fora = screen.getByRole('button', { name: '2 fora da conta' });
    expect(fora).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(fora);
    expect(fora).toHaveAttribute('aria-expanded', 'true');
    const painel = screen.getByRole('region', { name: '2 fora da conta' });
    expect(painel).toHaveTextContent('Incompleto, dados até 24/11');
    expect(painel).toHaveTextContent(/ZurichO CRM não tem valor deste mês\.sem dado/);
    expect(painel).not.toHaveTextContent(/R\$\s0,00/);
  });

  it('sem percentual diz o porquê, nunca zero', async () => {
    abrir({ 'GET ': () => json(lista([ZURICH], { percentual: null, valor_total: null, conferido_em: null })) });
    expect(await screen.findByText('Sem percentual')).toBeInTheDocument();
    expect(screen.getByText('Nenhuma seguradora tem valor que entre na conta deste mês.')).toBeInTheDocument();
    expect(screen.getByText(/Sem horário de conferência/)).toBeInTheDocument();
    expect(screen.getByText('Nenhuma diferença encontrada no que já foi conferido.')).toBeInTheDocument();
    expect(document.body).not.toHaveTextContent('0,0%');
  });

  it('lista vazia fala de acesso, não de "tudo certo"', async () => {
    abrir({ 'GET ': () => json(lista([], { percentual: null, valor_total: null, conferido_em: null })) });
    expect(await screen.findByRole('heading', { name: 'Sem acesso aos valores' })).toBeInTheDocument();
    expect(screen.getByText(/não tem acesso às Metas/)).toBeInTheDocument();
    expect(screen.queryByText('Nada esperando você')).not.toBeInTheDocument();
  });

  it('falha mostra o erro e deixa tentar de novo', async () => {
    let vez = 0;
    abrir({ 'GET ': () => (vez++ ? json(lista([YOUSE])) : json({ detail: 'Serviço fora do ar' }, 503)) });
    expect(await screen.findByRole('alert')).toHaveTextContent('Serviço fora do ar');
    fireEvent.click(screen.getByRole('button', { name: 'Tentar novamente' }));
    expect(await screen.findByText('Tudo o que foi lido está batendo.')).toBeInTheDocument();
  });

  it('o detalhe lista as corretoras, explica o valor nulo e devolve o foco', async () => {
    abrir({
      'GET ': () => json(lista([BRADESCO])),
      'GET /bradesco': () => json(detalhe(BRADESCO, {
        corretoras: [{ corretor_id: 'c1', nome: 'Corretora Exemplo Baía', portal: null, crm: '80.00', metas: '20.00', falta: '60.00' },
          { corretor_id: 'c2', nome: 'Corretora Exemplo Cedro', portal: null, crm: '10.00', metas: '20.00', falta: '-10.00' }],
        corretoras_batem: 3, motivo_sem_corretoras: null,
      })),
    });
    const botao = await verOnde('Bradesco');
    botao.focus();
    fireEvent.click(botao);
    const folha = await screen.findByRole('dialog', { name: 'Detalhe da seguradora' });
    expect(await within(folha).findByText('Está em 2 corretoras')).toBeInTheDocument();
    expect(folha).toHaveTextContent('Corretora Exemplo Baía− 60,00');
    expect(folha).toHaveTextContent('Corretora Exemplo Cedro+ 10,00');
    expect(folha).toHaveTextContent('As outras 3 batem.');
    expect(folha).toHaveTextContent('Portal: A leitura guardada não traz um total do portal');
    fireEvent.click(within(folha).getByRole('button', { name: 'Fechar detalhe' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  });

  it('sem divisão por corretora mostra o motivo, nunca lista vazia', async () => {
    abrir({ 'GET ': () => json(lista([JUSTOS])), 'GET /justos': () => json(detalhe(JUSTOS)) });
    fireEvent.click(await verOnde('Justos'));
    expect(await screen.findByText('A origem dos dados não separa este valor por corretora.')).toBeInTheDocument();
  });

  it('troca de mês pede o mês novo', async () => {
    const vistos: (string | null)[] = [];
    abrir({ 'GET ': (u) => { vistos.push(u.searchParams.get('mes')); return json(lista([YOUSE])); } });
    await screen.findByText('45,4%');
    fireEvent.change(screen.getByRole('combobox', { name: 'Mês' }), { target: { value: mesesDaLista()[3] } });
    await waitFor(() => expect(vistos).toEqual([mesesDaLista()[1], mesesDaLista()[3]]));
  });

  it('frase não inventa número e diz quando sobra', () => {
    expect(frase({ ...JUSTOS, falta: null, metas: null })).toBe('as Metas estão diferentes do CRM');
    expect(frase({ ...JUSTOS, onde: 'crm', falta: '-10.00' })).toMatch(/^sobram R\$\s10,00 no CRM$/);
  });

  it('as barras somam 50 e quem tem valor aparece', () => {
    for (const v of [[1, 1, 1], [1, 999999, 5], [412860, 238604, 96540, 186420, 92315, 148730]]) {
      const n = repartir(v);
      expect(n.reduce((a, b) => a + b, 0)).toBe(50);
      expect(Math.min(...n)).toBeGreaterThan(0);
    }
    expect(repartir([])).toEqual([]);
  });
});
