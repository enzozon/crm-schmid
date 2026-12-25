import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from '../../App';
import type { components } from '../../api/schema';
import { analisar, montarSerie } from '../../components/producao/justos/contas';
import { JustosVisaoGeral } from '../../components/producao/justos/JustosVisaoGeral';
import type { EChartProps } from '../../components/producao/EChart';

// O jsdom não desenha o gráfico: os rótulos do eixo viram atributo para o teste ler.
vi.mock('../../components/producao/EChart', () => ({
  EChart: ({ ariaLabel, option }: EChartProps) => {
    const eixo = option.xAxis as { data?: string[]; axisLabel?: { formatter?: (v: string) => string } } | undefined;
    return <div role="img" aria-label={ariaLabel} data-eixo={JSON.stringify(
      eixo?.data?.map((v) => eixo.axisLabel?.formatter?.(v) ?? v))} />;
  },
}));

type Posicao = components['schemas']['PosicaoJustos'];
type Consulta = components['schemas']['ConsultaJustos'];
type Manual = components['schemas']['LancamentoManualJustos'];
type Coleta = components['schemas']['ColetaJustos'];
type Cancelamentos = components['schemas']['CancelamentosJustos'];
type Puladas = components['schemas']['PublicacaoJustos']['competencias_puladas'];
const MES = { month: '2026-01-01', premium_cents: 10000, adjustment_cents: 0, documents: 1,
      movement_cents: 1000, movement_rows: 1, commission_csv_cents: null,
      commission_panel_cents: 50, commission_provisional: true };
const posicao = {
  id: 'fake', usuario_id: 'owner', origem: 'arquivo', importado_em: '2026-01-31T12:00:00Z', ativa: true,
  competencias_publicadas: [], competencias_pendentes: ['2026-01-01'], competencias_fora: [],
  pacote: {
    schema_version: 1, insurer: 'justos', unit: 'BRL_cent', concept: 'premio_liquido_por_emissao',
    generated_at: '2026-02-01T12:00:00Z', start: '2026-01-01', end: '2026-01-31', state: 'conferencia', coverage: 'nao_homologada',
    manifest_sha256: 'a'.repeat(64), financial_snapshot_sha256: 'b'.repeat(64),
    blockers: { documents: 1, unlinked_movements: 0, source_absences: 0, technical_errors: 0 },
    days: [{ date: '2026-01-02', premium_cents: 10000, documents: 1, adjustment_cents: 0 }],
    months: [MES],
  },
} satisfies Posicao;

function mostrar(vigente: Posicao) {
  const consulta: Consulta = { comissao_visivel: true, vigente, oficial: [] };
  const serie = montarSerie(consulta)!;
  render(<JustosVisaoGeral consulta={consulta} serie={serie} analise={analisar(serie)} coleta={null} />);
}

describe('Justos renda', () => {
  it('separa prêmio integral de movimentos e identifica conferência', () => {
    mostrar(posicao);
    expect(screen.getAllByText('Em conferência').length).toBeGreaterThan(0);
    expect(screen.getAllByText(/100,00/).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/10,00/).length).toBeGreaterThan(0);
  });
  it('publicada em parte separa os meses publicados dos que faltam', () => {
    mostrar({ ...posicao, competencias_publicadas: ['2026-01-01'], competencias_pendentes: ['2026-02-01'] });
    expect(screen.getByText('Publicada em parte')).toBeInTheDocument();
    expect(screen.getByRole('status')).toHaveTextContent(/^Nas Metas: jan\/2026\. Em conferência, ainda sem contar para a meta: fev\/2026/);
  });
  it('mantém comissão desconhecida e provisória visíveis', () => {
    mostrar(posicao);
    expect(screen.getAllByText(/provisória/i).length).toBeGreaterThan(0);
    expect(screen.getByText(/Detalhamento de comissão não informado/)).toBeInTheDocument();
  });
});

describe('página da Justos', () => {
  afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); });

  const publicadaEm = (p: Posicao): Posicao => ({
    ...p, competencias_publicadas: ['2026-02-01'], competencias_pendentes: [], competencias_fora: ['2026-01-01'],
  });
  const homologada: Posicao = {
    ...posicao, competencias_pendentes: ['2026-02-01'], competencias_fora: ['2026-01-01'],
    pacote: { ...posicao.pacote, state: 'homologado', coverage: 'homologada' },
  };

  const envios: string[] = [];
  const DESLIGADA: Coleta = { titular_id: null, ligada: false, ultima_coleta_em: null, ultima_tentativa_em: null, falha: null, pendencias: null, meses_com_defeito: [], meses_a_conferir: [],
    publicar_automatico: false, suspensa_por: null, meses_pulados: [], corretoras_falha: null, apolices_falha: null,
    fechamento_pendente: null };
  const SEM_CANCELAMENTOS: Cancelamentos = { ano: 2026, atualizado_em: null, meses: [],
    emitida_centavos: 0, cancelada_centavos: 0, liquida_centavos: 0, a_conferir: 0 };

  function abrir(editor: boolean, { conflito = false, releituraFalha = false, inativo = false,
    manuais = [] as Manual[], puladas = [] as Puladas, exclusao = 204, manuaisFalham = false,
    coleta = DESLIGADA, coletaFalha = false, cancelamentos = SEM_CANCELAMENTOS as Cancelamentos | null, aba = '', vigente = homologada, oficial = [{
      importacao_id: 'antiga', publicado_em: '2026-01-31T12:00:00Z', corte: '2026-01-31', aberta: false,
      mes: { ...MES, premium_cents: 77700 },
    }] as Consulta['oficial'] } = {}) {
    let leituras = 0;
    envios.length = 0;
    let consulta: Consulta = {
      comissao_visivel: editor, vigente,
      oficial,
    };
    const json = (body: unknown, status = 200) =>
      new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
    const fetchMock = vi.fn(async (entrada: RequestInfo | URL, opcoes?: RequestInit) => {
      const url = String(entrada);
      if (opcoes?.method === 'POST') envios.push(url);
      if (opcoes?.method === 'DELETE') {
        manuais = manuais.filter((m) => !url.includes(`/manuais/${m.tipo}/${m.id}?`));
        return exclusao === 204 ? new Response(null, { status: 204 }) : json({ detail: 'Competência fechada' }, exclusao);
      }
      if (url.endsWith('/justos/coleta')) {
        if (opcoes?.method === 'PUT') coleta = { ...coleta, ...JSON.parse(String(opcoes.body)) as Partial<Coleta> };
        return coletaFalha ? json({}, 500) : json(coleta);
      }
      if (url.includes('/justos/cancelamentos')) return cancelamentos ? json(cancelamentos) : json({}, 500);
      if (url.endsWith('/manuais')) return manuaisFalham ? json({}, 500) : json(manuais);
      if (url.endsWith('/auth/me')) return json({ id: 'owner', nome: 'Pessoa Teste', email: 'pessoa@exemplo.test', papel: 'gestor' });
      if (url.includes('/metas/configuracao')) return json({
        editor, codigo_comercial: 'C01', vigencias: [], aliases: [], datas: [], seguradoras: [],
        pessoas: [],
      });
      if (url.endsWith('/titulares')) return json([{ id: 'owner', nome: 'Pessoa Teste', codigo_comercial: 'C01', ativo: !inativo }]);
      if (url.endsWith('/despublicar')) { consulta = { ...consulta, vigente: homologada, oficial: [] }; return json(homologada); }
      if (url.endsWith('/publicar')) {
        if (conflito) return json({ detail: 'Competência Justos com lançamento manual' }, 409);
        const p = publicadaEm(homologada);
        consulta = { ...consulta, vigente: p, oficial: [...consulta.oficial,
          { importacao_id: p.id, publicado_em: '2026-02-01T12:00:00Z', corte: '2026-02-01', aberta: true,
            mes: { ...MES, month: '2026-02-01' } }] };
        return json({ ...p, competencias_puladas: puladas });
      }
      if (url.includes('/justos/renda')) return ++leituras > 1 && releituraFalha ? json({}, 500) : json(consulta);
      return json({});
    });
    vi.stubGlobal('fetch', fetchMock);
    window.history.replaceState(null, '', `/producao/justos${aba}`);
    render(<App />);
    return fetchMock;
  }

  it('mostra a oficial e a em conferência, sem comissão para o titular', async () => {
    abrir(false);
    const oficial = await screen.findByRole('region', { name: 'Meses da Justos' });
    // o publicado (777,00) e o lido (100,00) ficam na mesma linha, cada um na sua coluna
    const janeiro = within(oficial).getByRole('row', { name: /^jan\/2026 Fechada/ });
    expect(within(janeiro).getAllByRole('cell').slice(1, 3).map((c) => c.textContent)).toEqual([
      expect.stringMatching(/777,00/), expect.stringMatching(/100,00/),
    ]);
    expect(screen.getByText('Em conferência')).toBeInTheDocument();
    expect(screen.queryByText(/comissão/i)).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /publicar/i })).not.toBeInTheDocument();
  });

  it('editor publica, vê os meses que ficaram de fora e despublica', async () => {
    abrir(true);
    await escolher();
    expect((await screen.findAllByText(/Comissão/)).length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole('button', { name: 'Publicar nas Metas' }));
    expect(await screen.findByText('Publicada nas Metas: fev/2026. Meses fechados que esta posição não altera: jan/2026.')).toBeInTheDocument();
    // janeiro é oficial por outra versão: a tela não diz que ele ficou fora
    expect(screen.getByText(/Meses fechados que esta leitura não altera: jan\/2026/)).toBeInTheDocument();
    expect(screen.queryByText(/Fora das Metas/)).not.toBeInTheDocument();
    expect(await screen.findByText(/fev\/2026 está nas Metas só até 01\/02\/2026.*primeira coleta conferida a partir do primeiro dia útil/)).toBeInTheDocument();
    const confirmar = vi.fn(() => true);
    vi.stubGlobal('confirm', confirmar);
    ir('Configurar');
    fireEvent.click(await screen.findByRole('button', { name: 'Despublicar fev/2026' }));
    expect(confirmar).toHaveBeenCalledWith(expect.stringMatching(/de fev\/2026\?.*não volta depois de fechar/));
    expect(await screen.findByText(/Posição despublicada: fev\/2026/)).toBeInTheDocument();
    ir('Visão geral');
    expect(screen.getByRole('button', { name: 'Publicar nas Metas' })).toBeEnabled();
  });

  const ir = (aba: string) => fireEvent.click(
    within(screen.getByRole('navigation', { name: 'Navegação da Justos' })).getByRole('link', { name: aba }));

  async function escolher() {
    await within(await screen.findByLabelText('Titular das Metas')).findByRole('option', { name: /Pessoa Teste/ });
    fireEvent.change(screen.getByLabelText('Titular das Metas'), { target: { value: 'owner' } });
  }
  const leituras = (f: ReturnType<typeof abrir>) =>
    f.mock.calls.filter(([u]) => String(u).includes('/justos/renda?')).length;

  it('mostra o motivo da recusa e relê a posição', async () => {
    const f = abrir(true, { conflito: true });
    await escolher();
    fireEvent.click(await screen.findByRole('button', { name: 'Publicar nas Metas' }));
    expect(await screen.findByText('Competência Justos com lançamento manual')).toBeInTheDocument();
    await waitFor(() => expect(leituras(f)).toBe(2));
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('diz quais meses a publicação pulou e por quê', async () => {
    abrir(true, { puladas: [
      { competencia: '2026-03-01', motivo: 'lancamento_manual' }, { competencia: '2026-04-01', motivo: 'outro_titular' },
    ] });
    await escolher();
    fireEvent.click(await screen.findByRole('button', { name: 'Publicar nas Metas' }));
    expect(await screen.findByText(/^Publicada nas Metas: fev\/2026\. Ficaram de fora: mar\/2026 \(tem lançamento manual\), abr\/2026 \(publicado para outro titular; despublique antes\)\./)).toBeInTheDocument();
  });

  const MANUAL: Manual = { id: 'm1', tipo: 'venda', titular: 'Outra Pessoa', data: '2026-02-03', valor_centavos: 12345 };

  it('editor exclui lançamento manual só depois de confirmar mês e valor', async () => {
    const f = abrir(true, { aba: '/configurar', manuais: [MANUAL, { ...MANUAL, id: 'm2', tipo: 'acumulado' }] });
    const exclusoes = () => f.mock.calls.filter(([, o]) => o?.method === 'DELETE').map(([u]) => String(u));
    const botao = await screen.findByRole('button', { name: /^Excluir venda de Outra Pessoa, 03\/02\/2026/ });
    const confirmar = vi.fn(() => false);
    vi.stubGlobal('confirm', confirmar);
    fireEvent.click(botao);
    expect(confirmar).toHaveBeenCalledWith(expect.stringMatching(/venda.*Outra Pessoa de 03\/02\/2026.*123,45.*O valor sai das Metas/));
    expect(exclusoes()).toEqual([]);
    confirmar.mockReturnValue(true);
    fireEvent.click(botao);
    expect(await screen.findByText(/^Lançamento excluído: venda/)).toBeInTheDocument();
    expect(exclusoes()).toEqual([expect.stringMatching(/\/justos\/renda\/manuais\/venda\/m1\?data=2026-02-03&valor_centavos=12345$/)]);
    await waitFor(() => expect(screen.queryByRole('button', { name: /^Excluir venda/ })).not.toBeInTheDocument());
    fireEvent.click(screen.getByRole('button', { name: /^Excluir acumulado/ }));
    expect(confirmar).toHaveBeenLastCalledWith(expect.stringMatching(/acumulado.*Outra Pessoa de 03\/02\/2026.*123,45.*volta ao corte anterior, se houver/));
    expect(await screen.findByText(/^Lançamento excluído: acumulado/)).toBeInTheDocument();
  });

  it('mostra o motivo quando a exclusão é recusada', async () => {
    abrir(true, { aba: '/configurar', manuais: [MANUAL], exclusao: 409 });
    vi.stubGlobal('confirm', () => true);
    fireEvent.click(await screen.findByRole('button', { name: /^Excluir venda/ }));
    expect(await screen.findByText('Competência fechada')).toBeInTheDocument();
  });

  it('falha ao ler os manuais tem aviso próprio, que fica ao trocar de titular', async () => {
    abrir(true, { aba: '/configurar', manuaisFalham: true });
    expect(await screen.findByRole('alert')).toHaveTextContent(/Não foi possível ler os lançamentos manuais/);
    await escolher();
    ir('Visão geral');
    expect(await screen.findByRole('button', { name: 'Publicar nas Metas' })).toBeEnabled();
    ir('Configurar');
    expect(screen.getByRole('alert')).toHaveTextContent(/Não foi possível ler os lançamentos manuais/);
  });

  it('comercial não pede nem vê os lançamentos manuais', async () => {
    const f = abrir(false, { manuais: [MANUAL] });
    await screen.findByRole('region', { name: 'Meses da Justos' });
    expect(f.mock.calls.some(([u]) => String(u).endsWith('/manuais'))).toBe(false);
    expect(screen.queryByRole('button', { name: /^Excluir/ })).not.toBeInTheDocument();
  });

  it('falha ao reler não esconde que a publicação deu certo', async () => {
    abrir(true, { releituraFalha: true });
    await escolher();
    fireEvent.click(await screen.findByRole('button', { name: 'Publicar nas Metas' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/Não foi possível reler/);
    expect(screen.getByText(/^Publicada nas Metas: fev\/2026/)).toBeInTheDocument();
  });

  it('liga a coleta com o titular escolhido e esconde o envio de arquivo', async () => {
    const f = abrir(true, { aba: '/configurar' });
    const regiao = await screen.findByRole('region', { name: 'Coleta automática Justos' });
    expect(screen.getByLabelText(/Arquivo agregado/)).toBeInTheDocument();
    expect(within(regiao).getByRole('button', { name: 'Salvar coleta' })).toBeDisabled();
    await within(regiao).findByRole('option', { name: /Pessoa Teste/ });
    fireEvent.change(within(regiao).getByLabelText('Titular da coleta'), { target: { value: 'owner' } });
    fireEvent.click(within(regiao).getByLabelText('Coletar automaticamente'));
    fireEvent.click(within(regiao).getByRole('button', { name: 'Salvar coleta' }));
    expect(await screen.findByText(/^Coleta automática ligada\./)).toBeInTheDocument();
    const put = f.mock.calls.find(([, o]) => o?.method === 'PUT');
    expect(JSON.parse(String(put?.[1]?.body))).toEqual({ titular_id: 'owner', ligada: true });
    await waitFor(() => expect(screen.queryByLabelText(/Arquivo agregado/)).not.toBeInTheDocument());
    expect(within(screen.getByRole('region', { name: 'Coleta automática Justos' })).getByText('Ligada')).toBeInTheDocument();
  });

  it('mostra última coleta, pendências e motivo da falha', async () => {
    abrir(true, { aba: '/configurar', coleta: { ...DESLIGADA,
      titular_id: 'owner', ligada: true, ultima_coleta_em: '2026-02-01T12:00:00Z', ultima_tentativa_em: '2026-02-02T12:00:00Z',
      falha: 'O portal da Justos está fora do ar ou respondeu com erro.',
      pendencias: { anuais_sem_parcela_1: 3, mensais_sem_cobranca: 0, mensais_com_duas_cobrancas: 0, dia_fora_do_extrato: 0, provisorios_antigos: 1, anuais_com_estorno: 0, estornos_sem_cobranca: 0, meses_com_defeito: 1, mensais_a_conferir: 3 },
      meses_com_defeito: [{ competencia: '2026-03-01', motivo: 'O portal entregou uma linha repetida em 2026-03.' }],
      meses_a_conferir: [{ competencia: '2026-05-01', quantidade: 1 }, { competencia: '2026-06-01', quantidade: 2 }],
    } });
    const regiao = await screen.findByRole('region', { name: 'Coleta automática Justos' });
    expect(regiao).toHaveTextContent(/Última coleta: 01\/02\/2026/);
    expect(within(regiao).getByRole('alert')).toHaveTextContent(/02\/02\/2026.*fora do ar.*última posição foi mantida/);
    expect(within(regiao).getAllByRole('listitem').map((l) => l.textContent)).toEqual([
      expect.stringMatching(/sem a parcela 1.*: 3$/), expect.stringMatching(/ainda provisória no portal: 1$/),
      expect.stringMatching(/mantidos com os números que já tinham: 1$/),
      expect.stringMatching(/em conferência.*: 3$/),
      '03/2026: O portal entregou uma linha repetida em 2026-03.',
      '05/2026: tem 1 venda mensal em conferência, fora das Metas.',
      '06/2026: tem 2 vendas mensais em conferência, fora das Metas.',
    ]);
    expect(screen.queryByLabelText(/Arquivo agregado/)).not.toBeInTheDocument();
  });

  const LIGADA: Coleta = { ...DESLIGADA, titular_id: 'owner', ligada: true };

  it('diz que a atualização automática está ativa, com os meses pulados e o motivo', async () => {
    abrir(true, { aba: '/configurar', coleta: { ...LIGADA, publicar_automatico: true, meses_pulados: [
      { competencia: '2026-03-01', motivo: 'lancamento_manual' }, { competencia: '2026-04-01', motivo: 'outro_titular' },
    ] } });
    const regiao = await screen.findByRole('region', { name: 'Coleta automática Justos' });
    expect(regiao).toHaveTextContent(/automática das Metas: ativa\./);
    expect(regiao).toHaveTextContent(/de fora na última publicação: mar\/2026 \(tem lançamento manual\), abr\/2026 \(publicado para outro titular/);
    expect(regiao).not.toHaveTextContent(/continua manual/);
  });

  it.each([
    [LIGADA, /suspensa, porque falta a sua primeira publicação/],
    [{ ...LIGADA, suspensa_por: 'despublicada' }, /suspensa, porque a posição foi despublicada/],
    [{ ...LIGADA, suspensa_por: 'titular_trocado' }, /suspensa, porque o titular da coleta mudou/],
    [{ ...LIGADA, suspensa_por: 'coleta_desligada' }, /suspensa, porque a coleta foi desligada/],
    [{ ...LIGADA, ligada: false, suspensa_por: 'coleta_desligada' }, /suspensa, porque a coleta está desligada/],
  ] satisfies [Coleta, RegExp][])('diz por que a atualização automática está suspensa (%#)', async (coleta, motivo) => {
    abrir(true, { aba: '/configurar', coleta });
    expect(await screen.findByRole('region', { name: 'Coleta automática Justos' })).toHaveTextContent(motivo);
  });

  it.each([true, false])('com tudo publicado, só oferece reativar se há competência aberta (aberta=%s)', async (aberta) => {
    const publicada: Posicao = { ...publicadaEm(homologada), origem: 'portal', usuario_id: 'owner' };
    abrir(true, { coleta: LIGADA, vigente: publicada, oficial: [{ importacao_id: publicada.id,
      aberta, publicado_em: publicada.importado_em, corte: '2026-02-01', mes: { ...MES, month: '2026-02-01' } }] });
    await escolher();
    await screen.findByRole('region', { name: 'Meses da Justos' });
    expect(!!screen.queryByRole('button', { name: 'Publicar nas Metas' })).toBe(aberta);
  });

  it('despublicar avisa que suspende a atualização automática', async () => {
    abrir(true, { coleta: { ...LIGADA, publicar_automatico: true } });
    await escolher();
    fireEvent.click(await screen.findByRole('button', { name: 'Publicar nas Metas' }));
    const confirmar = vi.fn(() => false);
    vi.stubGlobal('confirm', confirmar);
    await screen.findByText(/^Publicada nas Metas: fev/);
    ir('Configurar');
    fireEvent.click(await screen.findByRole('button', { name: 'Despublicar fev/2026' }));
    expect(confirmar).toHaveBeenCalledWith(expect.stringMatching(/automática fica suspensa até você publicar de novo/));
  });

  it('sem conseguir ler a coleta, avisa e não oferece o envio', async () => {
    abrir(true, { aba: '/configurar', coletaFalha: true });
    expect(await screen.findByRole('alert')).toHaveTextContent(/Não foi possível ler a coleta automática/);
    expect(screen.queryByLabelText(/Arquivo agregado/)).not.toBeInTheDocument();
  });

  it('comercial titular não pede nem vê a coleta', async () => {
    const f = abrir(false);
    await screen.findByRole('region', { name: 'Meses da Justos' });
    expect(f.mock.calls.some(([u]) => String(u).endsWith('/justos/coleta'))).toBe(false);
    expect(screen.queryByRole('region', { name: 'Coleta automática Justos' })).not.toBeInTheDocument();
  });

  it('explica arquivo grande e JSON inválido sem chamar a API', async () => {
    abrir(true, { aba: '/configurar' });
    await escolher();
    const enviar = (arquivo: File) => {
      fireEvent.change(screen.getByLabelText(/Arquivo agregado/), { target: { files: [arquivo] } });
      fireEvent.click(screen.getByRole('button', { name: 'Importar posição' }));
    };
    await screen.findByLabelText(/Arquivo agregado/);
    enviar(new File(['x'.repeat(2 * 1024 * 1024 + 1)], 'grande.json'));
    expect(await screen.findByText(/passa do limite de 2 MiB/)).toBeInTheDocument();
    enviar(new File(['{'], 'ruim.json'));
    expect(await screen.findByText(/não é um JSON válido/)).toBeInTheDocument();
    expect(envios).toEqual([]);
  });

  it('titular inativo aparece marcado e não recebe importação nem publicação', async () => {
    abrir(true, { inativo: true });
    await escolher();
    expect(screen.getByRole('option', { name: /\(inativo\)/ })).toBeInTheDocument();
    expect(await screen.findByRole('button', { name: 'Publicar nas Metas' })).toBeDisabled();
  });

  const LONGO: Posicao = { ...homologada, origem: 'portal', competencias_pendentes: [], competencias_publicadas: ['2026-02-01'],
    pacote: { ...homologada.pacote, end: '2026-02-20',
      days: [{ date: '2026-01-10', premium_cents: 10000, documents: 1, adjustment_cents: 0 }, { date: '2026-02-10', premium_cents: 15000, documents: 2, adjustment_cents: -3000 }],
      months: [{ ...MES, premium_cents: 10000 }, { ...MES, month: '2026-02-01', premium_cents: 15000, documents: 2, adjustment_cents: -3000 }] } };

  it('abre no titular da coleta, sem o editor escolher', async () => {
    const f = abrir(true, { coleta: LIGADA });
    await screen.findByRole('region', { name: 'Meses da Justos' });
    expect(screen.getByLabelText('Titular das Metas')).toHaveValue('owner');
    expect(leituras(f)).toBe(1);
  });

  it('troca de aba pelo endereço, volta com o navegador e não lê de novo', async () => {
    const f = abrir(true, { coleta: LIGADA, vigente: LONGO });
    await screen.findByRole('region', { name: 'Meses da Justos' });
    expect(screen.getAllByRole('heading', { level: 1 })).toHaveLength(1);
    expect(screen.getByText(/Até o dia 20, fev\/2026 está 20% acima de jan\/2026/)).toBeInTheDocument();
    ir('Análise');
    expect(window.location.pathname).toBe('/producao/justos/analise');
    expect(await screen.findByRole('region', { name: 'Ritmo do mês' })).toHaveTextContent(/Projeção de fev\/2026/);
    expect(screen.getByRole('row', { name: /^Comissão/ })).toBeInTheDocument();
    window.history.back();
    expect(await screen.findByRole('region', { name: 'Meses da Justos' })).toBeInTheDocument();
    expect(leituras(f)).toBe(1);
  });

  it('comercial vê a análise sem comissão e não abre Configurar', async () => {
    abrir(false, { aba: '/analise', vigente: LONGO });
    await screen.findByRole('region', { name: 'Ritmo do mês' });
    expect(screen.queryByText(/comissão/i)).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Configurar' })).not.toBeInTheDocument();
    window.history.pushState(null, '', '/producao/justos/configurar');
    fireEvent.popState(window);
    expect(await screen.findByText('Acesso restrito')).toBeInTheDocument();
    expect(screen.queryByRole('region', { name: 'Coleta automática Justos' })).not.toBeInTheDocument();
  });

  it('com poucos dias úteis diz que é cedo para projetar', async () => {
    abrir(false, { aba: '/analise', vigente: { ...LONGO, pacote: { ...LONGO.pacote, end: '2026-02-03' } } });
    expect(await screen.findByText(/^Cedo para projetar/)).toBeInTheDocument();
  });

  it('omite ajustes quando todos são zero e diz que não há descontos', async () => {
    abrir(false, { coleta: LIGADA });
    await screen.findByRole('region', { name: 'Meses da Justos' });
    expect(screen.getByText('Prêmio emitido, sem descontos no período')).toBeInTheDocument();
    expect(screen.queryByRole('columnheader', { name: 'Ajustes' })).not.toBeInTheDocument();
    ir('Análise');
    await screen.findByRole('region', { name: 'Ritmo do mês' });
    expect(screen.queryByRole('row', { name: /^Ajustes e cancelamentos/ })).not.toBeInTheDocument();
  });

  const DO_PORTAL: Posicao = { ...homologada, origem: 'portal' };

  it('desenha a evolução com líquida negativa, mês incompleto e sem cancelamento', async () => {
    abrir(false, { vigente: DO_PORTAL, cancelamentos: { ano: 2026, atualizado_em: '2026-02-01T12:00:00Z',
      meses: [{ competencia: '2026-01-01', emitida_centavos: 0, cancelada_centavos: 7000, liquida_centavos: -7000, a_conferir: 0 },
        { competencia: '2026-02-01', emitida_centavos: 5000, cancelada_centavos: 0, liquida_centavos: 5000, a_conferir: 0 }],
      emitida_centavos: 5000, cancelada_centavos: 7000, liquida_centavos: -2000, a_conferir: 0 } });
    const bloco = await screen.findByRole('region', { name: 'Emitida, cancelada e líquida' });
    expect(within(bloco).getByRole('img', { name: /jan\/2026: emitida .*0,00, cancelada .*70,00, líquida -.*70,00/ })).toBeInTheDocument();
  });

  it('marca no eixo o mês escolhido como incompleto, sem chamar de aberto', async () => {
    abrir(false, { vigente: { ...LONGO, origem: 'portal' }, cancelamentos: { ano: 2026, atualizado_em: '2026-02-20T12:00:00Z',
      meses: [{ competencia: '2026-01-01', emitida_centavos: 5000, cancelada_centavos: 0, liquida_centavos: 5000, a_conferir: 0 },
        { competencia: '2026-02-01', emitida_centavos: 5000, cancelada_centavos: 0, liquida_centavos: 5000, a_conferir: 0 }],
      emitida_centavos: 10000, cancelada_centavos: 0, liquida_centavos: 10000, a_conferir: 0 } });
    const bloco = await screen.findByRole('region', { name: 'Emitida, cancelada e líquida' });
    expect(within(bloco).getByRole('img')).toHaveAttribute('data-eixo', JSON.stringify(['jan\n2026', 'fev\nincompleto']));
  });

  it('mostra emitida, cancelada e líquida do mês e do ano, com o que falta conferir', async () => {
    abrir(false, { vigente: DO_PORTAL, cancelamentos: { ano: 2026, atualizado_em: '2026-02-01T12:00:00Z',
      meses: [{ competencia: '2026-01-01', emitida_centavos: 100000, cancelada_centavos: 70000, liquida_centavos: 30000, a_conferir: 2 }],
      emitida_centavos: 250000, cancelada_centavos: 80000, liquida_centavos: 170000, a_conferir: 2 } });
    const bloco = await screen.findByRole('region', { name: 'Emitida, cancelada e líquida' });
    const celulas = (nome: RegExp) => within(within(bloco).getByRole('row', { name: nome }))
      .getAllByRole('cell').map((c) => c.textContent);
    expect(celulas(/^jan\/2026/)).toEqual([
      expect.stringMatching(/1\.000,00/), expect.stringMatching(/700,00/), expect.stringMatching(/300,00/)]);
    expect(celulas(/^Ano de 2026/)).toEqual([
      expect.stringMatching(/2\.500,00/), expect.stringMatching(/800,00/), expect.stringMatching(/1\.700,00/)]);
    expect(bloco).toHaveTextContent(/A conferir no ano, sem desconto estimado: 2 apólices/);
  });

  it('sem conferência ou com falha na leitura, diz isso em vez de mostrar zero', async () => {
    abrir(false, { vigente: DO_PORTAL });
    expect(await screen.findByText(/^Cancelamentos ainda não conferidos/)).toBeInTheDocument();
    cleanup();
    abrir(false, { vigente: DO_PORTAL, cancelamentos: null });
    expect(await screen.findByText(/^Não foi possível ler os cancelamentos/)).toBeInTheDocument();
    expect(screen.queryByRole('region', { name: 'Emitida, cancelada e líquida' })).not.toBeInTheDocument();
  });

  it('posição de arquivo não pede cancelamentos', async () => {
    const f = abrir(false);
    await screen.findByRole('region', { name: 'Meses da Justos' });
    expect(f.mock.calls.some(([u]) => String(u).includes('/justos/cancelamentos'))).toBe(false);
  });

  it('avisa o editor quando a coleta não conferiu os cancelamentos', async () => {
    abrir(true, { vigente: DO_PORTAL, coleta: { ...LIGADA, apolices_falha: 'Falta no servidor o segredo.' } });
    await escolher();
    expect(await screen.findByText('Falta no servidor o segredo.')).toBeInTheDocument();
  });

  it('mostra o mês que segue aberto e o motivo', async () => {
    abrir(true, { vigente: DO_PORTAL, coleta: { ...LIGADA,
      fechamento_pendente: { competencias: ['2026-01-01'], motivo: 'O portal está fora do ar.' } } });
    await escolher();
    expect(await screen.findByText('Em aberto até uma coleta conferida: jan/2026. O portal está fora do ar.')).toBeInTheDocument();
  });

  it('mantém coluna e linha de ajustes quando há lançamento diferente de zero', async () => {
    abrir(false, { coleta: LIGADA, vigente: LONGO });
    await screen.findByRole('region', { name: 'Meses da Justos' });
    expect(screen.getByText('Prêmio emitido, já com os ajustes')).toBeInTheDocument();
    expect(screen.getByRole('columnheader', { name: 'Ajustes' })).toBeInTheDocument();
    ir('Análise');
    await screen.findByRole('region', { name: 'Ritmo do mês' });
    expect(screen.getByRole('row', { name: /^Ajustes e cancelamentos/ })).toBeInTheDocument();
  });

  it('mantém coluna de ações fixa (col-acoes) e nome acessível do botão Excluir nos manuais', async () => {
    abrir(true, { aba: '/configurar', manuais: [MANUAL] });
    const regiao = await screen.findByRole('region', { name: 'Tabela de lançamentos manuais' });
    const thAcao = within(regiao).getByRole('columnheader', { name: 'Ação' });
    expect(thAcao).toHaveClass('col-acoes');
    const botao = within(regiao).getByRole('button', {
      name: /^Excluir venda de Outra Pessoa, 03\/02\/2026, R\$\s123,45$/,
    });
    expect(botao.closest('td')).toHaveClass('col-acoes');
  });
});
