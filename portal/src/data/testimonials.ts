// Modelos de depoimentos sem identificação real.
// Troque estes modelos por depoimentos reais autorizados pelas corretoras antes de marcar publicado: true.
export type Testimonial = {
  readonly id: string;
  readonly quote: string;
  readonly attribution: string;
  readonly publicado: boolean;
};

export const testimonials: readonly Testimonial[] = [
  {
    id: "modelo-vitoria",
    quote: "O credenciamento nas seguradoras ficou muito mais rápido com um único cadastro e acompanhamento próximo da equipe.",
    attribution: "Corretora parceira — Vitória/ES",
    publicado: false,
  },
  {
    id: "modelo-vila-velha",
    quote: "Ter contato direto com o especialista de cada seguradora agiliza cotações, negociações e o dia a dia da corretora.",
    attribution: "Corretora parceira — Vila Velha/ES",
    publicado: false,
  },
  {
    id: "modelo-serra",
    quote: "Nos casos de grandes riscos, o apoio técnico na análise da operação fez diferença para apresentar uma proposta segura ao cliente.",
    attribution: "Corretora parceira — Serra/ES",
    publicado: false,
  },
];

export function getPublishedTestimonials(items: readonly Testimonial[] = testimonials): readonly Testimonial[] {
  return items.filter(item => item.publicado);
}
