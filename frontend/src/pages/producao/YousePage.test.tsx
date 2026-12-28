import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from '../../App';
import type { components } from '../../api/schema';

type Producao = components['schemas']['ProducaoYouse'];
type Mes = components['schemas']['MesProducaoYouse'];

const mes = (competencia: string, valor: number, extra: Partial<Mes> = {}): Mes => ({
  id: `mes-${competencia}`, competencia, periodo_fim: competencia.replace(/01$/, '28'), fechado: true,
  coletado_em: '2026-12-21T20:09:04Z', origem: 'portal', cancelamento_liquido: null,
  avisos: [], vendas_novas: 100, premio_emitido: valor,
  premio_liquido: valor * 0.9, apolices_ativas: 7, vendas_realizadas: 3, cotacoes_realizadas: 20,
  renovacoes: 1, cancelamento_valor: 50, cancelamentos_qtd: 2, ...extra,
});
const ANO: Producao['anos'][number] = {
  ano: 2026, meses: 2, vendas_novas: 200, premio_emitido: 3000, premio_liquido: 2700, apolices_ativas: 7,
  vendas_realizadas: 6, cotacoes_realizadas: 40, renovacoes: 2, cancelamento_valor: 100, cancelamentos_qtd: 4,
};
const COM_DADOS: Producao = {
  coletado_em: '2026-12-21T20:09:04Z',
  meses: [
    mes('2026-11-01', 1000, { avisos: ['linhas_fora_do_card:vendas:1'] }),
    mes('2026-12-01', 2000, { fechado: false, periodo_fim: '2026-12-20' }),
  ],
  anos: [ANO],
  previas: [],
};
const VAZIA: Producao = { coletado_em: null, meses: [], anos: [], previas: [] };

function abrir(
  papel: string,
  inicial: Producao,
  envio: { status: number; corpo: unknown } = { status: 200, corpo: {} },
  coletas?: components['schemas']['ColetaYouse'][],
) {
  let atual = inicial;
  const chamadas: string[] = [];
  const json = (corpo: unknown, status = 200) =>
    new Response(JSON.stringify(corpo), { status, headers: { 'Content-Type': 'application/json' } });
  vi.stubGlobal('fetch', vi.fn(async (entrada: RequestInfo | URL, opcoes?: RequestInit) => {
    const url = String(entrada);
    chamadas.push(`${opcoes?.method ?? 'GET'} ${new URL(url).pathname}`);
    if (url.endsWith('/auth/me')) return json({ id: 'u', nome: 'Pessoa Teste', email: 'pessoa@exemplo.test', papel });
    if (url.endsWith('/producao/youse/coletas')) {
      if (opcoes?.method !== 'POST') return json(coletas ?? [{
        id: 'c1', coletado_em: '2026-12-21T20:09:04Z', importado_em: '2026-12-22T12:00:00Z', importado_por: 'Pessoa Teste',
        meses: [{ id: 'mes-2026-11-01', competencia: '2026-11-01', situacao: 'ativo', regras_falhas: [] }],
      }]);
      if (envio.status === 200) atual = COM_DADOS;
      return json(envio.corpo, envio.status);
    }
    if (url.endsWith('/producao/youse')) return json(atual);
    return json({});
  }));
  window.history.replaceState(null, '', '/producao/youse');
  render(<App />);
  return chamadas;
}

const enviar = async () => {
  const campo = await screen.findByLabelText(/Pacote da Youse/);
  fireEvent.change(campo, { target: { files: [new File(['x'], 'youse.zip')] } });
  fireEvent.click(screen.getByRole('button', { name: 'Importar pacote' }));
};

describe('Produção Youse', () => {
  afterEach(() => { vi.unstubAllGlobals(); });

  it('mostra o ano, os meses, o mês parcial e o aviso de contagem', async () => {
    abrir('gestor', COM_DADOS);
    const kpis = await screen.findByRole('region', { name: 'Indicadores de 2026' });
    expect(within(kpis).getAllByRole('article')).toHaveLength(9);
    expect(within(kpis).getByText(/3\.000/)).toBeInTheDocument();
    const tabela = screen.getByRole('table', { name: /Produção Youse por mês em 2026/ });
    expect(within(tabela).getByRole('row', { name: /dez\/26.*parcial até 20\/12\/2026/ })).toBeInTheDocument();
    expect(screen.getByText(/nov\/26: o portal contou 1 linha a menos que o relatório de vendas/)).toBeInTheDocument();
  });

  it('avisa sobre o mês que não conferiu', async () => {
    abrir('gestor', { ...COM_DADOS, previas: [{
      id: 'p', competencia: '2026-10-01', periodo_fim: '2026-10-31', coletado_em: '2026-12-21T20:09:04Z',
      regras_falhas: ['renovacoes_x_csv'],
    }] });
    expect(await screen.findByText(/out\/26 não conferiu/)).toHaveTextContent('renovacoes_x_csv');
    expect(await screen.findByText('Coletas guardadas')).toBeInTheDocument();
  });

  it.each(['comercial', 'administrativo'])('fecha a tela para %s sem consultar a API', async (papel) => {
    const chamadas = abrir(papel, COM_DADOS);
    expect(await screen.findByRole('heading', { name: 'Acesso restrito' })).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /Youse/ })).not.toBeInTheDocument();
    expect(chamadas.filter((c) => c.includes('youse'))).toEqual([]);
  });

  it('gestor chega na Youse pela escolha da seguradora', async () => {
    abrir('gestor', COM_DADOS);
    window.history.replaceState(null, '', '/producao');
    fireEvent.popState(window);
    fireEvent.click(await screen.findByRole('link', { name: 'Abrir Youse →' }));
    expect(await screen.findByRole('heading', { name: 'Produção Youse' })).toBeInTheDocument();
  });

  it('gestor importa o pacote e a tela se atualiza', async () => {
    const chamadas = abrir('gestor', VAZIA, { status: 200, corpo: {
      repetida: false, coletado_em: '2026-12-21T20:09:04Z',
      meses: [{ id: 'a', competencia: '2026-11-01', situacao: 'ativo', regras_falhas: [] },
        { id: 'b', competencia: '2026-10-01', situacao: 'previa', regras_falhas: ['x'] }],
    } });
    expect(await screen.findByText('Nenhum mês importado')).toBeInTheDocument();
    await enviar();
    expect(await screen.findByText(/1 mês publicado.*1 mês não conferiu/)).toBeInTheDocument();
    expect(await screen.findByRole('region', { name: 'Indicadores de 2026' })).toBeInTheDocument();
    expect(chamadas).toContain('POST /producao/youse/coletas');
    expect(await screen.findByRole('button', { name: 'Baixar vendas de nov/26' })).toBeInTheDocument();
  });

  it('mostra o motivo quando o pacote é recusado', async () => {
    abrir('gestor', VAZIA, { status: 422, corpo: { detail: 'Um relatório do pacote foi alterado' } });
    await enviar();
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('Um relatório do pacote foi alterado'));
  });

  it('mostra meses do arquivo com selo, sem botões, traço nos nulos e quadro sem IOF', async () => {
    const comArquivo: Producao = {
      coletado_em: '2026-12-21T20:09:04Z',
      meses: [
        mes('2026-06-01', 1000, {
          origem: 'arquivo',
          coletado_em: null,
          periodo_fim: '2026-06-30',
          apolices_ativas: null,
          cotacoes_realizadas: null,
          premio_liquido: 900,
          cancelamento_valor: 110,
          cancelamento_liquido: 100,
        }),
        mes('2026-07-01', 2000),
      ],
      anos: [{
        ...ANO,
        premio_emitido: 3000,
        premio_liquido: 2700,
        apolices_ativas: 7,
        cotacoes_realizadas: 20,
      }],
      previas: [],
    };
    abrir('gestor', comArquivo);

    const tabela = await screen.findByRole('table', { name: /Produção Youse por mês em 2026/ });
    const linhaArquivo = within(tabela).getByRole('row', { name: /jun\/26.*arquivo da Youse/ });
    expect(within(linhaArquivo).queryByRole('button')).not.toBeInTheDocument();
    expect(within(linhaArquivo).getAllByText('—').length).toBeGreaterThanOrEqual(2);

    const linhaPortal = within(tabela).getByRole('row', { name: /jul\/26/ });
    expect(within(linhaPortal).getByRole('button', { name: 'Baixar vendas de jul/26' })).toBeInTheDocument();

    const kpis = screen.getByRole('region', { name: 'Indicadores de 2026' });
    expect(within(kpis).getByText('Soma só dos meses com cotações')).toBeInTheDocument();

    const quadro = screen.getByRole('region', { name: /Meses do arquivo da Youse \(sem IOF\)/ });
    expect(within(quadro).getByText(/sem separação por corretora/i)).toBeInTheDocument();
    expect(within(quadro).getAllByText(/800,00/).length).toBeGreaterThanOrEqual(1);
  });

  it('mostra traço nos KPIs do ano quando só há meses do arquivo', async () => {
    const soArquivo: Producao = {
      coletado_em: null,
      meses: [
        mes('2026-01-01', 1000, {
          origem: 'arquivo',
          coletado_em: null,
          periodo_fim: '2026-01-31',
          apolices_ativas: null,
          cotacoes_realizadas: null,
          premio_liquido: 900,
          cancelamento_liquido: 100,
        }),
      ],
      anos: [{
        ...ANO,
        meses: 1,
        premio_emitido: 1000,
        premio_liquido: 900,
        apolices_ativas: null,
        cotacoes_realizadas: null,
      }],
      previas: [],
    };
    abrir('gestor', soArquivo);
    const kpis = await screen.findByRole('region', { name: 'Indicadores de 2026' });
    expect(within(kpis).getAllByText('—')).toHaveLength(2);
    expect(within(kpis).getAllByText('Não informado no arquivo')).toHaveLength(2);
  });

  it('trata mes_ja_veio_do_arquivo sozinho sem alerta e com outra regra como não conferiu', async () => {
    const previas: Producao['previas'] = [
      {
        id: 'p-so-arquivo',
        competencia: '2026-06-01',
        periodo_fim: '2026-06-30',
        coletado_em: '2026-12-21T20:09:04Z',
        regras_falhas: ['mes_ja_veio_do_arquivo'],
      },
      {
        id: 'p-com-outra',
        competencia: '2026-05-01',
        periodo_fim: '2026-05-31',
        coletado_em: '2026-12-21T20:09:04Z',
        regras_falhas: ['renovacoes_x_csv', 'mes_ja_veio_do_arquivo'],
      },
    ];
    const coletas: components['schemas']['ColetaYouse'][] = [
      {
        id: 'c1',
        coletado_em: '2026-12-21T20:09:04Z',
        importado_em: '2026-12-22T12:00:00Z',
        importado_por: 'Pessoa Teste',
        meses: [
          {
            id: 'm1',
            competencia: '2026-06-01',
            situacao: 'previa',
            regras_falhas: ['mes_ja_veio_do_arquivo'],
          },
          {
            id: 'm2',
            competencia: '2026-05-01',
            situacao: 'previa',
            regras_falhas: ['renovacoes_x_csv', 'mes_ja_veio_do_arquivo'],
          },
        ],
      },
    ];
    abrir('gestor', { ...COM_DADOS, previas }, {
      status: 200,
      corpo: {
        repetida: false,
        coletado_em: '2026-12-21T20:09:04Z',
        meses: [
          { id: 'a', competencia: '2026-11-01', situacao: 'ativo', regras_falhas: [] },
          { id: 'b', competencia: '2026-06-01', situacao: 'previa', regras_falhas: ['mes_ja_veio_do_arquivo'] },
        ],
      },
    }, coletas);

    const avisoSoArquivo = (await screen.findByText(/jun\/26 já veio do arquivo da Youse; a coleta do portal ficou só guardada/)).closest('.alert');
    expect(avisoSoArquivo).not.toHaveClass('alert-warn');
    expect(avisoSoArquivo).not.toHaveTextContent('não conferiu');
    expect(avisoSoArquivo).not.toHaveTextContent('não foi publicado');

    const avisoComOutra = screen.getByText(/mai\/26 não conferiu/).closest('.alert');
    expect(avisoComOutra).toHaveClass('alert-warn');
    expect(avisoComOutra).toHaveTextContent('Regras: renovacoes_x_csv.');
    expect(avisoComOutra).not.toHaveTextContent('mes_ja_veio_do_arquivo');

    const badgeSoArquivo = screen.getByText(/jun\/26 · só guardada/);
    expect(badgeSoArquivo).toHaveClass('badge-neutral');
    expect(badgeSoArquivo).not.toHaveClass('badge-warn');

    const badgeComOutra = screen.getByText(/mai\/26 · não conferiu/);
    expect(badgeComOutra).toHaveClass('badge-warn');

    await enviar();
    const resumo = await screen.findByText(/Pacote importado:/);
    expect(resumo).toHaveTextContent(/1 mês já veio do arquivo da Youse e ficou só guardado/);
    expect(resumo).not.toHaveTextContent(/não conferi/);
  });
});
