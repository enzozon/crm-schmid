# Spec 015 — Painel do gestor: auditoria, acessos e 2FA opcional no início

- **Status:** aprovada (Enzo, 2026-12-03)
- **Issue:** #74
- **Tamanho (/maestro):** crítica (autenticação, permissões, dados pessoais)
- **Autor / data:** Claude (orquestrador) — 2026-12-03

## Objetivo
Pôr o CRM interno no ar para a equipe da Schmid:
- só entra quem tem e-mail `@tschmid.com.br`;
- `suporte@tschmid.com.br` é o administrador (papel `gestor`);
- o gestor tem uma tela de auditoria e um painel com os acessos, a criação de usuários e os eventos de segurança;
- o 2FA fica **opcional** até o Enzo autorizar a exigência.

## Regras de negócio
1. **Barreira de domínio (decisão do Enzo, 03/12).**
   - O Cloudflare Access continua na frente de `crm.tschmid.com.br`, liberando só `Emails ending in @tschmid.com.br`, com código por e-mail e sessão de 24 h (spec 014). Isso não muda código.
   - No CRM, convite para papel interno (`gestor`, `administrativo`, `comercial`) só para e-mail do domínio configurado em `DOMINIO_EMAIL_INTERNO` (produção: `tschmid.com.br`). Fora do domínio, a criação falha com 422, sem auditoria de criação.
   - Convite do papel `corretor` (portal, spec 010) não passa pela regra, porque corretor externo usa o próprio e-mail. O portal terá outro hostname (fora do escopo).
   - O login não confere o domínio: o Access já barra, e um usuário antigo de fora do domínio pode ser desativado pelo gestor.
2. **2FA opcional por inquilino.**
   - Uma nova coluna `inquilinos.mfa_exigido` (boolean, padrão `true`, que mantém o comportamento da spec 013) decide se o segundo fator é exigido.
   - Com `false`, o login só com senha gera sessão completa para quem não tem fator cadastrado. Quem já cadastrou o fator continua tendo que apresentá-lo.
   - O cadastro voluntário em "Minha conta" continua disponível.
   - Ao religar (`true`), cada usuário sem fator recebe a carência de 7 dias da spec 013, contada a partir do momento em que a exigência foi religada.
   - A troca é feita só pela CLI do operador, com `crm_owner`: `python -m app.cli mfa-exigido <on|off>`. A troca grava o evento `mfa_politica_alterada` na auditoria. Não há botão no CRM nesta fase.
3. **Administrador `suporte@tschmid.com.br`.** O gestor ativo de hoje convida `suporte@` como `gestor`, pelo fluxo de convite que já existe. Antes disso, o Enzo libera temporariamente o e-mail desse gestor no Access.
   - O gestor de hoje é o Enzo (confirmado em 03/12); ele convida o `suporte@` e mais 2 gestores do domínio. Não há código novo.
   - Depois que o `suporte@` entrar, o gestor antigo pode ser desativado pela tela de Usuários.
4. **Painel (gestor).**
   - Cards de 7 e 30 dias:
     - acessos (`login_ok`);
     - usuários ativos;
     - convites pendentes;
     - convites criados;
     - eventos de segurança (`mfa_falha`, `mfa_bloqueio`, `acesso_revogado`, `papel_alterado`, `mfa_reset_operacional`, `mfa_politica_alterada`).
   - Gráfico de acessos por dia nos últimos 30 dias, com a contagem por dia.
   - "Último acesso" de cada usuário: e-mail, papel e data e hora.
   - "Acessos ao site", no sentido de visitas às páginas, ficam no Cloudflare Analytics e não são duplicados aqui.
5. **Auditoria (gestor).**
   - Lista paginada (50 por página, a mais recente primeiro) de `auditoria_auth` com data e hora, evento, ator, alvo, e-mail mascarado e IP truncado, como foram gravados na spec 012.
   - Filtros: período (padrão de 30 dias, no máximo 366), tipo de evento e usuário.
   - Somente leitura. A tela não altera nem apaga nada.

## Modelo de dados
- Migração `0014`: `ALTER TABLE inquilinos ADD COLUMN mfa_exigido boolean NOT NULL DEFAULT true` e `mfa_exigido_desde timestamptz`.
- O `CORTE` da 0011 passa a aceitar a sessão quando `NOT tenant.mfa_exigido AND NOT usuário_tem_fator`. Recriar as funções que usam o corte com `CREATE OR REPLACE`, mantendo assinatura, `search_path` fixo e grants. O downgrade restaura as versões da 0011 e remove as colunas.
- Funções de leitura `SECURITY DEFINER`, só para `crm_app`: `painel_gestor_resumo(p_dias int)`, `painel_gestor_acessos_por_dia(p_dias int)`, `painel_gestor_ultimo_acesso()` e `auditoria_auth_listar(p_de, p_ate, p_evento, p_usuario, p_limite, p_offset)`.
  - Cada uma confere, dentro da função, gestor ativo do inquilino da sessão (`app_current_usuario`). Caso contrário, `CR403`.
  - Nenhuma concede `SELECT` direto em `auditoria_auth` ao `crm_app`: a tabela continua só com INSERT (0009).

## Contrato da API
- `GET /api/painel/resumo?dias=7|30` → `{acessos, usuarios_ativos, convites_pendentes, convites_criados, eventos_seguranca}`
- `GET /api/painel/acessos-por-dia?dias=30` → `[{dia: date, acessos: int}]`
- `GET /api/painel/ultimo-acesso` → `[{usuario_id, email, nome, papel, ultimo_acesso_em | null}]`
- `GET /api/auditoria?de&ate&evento&usuario_id&pagina` → `{itens: [{em, evento, ator_usuario_id, ator_email_mascarado, usuario_id, email_mascarado, ip_truncado}], pagina, tem_proxima}`
- Todas: sessão completa de gestor. Respondem 403 para outro papel, 401 sem sessão e 422 para filtro inválido (período acima de 366 dias, evento fora da lista ou `dias` fora de 7 ou 30).
- `POST /api/convites` (já existe): 422 `dominio_nao_permitido` para papel interno fora do domínio.

## Telas
- Menu "Painel" e "Auditoria", visíveis só para o gestor.
  - **Painel:** cards, gráfico de acessos por dia (ECharts, com os componentes de `components/producao` reaproveitados) e tabela de último acesso.
  - **Auditoria:** filtros, tabela e paginação, com estados de carregando, vazio e erro.
- **Convite:** mensagem clara quando o domínio não é permitido.

## Casos de borda
- Usuário com fator e inquilino com `mfa_exigido=false` → continua pedindo o fator.
- Religar com usuário em sessão sem fator → as sessões antigas valem até o fim da carência de 7 dias e, depois, exigem o cadastro.
- Auditoria com usuário apagado ou anonimizado → mostra o e-mail mascarado gravado, sem buscar o atual.
- Inquilino sem eventos → cards zerados e gráfico vazio, sem erro.

## Permissões
Somente `gestor` com sessão completa vê Painel e Auditoria. O isolamento por inquilino fica nas funções SQL. Os testes provam:
- outro papel recebe 403;
- outro inquilino não aparece;
- `crm_app` não tem `SELECT` direto em `auditoria_auth`.

## Dados pessoais envolvidos
- E-mail do usuário interno: aparece por inteiro no último acesso, porque o gestor já vê isso na tela de Usuários. Na auditoria, aparece mascarado, como gravado.
- IP truncado.
- Nenhum CPF, telefone ou documento.
- Os logs de aplicação não registram o conteúdo das respostas.

## Fonte de dados
`auditoria_auth`, `usuarios`, `convites`, `sessoes` e `inquilinos`. Testes só com dados fictícios.

## Critérios de aceite
- **Dado** inquilino com `mfa_exigido=false` **quando** usuário sem fator faz login com senha **então** recebe sessão completa, e o evento `login_ok` é gravado.
- **Dado** `mfa_exigido=false` **quando** usuário com fator faz login **então** o desafio do 2FA continua sendo exigido.
- **Dado** a CLI `mfa-exigido on` **quando** usuário sem fator faz login **então** recebe carência de 7 dias a partir da troca, e o evento `mfa_politica_alterada` aparece na auditoria.
- **Dado** gestor **quando** convida `fulano@gmail.com` como `comercial` **então** recebe 422 `dominio_nao_permitido`; como `corretor`, a criação segue o fluxo da spec 010.
- **Dado** gestor **quando** abre o Painel **então** vê os cards de 7 e de 30 dias, que batem com a contagem direta em `auditoria_auth` no teste.
- **Dado** `comercial` ou `administrativo` **quando** chama `/api/painel/*` ou `/api/auditoria` **então** recebe 403 e não vê o menu.
- **Dado** dois inquilinos **quando** o gestor A consulta a auditoria **então** só vê eventos de A.
- **Dado** filtro de 400 dias **então** recebe 422.
- Migração 0014 para cima e para baixo, com os testes de 2FA da spec 013 verdes com `mfa_exigido=true`.

## Decisões
- Access mantido como barreira de domínio, e no CRM só o convite confere o domínio. Isso evita trancar o gestor atual, que é de fora do domínio.
- Política de 2FA por inquilino no banco, e não por variável de ambiente: o corte é aplicado no SQL (0011) e precisa ser consistente entre as funções.
- Visitas às páginas ficam no Cloudflare Analytics e não são duplicadas no CRM.

## Fora do escopo
Botão de ligar o 2FA no CRM, exportação da auditoria, auditoria das outras tabelas (`auditoria_revisao`, `auditoria_portal`, `auditoria_dados_bancarios`, para uma próxima etapa), alertas por e-mail e o portal do corretor em outro hostname.
