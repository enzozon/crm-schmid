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

test.describe("Componentes de efeito (/lab)", () => {
  test("/lab tem noindex, fica fora do sitemap e não gera rolagem horizontal em 1440 e 390", async ({
    browser,
    portalOrigin,
  }) => {
    const context = await browser.newContext({ colorScheme: "dark", viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();

    const sitemapResp = await page.request.get(`${portalOrigin}/sitemap.xml`);
    expect(sitemapResp.ok()).toBe(true);
    const sitemapXml = await sitemapResp.text();
    expect(sitemapXml).not.toContain("/lab");

    await page.goto(`${portalOrigin}/lab`, { waitUntil: "networkidle" });
    await expect(page.locator("html")).toHaveAttribute("data-tema", "escuro");
    await expect(page.locator('meta[name="robots"]')).toHaveAttribute("content", /noindex/i);

    const largura1440 = await page.evaluate(() => ({
      scrollWidth: document.documentElement.scrollWidth,
      clientWidth: document.documentElement.clientWidth,
    }));
    expect(largura1440.scrollWidth).toBeLessThanOrEqual(largura1440.clientWidth);

    await page.setViewportSize({ width: 390, height: 844 });
    const largura390 = await page.evaluate(() => ({
      scrollWidth: document.documentElement.scrollWidth,
      clientWidth: document.documentElement.clientWidth,
    }));
    expect(largura390.scrollWidth).toBeLessThanOrEqual(largura390.clientWidth);

    const storage = await page.evaluate(() => ({
      local: Object.entries(window.localStorage),
      session: Object.entries(window.sessionStorage),
      cookie: document.cookie,
    }));
    expect(storage.local).toEqual([]);
    expect(storage.session).toEqual([]);
    expect(storage.cookie).toBe("");

    await context.close();
  });

  test("marquee pausa no foco, itens são botões acessíveis e BorderBeam alterna estado", async ({
    browser,
    portalOrigin,
  }) => {
    const context = await browser.newContext({ colorScheme: "dark", viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();

    await page.goto(`${portalOrigin}/lab`, { waitUntil: "networkidle" });

    const marquee = page.getByRole("region", { name: "Seguradoras parceiras em demonstração" });
    await expect(marquee).toHaveAttribute("data-marquee", "animado");
    await expect(marquee).toHaveAttribute("data-pausado", "false");

    const botaoBradesco = marquee.getByRole("button", { name: "Bradesco Seguros" }).first();
    await botaoBradesco.focus();
    await expect(marquee).toHaveAttribute("data-pausado", "true");

    await botaoBradesco.press("Enter");
    await expect(page.getByText("Selecionada: Bradesco Seguros")).toBeVisible();

    const botaoBeam = page.getByRole("button", { name: /BorderBeam/i });
    await expect(botaoBeam).toHaveAttribute("aria-pressed", "true");
    await botaoBeam.click();
    await expect(botaoBeam).toHaveAttribute("aria-pressed", "false");

    await context.close();
  });

  test("com prefers-reduced-motion, Contador mostra 650+ direto e nenhum Revelar fica com opacidade 0", async ({
    browser,
    portalOrigin,
  }) => {
    const context = await browser.newContext({
      colorScheme: "dark",
      reducedMotion: "reduce",
      viewport: { width: 1440, height: 900 },
    });
    const page = await context.newPage();

    await page.goto(`${portalOrigin}/lab`, { waitUntil: "networkidle" });

    await expect(page.locator("[data-estado-reduzido]")).toHaveAttribute("data-estado-reduzido", "sim");
    await expect(page.locator('[data-contador="estatico"]').first()).toHaveText("650+");
    await expect(page.locator('[data-marquee="estatico"]')).toHaveAttribute("data-pausado", "true");
    await expect(page.locator('[data-beam="estatico"]').first()).toBeVisible();

    const opacidadesRevelar = await page.evaluate(() =>
      Array.from(document.querySelectorAll("[data-revelar]")).map((el) =>
        Number(getComputedStyle(el).opacity),
      ),
    );
    expect(opacidadesRevelar.length).toBeGreaterThan(0);
    for (const opacidade of opacidadesRevelar) {
      expect(opacidade).toBe(1);
    }

    await context.close();
  });
});
