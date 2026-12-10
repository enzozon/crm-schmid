import { test as base, expect } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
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

const ROTAS_AXE = ["/", "/cadastro", "/sobre", "/contato", "/seguradoras", "/assessoria-de-seguros-vitoria-es"] as const;

test.describe("Polimento (Tarefa 6) — 390px, movimento reduzido, axe e conteúdo", () => {
  test("viewport 390px: home e cadastro não têm rolagem horizontal nos modos claro e escuro", async ({
    browser,
    portalOrigin,
  }) => {
    for (const colorScheme of ["light", "dark"] as const) {
      const context = await browser.newContext({
        colorScheme,
        hasTouch: true,
        isMobile: true,
        viewport: { width: 390, height: 844 },
      });
      const page = await context.newPage();
      await page.route("**/*", (route) => {
        if (route.request().url().startsWith(portalOrigin)) return route.continue();
        return route.abort();
      });

      for (const rota of ["/", "/cadastro"]) {
        await page.goto(`${portalOrigin}${rota}`, { waitUntil: "load" });
        const medidas = await page.evaluate(() => ({
          scrollWidth: document.documentElement.scrollWidth,
          clientWidth: document.documentElement.clientWidth,
        }));
        expect(
          medidas.scrollWidth,
          `Overflow horizontal em ${rota} (${colorScheme}): ${medidas.scrollWidth} > ${medidas.clientWidth}`,
        ).toBeLessThanOrEqual(medidas.clientWidth);
      }

      await context.close();
    }
  });

  test("movimento reduzido: títulos de todas as seções da home ficam visíveis imediatamente (sem opacity 0)", async ({
    browser,
    portalOrigin,
  }) => {
    const context = await browser.newContext({
      colorScheme: "dark",
      reducedMotion: "reduce",
      viewport: { width: 1440, height: 900 },
    });
    const page = await context.newPage();

    await page.goto(portalOrigin, { waitUntil: "load" });

    const titulosEsperados = [
      "hero-title",
      "demo-cadastro-titulo",
      "beneficios",
      "parceiras",
      "equipe",
      "numeros",
      "perguntas",
      "cta-final",
    ];

    for (const id of titulosEsperados) {
      const el = page.locator(`#${id}`);
      await expect(el, `Título #${id} precisa estar visível`).toBeVisible();
      const opacidade = await el.evaluate((node) => {
        let atual: HTMLElement | null = node as HTMLElement;
        let min = 1;
        while (atual) {
          min = Math.min(min, Number(getComputedStyle(atual).opacity));
          atual = atual.parentElement;
        }
        return min;
      });
      expect(opacidade, `Título #${id} ou ancestral ficou com opacity < 1`).toBe(1);
    }

    const revelarOpacidades = await page.evaluate(() =>
      Array.from(document.querySelectorAll("[data-revelar]")).map((el) =>
        Number(getComputedStyle(el).opacity),
      ),
    );
    expect(revelarOpacidades.length).toBeGreaterThan(0);
    for (const op of revelarOpacidades) {
      expect(op).toBe(1);
    }

    await context.close();
  });

  test("auditoria axe WCAG 2.2 AA passa sem violações em /, /cadastro, /sobre, /contato e /seguradoras (claro e escuro)", async ({
    browser,
    portalOrigin,
  }) => {
    for (const colorScheme of ["light", "dark"] as const) {
      const context = await browser.newContext({
        colorScheme,
        reducedMotion: "reduce",
        viewport: { width: 1440, height: 900 },
      });
      const page = await context.newPage();
      await page.route("**/*", (route) => {
        if (route.request().url().startsWith(portalOrigin)) return route.continue();
        return route.abort();
      });

      for (const rota of ROTAS_AXE) {
        await page.goto(`${portalOrigin}${rota}`, { waitUntil: "load" });
        const resultado = await new AxeBuilder({ page })
          .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"])
          .analyze();

        expect(
          resultado.violations,
          `Violações axe em ${rota} (${colorScheme}): ${resultado.violations.map((v) => `${v.id}: ${v.help}`).join("; ")}`,
        ).toEqual([]);
      }

      await context.close();
    }
  });

  test("conteúdo: sem [PREENCHER], política de privacidade e rodapé do PR #150 intactos", async ({
    browser,
    portalOrigin,
  }) => {
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();
    await page.route("**/*", (route) => {
      if (route.request().url().startsWith(portalOrigin)) return route.continue();
      return route.abort();
    });

    for (const rota of [...ROTAS_AXE, "/privacidade"]) {
      await page.goto(`${portalOrigin}${rota}`, { waitUntil: "load" });
      const texto = await page.evaluate(() => document.body.innerText);
      expect(texto, `Placeholder [PREENCHER] encontrado em ${rota}`).not.toMatch(/\[PREENCHER/i);
    }

    await page.goto(portalOrigin, { waitUntil: "load" });
    const footer = page.locator("footer");
    await expect(footer).toContainText("44.922.658/0001-26");
    await expect(footer).toContainText("Av. Jerônimo Monteiro, 1000");
    await expect(footer.getByRole("link", { name: /Instagram/i })).toBeVisible();
    await expect(footer.getByRole("link", { name: /LinkedIn/i })).toBeVisible();
    await expect(footer.getByRole("link", { name: "Política de privacidade" })).toHaveAttribute(
      "href",
      "/privacidade",
    );

    await page.goto(`${portalOrigin}/privacidade`, { waitUntil: "load" });
    await expect(page.getByRole("heading", { level: 1, name: "Política de privacidade" })).toBeVisible();
    await expect(page.locator("main")).toContainText("44.922.658/0001-26");
    await expect(page.locator("main")).toContainText("suporte@tschmid.com.br");
    await expect(page.locator("main")).toContainText("LGPD");

    await context.close();
  });
});
