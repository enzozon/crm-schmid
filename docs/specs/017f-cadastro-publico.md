# Spec 017f — Cadastro nas seguradoras: cadastro público, pedido, aceite e link "completar" (F2b2)

- **Status:** implementada (detalha a spec 017, aprovada no PORTÃO 1 em 2026-12-07)
- **Issue:** #128
- **Tamanho (/maestro):** crítica (endpoint público, dados pessoais e bancários, migração)
- **Autor / data:** executor (Claude) — 2026-12-08
- **Depende de:** 017a (`publico_criar_pedido`, `ITENS_ACEITE`), 017e (ingresso, Turnstile, limites)

## Objetivo
O corretor faz o cadastro real em `hero.tschmid.com.br/cadastro`: CNPJ com autopreenchimento,
seguradoras, campos da união dos requisitos, aceite LGPD e envio. O pedido entra no CRM por
`POST /api/publico/pedidos`. O link "completar" permite adicionar seguradoras depois. Os uploads
ficam para a F2b3.

## Regras de negócio (numeração da spec 017)
3. **Idempotência:** `publico_criar_pedido` (0017) cria no máximo um par ativo por (tenant, CNPJ,
   seguradora), sob trava por tenant e CNPJ. O complemento usa a mesma trava.
4. **Reenvio anônimo:** um CNPJ com par ativo vira pedido novo `duplicado_de`, sem par para as
   seguradoras que já têm par ativo. Nada antigo muda. A resposta é sempre `201 {protocolo, token}`.
5. **Link "completar":**
   - token de 256 bits (`secrets.token_urlsafe(32)`); o banco guarda só o SHA-256, com validade
     de 30 dias e revogação (`token_revogado_em`);
   - o link é `https://hero.tschmid.com.br/cadastro/completar#<token>`: o fragmento não vai ao
     servidor nem ao log;
   - a página manda o token **no corpo JSON** de um POST (nunca no caminho nem na query; ver
     Desvios);
   - a leitura devolve só a data de expiração, nunca os dados enviados;
   - o complemento só adiciona seguradoras (os documentos entram na F2b3);
   - as respostas têm `Cache-Control: no-store` e `Referrer-Policy: no-referrer`.
6. **Formulário dinâmico:** o portal pede a união de `requisitos.campos` e `requisitos.documentos`
   das seguradoras escolhidas.
   - Em conflito, vale o mais exigente: um campo exigido por uma seguradora é exigido; um
     documento fica com o maior `max`.
   - O backend confere a união antes de gravar (422 `{campo}`).
   - Nome de campo fora da lista conhecida pelo formulário é ignorado.
   - O pedido guarda a versão da matriz no envio (`requisitos_versao`). O complemento acrescenta
     a versão de cada seguradora nova.
14. **Aceite:** os quatro itens (`termo`, `ia_anthropic`, `envio_seguradoras`,
    `exclusao_12_meses`) e a Ciência exatamente das seguradoras escolhidas.
    - O texto exibido é versionado no portal (`TERMO_VERSAO`). O portal manda o SHA-256 desse
      texto.
    - Cada complemento grava um aceite próprio, com a Ciência das seguradoras pedidas.
- **D7:** ISS só com Simples = sim. Alíquota sem Simples dá 422 `aliquota_iss`.
- **D8:** o token aparece uma única vez, na resposta do pedido. A tela de sucesso mostra o link
  uma vez. Não há rota que o devolva de novo.

## Modelo de dados
Sem tabela nova. Migração **0020** (reversível; o downgrade remove as funções):

| Objeto | Observação |
|---|---|
| `publico_completar_ler(bytea) RETURNS timestamptz` | token válido no tenant do portal → expiração; senão P0001 `pedido_invalido`, DETAIL `token` |
| `publico_completar_pedido(bytea, jsonb) RETURNS void` | valida o token, as seguradoras configuradas e o aceite. Grava o aceite e cria um par `pendente` (histórico `portal`, observação `completar`) para cada seguradora sem par ativo no CNPJ e sem par neste pedido |

- Ambas são `SECURITY DEFINER` com `search_path` fixo.
- `EXECUTE` só para `crm_publico`. O inventário de ACL roda de novo com elas.

## Contrato da API
Prefixo `/publico` (no host público: `/api/publico`). Todo POST exige `Origin` do portal. O corpo
vai até 8 KB (`CORPO_MAXIMO`; antes 2 KB). O 422 traz só `{campo}`.

| Método | Rota | Proteção | Request | Response | Erros |
|---|---|---|---|---|---|
| POST | `/publico/pedidos` | limite (IP 5, CNPJ 3, global 30/min) + Turnstile `pedido` | `PedidoEntrada`: campos do pedido, `seguradoras[]`, `bancario{}`, `aceite{}` | 201 `{protocolo, token}` | 403, 413, 422, 429, 503 |
| POST | `/publico/completar/ler` | limite (IP 20/min) | `{token}` | 200 `{expira_em}` (data) | 413, 422 `{campo: token}`, 429, 503 |
| POST | `/publico/completar` | limite (IP 5, global 30/min) + Turnstile `completar` | `{token, seguradoras[], aceite{}}` | 204 | 403, 413, 422, 429, 503 |

Ordem no pedido:
1. limite por IP;
2. Turnstile;
3. limite global e por CNPJ;
4. requisitos e união;
5. `publico_criar_pedido`;
6. commit e só então o token.

## Telas (portal, export estático)
- **`/cadastro`**, formulário dinâmico com o visual atual do portal:
  1. **CNPJ:** Turnstile (site key pública via `NEXT_PUBLIC_TURNSTILE_SITE_KEY`) e
     `GET /publico/cnpj/{cnpj}`. Preenche a razão social, o endereço e a SUSEP. Se falhar, o
     corretor preenche à mão e o pedido vai com `autopreenchimento_falhou`.
  2. **Seguradoras:** vêm de `GET /publico/requisitos`.
  3. **Dados:** os campos da união, mais conta ou PIX.
  4. **Documentos:** só a lista da união, sem upload (F2b3).
  5. **Aceite:** os quatro itens e a Ciência de cada seguradora.
  6. **Envio:** um novo Turnstile, com action `pedido`.
- **API fora do ar** (erro de rede ou 503): a tela mostra "volte em instantes" e mantém o que foi
  digitado. Nada é limpo.
- **`/cadastro/completar`:** lê o token do fragmento e confere a validade. Escolhe seguradoras
  novas, com a Ciência de cada uma e os quatro itens, e envia.
- A URL da API vem de `NEXT_PUBLIC_PUBLICO_API`. Em produção é
  `https://hero-api.tschmid.com.br/api`.

## Casos de borda
- **Reenvio do mesmo CNPJ:** a resposta é igual. O duplicado aparece só no CRM.
- **Token errado, expirado ou revogado:** 422 `{campo: token}`, igual nos três casos.
- **Complemento com seguradora que já tem par** (ativo em outro pedido, ou qualquer par neste
  pedido): nada é criado e a resposta continua 204.
- **Campo exigido vazio, ou seguradora sem configuração:** 422 com o nome do campo, nada gravado.
- **Turnstile ausente ou inválido:** 403, nada gravado nem consultado.
- **Notebook desligado:** o portal mostra "volte em instantes" e mantém o formulário.

## Permissões
- Sem sessão. `crm_publico` executa só `publico_requisitos`, `publico_criar_pedido`,
  `publico_evento`, `publico_completar_ler` e `publico_completar_pedido`.

## Dados pessoais envolvidos
- **Dados gravados pelo pedido:** CNPJ, contato (e-mail, telefone, WhatsApp), endereço, dados
  bancários e PIX. São gravados só pelas funções. Nenhuma resposta ecoa esses dados.
- **Token:** nunca é gravado nem logado, só o hash. Ele fica no fragmento e no corpo do POST.
  O access log do Caddy não grava a URI nem o corpo.
- **Portal:** não guarda nada no navegador (sem `localStorage`). O estado do formulário vive só na
  página aberta.
- **Testes:** só dados fictícios (CNPJ gerado, `@exemplo.com`).

## Fonte de dados
- N/A (a consulta de CNPJ é da 017e).

## Critérios de aceite
- **Dado** um pedido para Excelsior e Bradesco **quando** enviado com Turnstile **então** há 2
  pares `pendente` com histórico `portal`, o hash do token e `requisitos_versao`, e a resposta
  não ecoa dado enviado.
- **Dado** um CNPJ com par ativo **quando** chega um reenvio **então** a resposta tem o mesmo
  formato, só a seguradora nova ganha par e nada antigo muda.
- **Dado** um campo exigido pela matriz vazio, ISS sem Simples, ou um aceite sem um item ou sem
  uma Ciência **então** a resposta é 422 `{campo}` e nada é gravado.
- **Dado** um token válido **quando** o portal lê **então** recebe só `expira_em`. **Quando**
  completa com uma seguradora nova **então** nasce 1 par e 1 aceite novo. Repetir não cria
  outro par.
- **Dado** um token revogado ou expirado **então** a leitura e o complemento dão 422 `token`.

## Desvios registrados
- **Token no corpo, não em cabeçalho (regra 5):**
  - O CORS de `/publico` (no `main.py`, fora do escopo desta tarefa) só libera `Content-Type` e
    `X-Turnstile-Token`.
  - O corpo cumpre o objetivo da regra: o token fica fora do caminho, da query e do log.
  - Se a equipe quiser o cabeçalho `X-Completar-Token`, a mudança é uma linha no CORS mais a
    troca do campo.
- **`CORPO_MAXIMO`** passou de 2 KB para 8 KB. Um pedido completo com muitas seguradoras e a
  Ciência de cada uma passa de 2 KB. O Caddy continua cortando em 16 KB.
- **Complemento e campos novos:** a seguradora adicionada pode exigir um campo que o pedido não
  tem. O complemento não aceita dados (regra 5); a equipe resolve com `documentacao_incompleta`.

## Fora do escopo
- Upload de documentos, cotas e storage (F2b3).
- Troca visual do portal (protótipos em paralelo).
- Reemissão do link pela equipe (interno; o token já é revogável no banco).
