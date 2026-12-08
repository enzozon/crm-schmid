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

test.describe("Home parte A — abertura, demonstração e seguradoras", () => {
  test("teclado no marquee abre o painel Radix com foco preso, Esc fecha e devolve o foco", async ({
    browser,
    portalOrigin,
  }) => {
    const context = await browser.newContext({
      colorScheme: "dark",
      viewport: { width: 1440, height: 900 },
    });
    const page = await context.newPage();

    await page.goto(portalOrigin, { waitUntil: "networkidle" });

    const regiao = page.getByRole("region", { name: "Seguradoras parceiras da Schmid" });
    await expect(regiao).toBeVisible();

    const botaoBradesco = regiao.getByRole("button", { name: "Bradesco Seguros" }).first();
    await botaoBradesco.focus();
    await expect(regiao).toHaveAttribute("data-pausado", "true");
    await expect(botaoBradesco).toBeFocused();

    // Enter abre o diálogo Radix
    await page.keyboard.press("Enter");
    const dialogo = page.getByRole("dialog");
    await expect(dialogo).toBeVisible();
    await expect(dialogo.getByRole("heading", { name: "Bradesco Seguros" })).toBeVisible();

    // O foco fica preso dentro do diálogo ao apertar Tab
    await page.keyboard.press("Tab");
    const focoDentro = await page.evaluate(() => {
      const d = document.querySelector('[role="dialog"]');
      return Boolean(d && d.contains(document.activeElement));
    });
    expect(focoDentro).toBe(true);

    // Esc fecha o painel e devolve o foco ao botão do marquee
    await page.keyboard.press("Escape");
    await expect(dialogo).toBeHidden();
    await expect(botaoBradesco).toBeFocused();

    await context.close();
  });

  test("painel da Bradesco traz WhatsApp do Lucas codificado, oculta ramos (validado: false) e respeita regra de especialistas", async ({
    browser,
    portalOrigin,
  }) => {
    const context = await browser.newContext({
      colorScheme: "light",
      viewport: { width: 1440, height: 900 },
    });
    const page = await context.newPage();

    await page.goto(portalOrigin, { waitUntil: "networkidle" });

    const regiao = page.getByRole("region", { name: "Seguradoras parceiras da Schmid" });

    async function abrirSeguradora(nome: string) {
      const botao = regiao.getByRole("button", { name: nome }).first();
      await botao.focus();
      await expect(regiao).toHaveAttribute("data-pausado", "true");
      await botao.press("Enter");
    }

    // 1. Bradesco -> pausa no hover e abre por clique real + Lucas Lyrio + WhatsApp codificado + ramos ocultos
    await regiao.hover();
    await expect(regiao).toHaveAttribute("data-pausado", "true");
    await regiao.getByRole("button", { name: "Bradesco Seguros" }).first().click();
    const dialogo = page.getByRole("dialog");
    await expect(dialogo).toBeVisible();
    await expect(dialogo.getByText("Lucas Lyrio")).toBeVisible();

    const linkLucas = dialogo.locator('a[data-whatsapp-especialista="Lucas Lyrio"]');
    await expect(linkLucas).toBeVisible();
    const hrefEsperado = `https://wa.me/5527995117780?text=${encodeURIComponent(
      "Olá, Lucas! Vim pelo site da Schmid e quero saber sobre a Bradesco.",
    )}`;
    await expect(linkLucas).toHaveAttribute("href", hrefEsperado);

    // Ramos e "para cotar" permanecem ocultos enquanto validado === false
    await expect(dialogo.locator("[data-painel-ramos]")).toHaveCount(0);
    await expect(dialogo.getByText("Ramos fortes")).toHaveCount(0);
    await expect(dialogo.getByText("O que separar para cotar")).toHaveCount(0);

    await page.keyboard.press("Escape");
    await expect(dialogo).toBeHidden();

    // 2. Zurich -> duas pessoas (Hevelyn e Elder)
    await abrirSeguradora("Zurich");
    await expect(dialogo).toBeVisible();
    await expect(dialogo.getByText("Hevelyn Valério")).toBeVisible();
    await expect(dialogo.getByText("Elder Cavassani")).toBeVisible();
    await expect(dialogo.locator("[data-painel-ramos]")).toHaveCount(0);
    await page.keyboard.press("Escape");
    await expect(dialogo).toBeHidden();

    // 3. EZZE -> duas pessoas (Lucas e Elder)
    await abrirSeguradora("Ezze Seguros");
    await expect(dialogo).toBeVisible();
    await expect(dialogo.getByText("Lucas Lyrio")).toBeVisible();
    await expect(dialogo.getByText("Elder Cavassani")).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(dialogo).toBeHidden();

    // 4. Swiss Re -> Elder Cavassani
    await abrirSeguradora("Swiss Re");
    await expect(dialogo).toBeVisible();
    await expect(dialogo.getByText("Elder Cavassani")).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(dialogo).toBeHidden();

    await context.close();
  });

  test("abertura e faixa ficam escuras nos dois modos, demo mostra CNPJ fictício com selo Ilustrativo e movimento reduzido usa rede estática", async ({
    browser,
    portalOrigin,
  }) => {
    // Modo claro + movimento reduzido
    const ctxReduzido = await browser.newContext({
      colorScheme: "light",
      reducedMotion: "reduce",
      viewport: { width: 1440, height: 900 },
    });
    const page = await ctxReduzido.newPage();

    await page.goto(portalOrigin, { waitUntil: "networkidle" });

    // h1 real + CTA completo
    const h1 = page.locator("h1#hero-title");
    await expect(h1).toBeVisible();
    await expect(h1).toContainText("Vitória (ES) e todo Brasil");
    await expect(
      page.locator('section[aria-labelledby="hero-title"] a[href="/cadastro"]'),
    ).toContainText("Cadastre sua corretora nas seguradoras parceiras");

    // Abertura e faixa permanecem escuras mesmo no modo claro
    const fundos = await page.evaluate(() => ({
      body: getComputedStyle(document.body).backgroundColor,
      hero: getComputedStyle(document.querySelector('section[aria-labelledby="hero-title"]')!)
        .backgroundColor,
      faixa: getComputedStyle(document.querySelector('section[aria-labelledby="parceiras"]')!)
        .backgroundColor,
    }));
    expect(fundos.body).toBe("rgb(250, 251, 253)");
    expect(fundos.hero).toBe("rgb(10, 14, 23)");
    expect(fundos.faixa).toBe("rgb(10, 14, 23)");

    // Rede viva em versão estática com movimento reduzido e chips clicáveis
    const rede = page.locator("[data-rede-viva]");
    await expect(rede).toHaveAttribute("data-rede-viva", "estatica");
    await expect(rede.locator("canvas")).toHaveCount(0);
    await expect(rede.locator("button[data-seguradora-chip]")).toHaveCount(14);

    // Clicar em um chip no modo estático abre o mesmo painel Radix da faixa
    const chipSwiss = rede.locator('button[data-seguradora-chip="swissRe"]');
    await chipSwiss.click();
    const dialogoEstatico = page.getByRole("dialog");
    await expect(dialogoEstatico).toBeVisible();
    await expect(dialogoEstatico.getByRole("heading", { name: "Swiss Re" })).toBeVisible();
    await expect(dialogoEstatico.getByText("Elder Cavassani")).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(dialogoEstatico).toBeHidden();
    await expect(chipSwiss).toBeFocused();

    // Demonstração do cadastro: CNPJ fictício completo e selo Ilustrativo
    const demo = page.locator("[data-demo-cadastro]");
    await expect(demo).toBeVisible();
    await expect(demo).toContainText("12.345.678/0001-95");
    await expect(demo.locator('[data-selo-ilustrativo="true"]')).toHaveText("Ilustrativo");

    // Sem storage/cookies indevidos
    const storage = await page.evaluate(() => ({
      local: Object.entries(window.localStorage),
      session: Object.entries(window.sessionStorage),
      cookie: document.cookie,
    }));
    expect(storage.local).toEqual([]);
    expect(storage.session).toEqual([]);
    expect(storage.cookie).toBe("");

    await ctxReduzido.close();

    // Mobile 390px com toque (ponteiro grosso): rede estática e sem rolagem horizontal
    const ctxMobile = await browser.newContext({
      colorScheme: "dark",
      hasTouch: true,
      isMobile: true,
      viewport: { width: 390, height: 844 },
    });
    const pageMobile = await ctxMobile.newPage();
    await pageMobile.goto(portalOrigin, { waitUntil: "networkidle" });

    await expect(pageMobile.locator("[data-rede-viva]")).toHaveAttribute(
      "data-rede-viva",
      "estatica",
    );
    const largura390 = await pageMobile.evaluate(() => ({
      scrollWidth: document.documentElement.scrollWidth,
      clientWidth: document.documentElement.clientWidth,
    }));
    expect(largura390.scrollWidth).toBeLessThanOrEqual(largura390.clientWidth);

    await ctxMobile.close();
  });

  test("constelação animada da abertura: teclado nas logos mostra especialista, abre painel Radix e devolve foco", async ({
    browser,
    portalOrigin,
  }) => {
    const context = await browser.newContext({
      colorScheme: "dark",
      viewport: { width: 1440, height: 900 },
    });
    const page = await context.newPage();

    await page.goto(portalOrigin, { waitUntil: "networkidle" });

    const rede = page.locator("[data-rede-viva]");
    await expect(rede).toHaveAttribute("data-rede-viva", "animada");
    await expect(rede.locator("canvas")).toHaveCount(1);
    await expect(rede.locator("button[data-seguradora-chip]")).toHaveCount(14);

    // Foco por teclado na Bradesco destaca nome + especialista (Lucas Lyrio)
    const chipBradesco = rede.locator('button[data-seguradora-chip="bradesco"]');
    await chipBradesco.focus();
    await expect(chipBradesco).toBeFocused();

    const status = rede.locator("[data-constelacao-status]");
    await expect(status).toContainText("Bradesco Seguros");
    await expect(status).toContainText("Lucas Lyrio");

    // Enter abre o painel Radix, Tab mantém foco preso e Escape fecha devolvendo o foco
    await page.keyboard.press("Enter");
    const dialogo = page.getByRole("dialog");
    await expect(dialogo).toBeVisible();
    await expect(dialogo.getByRole("heading", { name: "Bradesco Seguros" })).toBeVisible();
    await expect(dialogo.getByText("Lucas Lyrio")).toBeVisible();

    await page.keyboard.press("Tab");
    const focoDentro = await page.evaluate(() => {
      const d = document.querySelector('[role="dialog"]');
      return Boolean(d && d.contains(document.activeElement));
    });
    expect(focoDentro).toBe(true);

    await page.keyboard.press("Escape");
    await expect(dialogo).toBeHidden();
    await expect(chipBradesco).toBeFocused();

    // Foco na Zurich mostra os dois especialistas (Hevelyn e Elder)
    const chipZurich = rede.locator('button[data-seguradora-chip="zurich"]');
    await chipZurich.focus();
    await expect(status).toContainText("Zurich");
    await expect(status).toContainText("Hevelyn Valério");
    await expect(status).toContainText("Elder Cavassani");

    await context.close();
  });
});
