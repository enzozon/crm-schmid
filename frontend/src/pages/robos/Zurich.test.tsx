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

it('serviço Zurich desligado bloqueia o disparo e diz por quê', async () => {
  const api = new ApiDeTeste();
  api.cartoes = [
    cartao('zurich', {
      estado: 'sem_dados',
      bloqueio: 'Serviço da Zurich desligado',
      etapas: { pronto: 1, previa: 0, falta_dado: 0, esperando: 0 },
    }),
  ];
  api.filas.zurich = [itemFila()];
  api.montar('gestor');
  const card = (await screen.findByRole('heading', { name: 'Zurich', level: 3 })).closest('article')!;
  expect(within(card).getByRole('button', { name: 'Disparar Zurich' })).toBeDisabled();
  expect(within(card).getByText('Serviço da Zurich desligado')).toBeInTheDocument();
});

it('pipeline Zurich fala de conferência documental, não de preencher site nem aprovar envio', async () => {
  const api = new ApiDeTeste();
  api.filas.zurich = [
    itemFila({ par_id: 'z-1', etapa: 'pronto', situacao: 'rodando' }),
    itemFila({ par_id: 'z-2', etapa: 'previa' }),
  ];
  api.montar('gestor', '/robos/pedidos?robo=zurich&etapa=previa');
  const coluna = await screen.findByRole('region', { name: 'Prévia documental' });
  expect(await within(coluna).findByRole('link', { name: 'Conferir prévia documental' })).toBeInTheDocument();
  expect(screen.getByText('Conferindo os documentos agora.')).toBeInTheDocument();
  expect(screen.queryByText(/site da seguradora agora|para aprovar/)).toBeNull();
});
