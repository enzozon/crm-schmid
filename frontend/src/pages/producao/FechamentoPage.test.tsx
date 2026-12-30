import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from '../../App';
import type { components } from '../../api/schema';

type Fechamento = components['schemas']['FechamentoMensal'];
type Seguradora = Fechamento['seguradoras'][number];
type Medida = Seguradora['medidas'][number];

const medida = (nome: string, extra: Partial<Medida> = {}): Medida => ({
  medida: nome, periodo: null, produto: null, unidade: 'reais', portal: '100.00', crm: '100.00', metas: '100.00',
  segundo_calculo: '100.00', situacao: 'confere', motivo: null, dados_de: '2026-12-01T10:42:00Z', ...extra,
});
const SEGUNDA_FONTE: Seguradora['segunda_fonte'] = {
  situacao: 'sem_prova', motivo: 'segunda_fonte_ausente', itens: 0, sem_explicacao: 0, precisao_reais: false, decidiu: false,
};
const justos = (medidas: Medida[], extra: Partial<Seguradora> = {}): Seguradora => ({
  seguradora: 'justos', dados_ate: null, estado: 'falta_conferir', segunda_fonte: SEGUNDA_FONTE, medidas, marca: null, versao: 'a'.repeat(64), ...extra,
});
const DIVERGE = medida('emitida', { situacao: 'diverge', motivo: 'metas_diferente', metas: '90.00' });
const SEM_PROVA = medida('comissao', { situacao: 'sem_prova', motivo: 'sem_valor_nas_metas', metas: null });
const MARCA = { por: 'Pessoa Teste', em: '2026-12-02T12:00:00Z', mudou: false, coleta_nova: null };

function abrir(seguradoras: Seguradora[], opcoes: { pode?: boolean; envio?: { status: number; corpo: unknown } } = {}) {
  const chamadas: { url: string; corpo?: unknown }[] = [];
  const json = (corpo: unknown, status = 200) =>
    new Response(JSON.stringify(corpo), { status, headers: { 'Content-Type': 'application/json' } });
  vi.stubGlobal('fetch', vi.fn(async (entrada: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(entrada));
    if (url.pathname.endsWith('/auth/me')) return json({ id: 'u', nome: 'Pessoa Teste', email: 'p@exemplo.test', papel: 'gestor' });
    if (!url.pathname.includes('/producao/fechamento')) return json({});
    if (init?.method === 'POST') {
      chamadas.push({ url: url.pathname, corpo: JSON.parse(String(init.body)) });
      return json(opcoes.envio?.corpo, opcoes.envio?.status);
    }
    chamadas.push({ url: url.pathname + url.search });
    return json({ mes: url.searchParams.get('mes') ?? '2026-11-01', pode_marcar: opcoes.pode ?? true, seguradoras });
  }));
  window.history.replaceState(null, '', '/producao/fechamento');
  render(<App />);
  return chamadas;
}
const botao = () => screen.findByRole('button', { name: 'Marcar conferido' });

describe('Fechamento mensal', () => {
  afterEach(() => { vi.unstubAllGlobals(); });

  it('mostra os três valores, a situação em texto e onde está a diferença, e trava a marca', async () => {
    abrir([justos([DIVERGE, medida('linhas', { unidade: 'quantidade', portal: '3', crm: '3', metas: '3', segundo_calculo: '3' })])]);
    const tabela = await screen.findByRole('table', { name: 'Justos em novembro de 2026: portal, CRM e Metas' });
    const linha = within(tabela).getByRole('row', { name: /Prêmio emitido/ });
    expect(linha).toHaveTextContent(/100,00.*100,00.*90,00.*Diverge/);
    expect(linha).toHaveTextContent('O valor nas Metas é diferente do valor do CRM.');
    expect(linha).toHaveTextContent(/Metas: R\$\s10,00 a menos que o CRM/);
    expect(within(tabela).getByRole('row', { name: /Linhas do extrato 3 3 3 Confere/ })).toBeInTheDocument();
    expect(await botao()).toBeDisabled();
    expect(screen.getByText(/1 medida diverge/)).toBeInTheDocument();
  });

  it('sem prova mostra o motivo, nunca zero, e deixa marcar', async () => {
    const marcada = justos([SEM_PROVA], { marca: MARCA });
    const chamadas = abrir([justos([SEM_PROVA])], { envio: { status: 200, corpo: marcada } });
    const linha = await screen.findByRole('row', { name: /Comissão/ });
    expect(linha).toHaveTextContent('sem valor');
    expect(linha).toHaveTextContent('Sem prova');
    expect(linha).toHaveTextContent('As Metas não têm a coleta deste mês.');
    expect(linha).not.toHaveTextContent(/R\$\s0,00/);
    expect(screen.getByText(/Sem prova completa em 1 medida/)).toBeInTheDocument();
    fireEvent.click(await botao());
    expect(await screen.findByText(/Conferido por Pessoa Teste em/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Marcar conferido' })).not.toBeInTheDocument();
    expect(chamadas.at(-1)?.corpo).toEqual({ seguradora: 'justos', mes: '2026-11-01', versao: 'a'.repeat(64) });
  });

  it('avisa que mudou depois de conferido e deixa marcar de novo', async () => {
    abrir([justos([medida('emitida')], { marca: { ...MARCA, mudou: true } })]);
    expect(await screen.findByText('Mudou depois de conferido.')).toBeInTheDocument();
    expect(await botao()).toBeEnabled();
  });

  it.each([
    ['depois_da_marca', 'Houve coleta depois da marca.'],
    ['antes_da_marca', 'A última coleta ainda não foi conferida.'],
  ] as const)('com coleta nova (%s) a faixa não fica verde e dá para marcar de novo', async (coleta_nova, texto) => {
    const antiga = medida('emitida', { situacao: 'sem_prova', motivo: 'conferencia_antiga' });
    abrir([justos([antiga], { marca: { ...MARCA, coleta_nova } })]);
    const faixa = (await screen.findByText(texto)).closest('.alert');
    expect(faixa).toHaveClass('alert-warn');
    expect(faixa).toHaveTextContent('Conferido por Pessoa Teste');
    expect(screen.queryByText('Mudou depois de conferido.')).not.toBeInTheDocument();
    expect(screen.getByText(/Sem prova completa em 1 medida/)).toBeInTheDocument();
    expect(await botao()).toBeEnabled();
  });

  it('mostra o motivo das Metas e o da conferência antes de marcar', async () => {
    abrir([justos([{ ...SEM_PROVA, motivo_conferencia: 'comissao_provisoria' }])]);
    const linha = await screen.findByRole('row', { name: /Comissão/ });
    expect(linha).toHaveTextContent('As Metas não têm a coleta deste mês.');
    expect(linha).toHaveTextContent('O portal ainda mostra a comissão como provisória.');
  });

  it('com mais de um comercial no Bradesco diz o que conferir, sem valor, e deixa marcar', async () => {
    const producao = medida('producao', {
      periodo: 'mes', produto: 'auto', portal: null, metas: null, situacao: 'sem_prova',
      motivo: 'mais_de_um_comercial', motivo_conferencia: 'resumo_nao_cobre',
    });
    abrir([{ ...justos([producao]), seguradora: 'bradesco' }]);
    const linha = await screen.findByRole('row', { name: /Produção do mês, Auto/ });
    expect(linha).toHaveTextContent('em nome de outro comercial');
    expect(linha).toHaveTextContent('Confira no relatório das Metas se o mesmo valor não foi contado duas vezes.');
    expect(linha).toHaveTextContent('O arquivo não traz o total desta medida.');
    expect(linha).not.toHaveTextContent(/Metas: R\$/);
    expect(await botao()).toBeEnabled();
  });

  it('com mais de um comercial e as Metas diferentes mostra os dois motivos, sem valor, e trava', async () => {
    const producao = medida('producao', {
      periodo: 'mes', produto: 'auto', portal: null, metas: null, situacao: 'diverge',
      motivo: 'metas_diferente_e_mais_de_um_comercial', motivo_conferencia: 'resumo_nao_cobre',
    });
    abrir([{ ...justos([producao]), seguradora: 'bradesco' }]);
    const linha = await screen.findByRole('row', { name: /Produção do mês, Auto/ });
    expect(linha).toHaveTextContent('Diverge');
    expect(linha).toHaveTextContent('é diferente do valor do CRM.');
    expect(linha).toHaveTextContent('em nome de outro comercial');
    expect(linha).toHaveTextContent('O arquivo não traz o total desta medida.');
    expect(linha).not.toHaveTextContent(/Metas: R\$/);
    expect(await botao()).toBeDisabled();
  });

  it('diferença que cabe no arredondamento segue divergindo, com o valor à vista', async () => {
    const producao = medida('producao', {
      periodo: 'ano', produto: 'total', portal: '2003.00', crm: '2003.00', metas: null, segundo_calculo: '2000.00',
      situacao: 'diverge', motivo: 'arredondamento_possivel',
    });
    abrir([{ ...justos([producao]), seguradora: 'bradesco' }]);
    const linha = await screen.findByRole('row', { name: /Produção do ano, total/ });
    expect(linha).toHaveTextContent('Diverge');
    expect(linha).toHaveTextContent('a diferença cabe no arredondamento, mas isso não prova a causa.');
    expect(linha).toHaveTextContent(/Arquivo: R\$\s3,00 a menos que o CRM/);
    expect(await botao()).toBeDisabled();
  });

  it('na recusa mostra o motivo e lê os números de novo', async () => {
    const detail = 'Os números mudaram. Confira de novo antes de marcar';
    const chamadas = abrir([justos([medida('emitida')])], { envio: { status: 409, corpo: { detail } } });
    fireEvent.click(await botao());
    expect(await screen.findByRole('alert')).toHaveTextContent(detail);
    await waitFor(() => expect(chamadas.filter((c) => !c.corpo)).toHaveLength(2));
  });

  it('quem não edita as Metas vê sem o botão', async () => {
    abrir([justos([medida('emitida')])], { pode: false });
    expect(await screen.findByText('Todas as medidas conferem.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Marcar conferido' })).not.toBeInTheDocument();
  });

  it('troca o mês, e perfil sem seguradora vê o aviso', async () => {
    const chamadas = abrir([]);
    expect(await screen.findByText('Nenhum fechamento para o seu perfil')).toBeInTheDocument();
    const seletor = screen.getByLabelText<HTMLSelectElement>('Mês');
    const outro = [...seletor.options].find((o) => o.value !== seletor.value)!.value;
    fireEvent.change(seletor, { target: { value: outro } });
    await waitFor(() => expect(chamadas.at(-1)?.url).toContain(`mes=${outro}`));
  });
});
