import { render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { App } from '../App';

afterEach(() => vi.restoreAllMocks());

it('abre os termos sem login e cita o Google Maps', async () => {
  window.history.replaceState(null, '', '/termos');
  vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(null, { status: 401 }));
  render(<App />);
  expect(
    await screen.findByRole('heading', { name: 'Termos de uso e privacidade do CRM' }),
  ).toBeVisible();
  expect(screen.getByRole('link', { name: /Adicionais do Google Maps/ })).toHaveAttribute(
    'href',
    'https://maps.google.com/help/terms_maps/',
  );
  expect(screen.getByRole('link', { name: 'Política de Privacidade do Google' })).toBeVisible();
});
