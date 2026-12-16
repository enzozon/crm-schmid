import { fireEvent, screen, within } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { ApiDeTeste, cartao, itemFila } from './apiDeTeste';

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

it('disparo Zurich explica que não preenche o portal e prévia não pede aprovação de envio', async () => {
  const api = new ApiDeTeste();
  api.cartoes = [cartao('zurich', { etapas: { pronto: 1, previa: 1, falta_dado: 0, esperando: 0 } })];
  api.filas.zurich = [itemFila()];
  api.montar('gestor');
  const titulo = await screen.findByRole('heading', { name: 'Zurich', level: 3 });
  const card = titulo.closest('article')!;
  expect(within(card).getByText('Prévia documental')).toBeInTheDocument();
  fireEvent.click(within(card).getByRole('button', { name: 'Disparar Zurich' }));
  const janela = await screen.findByRole('dialog', { name: 'Disparar Zurich' });
  expect(within(janela).getByText(/conferir os documentos e gerar uma prévia documental/)).toBeInTheDocument();
  expect(screen.queryByText('1 prévia para aprovar')).toBeNull();
});

