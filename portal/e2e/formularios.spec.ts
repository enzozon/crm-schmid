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
  cnpjSemEndereco: "11.444.777/0001-61",
  cnpjSemEnderecoDigitos: "11444777000161",
  cnpjEnderecoParcial: "22.333.444/0001-81",
  cnpjEnderecoParcialDigitos: "22333444000181",
  cepValido: "29050000",
  cepAlternativo: "29010935",
  cepInexistente: "29099999",
  razaoSocial: "Corretora Exemplo Ficticia Ltda",
  contatoNome: "Maria Exemplo Ficticia",
  email: "cadastro.ficticio@exemplo.com",
  telefone: "(27) 3000-0001",
  whatsapp: "(27) 90000-0002",
  bancoCodigo: "341",
  agencia: "1234",
  conta: "56789",
  digito: "0",
  tokenRascunho: "r".repeat(43),
  tokenCompletar: "tok-ficticio-completar",
  mensagemContato: "Mensagem ficticia de teste para verificar o formulario de contato.",
};

const PDF_FICTICIO = Buffer.from("%PDF-1.4\n%ficticio\n%%EOF\n", "utf-8");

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
(function () {
  var widgets = {};
  window.turnstile = {
    render: function (_el, opcoes) {
      var id = "widget-" + String(opcoes.action || "padrao");
      widgets[id] = opcoes;
      if (typeof opcoes.callback === "function") {
        setTimeout(function () { opcoes.callback("tok-turnstile-ficticio-" + String(opcoes.action || "padrao")); }, 0);
      }
      return id;
    },
    reset: function (id) {
      var opcoes = widgets[id];
      if (opcoes && typeof opcoes.callback === "function") {
        setTimeout(function () { opcoes.callback("tok-turnstile-ficticio-" + String(opcoes.action || "padrao")); }, 0);
      }
    },
    remove: function (id) { delete widgets[id]; },
  };
})();
`;

type RequisicaoRegistrada = {
  method: string;
  url: string;
  headers: Record<string, string>;
  postData: string | null;
};

async function verificarSemArmazenamento(
  page: Page,
  context: BrowserContext,
  sessionEsperada: [string, string][] = [],
) {
  const storage = await page.evaluate(() => ({
    local: Object.entries(window.localStorage),
    session: Object.entries(window.sessionStorage),
    documentCookie: document.cookie,
  }));
  const cookies = await context.cookies();

  const chavesNaoPermitidas = storage.local.filter(
    ([chave, valor]) => chave !== "tema" || (valor !== "claro" && valor !== "escuro"),
  );
  expect(chavesNaoPermitidas).toEqual([]);
  expect(storage.session).toEqual(sessionEsperada);
  expect(storage.documentCookie).toBe("");
  expect(cookies).toEqual([]);
}

async function preencherContato(page: Page) {
  await page.locator('input[name="contato_nome"]').fill(DADOS_FICTICIOS.contatoNome);
  await page.locator('input[name="email"]').fill(DADOS_FICTICIOS.email);
  await page.locator('input[name="telefone"]').fill(DADOS_FICTICIOS.telefone);
  await page.locator('input[name="whatsapp"]').fill(DADOS_FICTICIOS.whatsapp);
}

// Spec 026: um sócio fictício (CPF gerado) e as perguntas novas da etapa 3
async function preencherSocios(page: Page) {
  await page.locator('input[name="socio_0_tipo"][value="com_susep"]').check();
  await page.locator('input[name="socio_responsavel"][value="0"]').check();
  const campos: [string, string][] = [
    ["nome", "Socio Ficticio"],
    ["cpf", "529.982.247-25"],
    ["nascimento", "1980-05-20"],
    ["rg", "1234567"],
    ["rg_orgao", "SSP"],
    ["rg_uf", "ES"],
    ["rg_emissao", "2000-01-10"],
    ["quota", "10000"],
    ["susep", "123456"],
    ["celular", "27900000000"],
    ["email", "socio@example.com"],
    ["cep", "29050000"],
    ["logradouro", "Rua Ficticia"],
    ["numero", "1"],
    ["bairro", "Centro"],
    ["cidade", "Vitoria"],
    ["uf", "ES"],
  ];
  for (const [campo, valor] of campos) {
    await page.locator(`input[name="socio_0_${campo}"]`).fill(valor);
  }
  await page.locator('input[name="retem_inss"][value="nao"]').check();
  await page.locator('input[name="outra_corretora"][value="nao"]').check();
  // spec 039
  await page.locator('input[name="relacao_youse"][value="nao"]').check();
  await page.locator('input[name="producao_zurich"]').fill("0");
  await page.locator('select[name="linha_negocio_zurich"]').selectOption("Automóvel");
  await page.locator('input[name="pep"][value="nao"]').check();
  await page.locator('select[name="regime_tributario"]').selectOption("Lucro Presumido");
  await page.locator('input[name="patrimonio_liquido"]').fill("10000");
  await page.locator('input[name="ranking_0_seguradora"]').fill("Seguradora Ficticia");
  await page.locator('input[name="ranking_0_percentual"]').fill("100");
}

async function preencherDadosBancarios(page: Page) {
  await page.locator('input[name="banco_codigo"]:visible').fill(DADOS_FICTICIOS.bancoCodigo);
  await page.locator('input[name="agencia"]:visible').fill(DADOS_FICTICIOS.agencia);
  await page.locator('input[name="conta"]:visible').fill(DADOS_FICTICIOS.conta);
  await page.locator('input[name="digito"]:visible').fill(DADOS_FICTICIOS.digito);
}

async function configurarRotasSimuladas(
  page: Page,
  portalOrigin: string,
  opcoes: {
    primeiroPedido422Campo?: string;
    equipe?: {
      dados: Record<string, string | null>;
      seguradoras: string[];
      perguntas?: string[];
    };
  } = {},
) {
  const chamadasApi: RequisicaoRegistrada[] = [];
  const chamadasTurnstile: string[] = [];
  const terceirosInesperados: RequisicaoRegistrada[] = [];
  let completouSeguradoras = false;
  let falhouPrimeiroPedido = false;
  let proximoDocId = 1;
  let seguradorasEquipe = opcoes.equipe ? [...opcoes.equipe.seguradoras] : [];
  let perguntasEquipe = opcoes.equipe?.perguntas ? [...opcoes.equipe.perguntas] : [];

  const corsHeaders = {
    "access-control-allow-origin": portalOrigin,
    "access-control-allow-methods": "GET, POST, DELETE, OPTIONS",
    "access-control-allow-headers": "content-type, x-turnstile-token, x-completar-token",
  };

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
      if (req.method() === "OPTIONS") {
        await route.fulfill({ status: 204, headers: corsHeaders });
        return;
      }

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
          headers: corsHeaders,
          contentType: "application/json; charset=utf-8",
          body: JSON.stringify(CATALOGO_FICTICIO),
        });
        return;
      }

      if (url === `${API_BASE}/publico/cnpj/${DADOS_FICTICIOS.cnpjDigitos}` && req.method() === "GET") {
        await route.fulfill({
          status: 200,
          headers: corsHeaders,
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
            susep: "ok",
            susep_codigo: null,
            susep_situacao: "ATIVO",
          }),
        });
        return;
      }

      if (url === `${API_BASE}/publico/cnpj/${DADOS_FICTICIOS.cnpjSemEnderecoDigitos}` && req.method() === "GET") {
        await route.fulfill({
          status: 200,
          headers: corsHeaders,
          contentType: "application/json; charset=utf-8",
          body: JSON.stringify({
            receita: "ok",
            razao_social: DADOS_FICTICIOS.razaoSocial,
            endereco: null,
            susep: "ok",
            susep_codigo: null,
            susep_situacao: "ATIVO",
          }),
        });
        return;
      }

      if (url === `${API_BASE}/publico/cnpj/${DADOS_FICTICIOS.cnpjEnderecoParcialDigitos}` && req.method() === "GET") {
        await route.fulfill({
          status: 200,
          headers: corsHeaders,
          contentType: "application/json; charset=utf-8",
          body: JSON.stringify({
            receita: "ok",
            razao_social: DADOS_FICTICIOS.razaoSocial,
            endereco: {
              cep: null,
              logradouro: null,
              numero: null,
              complemento: null,
              bairro: null,
              municipio: "Vitoria",
              uf: "ES",
            },
            susep: "ok",
            susep_codigo: null,
            susep_situacao: "ATIVO",
          }),
        });
        return;
      }

      if (url === `${API_BASE}/publico/cep/${DADOS_FICTICIOS.cepValido}` && req.method() === "GET") {
        await route.fulfill({
          status: 200,
          headers: corsHeaders,
          contentType: "application/json; charset=utf-8",
          body: JSON.stringify({
            cep: DADOS_FICTICIOS.cepValido,
            logradouro: "Avenida Exemplo Ficticia",
            bairro: "Praia Ficticia",
            cidade: "Vitoria",
            uf: "ES",
          }),
        });
        return;
      }

      if (url === `${API_BASE}/publico/cep/${DADOS_FICTICIOS.cepAlternativo}` && req.method() === "GET") {
        await route.fulfill({
          status: 200,
          headers: corsHeaders,
          contentType: "application/json; charset=utf-8",
          body: JSON.stringify({
            cep: DADOS_FICTICIOS.cepAlternativo,
            logradouro: "Rua Alternativa Ficticia",
            bairro: "Centro Ficticio",
            cidade: "Vitoria",
            uf: "ES",
          }),
        });
        return;
      }

      if (url === `${API_BASE}/publico/cep/${DADOS_FICTICIOS.cepInexistente}` && req.method() === "GET") {
        await route.fulfill({
          status: 404,
          headers: corsHeaders,
          contentType: "application/json; charset=utf-8",
          body: JSON.stringify({ detail: "cep_nao_encontrado" }),
        });
        return;
      }

      if (url === `${API_BASE}/publico/rascunhos` && req.method() === "POST") {
        await route.fulfill({ status: 201, headers: corsHeaders, json: { token: DADOS_FICTICIOS.tokenRascunho } });
        return;
      }

      if (
        req.method() === "POST" &&
        (url === `${API_BASE}/publico/rascunhos/salvar` || url === `${API_BASE}/publico/funil`)
      ) {
        await route.fulfill({ status: 204, headers: corsHeaders });
        return;
      }

      if (url === `${API_BASE}/publico/pedidos` && req.method() === "POST") {
        if (opcoes.primeiroPedido422Campo && !falhouPrimeiroPedido) {
          falhouPrimeiroPedido = true;
          await route.fulfill({
            status: 422,
            headers: corsHeaders,
            contentType: "application/json; charset=utf-8",
            body: JSON.stringify({ detail: { campo: opcoes.primeiroPedido422Campo } }),
          });
          return;
        }
        await route.fulfill({
          status: 201,
          headers: corsHeaders,
          contentType: "application/json; charset=utf-8",
          body: JSON.stringify({
            protocolo: "PROTO-FICTICIO-001",
            token: DADOS_FICTICIOS.tokenCompletar,
          }),
        });
        return;
      }

      if (url === `${API_BASE}/publico/completar/ler` && req.method() === "POST") {
        if (opcoes.equipe) {
          await route.fulfill({
            status: 200,
            headers: corsHeaders,
            contentType: "application/json; charset=utf-8",
            body: JSON.stringify({
              expira_em: "2027-01-07",
              documentos: [],
              socios: 1,
              faltam_dados: false,
              socios_susep: [1],
              perguntas: perguntasEquipe,
              equipe: {
                dados: opcoes.equipe.dados,
                seguradoras: seguradorasEquipe,
              },
            }),
          });
          return;
        }
        const documentos = completouSeguradoras
          ? [
              { tipo: "contrato_social", max: 1 },
              { tipo: "cartao_cnpj", max: 1 },
            ]
          : [{ tipo: "contrato_social", max: 1 }];
        await route.fulfill({
          status: 200,
          headers: corsHeaders,
          contentType: "application/json; charset=utf-8",
          body: JSON.stringify({ expira_em: "2027-01-07", documentos }),
        });
        return;
      }

      if (url === `${API_BASE}/publico/completar` && req.method() === "POST") {
        if (opcoes.equipe) {
          const corpo = JSON.parse(req.postData() ?? "{}") as { seguradoras?: string[] };
          if (Array.isArray(corpo.seguradoras)) {
            seguradorasEquipe = seguradorasEquipe.filter((s) => !corpo.seguradoras!.includes(s));
          }
          await route.fulfill({ status: 204, headers: corsHeaders });
          return;
        }
        completouSeguradoras = true;
        await route.fulfill({ status: 204, headers: corsHeaders });
        return;
      }

      if (url === `${API_BASE}/publico/completar/perguntas` && req.method() === "POST") {
        perguntasEquipe = [];
        await route.fulfill({ status: 204, headers: corsHeaders });
        return;
      }

      if (url.startsWith(`${API_BASE}/publico/documentos?`) && req.method() === "POST") {
        await route.fulfill({
          status: 201,
          headers: corsHeaders,
          contentType: "application/json; charset=utf-8",
          body: JSON.stringify({ id: `doc-ficticio-${proximoDocId++}` }),
        });
        return;
      }

      if (url.startsWith(`${API_BASE}/publico/documentos/`) && req.method() === "DELETE") {
        await route.fulfill({ status: 204, headers: corsHeaders });
        return;
      }

      await route.fulfill({ status: 404, headers: corsHeaders, body: "Not mocked" });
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

test.describe("Sem JS — submit nativo não vaza dados e exibe aviso noscript", () => {
  test.use({ javaScriptEnabled: false });

  test("/cadastro exibe aviso noscript e não envia dados nem altera URL ao submeter sem JS", async ({ page, context }) => {
    await page.goto("/cadastro");

    const avisoSemJs = page.locator("noscript p");
    await expect(avisoSemJs).toBeVisible();
    await expect(avisoSemJs).toContainText("Ative o JavaScript para enviar o cadastro");

    const form = page.locator("form").first();
    await expect(form).toBeVisible();

    const attrs = await form.evaluate((el) => ({
      action: el.getAttribute("action"),
      method: el.getAttribute("method"),
    }));
    expect(attrs.action).toBeNull();
    expect((attrs.method ?? "get").toLowerCase()).toBe("dialog");

    await page.locator('input[name="cnpj"]').fill(DADOS_FICTICIOS.cnpj);

    const requisicoesAposSubmit: Request[] = [];
    page.on("request", (req) => requisicoesAposSubmit.push(req));

    await page.locator('input[name="cnpj"]').press("Enter");
    await page.waitForTimeout(300);

    const urlFinal = new URL(page.url());
    expect(urlFinal.search).toBe("");
    for (const sensivel of [DADOS_FICTICIOS.cnpjDigitos, DADOS_FICTICIOS.cnpj]) {
      expect(decodeURIComponent(page.url())).not.toContain(sensivel);
    }

    expect(requisicoesAposSubmit).toEqual([]);
    await verificarSemArmazenamento(page, context);
  });

  test("/cadastro/completar sem JS exibe aviso noscript, não expõe form GET nem dispara requisições com o token", async ({
    page,
    context,
  }) => {
    const requisicoes: Request[] = [];
    page.on("request", (req) => requisicoes.push(req));

    await page.goto(`/cadastro/completar#${DADOS_FICTICIOS.tokenCompletar}`);
    await page.waitForTimeout(200);

    const avisoSemJs = page.locator("noscript p");
    await expect(avisoSemJs).toBeVisible();
    await expect(avisoSemJs).toContainText("Ative o JavaScript para enviar o cadastro");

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

  test("/contato sem JS não expõe form GET nem vaza dados", async ({ page, context }) => {
    await page.goto("/contato");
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

    expect(new URL(page.url()).search).toBe("");
    await verificarSemArmazenamento(page, context);
  });
});

test.describe("Com JS e API simulada — todos os formulários e envio de documentos sem vazamento", () => {
  test("/cadastro envia POST JSON, permite envio de documentos só para a API configurada e nada fica em storage/cookies", async ({
    page,
    context,
    portalOrigin,
  }) => {
    const errosPagina: Error[] = [];
    page.on("pageerror", (err) => errosPagina.push(err));

    const { chamadasApi, chamadasTurnstile, terceirosInesperados } = await configurarRotasSimuladas(page, portalOrigin);

    await page.goto("/cadastro");
    await expect(page.getByRole("heading", { name: /Etapa 1 de 5/i })).toBeVisible({ timeout: 15_000 });
    await expect(page.getByText(/Cerca de 3 minutos/i)).toBeVisible();

    const formAttrs = await page.locator("form").first().evaluate((el) => ({
      action: el.getAttribute("action"),
      method: el.getAttribute("method"),
    }));
    expect(formAttrs.action).toBeNull();
    expect((formAttrs.method ?? "get").toLowerCase()).toBe("dialog");

    // Etapa 1: consulta mágica do CNPJ
    await page.locator('input[name="cnpj"]').fill(DADOS_FICTICIOS.cnpj);
    await page.getByRole("button", { name: "Buscar dados do CNPJ" }).click();
    await expect(page.locator('[data-cnpj-card="pronto"]')).toContainText(DADOS_FICTICIOS.razaoSocial);
    await preencherContato(page);
    await page.getByRole("button", { name: "Continuar" }).click();
    await page.getByRole("button", { name: "Concordo e continuar", exact: true }).click();

    // Etapa 2: foco vai para o título da etapa 2; seleciona Excelsior (sem filtro de ramos)
    const tituloEtapa2 = page.getByRole("heading", { name: /Etapa 2 de 5/i });
    await expect(tituloEtapa2).toBeVisible();
    await expect(tituloEtapa2).toBeFocused();
    await expect(page.getByText("Selecionar todas")).toHaveCount(0);
    await expect(page.getByText("Selecionar as deste ramo")).toHaveCount(0);

    const cardExcelsior = page.getByRole("checkbox", { name: "Excelsior" });
    await cardExcelsior.click();
    await expect(cardExcelsior).toHaveAttribute("aria-checked", "true");
    await page.getByRole("button", { name: "Continuar" }).click();

    // Etapa 3: dados preenchidos e endereço da Receita só leitura (complemento editável)
    const tituloEtapa3 = page.getByRole("heading", { name: /Etapa 3 de 5/i });
    await expect(tituloEtapa3).toBeVisible();
    await expect(tituloEtapa3).toBeFocused();
    await expect(page.locator('input[name="razao_social"]')).toHaveValue(DADOS_FICTICIOS.razaoSocial);
    await expect(page.getByText("Endereço da Receita")).toBeVisible();
    await expect(page.locator('input[name="cep"][type="hidden"]')).toHaveValue("29050000");
    await expect(page.locator('input[name="logradouro"][type="hidden"]')).toHaveValue("Rua Exemplo");
    await expect(page.locator('input[name="bairro"][type="hidden"]')).toHaveValue("Centro");
    await expect(page.locator('input[name="cidade"][type="hidden"]')).toHaveValue("Vitoria");
    await expect(page.locator('input[name="uf"][type="hidden"]')).toHaveValue("ES");
    await expect(page.locator('input[name="numero"][type="hidden"]')).toHaveValue("100");
    await expect(page.locator('input[name="complemento"]:not([type="hidden"])')).toBeVisible();
    await page.locator('input[name="complemento"]').fill("Sala 402");
    await preencherSocios(page);

    await page.getByRole("button", { name: "Continuar" }).click();

    // Etapa 4: documentos exigidos (sempre com comprovante bancário)
    const tituloEtapa4 = page.getByRole("heading", { name: /Etapa 4 de 5/i });
    await expect(tituloEtapa4).toBeVisible();
    await expect(tituloEtapa4).toBeFocused();
    await expect(page.locator("#etapa-documentos")).toContainText("Comprovante de dados bancários");
    await expect(page.locator("#etapa-documentos")).toContainText(
      "Envie uma foto ou PDF do cartão, extrato ou comprovante da conta informada.",
    );
    await page.getByRole("button", { name: "Continuar" }).click();

    // Etapa 5: dados bancários, consentimento e envio
    const tituloEtapa5 = page.getByRole("heading", { name: /Etapa 5 de 5/i });
    await expect(tituloEtapa5).toBeVisible();
    await expect(tituloEtapa5).toBeFocused();

    await preencherDadosBancarios(page);
    await verificarSemArmazenamento(page, context, [["cadastro.rascunho", DADOS_FICTICIOS.tokenRascunho]]);

    const aceites = page.locator('#etapa-consentimento input[type="checkbox"]');
    const totalAceites = await aceites.count();
    expect(totalAceites).toBeGreaterThanOrEqual(5);
    for (let i = 0; i < totalAceites; i++) {
      await aceites.nth(i).check();
    }

    await page.getByRole("button", { name: "Enviar cadastro" }).click();
    await expect(page.getByRole("heading", { name: "Recebemos o seu cadastro" })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Enviar documentos" })).toBeVisible();

    // Envia documento exigido pela Excelsior (contrato_social) e comprovante bancário obrigatório
    const campoDoc = page.locator("#doc-contrato_social");
    await expect(campoDoc).toBeVisible();
    await expect(campoDoc).toBeEnabled();
    await campoDoc.setInputFiles({
      name: "contrato-ficticio.pdf",
      mimeType: "application/pdf",
      buffer: PDF_FICTICIO,
    });
    // Escolher não envia nada: o arquivo fica na fila local até o botão.
    await expect(page.getByText("contrato-ficticio.pdf", { exact: true })).toBeVisible();
    expect(chamadasApi.filter((r) => r.url.startsWith(`${API_BASE}/publico/documentos`))).toHaveLength(0);

    const campoComprovante = page.locator("#doc-comprovante_bancario");
    await expect(campoComprovante).toBeVisible();
    await expect(
      page.getByText("Envie uma foto ou PDF do cartão, extrato ou comprovante da conta informada."),
    ).toBeVisible();
    await campoComprovante.setInputFiles({
      name: "comprovante-ficticio.pdf",
      mimeType: "application/pdf",
      buffer: PDF_FICTICIO,
    });
    await expect(page.getByText("comprovante-ficticio.pdf", { exact: true })).toBeVisible();
    expect(chamadasApi.filter((r) => r.url.startsWith(`${API_BASE}/publico/documentos`))).toHaveLength(0);

    await page.getByRole("button", { name: "Enviar documentos" }).click();
    await expect(page.getByText("2 arquivos recebidos.")).toBeVisible();
    await expect(campoDoc).toBeDisabled();
    await expect(campoComprovante).toBeDisabled();

    // Remover um já recebido: confirma, DELETE com token em cabeçalho; liberando o campo de novo.
    page.once("dialog", (d) => void d.accept());
    await page.getByRole("button", { name: /Remover contrato-ficticio\.pdf/ }).click();
    await expect(page.getByText("contrato-ficticio.pdf removido de Contrato social", { exact: false })).toBeVisible();
    await expect(campoDoc).toBeEnabled();
    const apagados = chamadasApi.filter((r) => r.method === "DELETE");
    expect(apagados).toHaveLength(1);
    expect(apagados[0].url).toBe(`${API_BASE}/publico/documentos/doc-ficticio-1`);
    expect(apagados[0].headers["x-completar-token"]).toBe(DADOS_FICTICIOS.tokenCompletar);
    expect(apagados[0].headers["x-turnstile-token"]).toBe("tok-turnstile-ficticio-documento");

    // Remover um ainda na fila local: sem nenhuma chamada à API.
    await campoDoc.setInputFiles({ name: "outro-ficticio.pdf", mimeType: "application/pdf", buffer: PDF_FICTICIO });
    await expect(page.getByText("outro-ficticio.pdf", { exact: true })).toBeVisible();
    await page.getByRole("button", { name: /Remover outro-ficticio\.pdf/ }).click();
    await expect(page.getByText("outro-ficticio.pdf", { exact: true })).toHaveCount(0);
    expect(chamadasApi.filter((r) => r.method === "DELETE")).toHaveLength(1);

    expect(errosPagina).toEqual([]);
    expect(terceirosInesperados).toEqual([]);
    expect(chamadasTurnstile.length).toBeGreaterThanOrEqual(1);

    // Ordem das operações do cadastro, excluindo salvamentos e eventos assíncronos.
    const ordemCadastro = chamadasApi
      .filter((r) => r.url !== `${API_BASE}/publico/rascunhos/salvar` && r.url !== `${API_BASE}/publico/funil`)
      .map((r) => {
        const u = new URL(r.url);
        return `${r.method} ${u.pathname.replace(/^\/api/, "")}${u.search}`;
      });
    expect(ordemCadastro).toEqual([
      "GET /publico/requisitos",
      `GET /publico/cnpj/${DADOS_FICTICIOS.cnpjDigitos}`,
      "POST /publico/rascunhos",
      "POST /publico/pedidos",
      "POST /publico/documentos?tipo=contrato_social&extensao=pdf",
      "POST /publico/documentos?tipo=comprovante_bancario&extensao=pdf",
      "DELETE /publico/documentos/doc-ficticio-1",
    ]);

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
      cep: "29050000",
      logradouro: "Rua Exemplo",
      numero: "100",
      complemento: "Sala 402",
      bairro: "Centro",
      cidade: "Vitoria",
      uf: "ES",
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

    const uploads = chamadasApi.filter((r) => r.url.startsWith(`${API_BASE}/publico/documentos?`));
    expect(uploads).toHaveLength(2);
    const tiposEnviados = uploads.map((u) => new URL(u.url).searchParams.get("tipo"));
    expect(tiposEnviados).toEqual(["contrato_social", "comprovante_bancario"]);
    const upload = uploads[0];
    expect(upload.method).toBe("POST");
    expect(new URL(upload.url).origin).toBe(API_ORIGIN);
    expect(new URL(upload.url).searchParams.get("tipo")).toBe("contrato_social");
    expect(new URL(upload.url).searchParams.get("extensao")).toBe("pdf");
    expect(upload.url).not.toContain(DADOS_FICTICIOS.tokenCompletar);
    expect(upload.headers["content-type"]).toContain("application/octet-stream");
    expect(upload.headers["x-completar-token"]).toBe(DADOS_FICTICIOS.tokenCompletar);
    expect(upload.headers["x-turnstile-token"]).toBe("tok-turnstile-ficticio-documento");

    for (const chamada of chamadasApi) {
      expect(new URL(chamada.url).origin).toBe(API_ORIGIN);
      expect(chamada.url).not.toContain(DADOS_FICTICIOS.tokenCompletar);
    }

    await verificarSemArmazenamento(page, context);
  });

  test("/cadastro/completar envia token, seguradoras e documentos só para a API configurada, sem vazar na URL nem em storage", async ({
    page,
    context,
    portalOrigin,
  }) => {
    const errosPagina: Error[] = [];
    page.on("pageerror", (err) => errosPagina.push(err));

    const { chamadasApi, chamadasTurnstile, terceirosInesperados } = await configurarRotasSimuladas(page, portalOrigin);

    await page.goto(`/cadastro/completar#${DADOS_FICTICIOS.tokenCompletar}`);
    await expect(page.getByLabel("Bradesco")).toBeVisible({ timeout: 15_000 });

    const formAttrs = await page.locator("form").first().evaluate((el) => ({
      action: el.getAttribute("action"),
      method: el.getAttribute("method"),
    }));
    expect(formAttrs.action).toBeNull();
    expect((formAttrs.method ?? "get").toLowerCase()).toBe("dialog");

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

    // Envia documento adicional retornado após completar (cartao_cnpj)
    const campoCartao = page.locator("#doc-cartao_cnpj");
    await expect(campoCartao).toBeVisible();
    await campoCartao.setInputFiles({
      name: "cartao-cnpj-ficticio.pdf",
      mimeType: "application/pdf",
      buffer: PDF_FICTICIO,
    });
    await expect(page.getByText("cartao-cnpj-ficticio.pdf", { exact: true })).toBeVisible();
    await page.getByRole("button", { name: "Enviar documentos" }).click();
    await expect(page.getByText("1 arquivo recebido.")).toBeVisible();
    await expect(campoCartao).toBeDisabled();

    expect(errosPagina).toEqual([]);
    expect(terceirosInesperados).toEqual([]);
    expect(chamadasTurnstile.length).toBeGreaterThanOrEqual(1);

    const leitura = chamadasApi.filter((r) => r.url === `${API_BASE}/publico/completar/ler`);
    expect(leitura).toHaveLength(2);
    for (const reqLeitura of leitura) {
      expect(reqLeitura.method).toBe("POST");
      expect(reqLeitura.headers["content-type"]).toContain("application/json");
      expect(JSON.parse(reqLeitura.postData ?? "{}")).toEqual({ token: DADOS_FICTICIOS.tokenCompletar });
    }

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

    const uploads = chamadasApi.filter((r) => r.url.startsWith(`${API_BASE}/publico/documentos?`));
    expect(uploads).toHaveLength(1);
    expect(uploads[0].method).toBe("POST");
    expect(new URL(uploads[0].url).searchParams.get("tipo")).toBe("cartao_cnpj");
    expect(new URL(uploads[0].url).searchParams.get("extensao")).toBe("pdf");
    expect(uploads[0].headers["content-type"]).toContain("application/octet-stream");
    expect(uploads[0].headers["x-completar-token"]).toBe(DADOS_FICTICIOS.tokenCompletar);
    expect(uploads[0].headers["x-turnstile-token"]).toBe("tok-turnstile-ficticio-documento");

    // O token nunca vai na URL de nenhuma requisição
    for (const chamada of chamadasApi) {
      expect(new URL(chamada.url).origin).toBe(API_ORIGIN);
      expect(chamada.url).not.toContain(DADOS_FICTICIOS.tokenCompletar);
    }

    await verificarSemArmazenamento(page, context);
  });

  test("/cadastro/completar com pedido da equipe mostra dados mascarados, aceita parcial, envia erro e perguntas sem vazar", async ({
    page,
    context,
    portalOrigin,
  }) => {
    const errosPagina: Error[] = [];
    page.on("pageerror", (err) => errosPagina.push(err));

    const dadosMascarados = {
      cnpj: "•••81",
      razao_social: "C••• F••• L•••",
      susep: "•••01",
      cep: "29•••-••0",
      logradouro: "R••• F•••",
      bairro: "C•••",
      cidade: "V•••",
      uf: "ES",
      contato_nome: "M••• F•••",
      email: "c••••@exemplo.com",
      telefone: "••••01",
      whatsapp: null,
    };
    const { chamadasApi, terceirosInesperados } = await configurarRotasSimuladas(page, portalOrigin, {
      equipe: {
        dados: dadosMascarados,
        seguradoras: ["excelsior", "bradesco"],
        perguntas: ["retem_inss", "outra_corretora", "pep"],
      },
    });

    await page.goto(`/cadastro/completar#${DADOS_FICTICIOS.tokenCompletar}`);
    await expect(page.getByRole("heading", { name: "Confira os dados que a Schmid preencheu" })).toBeVisible({ timeout: 15_000 });
    await expect(page.getByText("C••• F••• L•••")).toBeVisible();
    await expect(page.getByText("c••••@exemplo.com")).toBeVisible();

    // Token removido da barra de endereço
    expect(new URL(page.url()).hash).toBe("");
    expect(new URL(page.url()).search).toBe("");

    // Aceite parcial (1 de 2) + erro_apontado
    await expect(page.getByLabel("Excelsior")).not.toBeChecked();
    await expect(page.getByLabel("Bradesco")).not.toBeChecked();
    await page.getByLabel("Bradesco").check();

    const aceites = page.locator('fieldset:has(legend:text("Consentimento (LGPD)")) input[type="checkbox"]');
    const totalAceites = await aceites.count();
    expect(totalAceites).toBe(5);
    for (let i = 0; i < totalAceites; i++) {
      await expect(aceites.nth(i)).not.toBeChecked();
      await aceites.nth(i).check();
    }

    await page.getByLabel(/Encontrou algum erro\?/).fill("Telefone atualizado para contato.");
    await page.getByRole("button", { name: "Confirmar aceite e enviar aviso" }).click();
    await expect(page.getByText("Recebemos seu aceite e o apontamento de erro.")).toBeVisible();
    await expect(page.getByText("Ainda há 1 seguradora aguardando aceite")).toBeVisible();

    // Volta e aceita a seguradora restante
    await page.getByRole("button", { name: "Aceitar seguradoras" }).click();
    await expect(page.getByLabel("Excelsior")).toBeVisible();
    await expect(page.getByLabel("Bradesco")).toHaveCount(0);
    await page.getByLabel("Excelsior").check();
    const aceitesRestantes = page.locator('fieldset:has(legend:text("Consentimento (LGPD)")) input[type="checkbox"]');
    const totalRestantes = await aceitesRestantes.count();
    expect(totalRestantes).toBe(5);
    for (let i = 0; i < totalRestantes; i++) {
      await expect(aceitesRestantes.nth(i)).not.toBeChecked();
      await aceitesRestantes.nth(i).check();
    }
    await page.getByRole("button", { name: "Confirmar aceite" }).click();
    await expect(page.getByText("Recebemos seu aceite para o cadastro.")).toBeVisible();

    // Responde perguntas em aberto (INSS, outra corretora e PEP)
    await page.locator('input[name="retem_inss"][value="nao"]').check();
    await page.locator('input[name="outra_corretora"][value="nao"]').check();
    await page.locator('input[name="pep"][value="nao"]').check();
    await page.getByRole("button", { name: "Enviar respostas" }).click();
    await expect(page.getByRole("button", { name: "Enviar respostas" })).toHaveCount(0);

    expect(errosPagina).toEqual([]);
    expect(terceirosInesperados).toEqual([]);

    const envios = chamadasApi.filter((r) => r.url === `${API_BASE}/publico/completar`);
    expect(envios).toHaveLength(2);
    expect(JSON.parse(envios[0].postData ?? "{}")).toMatchObject({
      token: DADOS_FICTICIOS.tokenCompletar,
      seguradoras: ["bradesco"],
      erro_apontado: "Telefone atualizado para contato.",
    });
    expect(JSON.parse(envios[1].postData ?? "{}")).toMatchObject({
      token: DADOS_FICTICIOS.tokenCompletar,
      seguradoras: ["excelsior"],
    });

    const respPerguntas = chamadasApi.filter((r) => r.url === `${API_BASE}/publico/completar/perguntas`);
    expect(respPerguntas).toHaveLength(1);
    expect(JSON.parse(respPerguntas[0].postData ?? "{}")).toEqual({
      token: DADOS_FICTICIOS.tokenCompletar,
      retem_inss: false,
      retem_inss_seguradora: null,
      retem_inss_cnpj: null,
      outra_corretora: false,
      outras_corretoras_cnpj: [],
      pep: false,
    });

    await verificarSemArmazenamento(page, context);
  });

  test("/contato usa form dialog, prepara e-mail localmente sem enviar requisições nem armazenar dados", async ({
    page,
    context,
    portalOrigin,
  }) => {
    const errosPagina: Error[] = [];
    page.on("pageerror", (err) => errosPagina.push(err));

    const { chamadasApi, terceirosInesperados } = await configurarRotasSimuladas(page, portalOrigin);

    await page.goto("/contato");
    const form = page.locator("form").first();
    await expect(form).toBeVisible({ timeout: 15_000 });

    const attrs = await form.evaluate((el) => ({
      action: el.getAttribute("action"),
      method: el.getAttribute("method"),
    }));
    expect(attrs.action).toBeNull();
    expect((attrs.method ?? "get").toLowerCase()).toBe("dialog");

    await page.locator('input[name="nome"]').fill(DADOS_FICTICIOS.contatoNome);
    await page.locator('input[name="email"]').fill(DADOS_FICTICIOS.email);
    await page.locator('input[name="telefone"]').fill(DADOS_FICTICIOS.telefone);
    await page.locator('select[name="assunto"]').selectOption("Automóvel e frotas");
    await page.locator('textarea[name="mensagem"]').fill(DADOS_FICTICIOS.mensagemContato);
    await page.locator("#contact-consent").click();

    const requisicoesAposSubmit: Request[] = [];
    page.on("request", (req) => requisicoesAposSubmit.push(req));

    await page.getByRole("button", { name: "Preparar e-mail" }).click();
    await expect(page.getByText("Mensagem preparada.")).toBeVisible();
    await page.waitForTimeout(200);

    expect(errosPagina).toEqual([]);
    expect(chamadasApi).toEqual([]);
    expect(terceirosInesperados).toEqual([]);
    const requisicoesHttpAposSubmit = requisicoesAposSubmit.filter((r) => !r.url().startsWith("mailto:"));
    expect(requisicoesHttpAposSubmit).toEqual([]);
    expect(requisicoesAposSubmit.some((r) => r.url().startsWith("mailto:cotacao@tschmid.com.br"))).toBe(true);
    expect(new URL(page.url()).search).toBe("");
    for (const sensivel of [DADOS_FICTICIOS.contatoNome, DADOS_FICTICIOS.email, DADOS_FICTICIOS.mensagemContato]) {
      expect(decodeURIComponent(page.url())).not.toContain(sensivel);
    }

    await verificarSemArmazenamento(page, context);
  });

  test("/cadastro sem endereço da Receita consulta CEP, preserva número/complemento ao trocar CEP e libera fallback manual quando CEP falha", async ({
    page,
    context,
    portalOrigin,
  }) => {
    const { chamadasApi } = await configurarRotasSimuladas(page, portalOrigin);

    await page.goto("/cadastro");
    await expect(page.getByRole("heading", { name: /Etapa 1 de 5/i })).toBeVisible({ timeout: 15_000 });

    // Etapa 1: CNPJ sem endereço
    await page.locator('input[name="cnpj"]').fill(DADOS_FICTICIOS.cnpjSemEndereco);
    await page.getByRole("button", { name: "Buscar dados do CNPJ" }).click();
    await expect(page.locator('[data-cnpj-card="pronto"]')).toContainText(DADOS_FICTICIOS.razaoSocial);
    await preencherContato(page);
    await page.getByRole("button", { name: "Continuar" }).click();
    await page.getByRole("button", { name: "Continuar sem salvar", exact: true }).click();

    // Etapa 2: escolhe Excelsior
    await page.getByRole("checkbox", { name: "Excelsior" }).click();
    await page.getByRole("button", { name: "Continuar" }).click();

    // Etapa 3: sem campos manuais de endereço inicialmente
    await expect(page.locator('input[name="razao_social"]')).toHaveValue(DADOS_FICTICIOS.razaoSocial);
    await expect(page.locator('input[name="cep"]')).toBeVisible();
    await expect(page.locator('input[name="logradouro"]')).toHaveCount(0);

    // CEP 404 libera digitação manual como último recurso
    await page.locator('input[name="cep"]').fill(DADOS_FICTICIOS.cepInexistente);
    await expect(page.getByText(/CEP não encontrado/)).toBeVisible();
    await expect(page.locator('input[name="logradouro"]:not([type="hidden"])')).toBeVisible();
    await expect(page.locator('input[name="cidade"]:not([type="hidden"])')).toBeVisible();

    // CEP válido (200) preenche rua, bairro, cidade e UF e pede só número e complemento
    await page.locator('input[name="cep"]').fill(DADOS_FICTICIOS.cepValido);
    await expect(page.getByText("Avenida Exemplo Ficticia")).toBeVisible();
    await expect(page.getByText("Praia Ficticia · Vitoria/ES")).toBeVisible();
    await expect(page.locator('input[name="logradouro"][type="hidden"]')).toHaveValue("Avenida Exemplo Ficticia");
    await page.locator('input[name="numero"]').fill("250");
    await page.locator('input[name="complemento"]').fill("Andar 3");

    // Trocar o CEP NÃO apaga o número nem o complemento já digitados
    await page.locator('input[name="cep"]').fill(DADOS_FICTICIOS.cepAlternativo);
    await expect(page.getByText("Rua Alternativa Ficticia")).toBeVisible();
    await expect(page.locator('input[name="numero"]')).toHaveValue("250");
    await expect(page.locator('input[name="complemento"]')).toHaveValue("Andar 3");

    // Volta para o CEP principal mantendo número e complemento
    await page.locator('input[name="cep"]').fill(DADOS_FICTICIOS.cepValido);
    await expect(page.getByText("Avenida Exemplo Ficticia")).toBeVisible();
    await expect(page.locator('input[name="numero"]')).toHaveValue("250");
    await expect(page.locator('input[name="complemento"]')).toHaveValue("Andar 3");

    await preencherSocios(page);
    await page.getByRole("button", { name: "Continuar" }).click();

    // Etapa 4 -> voltar até Etapa 1 e retornar à Etapa 4 sem perder seleção nem dados digitados
    await expect(page.getByRole("heading", { name: /Etapa 4 de 5/i })).toBeVisible();
    await page.getByRole("button", { name: "Voltar", exact: true }).click();
    await expect(page.getByRole("heading", { name: /Etapa 3 de 5/i })).toBeVisible();
    await expect(page.locator('input[name="numero"]')).toHaveValue("250");
    await expect(page.locator('input[name="complemento"]')).toHaveValue("Andar 3");

    await page.getByRole("button", { name: "Voltar", exact: true }).click();
    await expect(page.getByRole("heading", { name: /Etapa 2 de 5/i })).toBeVisible();
    await expect(page.getByRole("checkbox", { name: "Excelsior" })).toHaveAttribute("aria-checked", "true");

    await page.getByRole("button", { name: "Voltar", exact: true }).click();
    await expect(page.getByRole("heading", { name: /Etapa 1 de 5/i })).toBeVisible();
    await expect(page.locator('input[name="contato_nome"]')).toHaveValue(DADOS_FICTICIOS.contatoNome);
    await page.getByRole("button", { name: "Continuar", exact: true }).click();
    await expect(page.getByRole("heading", { name: /Etapa 2 de 5/i })).toBeVisible();

    await page.getByRole("button", { name: "Continuar" }).click();
    await expect(page.getByRole("heading", { name: /Etapa 3 de 5/i })).toBeVisible();
    await page.getByRole("button", { name: "Continuar" }).click();
    await expect(page.getByRole("heading", { name: /Etapa 4 de 5/i })).toBeVisible();
    await expect(page.locator("#etapa-documentos")).toContainText("Contrato social");
    await expect(page.locator("#etapa-documentos")).toContainText("Comprovante de dados bancários");
    await page.getByRole("button", { name: "Continuar" }).click();

    // Etapa 5: dados bancários, consentimento e envio
    await expect(page.getByRole("heading", { name: /Etapa 5 de 5/i })).toBeVisible();
    await preencherDadosBancarios(page);
    const aceites = page.locator('#etapa-consentimento input[type="checkbox"]');
    for (let i = 0; i < (await aceites.count()); i++) {
      await aceites.nth(i).check();
    }

    await page.getByRole("button", { name: "Enviar cadastro" }).click();
    await expect(page.getByRole("heading", { name: "Recebemos o seu cadastro" })).toBeVisible();

    const envio = chamadasApi.find((r) => r.url === `${API_BASE}/publico/pedidos`);
    expect(envio).toBeDefined();
    expect(JSON.parse(envio!.postData ?? "{}")).toMatchObject({
      cep: "29050-000",
      logradouro: "Avenida Exemplo Ficticia",
      numero: "250",
      complemento: "Andar 3",
      bairro: "Praia Ficticia",
      cidade: "Vitoria",
      uf: "ES",
    });

    await verificarSemArmazenamento(page, context);
  });

  test("/cadastro com endereço parcial da Receita mostra fluxo de CEP, fallback só nos campos vazios e completa pelo CEP", async ({
    page,
    portalOrigin,
  }) => {
    const { chamadasApi } = await configurarRotasSimuladas(page, portalOrigin);

    await page.goto("/cadastro");
    await expect(page.getByRole("heading", { name: /Etapa 1 de 5/i })).toBeVisible({ timeout: 15_000 });

    await page.locator('input[name="cnpj"]').fill(DADOS_FICTICIOS.cnpjEnderecoParcial);
    await page.getByRole("button", { name: "Buscar dados do CNPJ" }).click();
    await expect(page.locator('[data-cnpj-card="pronto"]')).toContainText(DADOS_FICTICIOS.razaoSocial);
    await preencherContato(page);
    await page.getByRole("button", { name: "Continuar" }).click();
    await page.getByRole("button", { name: "Continuar sem salvar", exact: true }).click();

    await page.getByRole("checkbox", { name: "Excelsior" }).click();
    await page.getByRole("button", { name: "Continuar" }).click();

    await expect(page.locator('input[name="razao_social"]')).toHaveValue(DADOS_FICTICIOS.razaoSocial);

    // Receita trouxe só cidade e UF: mostra fluxo de CEP e preserva os campos vindos da Receita
    await expect(page.getByText("Endereço parcial da Receita")).toBeVisible();
    await expect(page.getByText("Vitoria/ES")).toBeVisible();
    await expect(page.locator('input[name="cep"]:not([type="hidden"])')).toBeVisible();
    await expect(page.locator('input[name="cidade"][type="hidden"]')).toHaveValue("Vitoria");
    await expect(page.locator('input[name="uf"][type="hidden"]')).toHaveValue("ES");

    // Se o CEP falhar, libera edição manual só dos campos vazios (cidade/UF continuam só leitura)
    await page.locator('input[name="cep"]').fill(DADOS_FICTICIOS.cepInexistente);
    await expect(page.getByText(/CEP não encontrado/)).toBeVisible();
    await expect(page.locator('input[name="logradouro"]:not([type="hidden"])')).toBeVisible();
    await expect(page.locator('input[name="bairro"]:not([type="hidden"])')).toBeVisible();
    await expect(page.locator('input[name="numero"]:not([type="hidden"])')).toBeVisible();
    await expect(page.locator('input[name="complemento"]:not([type="hidden"])')).toBeVisible();
    await expect(page.locator('input[name="cidade"][type="hidden"]')).toHaveValue("Vitoria");
    await expect(page.locator('input[name="cidade"]:not([type="hidden"])')).toHaveCount(0);
    await expect(page.locator('input[name="uf"][type="hidden"]')).toHaveValue("ES");
    await expect(page.locator('input[name="uf"]:not([type="hidden"])')).toHaveCount(0);

    // CEP válido completa o endereço e permite enviar o cadastro completo
    await page.locator('input[name="cep"]').fill(DADOS_FICTICIOS.cepValido);
    await expect(page.getByText("Endereço pelo CEP")).toBeVisible();
    await expect(page.getByText("Avenida Exemplo Ficticia")).toBeVisible();
    await expect(page.locator('input[name="logradouro"][type="hidden"]')).toHaveValue("Avenida Exemplo Ficticia");
    await expect(page.locator('input[name="bairro"][type="hidden"]')).toHaveValue("Praia Ficticia");
    await page.locator('input[name="numero"]').fill("320");
    await page.locator('input[name="complemento"]').fill("Sala 10");

    await preencherSocios(page);
    await page.getByRole("button", { name: "Continuar" }).click();

    await expect(page.getByRole("heading", { name: /Etapa 4 de 5/i })).toBeVisible();
    await page.getByRole("button", { name: "Continuar" }).click();
    await expect(page.getByRole("heading", { name: /Etapa 5 de 5/i })).toBeVisible();

    await preencherDadosBancarios(page);
    const aceites = page.locator('#etapa-consentimento input[type="checkbox"]');
    for (let i = 0; i < (await aceites.count()); i++) {
      await aceites.nth(i).check();
    }

    await page.getByRole("button", { name: "Enviar cadastro" }).click();
    await expect(page.getByRole("heading", { name: "Recebemos o seu cadastro" })).toBeVisible();

    const envio = chamadasApi.find((r) => r.url === `${API_BASE}/publico/pedidos`);
    expect(envio).toBeDefined();
    expect(JSON.parse(envio!.postData ?? "{}")).toMatchObject({
      cep: "29050-000",
      logradouro: "Avenida Exemplo Ficticia",
      numero: "320",
      complemento: "Sala 10",
      bairro: "Praia Ficticia",
      cidade: "Vitoria",
      uf: "ES",
    });
  });

  test("/cadastro em 422 campo_invalido no logradouro retorna à etapa 3 e libera edição mesmo com endereço da Receita", async ({
    page,
    portalOrigin,
  }) => {
    const { chamadasApi } = await configurarRotasSimuladas(page, portalOrigin, {
      primeiroPedido422Campo: "logradouro",
    });

    await page.goto("/cadastro");
    await expect(page.getByRole("heading", { name: /Etapa 1 de 5/i })).toBeVisible({ timeout: 15_000 });

    await page.locator('input[name="cnpj"]').fill(DADOS_FICTICIOS.cnpj);
    await page.getByRole("button", { name: "Buscar dados do CNPJ" }).click();
    await expect(page.locator('[data-cnpj-card="pronto"]')).toContainText(DADOS_FICTICIOS.razaoSocial);
    await preencherContato(page);
    await page.getByRole("button", { name: "Continuar" }).click();
    await page.getByRole("button", { name: "Continuar sem salvar", exact: true }).click();

    await page.getByRole("checkbox", { name: "Excelsior" }).click();
    await page.getByRole("button", { name: "Continuar" }).click();

    await expect(page.locator('input[name="razao_social"]')).toHaveValue(DADOS_FICTICIOS.razaoSocial);
    await expect(page.locator('input[name="logradouro"][type="hidden"]')).toHaveValue("Rua Exemplo");

    await preencherSocios(page);
    await page.getByRole("button", { name: "Continuar" }).click();

    await expect(page.getByRole("heading", { name: /Etapa 4 de 5/i })).toBeVisible();
    await page.getByRole("button", { name: "Continuar" }).click();
    await expect(page.getByRole("heading", { name: /Etapa 5 de 5/i })).toBeVisible();

    await preencherDadosBancarios(page);
    const aceites = page.locator('#etapa-consentimento input[type="checkbox"]');
    for (let i = 0; i < (await aceites.count()); i++) {
      await aceites.nth(i).check();
    }

    await page.getByRole("button", { name: "Enviar cadastro" }).click();

    // Após 422 em logradouro, voltou automaticamente à Etapa 3 com logradouro editável e erro
    await expect(page.getByRole("heading", { name: /Etapa 3 de 5/i })).toBeVisible();
    await expect(page.locator('input[name="logradouro"][type="hidden"]')).toHaveCount(0);
    const campoLogradouro = page.locator('input[name="logradouro"]:not([type="hidden"])');
    await expect(campoLogradouro).toBeVisible();
    await expect(campoLogradouro).toHaveValue("Rua Exemplo");
    await expect(campoLogradouro).toHaveAttribute("aria-invalid", "true");
    await expect(page.locator("#logradouro-erro")).toContainText("Confira este campo.");

    await campoLogradouro.fill("Rua Exemplo Corrigida");
    await page.getByRole("button", { name: "Continuar" }).click();
    await expect(page.getByRole("heading", { name: /Etapa 4 de 5/i })).toBeVisible();
    await page.getByRole("button", { name: "Continuar" }).click();
    await expect(page.getByRole("heading", { name: /Etapa 5 de 5/i })).toBeVisible();

    // Aceites continuam marcados ao retornar para a etapa 5
    await page.getByRole("button", { name: "Enviar cadastro" }).click();
    await expect(page.getByRole("heading", { name: "Recebemos o seu cadastro" })).toBeVisible();

    const envios = chamadasApi.filter((r) => r.url === `${API_BASE}/publico/pedidos`);
    expect(envios).toHaveLength(2);
    expect(JSON.parse(envios[1].postData ?? "{}")).toMatchObject({
      logradouro: "Rua Exemplo Corrigida",
      cep: "29050000",
      numero: "100",
      bairro: "Centro",
      cidade: "Vitoria",
      uf: "ES",
    });
  });

  test("home exibe nova chamada principal, versão curta abaixo de 400px e SEO com todo Brasil", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/");

    const tituloEsperado = "Assessoria de seguros para corretoras em Vitória (ES) e todo Brasil";
    await expect(page).toHaveTitle(`${tituloEsperado} | Schmid`);
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(tituloEsperado);

    const metaDesc = await page.locator('meta[name="description"]').getAttribute("content");
    expect(metaDesc).toContain(tituloEsperado);
    const ogTitle = await page.locator('meta[property="og:title"]').getAttribute("content");
    expect(ogTitle).toContain(tituloEsperado);
    const ogDesc = await page.locator('meta[property="og:description"]').getAttribute("content");
    expect(ogDesc).toContain(tituloEsperado);

    const ldScripts = await page.locator('script[type="application/ld+json"]').allTextContents();
    const agency = ldScripts.map((t) => JSON.parse(t)).find((d) => d["@type"] === "InsuranceAgency");
    expect(agency?.areaServed).toEqual([
      { "@type": "City", name: "Vitória" },
      { "@type": "State", name: "Espírito Santo" },
      { "@type": "Country", name: "Brasil" },
    ]);
    expect(agency?.url).toBe("https://tschmid.com.br");
    expect(agency?.address?.addressLocality).toBe("Vitória");
    expect(agency?.contactPoint?.length).toBeGreaterThan(0);
    expect(agency?.contactPoint?.every((c: { telephone?: string }) => c.telephone?.startsWith("+55 27"))).toBe(true);

    await expect(page.getByText("Quero ser parceira", { exact: false })).toHaveCount(0);
    await expect(
      page.getByRole("link", { name: "Cadastre sua corretora nas seguradoras parceiras" }).first(),
    ).toBeVisible();

    // Abaixo de 400px usa a versão curta "Cadastrar minha corretora"
    await page.setViewportSize({ width: 375, height: 812 });
    await expect(page.getByRole("link", { name: "Cadastrar minha corretora" }).first()).toBeVisible();
  });

  test("conteúdo real: equipe, números, rodapé, JSON-LD, privacidade e depoimentos ocultos", async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/");

    // Números e FAQ
    await expect(page.getByText("Mais de 650").first()).toBeVisible();
    await expect(page.getByText("1 dia útil").first()).toBeVisible();
    await page.getByText("A parceria tem custo ou produção mínima?").click();
    await expect(page.getByText("Sem custo e sem produção mínima para a corretora.")).toBeVisible();

    // Equipe ("Fale com seu especialista" — cards revelam WhatsApp com texto pré-escrito e e-mail ao abrir)
    await expect(page.getByRole("heading", { name: "Fale com seu especialista" })).toBeVisible();
    for (const especialista of [
      { nome: "Lucas Lyrio", waPrefix: "https://wa.me/5527995117780?text=", email: "lucas.lyrio@tschmid.com.br" },
      { nome: "Hevelyn Valério", waPrefix: "https://wa.me/5527999492496?text=", email: "hevelyn@tschmid.com.br" },
      { nome: "Elder Cavassani", waPrefix: "https://wa.me/5527999942824?text=", email: "elder.cavassani@tschmid.com.br" },
    ]) {
      const card = page.locator(`[data-equipe-card="${especialista.nome}"]`);
      await card.getByRole("button").click();
      await expect(card.locator(`a[href^="${especialista.waPrefix}"]`)).toBeVisible();
      await expect(card.locator(`a[href="mailto:${especialista.email}"]`)).toBeVisible();
    }

    // Thiago Schmid não tem contato direto
    const cardThiago = page.locator('[data-equipe-card="Thiago Schmid"]');
    await cardThiago.getByRole("button").click();
    await expect(cardThiago.locator('a[href^="https://wa.me/"]')).toHaveCount(0);
    await expect(cardThiago.locator('a[href^="mailto:"]')).toHaveCount(0);

    // Depoimentos ficam ocultos enquanto todos tiverem publicado: false
    await expect(page.locator("#depoimentos")).toHaveCount(0);

    // Rodapé: CNPJ, endereço completo e redes sociais
    const footer = page.locator("footer");
    await expect(footer).toContainText("44.922.658/0001-26");
    await expect(footer).toContainText("Av. Jerônimo Monteiro, 1000 - Sl 1322 - Centro, Vitória - ES, 29010-935");
    await expect(footer.locator('a[href="https://www.instagram.com/schmidassessoria/"]')).toBeVisible();
    await expect(footer.locator('a[href="https://www.linkedin.com/company/schmid-assessoria/"]')).toBeVisible();

    // JSON-LD: CNPJ, endereço com CEP e sameAs
    const ldScripts = await page.locator('script[type="application/ld+json"]').allTextContents();
    const agency = ldScripts.map((t) => JSON.parse(t)).find((d) => d["@type"] === "InsuranceAgency");
    expect(agency?.taxID).toBe("44.922.658/0001-26");
    expect(agency?.address?.postalCode).toBe("29010-935");
    expect(agency?.sameAs).toEqual([
      "https://www.instagram.com/schmidassessoria/",
      "https://www.linkedin.com/company/schmid-assessoria/",
    ]);

    // /sobre exibe "mais de 650 corretoras"
    await page.goto("/sobre");
    await expect(page.getByText("mais de 650 corretoras")).toBeVisible();

    // /privacidade exibe controladora, CNPJ, DPO e diretrizes LGPD (sem texto provisório)
    await page.goto("/privacidade");
    await expect(page.getByText("Conteúdo provisório")).toHaveCount(0);
    await expect(page.getByText("44.922.658/0001-26").first()).toBeVisible();
    await expect(page.locator('a[href="mailto:suporte@tschmid.com.br"]').first()).toBeVisible();
    await expect(page.getByText("exclusivamente", { exact: false }).first()).toBeVisible();
  });
});
