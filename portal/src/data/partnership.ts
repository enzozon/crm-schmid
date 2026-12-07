// Conteúdo da parceria. Tudo aqui sai do cadastro, dos guias ou da equipe; o que não tem fonte é [PREENCHER].
export const partnershipSteps = [
  { title: "Preencha os dados da corretora", description: "Razão social, CNPJ, SUSEP, telefone, e-mail e endereço." },
  { title: "Diga como a corretora trabalha", description: "Multicálculo, foco de atuação, produção do último ano e as seguradoras em que quer se cadastrar." },
  { title: "Anexe os documentos em PDF", description: "Com os dados e documentos, a Schmid encaminha o credenciamento nas seguradoras escolhidas. Retorno em [PREENCHER: prazo médio de retorno após o cadastro]." },
] as const;

export const partnershipBenefits = [
  { title: "Acesso a 14 seguradoras", description: "Zurich, Mapfre, Bradesco Seguros, Sompo, AXA, MetLife e outras. Você escolhe as de interesse no mesmo cadastro." },
  { title: "Ajuda para cotar e negociar", description: "A equipe tira dúvidas de produto, apoia cotações e negociações e orienta a aplicação de descontos." },
  { title: "Riscos especiais com análise dedicada", description: "Um especialista estuda a operação, identifica os riscos e consulta as seguradoras parceiras por cobertura." },
  { title: "Atendimento por carteira e seguradora", description: "Cada carteira e cada seguradora tem uma pessoa responsável na equipe, que você conhece pelo nome." },
] as const;

export const requiredDocuments = [
  "Comprovante de endereço",
  "Contrato social (última atualização)",
  "Cartão CNPJ",
  "Comprovante de dados bancários",
  "Inscrição municipal",
  "Documento do responsável técnico e dos sócios",
] as const;

export const cadastroInsurers = [
  "Bradesco", "Darwin", "Excelsior", "Ezze", "Justos", "Mapfre", "Pottencial",
  "Sompo", "Suhai", "Youse", "Zurich", "MetLife", "AXA",
] as const;

export const partnershipFaq = [
  { question: "Quem pode se cadastrar?", answer: "Corretoras de seguros com CNPJ e registro na SUSEP. Os dois números são pedidos na primeira etapa do cadastro." },
  { question: "Quais documentos preciso ter em mãos?", answer: `Todos em PDF: ${requiredDocuments.join(", ").toLowerCase()}. Documentos e declarações adicionais são opcionais.` },
  { question: "Em quais seguradoras posso pedir cadastro?", answer: `${cadastroInsurers.slice(0, -1).join(", ")} e ${cadastroInsurers.at(-1)}. Marque quantas quiser no mesmo formulário.` },
  { question: "Preciso usar um sistema de multicálculo?", answer: "Não. O cadastro pergunta se a corretora usa e qual, e “Não” é uma das respostas." },
  { question: "A parceria tem custo ou produção mínima?", answer: "[PREENCHER: custo da parceria e produção mínima exigida, se houver]" },
  { question: "Como os meus dados são usados?", answer: "Os dados e documentos do cadastro servem só para o credenciamento junto às seguradoras parceiras, conforme a LGPD (Lei nº 13.709/2018). O consentimento pode ser revogado a qualquer momento." },
] as const;
