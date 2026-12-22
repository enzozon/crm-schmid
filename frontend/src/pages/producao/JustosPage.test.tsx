import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from '../../App';
import type { components } from '../../api/schema';
import { JustosResumo } from './JustosPage';

type Posicao = components['schemas']['PosicaoJustos'];
type Consulta = components['schemas']['ConsultaJustos'];
const MES = { month: '2026-01-01', premium_cents: 10000, adjustment_cents: 0, documents: 1,
      movement_cents: 1000, movement_rows: 1, commission_csv_cents: null,
      commission_panel_cents: 50, commission_provisional: true };
const posicao = {
  id: 'fake', usuario_id: 'owner', importado_em: '2026-01-31T12:00:00Z', ativa: true,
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

  function abrir(editor: boolean, { conflito = false, releituraFalha = false, inativo = false } = {}) {
    let leituras = 0;
    envios.length = 0;
    let consulta: Consulta = {
      comissao_visivel: editor, vigente: homologada,
      oficial: [{ importacao_id: 'antiga', publicado_em: '2026-01-31T12:00:00Z', corte: '2026-01-31', aberta: false,
        mes: { ...MES, premium_cents: 77700 } }],
    };
    const json = (body: unknown, status = 200) =>
      new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
    const fetchMock = vi.fn(async (entrada: RequestInfo | URL, opcoes?: RequestInit) => {
      const url = String(entrada);
      if (opcoes?.method === 'POST') envios.push(url);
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
        return json(p);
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
    await screen.findByRole('option', { name: /Pessoa Teste/ });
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

  it('falha ao reler não esconde que a publicação deu certo', async () => {
    abrir(true, { releituraFalha: true });
    await escolher();
    fireEvent.click(await screen.findByRole('button', { name: 'Publicar nas Metas' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/Não foi possível reler/);
    expect(screen.getByText(/^Publicada nas Metas: 2026-02/)).toBeInTheDocument();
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
