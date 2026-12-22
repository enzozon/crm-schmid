// Spec 026: sócios, perguntas novas (INSS e outras corretoras) e documentos por sócio, sem React.
// O servidor confere tudo de novo; aqui só se evita a ida e volta com erro.
import { cnpjValido, numero, soDigitos, type Documento } from "./cadastro";

export type TipoSocio = "sem_susep" | "com_susep" | "responsavel_tecnico";

export const TIPOS_SOCIO: { valor: TipoSocio; rotulo: string }[] = [
  { valor: "com_susep", rotulo: "Sócio com SUSEP" },
  { valor: "sem_susep", rotulo: "Sócio sem SUSEP" },
  { valor: "responsavel_tecnico", rotulo: "Responsável técnico" },
];

export const CAMPOS_SOCIO = [
  "nome", "cpf", "nascimento", "rg", "rg_orgao", "rg_uf", "rg_emissao", "quota", "susep",
  "celular", "telefone_fixo", "email", "cep", "logradouro", "numero", "complemento", "bairro",
  "cidade", "uf",
] as const;
export type CampoSocio = (typeof CAMPOS_SOCIO)[number];
export const OPCIONAIS_SOCIO = new Set<CampoSocio>(["telefone_fixo", "complemento", "susep"]);

export type SocioForm = { tipo: TipoSocio | "" } & Record<CampoSocio, string>;

/** Perguntas da spec 039, nos nomes da API (os mesmos que o link "completar" devolve em aberto). */
export const PERGUNTAS_039 = [
  "relacao_youse", "producao_zurich", "linha_negocio_zurich", "pep", "regime_tributario", "ranking_seguradoras", "patrimonio_liquido",
] as const;
/** As 15 opções do portal da Zurich (#368), iguais às da API. */
export const LINHAS_NEGOCIO_ZURICH = [
  "Afinidades",
  "Associações",
  "D&O",
  "E&O",
  "Engineering Lines",
  "Linhas Financeiras",
  "Responsabilidade Civil",
  "Vida",
  "Transporte (Marine)",
  "Frota",
  "Automóvel",
  "Outros",
  "Previdência",
  "Patrimonial",
  "Garantia (Surety)",
] as const;
/** Regime tributário (#368), igual ao da API: Simples Nacional liga o `simples` do pedido. */
export const REGIMES_TRIBUTARIOS = ["Simples Nacional", "Lucro Presumido", "Lucro Real"] as const;
export type Pergunta039 = (typeof PERGUNTAS_039)[number];
export const MAX_RANKING = 10;

export type ItemRanking = { seguradora: string; percentual: string };

export type PerguntasForm = {
  retem_inss: "sim" | "nao" | "";
  retem_inss_seguradora: string;
  retem_inss_cnpj: string;
  outra_corretora: "sim" | "nao" | "";
  outras_corretoras_cnpj: [string, string, string];
  relacao_youse: "sim" | "nao" | "";
  relacao_youse_tipo: string;
  relacao_youse_nome: string;
  relacao_youse_area: string;
  producao_zurich: string;
  linha_negocio_zurich: string;
  pep: "sim" | "nao" | "";
  regime_tributario: string;
  ranking_seguradoras: ItemRanking[];
  sem_ranking: boolean;
  patrimonio_liquido: string;
};

export const MAX_SOCIOS = 10;

export function socioVazio(): SocioForm {
  return { tipo: "", ...Object.fromEntries(CAMPOS_SOCIO.map(c => [c, ""])) } as SocioForm;
}

export const PERGUNTAS_INICIAL: PerguntasForm = {
  retem_inss: "", retem_inss_seguradora: "", retem_inss_cnpj: "",
  outra_corretora: "", outras_corretoras_cnpj: ["", "", ""],
  relacao_youse: "", relacao_youse_tipo: "", relacao_youse_nome: "", relacao_youse_area: "",
  producao_zurich: "", linha_negocio_zurich: "", pep: "", regime_tributario: "",
  ranking_seguradoras: [{ seguradora: "", percentual: "" }], sem_ranking: false,
  patrimonio_liquido: "",
};

export function cpfValido(valor: string) {
  const c = soDigitos(valor);
  if (c.length !== 11 || /^(\d)\1+$/.test(c)) return false;
  const dv = (n: number) => {
    let soma = 0;
    for (let i = 0; i < n; i++) soma += Number(c[i]) * (n + 1 - i);
    return ((soma * 10) % 11) % 10;
  };
  return dv(9) === Number(c[9]) && dv(10) === Number(c[10]);
}

/** Nome do campo do formulário (também o id do input) do sócio `i` (0..9). */
export const campoSocio = (i: number, campo: string) => `socio_${i}_${campo}`;

const EMAIL = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;
const foneOk = (v: string) => /^\+?[0-9 ()-]+$/.test(v) && soDigitos(v).length >= 10 && soDigitos(v).length <= 13;
const hoje = () => new Date().toISOString().slice(0, 10);

/** Erros por campo do formulário (regras 2 a 5 da spec 026). `capital` null não bloqueia a soma. */
export function validarComplemento(
  socios: SocioForm[], responsavel: number | null, p: PerguntasForm,
  contexto: { cnpj?: string; capital?: number | null; so?: readonly string[] } = {},
): Record<string, string> {
  const erros: Record<string, string> = {};
  const cpfs = new Set<string>();
  socios.forEach((s, i) => {
    const erro = (campo: string, msg: string) => { erros[campoSocio(i, campo)] ??= msg; };
    if (!s.tipo) erro("tipo", "Escolha uma opção.");
    for (const c of CAMPOS_SOCIO) if (!OPCIONAIS_SOCIO.has(c) && !s[c].trim()) erro(c, "Preencha este campo.");
    const cpf = soDigitos(s.cpf);
    if (s.cpf.trim() && !cpfValido(cpf)) erro("cpf", "CPF inválido. Confira os 11 números.");
    else if (cpf && cpfs.has(cpf)) erro("cpf", "Este CPF já foi informado em outro sócio.");
    cpfs.add(cpf);
    if (s.nascimento && (s.nascimento < "1900-01-01" || s.nascimento >= hoje())) erro("nascimento", "Data de nascimento inválida.");
    if (s.rg_emissao && (s.rg_emissao > hoje() || (s.nascimento && s.rg_emissao < s.nascimento))) erro("rg_emissao", "Data de emissão inválida.");
    if (s.rg_uf.trim() && !/^[A-Za-z]{2}$/.test(s.rg_uf.trim())) erro("rg_uf", "Informe a sigla do estado, como ES.");
    if (s.uf.trim() && !/^[A-Za-z]{2}$/.test(s.uf.trim())) erro("uf", "Informe a sigla do estado, como ES.");
    const quota = numero(s.quota);
    if (s.quota.trim() && (quota === null || quota < 0)) erro("quota", "Informe o valor da quota em reais.");
    else if (quota === 0 && s.tipo !== "responsavel_tecnico") erro("quota", "Só o responsável técnico pode ter quota zero.");
    if (s.celular.trim() && !foneOk(s.celular)) erro("celular", "Celular inválido. Informe DDD e número.");
    if (s.telefone_fixo.trim() && !foneOk(s.telefone_fixo)) erro("telefone_fixo", "Telefone inválido. Informe DDD e número.");
    if (s.email.trim() && !EMAIL.test(s.email.trim())) erro("email", "Digite um e-mail válido.");
    if (s.cep.trim() && soDigitos(s.cep).length !== 8) erro("cep", "CEP inválido. Informe os 8 números.");
    if (s.tipo && s.tipo !== "sem_susep" && !s.susep.trim()) erro("susep", "Informe a SUSEP do sócio.");
  });
  if (!socios.length) erros.socios = "Informe pelo menos um sócio.";
  else if (socios.every(s => s.tipo === "sem_susep")) erros.socios = "Pelo menos um sócio precisa ter SUSEP ou ser o responsável técnico.";
  if (socios.length && (responsavel === null || responsavel >= socios.length)) erros.socio_responsavel = "Escolha o sócio responsável pela corretora.";
  const capital = contexto.capital;
  if (!erros.socios && capital != null && socios.every(s => numero(s.quota) !== null)) {
    const soma = socios.reduce((t, s) => t + (numero(s.quota) ?? 0), 0);
    if (Math.abs(Math.round(soma * 100) / 100 - capital) > 0.005) {
      erros.socios = `A soma das quotas (${reais(soma)}) precisa ser igual ao capital social (${reais(capital)}).`;
    }
  }
  return { ...erros, ...validarInssEOutra(p, { cnpj: contexto.cnpj }), ...validarPerguntas(p, contexto.so?.filter(k => k !== "retem_inss" && k !== "outra_corretora")) };
}

function validarInssEOutra(
  p: PerguntasForm,
  opcoes: { cnpj?: string; so?: readonly string[] } = {},
): Record<string, string> {
  const erros: Record<string, string> = {};
  const so = opcoes.so;
  if (!so || so.includes("retem_inss")) {
    if (!p.retem_inss) erros.retem_inss = "Escolha uma opção.";
    if (p.retem_inss === "sim") {
      if (!p.retem_inss_seguradora.trim()) erros.retem_inss_seguradora = "Informe a seguradora.";
      if (!cnpjValido(p.retem_inss_cnpj)) erros.retem_inss_cnpj = "CNPJ inválido. Confira os 14 números.";
    }
  }
  if (!so || so.includes("outra_corretora")) {
    if (!p.outra_corretora) erros.outra_corretora = "Escolha uma opção.";
    if (p.outra_corretora === "sim") {
      const lista = p.outras_corretoras_cnpj.map(soDigitos).filter(Boolean);
      const proprio = soDigitos(opcoes.cnpj ?? "");
      p.outras_corretoras_cnpj.forEach((c, i) => {
        const d = soDigitos(c);
        if (c.trim() && (!cnpjValido(d) || d === proprio || lista.indexOf(d) !== lista.lastIndexOf(d))) {
          erros[`outras_corretoras_cnpj_${i}`] = "CNPJ inválido ou repetido.";
        }
      });
      if (!lista.length) erros.outras_corretoras_cnpj_0 = "Informe o CNPJ da outra corretora.";
    }
  }
  return erros;
}

/** Soma dos percentuais do ranking arredondados a 2 casas (igual à API); linha sem número conta zero. */
export function somaRanking(itens: ItemRanking[]) {
  return itens.reduce((t, r) => t + Math.round((numero(r.percentual) ?? 0) * 100), 0) / 100;
}

const nomeRanking = (v: string) =>
  v.normalize("NFKD").replace(/[\u0300-\u036f]/g, "").toLowerCase().trim().replace(/\s+/g, " ");

/** Erros das perguntas da spec 039; `so` limita às que o link "completar" deixou em aberto. */
export function validarPerguntas(
  p: PerguntasForm, so: readonly string[] = PERGUNTAS_039,
): Record<string, string> {
  const erros: Record<string, string> = validarInssEOutra(p, { so });
  if (so.includes("relacao_youse")) {
    if (!p.relacao_youse) erros.relacao_youse = "Escolha uma opção.";
    if (p.relacao_youse === "sim") {
      for (const c of ["relacao_youse_tipo", "relacao_youse_nome", "relacao_youse_area"] as const) {
        if (!p[c].trim()) erros[c] = "Preencha este campo.";
      }
    }
  }
  for (const c of ["producao_zurich", "patrimonio_liquido"] as const) {
    const valor = numero(p[c]);
    if (so.includes(c) && (valor === null || valor < 0)) erros[c] = "Informe um valor em reais, zero ou maior.";
  }
  if (so.includes("linha_negocio_zurich") && !p.linha_negocio_zurich) erros.linha_negocio_zurich = "Escolha uma opção.";
  if (so.includes("pep") && !p.pep) erros.pep = "Escolha uma opção.";
  if (so.includes("regime_tributario") && !p.regime_tributario) erros.regime_tributario = "Escolha uma opção.";
  if (so.includes("ranking_seguradoras") && !p.sem_ranking) {
    const nomes = p.ranking_seguradoras.map(r => nomeRanking(r.seguradora));
    p.ranking_seguradoras.forEach((r, i) => {
      const valor = numero(r.percentual);
      if (!nomes[i]) erros[`ranking_${i}_seguradora`] = "Informe a seguradora.";
      else if (nomes.indexOf(nomes[i]) < i) erros[`ranking_${i}_seguradora`] = "Esta seguradora já está na lista.";
      if (valor === null || valor < 0.01 || valor > 100) {
        erros[`ranking_${i}_percentual`] = "Informe um percentual entre 0,01 e 100.";
      } else if (Math.round(valor * 100) / 100 !== valor) {
        erros[`ranking_${i}_percentual`] = "Informe no máximo 2 casas decimais.";
      }
    });
    const soma = somaRanking(p.ranking_seguradoras);
    if (!Object.keys(erros).some(c => c.startsWith("ranking_")) && soma !== 100) {
      erros.ranking_seguradoras = `A soma precisa dar 100%. Agora dá ${soma.toLocaleString("pt-BR")}%.`;
    }
  }
  return erros;
}

function montarInssEOutra(p: PerguntasForm, so?: readonly string[]) {
  const retem = p.retem_inss === "sim";
  const outra = p.outra_corretora === "sim";
  return {
    ...(!so || so.includes("retem_inss")
      ? {
          retem_inss: p.retem_inss ? retem : null,
          retem_inss_seguradora: retem ? nulo(p.retem_inss_seguradora) : null,
          retem_inss_cnpj: retem ? soDigitos(p.retem_inss_cnpj) || null : null,
        }
      : {}),
    ...(!so || so.includes("outra_corretora")
      ? {
          outra_corretora: p.outra_corretora ? outra : null,
          outras_corretoras_cnpj: outra ? p.outras_corretoras_cnpj.map(soDigitos).filter(Boolean) : [],
        }
      : {}),
  };
}

/** Respostas da spec 039 (e INSS/outra corretora quando pedidas pelo link) nos nomes da API. Vazio vai nulo. */
export function montarPerguntas(p: PerguntasForm, so: readonly string[] = PERGUNTAS_039) {
  const relacao = p.relacao_youse === "sim";
  const respostas = {
    relacao_youse: p.relacao_youse ? relacao : null,
    producao_zurich: numero(p.producao_zurich),
    linha_negocio_zurich: p.linha_negocio_zurich || null,
    pep: p.pep ? p.pep === "sim" : null,
    regime_tributario: p.regime_tributario || null,
    // [] = "ainda não tenho ranking": é uma resposta
    ranking_seguradoras: p.sem_ranking ? [] : p.ranking_seguradoras.some(r => r.seguradora.trim())
      ? p.ranking_seguradoras.map(r => ({ seguradora: r.seguradora.trim(), percentual: numero(r.percentual) }))
      : null,
    patrimonio_liquido: numero(p.patrimonio_liquido),
  };
  return {
    ...montarInssEOutra(p, so),
    ...Object.fromEntries(Object.entries(respostas).filter(([c]) => so.includes(c))),
    ...(relacao && so.includes("relacao_youse")
      ? { relacao_youse_tipo: nulo(p.relacao_youse_tipo), relacao_youse_nome: nulo(p.relacao_youse_nome), relacao_youse_area: nulo(p.relacao_youse_area) }
      : {}),
  };
}

export function reais(valor: number) {
  return valor.toLocaleString("pt-BR", { style: "currency", currency: "BRL" });
}

const nulo = (v: string) => (v.trim() ? v.trim() : null);

/** Parte do pedido da spec 026 (sócios e perguntas), nos nomes da API. */
export function montarComplemento(
  socios: SocioForm[], responsavel: number | null, p: PerguntasForm, so?: readonly string[],
) {
  return {
    socios: socios.map((s, i) => ({
      ...Object.fromEntries(CAMPOS_SOCIO.map(c => [c, nulo(s[c])])),
      tipo: s.tipo,
      responsavel: i === responsavel,
      cpf: soDigitos(s.cpf),
      cep: soDigitos(s.cep),
      quota: numero(s.quota),
      rg_uf: s.rg_uf.trim().toUpperCase(),
      uf: s.uf.trim().toUpperCase(),
      susep: s.tipo === "sem_susep" ? null : nulo(s.susep),
    })),
    ...montarInssEOutra(p),
    ...montarPerguntas(p, so?.filter(k => k !== "retem_inss" && k !== "outra_corretora")),
  };
}

/** Campo do 422 das specs 026 e 039 -> campo do formulário; null = o nome é o mesmo. */
export function campoDoComplemento(campo: string): string | null {
  const m = /^socios\.(\d+)\.(\w+)$/.exec(campo);
  if (m) return campoSocio(Number(m[1]), m[2]);
  const r = /^ranking_seguradoras\.(\d+)\.(\w+)$/.exec(campo);
  if (r) return `ranking_${r[1]}_${r[2]}`;
  if (campo === "socios.responsavel") return "socio_responsavel";
  if (campo === "socios" || campo === "socios.quota") return "socios";
  if (campo === "outras_corretoras_cnpj") return "outras_corretoras_cnpj_0";
  return null;
}

// --- documentos (spec 026, regra 6) ---

export const SOCIO_DOCUMENTOS: Record<string, number> = { socio_rg: 2, socio_cpf: 1, socio_susep: 1 };

/** Documentos que o servidor acrescenta (cadastro_documento_tipos), para a etapa 4 e o envio. */
export function documentosDoPedido(
  base: readonly Documento[], simples: boolean, socios: { tipo: TipoSocio | "" }[],
): Documento[] {
  const n = socios.length;
  const comSusep = socios.filter(s => s.tipo && s.tipo !== "sem_susep").length;
  const extras: Documento[] = [
    { tipo: "declaracao_isencoes", max: 1 },
    ...(simples ? [{ tipo: "declaracao_simples", max: 1 }] : []),
    ...(n ? [{ tipo: "socio_rg", max: 2 * n }, { tipo: "socio_cpf", max: n }] : []),
    ...(comSusep ? [{ tipo: "socio_susep", max: comSusep }] : []),
  ];
  const tipos = new Set(extras.map(d => d.tipo));
  return [...base.filter(d => !tipos.has(d.tipo)), ...extras].sort((a, b) => a.tipo.localeCompare(b.tipo));
}

export type SocioDoc = { ordem: number; nome: string; comSusep: boolean };

/** Um bloco de upload: documento da corretora ou de um sócio (pela ordem 1..10). */
export type Vaga = Documento & { chave: string; socio?: number; rotulo?: string };

/** Troca socio_rg/socio_cpf/socio_susep por uma vaga por sócio (a habilitação SUSEP só para
 * sócio com SUSEP ou responsável técnico). */
export function vagasDeDocumento(documentos: readonly Documento[], socios: readonly SocioDoc[]): Vaga[] {
  const vagas: Vaga[] = [];
  for (const d of documentos) {
    const max = SOCIO_DOCUMENTOS[d.tipo];
    if (max === undefined) { vagas.push({ ...d, chave: d.tipo }); continue; }
    for (const s of socios) {
      if (d.tipo === "socio_susep" && !s.comSusep) continue;
      vagas.push({ tipo: d.tipo, max, socio: s.ordem, chave: `${d.tipo}:${s.ordem}`, rotulo: s.nome || `Sócio ${s.ordem}` });
    }
  }
  return vagas;
}

/** Sócios para o upload: do formulário (cadastro) ou só a ordem (link completar). */
export function sociosParaDocumentos(socios: { nome?: string; tipo?: TipoSocio | "" }[]): SocioDoc[] {
  return socios.map((s, i) => ({ ordem: i + 1, nome: s.nome?.trim() || `Sócio ${i + 1}`, comSusep: Boolean(s.tipo && s.tipo !== "sem_susep") }));
}
