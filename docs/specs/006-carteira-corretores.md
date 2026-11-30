# Spec 006 — Carteira de corretores

- **Status:** aprovada (Enzo, 2026-11-30)
- **Issue:** #30
- **Tamanho (/maestro):** crítica (dados pessoais, dados bancários, permissões/RLS, migração)
- **Autor / data:** Claude (orquestrador) — 2026-11-30

## Objetivo
Cadastrar os corretores parceiros da Schmid (os clientes da assessoria), cada um ligado a um comercial responsável, com contatos, dados bancários para repasse, histórico de interações e pipeline de prospecção. É a base dos módulos de produção (#31) e comissões (#32).

## Regras de negócio
1. Corretor é **PF** (CPF) ou **PJ** (CNPJ). Documento é obrigatório, validado pelos dígitos verificadores e único por inquilino.
2. SUSEP é opcional no cadastro (prospecto ainda sem código) e obrigatória para passar a `ativo`.
3. Todo corretor tem exatamente **um responsável comercial** (`responsavel_id`, usuário ativo com papel `comercial`). Gestor não tem carteira própria: ele vê tudo.
4. **Etapa** do corretor (pipeline + ciclo de vida): `prospecto` → `em_contato` → `negociando` → `ativo` → `inativo` → `encerrado`; e `perdido` (prospecção sem sucesso). Ao ir para `encerrado` ou `perdido`, grava `fim_parceria_em` = hoje (é o início da contagem de retenção). Voltar para outra etapa limpa `fim_parceria_em`.
5. **Comercial** cria corretor sempre na própria carteira (responsável = ele mesmo) e edita dados e etapa só dos corretores da sua carteira.
6. **Trocar o responsável** (mover de carteira) só administrativo e gestor.
7. **Dados bancários** (banco, agência, conta, tipo de conta, chave Pix) só administrativo e gestor leem e gravam. O titular é **o próprio corretor** ou **a corretora (PJ) dele**; neste caso guarda-se razão social e CNPJ da corretora (CNPJ validado). Conta de pessoa física terceira não é aceita. Cada leitura e cada gravação gera registro de auditoria (quem, quando, qual corretor, ação), sem os valores. A tela mostra "alterado em/por" para conferência antes de qualquer repasse.
8. **Interação**: registro do contato com o corretor (tipo: ligação, WhatsApp, e-mail, reunião, visita, outro; data/hora; resumo até 2.000 caracteres). Quem vê o corretor vê e registra interações. Interação é imutável (sem editar nem apagar pela API).
9. Não existe exclusão de corretor pela API: encerra-se a parceria (etapa `encerrado`).
10. **Retenção (LGPD):** 5 anos após `fim_parceria_em` (2 anos se a etapa final é `perdido`, prospecto que nunca virou parceiro), uma rotina anonimiza o corretor: apaga contatos, endereço, nascimento, dados bancários e resumos de interações; troca nome por `Corretor anonimizado`; troca documento e SUSEP por nulo; grava `anonimizado_em`. O `id` fica, para manter produção e comissões históricas. A rotina roda por comando (`python -m app.cli anonimizar-corretores`), agendamento fica para o staging (#15).

## Modelo de dados
Migração `0003_carteira`. Todas as tabelas com `tenant_id`, `ENABLE` + `FORCE ROW LEVEL SECURITY`, padrão da 0001/0002.

| Tabela | Campo | Tipo | Nulo? | Observação |
|---|---|---|---|---|
| corretores | id | uuid | não | PK, `gen_random_uuid()`; `UNIQUE (tenant_id, id)` |
| | tenant_id | uuid | não | FK inquilinos |
| | tipo | enum `tipo_pessoa` (`pf`,`pj`) | não | |
| | nome | text | não | razão social se PJ; `CHECK btrim <> ''` |
| | nome_fantasia | text | sim | só PJ |
| | documento | text | sim | só dígitos; nulo apenas se anonimizado; `UNIQUE (tenant_id, documento)` |
| | susep | text | sim | |
| | nascimento | date | sim | só PF |
| | email, telefone, whatsapp | text | sim | e-mail canônico (minúsculo) |
| | cep, logradouro, numero, complemento, bairro, cidade, uf | text | sim | `uf` CHECK 2 letras |
| | etapa | enum `etapa_corretor` | não | default `prospecto` |
| | responsavel_id | uuid | não | FK `(tenant_id, responsavel_id)` → usuarios; índice |
| | fim_parceria_em | date | sim | |
| | anonimizado_em | timestamptz | sim | |
| | criado_em, atualizado_em | timestamptz | não | `atualizado_em` por trigger |
| corretor_dados_bancarios | corretor_id | uuid | não | PK; FK `(tenant_id, corretor_id)` |
| | tenant_id | uuid | não | |
| | banco (código COMPE 3 dígitos), agencia, conta, tipo_conta (`corrente`,`poupanca`,`pagamento`), pix | text | sim | ao menos conta completa **ou** Pix |
| | titular_tipo | enum (`corretor`,`corretora`) | não | |
| | titular_razao_social, titular_cnpj | text | sim | obrigatórios se `corretora`; CNPJ validado |
| | atualizado_em, atualizado_por | timestamptz, uuid | não | |
| interacoes_corretor | id | bigint identity | não | PK |
| | tenant_id, corretor_id | uuid | não | FK `(tenant_id, corretor_id)`; índice `(corretor_id, em desc)` |
| | autor_id | uuid | não | FK usuarios; default `app_current_usuario()` |
| | tipo | enum `tipo_interacao` | não | |
| | em | timestamptz | não | quando aconteceu (default now) |
| | resumo | text | sim | ≤ 2.000; nulo após anonimização |
| auditoria_dados_bancarios | id | bigint identity | não | PK |
| | tenant_id, corretor_id, usuario_id | uuid | não | |
| | acao | text | não | `ler` / `gravar` / `anonimizar` |
| | em | timestamptz | não | default now |

### RLS e privilégios
- Funções auxiliares `app_current_usuario()` e `app_current_papel()` (SECURITY DEFINER, STABLE, `search_path` fixo). **Nenhum GUC de identidade é confiado** (`crm_app` pode rodar `set_config` à vontade): `usuario_atual` passa a fixar também `app.sessao` (hash do token, hex) e as funções resolvem usuário e papel por `sessoes` (não expirada) → `usuarios` (ativo, não pendente, mesmo `app.tenant`). Forjar `app.usuario` ou `app.papel` não muda nada; forjar `app.sessao` exige o hash de uma sessão válida, que `crm_app` não consegue ler. Sem sessão válida → NULL → política falha fechada.
- Nas políticas, as funções entram como `(SELECT app_current_papel())` para virar initplan (avaliadas uma vez por consulta, não por linha).
- `corretores` e `interacoes_corretor`:
  - SELECT/UPDATE: `tenant_id = app_current_tenant() AND (app_current_papel() IN ('gestor','administrativo') OR responsavel_id = app_current_usuario())` (em `interacoes_corretor` via `EXISTS` no corretor visível).
  - INSERT `corretores`: comercial só com `responsavel_id = app_current_usuario()`; administrativo/gestor qualquer responsável válido.
  - UPDATE `corretores`: `WITH CHECK` com a mesma expressão do USING, então o comercial não consegue tirar o corretor da própria carteira; além disso, trigger recusa mudança de `responsavel_id` por quem não é administrativo/gestor (`42501`).
  - Trigger valida que `responsavel_id` é usuário ativo com papel `comercial` no mesmo inquilino.
  - INSERT `interacoes_corretor`: `WITH CHECK autor_id = (SELECT app_current_usuario())`; o default também vem da função, nunca do GUC.
  - `CHECK (etapa <> 'ativo' OR susep IS NOT NULL OR anonimizado_em IS NOT NULL)`.
  - DELETE: sem privilégio para `crm_app`.
- `corretor_dados_bancarios`: `crm_app` **sem nenhum privilégio direto**. Acesso só pelas funções SECURITY DEFINER `dados_bancarios_ler(corretor)` e `dados_bancarios_gravar(corretor, ...)`, que checam papel administrativo/gestor e gravam a auditoria na mesma transação.
- `auditoria_dados_bancarios`: `crm_app` sem SELECT/UPDATE/DELETE; só as funções inserem.
- Anonimização: função `corretores_anonimizar_vencidos()` executada só por `crm_owner` (CLI de migração/operação).

Migração reversível: o `downgrade` remove as tabelas, enums e funções (perde os dados da carteira; aceitável enquanto não há produção).

## Contrato da API
Todas exigem sessão; 401 sem sessão. Erros de validação sem eco do valor enviado (`validacao_sem_eco`).

| Método | Rota | Permissão | Request | Response | Erros |
|---|---|---|---|---|---|
| GET | `/corretores` | todos os papéis internos (RLS filtra) | query: `busca` (nome, documento ou SUSEP), `etapa[]`, `responsavel_id`, `pagina`, `por_pagina` (≤100) | `{itens: CorretorResumo[], total}` | 422 |
| POST | `/corretores` | comercial, administrativo, gestor | `CorretorCriar` | `Corretor` 201 | 409 documento já existe; 422 |
| GET | `/corretores/{id}` | quem vê o corretor | — | `Corretor` | 404 (também quando fora da carteira) |
| PATCH | `/corretores/{id}` | quem vê o corretor | `CorretorEditar` (sem `responsavel_id`) | `Corretor` | 404, 409, 422 (ex.: `ativo` sem SUSEP) |
| PUT | `/corretores/{id}/responsavel` | administrativo, gestor | `{responsavel_id}` | `Corretor` | 403, 404, 422 (não é comercial/gestor ativo) |
| GET | `/corretores/{id}/dados-bancarios` | administrativo, gestor | — | `DadosBancarios` ou 204 se vazio | 403, 404 |
| PUT | `/corretores/{id}/dados-bancarios` | administrativo, gestor | `DadosBancarios` | `DadosBancarios` | 403, 404, 422 |
| GET | `/corretores/{id}/interacoes` | quem vê o corretor | `pagina` | `{itens: Interacao[], total}` | 404 |
| POST | `/corretores/{id}/interacoes` | quem vê o corretor | `{tipo, em?, resumo}` | `Interacao` 201 | 404, 422 |
| GET | `/usuarios/responsaveis` | administrativo, gestor | — | `[{id, nome}]` comerciais ativos | 403 |

- `CorretorResumo`: id, tipo, nome, documento **mascarado** (`***.456.789-**` / `12.***.***/0001-**`), susep, etapa, responsável `{id, nome}`, `atualizado_em`.
- `Corretor`: todos os campos de cadastro (documento completo), responsável, etapa, `fim_parceria_em`, `anonimizado_em`. Nunca traz dados bancários.
- Fora da carteira responde **404** (não 403), para não revelar que o corretor existe.
- OpenAPI regenerado e cliente tipado do frontend (`frontend/src/api/schema.d.ts`) atualizado.

## Telas
- **Carteira** (`/corretores`): tabela com busca, filtro por etapa (chips com contagem) e, para administrativo/gestor, filtro por responsável; botão "Novo corretor". Estados: vazio ("Nenhum corretor na sua carteira"), carregando, erro.
- **Novo / editar corretor**: formulário PF/PJ (campos mudam pelo tipo), máscara e validação de CPF/CNPJ no cliente, CEP sem consulta externa.
- **Detalhe do corretor** (`/corretores/:id`): cabeçalho (nome, etapa com troca rápida, responsável), abas **Dados**, **Interações** (linha do tempo + registrar) e **Bancário** (só aparece para administrativo/gestor; valores carregam só ao abrir a aba). Botão "Trocar responsável" só para administrativo/gestor.
- Item "Carteira" no menu do `AppShell` para os três papéis internos. Visual Grafite Pro, componentes já existentes.

## Casos de borda
- Comercial abre URL de corretor de outra carteira → 404.
- Comercial tenta PATCH com `responsavel_id` → campo rejeitado (422); via SQL direto → trigger 42501.
- Comercial desativado ou trocado de papel → as próximas requisições já não veem a carteira (papel relido do banco).
- Responsável desativado: corretores continuam ligados a ele; aparecem para administrativo/gestor com aviso "responsável inativo" para redistribuir.
- Documento duplicado (inclusive formatado diferente) → 409 "Corretor já cadastrado, fale com o administrativo", sem dizer de quem é. Risco aceito: um comercial consegue saber que um CPF/CNPJ já existe em outra carteira; é o preço de não duplicar cadastro.
- Responsável que mudou de papel (deixou de ser comercial) → corretores aparecem para administrativo/gestor como "responsável inválido".
- Corretor anonimizado: só leitura; PATCH → 409; aparece como "Corretor anonimizado".
- `etapa = ativo` sem SUSEP → 422.
- Busca por documento aceita com ou sem pontuação.

## Permissões
| Ação | Comercial | Administrativo | Gestor | Corretor |
|---|---|---|---|---|
| Listar/ver | só carteira | todos | todos | nada (portal pós-MVP) |
| Criar | na própria carteira | sim | sim | não |
| Editar dados/etapa | só carteira | sim | sim | não |
| Trocar responsável | não | sim | sim | não |
| Dados bancários | não | ler/gravar (auditado) | ler/gravar (auditado) | não |
| Interações | ver/registrar na carteira | sim | sim | não |

Regra garantida no banco (RLS + funções), com testes que provam o isolamento por carteira, além da checagem na API.

## Dados pessoais envolvidos
- Identificação (nome, CPF/CNPJ, SUSEP, nascimento), contato (e-mail, telefone, WhatsApp, endereço), dados bancários (restritos), resumos de interação (texto livre).
- Finalidade: gestão da parceria e pagamento de comissões. Retenção: 5 anos após o fim da parceria, depois anonimização (regra 10).
- Logs: nunca registrar valores desses campos; documento só mascarado; dados bancários nunca. SQL já sai sem parâmetros (`hide_parameters`). Mascaramento geral de logs segue na #16.
- Lista da API traz documento mascarado; documento completo só no detalhe.
- Testes e fixtures só com dados fictícios (CPF/CNPJ gerados válidos, nomes inventados). Dados reais nunca no repositório nem em prompts.

## Fonte de dados
- Cadastro manual pelas telas. Carga inicial a partir das planilhas internas fica **fora** desta spec (ver perguntas).

## Critérios de aceite
- **Dado** um comercial A com corretor X e um comercial B **quando** B lista ou abre X (API ou SQL direto como `crm_app` com o contexto de B) **então** X não aparece / 404.
- **Dado** um administrativo ou gestor **quando** lista corretores **então** vê os de todas as carteiras.
- **Dado** um comercial **quando** cria corretor **então** o responsável é ele mesmo, mesmo que envie outro `responsavel_id`.
- **Dado** um comercial **quando** tenta trocar o responsável (API ou UPDATE direto) **então** recebe 403/422 e nada muda.
- **Dado** um comercial **quando** pede dados bancários (API ou SELECT direto na tabela) **então** recebe 403 / erro de privilégio.
- **Dado** um administrativo **quando** lê ou grava dados bancários **então** existe um registro em `auditoria_dados_bancarios` com usuário, corretor e ação, sem os valores.
- **Dado** `app.papel = 'gestor'` ou `app.usuario = <id do gestor>` forjados na conexão de um comercial **quando** consulta corretores **então** continua vendo só a própria carteira.
- **Dado** um comercial **quando** insere interação com `autor_id` de outro usuário **então** o banco recusa.
- **Dado** uma conexão sem `app.sessao` válida **quando** consulta `corretores` **então** recebe zero linhas.
- **Dado** um CPF/CNPJ inválido ou já cadastrado **quando** cria **então** 422 / 409, e a resposta não ecoa o valor.
- **Dado** um corretor `perdido` com `fim_parceria_em` há mais de 2 anos **quando** roda `anonimizar-corretores` **então** é anonimizado.
- **Dado** um corretor com `fim_parceria_em` há mais de 5 anos **quando** roda `anonimizar-corretores` **então** contatos, documento, SUSEP, nascimento, bancários e resumos ficam nulos, nome vira "Corretor anonimizado" e o id permanece.
- **Dado** um corretor encerrado há menos de 5 anos **quando** roda a anonimização **então** nada muda.
- **Dado** a migração 0003 **quando** roda upgrade, downgrade e upgrade **então** termina sem erro.
- **Dado** um comercial na tela da Carteira **quando** abre um corretor **então** a aba Bancário e o botão "Trocar responsável" não aparecem.

## Fora do escopo
- Importação das planilhas internas de corretores.
- Upload de documentos (contrato, comprovantes).
- Portal do corretor e papel `corretor` com acesso.
- Quadro kanban arrastável do pipeline (a lista com filtro por etapa cobre o MVP).
- Consulta de CEP ou CNPJ em serviço externo.
- Agendamento automático da anonimização (entra com o staging, #15).

## Triagem da revisão adversária (Claude, 2026-11-30)
O Codex ficou sem cota; a revisão foi feita pelo Claude.

| Apontamento | Decisão | Motivo |
|---|---|---|
| [ALTA] Papel relido por `app.usuario`, que `crm_app` pode forjar com `set_config` → vira gestor | Aplicar | Escalada de permissão; agora identidade vem de `app.sessao` validada em `sessoes` |
| [MEDIA] `autor_id` da interação com default do GUC, sem WITH CHECK | Aplicar | Permitia registrar interação em nome de outro usuário |
| [MEDIA] Titular e documento de terceiro na conta bancária | Aplicar com ajuste do Enzo | Titular só o corretor ou a corretora PJ dele; PF terceira não |
| [MEDIA] Função SECURITY DEFINER por linha nas políticas | Aplicar | Custo; initplan com `(SELECT ...)` |
| [MEDIA] Retenção de 5 anos para prospecto perdido | Aplicar como proposta (pergunta 6) | Minimização (LGPD); depende do Enzo |
| [BAIXA] `ativo` sem SUSEP só checado na API | Aplicar | CHECK no banco, barato |
| [BAIXA] Responsável que muda de papel fica órfão | Aplicar | Aviso na tela; sem migração automática |
| [BAIXA] 409 revela que o documento existe em outra carteira | Rejeitar | Risco aceito para evitar duplicidade |
| [BAIXA] Dupla aprovação para trocar conta bancária | Adiar | Entra na spec de Comissões (#32), onde há pagamento |
| [BAIXA] Downgrade apaga dados da carteira | Rejeitar | Ainda sem produção; registrado na spec |

## Respostas do Enzo (2026-11-30)
1. Etapas: sim.
2. Comercial cadastra corretor na própria carteira: sim.
3. Gestor vê tudo; não é responsável de carteira (responsável é sempre comercial).
4. Carga das planilhas internas: issue separada.
5. Interação = registro de contato com o corretor (ligação, WhatsApp, reunião, visita). Mantida imutável; correção se faz registrando nova interação.
6. Retenção: 2 anos para `perdido`, 5 anos para ex-parceiro.
7. Conta bancária: do corretor ou da corretora (PJ) dele.
