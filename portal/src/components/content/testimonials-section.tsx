import { SectionHeading } from "@/components/content/section-heading";
import { getPublishedTestimonials, testimonials, type Testimonial } from "@/data/testimonials";

// Só renderiza a seção quando houver ao menos um depoimento com publicado: true.
export function TestimonialsSection({ items = testimonials }: { items?: readonly Testimonial[] }) {
  const published = getPublishedTestimonials(items);
  if (published.length === 0) return null;

  return <section aria-labelledby="depoimentos" className="section border-t border-line">
    <div className="wrap">
      <SectionHeading id="depoimentos" title="O que dizem as corretoras parceiras" />
      <ul className="mt-12 grid gap-8 lg:grid-cols-3">
        {published.map(item => <li key={item.id} className="border-t-2 border-ink pt-6">
          <figure>
            <blockquote className="t-body text-ink">“{item.quote}”</blockquote>
            <figcaption className="mt-4 text-sm font-semibold text-muted">{item.attribution}</figcaption>
          </figure>
        </li>)}
      </ul>
    </div>
  </section>;
}
