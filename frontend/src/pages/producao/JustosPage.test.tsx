import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { components } from '../../api/schema';
import { JustosResumo } from './JustosPage';

type Posicao = components['schemas']['PosicaoJustos'];
const posicao = {
  id: 'fake', usuario_id: 'owner', importado_em: '2026-01-31T12:00:00Z', ativa: true, publicada: false,
  pacote: {
    schema_version: 1, insurer: 'justos', unit: 'BRL_cent', concept: 'premio_liquido_por_emissao',
    start: '2026-01-01', end: '2026-01-31', state: 'conferencia', coverage: 'nao_homologada',
    manifest_sha256: 'a'.repeat(64), financial_snapshot_sha256: 'b'.repeat(64),
    blockers: { documents: 1, unlinked_movements: 0, source_absences: 0, technical_errors: 0 },
    days: [{ date: '2026-01-02', premium_cents: 10000, documents: 1, adjustment_cents: 0 }],
    months: [{ month: '2026-01-01', premium_cents: 10000, adjustment_cents: 0, documents: 1,
      movement_cents: 1000, movement_rows: 1, commission_csv_cents: null,
      commission_panel_cents: 50, commission_provisional: true }],
  },
} satisfies Posicao;

describe('Justos renda', () => {
  it('separa prêmio integral de movimentos e identifica conferência', () => {
    render(<JustosResumo posicao={posicao} />);
    expect(screen.getByText(/Em conferência/)).toBeInTheDocument();
    expect(screen.getAllByText(/100,00/).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/10,00/).length).toBeGreaterThan(0);
  });
  it('mantém comissão desconhecida e provisória visíveis', () => {
    render(<JustosResumo posicao={posicao} />);
    expect(screen.getAllByText(/provisória/i).length).toBeGreaterThan(0);
    expect(screen.getByText(/Detalhamento de comissão não informado/)).toBeInTheDocument();
  });
});
