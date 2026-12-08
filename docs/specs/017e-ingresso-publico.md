# Spec 017e — Cadastro nas seguradoras: ingresso público (F2b1)

- **Status:** implementada (detalha a spec 017, aprovada no PORTÃO 1 em 2026-12-07)
- **Issue:** #124
- **Tamanho (/maestro):** crítica (endpoint público, integração externa, migração)
- **Autor / data:** executor (Claude) — 2026-12-07
- **Depende de:** 017a (migração 0017, papel `crm_publico`)

## Objetivo
Abrir, com o mínimo de superfície, a API que o portal (`hero.tschmid.com.br`, no Cloudflare)
chama: autopreenchimento por CNPJ, requisitos das seguradoras e eventos agregados. O pedido em si
(`POST /api/publico/pedidos`) fica para a F2b2.

## Decisões (D1, abordagem A2)
- A landing é estática no Cloudflare (Workers static assets) e não passa pelo notebook.
- A API pública ganha host próprio no túnel, **fora do Access**: `hero-api.tschmid.com.br`.
- No Caddy, um bloco só para esse host:
  - encaminha só `/api/publico/*` (sem o prefixo `/api`) ao backend;
  - responde 404 a todo o resto, inclusive `/api/*` interno, a SPA e `/openapi.json`;
  - tem `X-Robots-Tag: noindex, nofollow, noarchive` próprio e corta o corpo em 16 KB.
- O host do CRM continua como está, mas `/api/publico/*` responde 404 lá.
- O router `/publico` usa conexão própria (`PUBLICO_DATABASE_URL`, papel `crm_publico`, pool de
  3, sem overflow). Ele só chama as `publico_*`. A engine recusa qualquer outro papel.

## Regras de negócio
1. **CORS:** só a origem exata do portal, sem credenciais, métodos GET/POST, cabeçalhos
   `Content-Type` e `X-Turnstile-Token`.
   - Em produção, a origem é `https://hero.tschmid.com.br`; em dev, vem de `PORTAL_ORIGIN`.
   - O CORS do CRM (com credenciais) não vale em `/publico/*`, e o do portal não vale fora dele.
2. **Origem:** POST em `/publico/*` exige `Origin` igual à do portal (403). O CSRF do CRM não se
   aplica ali: não há cookie nem sessão.
3. **IP confiável:** só `Cf-Connecting-IP`, e só quando o socket é loopback (cloudflared → Caddy →
   API, tudo em 127.0.0.1).
   - O Caddy reescreve o `Cf-Connecting-IP` com o IP validado pelo `trusted_proxies` e remove o
     `X-Forwarded-For`.
   - Com socket de fora, o cabeçalho é ignorado e vale o IP do socket.
4. **Turnstile** (`X-Turnstile-Token`), validado no servidor **antes** da consulta cara:
   - o segredo vem de `TURNSTILE_SECRET_KEY`;
   - em dev e teste, sem a variável, vale a chave de teste oficial
     `1x0000000000000000000000000000000AA`;
   - em produção sem chave: 503;
   - em produção, confere `hostname` (o do portal) e `action` (`cnpj`);
   - uso único: o siteverify recusa token repetido (`timeout-or-duplicate`).
   - API: `POST https://challenges.cloudflare.com/turnstile/v0/siteverify` com `secret`,
     `response` e `remoteip`.
   - Cobre `cnpj`; `requisitos` e `eventos` ficam só com limite.
5. **Limites** em memória, por janela deslizante de 1 minuto (1 processo uvicorn):

   | Operação | Por IP | Por CNPJ | Global |
   |---|---|---|---|
   | cnpj | 10 | 5 (depois do Turnstile) | 60 |
   | requisitos | 60 | — | — |
   | eventos | 30 | — | 600 |

   Somem ao reiniciar. Com mais de um processo, os limites vão para o banco.
6. **Corpo:** no máximo 16 KB no Caddy. No POST da rota, `Content-Length` é obrigatório e vai até
   2 KB (413).
7. **Sem eco:** 422 traz só o nome do campo. As respostas não repetem o CNPJ nem dado pessoal.
   - Na SUSEP saem só o código e a situação; nome e documento nunca saem.
8. **Erros do banco:**
   - `P0001 pedido_invalido` com DETAIL vira 422 `{"campo": DETAIL}`;
   - DETAIL `portal` (sem `portal_inquilino`) vira 503;
   - SQLSTATE `40*` vira 503 com `Retry-After`.
9. **CNPJ** (regra 7 da 017):
   - valida o dígito;
   - Receita pela rota existente (BrasilAPI e, na reserva, ReceitaWS com o mesmo intervalo da
     rota interna);
   - SUSEP por `consultar_susep`, com cache em disco em `~/.cache/crm/publico-susep`.
   - As duas fontes rodam em paralelo com orçamento total de 5 s. Estourou: "falha" e o
     corretor preenche à mão.
   - "ausente" e "falha" são situações distintas.
   - Cache de 24 h em memória só para resultados sem falha. São no máximo 2 consultas
     simultâneas; acima disso, 503.

## Modelo de dados
Sem tabela nova. Migração **0019** (pequena):

| Objeto | Observação |
|---|---|
| `publico_evento(p_tipo text, p_utm text) RETURNS void` | `SECURITY DEFINER`, `search_path` fixo; soma 1 em `eventos_portal` (tenant de `portal_inquilino`, dia em America/Sao_Paulo). `utm_source` só da lista (instagram, google, facebook, whatsapp, linkedin, email, direto); o resto vira `outro`. Erro `40*` propaga (o app devolve 503 com `Retry-After`). Falha: P0001 `pedido_invalido`, DETAIL = campo |

- `EXECUTE` é revogado de `PUBLIC` e concedido só a `crm_publico`.
- O inventário de ACL da 0017 roda de novo, com a função na lista permitida.
- É reversível: o downgrade remove a função.
- A 0019 revisa a 0018 (PR #125).

## Contrato da API
Prefixo no backend: `/publico`. No host público, o caminho é `/api/publico/...`.

| Método | Rota | Proteção | Request | Response | Erros |
|---|---|---|---|---|---|
| GET | `/publico/cnpj/{cnpj}` (14 dígitos) | limite + Turnstile | — | `CnpjSaida`: `receita` ok/ausente/falha, `razao_social`, `endereco` (cep, logradouro, numero, complemento, bairro, municipio, uf), `susep` ok/ausente/falha, `susep_codigo`, `susep_situacao` | 403, 422 `{campo: cnpj}`, 429, 503 |
| GET | `/publico/requisitos?seguradoras=a,b` | limite | filtro opcional por código | `[{seguradora, nome, requisitos, versao}]`, sem `valores_fixos` | 422, 429, 503 (sem tenant ou sem seguradora configurada) |
| POST | `/publico/eventos` | Origin + limite | `{tipo: abriu_landing\|comecou_cadastro\|enviou_cadastro, utm_source?}` | 204 | 403, 413, 422 `{campo}`, 429, 503 |

## Telas
- Nenhuma nesta fase (o portal muda na F2a/F2b2).

## Casos de borda
- Sem `PUBLICO_DATABASE_URL` → as rotas com banco respondem 503; o CRM sobe normalmente.
- Notebook desligado → o portal recebe erro de rede e mostra "volte em instantes" (F2b2).
- Um cliente de fora manda `Cf-Connecting-IP` ou `X-Forwarded-For` → ignorado (regra 3).
- `/API/publico/...` (caixa alta) no host público → o Caddy encaminha só para `/publico/...`.
  `../` e `%2e%2e` não alcançam outras rotas.
- O siteverify fica fora do ar → 503 (nada é consultado).

## Permissões
- Sem sessão. `crm_publico` só executa `publico_requisitos`, `publico_criar_pedido` e
  `publico_evento`. Os testes de ACL e o inventário da migração provam isso.

## Dados pessoais envolvidos
- O CNPJ consultado vai só para a Receita e a SUSEP. Ele não é gravado nem logado: a URL da
  SUSEP é mascarada no log do httpx, e a da Receita já era.
- O access log do Caddy não grava a URI do host público; no host do CRM, caminho recusado de
  `/api/publico/*` vira `?_`. O cache da SUSEP guarda só código e situação, em arquivo com
  nome derivado de hash.
- Em `/publico` não há redirect de barra final nem leitura do cookie do CRM; o 422 é `{campo}`.
- Os eventos não têm IP nem dado pessoal; `utm_source` restrito impede colar e-mail ou telefone.
- Nos testes, só CNPJ gerado e dados fictícios.

## Fonte de dados
- BrasilAPI / ReceitaWS e a consulta pública da SUSEP (adaptadores da spec 011). Os testes não
  acessam a rede.

## Critérios de aceite
- **Dado** o host `hero-api` **quando** pede `/`, `/openapi.json`, `/api/health`, `/api/auth/me`
  ou `/api/cadastros/pares` **então** recebe 404 sem tocar o backend (teste com o Caddy real).
- **Dado** o host do CRM **quando** pede `/api/publico/requisitos` **então** recebe 404.
- **Dado** um socket de fora **quando** troca o `Cf-Connecting-IP` a cada pedido **então** o
  limite por IP continua valendo.
- **Dado** um token Turnstile ausente ou inválido **quando** consulta CNPJ **então** recebe 403 e
  nada é consultado. **Dado** produção sem chave **então** recebe 503.
- **Dado** a origem do CRM ou outra qualquer **quando** faz preflight em `/publico/*` **então**
  não recebe `Access-Control-Allow-Origin`.
- **Dado** um banco sem `portal_inquilino` **quando** chama requisitos ou eventos **então**
  recebe 503.
- **Dado** o `crm_publico` **então** ele executa só as três `publico_*`.

## Operador (fora do código)
Veja `deploy/local/README-local.md`, seções 2 e 5.4: o papel `crm_publico`,
`PUBLICO_DATABASE_URL` e `TURNSTILE_SECRET_KEY` no cofre, o widget Turnstile para
`hero.tschmid.com.br`, `cloudflared tunnel route dns crm hero-api.tschmid.com.br` sem Access, e o
`instalar.sh` seguido de reinício.

## Fora do escopo
- `POST /api/publico/pedidos`, complemento e upload (F2b2/F2b3).
- As chamadas do portal (F2a/F2b2).
- Limites persistentes no banco (só com mais de um processo).
