import { fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { components } from '../../api/schema';
import { App } from '../../App';

type Producao = components['schemas']['ProducaoMapfre'];
type Previa = components['schemas']['PreviaMapfre'];

const corretora = (corretor_id: string, nome: string, valor_centavos: number) =>
  ({ corretor_id, nome, lancamentos: 2, valor_centavos });
const vazio = (ano: number): Producao =>
  ({ ano, meses: [], meses_faltantes: [], meses_publicados: 0, total_centavos: 0 });
const DADOS: Producao = {
  ano: 2026,
  meses: [
    { mes: '2026-08-01', total_centavos: 500000, lancamentos: 2, corretoras: [corretora('a', 'Alfa Fictícia', 500000)], sem_corretora: [] },
    {
      mes: '2026-10-01', total_centavos: 1000000, lancamentos: 5,
      corretoras: [corretora('a', 'Alfa Fictícia', 700000), corretora('b', 'Beta Fictícia', 200000)],
      sem_corretora: [{ codigo: '990001', nome: 'GAMA TESTE', lancamentos: 1, valor_centavos: 100000 }],
    },
  ],
  meses_faltantes: ['2026-09-01', '2026-11-01'],
  meses_publicados: 2,
  total_centavos: 1500000,
};
const PREVIA: Previa = {
  mes: '2026-11-01', total_centavos: 300000, lancamentos: 3,
  linhas: [{ codigo: '990001', nome: 'GAMA TESTE', lancamentos: 3, valor_centavos: 300000, corretor_id: null }],
  conferencias: ['Conferência fictícia feita.'], avisos: ['Coluna Data Movto ausente.'],
  sha256: 'a'.repeat(64), substitui: null, total_atual_centavos: null, diferenca_centavos: null,
};

type Resposta = [unknown, number?];
function abrir(papel: string, rota: string, api: { ano?: (a: number) => Resposta; previa?: Resposta; publicar?: Resposta } = {}) {
  const envios: { caminho: string; campos: Record<string, unknown> }[] = [];
  const json = ([corpo, status = 200]: Resposta) =>
    new Response(JSON.stringify(corpo), { status, headers: { 'Content-Type': 'application/json' } });
  vi.stubGlobal('fetch', vi.fn(async (entrada: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(entrada));
    if (url.pathname.endsWith('/auth/me')) return json([{ id: 'u', nome: 'Pessoa Teste', email: 'pessoa@exemplo.test', papel }]);
    if (init?.body instanceof FormData) envios.push({ caminho: url.pathname, campos: Object.fromEntries(init.body) });
    else if (url.pathname.includes('/producao/mapfre')) envios.push({ caminho: url.pathname, campos: {} });
    if (url.pathname.endsWith('/producao/mapfre')) {
      const a = Number(url.searchParams.get('ano'));
      return json(api.ano?.(a) ?? [a === 2026 ? DADOS : vazio(a)]);
    }
    if (url.pathname.endsWith('/previa')) return json(api.previa ?? [PREVIA]);
    if (url.pathname.endsWith('/relatorios')) return json(api.publicar ?? [{ mes: PREVIA.mes, relatorio_id: 'r', status: 'publicado', total_centavos: 300000, lancamentos: 3 }]);
    return json([{}]);
  }));
  window.history.replaceState(null, '', rota);
  render(<App />);
  return envios;
}

async function escolherArquivo() {
  const campo = await screen.findByLabelText('Arquivo do relatório');
  fireEvent.change(campo, { target: { files: [new File(['ficticio'], 'relatorio-ficticio.xlsx')] } });
}

describe('Produção MAPFRE', () => {
  beforeEach(() => { vi.useFakeTimers({ toFake: ['Date'], now: new Date(2026, 11, 28, 12) }); });
  afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });

  it('mostra o mês, o anterior como "não enviado" e os códigos sem corretora', async () => {
    abrir('gestor', '/producao/mapfre');
    const ranking = await screen.findByRole('region', { name: 'Por corretora' });
    expect(within(ranking).getByRole('row', { name: /Alfa/ })).toHaveTextContent(/7\.000,00.*não enviado/);
    expect(screen.queryByText('sem produção')).not.toBeInTheDocument();
    expect(screen.getByText('Faltam os relatórios de setembro e novembro')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /setembro de 2026: falta/ })).toBeEnabled();
    expect(within(ranking).getByRole('row', { name: /Alfa/ })).toHaveTextContent('70,0%');
    expect(screen.getByRole('region', { name: 'Ainda sem corretora no CRM' })).toHaveTextContent(/GAMA TESTE.*990001/);
  });

  it('mês sem relatório explica e leva ao envio já com o mês escolhido', async () => {
    abrir('gestor', '/producao/mapfre');
    await screen.findByRole('region', { name: 'Por corretora' });
    fireEvent.click(screen.getByRole('button', { name: /setembro de 2026: falta/ }));
    expect(screen.getByText('Este mês ainda não tem relatório')).toBeInTheDocument();
    expect(screen.queryByRole('region', { name: 'Por corretora' })).not.toBeInTheDocument();
    expect(screen.getByRole('link', { name: /Enviar o relatório de setembro/ })).toHaveAttribute('href', '/producao/mapfre/enviar?mes=2026-09');
    fireEvent.change(screen.getByLabelText('Mês'), { target: { value: '2026-10-01' } });
    expect(await screen.findByRole('region', { name: 'Por corretora' })).toBeInTheDocument();
  });

  it('o mês do atalho já vem escolhido no envio', async () => {
    abrir('gestor', '/producao/mapfre/enviar?mes=2026-09');
    expect(await screen.findByLabelText('Mês do relatório')).toHaveValue('2026-09-01');
  });

  it('lista longa ganha busca e recolhe a cauda', async () => {
    const muitas = Array.from({ length: 12 }, (_, i) => corretora(`m${i}`, `Corretora ${String(i).padStart(2, '0')} Fictícia`, 900000 - i * 10000));
    const mes = { mes: '2026-10-01', total_centavos: 9000000, lancamentos: 24, corretoras: muitas, sem_corretora: [] };
    abrir('gestor', '/producao/mapfre', { ano: (a) => [a === 2026 ? { ...DADOS, meses: [mes], meses_faltantes: [], meses_publicados: 1 } : vazio(a)] });
    const ranking = await screen.findByRole('region', { name: 'Por corretora' });
    expect(within(ranking).getAllByRole('row')).toHaveLength(11);
    fireEvent.click(within(ranking).getByRole('button', { name: 'Mostrar as 12 corretoras' }));
    expect(within(ranking).getAllByRole('row')).toHaveLength(13);
    fireEvent.change(within(ranking).getByLabelText('Buscar corretora'), { target: { value: 'corretora 11' } });
    expect(within(ranking).getAllByRole('row')).toHaveLength(2);
    expect(within(ranking).getByRole('row', { name: /Corretora 11/ }).querySelector('.mapfre-pos')).toHaveTextContent(/^12$/);
    fireEvent.change(within(ranking).getByLabelText('Buscar corretora'), { target: { value: 'zzz' } });
    expect(within(ranking).getByText('Nenhuma corretora com esse nome.')).toBeInTheDocument();
  });

  it('com o mês anterior enviado, quem não aparece nele fica "sem produção"', async () => {
    const outubro = DADOS.meses[1]!;
    abrir('gestor', '/producao/mapfre', {
      ano: (a) => [a === 2026 ? { ...DADOS, meses: [{ ...DADOS.meses[0]!, mes: '2026-09-01' }, outubro] } : vazio(a)],
    });
    const ranking = await screen.findByRole('region', { name: 'Por corretora' });
    expect(within(ranking).getByRole('row', { name: /Alfa/ })).toHaveTextContent(/5\.000,00/);
    expect(within(ranking).getByRole('row', { name: /Beta/ })).toHaveTextContent('sem produção');
  });

  it('janeiro se compara com dezembro do ano anterior, e o acumulado é só do ano', async () => {
    const janeiro = { ...DADOS.meses[1]!, mes: '2026-01-01' };
    const dezembro = { ...DADOS.meses[0]!, mes: '2025-12-01', total_centavos: 1250000 };
    abrir('gestor', '/producao/mapfre', {
      ano: (a) => [a === 2026
        ? { ...DADOS, meses: [janeiro], meses_faltantes: [], meses_publicados: 1, total_centavos: 1000000 }
        : { ...vazio(a), meses: [dezembro], meses_publicados: 1, total_centavos: 1250000 }],
    });
    const indicadores = await screen.findByRole('region', { name: 'Indicadores do mês' });
    expect(indicadores).toHaveTextContent(/Contra dezembro.*2\.500,00 \(.?20,0%\).*12\.500,00/);
    expect(indicadores.querySelector('.mapfre-neg')).toBeInTheDocument();
    expect(indicadores).toHaveTextContent(/Corretoras do CRM com produção2/);
    expect(indicadores).toHaveTextContent(/1 código · R\$\s1\.000,00/);
    expect(screen.getByRole('region', { name: 'Resumo' })).toHaveTextContent(/Acumulado de 2026R\$\s10\.000,00/);
  });

  it.each([0, -100000])('mês com total %i mostra a participação como "—"', async (total) => {
    const mes = { ...DADOS.meses[1]!, total_centavos: total, sem_corretora: [] };
    abrir('gestor', '/producao/mapfre', { ano: (a) => [a === 2026 ? { ...DADOS, meses: [mes] } : vazio(a)] });
    const ranking = await screen.findByRole('region', { name: 'Por corretora' });
    const alfa = within(ranking).getByRole('row', { name: /Alfa/ });
    expect(alfa.querySelector('[data-r="parte"]')).toHaveTextContent(/^—$/);
  });

  it('ano só com meses faltantes não finge um mês escolhido e deixa escolher o primeiro', async () => {
    abrir('gestor', '/producao/mapfre', { ano: (a) => [a === 2026 ? { ...vazio(a), meses_faltantes: ['2026-01-01'] } : vazio(a)] });
    const seletor = await screen.findByLabelText('Mês');
    expect(seletor).toHaveDisplayValue('Mês');
    fireEvent.change(seletor, { target: { value: '2026-01-01' } });
    expect(screen.getByRole('link', { name: /Enviar o relatório de janeiro/ })).toBeInTheDocument();
  });

  it('vazio convida a enviar o primeiro relatório', async () => {
    abrir('gestor', '/producao/mapfre', { ano: (a) => [vazio(a)] });
    expect(await screen.findByRole('region', { name: 'Nenhum relatório de 2026' })).toHaveTextContent('Envie o relatório');
    expect(screen.getByRole('link', { name: 'Enviar relatório' })).toBeInTheDocument();
  });

  it('falha do servidor na consulta mostra o erro e tenta de novo', async () => {
    abrir('gestor', '/producao/mapfre', { ano: () => [{ detail: 'Falhou aqui' }, 500] });
    expect(await screen.findByRole('alert')).toHaveTextContent('Falhou aqui');
    expect(screen.getByRole('button', { name: 'Tentar novamente' })).toBeInTheDocument();
  });

  it('prévia mostra conferências e avisos; publicar reenvia o arquivo com o SHA-256', async () => {
    const envios = abrir('gestor', '/producao/mapfre/enviar');
    await escolherArquivo();
    const previa = await screen.findByRole('region', { name: 'Prévia' });
    expect(previa).toHaveTextContent(/3\.000,00.*Conferência fictícia feita\..*Data Movto.*1 código ainda sem corretora/);
    expect(envios[0]!.campos).not.toHaveProperty('mes');
    fireEvent.click(screen.getByRole('button', { name: 'Publicar novembro de 2026' }));
    expect(await screen.findByRole('status')).toHaveTextContent('Relatório de novembro de 2026 publicado.');
    const publicado = envios.find((e) => e.caminho.endsWith('/relatorios'))!.campos;
    expect(publicado).toMatchObject({ mes: '2026-11', sha256: PREVIA.sha256 });
    expect(publicado).not.toHaveProperty('substitui');
  });

  it('mês escolhido antes do arquivo vai na prévia; na troca do arquivo, não', async () => {
    const envios = abrir('gestor', '/producao/mapfre/enviar');
    fireEvent.change(await screen.findByLabelText('Mês do relatório'), { target: { value: '2026-11-01' } });
    await escolherArquivo();
    await screen.findByRole('region', { name: 'Prévia' });
    expect(envios[0]!.campos).toMatchObject({ mes: '2026-11' });
    await escolherArquivo();
    await screen.findByRole('region', { name: 'Prévia' });
    expect(envios).toHaveLength(2);
    expect(envios[1]!.campos).not.toHaveProperty('mes');
  });

  it('mês já publicado mostra a diferença, e descartar limpa a prévia', async () => {
    abrir('gestor', '/producao/mapfre/enviar', {
      previa: [{ ...PREVIA, substitui: 'r0', total_atual_centavos: 250000, diferenca_centavos: 50000 }],
    });
    await escolherArquivo();
    expect(await screen.findByRole('region', { name: 'Prévia' })).toHaveTextContent(/já está publicado com R\$\s2\.500,00.*\+R\$\s500,00/);
    fireEvent.click(screen.getByRole('button', { name: 'Descartar' }));
    expect(screen.queryByRole('region', { name: 'Prévia' })).not.toBeInTheDocument();
  });

  it('recusa de outro mês diz de que mês é e que nada foi gravado', async () => {
    abrir('gestor', '/producao/mapfre/enviar', {
      previa: [{ detail: 'As datas da coluna Data Emissão são de maio/2026, mas o mês escolhido é julho/2026.' }, 422],
    });
    await escolherArquivo();
    expect(await screen.findByRole('alert')).toHaveTextContent(/Este arquivo é de maio, não de julho.*Nada foi gravado\./);
    expect(screen.getByLabelText('Mês do relatório')).toHaveValue('2026-07-01');
  });

  it('conflito 409 na publicação pede nova prévia', async () => {
    abrir('gestor', '/producao/mapfre/enviar', { publicar: [{ detail: 'O arquivo ou o relatório vigente mudou.' }, 409] });
    await escolherArquivo();
    fireEvent.click(await screen.findByRole('button', { name: /^Publicar/ }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/desatualizada.*Nada foi gravado/);
    fireEvent.click(screen.getByRole('button', { name: 'Refazer a prévia' }));
    expect(await screen.findByRole('region', { name: 'Prévia' })).toBeInTheDocument();
  });

  it('falha na prévia diz que nada foi gravado; na publicação, não promete', async () => {
    abrir('gestor', '/producao/mapfre/enviar', { publicar: [{}, 500] });
    await escolherArquivo();
    fireEvent.click(await screen.findByRole('button', { name: /^Publicar/ }));
    const alerta = await screen.findByRole('alert');
    expect(alerta).toHaveTextContent('confira o mês antes de enviar de novo');
    expect(alerta).not.toHaveTextContent('Nada foi gravado');
  });

  it('falha do servidor na prévia', async () => {
    abrir('gestor', '/producao/mapfre/enviar', { previa: [{}, 500] });
    await escolherArquivo();
    expect(await screen.findByRole('alert')).toHaveTextContent(/falha no servidor.*Nada foi gravado/);
  });

  it.each(['administrativo', 'comercial'])('%s não vê a tela nem chama a API', async (papel) => {
    const envios = abrir(papel, '/producao/mapfre/enviar');
    expect(await screen.findByRole('heading', { name: 'Acesso restrito' })).toBeInTheDocument();
    expect(screen.queryByLabelText('Arquivo do relatório')).not.toBeInTheDocument();
    expect(envios).toEqual([]);
  });

  it('corretor cai no portal: nem a tela nem a API', async () => {
    const envios = abrir('corretor', '/producao/mapfre');
    await vi.waitFor(() => expect(window.location.pathname).not.toBe('/producao/mapfre'));
    expect(screen.queryByRole('heading', { name: 'Produção · MAPFRE' })).not.toBeInTheDocument();
    expect(envios).toEqual([]);
  });
});
