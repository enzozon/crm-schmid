export const site = {
  name: "Schmid Assessoria de Seguros",
  shortName: "Schmid",
  url: "https://hero.tschmid.com.br",
  description: "Assessoria de seguros em Vitória (ES) para corretoras: acesso a 14 seguradoras, apoio comercial por carteira e suporte operacional.",
  streetAddress: "Avenida Jerônimo Monteiro, 1000, Centro",
  city: "Vitória",
  region: "ES",
  // [PREENCHER: perfis oficiais da Schmid (Instagram, LinkedIn) para o JSON-LD sameAs]
  sameAs: [] as string[],
  logo: { src: "/schmid-monograma.png", width: 384, height: 384 },
  location: "Vitória, Espírito Santo",
  address: "Avenida Jerônimo Monteiro, 1000, Centro, Vitória — ES",
  mapsUrl: "https://www.google.com/maps/search/?api=1&query=Avenida+Jer%C3%B4nimo+Monteiro%2C+1000%2C+Centro%2C+Vit%C3%B3ria%2C+ES",
  generalEmail: "cotacao@tschmid.com.br",
} as const;

export const navigation = [
  { label: "Para corretoras", short: "Corretoras", href: "/corretores" },
  { label: "Seguradoras", short: "Seguradoras", href: "/seguradoras" },
  { label: "Sobre nós", short: "Sobre", href: "/sobre" },
  { label: "Contato", short: "Contato", href: "/contato" },
] as const;

export const primaryCta = { label: "Quero ser parceira", href: "/cadastro" } as const;

export const strengths = [
  { number: "01", title: "Atendimento especializado", description: "Apoio atento às particularidades de cada demanda e de cada perfil." },
  { number: "02", title: "Agilidade operacional", description: "Comunicação objetiva para dar andamento às oportunidades com eficiência." },
  { number: "03", title: "Soluções para diferentes riscos", description: "Uma visão ampla dos segmentos para orientar conversas mais completas." },
] as const;

export const brokerBenefits = [
  { title: "Atendimento especializado", description: "Um ponto de apoio para analisar necessidades e encaminhar demandas de seguros." },
  { title: "Agilidade operacional", description: "Fluxos de comunicação claros para acompanhar cotações e solicitações." },
  { title: "Suporte personalizado", description: "Proximidade na rotina comercial e operacional do corretor parceiro." },
  { title: "Diversificação do portfólio", description: "Apoio para explorar oportunidades em diferentes segmentos de proteção." },
  { title: "Apoio em demandas de seguros", description: "Orientação durante as etapas de atendimento relacionadas à assessoria." },
] as const;

export const contactChannels = [
  { title: "Cadastro e parceria", email: "cadastro@tschmid.com.br", subject: "Cadastro e parceria - Schmid" },
  { title: "Cotações e outros segmentos", email: "cotacao@tschmid.com.br", subject: "Solicitação de cotação - Schmid" },
] as const;

export function mailto(email: string, subject: string, body?: string) {
  const params = new URLSearchParams({ subject, ...(body ? { body } : {}) });
  return `mailto:${email}?${params.toString()}`;
}
