import { screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { ApiDeTeste, cartao } from './apiDeTeste';

afterEach(() => {
  vi.restoreAllMocks();
  localStorage.clear();
  sessionStorage.clear();
  window.history.replaceState(null, '', '/');
});

it('Zurich aparece no painel e explica a preparação documental', async () => {
  const api = new ApiDeTeste();
  api.cartoes = [cartao('zurich')];
  api.montar('gestor');
  expect(await screen.findByRole('heading', { name: 'Zurich', level: 3 })).toBeInTheDocument();
});

