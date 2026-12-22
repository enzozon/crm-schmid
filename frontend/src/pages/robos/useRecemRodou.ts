import { useEffect, useRef, useState } from 'react';
import type { Visao } from './api';

/** Quanto tempo o "acabou de rodar" fica na tela: mais de duas consultas. */
export const DURACAO_RECEM_MS = 12_000;
/** Execução mais velha que isto (aba que ficou escondida) não é "agora". */
const JANELA_MS = 5 * 60_000;

/** Horário da última execução terminada de cada robô; null enquanto ainda está rodando. */
function marcas(visao: Visao): [string, number | null][] {
  const ms = (iso: string | null | undefined) => (iso ? Date.parse(iso) || 0 : 0);
  return [
    ...(visao.cartoes ?? []).map((c): [string, number] => [
      c.robo,
      Math.max(
        ms(c.ultima_execucao),
        ms(c.ultima_rodada?.terminada_em),
        ms(visao.robos[c.robo]?.rodadas?.[0]?.terminada_em),
      ),
    ]),
    ...(visao.fontes ?? []).map((f): [string, number | null] => [
      f.id,
      f.situacao === 'rodando' ? null : ms(f.ultima_em),
    ]),
  ];
}

/** Robôs cuja última execução avançou entre duas consultas. Não aumenta a frequência de consulta. */
export function useRecemRodou(visao: Visao | null): ReadonlySet<string> {
  const vistas = useRef(new Map<string, number>());
  const timers = useRef(new Set<number>());
  const [recentes, setRecentes] = useState<ReadonlySet<string>>(new Set());

  useEffect(() => {
    if (!visao) return;
    const novos: string[] = [];
    for (const [id, marca] of marcas(visao)) {
      if (marca === null) {
        // vista rodando desde a abertura da tela: o próximo término é novo
        if (!vistas.current.has(id)) vistas.current.set(id, 0);
        continue;
      }
      const antes = vistas.current.get(id);
      if (antes !== undefined && marca > antes && Date.now() - marca < JANELA_MS) novos.push(id);
      vistas.current.set(id, Math.max(marca, antes ?? 0));
    }
    if (!novos.length) return;
    const depois = (ms: number, muda: (ids: Set<string>) => void) => {
      const timer = window.setTimeout(() => {
        timers.current.delete(timer);
        setRecentes((atual) => {
          const ids = new Set(atual);
          muda(ids);
          return ids;
        });
      }, ms);
      timers.current.add(timer);
    };
    depois(0, (ids) => novos.forEach((id) => ids.add(id)));
    depois(DURACAO_RECEM_MS, (ids) => novos.forEach((id) => ids.delete(id)));
  }, [visao]);

  useEffect(() => {
    const pendentes = timers.current;
    return () => pendentes.forEach((timer) => window.clearTimeout(timer));
  }, []);

  return recentes;
}
