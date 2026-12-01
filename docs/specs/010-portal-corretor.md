# Spec 010 — Portal do corretor (corretor externo vê só a própria produção)

- **Status:** rascunho revisado (revisão adversarial c44adv + decisões do Enzo, 2026-12-01)
- **Issue:** #44
- **Tamanho (/maestro):** crítica (permissões/RLS, autenticação de usuário externo, dados pessoais do segurado, migração)
- **Autor / data:** Claude (executor c44) — 2026-12-01
- **Base:** specs 007 (Produção), 009 (`crm_auth`); migrações 0002–0006. Origem futura do corretor: #45 (spec 011, onboarding).

## Objetivo
Corretores externos (clientes da assessoria) recebem convite, entram no CRM e veem **só a própria produção** (ficha, evolução, comparativo, parcelas do Prêmio Aceito), no celular. Meta: o corretor passa a depender da ferramenta. O modelo não pode ficar preso ao Bradesco.

## Estado atual (achados que a spec corrige)
- O enum `papel_usuario` **já tem** `corretor` (0002), reservado: `auth_convidar`/`auth_alterar_usuario` recusam (`CR422`). Sem migração de enum.
- Políticas da Produção/Carteira listam papéis internos: `corretor` hoje não lê nada nelas. A spec **não abre** essas tabelas para ele (ver "Projeções externas").
- **Furo:** a política permissiva `usuarios_tenant` (0002) libera o tenant inteiro e `crm_app` lê `usuarios` (e-mail, nome, papel). Uma SQLi numa requisição de corretor listaria a equipe. A 0007 a substitui (regra 7).
- Sessão: a 0002 grava expiração de 7 d no login/aceite e `app_current_usuario()` (0003) aceita 12 h de inatividade; regra só em `auth_sessao` divergiria do SQL (regra 9).
- `producao_vigente`/`producao_corretor` expõem `pct_obj_grupo_bi` (0004) e `producao_parcelas_ler` devolve IDs e ramo interno: impróprios para externo.

## Decisões do Enzo (2026-12-01)
- **D1 Segurado:** nome visível nas parcelas do **próprio** corretor; nunca CPF (não é armazenado). Sujeito à condição de abertura (regra 20).
- **D2 Usuários por corretora:** N usuários : 1 corretor (dono e funcionário de uma PJ, cada um com e-mail e auditoria próprios).
- **D3 E-mail:** o mesmo e-mail só existe em **uma** assessoria (unicidade global mantida); resposta ao gestor não distingue o motivo (regra 17).
- **D4 Sessão do corretor:** 2 h de inatividade / 24 h absoluta. **2FA depois**, mas com condição verificável antes do piloto com dados de segurado (regra 20).
- **D5 Termo de uso:** rascunho nosso, versionado e marcado `RASCUNHO`; revisão do jurídico antes do piloto (regras 14 e 20).
- **D7 Piloto:** até 5 corretores ativos no portal sem 2FA (regra 20).
- **D8 Inativo:** corretor em etapa `inativo` mantém o acesso; `encerrado`/`perdido` perdem.
- **D6 Origem do corretor:** virá do onboarding (#45: Forms → conferência de documentos → aprovação interna → robô cadastra na seguradora). Aqui: convite **só para corretor já existente na Carteira**; quem convida = **gestor**; ponto de extensão para o #45 (regra 3).

## Regras de negócio
### Identidade e vínculo
1. **Papel `corretor`** (externo) usa o valor existente do enum. Nunca vira papel interno nem o contrário: `auth_alterar_usuario` recusa trocar de/para `corretor` olhando o papel **anterior e o novo** (inclui autotroca); aceita ativar/inativar e renomear.
2. **Vínculo por `corretores.id`** (FK composta `(tenant_id, corretor_id)`), nunca por CPF/CNPJ. `CHECK ((papel = 'corretor') = (corretor_id IS NOT NULL))`. N:1 (D2).
3. **Convite:** `auth_convidar_corretor(p_email, p_nome, p_corretor_id, p_token_hash, p_ip, p_origem)` em `crm_auth`; abre com `auth_exige_gestor()` (sessão, não só GRANT), localiza o corretor **no tenant da sessão**, exige corretor não anonimizado e em etapa com acesso (regra 5). `p_origem` hoje só aceita `'gestor'` e vai para `auditoria_auth`; o #45 acrescenta `'onboarding'` após a aprovação interna, chamando a mesma função de domínio (`usuarios.convidar_corretor`), sem caminho paralelo.
4. **Revalidação do vínculo** em emissão/reemissão de convite, redefinição de acesso, aceite do convite e login: corretor inexistente, de outro tenant, anonimizado ou em etapa sem acesso ⇒ recusa com a mesma resposta genérica (regra 17).
5. **Etapa:** acesso só com `etapa IN ('ativo','inativo')`; `encerrado`/`perdido`/anonimizado bloqueiam (pergunta 1 decide `inativo`).
6. **Revogação na transição:** trigger em `corretores` (etapa saindo de `ativo|inativo` ou anonimização) e `auth_alterar_usuario ativo=false` apagam sessões, invalidam convites pendentes e incrementam `credencial_versao` dos usuários vinculados, na mesma transação. Reativar o corretor **não** ressuscita credencial antiga: exige novo convite/redefinição.

### Isolamento
7. **`usuarios`:** `DROP POLICY usuarios_tenant`; nova `usuarios_app` **`TO crm_app`** `USING (tenant AND (app_current_papel() <> 'corretor' OR id = app_current_usuario()))`. `usuarios_funcoes` (`TO crm_owner`) intacta: as funções SECURITY DEFINER (`app_current_papel/usuario`) rodam como dono e não passam pela nova política ⇒ sem recursão. Testes com sessão válida, ausente e GUC forjado.
8. **Escopo fixo pela sessão.** Nenhuma rota recebe `corretor_id`: vem de `app_current_corretor()` (SECURITY DEFINER, STABLE), não nulo só se papel `corretor`, usuário ativo, sessão válida pela regra 9, regra 5 atendida **e termo vigente aceito** (regra 14). Nulo ⇒ nenhuma linha.
9. **Sessão 2 h/24 h** aplicada na **emissão** (`auth_login`, `auth_aceitar_convite` gravam `expira_em_absoluto` pelo papel) e em **toda validação** (`auth_sessao` e `app_current_usuario()`); internos seguem 12 h/7 d. Testes de fronteira (±1 s) nos dois caminhos.
10. **Projeções externas.** O corretor **não ganha ramo de RLS** em nenhuma tabela/visão interna (`producao_corretor`, `premio_aceito_*`, `producao_vigente`, `producao_grupo`, `vinculos_producao`, `importacoes_producao(_ativas)`, `corretores` e filhas, `ramos_internos`): zero linhas sempre. Ele lê só por funções `portal_*` (SECURITY DEFINER, `search_path` fixo, EXECUTE `crm_app`, retorno com colunas explícitas) que exigem **juntos** `tenant_id = app_current_tenant()`, `corretor_id = app_current_corretor()` e lote ativo. Consultas internas ficam como estão.
11. **Nunca sai do banco para o corretor:** `pct_obj_grupo_bi` e qualquer agregado de grupo, ranking, posição, participação, insights comparativos, IDs internos (linha, lote, vínculo, corretor), ramo interno, `resumo` de lote, linhas não vinculadas, Carteira, de-para, usuários além da própria linha, auditoria.
12. **Funções de escrita** (`producao_publicar`, `producao_vincular`, mutações da Carteira) mantêm EXECUTE para `crm_app` (mesma role dos internos) e passam a **recusar papel `corretor`** por dentro (42501); DML direto já cai no RLS. Teste: corretor chama cada uma e nada muda.
13. **Seguradora** em toda chave: `importacoes_producao.seguradora` (FK catálogo `seguradoras`, default `'bradesco'`); índice único de ativo `(tenant_id, seguradora, fonte, referencia)`; composição Mapa/BI, deduplicação, joins e filtros (incl. comparativo e parcelas) passam a incluir `seguradora`. Nova seguradora = catálogo + adapter de fonte.

### Termo, superfície e dados
14. **Termo de uso:** tabela `termos_uso(versao PK, texto, publicado_em, revisado_juridico bool)`; vigente = maior `publicado_em` (fonte única). `portal_aceitar_termo(p_versao)` usa a identidade da sessão, recusa versão ≠ vigente (409) e é idempotente (`ON CONFLICT DO NOTHING`). Sem aceite: API responde 403 `termo_pendente` **e** `app_current_corretor()` é nulo (cobre SQL e parcelas). Primeira versão = texto nosso com `RASCUNHO` no título e `revisado_juridico=false`.
15. **Cota atômica:** `portal_cota_consumir(p_rota)` incrementa contador por `(tenant, usuario, janela de 1 min)` e por IP truncado, em **transação própria commitada antes** da consulta (rollback da leitura não apaga cota nem auditoria). Limites: parcelas 30/min por usuário (todas as sessões somadas) e 120/min por IP → 429. Busca 3–60 caracteres, página fixa 50, `pagina ≤ 200`, `statement_timeout` 2 s nas `portal_*`.
16. **CSRF/origem:** toda requisição mutante (POST/PUT/PATCH/DELETE, incluindo login, logout, aceite de termo e de convite) exige `Origin` (ou `Referer`, se ausente) igual à origem configurada do frontend; senão 403 sem efeito. Cookie segue HttpOnly, Secure, SameSite=Lax.
17. **Enumeração uniforme:** convite com e-mail já existente (neste ou noutro tenant) ⇒ mesmo 409 `email_indisponivel`, mesmo corpo, com Argon2 de referência para tempo igual; corretor inexistente/de outro tenant ⇒ 404 idêntico; login mantém resposta e limites da 009; portal sem vínculo, sem lote ou com lote alheio ⇒ **200 vazio** igual.
18. **Allowlist exata** `(método, caminho)` para o papel `corretor`: as 7 rotas do portal + `GET /auth/me`, `POST /auth/logout`, `GET /health`. Middleware recusa (403) qualquer outra antes da validação de parâmetros.
19. **Cache e logs:** `Cache-Control: no-store` em **toda** resposta autenticada, inclusive erros e `/auth/me` (middleware). Frontend guarda dados só em memória e limpa o cache de consultas em logout, 401 e troca de identidade. Erros de validação sem eco (`validacao_sem_eco`); corpo de requisição nunca vai para log/APM/proxy.
20. **Condição de abertura do piloto com segurado (verificável, D1/D4/D5):** `portal_parcelas` só devolve o nome do segurado se (a) o termo vigente tem `revisado_juridico = true` e (b) o tenant tem no máximo **5** usuários `corretor` ativos; acima disso, só com 2FA (issue própria, TOTP) — até lá `auth_convidar_corretor` recusa o 6º. Enquanto (a) falhar, a coluna volta nula e a tela mostra "—". Testes cobrem os três estados.
21. **Telas reaproveitam componentes da 007** (KPIs, `Sparkline`, `EChart`, estados) com DTOs **mínimos do portal**; base do comparativo calculada só com linhas de A.

## Modelo de dados
Migração `0007_portal_corretor`.

| Tabela | Campo | Tipo | Nulo? | Observação |
|---|---|---|---|---|
| usuarios | corretor_id | uuid | sim | FK `(tenant_id, corretor_id)`; CHECK regra 2; índice; no GRANT de coluna a `crm_app` |
| termos_uso | versao, texto, publicado_em, revisado_juridico | text, text, timestamptz, bool | não | global; SELECT `crm_app` |
| aceites_termo | tenant_id, usuario_id, versao, aceito_em, ip_truncado | uuid, uuid, text, timestamptz, text | ip sim | PK `(usuario_id, versao)`; RLS só a própria linha; INSERT só via função |
| portal_cotas | tenant_id, chave, janela, contador | uuid (nulo na cota global de IP), text, timestamptz, int | sim (tenant_id) | PK `(chave, janela)`; cota de IP só nas parcelas, entre tenants; só funções; limpeza > 1 dia |
| seguradoras | codigo, nome | text, text | não | catálogo global |
| importacoes_producao | seguradora | text | não | default `'bradesco'`; índice único trocado |

**Funções novas:** `app_current_corretor()`, `auth_convidar_corretor(...)` (EXECUTE `crm_auth`), `portal_aceitar_termo`, `portal_cota_consumir`, `portal_referencias`, `portal_ficha`, `portal_evolucao`, `portal_comparativo`, `portal_parcelas` (EXECUTE `crm_app`). **Alteradas** (`CREATE OR REPLACE`): `auth_login`, `auth_aceitar_convite`, `auth_sessao`, `app_current_usuario`, `auth_alterar_usuario`, `producao_publicar`, `producao_vincular`, mutações da Carteira. Todas com `search_path` fixo e `REVOKE … FROM PUBLIC`.

**Downgrade:** numa transação, recusa (sem efeito parcial) se houver usuário `corretor` **ou** lotes ativos que colidam na chave antiga `(tenant_id, fonte, referencia)`; senão remove o que a 0007 criou e restaura políticas, visões, funções e grants da 0002–0006. Teste compara snapshot de `pg_policies`, grants e definição das visões antes/depois.

## Contrato da API
Router `/portal`, dependência `exige_papel("corretor")` + termo aceito + allowlist (regra 18) + cota (regra 15).

| Método | Rota | Request | Response | Erros |
|---|---|---|---|---|
| GET | `/portal/termo` | — | `{versao, texto, aceito}` | 401 |
| POST | `/portal/termo/aceite` | `{versao}` | 204 (idempotente) | 401, 403 origem, 409 versão não vigente |
| GET | `/portal/referencias` | — | `{seguradoras: [{codigo, mapa: Ref[], premio: Competencia[]}]}` só de lotes com linhas de A | 401, 403 |
| GET | `/portal/producao` | `seguradora`, `referencia?`, `periodo` | `{corretor: {nome}, kpis por produto}` sem grupo/posição | 401, 403 |
| GET | `/portal/evolucao` | `seguradora`, `produto` | `{serie}` | 401, 403 |
| GET | `/portal/comparativo` | `seguradora`, `referencia`, `modo`, `produto` | ano × base de A, rótulo `base estimada` | 401, 403 |
| POST | `/portal/parcelas/consulta` | `{seguradora, competencia, busca?, pagina}` | `{itens: [{apolice, parcela, produto, premio, segurado}], total}` | 401, 403, 422, 429 |
| GET | `/auth/me` | — | inclui `papel: "corretor"`, `termo_pendente` | 401 |

Gestor: `POST /usuarios/convites-corretor` (`{email, nome, corretor_id}`, `DbGestorAuthDep`; 201, 404 genérico, 409 `email_indisponivel`, 422 limite do piloto); listagem de usuários mostra o corretor vinculado. Vazio = 200 com listas vazias (regra 17).

## Superfície externa
- **Auditoria:** login/logout em `auditoria_auth` (com `origem` do convite); `portal_ler` em ficha, comparativo e parcelas (usuário, rota, seguradora, referência; sem valores nem termo de busca), gravada junto da cota (regra 15). Retenção 5 anos.
- **Cabeçalhos** (middleware global): CSP `default-src 'self'`, `frame-ancestors 'none'`, `nosniff`, `Referrer-Policy: no-referrer`, HSTS em produção, `no-store` (regra 19).
- **Frontend:** papel `corretor` só monta `/portal/*`; outra URL redireciona para `/portal`. Conveniência: a garantia é allowlist + funções + RLS.

## Telas (mobile primeiro)
- **Termo** (primeiro acesso): texto rolável, "Li e aceito"; sem aceite nada abre.
- **Minha produção** (`/portal`): seletor de seguradora/referência; cards de KPI por produto; `Sparkline`; estados `ProducaoSkeleton`/`ProducaoErro`/`ProducaoVazio` ("Sua produção ainda não foi carregada").
- **Evolução**, **Comparativo** (ano × base, `base estimada`), **Parcelas** (cartões, busca, paginação 50; segurado "—" se regra 20 não atendida).
- `AppShell` enxuto: nome do corretor, seguradora, "Sair"; abas inferiores no celular.

## Casos de borda
- Corretor anonimizado/etapa bloqueada/termo pendente ⇒ `app_current_corretor()` nulo ⇒ 401/403 e zero linhas.
- Corretor sem produção ⇒ 200 vazio, igual a lote alheio.
- Linhas dele ainda não vinculadas ⇒ invisíveis; o portal não sinaliza pendência.
- Troca de CPF/CNPJ na Carteira ⇒ acesso mantido (vínculo por id).
- Remapeamento histórico (`producao_vincular`) de A para B ⇒ parcelas e segurados somem de A e aparecem em B; exige gestor, é auditado na 007; se B tem usuário externo, a resposta do vincular informa o total de linhas transferidas antes de confirmar (`p_confirmar`).
- Corretor reativado após `encerrado` ⇒ sessões/convites antigos seguem inválidos (regra 6).
- Duas seguradoras na mesma competência para A ⇒ blocos separados, sem soma cruzada.

## Permissões (matriz)
| Recurso | gestor | administrativo | comercial | corretor |
|---|---|---|---|---|
| tabelas/visões de Produção e Carteira | tudo | tudo | carteira, ativo | **zero linhas** |
| funções `portal_*` | n/a | n/a | n/a | só o próprio, lote ativo |
| funções de escrita da Produção/Carteira | sim | sim | conforme 007 | recusa 42501 |
| `usuarios` | tenant | tenant | tenant | só a própria linha |
| convidar corretor | sim | não | não | não |

## Critérios de aceite (cada um com teste)
- **Convite:** gestor convida `a@exemplo.test` para A ⇒ usuário `corretor`, `corretor_id = A`; administrativo/comercial ⇒ 42501 mesmo com EXECUTE; corretor de outro tenant ⇒ 404 igual ao inexistente; e-mail existente em qualquer tenant ⇒ mesmo 409; 6º corretor ativo ⇒ 422 (regras 3, 17, 20).
- **Papel:** promover corretor a interno, rebaixar interno a corretor e autotroca ⇒ recusa (regra 1).
- **`usuarios`:** como `crm_app` com sessão de A ⇒ 1 linha; sessão ausente ⇒ 0; GUC `app.papel='gestor'` forjado ⇒ 1; interno ⇒ tenant inteiro; nenhuma recursão (regra 7).
- **Isolamento:** dois tenants, corretores A e B, linhas não vinculadas, prévia, substituído, duas seguradoras: A lê pelas `portal_*` só linhas de A ativas; zero linhas em toda tabela/visão interna; `pct_obj_grupo_bi`, IDs e ramo interno ausentes de toda resposta (regras 10, 11, 13).
- **Referências:** lote ativo sem linhas de A não aparece em `/portal/referencias` (regra 10).
- **Escrita:** corretor chama `producao_publicar`, `producao_vincular`, mutações da Carteira e DML direto ⇒ 42501/0 linhas, sem efeito (regra 12).
- **Sessão:** corretor 2 h − 1 s ok / + 1 s 401; 24 h absoluta idem; por `auth_sessao` e por `app_current_usuario()` (regra 9).
- **Revogação:** corretor → `encerrado` derruba sessão e convite pendente; reativar não reabre; corrida aceite × encerramento termina sem sessão válida (regras 4, 6).
- **Termo:** pré-aceite ⇒ 403 na API e zero linhas em `portal_parcelas` chamado direto; versão antiga ⇒ 409; dois aceites concorrentes ⇒ uma linha; nova versão ⇒ novo aceite (regra 14).
- **Cota:** 31ª consulta no minuto (somando duas sessões) ⇒ 429; concorrência não ultrapassa; rollback da leitura mantém cota e auditoria (regra 15).
- **CSRF:** POST de aceite/login/logout com `Origin` vizinho ou ausente ⇒ 403 sem efeito; origem correta ⇒ ok (regra 16).
- **Allowlist:** percorre `app.routes` com entradas válidas: corretor recebe 403 em toda rota fora da lista, incluindo os dois CSVs e mutações internas (regra 18).
- **Cache/logs:** `no-store` em 200, 4xx e `/auth/me`; frontend limpa cache em logout/401/troca de conta (vitest); marcador fictício `SEGURADO-MARCADOR-XYZ` em busca inválida não aparece em resposta, log nem `caplog` (regra 19).
- **Segurado:** termo `RASCUNHO` ⇒ `segurado` nulo; revisado e ≤ 5 corretores ⇒ nome visível só nas parcelas de A (regra 20).
- **Migração:** 0007 sobe e desce limpa; downgrade recusa atomicamente com usuário `corretor` ou colisão de chave; snapshot de políticas, grants e visões idêntico ao da 0006.
- **Tela:** 360 px sem rolagem horizontal; estados vazio/erro/carregando.

## Dados pessoais envolvidos
- Nome do segurado só ao próprio produtor, sem CPF (D1), sob a regra 20. Base legal (execução de contrato / legítimo interesse) a validar com o jurídico junto do termo (D5). Retenção 5 anos (007).
- Logs e auditoria nunca trazem e-mail, documento, segurado nem termo de busca. Só dados fictícios em testes/fixtures.

## Fonte de dados
- Reusa as importações da 007. APIs Bradesco por corretor (#37) entram depois como fonte `api_bradesco`, sem mudar o portal.

## Fora do escopo
- 2FA (issue própria, gatilho na regra 20), onboarding/cadastro de corretor (#45), notificação de login por e-mail, exportação CSV no portal, identidade única entre tenants.

## Perguntas para o Enzo
Nenhuma aberta. Aprovada pelo Enzo em 2026-12-01 (portão 1), com D7 e D8.

## Triagem da revisão adversarial (c44adv)
| # | Achado | Decisão | Onde |
|---|---|---|---|
| 1 | `usuarios_tenant` libera tenant; recursão | Substituir por política `TO crm_app`; dono intacto | Regra 7; aceite `usuarios` |
| 2 | `pct_obj_grupo_bi` exposto no SQL | Sem ramo RLS externo; projeções `portal_*` explícitas | Regras 10–11 |
| 3 | Tenant/vínculo/lote separados | Os três juntos nas `portal_*`, inclusive parcelas | Regra 10; aceite isolamento |
| 4 | 7 d/12 h divergem de `auth_sessao` | 2 h/24 h na emissão e em toda validação | Regra 9; aceite sessão |
| 5 | Etapa sem revogar; aceite sem revalidar | Revogação na transição; revalidar em 4 pontos | Regras 4, 6 |
| 6 | GRANT ≠ autorização de gestor | `auth_exige_gestor()`; papel anterior e novo | Regras 1, 3 |
| 7 | Parcelas com IDs/ramo; remapeamento | Retorno mínimo; confirmação no vincular | Regras 10–11; casos de borda |
| 8 | Metadados de todos os lotes | Referências só de lotes com linhas de A | Regra 10; aceite referências |
| 9 | Escrita com EXECUTE para `crm_app` | Recusa por papel dentro das funções | Regra 12 |
| 10 | DTO/cabeçalho internos | DTOs mínimos; base só de A; vazio uniforme | Regras 17, 21; API |
| 11 | Seguradora fora da chave | Seguradora em chaves, joins e filtros | Regra 13 |
| 12 | Termo só na HTTP; versão do cliente | Versão vigente no banco; idempotente; SQL nulo | Regra 14 |
| 13 | Cota por sessão; rollback | Contador atômico por usuário + IP, commit próprio | Regra 15 |
| 14 | Enumeração por 409/latência | Respostas uniformes, Argon2 de referência | Regra 17 |
| 15 | CSRF com Lax | Checagem de `Origin` em mutações | Regra 16 |
| 16 | Allowlist por prefixo | `(método, caminho)` exatos; teste com entradas válidas | Regra 18 |
| 17 | no-store parcial; cache cliente | no-store global; limpeza em logout/401/troca | Regra 19 |
| 18 | Busca em logs/APM | Sem eco; teste com marcador fictício | Regra 19 |
| 19 | 2FA sem condição verificável | Termo revisado + teto de 5 corretores; 2FA para passar | Regra 20 |
| 20 | Downgrade incompleto | Recusa atômica + snapshot de catálogo | Modelo de dados; aceite migração |
