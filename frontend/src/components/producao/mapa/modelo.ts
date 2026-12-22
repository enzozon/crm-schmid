import type { RegioesProducao } from '../../../api/producao';
import { PERIODO_LABEL, PRODUTO_LABEL } from '../../../utils/producaoFormat';

export type Divisao = RegioesProducao['divisao'];
export type Regiao = RegioesProducao['regioes'][number];
export type Corretor = RegioesProducao['corretores'][number];
export interface Interacao {
  aberta: string | null;
  selecionar: (codigo: string | null) => void;
  destaque: string | null;
  ponto: string | null;
  destacar: (codigo: string | null, id?: string | null) => void;
}

export function normalizar(texto: string) {
  return texto.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase().trim();
}

export function divisaoPorZoom(delta: number, atual: Divisao): Divisao {
  if (delta >= 0.85) return 'micro';
  if (delta <= 0.35) return 'intermediaria';
  return atual;
}

export function proporcao(valor: number, maximo: number) {
  return maximo > 0 ? Math.max(0, valor) / maximo : 0;
}

export function raio(valor: number, maximo: number) {
  return Math.max(4, 13 * Math.sqrt(proporcao(valor, maximo)));
}

// Um cluster por código IBGE. Um raio em pixels juntaria cidades vizinhas.
export function pontos<T extends Pick<Corretor, 'nome' | 'lat' | 'lng' | 'codigo_ibge'>>(
  lista: T[],
  detalhar: boolean,
  busca: string,
) {
  const termo = normalizar(busca);
  const grupos = new Map<number, T[]>();
  lista.forEach((c, i) => {
    if (c.lat == null || c.lng == null) return;
    const chave = detalhar ? i : (c.codigo_ibge ?? -1 - i);
    const grupo = grupos.get(chave) ?? [];
    grupo.push(c);
    grupos.set(chave, grupo);
  });
  return Array.from(grupos.values(), (itens) => ({
    itens,
    centro: [
      itens.reduce((s, c) => s + c.lng!, 0) / itens.length,
      itens.reduce((s, c) => s + c.lat!, 0) / itens.length,
    ] as [number, number],
    destaque: !!termo && itens.some((c) => normalizar(c.nome).includes(termo)),
  }));
}

export function contexto({ referencia, periodo, produto, escopo }: RegioesProducao) {
  return [
    referencia?.split('-').reverse().join('/'),
    PERIODO_LABEL[periodo],
    produto ? PRODUTO_LABEL[produto] : 'Todos os produtos',
    escopo === 'carteira' ? 'Carteira' : 'Grupo',
  ].join(' · ');
}
