import { describe, expect, it } from "vitest";
import robots from "./robots";
import sitemap from "./sitemap";
import { faqVitoria } from "@/data/assessoria-vitoria";

describe("SEO no domínio raiz", () => {
  it("sitemap e robots usam https://tschmid.com.br e incluem a página de Vitória", () => {
    const urls = sitemap().map(item => item.url);
    expect(urls.every(url => url.startsWith("https://tschmid.com.br"))).toBe(true);
    expect(urls).toContain("https://tschmid.com.br/assessoria-de-seguros-vitoria-es");
    expect(urls.some(url => url.includes("/cadastro"))).toBe(false);
    expect(robots()).toMatchObject({ sitemap: "https://tschmid.com.br/sitemap.xml", host: "https://tschmid.com.br" });
  });

  it("FAQ de Vitória não promete números além dos já publicados", () => {
    const texto = faqVitoria.map(f => `${f.question} ${f.answer}`).join(" ");
    expect(texto).toContain("1 dia útil");
    expect(texto.match(/\d+/g)?.filter(n => !["1", "1000", "1322", "29010", "935"].includes(n)) ?? []).toEqual([]);
  });
});
