import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { commercialTeam, founder } from "../../data/team";

vi.mock("next/link", () => ({
  default: ({ href, children, ...props }: { href: string; children: ReactNode }) => (
    <a href={href} {...props}>
      {children}
    </a>
  ),
}));

vi.mock("next/image", () => ({
  default: ({
    src,
    alt,
    className,
  }: {
    src: string;
    alt: string;
    className?: string;
    fill?: boolean;
    sizes?: string;
    loading?: string;
  }) => (
    // eslint-disable-next-line @next/next/no-img-element
    <img src={src} alt={alt} className={className} />
  ),
}));

vi.mock("@/lib/utils", async () => import("../../lib/utils"));
vi.mock("@/data/site", async () => import("../../data/site"));
vi.mock("@/data/team", async () => import("../../data/team"));
vi.mock("@/data/testimonials", async () => import("../../data/testimonials"));
vi.mock("@/data/seguradoras-ramos", async () => import("../../data/seguradoras-ramos"));
vi.mock("@/components/content/section-heading", async () => import("../content/section-heading"));
vi.mock("@/components/fx/usar-movimento", async () => import("../fx/usar-movimento"));
vi.mock("@/components/fx/border-beam", async () => import("../fx/border-beam"));
vi.mock("@/components/fx/spotlight-card", async () => import("../fx/spotlight-card"));
vi.mock("@/components/fx/bento", async () => import("../fx/bento"));
vi.mock("@/components/fx/contador", async () => import("../fx/contador"));
vi.mock("@/components/fx/revelar", async () => import("../fx/revelar"));

const { BentoBeneficios } = await import("./bento-beneficios");
const { VitrineEquipe, linkWhatsappEquipe } = await import("./vitrine-equipe");
const { Numeros } = await import("./numeros");
const { TestimonialsSection } = await import("../content/testimonials-section");

describe("Home Parte B (bento, vitrine da equipe, números e depoimentos)", () => {
  it("renderiza o bento de benefícios com 5 blocos e selo Ilustrativo nas simulações", () => {
    const html = renderToStaticMarkup(<BentoBeneficios />);

    expect(html).toContain("O que a corretora ganha com a Schmid");
    expect(html).toContain('data-beneficio="seguradoras"');
    expect(html).toContain('data-beneficio="negociacao"');
    expect(html).toContain('data-beneficio="riscos-especiais"');
    expect(html).toContain('data-beneficio="sem-custo"');
    expect(html).toContain('data-beneficio="retorno"');

    expect(html).toContain("Acesso às 14 seguradoras");
    expect(html).toContain("Ajuda para cotar e negociar");
    expect(html).toContain("Riscos especiais com análise dedicada");
    expect(html).toContain("Sem custo e sem produção mínima");
    expect(html).toContain("Retorno em 1 dia útil");
    expect(html).toContain('data-selo-ilustrativo="true"');
    expect(html.match(/aria-pressed="true"/g)?.length).toBe(4);
  });

  it("gera WhatsApp sem nome de seguradora para especialistas e retorna null para Thiago Schmid", () => {
    expect(linkWhatsappEquipe(founder)).toBeNull();

    for (const pessoa of commercialTeam) {
      const href = linkWhatsappEquipe(pessoa);
      expect(href).toMatch(/^https:\/\/wa\.me\/55\d+\?text=/);
      const decodificado = decodeURIComponent(href!.split("?text=")[1]!);
      expect(decodificado).toContain("Vim pelo site da Schmid");
      for (const seg of pessoa.insurers ?? []) {
        expect(decodificado).not.toContain(seg);
      }
    }
  });

  it("renderiza a vitrine da equipe com fotos reais, controles acessíveis e sem WhatsApp para o Thiago", () => {
    const html = renderToStaticMarkup(<VitrineEquipe />);

    expect(html).toContain("Thiago Schmid");
    expect(html).toContain("/about/thiago-schmid.webp");
    expect(html).not.toContain('data-whatsapp-equipe="Thiago Schmid"');
    expect(html).not.toContain("Falar com Thiago");

    for (const pessoa of commercialTeam) {
      const primeiroNome = pessoa.name.split(" ")[0];
      expect(html).toContain(pessoa.name);
      expect(html).toContain(pessoa.photo.src);
      expect(html).toContain(`data-whatsapp-equipe="${pessoa.name}"`);
      expect(html).toContain(`Falar com ${primeiroNome}`);
    }

    // Cada card possui controle aria-expanded fora do link de WhatsApp
    expect(html.match(/aria-expanded="false"/g)?.length).toBe(4);
  });

  it("renderiza os números factuais da operação usando Contador (650+, 14 e 1 dia útil)", () => {
    const html = renderToStaticMarkup(<Numeros />);

    expect(html).toContain("Números da operação Schmid");
    expect(html).toContain("650+");
    expect(html).toContain(">14<");
    expect(html).toContain("1 dia útil");
    expect(html).toContain("Vitória (ES)");
    expect(html).toContain("data-contador=");
  });

  it("não emite opacity:0 no HTML estático de bento, equipe nem números (conteúdo visível sem JS)", () => {
    for (const html of [
      renderToStaticMarkup(<BentoBeneficios />),
      renderToStaticMarkup(<VitrineEquipe />),
      renderToStaticMarkup(<Numeros />),
    ]) {
      expect(html).not.toContain("opacity:0");
      expect(html).not.toContain('data-revelar-estado="aguardando"');
    }
  });

  it("mantém a seção de depoimentos oculta como placeholder enquanto não houver publicados", () => {
    const html = renderToStaticMarkup(<TestimonialsSection />);
    expect(html).toBe("");
  });
});
