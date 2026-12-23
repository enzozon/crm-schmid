import { renderHook, act, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { Fonte, Visao } from './api';
import { ApiDeTeste, cartao, iso } from './apiDeTeste';
import { situacaoDe, situacaoFonte } from './disparo';
import { DURACAO_RECEM_MS, useRecemRodou } from './useRecemRodou';

// #462: todos os robôs nas telas e execução curta entre duas consultas.
const fonte = (id: string, extra: Partial<Fonte> = {}): Fonte => ({
  id,
  grupo: id.startsWith('coleta') ? 'coleta' : 'leitura',
  seguradora: id.split('_')[1]!,
  situacao: 'ok',
  ultima_em: iso(60),
  resultado: 'Produção coletada.',
  proxima_execucao: null,
  motivo: null,
  orientacao: null,
  ...extra,
});

const visao = (ultima: string, fontes: Fonte[] = []): Visao => ({
  boaEm: Date.now(),
  semAtualizacao: false,
  cartoes: [cartao('excelsior', { ultima_execucao: ultima })],
  fontes,
  robos: {},
});

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe('execução curta', () => {
  it('aparece quando o horário avança entre duas consultas e some depois', () => {
    vi.useFakeTimers();
    const { result, rerender } = renderHook(({ v }) => useRecemRodou(v), {
      initialProps: { v: visao(iso(30), [fonte('leitura_youse')]) },
    });
    act(() => void vi.advanceTimersByTime(1));
    expect(result.current.size).toBe(0);

    rerender({ v: visao(iso(0), [fonte('leitura_youse', { ultima_em: iso(0) })]) });
    act(() => void vi.advanceTimersByTime(1));
    expect([...result.current].sort()).toEqual(['excelsior', 'leitura_youse']);

    act(() => void vi.advanceTimersByTime(DURACAO_RECEM_MS));
    expect(result.current.size).toBe(0);
  });

  it('não confunde fonte ainda rodando nem leitura antiga com execução nova', () => {
    vi.useFakeTimers();
    const { result, rerender } = renderHook(({ v }) => useRecemRodou(v), {
      initialProps: { v: visao(iso(90), [fonte('leitura_youse')]) },
    });
    rerender({ v: visao(iso(30), [fonte('leitura_youse', { situacao: 'rodando', ultima_em: iso(0) })]) });
    act(() => void vi.advanceTimersByTime(1));
    expect(result.current.size).toBe(0);
  });

  it('mostra o término de uma fonte que já rodava quando a tela abriu', () => {
    vi.useFakeTimers();
    const { result, rerender } = renderHook(({ v }) => useRecemRodou(v), {
      initialProps: { v: visao(iso(90), [fonte('leitura_youse', { situacao: 'rodando', ultima_em: iso(1) })]) },
    });
    rerender({ v: visao(iso(90), [fonte('leitura_youse', { ultima_em: iso(0) })]) });
    act(() => void vi.advanceTimersByTime(1));
    expect([...result.current]).toEqual(['leitura_youse']);
  });

  it('muda o selo sem esconder fila nem rodada em curso', () => {
    expect(situacaoDe(cartao('excelsior'), undefined, undefined, true)).toBe('rodou');
    expect(situacaoDe(cartao('canario', { pedido_pendente: true }), undefined, undefined, true)).toBe('na_fila');
    expect(situacaoDe(cartao('canario', { pedido_pendente: true, rodando: true }))).toBe('rodando');
    expect(situacaoFonte(fonte('leitura_youse', { situacao: 'rodando' }), true)).toBe('rodando');
    expect(situacaoFonte(fonte('leitura_youse'), true)).toBe('rodou');
  });
});

describe('três grupos no Painel', () => {
  it('mostra coleta e leitura, com motivo, orientação e o que não tem registro', async () => {
    const api = new ApiDeTeste();
    api.fontes = [
      fonte('coleta_justos'),
      fonte('leitura_ezze', {
        situacao: 'falha',
        motivo: 'O portal demorou demais para responder.',
        orientacao: 'A próxima leitura tenta de novo.',
        resultado: 'Não leu a lista.',
      }),
      fonte('leitura_zurich', { situacao: 'sem_registro', ultima_em: null, resultado: null }),
      fonte('leitura_mapfre'),
    ];
    api.montar('gestor', '/robos');

    expect(await screen.findByRole('heading', { name: 'Cadastro' })).toBeInTheDocument();
    const coleta = screen.getByRole('region', { name: 'Coleta de produção' });
    expect(within(coleta).getByRole('heading', { name: 'Coleta Bradesco' })).toBeInTheDocument();
    expect(within(coleta).getByRole('heading', { name: 'Coleta Justos' })).toBeInTheDocument();

    const leitura = screen.getByRole('region', { name: 'Leitura das corretoras' });
    const ezze = within(leitura).getByRole('heading', { name: 'Leitura Ezze' }).closest('article')!;
    expect(ezze).toHaveTextContent('Falhou');
    expect(ezze).toHaveTextContent('Por quê: O portal demorou demais para responder.');
    expect(ezze).toHaveTextContent('O que fazer: A próxima leitura tenta de novo.');
    const zurich = within(leitura).getByRole('heading', { name: 'Leitura Zurich' }).closest('article')!;
    expect(zurich).toHaveTextContent('Última: sem registro');
    expect(within(leitura).getByRole('heading', { name: 'Leitura MAPFRE' })).toBeInTheDocument();
  });
});
