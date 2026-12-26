import type { RegioesProducao } from '../../../api/producao';

/** O contrato novo do ranking (#619). Opcionais até a API publicar os campos. */
export type Corretora = RegioesProducao['ranking'][number] & {
  /** Só de CNPJ. */
  endereco?: string | null;
  bairro?: string | null;
  falta?: 'cidade' | 'rua' | 'numero' | 'rua_nao_achada' | 'cpf' | null;
};

export interface Ponto {
  lat: number;
  lng: number;
  realizado: number | null;
}
export type Localizada = Corretora & { lat: number; lng: number };

export interface Grupo<T> {
  /** Longitude e latitude do item de maior produção: sempre um endereço de verdade. */
  centro: [number, number];
  itens: T[];
  realizado: number;
}

/** Distância em pixels em que dois pinos se encostam. */
export const ENCOSTA = 36;
const ZOOM_MAXIMO = 21;
const ZOOM_RUA = 17;

function localizada(c: Corretora, ate: number): c is Localizada {
  return (
    c.grupo === 'regiao' &&
    c.lat !== null &&
    c.lng !== null &&
    c.precisao !== null &&
    c.precisao <= ate
  );
}

/** Rua e número achados: só estas viram pino. */
export const exata = (c: Corretora): c is Localizada => localizada(c, 2);

export function pixel(lng: number, lat: number, zoom: number): [number, number] {
  const mundo = 256 * 2 ** zoom;
  const seno = Math.sin((lat * Math.PI) / 180);
  return [
    (mundo * (lng + 180)) / 360,
    mundo * (0.5 - Math.log((1 + seno) / (1 - seno)) / (4 * Math.PI)),
  ];
}

/** Junta só o que se encosta na tela neste zoom. O maior de cada grupo marca o lugar. */
export function agrupar<T extends Ponto>(itens: T[], zoom: number, limite = ENCOSTA): Grupo<T>[] {
  const grupos: (Grupo<T> & { em: [number, number] })[] = [];
  for (const item of [...itens].sort((a, b) => (b.realizado ?? 0) - (a.realizado ?? 0))) {
    const em = pixel(item.lng, item.lat, zoom);
    let perto: (typeof grupos)[number] | undefined;
    let menor = limite;
    for (const g of grupos) {
      const d = Math.hypot(g.em[0] - em[0], g.em[1] - em[1]);
      if (d < menor) [perto, menor] = [g, d];
    }
    if (perto) {
      perto.itens.push(item);
      perto.realizado += item.realizado ?? 0;
    } else {
      grupos.push({ em, centro: [item.lng, item.lat], itens: [item], realizado: item.realizado ?? 0 });
    }
  }
  return grupos.map(({ centro, itens: juntos, realizado }) => ({ centro, itens: juntos, realizado }));
}

/** Para onde ir até o grupo se abrir na tela; null quando nem o maior zoom separa (mesmo prédio). */
export function separar(itens: Ponto[], atual: number, largura: number, altura: number) {
  const pontos = itens.map((i) => pixel(i.lng, i.lat, 0));
  const xs = pontos.map(([x]) => x);
  const ys = pontos.map(([, y]) => y);
  const folga = 2 * ENCOSTA;
  const cabe = Math.log2(
    Math.min(
      Math.max(1, largura - folga) / (Math.max(...xs) - Math.min(...xs)),
      Math.max(1, altura - folga) / (Math.max(...ys) - Math.min(...ys)),
    ),
  );
  let zoom = Math.min(ZOOM_MAXIMO, Math.max(atual + 1, Math.floor(cabe)));
  while (zoom < ZOOM_MAXIMO && agrupar(itens, zoom).length === 1) zoom += 1;
  if (agrupar(itens, zoom).length === 1) return null;
  const meio = (valores: number[]) => (Math.min(...valores) + Math.max(...valores)) / 2;
  return { zoom, lat: meio(itens.map((i) => i.lat)), lng: meio(itens.map((i) => i.lng)) };
}

/** Zoom de rua em que a corretora já aparece sozinha, ou só com quem divide o prédio. */
export function zoomDeRua(id: string, pinos: Localizada[], atual: number) {
  let zoom = Math.max(ZOOM_RUA, atual);
  for (; zoom < ZOOM_MAXIMO; zoom += 1) {
    const grupo = agrupar(pinos, zoom).find((g) => g.itens.some((c) => c.id === id));
    if (!grupo || grupo.itens.every((c) => c.lat === grupo.centro[1] && c.lng === grupo.centro[0]))
      break;
  }
  return zoom;
}

export interface Rotulo {
  centro: [number, number];
  texto: string;
  ancora: 'start' | 'middle' | 'end';
  desvio: [number, number];
}

const ALTURA_LINHA = 16;
// shortcut: largura estimada pela letra maiúscula, medir com canvas se sobrar rótulo escondido
const LARGURA_LETRA = 8;

/** Põe cada nome onde não cubra pino nem outro nome; sem lugar livre, o nome não aparece. */
export function rotular<T>(
  grupos: Grupo<T>[],
  zoom: number,
  raio: (g: Grupo<T>) => number,
  texto: (g: Grupo<T>) => string | null,
): Rotulo[] {
  type Caixa = [x0: number, y0: number, x1: number, y1: number];
  const ocupadas: Caixa[] = grupos.map((g) => {
    const [x, y] = pixel(...g.centro, zoom);
    const r = raio(g);
    return [x - r, y - r, x + r, y + r];
  });
  const rotulos: Rotulo[] = [];
  for (const g of grupos) {
    const nome = texto(g);
    if (!nome) continue;
    const linhas = nome.split('\n');
    const w = Math.max(...linhas.map((l) => l.length)) * LARGURA_LETRA + 8;
    const h = linhas.length * ALTURA_LINHA + 4;
    const r = raio(g) + 5;
    const [x, y] = pixel(...g.centro, zoom);
    const lados: [Rotulo['ancora'], number, number, number][] = [
      ['start', r, 0, 0],
      ['end', -r, 0, -w],
      ['middle', 0, r + h / 2, -w / 2],
      ['middle', 0, -r - h / 2, -w / 2],
    ];
    for (const [ancora, dx, dy, inicio] of lados) {
      const x0 = x + dx + inicio;
      const caixa: Caixa = [x0, y + dy - h / 2, x0 + w, y + dy + h / 2];
      if (
        ocupadas.some(
          (o) => caixa[0] < o[2] && caixa[2] > o[0] && caixa[1] < o[3] && caixa[3] > o[1],
        )
      )
        continue;
      ocupadas.push(caixa);
      rotulos.push({ centro: g.centro, texto: nome, ancora, desvio: [dx, dy] });
      break;
    }
  }
  return rotulos;
}

const FALTA: Record<NonNullable<Corretora['falta']>, string> = {
  cidade: 'Falta a cidade',
  rua: 'Falta a rua',
  numero: 'Falta o número',
  rua_nao_achada: 'Rua não encontrada: confira a escrita',
  cpf: 'Pessoa física: fica só no bairro',
};

export function oQueFalta(c: Corretora) {
  if (c.falta) return FALTA[c.falta];
  return c.grupo === 'sem_localizacao' ? FALTA.cidade : 'Falta conferir o endereço';
}

const soma = (lista: Corretora[]) => lista.reduce((s, c) => s + (c.realizado ?? 0), 0);
const semPino = (c: Corretora) => c.grupo !== 'fora_es' && !exata(c);

export function semEndereco(ranking: Corretora[]) {
  const cidades = new Map<string, Corretora[]>();
  const lista = ranking.filter(semPino);
  for (const c of lista) {
    const cidade = c.municipio ?? 'Sem cidade';
    cidades.set(cidade, [...(cidades.get(cidade) ?? []), c]);
  }
  return {
    total: lista.length,
    cidades: [...cidades]
      .map(([cidade, itens]) => ({ cidade, itens, realizado: soma(itens) }))
      .sort((a, b) => b.realizado - a.realizado || a.cidade.localeCompare(b.cidade, 'pt-BR')),
  };
}

/** As parcelas que somam o total da Visão Geral. */
export function conta({ ranking, faixas, kpis, escopo }: RegioesProducao): [string, number | null][] {
  const naoVinculada = faixas.sem_localizacao.nao_vinculado;
  const diferenca = escopo === 'grupo' ? faixas.diferenca_nao_discriminada : null;
  return [
    ['Nos pinos', soma(ranking.filter(exata))],
    ['Sem endereço exato', soma(ranking.filter(semPino))],
    ['Fora do ES', soma(ranking.filter((c) => c.grupo === 'fora_es'))],
    ...(naoVinculada ? [['Não vinculada', naoVinculada] as [string, number]] : []),
    ...(diferenca ? [['Diferença não discriminada', diferenca] as [string, number]] : []),
    ['Total da Visão Geral', kpis.total?.valor ?? null],
  ];
}
