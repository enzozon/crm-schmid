import { cleanup, fireEvent, render, screen } from '@testing-library/react';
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

    expect(tabToNextElement()).toBe(screen.getByRole('link', { name: 'Trocar senha' }));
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

describe('AppShell — grupo Metas e ponto recolhível', () => {
  afterEach(() => {
    vi.restoreAllMocks();
    localStorage.clear();
  });

  // Só dados fictícios: editor de metas que também participa do ponto.
  function renderComMetas(caminho: string) {
    window.history.replaceState(null, '', caminho);
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/me')) {
        return jsonResponse({ id: 'u-1', nome: 'Ana Gestora', email: 'ana@exemplo.test', papel: 'gestor' });
      }
      if (url.endsWith('/metas/configuracao')) return jsonResponse({ editor: true, codigo_comercial: null });
      if (url.endsWith('/ponto/participantes')) return jsonResponse([{ membro_id: 'u-1' }]);
      return new Response(null, { status: 404 });
    });
    render(
      <RouterProvider>
        <AuthProvider>
          <AppShell sectionTitle="Teste">
            <h1>Conteúdo</h1>
          </AppShell>
        </AuthProvider>
      </RouterProvider>,
    );
  }

  it('fora de metas começa recolhido, abre e fecha pelo título e lembra a escolha', async () => {
    renderComMetas('/');
    const grupo = await screen.findByRole('button', { name: 'Metas e ponto' });
    expect(grupo).toHaveAttribute('aria-expanded', 'false');
    expect(document.getElementById(grupo.getAttribute('aria-controls') ?? '')).not.toBeVisible();
    expect(screen.queryByRole('link', { name: 'Equipe' })).not.toBeInTheDocument();

    fireEvent.click(grupo);
    expect(grupo).toHaveAttribute('aria-expanded', 'true');
    expect(await screen.findByRole('link', { name: 'Equipe' })).toBeVisible();
    expect(screen.getByRole('link', { name: 'Ponto' })).toBeVisible();
    expect(screen.getByRole('link', { name: 'Configuração' })).toBeVisible();
    expect(localStorage.getItem('schmid-crm-nav-metas')).toBe('aberto');

    fireEvent.click(grupo);
    expect(grupo).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByRole('link', { name: 'Equipe' })).not.toBeInTheDocument();
    expect(localStorage.getItem('schmid-crm-nav-metas')).toBe('fechado');
  });

  it('o botão do grupo é alcançável por teclado (Enter abre)', async () => {
    renderComMetas('/');
    const grupo = (await screen.findByRole('button', { name: 'Metas e ponto' })) as HTMLButtonElement;
    grupo.focus();
    activateFocusedButton(grupo, 'Enter');
    expect(grupo).toHaveAttribute('aria-expanded', 'true');
  });

  it('já vem aberto numa rota de metas, mesmo com o grupo lembrado como fechado', async () => {
    localStorage.setItem('schmid-crm-nav-metas', 'fechado');
    renderComMetas('/metas/equipe');
    const grupo = await screen.findByRole('button', { name: 'Metas e ponto' });
    expect(grupo).toHaveAttribute('aria-expanded', 'true');
    expect(await screen.findByRole('link', { name: 'Equipe' })).toHaveAttribute('aria-current', 'page');
  });

  it('já vem aberto na rota do ponto e fora de metas quando a escolha lembrada é aberto', async () => {
    renderComMetas('/ponto');
    expect(await screen.findByRole('button', { name: 'Metas e ponto' })).toHaveAttribute('aria-expanded', 'true');
    cleanup();
    localStorage.setItem('schmid-crm-nav-metas', 'aberto');
    renderComMetas('/');
    expect(await screen.findByRole('button', { name: 'Metas e ponto' })).toHaveAttribute('aria-expanded', 'true');
  });
});

it.each([
  ['comercial', true],
  ['corretor', false],
])('menu do papel %s: link "Robôs" visível = %s', async (papel, visivel) => {
  window.history.replaceState(null, '', '/');
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
    const url = typeof input === 'string' ? input : input.toString();
    if (url.endsWith('/auth/me')) {
      return jsonResponse({ id: 'u-2', nome: 'Caio Teste', email: 'caio@exemplo.test', papel });
    }
    return new Response(null, { status: 404 });
  });
  render(
    <RouterProvider>
      <AuthProvider>
        <AppShell sectionTitle="Teste">
          <h1>Conteúdo</h1>
        </AppShell>
      </AuthProvider>
    </RouterProvider>,
  );
  await screen.findByRole('heading', { name: 'Conteúdo' });
  expect(screen.queryAllByRole('link', { name: 'Robôs' })).toHaveLength(visivel ? 1 : 0);
  expect(screen.queryByRole('link', { name: 'Auditoria' })).not.toBeInTheDocument();
});
