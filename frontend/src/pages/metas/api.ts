import { useEffect, useState } from 'react';
import { apiFetch } from '../../api/client';
import { getCachedQuery, setCachedQuery } from '../../api/queryCache';
import type { components } from '../../api/schema';

type S = components['schemas'];

export type Configuracao = S['Configuracao'];
export type ConfiguracaoPatch = S['ConfiguracaoPatch'];
export type Vigencia = S['Vigencia'];
export type VigenciaNova = S['VigenciaNova'];
export type ChaveData = S['DataPrograma']['chave'];

export async function lerConfiguracao(signal?: AbortSignal): Promise<Configuracao> {
  const r = await apiFetch('/metas/configuracao', { signal });
  return (await r.json()) as Configuracao;
}

export async function alterarConfiguracao(patch: Partial<ConfiguracaoPatch>): Promise<Configuracao> {
  const r = await apiFetch('/metas/configuracao', { method: 'PATCH', body: patch });
  return (await r.json()) as Configuracao;
}

export interface AcessoMetas {
  ponto: boolean;
  editor: boolean;
}

/** Itens de menu de Ponto/Configuração. O backend decide: 403/404/erro contam como sem acesso. */
export function useAcessoMetas(usuarioId: string | null): AcessoMetas {
  const chave = `acesso-metas:${usuarioId ?? ''}`;
  const [lido, setLido] = useState<{ chave: string; valor: AcessoMetas } | null>(null);

  useEffect(() => {
    if (!usuarioId || getCachedQuery<AcessoMetas>(chave)) return;
    const controller = new AbortController();
    const cfg = apiFetch('/metas/configuracao', { signal: controller.signal })
      .then((r) => r.json() as Promise<Configuracao>)
      .then((c) => c.editor === true)
      .catch(() => null);
    const part = apiFetch('/ponto/participantes', { signal: controller.signal })
      .then((r) => r.json() as Promise<unknown[]>)
      .then((l) => Array.isArray(l) && l.length > 0)
      .catch(() => null);
    void Promise.all([cfg, part]).then(([editor, participa]) => {
      if (controller.signal.aborted) return;
      const valor = { editor: editor === true, ponto: editor === true || participa === true };
      // erro transitório não vai para o cache: senão o menu some até recarregar a página
      if (editor !== null && participa !== null) setCachedQuery(chave, valor);
      setLido({ chave, valor });
    });
    return () => controller.abort();
  }, [chave, usuarioId]);

  const acesso =
    getCachedQuery<AcessoMetas>(chave) ?? (lido?.chave === chave ? lido.valor : { ponto: false, editor: false });
  return usuarioId ? acesso : { ponto: false, editor: false };
}
