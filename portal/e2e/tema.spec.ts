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

test.describe("Tema claro/escuro, sem flash e tipografia final", () => {
  test("com colorScheme dark, html[data-tema=escuro] é aplicado antes da pintura sem gravar storage", async ({
    browser,
    portalOrigin,
  }) => {
    const context = await browser.newContext({ colorScheme: "dark" });
    const page = await context.newPage();

    await page.addInitScript(() => {
      const valores: string[] = [];
      (window as unknown as { __temasObservados: string[] }).__temasObservados = valores;
      const obs = new MutationObserver(() => {
        const atual = document.documentElement?.getAttribute("data-tema");
        if (atual && valores[valores.length - 1] !== atual) valores.push(atual);
      });
      obs.observe(document, {
        childList: true,
        subtree: true,
        attributes: true,
        attributeFilter: ["data-tema"],
      });
    });

    await page.goto(portalOrigin, { waitUntil: "domcontentloaded" });
    const estadoImediato = await page.evaluate(() => ({
      tema: document.documentElement.getAttribute("data-tema"),
      fundo: getComputedStyle(document.body).backgroundColor,
      observados: (window as unknown as { __temasObservados: string[] }).__temasObservados,
    }));
    expect(estadoImediato.tema).toBe("escuro");
    expect(estadoImediato.fundo).toBe("rgb(10, 14, 23)");
    expect(estadoImediato.observados).not.toContain("claro");

    const botaoTema = page.getByRole("button", { name: "Ativar modo claro" });
    await expect(botaoTema).toBeVisible();
    await expect(botaoTema).toHaveAttribute("aria-pressed", "true");

    const storage = await page.evaluate(() => ({
      local: Object.entries(window.localStorage),
      session: Object.entries(window.sessionStorage),
      cookie: document.cookie,
    }));
    expect(storage.local).toEqual([]);
    expect(storage.session).toEqual([]);
    expect(storage.cookie).toBe("");
    expect(await context.cookies()).toEqual([]);

    await context.close();
  });

  test("clicar no botão de tema grava apenas a chave 'tema' no localStorage e persiste ao recarregar", async ({
    browser,
    portalOrigin,
  }) => {
    const context = await browser.newContext({ colorScheme: "light" });
    const page = await context.newPage();

    await page.goto(portalOrigin);
    await expect(page.locator("html")).toHaveAttribute("data-tema", "claro");

    const botaoAtivarEscuro = page.getByRole("button", { name: "Ativar modo escuro" });
    await expect(botaoAtivarEscuro).toBeVisible();
    await expect(botaoAtivarEscuro).toHaveAttribute("aria-pressed", "false");

    await botaoAtivarEscuro.click();

    await expect(page.locator("html")).toHaveAttribute("data-tema", "escuro");
    const botaoAtivarClaro = page.getByRole("button", { name: "Ativar modo claro" });
    await expect(botaoAtivarClaro).toHaveAttribute("aria-pressed", "true");

    const aposEscuro = await page.evaluate(() => ({
      local: Object.entries(window.localStorage),
      session: Object.entries(window.sessionStorage),
      cookie: document.cookie,
    }));
    expect(aposEscuro.local).toEqual([["tema", "escuro"]]);
    expect(aposEscuro.session).toEqual([]);
    expect(aposEscuro.cookie).toBe("");
    expect(await context.cookies()).toEqual([]);

    await page.reload({ waitUntil: "domcontentloaded" });
    await expect(page.locator("html")).toHaveAttribute("data-tema", "escuro");

    await page.getByRole("button", { name: "Ativar modo claro" }).click();
    await expect(page.locator("html")).toHaveAttribute("data-tema", "claro");

    const aposClaro = await page.evaluate(() => Object.entries(window.localStorage));
    expect(aposClaro).toEqual([["tema", "claro"]]);

    await context.close();
  });

  test(".secao-escura permanece escura no modo claro e usa Bricolage Grotesque com Public Sans no corpo (ignorando ?fonte=)", async ({
    browser,
    portalOrigin,
  }) => {
    const context = await browser.newContext({ colorScheme: "light" });
    const page = await context.newPage();

    await page.goto(`${portalOrigin}/`);
    await expect(page.locator("html")).toHaveAttribute("data-tema", "claro");
    await expect(page.locator("html")).not.toHaveAttribute("data-fonte", /.+/);

    const estilos = await page.evaluate(() => ({
      bodyBg: getComputedStyle(document.body).backgroundColor,
      footerBg: getComputedStyle(document.querySelector("footer.secao-escura")!).backgroundColor,
      h1Font: getComputedStyle(document.querySelector("h1")!).fontFamily,
      bodyFont: getComputedStyle(document.body).fontFamily,
    }));
    expect(estilos.bodyBg).toBe("rgb(250, 251, 253)");
    expect(estilos.footerBg).toBe("rgb(10, 14, 23)");
    expect(estilos.h1Font.toLowerCase()).toContain("bricolage grotesque");
    expect(estilos.bodyFont.toLowerCase()).toContain("public sans");

    await page.goto(`${portalOrigin}/?fonte=b`);
    await expect(page.locator("html")).not.toHaveAttribute("data-fonte", /.+/);

    const estilosComQuery = await page.evaluate(() => ({
      h1Font: getComputedStyle(document.querySelector("h1")!).fontFamily,
      bodyFont: getComputedStyle(document.body).fontFamily,
      local: Object.entries(window.localStorage),
    }));
    expect(estilosComQuery.h1Font).toBe(estilos.h1Font);
    expect(estilosComQuery.h1Font.toLowerCase()).not.toContain("fraunces");
    expect(estilosComQuery.bodyFont.toLowerCase()).toContain("public sans");
    expect(estilosComQuery.local).toEqual([]);

    await context.close();
  });
});
