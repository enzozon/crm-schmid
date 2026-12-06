import { listCorretores } from '../../api/client';
import type { CorretorResumo } from '../../api/types';

// A API limita por_pagina a 100: percorre as páginas até cobrir o total.
const POR_PAGINA = 100;

export async function listarTodosCorretores(signal?: AbortSignal): Promise<CorretorResumo[]> {
  const itens: CorretorResumo[] = [];
  for (let pagina = 1; ; pagina += 1) {
    const res = await listCorretores({ pagina, porPagina: POR_PAGINA }, signal);
    itens.push(...res.itens);
    if (res.itens.length < POR_PAGINA || itens.length >= res.total) return itens;
  }
}
