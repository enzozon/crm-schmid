import { fireEvent, render, screen, within } from '@testing-library/react';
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

  function abrir(editor: boolean, conflito = false) {
    let consulta: Consulta = {
      comissao_visivel: editor, vigente: homologada,
      oficial: [{ importacao_id: 'antiga', publicado_em: '2026-01-31T12:00:00Z', corte: '2026-01-31', aberta: false,
        mes: { ...MES, premium_cents: 77700 } }],
    };
    const json = (body: unknown, status = 200) =>
      new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
    const fetchMock = vi.fn(async (entrada: RequestInfo | URL) => {
      const url = String(entrada);
      if (url.endsWith('/auth/me')) return json({ id: 'owner', nome: 'Pessoa Teste', email: 'pessoa@exemplo.test', papel: 'gestor' });
      if (url.includes('/metas/configuracao')) return json({
        editor, codigo_comercial: 'C01', vigencias: [], aliases: [], datas: [], seguradoras: [],
        pessoas: [{ id: 'owner', nome: 'Pessoa Teste', codigo_comercial: 'C01', comercial_ativo: true }],
      });
      if (url.endsWith('/despublicar')) { consulta = { ...consulta, vigente: homologada, oficial: [] }; return json(homologada); }
      if (url.endsWith('/publicar')) {
        if (conflito) return json({ detail: 'Competência Justos com lançamento manual' }, 409);
        const p = publicadaEm(homologada);
        consulta = { ...consulta, vigente: p, oficial: [...consulta.oficial,
          { importacao_id: p.id, publicado_em: '2026-02-01T12:00:00Z', corte: '2026-02-01', aberta: true,
            mes: { ...MES, month: '2026-02-01' } }] };
        return json(p);
      }
      if (url.includes('/justos/renda')) return json(consulta);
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
    fireEvent.change(await screen.findByLabelText('Titular das Metas'), { target: { value: 'owner' } });
    expect((await screen.findAllByText(/Comissão do painel/)).length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole('button', { name: 'Publicar nas Metas' }));
    expect(await screen.findByText('Publicada nas Metas: 2026-02. Fora, por estarem fechados: 2026-01.')).toBeInTheDocument();
    expect(screen.getByText(/Meses fechados nas Metas, fora da publicação: 2026-01/)).toBeInTheDocument();
    vi.stubGlobal('confirm', () => true);
    fireEvent.click(screen.getByRole('button', { name: 'Despublicar das Metas' }));
    expect(await screen.findByText(/Posição despublicada/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Publicar nas Metas' })).toBeEnabled();
  });

  it('mostra o motivo quando a publicação é recusada', async () => {
    abrir(true, true);
    fireEvent.change(await screen.findByLabelText('Titular das Metas'), { target: { value: 'owner' } });
    fireEvent.click(await screen.findByRole('button', { name: 'Publicar nas Metas' }));
    expect(await screen.findByText('Competência Justos com lançamento manual')).toBeInTheDocument();
  });
});
