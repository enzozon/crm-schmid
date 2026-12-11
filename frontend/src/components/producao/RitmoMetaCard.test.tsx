import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { RitmoMeta } from '../../api/producao';
import { RitmoMetaCard } from './RitmoMetaCard';

const linha = (produto: RitmoMeta['linhas'][number]['produto'], realizado: number, objetivo: number) => ({
  produto,
  realizado,
  objetivo,
  pct_atingido: (100 * realizado) / objetivo,
  esperado: objetivo * 0.3,
  diferenca: realizado - objetivo * 0.3,
  diferenca_pct: (100 * (realizado - objetivo * 0.3)) / (objetivo * 0.3),
  selo: realizado >= objetivo * 0.3 ? ('a_frente' as const) : ('atras' as const),
  falta_por_dia: 100,
  semanas: [{ inicio: '2026-09-11', fim: '2026-09-11', dias_uteis: 1, valor: 100 }],
});

const ritmo = (total: [number, number]): RitmoMeta => ({
  referencia: '2026-09-10',
  dias_uteis_mes: 20,
  dias_uteis_ate_ref: 6,
  dias_uteis_restantes: 14,
  linhas: [linha('total', ...total), linha('auto', 300, 1000)],
});

describe('RitmoMetaCard', () => {
  it('mostra o selo "À frente" com o corte e as semanas', () => {
    render(<RitmoMetaCard ritmo={ritmo([700, 2000])} />);
    expect(screen.getAllByText('À frente').length).toBeGreaterThan(0);
    expect(screen.getByText(/Dados até 10\/09 — 6 de 20 dias úteis/)).toBeInTheDocument();
    expect(screen.getByRole('list', { name: 'Falta por semana' })).toHaveTextContent('11/09 a 11/09');
  });

  it('mostra o selo "Atrás"', () => {
    render(<RitmoMetaCard ritmo={ritmo([100, 2000])} />);
    expect(screen.getAllByText('Atrás').length).toBeGreaterThan(0);
  });

  it('fica neutro antes do 1º dia útil do mês', () => {
    const base = ritmo([0, 2000]);
    render(
      <RitmoMetaCard
        ritmo={{
          ...base,
          referencia: '2026-08-01',
          dias_uteis_ate_ref: 0,
          linhas: base.linhas.map((l) => ({ ...l, esperado: 0, selo: 'sem_base' as const })),
        }}
      />,
    );
    expect(screen.getByText(/ainda sem dias úteis no mês/)).toBeInTheDocument();
    expect(screen.queryByText('À frente')).not.toBeInTheDocument();
    expect(screen.getAllByText('Sem base').length).toBeGreaterThan(0);
  });

  it('some sem dados', () => {
    const { container } = render(<RitmoMetaCard ritmo={null} />);
    expect(container).toBeEmptyDOMElement();
  });
});
