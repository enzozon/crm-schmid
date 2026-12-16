import { useState } from 'react';
import { ApiError } from '../../api/client';
import { gerarLinkPedido } from './api';

export interface LinkGerado {
  link: string;
  expira_em: string;
  copiado: boolean;
}

async function copiarTexto(texto: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(texto);
    return true;
  } catch {
    return false;
  }
}

function mensagemErroLink(error: unknown): string {
  const status = error instanceof ApiError ? error.status : null;
  if (status === 404) return 'Pedido não encontrado.';
  if (status === 422) return 'Este pedido não tem cadastro aberto para gerar link.';
  if (status === 503) {
    return 'O portal do corretor ainda não está configurado, então o link não pode ser gerado.';
  }
  return 'Não foi possível gerar o link agora. Tente de novo.';
}

/**
 * Links de completar por pedido. O mesmo pedido pode estar em vários robôs e um link novo derruba
 * o anterior, por isso o estado é da página. Só em memória: nunca em endereço, storage ou log.
 */
export function useLinksPedido(onUnauthorized: () => void) {
  const [links, setLinks] = useState<Record<string, LinkGerado>>({});
  const [erros, setErros] = useState<Record<string, string | null>>({});
  const [gerandoId, setGerandoId] = useState<string | null>(null);

  async function gerar(pedidoId: string) {
    setGerandoId(pedidoId);
    setErros((atual) => ({ ...atual, [pedidoId]: null }));
    try {
      const { link, expira_em } = await gerarLinkPedido(pedidoId);
      const copiado = await copiarTexto(link);
      setLinks((atual) => ({ ...atual, [pedidoId]: { link, expira_em, copiado } }));
    } catch (error: unknown) {
      if (error instanceof ApiError && error.status === 401) {
        onUnauthorized();
        return;
      }
      setErros((atual) => ({ ...atual, [pedidoId]: mensagemErroLink(error) }));
    } finally {
      setGerandoId(null);
    }
  }

  async function copiar(pedidoId: string) {
    const info = links[pedidoId];
    if (!info) return;
    const copiado = await copiarTexto(info.link);
    setLinks((atual) => ({ ...atual, [pedidoId]: { ...info, copiado } }));
  }

  return { links, erros, gerandoId, gerar, copiar };
}

export type LinksPedido = ReturnType<typeof useLinksPedido>;
