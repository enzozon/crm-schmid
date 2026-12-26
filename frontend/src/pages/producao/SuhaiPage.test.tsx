import { fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { components } from '../../api/schema';
import { App } from '../../App';

type Producao = components['schemas']['ProducaoSuhai'];
type Mes = components['schemas']['MesSuhai'];

const n = (quantidade: number, valor_centavos: number) => ({ quantidade, valor_centavos });
const linha = (documento: 'apolice' | 'endosso', quantidade: number, valor: number) =>
  ({ documento, atual: n(quantidade, valor), fechado: null, ajuste: null });
const corretora = (id: string, nome: string, documento: 'apolice' | 'endosso', quantidade: number, valor: number) =>
  ({ corretor_id: id, nome, ...linha(documento, quantidade, valor) });

const NOVEMBRO: Mes = {
  mes: '2026-11-01', aberto: false, dados_em: '2026-12-05T11:20:00Z', fechado_em: '2026-12-05T11:20:00Z',
  fechado_depois_do_prazo: false,
  totais: [
    { documento: 'apolice', atual: n(11, 1100000), fechado: n(10, 1000000), ajuste: n(1, 100000) },
    { documento: 'endosso', atual: n(2, -5000), fechado: n(2, -5000), ajuste: n(0, 0) },
  ],
  corretoras: [
    { corretor_id: 'alfa', nome: 'Alfa Fictícia', documento: 'apolice', atual: n(8, 900000), fechado: n(4, 400000), ajuste: n(4, 500000) },
    { corretor_id: 'beta', nome: 'Beta Fictícia', documento: 'apolice', atual: n(3, 200000), fechado: n(6, 600000), ajuste: n(-3, -400000) },
  ],
  sem_corretora: [],
};
const DEZEMBRO: Mes = {
  mes: '2026-12-01', aberto: true, dados_em: '2026-12-24T11:20:00Z', fechado_em: null,
  fechado_depois_do_prazo: false,
  totais: [linha('apolice', 30, 3000000), linha('endosso', 3, -20000)],
  corretoras: [
    corretora('zero', 'Zerada Fictícia', 'apolice', 0, 0),
    corretora('alfa', 'Alfa Fictícia', 'apolice', 8, 900000),
    corretora('alfa', 'Alfa Fictícia', 'endosso', 3, -20000),
    ...Array.from({ length: 10 }, (_, i) => corretora(`c${i}`, `Corretora Teste ${i}`, 'apolice', 2, 200000 - i)),
  ],
  sem_corretora: [{ codigo: '990001', ...linha('apolice', 2, 100000) }],
};
const DADOS: Producao = {
  ano: 2026, dados_em: '2026-12-25T11:20:00Z',
  ultima_coleta: { coletada_em: '2026-12-25T11:20:00Z', situacao: 'ok', falha: null },
  meses: [NOVEMBRO, DEZEMBRO],
};

function abrir(papel: string, dados: Producao | number) {
  const chamadas: string[] = [];
  const json = (corpo: unknown, status = 200) =>
    new Response(JSON.stringify(corpo), { status, headers: { 'Content-Type': 'application/json' } });
  vi.stubGlobal('fetch', vi.fn(async (entrada: RequestInfo | URL) => {
    const url = new URL(String(entrada));
    chamadas.push(url.pathname + url.search);
    if (url.pathname.endsWith('/auth/me')) return json({ id: 'u', nome: 'Pessoa Teste', email: 'pessoa@exemplo.test', papel });
    if (url.pathname.endsWith('/producao/suhai')) {
      return typeof dados === 'number' ? json({ detail: 'Falhou aqui' }, dados) : json(dados);
    }
    return json({});
  }));
  window.history.replaceState(null, '', '/producao/suhai');
  render(<App />);
  return chamadas;
}

const regiao = (nome: string | RegExp) => screen.findByRole('region', { name: nome });

describe('Produção Suhai', () => {
  beforeEach(() => { vi.useFakeTimers({ toFake: ['Date'], now: new Date(2026, 11, 26, 12) }); });
  afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });

  it('abre no mês mais recente, com apólices e endossos separados', async () => {
    const chamadas = abrir('gestor', DADOS);
    const topo = await regiao('Produção no painel da Suhai');
    expect(screen.getByRole('button', { name: 'dez/26' })).toHaveAttribute('aria-pressed', 'true');
    expect(within(topo).getByRole('article', { name: 'Apólices' })).toHaveTextContent(/30\.000,00.*30 apólices/);
    expect(within(topo).getByRole('article', { name: 'Endossos' })).toHaveTextContent(/-R\$\s200,00.*3 endossos/);
    expect(screen.getByText('Mês em andamento')).toBeInTheDocument();
    expect(screen.getByText(/Dados de 24\/12\/2026/)).toBeInTheDocument();
    expect(screen.queryByText(/líquid|cancelamento/i)).not.toBeInTheDocument();
    expect(chamadas.filter((c) => c.includes('suhai'))).toEqual([`/producao/suhai?ano=${new Date().getFullYear()}`]);
  });

  it('ordena por valor das apólices, com dez linhas, busca e ver todas', async () => {
    abrir('gestor', DADOS);
    const ranking = await regiao('Por corretora');
    const linhas = () => within(ranking).getAllByRole('row').slice(1);
    expect(linhas()).toHaveLength(10);
    expect(linhas()[0]).toHaveTextContent(/1º.*Alfa Fictícia.*8.*9\.000,00.*3.*-R\$\s200,00/);
    fireEvent.click(within(ranking).getByRole('button', { name: 'Ver todas (12)' }));
    expect(linhas()).toHaveLength(12);
    expect(linhas()[11]).toHaveTextContent(/Zerada Fictícia.*0.*R\$\s0,00/);
    fireEvent.change(within(ranking).getByLabelText('Buscar corretora'), { target: { value: 'zerada' } });
    expect(linhas()).toHaveLength(1);
    expect(linhas()[0]).toHaveTextContent('12º');
    const fora = await regiao('Sem corretora');
    expect(fora).toHaveTextContent(/990001.*1\.000,00/);
    expect(fora).toHaveTextContent('contam no total');
  });

  it('em mês fechado vale o número do fechamento, com o ajuste à parte', async () => {
    abrir('gestor', DADOS);
    fireEvent.click(await screen.findByRole('button', { name: 'nov/26' }));
    const apolices = within(await regiao('Produção no painel da Suhai')).getByRole('article', { name: 'Apólices' });
    expect(apolices).toHaveTextContent(/10\.000,00.*10 apólices no fechamento.*Ajuste depois do fechamento.*\+R\$\s1\.000,00.*Atual.*11\.000,00/);
    const linhas = within(await regiao('Por corretora')).getAllByRole('row').slice(1);
    expect(linhas[0]).toHaveTextContent(/1º.*Beta Fictícia.*6.*6\.000,00.*ajuste -3 · -R\$\s4\.000,00/);
    expect(linhas[1]).toHaveTextContent(/2º.*Alfa Fictícia.*4.*4\.000,00.*ajuste \+4 · \+R\$\s5\.000,00/);
    expect(screen.getByText(/^Fechado em 05\/12\/2026/)).toBeInTheDocument();
  });

  it.each([
    [new Date(2026, 11, 31, 23, 59), 'Mês em andamento'],
    [new Date(2027, 0, 1), 'Mês encerrado, ainda aberto: fecha no 5º dia útil'],
  ])('mês aberto diz se já terminou', async (agora, texto) => {
    vi.setSystemTime(agora);
    abrir('gestor', DADOS);
    expect(await screen.findByText(texto)).toBeInTheDocument();
  });

  it.each([
    [{ fechado_em: '2027-01-20T11:00:00Z', fechado_depois_do_prazo: true }, /Fechado depois do prazo, em 20\/01\/2027/],
    [{ fechado_em: null }, /sem coleta depois do fim do mês: número parcial/i],
  ])('explica a situação do mês encerrado', async (extra, texto) => {
    abrir('gestor', { ...DADOS, meses: [{ ...DEZEMBRO, aberto: false, ...extra }] });
    expect(await screen.findByText(texto)).toBeInTheDocument();
    if (extra.fechado_em === null) expect(screen.queryByText(/ajuste/i)).not.toBeInTheDocument();
  });

  it.each([
    ['navegador_sem_login', /navegador do robô não está logado/],
    ['codigo_novo_qualquer', /a coleta não terminou/],
  ])('mantém o último dado quando a coleta falha (%s)', async (falha, motivo) => {
    abrir('gestor', { ...DADOS, ultima_coleta: { coletada_em: '2026-12-26T11:20:00Z', situacao: 'falha', falha } });
    expect(await screen.findByRole('alert')).toHaveTextContent(motivo);
    expect(screen.queryByText(new RegExp(falha))).not.toBeInTheDocument();
    expect(await regiao('Por corretora')).toBeInTheDocument();
  });

  it('sem coleta nenhuma', async () => {
    abrir('gestor', { ano: 2026, dados_em: null, ultima_coleta: null, meses: [] });
    expect(await screen.findByText('Nenhuma coleta ainda')).toBeInTheDocument();
  });

  it('ano sem meses', async () => {
    abrir('gestor', { ...DADOS, meses: [] });
    expect(await screen.findByText(/Nenhum mês em \d{4}/)).toBeInTheDocument();
  });

  it('mostra o erro de leitura com nova tentativa', async () => {
    abrir('gestor', 500);
    expect(await screen.findByRole('alert')).toHaveTextContent('Falhou aqui');
    expect(screen.getByRole('button', { name: 'Tentar novamente' })).toBeInTheDocument();
  });

  it.each(['comercial', 'administrativo'])('fecha a tela para %s sem consultar a API', async (papel) => {
    const chamadas = abrir(papel, DADOS);
    expect(await screen.findByRole('heading', { name: 'Acesso restrito' })).toBeInTheDocument();
    expect(chamadas.filter((c) => c.includes('suhai'))).toEqual([]);
  });

  it('gestor chega pela escolha da seguradora', async () => {
    abrir('gestor', DADOS);
    window.history.replaceState(null, '', '/producao');
    fireEvent.popState(window);
    fireEvent.click(await screen.findByRole('link', { name: 'Abrir Suhai →' }));
    expect(await screen.findByRole('heading', { name: 'Produção Suhai' })).toBeInTheDocument();
  });
});
