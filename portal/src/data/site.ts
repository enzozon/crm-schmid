export const site = {
  name: "Schmid Assessoria de Seguros",
  shortName: "Schmid",
  url: "https://hero.tschmid.com.br",
  headline: "Assessoria de seguros para corretoras em Vitória (ES) e todo Brasil",
  description: "Assessoria de seguros para corretoras em Vitória (ES) e todo Brasil: acesso a 14 seguradoras, apoio comercial por carteira e suporte operacional.",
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

export const primaryCta = {
  label: "Cadastre sua corretora nas seguradoras parceiras",
  shortLabel: "Cadastrar minha corretora",
  href: "/cadastro",
} as const;

export const contactChannels = [
  { title: "Cadastro e parceria", email: "cadastro@tschmid.com.br", subject: "Cadastro e parceria - Schmid" },
  { title: "Cotações e outros segmentos", email: "cotacao@tschmid.com.br", subject: "Solicitação de cotação - Schmid" },
] as const;

export function mailto(email: string, subject: string, body?: string) {
  const params = new URLSearchParams({ subject, ...(body ? { body } : {}) });
  return `mailto:${email}?${params.toString()}`;
}
