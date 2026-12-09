import { insurerGuides } from "./insurer-guides";
import { insurerProfiles } from "./insurers";
import { partnerLogos } from "./partners";
import { commercialTeam, type TeamMember } from "./team";

export type SeguradoraId = keyof typeof partnerLogos;

export type InfoRamosSeguradora = {
  readonly ramos: readonly string[];
  readonly paraCotar: readonly string[];
  readonly validado: boolean;
};

export type SeguradoraResumo = {
  readonly id: SeguradoraId;
  readonly nome: string;
  readonly nomeCurto: string;
  readonly logo: string;
  readonly descricao: string;
};

/**
 * Sinalizador da decisão Q21 (docs/superpowers/specs/2026-12-08-redesign-portal-design.md).
 * Só deve ser ligado depois que a equipe (Hevelyn, Elder e Lucas) validar os ramos abaixo.
 */
export const FILTRO_RAMOS_ATIVO = false;

const NOMES_CURTOS: Record<SeguradoraId, string> = {
  zurich: "Zurich",
  sompo: "Sompo",
  pottencial: "Pottencial",
  excelsior: "Excelsior",
  axa: "AXA",
  ezze: "EZZE",
  metlife: "MetLife",
  suhai: "Suhai",
  mapfre: "Mapfre",
  bradesco: "Bradesco",
  darwin: "Darwin",
  swissRe: "Swiss Re",
  justos: "Justos",
  youse: "Youse",
};

const ORDEM_FAIXA: readonly SeguradoraId[] = [
  "mapfre",
  "metlife",
  "bradesco",
  "zurich",
  "darwin",
  "suhai",
  "sompo",
  "pottencial",
  "excelsior",
  "axa",
  "ezze",
  "swissRe",
  "justos",
  "youse",
];

const perfilPorId = new Map(insurerProfiles.map((perfil) => [perfil.brand, perfil]));

/** Lista das 14 seguradoras parceiras usada na faixa da home e no painel interativo. */
export const seguradorasHome: readonly SeguradoraResumo[] = ORDEM_FAIXA.map((id) => {
  const perfil = perfilPorId.get(id);
  return {
    id,
    nome: perfil?.name ?? NOMES_CURTOS[id],
    nomeCurto: NOMES_CURTOS[id],
    logo: partnerLogos[id],
    descricao: perfil?.description ?? "",
  };
});

/**
 * Rascunho de ramos e itens "para cotar" cruzando dados públicos das seguradoras
 * (insurers.ts e insurer-guides.ts). Mantido com `validado: false` até revisão da equipe:
 * enquanto `validado` for false, o painel exibe apenas o especialista e o WhatsApp.
 */
export const ramosPorSeguradora: Record<SeguradoraId, InfoRamosSeguradora> = {
  zurich: {
    ramos: [
      "Automóvel, moto e frota",
      "Residencial",
      "Empresarial e patrimonial",
      "Riscos de engenharia",
      "Seguro garantia",
      "D&O, E&O, RC e cyber",
      "Vida individual e em grupo",
    ],
    paraCotar: insurerGuides.zurich.preparation,
    validado: false,
  },
  sompo: {
    ramos: [
      "Empresarial e grandes riscos",
      "RD equipamentos",
      "Responsabilidade civil",
      "Seguro garantia",
    ],
    paraCotar: insurerGuides.sompo.preparation,
    validado: false,
  },
  pottencial: {
    ramos: [
      "Seguro garantia",
      "Fiança locatícia",
      "Riscos de engenharia",
      "Residencial",
    ],
    paraCotar: insurerGuides.pottencial.preparation,
    validado: false,
  },
  excelsior: {
    ramos: [
      "RC profissional",
      "RD equipamentos",
      "Empresarial",
      "Seguro garantia",
    ],
    paraCotar: insurerGuides.excelsior.preparation,
    validado: false,
  },
  axa: {
    ramos: [
      "Patrimonial e grandes riscos",
      "Transporte de cargas",
      "Engenharia e RC obras",
      "Cyber e responsabilidade civil",
      "Seguro garantia",
      "Auto frota e vida em grupo",
      "Aeronáutico e marítimo",
    ],
    paraCotar: insurerGuides.axa.preparation,
    validado: false,
  },
  ezze: {
    ramos: [
      "Automóvel",
      "Residencial",
      "Empresarial PME",
      "Responsabilidade civil e E&O",
      "Seguro garantia",
    ],
    paraCotar: insurerGuides.ezze.preparation,
    validado: false,
  },
  metlife: {
    ramos: [
      "Vida individual e em grupo",
      "Acidentes pessoais",
      "Odontológico individual e empresarial",
    ],
    paraCotar: insurerGuides.metlife.preparation,
    validado: false,
  },
  suhai: {
    ramos: [
      "Automóvel, moto e caminhão",
      "Residencial",
    ],
    paraCotar: insurerGuides.suhai.preparation,
    validado: false,
  },
  mapfre: {
    ramos: [
      "Automóvel, moto e caminhão",
      "Residencial",
      "Empresarial",
      "RD equipamentos",
      "Vida individual e em grupo",
      "RC médicos e dentistas",
    ],
    paraCotar: insurerGuides.mapfre.preparation,
    validado: false,
  },
  bradesco: {
    ramos: [
      "Automóvel individual e frota",
      "Residencial",
      "Empresarial",
      "Condomínio",
      "RD equipamentos",
    ],
    paraCotar: insurerGuides.bradesco.preparation,
    validado: false,
  },
  darwin: {
    ramos: [
      "Seguro garantia",
      "Fiança locatícia",
      "Responsabilidade civil e E&O",
      "Riscos de engenharia",
      "Vida Capital Global",
      "Riscos diversos",
    ],
    paraCotar: insurerGuides.darwin.preparation,
    validado: false,
  },
  swissRe: {
    ramos: [
      "Seguro garantia contratual",
      "Agrícola",
      "Riscos de engenharia",
      "D&O",
      "Responsabilidade civil",
    ],
    paraCotar: insurerGuides.swissRe.preparation,
    validado: false,
  },
  justos: {
    ramos: [
      "Automóvel particular (anual e mensal)",
    ],
    paraCotar: insurerGuides.justos.preparation,
    validado: false,
  },
  youse: {
    ramos: [
      "Automóvel",
    ],
    paraCotar: insurerGuides.youse.preparation,
    validado: false,
  },
};

function normalizarChave(valor: string): string {
  return valor
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]/g, "");
}

const ALIASES_ID: Record<string, SeguradoraId> = {
  zurich: "zurich",
  sompo: "sompo",
  somposeguros: "sompo",
  pottencial: "pottencial",
  excelsior: "excelsior",
  excelsiorseguros: "excelsior",
  axa: "axa",
  ezze: "ezze",
  ezzeseguros: "ezze",
  metlife: "metlife",
  suhai: "suhai",
  suhaiseguradora: "suhai",
  mapfre: "mapfre",
  bradesco: "bradesco",
  bradescoseguros: "bradesco",
  darwin: "darwin",
  darwinseguros: "darwin",
  swissre: "swissRe",
  justos: "justos",
  youse: "youse",
};

export function resolverSeguradoraId(entrada: string): SeguradoraId | null {
  return ALIASES_ID[normalizarChave(entrada)] ?? null;
}

/**
 * Ordem da tabela da spec para exibição no painel quando mais de um especialista
 * atende a mesma seguradora (Zurich: Hevelyn + Elder; EZZE: Lucas + Elder).
 */
const ORDEM_ESPECIALISTAS = ["Hevelyn Valério", "Lucas Lyrio", "Elder Cavassani"] as const;

const equipePorNome = new Map(commercialTeam.map((pessoa) => [pessoa.name, pessoa]));

const equipeOrdenada: readonly TeamMember[] = [
  ...ORDEM_ESPECIALISTAS.map((nome) => equipePorNome.get(nome)).filter((p): p is TeamMember => Boolean(p)),
  ...commercialTeam.filter((p) => !ORDEM_ESPECIALISTAS.includes(p.name as (typeof ORDEM_ESPECIALISTAS)[number])),
];

/**
 * Retorna os especialistas responsáveis por uma seguradora a partir de `team.ts`
 * e da regra da spec: Zurich e EZZE mostram duas pessoas; Swiss Re mostra Elder Cavassani.
 */
export function especialistasDe(seguradoraId: string): TeamMember[] {
  const id = resolverSeguradoraId(seguradoraId);
  if (!id) return [];

  if (id === "swissRe") {
    const elder = equipePorNome.get("Elder Cavassani");
    return elder ? [elder] : [];
  }

  return equipeOrdenada.filter((pessoa) =>
    (pessoa.insurers ?? []).some((item) => resolverSeguradoraId(item) === id),
  );
}

/**
 * Monta o link de WhatsApp com mensagem pré-escrita para o painel da seguradora:
 * "Olá, <Nome>! Vim pelo site da Schmid e quero saber sobre a <Seguradora>."
 */
export function linkWhatsappSeguradora(pessoa: TeamMember, nomeSeguradora: string): string | null {
  if (!pessoa.whatsappUrl) return null;
  const primeiroNome = pessoa.name.trim().split(/\s+/)[0] ?? pessoa.name;
  const mensagem = `Olá, ${primeiroNome}! Vim pelo site da Schmid e quero saber sobre a ${nomeSeguradora}.`;
  return `${pessoa.whatsappUrl}?text=${encodeURIComponent(mensagem)}`;
}
