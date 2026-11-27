import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { AuthProvider } from '../auth/AuthContext';
import { RouterProvider } from '../router';
import { AppShell } from './AppShell';

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function getTabbableElements(): HTMLElement[] {
  const selector = [
    'a[href]',
    'button:not(:disabled)',
    'input:not(:disabled)',
    'select:not(:disabled)',
    'textarea:not(:disabled)',
    '[tabindex]:not([tabindex="-1"])',
  ].join(', ');

  return Array.from(document.querySelectorAll<HTMLElement>(selector)).filter(
    (el) => el.tabIndex >= 0,
  );
}

function activateFocusedButton(button: HTMLButtonElement, key: 'Enter' | ' '): void {
  expect(button.tagName).toBe('BUTTON');
  expect(button).not.toBeDisabled();
  expect(document.activeElement).toBe(button);

  const notCancelled = fireEvent.keyDown(button, { key });
  if (key === ' ') {
    fireEvent.keyUp(button, { key });
  }
  if (notCancelled) {
    fireEvent.click(button);
  }
}

function tabToNextElement(): HTMLElement | null {
  const active = document.activeElement;
  expect(active).toBeInstanceOf(HTMLElement);

  const notCancelled = fireEvent.keyDown(active as HTMLElement, { key: 'Tab' });
  if (!notCancelled) {
    return document.activeElement as HTMLElement | null;
  }

  const tabbables = getTabbableElements();
  const currentIndex = tabbables.indexOf(active as HTMLElement);
  expect(currentIndex).toBeGreaterThanOrEqual(0);

  const next = tabbables[currentIndex + 1] ?? null;
  next?.focus();
  return next;
}

function renderAuthenticatedShell() {
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
    const url = typeof input === 'string' ? input : input.toString();
    if (url.endsWith('/auth/me')) {
      return jsonResponse({
        id: 'u-1',
        nome: 'Ana Gestora',
        email: 'ana@exemplo.test',
        papel: 'gestor',
      });
    }
    return new Response(null, { status: 404 });
  });

  return render(
    <RouterProvider>
      <AuthProvider>
        <AppShell sectionTitle="Início">
          <h1>Conteúdo</h1>
        </AppShell>
      </AuthProvider>
    </RouterProvider>,
  );
}

describe('AppShell — menu do usuário (disclosure acessível)', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('abre e fecha com teclado, alcança "Sair" via Tab e devolve foco ao pressionar Esc', async () => {
    renderAuthenticatedShell();

    const trigger = (await screen.findByRole('button', {
      name: /Ana Gestora/i,
    })) as HTMLButtonElement;

    const panelId = trigger.getAttribute('aria-controls');
    expect(panelId).toBeTruthy();
    expect(trigger).toHaveAttribute('aria-expanded', 'false');
    expect(trigger).not.toHaveAttribute('aria-haspopup');
    expect(document.getElementById(panelId!)).toBeNull();
    expect(screen.queryByRole('menu')).not.toBeInTheDocument();

    // Abre com Enter estando focado no acionador nativo
    trigger.focus();
    activateFocusedButton(trigger, 'Enter');

    expect(trigger).toHaveAttribute('aria-expanded', 'true');
    const panel = document.getElementById(panelId!);
    expect(panel).not.toBeNull();
    expect(panel).not.toHaveAttribute('role');
    expect(screen.queryByRole('menu')).not.toBeInTheDocument();
    expect(screen.queryByRole('menuitem')).not.toBeInTheDocument();

    const sairBtn = screen.getByRole('button', { name: 'Sair' });
    expect(panel).toContainElement(sairBtn);
    expect(document.activeElement).toBe(trigger);

    // Fecha com Espaço estando focado no acionador
    activateFocusedButton(trigger, ' ');
    expect(trigger).toHaveAttribute('aria-expanded', 'false');
    expect(document.getElementById(panelId!)).toBeNull();

    // Reabre com Enter e navega até "Sair" usando Tab
    activateFocusedButton(trigger, 'Enter');
    const reopenedSairBtn = screen.getByRole('button', { name: 'Sair' });

    const focusedByTab = tabToNextElement();
    expect(focusedByTab).toBe(reopenedSairBtn);
    expect(document.activeElement).toBe(reopenedSairBtn);

    // Esc fecha o painel e devolve o foco ao acionador
    fireEvent.keyDown(reopenedSairBtn, { key: 'Escape' });
    expect(trigger).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByRole('button', { name: 'Sair' })).not.toBeInTheDocument();
    expect(document.activeElement).toBe(trigger);
  });

  it('fecha o painel ao clicar fora e mantém aberto ao clicar dentro', async () => {
    renderAuthenticatedShell();

    const trigger = await screen.findByRole('button', { name: /Ana Gestora/i });
    fireEvent.click(trigger);

    expect(trigger).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByRole('button', { name: 'Sair' })).toBeInTheDocument();

    // Clique dentro do painel mantém aberto
    fireEvent.mouseDown(screen.getByText('ana@exemplo.test'));
    expect(trigger).toHaveAttribute('aria-expanded', 'true');

    // Clique fora fecha o painel
    fireEvent.mouseDown(screen.getByRole('main'));
    expect(trigger).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByRole('button', { name: 'Sair' })).not.toBeInTheDocument();
  });

  it('falha no logout (não 401) mantém a sessão e avisa', async () => {
    renderAuthenticatedShell(); // /auth/logout responde 404 no mock
    fireEvent.click(await screen.findByRole('button', { name: /Ana Gestora/i }));
    fireEvent.click(screen.getByRole('button', { name: 'Sair' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Não foi possível sair');
    expect(screen.getByRole('button', { name: 'Sair' })).not.toBeDisabled();
    expect(screen.getByRole('main')).toBeInTheDocument();
  });
});
