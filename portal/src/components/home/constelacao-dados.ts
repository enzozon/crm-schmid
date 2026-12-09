import { especialistasDe, seguradorasHome, type SeguradoraResumo } from "@/data/seguradoras-ramos";

export interface PontoCorretora {
  readonly x: number;
  readonly y: number;
  readonly distancia: number;
  readonly angulo: number;
  readonly raio: number;
  readonly opacidade: number;
  readonly indiceSeguradora: number;
  readonly faseCintilar: number;
  readonly camada: 0 | 1 | 2;
  readonly temLigacao: boolean;
  readonly comRotulo: boolean;
}

export interface NoSeguradora {
  readonly indice: number;
  readonly seguradora: SeguradoraResumo;
  readonly anguloBase: number;
  readonly x: number;
  readonly y: number;
  readonly xPct: number;
  readonly yPct: number;
  readonly especialistasTexto: string;
  readonly rotuloEspecialista: string;
}

export const TAMANHO_CONSTELACAO = 560;
export const CENTRO_CONSTELACAO = TAMANHO_CONSTELACAO / 2;
export const RAIO_NUCLEO = 56;
export const RAIO_SEGURADORAS = 166;
export const RAIO_INTERNO_CORRETORAS = 210;
export const RAIO_EXTERNO_CORRETORAS = 272;

export const RAIO_SEGURADORAS_PCT = (RAIO_SEGURADORAS / TAMANHO_CONSTELACAO) * 100;

function formatarEspecialistas(seguradoraId: string): { texto: string; rotulo: string } {
  const lista = especialistasDe(seguradoraId);
  if (lista.length === 0) {
    return { texto: "Equipe Schmid", rotulo: "Atendimento" };
  }
  if (lista.length === 1) {
    return { texto: lista[0].name, rotulo: "Especialista" };
  }
  const ultimo = lista[lista.length - 1];
  const iniciais = lista.slice(0, -1).map((p) => p.name);
  return {
    texto: `${iniciais.join(", ")} e ${ultimo.name}`,
    rotulo: "Especialistas",
  };
}

function gerarNosSeguradoras(): readonly NoSeguradora[] {
  const total = seguradorasHome.length;
  return seguradorasHome.map((seguradora, indice) => {
    const anguloBase = -Math.PI / 2 + (indice * Math.PI * 2) / total;
    const x = Math.round((CENTRO_CONSTELACAO + Math.cos(anguloBase) * RAIO_SEGURADORAS) * 100) / 100;
    const y = Math.round((CENTRO_CONSTELACAO + Math.sin(anguloBase) * RAIO_SEGURADORAS) * 100) / 100;
    const xPct = Math.round((x / TAMANHO_CONSTELACAO) * 10000) / 100;
    const yPct = Math.round((y / TAMANHO_CONSTELACAO) * 10000) / 100;
    const { texto, rotulo } = formatarEspecialistas(seguradora.id);

    return {
      indice,
      seguradora,
      anguloBase,
      x,
      y,
      xPct,
      yPct,
      especialistasTexto: texto,
      rotuloEspecialista: rotulo,
    };
  });
}

function gerarCorretoras(qtd: number): readonly PontoCorretora[] {
  const anguloAureo = Math.PI * (3 - Math.sqrt(5));
  const pontos: Array<Omit<PontoCorretora, "comRotulo" | "camada" | "raio" | "opacidade" | "temLigacao">> = [];
  const faixa = RAIO_EXTERNO_CORRETORAS - RAIO_INTERNO_CORRETORAS;

  for (let i = 0; i < qtd; i++) {
    const t = (i + 0.5) / qtd;
    // Leve perturbação determinística para evitar espiral mecânica demais.
    const ruidoRaio = Math.sin(i * 12.9898) * 3.2;
    const distancia = Math.min(
      RAIO_EXTERNO_CORRETORAS,
      Math.max(RAIO_INTERNO_CORRETORAS, RAIO_INTERNO_CORRETORAS + Math.sqrt(t) * faixa + ruidoRaio),
    );
    const angulo = (i * anguloAureo) % (Math.PI * 2);
    const x = Math.round((CENTRO_CONSTELACAO + Math.cos(angulo) * distancia) * 10) / 10;
    const y = Math.round((CENTRO_CONSTELACAO + Math.sin(angulo) * distancia) * 10) / 10;

    pontos.push({
      x,
      y,
      distancia,
      angulo,
      indiceSeguradora: i % seguradorasHome.length,
      faseCintilar: (i * 0.73) % (Math.PI * 2),
    });
  }

  // Escolhe 5 pontos bem espaçados angularmente (um por setor) e sem cortar as bordas para o rótulo genérico "Corretora".
  const angulosAlvo = [-Math.PI * 0.72, -Math.PI * 0.24, Math.PI * 0.16, Math.PI * 0.58, Math.PI * 0.92];
  const indicesRotulo = new Set<number>();
  for (const alvo of angulosAlvo) {
    const alvoNorm = ((alvo % (Math.PI * 2)) + Math.PI * 2) % (Math.PI * 2);
    let melhorIdx = -1;
    let melhorScore = Infinity;
    for (let i = 0; i < pontos.length; i++) {
      if (indicesRotulo.has(i)) continue;
      const p = pontos[i];
      if (p.distancia < 228 || p.distancia > 250) continue;
      const diffAng = Math.abs(Math.atan2(Math.sin(p.angulo - alvoNorm), Math.cos(p.angulo - alvoNorm)));
      if (diffAng < melhorScore) {
        melhorScore = diffAng;
        melhorIdx = i;
      }
    }
    if (melhorIdx >= 0) indicesRotulo.add(melhorIdx);
  }

  return pontos.map((base, i) => {
    const comRotulo = indicesRotulo.has(i);
    const camada: 0 | 1 | 2 = comRotulo || i % 11 === 0 ? 2 : i % 3 === 0 ? 1 : 0;
    const raio = comRotulo ? 2.4 : camada === 2 ? 1.95 : camada === 1 ? 1.35 : 0.85;
    const opacidade = comRotulo ? 0.92 : camada === 2 ? 0.72 : camada === 1 ? 0.44 : 0.24;

    return {
      ...base,
      raio,
      opacidade,
      camada,
      temLigacao: comRotulo || i % 13 === 0,
      comRotulo,
    };
  });
}

export const NOS_SEGURADORAS: readonly NoSeguradora[] = gerarNosSeguradoras();

/** 650 pontos no canvas animado, remetendo diretamente às "mais de 650" corretoras parceiras. */
export const PONTOS_CORRETORAS: readonly PontoCorretora[] = gerarCorretoras(650);

/** Versão reduzida para o SVG estático (mobile, SSR e movimento reduzido) mantendo o mesmo desenho. */
export const PONTOS_CORRETORAS_ESTATICO: readonly PontoCorretora[] = PONTOS_CORRETORAS.filter(
  (p, idx) => p.comRotulo || idx % 4 === 0,
);

export const CORRETORAS_COM_ROTULO: readonly PontoCorretora[] = PONTOS_CORRETORAS.filter(
  (p) => p.comRotulo,
);
