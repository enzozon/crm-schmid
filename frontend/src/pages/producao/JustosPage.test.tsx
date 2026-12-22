import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from '../../App';
import type { components } from '../../api/schema';
import { JustosResumo } from './JustosPage';

type Posicao = components['schemas']['PosicaoJustos'];
type Consulta = components['schemas']['ConsultaJustos'];
type Manual = components['schemas']['LancamentoManualJustos'];
type Coleta = components['schemas']['ColetaJustos'];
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

describe('Justos renda', () => {
  it('separa prêmio integral de movimentos e identifica conferência', () => {
    render(<JustosResumo posicao={posicao} comissaoVisivel />);
    expect(screen.getByText(/Em conferência/)).toBeInTheDocument();
    expect(screen.getAllByText(/100,00/).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/10,00/).length).toBeGreaterThan(0);
  });
  it('publicada em parte separa os meses publicados dos que faltam', () => {
    render(<JustosResumo posicao={{ ...posicao, competencias_publicadas: ['2026-01-01'], competencias_pendentes: ['2026-02-01'] }} comissaoVisivel />);
    expect(screen.getByRole('heading', { name: /Publicada em parte/ })).toBeInTheDocument();
    expect(screen.getByRole('status')).toHaveTextContent(/publicados nas Metas: 2026-01\. Faltam: 2026-02\. Só os valores dos meses que faltam/);
  });
  it('mantém comissão desconhecida e provisória visíveis', () => {
    render(<JustosResumo posicao={posicao} comissaoVisivel />);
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
  const DESLIGADA: Coleta = { titular_id: null, ligada: false, ultima_coleta_em: null, ultima_tentativa_em: null, falha: null, pendencias: null,
    publicar_automatico: false, suspensa_por: null, meses_pulados: [], corretoras_falha: null };

  function abrir(editor: boolean, { conflito = false, releituraFalha = false, inativo = false,
    manuais = [] as Manual[], puladas = [] as Puladas, exclusao = 204, manuaisFalham = false,
    coleta = DESLIGADA, coletaFalha = false, vigente = homologada, oficial = [{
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
    window.history.replaceState(null, '', '/producao/justos');
    render(<App />);
    return fetchMock;
  }

  it('mostra a oficial e a em conferência, sem comissão para o titular', async () => {
    abrir(false);
    const oficial = await screen.findByRole('region', { name: 'Posição oficial Justos' });
    expect(within(oficial).getAllByText(/777,00/).length).toBeGreaterThan(0);
    expect(within(oficial).getByText('Fechada')).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: /Em conferência/ })).toBeInTheDocument();
    expect(screen.queryByText(/comissão do painel/i)).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /publicar/i })).not.toBeInTheDocument();
  });

  it('editor publica, vê os meses que ficaram de fora e despublica', async () => {
    abrir(true);
    await escolher();
    expect((await screen.findAllByText(/Comissão do painel/)).length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole('button', { name: 'Publicar nas Metas' }));
    expect(await screen.findByText('Publicada nas Metas: 2026-02. Meses fechados que esta posição não altera: 2026-01.')).toBeInTheDocument();
    // janeiro é oficial por outra versão: a tela não diz que ele ficou fora
    expect(screen.getByText(/^Meses fechados que esta posição não altera: 2026-01/)).toBeInTheDocument();
    expect(screen.queryByText(/fora da publicação/)).not.toBeInTheDocument();
    expect(await screen.findByText(/2026-02 está publicado só até 2026-02-01.*fecha com esse corte/)).toBeInTheDocument();
    const confirmar = vi.fn(() => true);
    vi.stubGlobal('confirm', confirmar);
    fireEvent.click(screen.getByRole('button', { name: 'Despublicar 2026-02' }));
    expect(confirmar).toHaveBeenCalledWith(expect.stringMatching(/de 2026-02\?.*não volta depois do dia 1/));
    expect(await screen.findByText(/Posição despublicada: 2026-02/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Publicar nas Metas' })).toBeEnabled();
  });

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
    expect(await screen.findByText(/^Publicada nas Metas: 2026-02\. Ficaram de fora: 2026-03 \(tem lançamento manual\), 2026-04 \(publicado para outro titular; despublique antes\)\./)).toBeInTheDocument();
  });

  const MANUAL: Manual = { id: 'm1', tipo: 'venda', titular: 'Outra Pessoa', data: '2026-02-03', valor_centavos: 12345 };

  it('editor exclui lançamento manual só depois de confirmar mês e valor', async () => {
    const f = abrir(true, { manuais: [MANUAL, { ...MANUAL, id: 'm2', tipo: 'acumulado' }] });
    const exclusoes = () => f.mock.calls.filter(([, o]) => o?.method === 'DELETE').map(([u]) => String(u));
    const botao = await screen.findByRole('button', { name: /^Excluir venda de Outra Pessoa, 2026-02-03/ });
    const confirmar = vi.fn(() => false);
    vi.stubGlobal('confirm', confirmar);
    fireEvent.click(botao);
    expect(confirmar).toHaveBeenCalledWith(expect.stringMatching(/venda.*Outra Pessoa de 2026-02-03.*123,45.*O valor sai das Metas/));
    expect(exclusoes()).toEqual([]);
    confirmar.mockReturnValue(true);
    fireEvent.click(botao);
    expect(await screen.findByText(/^Lançamento excluído: venda/)).toBeInTheDocument();
    expect(exclusoes()).toEqual([expect.stringMatching(/\/justos\/renda\/manuais\/venda\/m1\?data=2026-02-03&valor_centavos=12345$/)]);
    await waitFor(() => expect(screen.queryByRole('button', { name: /^Excluir venda/ })).not.toBeInTheDocument());
    fireEvent.click(screen.getByRole('button', { name: /^Excluir acumulado/ }));
    expect(confirmar).toHaveBeenLastCalledWith(expect.stringMatching(/acumulado.*Outra Pessoa de 2026-02-03.*123,45.*volta ao corte anterior, se houver/));
    expect(await screen.findByText(/^Lançamento excluído: acumulado/)).toBeInTheDocument();
  });

  it('mostra o motivo quando a exclusão é recusada', async () => {
    abrir(true, { manuais: [MANUAL], exclusao: 409 });
    vi.stubGlobal('confirm', () => true);
    fireEvent.click(await screen.findByRole('button', { name: /^Excluir venda/ }));
    expect(await screen.findByText('Competência fechada')).toBeInTheDocument();
  });

  it('falha ao ler os manuais tem aviso próprio, que fica ao trocar de titular', async () => {
    abrir(true, { manuaisFalham: true });
    expect(await screen.findByRole('alert')).toHaveTextContent(/Não foi possível ler os lançamentos manuais/);
    await escolher();
    expect(await screen.findByRole('button', { name: 'Publicar nas Metas' })).toBeEnabled();
    expect(screen.getByRole('alert')).toHaveTextContent(/Não foi possível ler os lançamentos manuais/);
  });

  it('comercial não pede nem vê os lançamentos manuais', async () => {
    const f = abrir(false, { manuais: [MANUAL] });
    await screen.findByRole('region', { name: 'Posição oficial Justos' });
    expect(f.mock.calls.some(([u]) => String(u).endsWith('/manuais'))).toBe(false);
    expect(screen.queryByRole('button', { name: /^Excluir/ })).not.toBeInTheDocument();
  });

  it('falha ao reler não esconde que a publicação deu certo', async () => {
    abrir(true, { releituraFalha: true });
    await escolher();
    fireEvent.click(await screen.findByRole('button', { name: 'Publicar nas Metas' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/Não foi possível reler/);
    expect(screen.getByText(/^Publicada nas Metas: 2026-02/)).toBeInTheDocument();
  });

  it('liga a coleta com o titular escolhido e esconde o envio de arquivo', async () => {
    const f = abrir(true);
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
    expect(screen.getByRole('heading', { name: /Coleta automática · Ligada/ })).toBeInTheDocument();
  });

  it('mostra última coleta, pendências e motivo da falha', async () => {
    abrir(true, { coleta: { ...DESLIGADA,
      titular_id: 'owner', ligada: true, ultima_coleta_em: '2026-02-01T12:00:00Z', ultima_tentativa_em: '2026-02-02T12:00:00Z',
      falha: 'O portal da Justos está fora do ar ou respondeu com erro.',
      pendencias: { anuais_sem_parcela_1: 3, mensais_sem_cobranca: 0, mensais_com_duas_cobrancas: 0, dia_fora_do_extrato: 0, provisorios_antigos: 1 },
    } });
    const regiao = await screen.findByRole('region', { name: 'Coleta automática Justos' });
    expect(regiao).toHaveTextContent(/Última coleta: 01\/02\/2026/);
    expect(within(regiao).getByRole('alert')).toHaveTextContent(/02\/02\/2026.*fora do ar.*última posição foi mantida/);
    expect(within(regiao).getAllByRole('listitem').map((l) => l.textContent)).toEqual([
      expect.stringMatching(/sem a parcela 1.*: 3$/), expect.stringMatching(/ainda provisória no portal: 1$/),
    ]);
    expect(screen.queryByLabelText(/Arquivo agregado/)).not.toBeInTheDocument();
  });

  const LIGADA: Coleta = { ...DESLIGADA, titular_id: 'owner', ligada: true };

  it('diz que a atualização automática está ativa, com os meses pulados e o motivo', async () => {
    abrir(true, { coleta: { ...LIGADA, publicar_automatico: true, meses_pulados: [
      { competencia: '2026-03-01', motivo: 'lancamento_manual' }, { competencia: '2026-04-01', motivo: 'outro_titular' },
    ] } });
    const regiao = await screen.findByRole('region', { name: 'Coleta automática Justos' });
    expect(regiao).toHaveTextContent(/automática das Metas: ativa\./);
    expect(regiao).toHaveTextContent(/de fora na última publicação: 2026-03 \(tem lançamento manual\), 2026-04 \(publicado para outro titular/);
    expect(regiao).not.toHaveTextContent(/continua manual/);
  });

  it.each([
    [LIGADA, /suspensa, porque falta a sua primeira publicação/],
    [{ ...LIGADA, suspensa_por: 'despublicada' }, /suspensa, porque a posição foi despublicada/],
    [{ ...LIGADA, suspensa_por: 'titular_trocado' }, /suspensa, porque o titular da coleta mudou/],
    [{ ...LIGADA, suspensa_por: 'coleta_desligada' }, /suspensa, porque a coleta foi desligada/],
    [{ ...LIGADA, ligada: false, suspensa_por: 'coleta_desligada' }, /suspensa, porque a coleta está desligada/],
  ] satisfies [Coleta, RegExp][])('diz por que a atualização automática está suspensa (%#)', async (coleta, motivo) => {
    abrir(true, { coleta });
    expect(await screen.findByRole('region', { name: 'Coleta automática Justos' })).toHaveTextContent(motivo);
  });

  it.each([true, false])('com tudo publicado, só oferece reativar se há competência aberta (aberta=%s)', async (aberta) => {
    const publicada: Posicao = { ...publicadaEm(homologada), origem: 'portal', usuario_id: 'owner' };
    abrir(true, { coleta: LIGADA, vigente: publicada, oficial: [{ importacao_id: publicada.id,
      aberta, publicado_em: publicada.importado_em, corte: '2026-02-01', mes: { ...MES, month: '2026-02-01' } }] });
    await escolher();
    await screen.findByRole('region', { name: 'Posição oficial Justos' });
    expect(!!screen.queryByRole('button', { name: 'Publicar nas Metas' })).toBe(aberta);
  });

  it('despublicar avisa que suspende a atualização automática', async () => {
    abrir(true, { coleta: { ...LIGADA, publicar_automatico: true } });
    await escolher();
    fireEvent.click(await screen.findByRole('button', { name: 'Publicar nas Metas' }));
    const confirmar = vi.fn(() => false);
    vi.stubGlobal('confirm', confirmar);
    fireEvent.click(await screen.findByRole('button', { name: 'Despublicar 2026-02' }));
    expect(confirmar).toHaveBeenCalledWith(expect.stringMatching(/automática fica suspensa até você publicar de novo/));
  });

  it('sem conseguir ler a coleta, avisa e não oferece o envio', async () => {
    abrir(true, { coletaFalha: true });
    expect(await screen.findByRole('alert')).toHaveTextContent(/Não foi possível ler a coleta automática/);
    expect(screen.queryByLabelText(/Arquivo agregado/)).not.toBeInTheDocument();
  });

  it('comercial titular não pede nem vê a coleta', async () => {
    const f = abrir(false);
    await screen.findByRole('region', { name: 'Posição oficial Justos' });
    expect(f.mock.calls.some(([u]) => String(u).endsWith('/justos/coleta'))).toBe(false);
    expect(screen.queryByRole('region', { name: 'Coleta automática Justos' })).not.toBeInTheDocument();
  });

  it('explica arquivo grande e JSON inválido sem chamar a API', async () => {
    abrir(true);
    await escolher();
    const enviar = (arquivo: File) => {
      fireEvent.change(screen.getByLabelText(/Arquivo agregado/), { target: { files: [arquivo] } });
      fireEvent.click(screen.getByRole('button', { name: 'Importar posição' }));
    };
    await screen.findByRole('button', { name: 'Publicar nas Metas' });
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
});
