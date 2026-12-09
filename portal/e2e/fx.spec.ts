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

  test("sem JS (javaScriptEnabled: false): home mostra títulos e conteúdo do bento, da equipe e dos números", async ({
    browser,
    portalOrigin,
  }) => {
    const context = await browser.newContext({
      javaScriptEnabled: false,
      colorScheme: "dark",
      viewport: { width: 1440, height: 900 },
    });
    const page = await context.newPage();

    await page.goto(portalOrigin, { waitUntil: "domcontentloaded" });

    // Títulos principais visíveis sem JS
    await expect(page.locator("#hero-title")).toBeVisible();
    await expect(page.locator("#beneficios")).toBeVisible();
    await expect(page.locator("#equipe")).toBeVisible();
    await expect(page.locator("#numeros")).toBeVisible();

    // Nenhum bloco Revelar sai oculto no HTML estático
    const opacidadesRevelar = await page
      .locator("[data-revelar]")
      .evaluateAll((els) => els.map((el) => Number(getComputedStyle(el).opacity)));
    expect(opacidadesRevelar.length).toBeGreaterThan(0);
    for (const opacidade of opacidadesRevelar) {
      expect(opacidade).toBe(1);
    }

    // Bento de benefícios: títulos e textos dos blocos (incluindo os envolvidos por Revelar)
    const secaoBeneficios = page.locator('section[aria-labelledby="beneficios"]');
    await expect(secaoBeneficios).toContainText("O que a corretora ganha com a Schmid");
    await expect(secaoBeneficios.getByText("Acesso às 14 seguradoras")).toBeVisible();
    await expect(secaoBeneficios.getByText("Cotação assistida")).toBeVisible();
    await expect(secaoBeneficios.getByText("Análise corporate")).toBeVisible();
    await expect(secaoBeneficios.getByText("Condições da parceria")).toBeVisible();
    await expect(secaoBeneficios.getByText("Andamento do cadastro")).toBeVisible();

    // Vitrine da equipe: título e retratos/nomes visíveis sem JS
    const secaoEquipe = page.locator('section[aria-labelledby="equipe"]');
    await expect(secaoEquipe).toContainText("Fale com seu especialista");
    for (const nome of ["Thiago Schmid", "Hevelyn Valério", "Lucas Lyrio", "Elder Cavassani"]) {
      await expect(secaoEquipe.getByRole("heading", { name: nome })).toBeVisible();
    }

    // Números: título, rótulos e valores finais do Contador (650+, 14, 1 dia útil) visíveis sem JS
    const secaoNumeros = page.locator('section[aria-labelledby="numeros"]');
    await expect(secaoNumeros).toContainText("Números da operação Schmid");
    await expect(secaoNumeros.getByText("Corretoras na rede")).toBeVisible();
    await expect(secaoNumeros.getByText("650+")).toBeVisible();
    await expect(secaoNumeros.getByText("14", { exact: true })).toBeVisible();
    await expect(secaoNumeros.getByText("1 dia útil")).toBeVisible();

    // Constelação estática e marquee também ficam visíveis sem JS
    await expect(
      page.locator('[data-rede-viva="estatica"] button[data-seguradora-chip]').first(),
    ).toBeVisible();
    await expect(
      page.getByRole("region", { name: "Seguradoras parceiras da Schmid" }),
    ).toBeVisible();

    await context.close();
  });

  test("se o bundle JS falhar ao carregar, conteúdo de Revelar e Contador continua visível", async ({
    browser,
    portalOrigin,
  }) => {
    const context = await browser.newContext({
      colorScheme: "dark",
      viewport: { width: 1440, height: 900 },
    });
    const page = await context.newPage();

    await page.route("**/_next/static/**/*.js", (route) => route.abort());
    await page.goto(portalOrigin, { waitUntil: "domcontentloaded" });

    const opacidadesRevelar = await page
      .locator("[data-revelar]")
      .evaluateAll((els) => els.map((el) => Number(getComputedStyle(el).opacity)));
    expect(opacidadesRevelar.length).toBeGreaterThan(0);
    for (const opacidade of opacidadesRevelar) {
      expect(opacidade).toBe(1);
    }

    await expect(page.locator('section[aria-labelledby="beneficios"]').getByText("Cotação assistida")).toBeVisible();
    await expect(page.locator('section[aria-labelledby="equipe"]').getByRole("heading", { name: "Lucas Lyrio" })).toBeVisible();
    await expect(page.locator('section[aria-labelledby="numeros"]').getByText("650+")).toBeVisible();

    await context.close();
  });
});
