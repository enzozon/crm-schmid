import { act, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { RitmoMeta } from '../../api/producao';
import { nivelPorPct, periodoSemana, RitmoMetaCard } from './RitmoMetaCard';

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

const BRL = (s: string) => new RegExp(`R\\$\\s${s.replace(/\./g, '\\.')}$`);

function mockMotion(reduzir: boolean) {
  vi.stubGlobal(
    'matchMedia',
    vi.fn((q: string) => ({
      matches: reduzir && q.includes('reduce'),
      media: q,
      addEventListener: () => {},
      removeEventListener: () => {},
    })),
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
  sessionStorage.clear();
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
    expect(screen.getByRole('list', { name: 'Falta por semana' })).toHaveTextContent('11/09');
    expect(screen.getByRole('list', { name: 'Falta por semana' })).not.toHaveTextContent('11/09 a 11/09');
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

  it('nível por faixa de %', () => {
    expect(nivelPorPct(0)?.texto).toBe('Aquecendo');
    expect(nivelPorPct(24.9)?.texto).toBe('Aquecendo');
    expect(nivelPorPct(25)?.texto).toBe('No ritmo');
    expect(nivelPorPct(74.9)?.texto).toBe('No ritmo');
    expect(nivelPorPct(75)?.texto).toBe('Reta final');
    expect(nivelPorPct(99.99)?.texto).toBe('Reta final');
    expect(nivelPorPct(100)?.texto).toBe('Meta batida!');
    expect(nivelPorPct(150)?.texto).toBe('Meta batida!');
    expect(nivelPorPct(Number.NaN)).toBeNull();
  });

  it('semana de um dia só mostra uma data', () => {
    expect(periodoSemana('2026-12-11', '2026-12-11')).toBe('11/12');
    expect(periodoSemana('2026-12-14', '2026-12-18')).toBe('14/12 a 18/12');
  });

  it('mostra todos os valores em R$ com centavos e a mensagem do ritmo', () => {
    const base = ritmo([700, 2000]);
    const t = {
      ...base.linhas[0],
      realizado: 523456.78,
      objetivo: 1443345.5,
      pct_atingido: 36.27,
      esperado: 433003.65,
      diferenca: 90453.13,
      falta_por_dia: 65849.32,
    } as RitmoMeta['linhas'][number];
    render(<RitmoMetaCard ritmo={{ ...base, linhas: [t] }} />);
    expect(screen.getAllByText(BRL('523.456,78')).length).toBeGreaterThan(0);
    expect(screen.getByText(/^de R\$\s1\.443\.345,50$/)).toBeInTheDocument();
    expect(screen.getByText('Falta no total').nextSibling).toHaveTextContent(/R\$\s919\.888,72/);
    expect(screen.getByText('À frente do esperado').nextSibling).toHaveTextContent(/\+R\$\s90\.453,13/);
    expect(screen.getByText(/Faltam R\$\s65\.849,32 por dia útil — dá pra fazer!/)).toBeInTheDocument();
    expect(screen.getByText('No ritmo')).toBeInTheDocument();
    expect(screen.getByText('Esperado até 10/09').nextSibling).toHaveTextContent(/R\$\s433\.003,65/);
  });

  it('com reduced-motion mostra o valor final já na montagem', () => {
    mockMotion(true);
    render(<RitmoMetaCard ritmo={ritmo([700, 2000])} />);
    expect(document.querySelector('.ritmo-realizado [aria-hidden]')).toHaveTextContent(/R\$\s700,00/);
    expect(document.querySelector('.ritmo-pct [aria-hidden]')).toHaveTextContent('35,0%');
    expect((document.querySelector('.ritmo-grande .ritmo-fill') as HTMLElement).style.width).toBe('35%');
    expect(document.querySelectorAll('.ritmo-marco.aceso')).toHaveLength(1);
  });

  it('anima de 0 até o valor, com o aria já no valor final', () => {
    mockMotion(false);
    vi.useFakeTimers();
    render(<RitmoMetaCard ritmo={ritmo([700, 2000])} />);
    const visivel = () => document.querySelector('.ritmo-realizado [aria-hidden]');
    expect(visivel()).toHaveTextContent(/R\$\s0,00/);
    expect(screen.getByRole('progressbar', { name: /Total/ })).toHaveAttribute('aria-valuenow', '35');
    expect(document.querySelector('.ritmo-realizado .sr-only')).toHaveTextContent(/R\$\s700,00/);
    act(() => vi.advanceTimersByTime(1200));
    expect(visivel()).toHaveTextContent(/R\$\s700,00/);
    expect(document.querySelectorAll('.ritmo-marco.aceso')).toHaveLength(1);
  });

  it('aos 100% mostra "Meta batida!" e comemora só uma vez por sessão', () => {
    mockMotion(false);
    vi.useFakeTimers();
    const r = ritmo([2000, 2000]);
    const primeiro = render(<RitmoMetaCard ritmo={r} />);
    act(() => vi.advanceTimersByTime(1000));
    expect(screen.getByText('Meta batida!')).toBeInTheDocument();
    expect(document.querySelectorAll('.ritmo-marco.aceso')).toHaveLength(4);
    expect(screen.getByText(/Tudo o que entrar agora é resultado extra/)).toBeInTheDocument();
    act(() => vi.advanceTimersByTime(10));
    expect(document.querySelector('.ritmo-confete')).not.toBeNull();
    act(() => vi.advanceTimersByTime(2000));
    expect(document.querySelector('.ritmo-confete')).toBeNull();
    expect(sessionStorage.getItem('ritmo-festa:2026-09')).toBe('1');
    primeiro.unmount();
    // outro dia do mesmo mês: não comemora de novo
    render(<RitmoMetaCard ritmo={{ ...r, referencia: '2026-09-11' }} />);
    act(() => vi.advanceTimersByTime(1000));
    act(() => vi.advanceTimersByTime(10));
    expect(document.querySelector('.ritmo-confete')).toBeNull();
  });

  it('aos 100% com reduced-motion não solta confete', () => {
    mockMotion(true);
    vi.useFakeTimers();
    render(<RitmoMetaCard ritmo={ritmo([2000, 2000])} />);
    act(() => vi.advanceTimersByTime(1000));
    act(() => vi.advanceTimersByTime(10));
    expect(screen.getByText('Meta batida!')).toBeInTheDocument();
    expect(document.querySelector('.ritmo-confete')).toBeNull();
  });
});
