import { test as base, expect } from "@playwright/test";
import { iniciarServidorEstatico } from "./static-server";

const test = base.extend<object, { portalOrigin: string }>({
  portalOrigin: [
    async ({}, fornecer) => {
      const servidor = await iniciarServidorEstatico();
      try {
        await fornecer(servidor.baseURL);
      } finally {
        await servidor.fechar();
      }
    },
    { scope: "worker" },
  ],
  baseURL: async ({ portalOrigin }, fornecer) => {
    await fornecer(portalOrigin);
  },
});

test.describe("Componentes de efeito em produção e exclusão de /lab", () => {
  test("/lab não existe no build estático nem no sitemap.xml", async ({ page, portalOrigin }) => {
    const sitemapResp = await page.request.get(`${portalOrigin}/sitemap.xml`);
    expect(sitemapResp.ok()).toBe(true);
    const sitemapXml = await sitemapResp.text();
    expect(sitemapXml).not.toContain("/lab");

    const labResp = await page.request.get(`${portalOrigin}/lab`);
    expect(labResp.status()).toBe(404);
  });

  test("marquee pausa no foco e com movimento reduzido os efeitos ficam estáticos sem opacidade 0", async ({
    browser,
    portalOrigin,
  }) => {
    const ctxAnimado = await browser.newContext({
      colorScheme: "dark",
      viewport: { width: 1440, height: 900 },
    });
    const pageAnimada = await ctxAnimado.newPage();

    await pageAnimada.goto(portalOrigin, { waitUntil: "networkidle" });

    const marquee = pageAnimada.getByRole("region", { name: "Seguradoras parceiras da Schmid" });
    await expect(marquee).toHaveAttribute("data-marquee", "animado");
    await expect(marquee).toHaveAttribute("data-pausado", "false");

    const botaoBradesco = marquee.getByRole("button", { name: "Bradesco Seguros" }).first();
    await botaoBradesco.focus();
    await expect(marquee).toHaveAttribute("data-pausado", "true");

    await ctxAnimado.close();

    const ctxReduzido = await browser.newContext({
      colorScheme: "dark",
      reducedMotion: "reduce",
      viewport: { width: 1440, height: 900 },
    });
    const pageReduzida = await ctxReduzido.newPage();

    await pageReduzida.goto(portalOrigin, { waitUntil: "networkidle" });

    await expect(pageReduzida.locator('[data-marquee="estatico"]')).toHaveAttribute("data-pausado", "true");
    await expect(pageReduzida.locator('[data-contador="estatico"]').first()).toHaveText("650+");

    const opacidadesRevelar = await pageReduzida.evaluate(() =>
      Array.from(document.querySelectorAll("[data-revelar]")).map((el) =>
        Number(getComputedStyle(el).opacity),
      ),
    );
    expect(opacidadesRevelar.length).toBeGreaterThan(0);
    for (const opacidade of opacidadesRevelar) {
      expect(opacidade).toBe(1);
    }

    await ctxReduzido.close();
  });
});
