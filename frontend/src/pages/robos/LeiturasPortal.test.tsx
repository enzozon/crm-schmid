import { screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ApiDeTeste, iso } from './apiDeTeste';

afterEach(() => {
  vi.restoreAllMocks();
  window.history.replaceState(null, '', '/');
});

describe('Leitura dos portais no /robos (spec 043)', () => {
  it('mostra a última leitura de cada seguradora e avisa quem precisa de login', async () => {
    const api = new ApiDeTeste();
    const leitura = { motivo: null, total_portal: 40, novos: 2, revisao: 1, saidas: 0 };
    api.leiturasPortal = [
      { ...leitura, seguradora: 'ezze', situacao: 'concluida', iniciada_em: iso(60), concluida_em: iso(50) },
      {
        ...leitura,
        seguradora: 'suhai',
        situacao: 'precisa_login',
        motivo: 'login_captcha',
        total_portal: null,
        novos: 0,
        iniciada_em: iso(30),
        concluida_em: iso(29),
      },
    ];
    api.montar('gestor');
    const secao = (await screen.findByRole('heading', { name: 'Leitura dos portais' })).closest(
      'section',
    )!;
    expect(await within(secao).findByRole('alert')).toHaveTextContent('Suhai');
    const ezze = within(secao).getByRole('rowheader', { name: 'Ezze' }).closest('tr')!;
    expect(within(ezze).getByText('Concluída')).toBeInTheDocument();
    expect(within(ezze).getByText('40')).toBeInTheDocument();
    const suhai = within(secao).getByRole('rowheader', { name: 'Suhai' }).closest('tr')!;
    expect(within(suhai).getByText('Precisa de login')).toBeInTheDocument();
    expect(within(suhai).getByText('—')).toBeInTheDocument();
  });
});
