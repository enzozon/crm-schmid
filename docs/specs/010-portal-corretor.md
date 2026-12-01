# Spec 010 — Portal do corretor (corretor externo vê só a própria produção)

- **Status:** rascunho
- **Issue:** #44
- **Tamanho (/maestro):** crítica (permissões/RLS, autenticação de usuário externo, dados pessoais do segurado, migração)
- **Autor / data:** Claude (executor c44) — 2026-12-01
- **Base:** specs 007 (Produção), 009 (`crm_auth`); migrações 0002–0006.

## Objetivo
Corretores externos (clientes da assessoria) recebem convite, entram no CRM e veem **só a própria produção** (ficha, evolução, comparativo, parcelas do Prêmio Aceito), no celular. Meta: o corretor passa a depender da ferramenta. O modelo não pode ficar preso ao Bradesco.

## Estado atual (achados que a spec corrige)
- O enum `papel_usuario` **já tem** `corretor` (0002), reservado: `auth_convidar` e `auth_alterar_usuario` recusam (`CR422`). Não há migração de enum.
- As políticas da Produção/Carteira listam papéis explicitamente (`GESTAO`, `INTERNOS`, `'comercial'`): um `corretor` hoje não lê nada nelas. Bom ponto de partida, mas o teste tem que provar.
- **Furo a fechar:** `usuarios_tenant` (0002) é só por tenant e `crm_app` tem SELECT em `usuarios` (id, e-mail, nome, papel…). Uma SQLi numa requisição de corretor listaria e-mails da equipe. A 0007 restringe (regra 6).
- `importacoes_producao_ativas` filtra por `INTERNOS`: o corretor precisa ler esses metadados (referência/"atualizado até").

## Regras de negócio
1. **Papel `corretor`** (externo) usa o valor existente do enum. Nunca vira papel interno nem o contrário: `auth_alterar_usuario` continua recusando trocar papel de/para `corretor`, mas passa a aceitar ativar/inativar e renomear um corretor.
2. **Vínculo usuário → corretor por `corretores.id`** (FK composta com tenant), nunca por CPF/CNPJ: troca ou correção de documento na Carteira não quebra o acesso, e o documento canônico já liga a produção ao corretor (spec 007, regra 9). `CHECK ((papel = 'corretor') = (corretor_id IS NOT NULL))`. **N usuários : 1 corretor** permitido (dono e funcionário de uma corretora PJ, cada um com e-mail e auditoria próprios) — pergunta 2.
3. **Quem convida:** só o **gestor**, por `auth_convidar_corretor(p_email, p_nome, p_corretor_id, p_token_hash, p_ip)` em `crm_auth` (padrão da 009: `crm_app` sem EXECUTE). Valida corretor do tenant, não anonimizado e em etapa que permite acesso (regra 5). Convite expira como os internos; aceite pela rota pública já existente.
4. **Revogação:** (a) gestor inativa o usuário (`auth_alterar_usuario ativo=false`): `credencial_versao` muda e `auth_sessao` derruba a sessão na próxima requisição; (b) automática: `auth_sessao` recusa usuário `corretor` cujo corretor está anonimizado ou em etapa sem acesso; (c) reemitir/redefinir acesso como os internos.
5. **Etapa do corretor:** acesso só com `etapa IN ('ativo','inativo')`; `encerrado`/`perdido`/anonimizado bloqueiam convite e sessão (pergunta 4).
6. **Escopo fixo pela sessão.** Nenhuma rota do portal recebe `corretor_id`: ele vem de `app_current_corretor()` (SECURITY DEFINER, STABLE, initplan), que devolve o corretor do usuário da sessão se papel `corretor`, usuário ativo e regra 5 atendida; senão nulo (nulo ⇒ nenhuma linha). Elimina IDOR por desenho.
7. **O corretor nunca vê:** agregados do grupo (`producao_grupo`), ranking, posição, pareto, participação no total, insights comparativos, outros corretores, linhas não vinculadas, Carteira (cadastro, dados bancários, interações, responsável), importações/prévias/histórico, de-para, ramos internos, usuários (exceto a própria linha), auditoria.
8. **Termo de uso no primeiro acesso:** até aceitar a versão vigente, toda rota `/portal/*` (exceto o termo e `/auth/*`) responde **403 `termo_pendente`**. Aceite grava versão, data e IP truncado. Nova versão do termo ⇒ novo aceite.
9. **Telas reaproveitam a Produção** (consultas e componentes da 007), sem cálculo novo: KPIs, produção por produto mês × ano, evolução PA, comparativo do próprio corretor contra a própria base, parcelas.
10. **Multi-seguradora no lote:** `importacoes_producao.seguradora` (text, FK para catálogo global `seguradoras(codigo, nome)`, default `'bradesco'`); o índice único de ativo vira `(tenant_id, seguradora, fonte, referencia)`. As linhas herdam pela `importacao_id`; o corretor (CPF/CNPJ) já é independente da seguradora. Nova seguradora = linha no catálogo + adapter de fonte, sem migrar linhas. O portal devolve `seguradora` em cada bloco desde já (hoje só `bradesco`).

## Modelo de dados
Migração `0007_portal_corretor` (reversível: o downgrade remove colunas, tabela, funções e restaura políticas/visão da 0002–0004; recusa descer se houver usuário `corretor`, para não deixar linha violando o CHECK antigo).

| Tabela | Campo | Tipo | Nulo? | Observação |
|---|---|---|---|---|
| usuarios | corretor_id | uuid | sim | FK `(tenant_id, corretor_id)` → corretores; CHECK da regra 2; índice `(tenant_id, corretor_id)`; incluso no GRANT de coluna a `crm_app` |
| aceites_termo | tenant_id, usuario_id, versao, aceito_em, ip_truncado | uuid, uuid, text, timestamptz, text | não (ip sim) | PK `(usuario_id, versao)`; RLS: SELECT só a própria linha; INSERT só por `portal_aceitar_termo(p_versao)` |
| seguradoras | codigo, nome | text, text | não | catálogo global sem dado de cliente; SELECT para `crm_app` |
| importacoes_producao | seguradora | text | não | default `'bradesco'`; FK `seguradoras`; índice único parcial trocado |

### RLS, funções e grants
- `usuarios` (SELECT): `TENANT AND (papel_da_sessao <> 'corretor' OR id = app_current_usuario())`. `sessoes`/`convites`/`auditoria_auth`: sem mudança de grant (crm_app não lê).
- `producao_corretor_ver`, `premio_aceito_corretor_ver`: novo ramo `OR (papel = 'corretor' AND corretor_id = (SELECT app_current_corretor()) AND importação ativa)`. Sem EXISTS em `corretores` (o corretor não lê `corretores`). `producao_vigente` (security_invoker) herda.
- `importacoes_producao_ativas`: `INTERNOS` → `INTERNOS OR papel = 'corretor'` (só metadados; nunca `resumo`).
- `corretores`, `corretor_dados_bancarios`, `interacoes_corretor`, `producao_grupo`, `vinculos_producao`, `ramos_internos`, `importacoes_producao`: **sem ramo para corretor** (continuam zero linhas).
- `producao_parcelas_ler`: ramo corretor exige `p_corretor = app_current_corretor()`; mesmo limite de 50 linhas e auditoria.
- Funções novas: `app_current_corretor()`, `auth_convidar_corretor(...)` (EXECUTE só `crm_auth`), `portal_aceitar_termo(text)` (EXECUTE `crm_app`). Ajustes por `CREATE OR REPLACE`: `auth_alterar_usuario`, `auth_sessao` (regras 4–5 e sessão curta, abaixo). Todas com `search_path` fixo e `REVOKE … FROM PUBLIC` (padrão 0006).

## Contrato da API
Router novo `/portal`, dependência `exige_papel("corretor")` + termo aceito. Rotas internas existentes já exigem papéis internos (`exige_papel`), logo corretor recebe **403** nelas.

| Método | Rota | Request | Response | Erros |
|---|---|---|---|---|
| GET | `/portal/termo` | — | `{versao, texto, aceito: bool}` | 401 |
| POST | `/portal/termo/aceite` | `{versao}` | 204 | 401, 409 versão não vigente |
| GET | `/portal/referencias` | — | `{seguradoras: [{codigo, mapa: Ref[], premio: Competencia[]}]}` | 401, 403 |
| GET | `/portal/producao` | `referencia?`, `periodo`, `seguradora?` | ficha da 007 **sem** posição/ranking/participação | 403, 404 sem vínculo |
| GET | `/portal/evolucao` | `produto`, `seguradora?` | `{serie}` | 403 |
| GET | `/portal/comparativo` | `referencia`, `modo`, `produto` | comparativo da 007 restrito ao próprio corretor, sem altas/quedas de terceiros | 403, 409 |
| POST | `/portal/parcelas/consulta` | `{competencia, busca?, pagina}` (busca no corpo) | `{itens: Parcela[], total, resumo}` | 403, 422 |
| GET | `/auth/me` | — | inclui `papel: "corretor"` e `termo_pendente` | — |

Gestor: `POST /usuarios/convites-corretor` (`{email, nome, corretor_id}`, `DbGestorAuthDep`) e na listagem de usuários o corretor vinculado. Todas as respostas do portal com `Cache-Control: no-store`.

## Superfície externa
- **Rate limit:** login/aceite já limitados no banco (0002/009). Portal: `parcelas/consulta` 30/min por sessão (mesma tabela de tentativas, chave = sessão) → 429; limite geral por IP no proxy reverso (#15).
- **Sessão do corretor:** inatividade 2 h, absoluta 24 h (internos seguem 12 h/7 d), aplicado em `auth_sessao` pelo papel. Cookie igual (HttpOnly, Secure, SameSite=Lax).
- **2FA:** **adiar** para issue própria (TOTP) antes de abrir para mais de ~20 corretores; compensação: sessão curta, termo, auditoria, limite de busca (pergunta 5).
- **Auditoria:** login/logout já em `auditoria_auth`; leitura de parcelas já em `auditoria_producao` (sem termo de busca); acrescentar `portal_ler` na ficha e comparativo (usuário, rota, referência; sem valores). Retenção 5 anos (igual `auditoria_auth`).
- **Cabeçalhos** (middleware global, beneficia todos): CSP `default-src 'self'`, `frame-ancestors 'none'`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, HSTS em produção.
- **Inventário fechado:** teste percorre `app.routes` e afirma que, com sessão de corretor, toda rota fora da lista `/portal/*`, `/auth/*`, `/health` responde 401/403 (rota nova interna sem `exige_papel` quebra o teste).
- **Frontend:** papel `corretor` só monta rotas `/portal/*`; qualquer outra URL redireciona para `/portal`. É conveniência: a garantia é a API + RLS.

## Telas (mobile primeiro)
- **Termo** (primeiro acesso): texto rolável, botão "Li e aceito"; sem aceite, nada mais abre.
- **Minha produção** (`/portal`): seletor de referência; cards de KPI (realizado, objetivo, % obj., crescimento) por produto, mês × ano; `Sparkline`. Estados `ProducaoSkeleton`/`ProducaoErro`/`ProducaoVazio` ("Sua produção ainda não foi carregada").
- **Evolução** (`/portal/evolucao`): `EChart` de linha PA por competência, Auto × RE.
- **Comparativo** (`/portal/comparativo`): ano atual × base, por produto, rótulo `base estimada`.
- **Parcelas** (`/portal/parcelas`): lista em cartões (apólice, parcela, ramo, prêmio, segurado), busca, paginação 50.
- `AppShell` enxuto (sem menu interno): nome do corretor, seguradora, "Sair". Abas inferiores no celular.

## Casos de borda
- Usuário `corretor` com `corretor_id` que o RLS não resolve (anonimizado, etapa bloqueada) → `app_current_corretor()` nulo → sessão recusada (401) e, por garantia, zero linhas.
- Corretor sem produção importada → 200 com estado vazio, nunca 404.
- Linhas ainda não vinculadas que pertencem a ele (nome cortado no Mapa) → invisíveis até o gestor vincular. O portal não sinaliza pendências (não revela existência de linhas não vinculadas); vínculo é trabalho interno.
- Troca de CPF/CNPJ na Carteira → acesso mantido (vínculo por id); produção nova liga pelo documento novo; a antiga continua ligada pelo `corretor_id` já gravado.
- Remapeamento histórico (`producao_vincular`) move linhas para outro corretor → somem do portal do anterior na próxima consulta (efeito desejado; auditado na 007).
- Corretor inativado no meio da sessão → próxima requisição 401.
- Mesmo corretor cliente de duas assessorias (dois tenants) → hoje `usuarios.email` é único global: o segundo convite com o mesmo e-mail dá 409; usa outro e-mail (pergunta 6).
- Convite para corretor de outro tenant ou inexistente → 404 sem revelar existência.
- Corretor tenta `/producao/visao-geral`, `/corretores`, `/usuarios`, `/producao/importacoes` → 403; GUC `app.papel` forjado não muda o resultado (RLS lê a sessão).

## Permissões (matriz)
| Recurso | gestor | administrativo | comercial | corretor |
|---|---|---|---|---|
| `producao_corretor`, `premio_aceito_corretor` | tudo | tudo | carteira, ativo | só o próprio, ativo |
| `premio_aceito_parcelas` (via função) | tudo | tudo | carteira | só o próprio |
| `producao_grupo`, `vinculos_producao`, `importacoes_producao` | sim | sim | não | não |
| `importacoes_producao_ativas` | sim | sim | sim | sim (metadados) |
| `corretores` e filhas, `ramos_internos` | sim | sim | carteira | não |
| `usuarios` | tenant | tenant | tenant | só a própria linha |
| convidar corretor | sim | não | não | não |

**Testes SQL como `crm_app`** (dois tenants, dois corretores A e B, linhas não vinculadas, prévia e substituído): corretor A lê só linhas de A ativas em `producao_corretor`, `premio_aceito_corretor`, `producao_vigente`; zero linhas em `producao_grupo`, `corretores`, `corretor_dados_bancarios`, `interacoes_corretor`, `vinculos_producao`, `ramos_internos`, `importacoes_producao`; uma linha em `usuarios`; `producao_parcelas_ler(B, …)` → erro/zero; sem EXECUTE em `auth_convidar_corretor`, `producao_publicar`, `producao_vincular`; GUC forjado (`app.papel='gestor'`) não amplia; tenant 2 não vê nada do 1; corretor inativado ⇒ `auth_sessao` recusa.

## Dados pessoais envolvidos
- **Nome do segurado nas parcelas do corretor:** recomendo **mostrar**: o segurado é cliente do próprio corretor, que já tem o dado como produtor da apólice; sem o nome a lista de parcelas perde utilidade. Sem CPF do segurado (não é armazenado). Retenção de 5 anos da 007 vale igual (pergunta 1).
- Base legal: execução de contrato (assessoria ↔ corretor) para os dados do corretor; legítimo interesse/execução do contrato de seguro para o nome do segurado exibido ao próprio produtor — validar com o jurídico.
- Termo de uso + aviso de privacidade no primeiro acesso, aceite registrado (regra 8). Logs nunca trazem e-mail, documento ou segurado sem máscara; auditoria sem termo de busca.
- Dados reais nunca entram no repositório, fixtures ou prompts.

## Fonte de dados
- N/A (reusa as importações da 007). APIs Bradesco por corretor (#37) entram depois como fonte `api_bradesco`, sem mudar o portal.

## Critérios de aceite
- **Dado** gestor e corretor A da Carteira **quando** o gestor convida `a@exemplo.test` vinculado a A **então** o usuário nasce com papel `corretor`, `corretor_id = A`, e o aceite cria sessão.
- **Dado** corretor A logado sem aceite **quando** chama `/portal/producao` **então** 403 `termo_pendente`; após aceite, 200 com dados só de A.
- **Dado** corretor A **quando** chama qualquer rota interna (`/producao/*`, `/corretores/*`, `/usuarios/*`) **então** 403.
- **Dado** corretor A **quando** consulta parcelas **então** vê só parcelas de A com segurado (se pergunta 1 = sim) e o acesso é auditado sem o termo de busca.
- **Dado** sessão de A **quando** o gestor inativa o usuário ou o corretor vai para `encerrado` **então** a próxima requisição retorna 401.
- **Dado** os testes SQL da matriz **quando** rodam como `crm_app` **então** todos passam; migração 0007 sobe e desce.
- **Dado** a tela no celular (360 px) **quando** abre `/portal` **então** não há rolagem horizontal e os estados vazio/erro/carregando aparecem.

## Fora do escopo
- 2FA (issue própria), notificação de login por e-mail (não há envio de e-mail), APIs Bradesco por corretor (#37), outras seguradoras além do catálogo, exportação CSV no portal, identidade única entre tenants.

## Perguntas para o Enzo (cada uma com recomendação)
1. Mostrar o nome do segurado nas parcelas do corretor? **Recomendo sim** (cliente dele; sem CPF).
2. Uma corretora PJ pode ter mais de um usuário? **Recomendo sim (N:1)**, cada pessoa com e-mail próprio.
3. Só o gestor convida, ou o comercial responsável também? **Recomendo só o gestor** no MVP (convite é ato de `crm_auth`, menor superfície).
4. Corretor `inativo` mantém acesso? **Recomendo sim** (mantém o vínculo e incentiva reativação); `encerrado`/`perdido` perdem.
5. 2FA agora ou depois? **Recomendo depois**, antes de passar de ~20 corretores; sessão curta compensa no piloto.
6. Mesmo e-mail em duas assessorias? **Recomendo não** no MVP (e-mail único global, como hoje).
7. Sessão do corretor 2 h de inatividade / 24 h absoluta? **Recomendo sim.**
8. Quem redige o termo de uso/aviso de privacidade? **Recomendo** texto curto feito pela Schmid e revisado pelo jurídico antes do piloto; o código só versiona.
