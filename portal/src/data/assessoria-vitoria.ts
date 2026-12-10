// Página local /assessoria-de-seguros-vitoria-es: só fatos já publicados no site (seguradoras,
// endereço, prazo, condições e documentos). Nada de números, prêmios ou depoimentos novos.
import { cadastroInsurers, requiredDocuments } from "./partnership";
import { site } from "./site";

export const assessoriaVitoria = {
  path: "/assessoria-de-seguros-vitoria-es",
  title: "Assessoria de seguros em Vitória (ES) para corretoras",
  description:
    "Assessoria de seguros no Centro de Vitória (ES): a Schmid cadastra corretoras do Espírito Santo e de todo o Brasil em 14 seguradoras e apoia cotação, negociação e riscos especiais.",
} as const;

export const oQueFaz = [
  { title: "Credenciamento nas seguradoras", description: "A corretora preenche um cadastro só, escolhe as seguradoras de interesse e a Schmid encaminha o credenciamento em cada uma." },
  { title: "Apoio na cotação e na negociação", description: "A equipe comercial tira dúvidas de produto, ajuda a montar cotações e orienta a aplicação de descontos junto à seguradora." },
  { title: "Riscos especiais e grandes riscos", description: "Operações fora do padrão passam por um especialista, que estuda o risco e consulta as seguradoras parceiras por cobertura." },
  { title: "Atendimento por carteira", description: "Cada pessoa da equipe cuida de seguradoras e ramos específicos, e a corretora sabe pelo nome com quem está falando." },
] as const;

export const comoFunciona = [
  "Informe o CNPJ e a SUSEP da corretora: os dados públicos do CNPJ são preenchidos automaticamente.",
  "Conte como a corretora trabalha e marque as seguradoras em que quer se cadastrar.",
  "Anexe os documentos em PDF e aceite o termo de uso dos dados (LGPD).",
  "A equipe da Schmid confere o cadastro e retorna em até 1 dia útil.",
] as const;

export const faqVitoria = [
  {
    question: "O que faz uma assessoria de seguros?",
    answer: "Faz a ponte entre a corretora e as seguradoras: abre o cadastro da corretora nas companhias, apoia cotações e negociações e acompanha as demandas do dia a dia. A venda e o relacionamento com o cliente final continuam com a corretora.",
  },
  {
    question: "A Schmid só atende corretoras de Vitória?",
    answer: `Não. O escritório fica no Centro de Vitória (${site.address}), e a parceria vale para corretoras de todo o Espírito Santo e de outros estados. O cadastro é todo on-line.`,
  },
  {
    question: "Com quais seguradoras a Schmid trabalha?",
    answer: `${cadastroInsurers.slice(0, -1).join(", ")} e ${cadastroInsurers.at(-1)}, entre outras parceiras. No cadastro, a corretora marca as de interesse.`,
  },
  {
    question: "Quais documentos o cadastro pede?",
    answer: `Todos em PDF: ${requiredDocuments.join(", ").toLowerCase()}.`,
  },
  {
    question: "Quanto custa a parceria?",
    answer: "Não tem custo e não exige produção mínima da corretora.",
  },
  {
    question: "Em quanto tempo recebo retorno?",
    answer: "Depois do envio dos dados e documentos, a equipe da Schmid confere o cadastro e entra em contato em até 1 dia útil.",
  },
] as const;
