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

test.describe("Home parte B — bento, vitrine da equipe e números", () => {
  test("vitrine da equipe funciona por teclado (Enter abre, Tab foca WhatsApp, Esc fecha) e Thiago não tem WhatsApp", async ({
    browser,
    portalOrigin,
  }) => {
    const context = await browser.newContext({
      colorScheme: "dark",
      viewport: { width: 1440, height: 900 },
    });
    const page = await context.newPage();

    await page.goto(portalOrigin, { waitUntil: "networkidle" });

    // Card do Lucas Lyrio: teclado (Enter -> revela detalhes e WhatsApp -> Tab -> Esc devolve foco)
    const cardLucas = page.locator('[data-equipe-card="Lucas Lyrio"]');
    await cardLucas.scrollIntoViewIfNeeded();
    const botaoLucas = cardLucas.getByRole("button");

    await expect(botaoLucas).toHaveAttribute("aria-expanded", "false");
    await botaoLucas.focus();
    await expect(botaoLucas).toBeFocused();

    await page.keyboard.press("Enter");
    await expect(botaoLucas).toHaveAttribute("aria-expanded", "true");
    await expect(cardLucas.locator('[data-equipe-detalhes="aberto"]')).toBeVisible();
    await expect(cardLucas).toContainText("Bradesco");
    await expect(cardLucas).toContainText("Suhai");
    await expect(cardLucas).toContainText("EZZE");

    const linkLucas = cardLucas.locator('a[data-whatsapp-equipe="Lucas Lyrio"]');
    await expect(linkLucas).toBeVisible();
    await expect(linkLucas).toContainText("Falar com Lucas");
    const hrefLucas = await linkLucas.getAttribute("href");
    expect(hrefLucas).toMatch(/^https:\/\/wa\.me\/5527995117780\?text=/);
    const msgLucas = decodeURIComponent(hrefLucas!.split("?text=")[1]!);
    expect(msgLucas).toContain("Olá, Lucas!");
    expect(msgLucas).not.toContain("Bradesco");

    // Tab a partir do botão do card deve focar o link de WhatsApp
    await page.keyboard.press("Tab");
    await expect(linkLucas).toBeFocused();

    // Escape fecha o card e devolve foco ao botão do card
    await page.keyboard.press("Escape");
    await expect(botaoLucas).toHaveAttribute("aria-expanded", "false");
    await expect(botaoLucas).toBeFocused();

    // Card do Thiago Schmid: abre e mostra bio, mas não possui link de WhatsApp
    const cardThiago = page.locator('[data-equipe-card="Thiago Schmid"]');
    const botaoThiago = cardThiago.getByRole("button");
    await botaoThiago.focus();
    await page.keyboard.press("Enter");
    await expect(botaoThiago).toHaveAttribute("aria-expanded", "true");
    await expect(cardThiago.locator('a[href*="wa.me"]')).toHaveCount(0);
    await expect(cardThiago.getByRole("link")).toHaveCount(0);

    await context.close();
  });

  test("vitrine da equipe funciona por toque/clique no celular 390px sem rolagem horizontal", async ({
    browser,
    portalOrigin,
  }) => {
    const context = await browser.newContext({
      colorScheme: "light",
      hasTouch: true,
      isMobile: true,
      viewport: { width: 390, height: 844 },
    });
    const page = await context.newPage();

    await page.goto(portalOrigin, { waitUntil: "networkidle" });

    const cardHevelyn = page.locator('[data-equipe-card="Hevelyn Valério"]');
    await cardHevelyn.scrollIntoViewIfNeeded();
    const botaoHevelyn = cardHevelyn.getByRole("button");

    await expect(botaoHevelyn).toHaveAttribute("aria-expanded", "false");
    await botaoHevelyn.tap();
    await expect(botaoHevelyn).toHaveAttribute("aria-expanded", "true");

    const linkHevelyn = cardHevelyn.locator('a[data-whatsapp-equipe="Hevelyn Valério"]');
    await expect(linkHevelyn).toBeVisible();
    await expect(linkHevelyn).toContainText("Falar com Hevelyn");
    await expect(cardHevelyn).toContainText("Zurich");
    await expect(cardHevelyn).toContainText("Mapfre");

    // Segundo toque recolhe o card
    await botaoHevelyn.tap();
    await expect(botaoHevelyn).toHaveAttribute("aria-expanded", "false");

    // Thiago sem WhatsApp no mobile também
    const cardThiago = page.locator('[data-equipe-card="Thiago Schmid"]');
    await cardThiago.scrollIntoViewIfNeeded();
    await cardThiago.getByRole("button").tap();
    await expect(cardThiago.locator('a[href*="wa.me"]')).toHaveCount(0);

    // Sem rolagem horizontal em 390px
    const largura = await page.evaluate(() => ({
      scrollWidth: document.documentElement.scrollWidth,
      clientWidth: document.documentElement.clientWidth,
    }));
    expect(largura.scrollWidth).toBeLessThanOrEqual(largura.clientWidth);

    await context.close();
  });

  test("bento tem 5 blocos com selo Ilustrativo, números mostram valores finais em movimento reduzido e depoimentos ficam ocultos", async ({
    browser,
    portalOrigin,
  }) => {
    const context = await browser.newContext({
      colorScheme: "light",
      reducedMotion: "reduce",
      viewport: { width: 1440, height: 900 },
    });
    const page = await context.newPage();

    await page.goto(portalOrigin, { waitUntil: "networkidle" });

    // 5 blocos no bento
    const secaoBeneficios = page.locator('section[aria-labelledby="beneficios"]');
    await expect(secaoBeneficios.locator("[data-beneficio]")).toHaveCount(5);
    expect(await secaoBeneficios.locator('[data-selo-ilustrativo="true"]').count()).toBeGreaterThanOrEqual(4);

    // Interação na simulação ilustrativa de seguradoras
    const botaoZurich = secaoBeneficios.getByRole("button", { name: "Zurich" });
    await expect(botaoZurich).toHaveAttribute("aria-pressed", "true");
    await botaoZurich.click();
    await expect(botaoZurich).toHaveAttribute("aria-pressed", "false");

    // Números com movimento reduzido: contadores estáticos exibindo valores finais imediatamente
    const secaoNumeros = page.locator('section[aria-labelledby="numeros"]');
    await expect(secaoNumeros).toBeVisible();
    await expect(secaoNumeros.locator('[data-contador="estatico"]')).toHaveCount(3);
    await expect(secaoNumeros).toContainText("650+");
    await expect(secaoNumeros).toContainText("14");
    await expect(secaoNumeros).toContainText("1 dia útil");

    // Todos os títulos das novas seções visíveis com opacity 1 (nada preso em opacity 0)
    const opacidades = await page.evaluate(() => {
      const ids = ["beneficios", "equipe", "numeros", "perguntas", "cta-final"];
      return ids.map((id) => {
        const el = document.getElementById(id);
        return el ? Number(getComputedStyle(el).opacity) : -1;
      });
    });
    expect(opacidades).toEqual([1, 1, 1, 1, 1]);

    // Depoimentos permanecem como placeholder oculto
    await expect(page.locator("#depoimentos")).toHaveCount(0);

    // Nenhum storage/cookie gravado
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
});
