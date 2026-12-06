import { afterEach, describe, expect, it, vi } from 'vitest';
import { listarTodosCorretores } from './listarTodosCorretores';

function corretor(i: number) {
  return { id: `c${i}`, nome: `Corretora ${i}` };
}

describe('listarTodosCorretores', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('percorre as páginas com por_pagina=100 até cobrir o total', async () => {
    const urls: string[] = [];
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      urls.push(url);
      const pagina = Number(new URL(url, 'http://x').searchParams.get('pagina'));
      const inicio = (pagina - 1) * 100;
      const itens = Array.from({ length: Math.min(100, 150 - inicio) }, (_, k) =>
        corretor(inicio + k),
      );
      return new Response(JSON.stringify({ itens, total: 150, por_etapa: {} }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    });

    const itens = await listarTodosCorretores();

    expect(itens).toHaveLength(150);
    expect(urls).toHaveLength(2);
    expect(urls.every((u) => u.includes('por_pagina=100'))).toBe(true);
  });
});
