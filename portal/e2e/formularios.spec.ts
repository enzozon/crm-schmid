import { test as base, expect, type BrowserContext, type Page, type Request } from "@playwright/test";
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

// Só dados fictícios (LGPD). CNPJ 11.222.333/0001-81 é fictício com dígitos verificadores válidos.
const DADOS_FICTICIOS = {
  cnpj: "11.222.333/0001-81",
  cnpjDigitos: "11222333000181",
  razaoSocial: "Corretora Exemplo Ficticia Ltda",
  contatoNome: "Maria Exemplo Ficticia",
  email: "cadastro.ficticio@exemplo.com",
  telefone: "(27) 3000-0001",
  whatsapp: "(27) 90000-0002",
  bancoCodigo: "341",
  agencia: "1234",
  conta: "56789",
  digito: "0",
  tokenCompletar: "tok-ficticio-completar",
};

const API_BASE = (process.env.NEXT_PUBLIC_PUBLICO_API || "https://hero-api.tschmid.com.br/api").replace(/\/$/, "");
const API_ORIGIN = new URL(API_BASE).origin;
const TURNSTILE_URL_PREFIX = "https://challenges.cloudflare.com/turnstile/v0/api.js";

const CATALOGO_FICTICIO = [
  {
    seguradora: "excelsior",
    nome: "Excelsior",
    versao: 1,
    requisitos: { campos: ["email", "contato_nome"], documentos: [{ tipo: "contrato_social", max: 1 }] },
  },
  {
    seguradora: "bradesco",
    nome: "Bradesco",
    versao: 1,
    requisitos: { campos: ["telefone"], documentos: ["cartao_cnpj"] },
  },
];

const TURNSTILE_STUB_JS = `
window.turnstile = {
  render: function (_el, opcoes) {
    var id = "widget-" + String(opcoes.action || "padrao");
    if (typeof opcoes.callback === "function") {
      setTimeout(function () { opcoes.callback("tok-turnstile-ficticio-" + String(opcoes.action || "padrao")); }, 0);
    }
    return id;
  },
  reset: function () {},
  remove: function () {},
};
`;

type RequisicaoRegistrada = {
  method: string;
  url: string;
  headers: Record<string, string>;
  postData: string | null;
};

async function verificarSemArmazenamento(page: Page, context: BrowserContext) {
  const storage = await page.evaluate(() => ({
    local: Object.entries(window.localStorage),
    session: Object.entries(window.sessionStorage),
    documentCookie: document.cookie,
  }));
  const cookies = await context.cookies();

  expect(storage.local).toEqual([]);
  expect(storage.session).toEqual([]);
  expect(storage.documentCookie).toBe("");
  expect(cookies).toEqual([]);
}

async function configurarRotasSimuladas(page: Page, portalOrigin: string) {
  const chamadasApi: RequisicaoRegistrada[] = [];
  const chamadasTurnstile: string[] = [];
  const terceirosInesperados: RequisicaoRegistrada[] = [];

  await page.route("**/*", async (route) => {
    const req = route.request();
    const url = req.url();
    const parsed = new URL(url);

    if (parsed.origin === portalOrigin) {
      await route.continue();
      return;
    }

    if (url.startsWith(TURNSTILE_URL_PREFIX)) {
      chamadasTurnstile.push(url);
      await route.fulfill({
        status: 200,
        contentType: "application/javascript; charset=utf-8",
        body: TURNSTILE_STUB_JS,
      });
      return;
    }

    if (parsed.origin === API_ORIGIN) {
      const registro: RequisicaoRegistrada = {
        method: req.method(),
        url,
        headers: await req.allHeaders(),
        postData: req.postData(),
      };
      chamadasApi.push(registro);

      if (url === `${API_BASE}/publico/requisitos` && req.method() === "GET") {
        await route.fulfill({
          status: 200,
          contentType: "application/json; charset=utf-8",
          body: JSON.stringify(CATALOGO_FICTICIO),
        });
        return;
      }

      if (url === `${API_BASE}/publico/cnpj/${DADOS_FICTICIOS.cnpjDigitos}` && req.method() === "GET") {
        await route.fulfill({
          status: 200,
          contentType: "application/json; charset=utf-8",
          body: JSON.stringify({
            receita: "ok",
            razao_social: DADOS_FICTICIOS.razaoSocial,
            endereco: {
              cep: "29050000",
              logradouro: "Rua Exemplo",
              numero: "100",
              complemento: null,
              bairro: "Centro",
              municipio: "Vitoria",
              uf: "ES",
            },
            susep: "ausente",
            susep_codigo: null,
            susep_situacao: null,
          }),
        });
        return;
      }

      if (url === `${API_BASE}/publico/pedidos` && req.method() === "POST") {
        await route.fulfill({
          status: 201,
          contentType: "application/json; charset=utf-8",
          body: JSON.stringify({
            protocolo: "PROTO-FICTICIO-001",
            token: DADOS_FICTICIOS.tokenCompletar,
          }),
        });
        return;
      }

      if (url === `${API_BASE}/publico/completar/ler` && req.method() === "POST") {
        await route.fulfill({
          status: 200,
          contentType: "application/json; charset=utf-8",
          body: JSON.stringify({ expira_em: "2027-01-07" }),
        });
        return;
      }

      if (url === `${API_BASE}/publico/completar` && req.method() === "POST") {
        await route.fulfill({ status: 204 });
        return;
      }

      await route.fulfill({ status: 404, body: "Not mocked" });
      return;
    }

    terceirosInesperados.push({
      method: req.method(),
      url,
      headers: await req.allHeaders(),
      postData: req.postData(),
    });
    await route.abort("blockedbyclient");
  });

  return { chamadasApi, chamadasTurnstile, terceirosInesperados };
}

test.describe("Sem JS — submit nativo não vaza dados", () => {
  test.use({ javaScriptEnabled: false });

  test("/cadastro não envia campos nem coloca dados pessoais na URL ao submeter sem JS", async ({ page, context }) => {
    await page.goto("/cadastro");

    const form = page.locator("form").first();
    await expect(form).toBeVisible();

    const attrs = await form.evaluate((el) => ({
      action: el.getAttribute("action"),
      method: el.getAttribute("method"),
    }));
    expect(attrs.action).toBeNull();

    await page.locator('input[name="cnpj"]').fill(DADOS_FICTICIOS.cnpj);
    await page.locator('input[name="razao_social"]').fill(DADOS_FICTICIOS.razaoSocial);
    await page.locator('input[name="contato_nome"]').fill(DADOS_FICTICIOS.contatoNome);
    await page.locator('input[name="email"]').fill(DADOS_FICTICIOS.email);
    await page.locator('input[name="telefone"]').fill(DADOS_FICTICIOS.telefone);
    await page.locator('input[name="banco_codigo"]').fill(DADOS_FICTICIOS.bancoCodigo);
    await page.locator('input[name="agencia"]').fill(DADOS_FICTICIOS.agencia);
    await page.locator('input[name="conta"]').fill(DADOS_FICTICIOS.conta);
    await page.locator('input[name="digito"]').fill(DADOS_FICTICIOS.digito);

    const requisicoesAposSubmit: Request[] = [];
    page.on("request", (req) => requisicoesAposSubmit.push(req));

    await page.getByRole("button", { name: "Enviar cadastro" }).click();
    await page.waitForTimeout(300);

    const urlFinal = new URL(page.url());
    expect(urlFinal.search).toBe("");
    for (const sensivel of [
      DADOS_FICTICIOS.cnpjDigitos,
      DADOS_FICTICIOS.email,
      DADOS_FICTICIOS.razaoSocial,
      DADOS_FICTICIOS.contatoNome,
      DADOS_FICTICIOS.conta,
    ]) {
      expect(decodeURIComponent(page.url())).not.toContain(sensivel);
    }

    expect(requisicoesAposSubmit).toEqual([]);
    expect((attrs.method ?? "get").toLowerCase()).not.toBe("get");
    await verificarSemArmazenamento(page, context);
  });

  test("/cadastro/completar sem JS não expõe form GET nem dispara requisições com o token", async ({ page, context }) => {
    const requisicoes: Request[] = [];
    page.on("request", (req) => requisicoes.push(req));

    await page.goto(`/cadastro/completar#${DADOS_FICTICIOS.tokenCompletar}`);
    await page.waitForTimeout(200);

    const forms = await page.locator("form").count();
    for (let i = 0; i < forms; i++) {
      const attrs = await page.locator("form").nth(i).evaluate((el) => ({
        action: el.getAttribute("action"),
        method: el.getAttribute("method"),
      }));
      expect(attrs.action).toBeNull();
      expect((attrs.method ?? "get").toLowerCase()).not.toBe("get");
    }

    const urlFinal = new URL(page.url());
    expect(urlFinal.search).toBe("");
    for (const req of requisicoes) {
      expect(req.url()).not.toContain(DADOS_FICTICIOS.tokenCompletar);
      expect(req.postData() ?? "").not.toContain(DADOS_FICTICIOS.tokenCompletar);
    }

    await verificarSemArmazenamento(page, context);
  });
});

test.describe("Com JS e API simulada — envio só para a API configurada e sem armazenamento", () => {
  test("/cadastro envia POST JSON apenas para a origem da API configurada (além do Turnstile) e nada fica em storage/cookies", async ({
    page,
    context,
    portalOrigin,
  }) => {
    const { chamadasApi, chamadasTurnstile, terceirosInesperados } = await configurarRotasSimuladas(page, portalOrigin);

    await page.goto("/cadastro");
    await expect(page.getByLabel("Excelsior")).toBeVisible();

    await page.locator('input[name="cnpj"]').fill(DADOS_FICTICIOS.cnpj);
    await page.getByRole("button", { name: "Buscar dados do CNPJ" }).click();
    await expect(page.locator('input[name="razao_social"]')).toHaveValue(DADOS_FICTICIOS.razaoSocial);

    await page.getByLabel("Excelsior").check();
    await page.locator('input[name="contato_nome"]').fill(DADOS_FICTICIOS.contatoNome);
    await page.locator('input[name="email"]').fill(DADOS_FICTICIOS.email);
    await page.locator('input[name="telefone"]').fill(DADOS_FICTICIOS.telefone);
    await page.locator('input[name="whatsapp"]').fill(DADOS_FICTICIOS.whatsapp);
    await page.locator('input[name="banco_codigo"]').fill(DADOS_FICTICIOS.bancoCodigo);
    await page.locator('input[name="agencia"]').fill(DADOS_FICTICIOS.agencia);
    await page.locator('input[name="conta"]').fill(DADOS_FICTICIOS.conta);
    await page.locator('input[name="digito"]').fill(DADOS_FICTICIOS.digito);

    // Verifica que preencher o formulário não grava nada em localStorage, sessionStorage ou cookies
    await verificarSemArmazenamento(page, context);

    // Marca todos os checkboxes obrigatórios de consentimento (LGPD + Ciência)
    const aceites = page.locator('#etapa-consentimento input[type="checkbox"]');
    const totalAceites = await aceites.count();
    expect(totalAceites).toBeGreaterThanOrEqual(5);
    for (let i = 0; i < totalAceites; i++) {
      await aceites.nth(i).check();
    }

    await page.getByRole("button", { name: "Enviar cadastro" }).click();
    await expect(page.getByRole("heading", { name: "Recebemos o seu cadastro" })).toBeVisible();

    expect(terceirosInesperados).toEqual([]);
    expect(chamadasTurnstile.length).toBeGreaterThanOrEqual(1);

    const consultasCnpj = chamadasApi.filter((r) => r.url === `${API_BASE}/publico/cnpj/${DADOS_FICTICIOS.cnpjDigitos}`);
    expect(consultasCnpj).toHaveLength(1);
    expect(consultasCnpj[0].headers["x-turnstile-token"]).toBe("tok-turnstile-ficticio-cnpj");

    const envios = chamadasApi.filter((r) => r.url === `${API_BASE}/publico/pedidos`);
    expect(envios).toHaveLength(1);
    const envio = envios[0];
    expect(new URL(envio.url).origin).toBe(API_ORIGIN);
    expect(envio.method).toBe("POST");
    expect(envio.headers["content-type"]).toContain("application/json");
    expect(envio.headers["x-turnstile-token"]).toBe("tok-turnstile-ficticio-pedido");

    const corpo = JSON.parse(envio.postData ?? "{}");
    expect(corpo).toMatchObject({
      cnpj: DADOS_FICTICIOS.cnpjDigitos,
      razao_social: DADOS_FICTICIOS.razaoSocial,
      contato_nome: DADOS_FICTICIOS.contatoNome,
      email: DADOS_FICTICIOS.email,
      seguradoras: ["excelsior"],
      bancario: {
        banco_codigo: DADOS_FICTICIOS.bancoCodigo,
        agencia: DADOS_FICTICIOS.agencia,
        conta: DADOS_FICTICIOS.conta,
        digito: DADOS_FICTICIOS.digito,
      },
    });

    for (const chamada of chamadasApi) {
      expect(new URL(chamada.url).origin).toBe(API_ORIGIN);
    }

    await verificarSemArmazenamento(page, context);
  });

  test("/cadastro/completar envia token e seguradoras só por POST JSON para a API configurada, sem vazar na URL nem em storage", async ({
    page,
    context,
    portalOrigin,
  }) => {
    const { chamadasApi, chamadasTurnstile, terceirosInesperados } = await configurarRotasSimuladas(page, portalOrigin);

    await page.goto(`/cadastro/completar#${DADOS_FICTICIOS.tokenCompletar}`);
    await expect(page.getByLabel("Bradesco")).toBeVisible();

    // O token foi removido da barra de endereço
    expect(new URL(page.url()).hash).toBe("");
    expect(new URL(page.url()).search).toBe("");

    await page.getByLabel("Bradesco").check();
    const aceites = page.locator('fieldset:has(legend:text("Consentimento (LGPD)")) input[type="checkbox"]');
    const totalAceites = await aceites.count();
    expect(totalAceites).toBeGreaterThanOrEqual(5);
    for (let i = 0; i < totalAceites; i++) {
      await aceites.nth(i).check();
    }

    await verificarSemArmazenamento(page, context);

    await page.getByRole("button", { name: "Adicionar seguradoras" }).click();
    await expect(page.getByText("Recebemos sua solicitação para completar o cadastro.")).toBeVisible();

    expect(terceirosInesperados).toEqual([]);
    expect(chamadasTurnstile.length).toBeGreaterThanOrEqual(1);

    const leitura = chamadasApi.filter((r) => r.url === `${API_BASE}/publico/completar/ler`);
    expect(leitura).toHaveLength(1);
    expect(leitura[0].method).toBe("POST");
    expect(leitura[0].headers["content-type"]).toContain("application/json");
    expect(JSON.parse(leitura[0].postData ?? "{}")).toEqual({ token: DADOS_FICTICIOS.tokenCompletar });

    const envios = chamadasApi.filter((r) => r.url === `${API_BASE}/publico/completar`);
    expect(envios).toHaveLength(1);
    const envio = envios[0];
    expect(new URL(envio.url).origin).toBe(API_ORIGIN);
    expect(envio.method).toBe("POST");
    expect(envio.headers["content-type"]).toContain("application/json");
    expect(envio.headers["x-turnstile-token"]).toBe("tok-turnstile-ficticio-completar");
    expect(JSON.parse(envio.postData ?? "{}")).toMatchObject({
      token: DADOS_FICTICIOS.tokenCompletar,
      seguradoras: ["bradesco"],
    });

    // O token nunca vai na URL de nenhuma requisição
    for (const chamada of chamadasApi) {
      expect(new URL(chamada.url).origin).toBe(API_ORIGIN);
      expect(chamada.url).not.toContain(DADOS_FICTICIOS.tokenCompletar);
    }

    await verificarSemArmazenamento(page, context);
  });
});
