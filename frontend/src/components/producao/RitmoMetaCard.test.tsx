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
    const barra = screen.getByRole('progressbar', { name: /Progresso da meta de Total/ });
    expect(barra).toHaveAttribute('aria-valuenow', '35');
    expect(barra).toHaveAttribute('aria-valuemin', '0');
    expect(barra).toHaveAttribute('aria-valuemax', '100');
    expect(barra).toHaveAttribute('aria-valuetext', expect.stringContaining('esperado até a data de corte'));
    expect(document.querySelectorAll('.ritmo-esperado')).toHaveLength(2);
    expect(screen.getByText(/esperado até 10\/09/i)).toBeInTheDocument();
    expect(screen.getByText('Dias úteis restantes').nextSibling).toHaveTextContent('14');
    expect(screen.getByText('À frente do esperado')).toBeInTheDocument();
    expect(screen.getByText(/Dados até 10\/09 — 6 de 20 dias úteis/)).toBeInTheDocument();
    expect(screen.getByRole('list', { name: 'Falta por semana' })).toHaveTextContent('11/09 a 11/09');
  });

  it('mostra o selo "Atrás"', () => {
    render(<RitmoMetaCard ritmo={ritmo([100, 2000])} />);
    expect(screen.getAllByText('Atrás').length).toBeGreaterThan(0);
    expect(screen.getByText('Atrás do esperado')).toBeInTheDocument();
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
    expect(screen.getByText(/Ainda sem dias úteis no mês/)).toBeInTheDocument();
    expect(document.querySelector('.ritmo-esperado')).toBeNull();
    expect(screen.queryByText('À frente')).not.toBeInTheDocument();
    expect(screen.getAllByText('Sem base').length).toBeGreaterThan(0);
  });

  it('objetivo 0, acima de 100% e negativo não quebram a barra', () => {
    const base = ritmo([700, 2000]);
    const com = (t: Partial<RitmoMeta['linhas'][number]>) =>
      render(<RitmoMetaCard ritmo={{ ...base, linhas: [{ ...base.linhas[0], ...t } as RitmoMeta['linhas'][number]] }} />);
    const zero = com({ objetivo: 0, pct_atingido: Number.NaN, esperado: 0 });
    expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '0');
    expect(document.querySelector('.ritmo-esperado')).toBeNull();
    expect(document.body.innerHTML).not.toContain('NaN%');
    zero.unmount();
    const alto = com({ realizado: 3000, pct_atingido: 150 });
    expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '100');
    alto.unmount();
    com({ realizado: -50, pct_atingido: -2.5 });
    expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '0');
  });

  it('some sem dados', () => {
    const { container } = render(<RitmoMetaCard ritmo={null} />);
    expect(container).toBeEmptyDOMElement();
  });
});
