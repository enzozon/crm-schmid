import { describe, expect, it } from "vitest";
import { partnershipFaq, partnershipSteps } from "./partnership";
import { site } from "./site";
import { commercialTeam, founder } from "./team";
import { getPublishedTestimonials, testimonials } from "./testimonials";

describe("conteúdo real do portal", () => {
  it("não mantém marcadores de preenchimento pendente e traz números, prazo e condições aprovados", () => {
    const textos = [
      founder.bio,
      ...partnershipSteps.map(s => `${s.title} ${s.description}`),
      ...partnershipFaq.map(f => `${f.question} ${f.answer}`),
      site.address,
      site.description,
    ];
    for (const texto of textos) {
      expect(texto).not.toMatch(/\[[A-Z]{4,}/);
    }

    expect(founder.bio).toContain("mais de 650 corretoras");
    expect(partnershipSteps.some(s => s.description.includes("1 dia útil"))).toBe(true);
    expect(partnershipFaq.some(f => f.answer === "Sem custo e sem produção mínima para a corretora.")).toBe(true);
  });

  it("traz contatos e seguradoras da equipe comercial e mantém Thiago Schmid sem contato direto", () => {
    expect(founder.name).toBe("Thiago Schmid");
    expect(founder.phone).toBeUndefined();
    expect(founder.whatsappUrl).toBeUndefined();
    expect(founder.email).toBeUndefined();
    expect(founder.insurers).toBeUndefined();

    const porNome = new Map(commercialTeam.map(m => [m.name, m]));

    expect(porNome.get("Lucas Lyrio")).toMatchObject({
      phone: "+55 27 99511-7780",
      whatsappUrl: "https://wa.me/5527995117780",
      email: "lucas.lyrio@tschmid.com.br",
      insurers: ["Bradesco", "Suhai", "EZZE"],
    });
    expect(porNome.get("Hevelyn Valério")).toMatchObject({
      phone: "+55 27 99949-2496",
      whatsappUrl: "https://wa.me/5527999492496",
      email: "hevelyn@tschmid.com.br",
      insurers: ["Zurich", "Mapfre", "Youse", "Justos"],
    });
    expect(porNome.get("Elder Cavassani")).toMatchObject({
      phone: "+55 27 99994-2824",
      whatsappUrl: "https://wa.me/5527999942824",
      email: "elder.cavassani@tschmid.com.br",
      insurers: ["AXA", "Excelsior", "EZZE", "Pottencial", "Sompo", "Zurich", "Darwin", "MetLife"],
    });
  });

  it("configura CNPJ, endereço, DPO e redes sociais oficiais", () => {
    expect(site.cnpj).toBe("44.922.658/0001-26");
    expect(site.address).toBe("Av. Jerônimo Monteiro, 1000 - Sl 1322 - Centro, Vitória - ES, 29010-935");
    expect(site.postalCode).toBe("29010-935");
    expect(site.dpoEmail).toBe("suporte@tschmid.com.br");
    expect(site.sameAs).toEqual([
      "https://www.instagram.com/schmidassessoria/",
      "https://www.linkedin.com/company/schmid-assessoria/",
    ]);
  });

  it("mantém 3 depoimentos modelo não publicados e só libera quando publicado: true", () => {
    expect(testimonials).toHaveLength(3);
    expect(testimonials.every(t => t.publicado === false)).toBe(true);
    expect(getPublishedTestimonials()).toEqual([]);

    const comUmPublicado = testimonials.map((t, i) => (i === 0 ? { ...t, publicado: true } : t));
    expect(getPublishedTestimonials(comUmPublicado)).toHaveLength(1);
  });
});
