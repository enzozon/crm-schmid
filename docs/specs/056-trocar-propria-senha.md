# Spec 056 — Trocar a própria senha e registrar senha errada

- **Status:** implementada, aguardando ok do Enzo para o merge
- **Issue:** #415 (auditoria S13)
- **Tamanho (/maestro):** crítica (autenticação e migração de banco)
- **Autor / data:** Claude (executor t415) — 2026-12-23

## Objetivo
Hoje só o gestor redefine o acesso, e uma senha errada não deixa rastro na auditoria. O usuário
logado passa a trocar a própria senha informando a atual, e cada senha errada conferida vira
registro para o gestor.

## Regras de negócio
1. A troca pede a senha atual pela `reautenticar` (spec 013, regra 7), com o limite de tentativas do
   login. Acerto zera o contador do e-mail; erro conta.
2. A senha nova segue a regra existente (12 a 256 caracteres) e não pode ser igual à atual.
3. A troca encerra as outras sessões do usuário e mantém a atual. O 2FA não muda. Entradas em
   andamento abertas com a senha antiga (desafio de 2FA) deixam de valer, pela `credencial_versao`.
4. Vale para todos os papéis, inclusive o corretor do portal, que usa o mesmo login.
5. Eventos novos em `auditoria_auth`: `senha_trocada`; `login_falha` (senha errada no login);
   `senha_falha` (senha atual errada na troca de senha, na troca do autenticador ou ao zerar o 2FA de
   outra pessoa, porque o registro fica na `reautenticar`). As duas falhas contam como evento de
   segurança no painel.
6. E-mail que não existe não gera registro: a auditoria é por inquilino e não há inquilino a quem
   mostrar. A conta desativada ou com convite pendente gera; a conta de sistema, não.
7. Tentativa bloqueada (429) não gera registro. Para quem não sabe a senha, o teto é o do limite que
   já existe: em 15 minutos, 5 por e-mail e IP, 20 por e-mail e 30 por IP. Não há teto para quem sabe
   a própria senha: o acerto zera o contador, e alternar erros e acertos continua gerando registros,
   só da própria conta e no próprio inquilino.

## Decisões
- **Resposta e tempo iguais com ou sem conta.** O login chama a mesma função do banco nos dois
  casos, depois do Argon2. A gravação usa `synchronous_commit = off` só nessa transação: sem isso, a
  espera pelo disco só existiria para conta real e denunciaria o e-mail. Custo: uma queda do servidor
  pode perder os registros da última fração de segundo. Resta a diferença de um INSERT, bem menor que
  a variação do Argon2. A medição de tempo foi feita sem espera de disco (o banco local roda com
  `fsync` e `synchronous_commit` desligados): ela não mostra o ganho do `off`. Os testes provam só que
  o `off` vale na gravação da falha e não passa para o resto da sessão.
- **A troca no banco exige a versão da credencial** lida junto com o hash conferido. Se a credencial
  mudou no meio (redefinição pelo gestor, outra troca), nada é gravado.
- **Só `crm_auth` executa as funções novas** (spec 009). `crm_app` não troca senha nem grava falha.

## Modelo de dados
Sem tabela nova. Migração 0099:

| Função | Papel | O que faz |
|---|---|---|
| `auth_trocar_senha(bytea, integer, text, text)` | `crm_auth` | valida a sessão, grava o hash, encerra as outras sessões e audita |
| `auth_senha_errada(text, text, text)` | `crm_auth` | audita a falha se o e-mail existe |
| `auditoria_auth_listar`, `painel_gestor_resumo` | `crm_app` | mesmas funções, com os eventos novos |

Reversível: a descida apaga as duas funções e devolve as listas da 0014. Os registros já gravados
ficam (a tabela aceita qualquer evento).

## Contrato da API
| Método | Rota | Permissão | Request (schema) | Response (schema) | Erros |
|---|---|---|---|---|---|
| POST | `/auth/senha` | qualquer sessão ativa | `TrocarSenhaIn` (`senha_atual`, `senha_nova`) | 204 | 401, 409, 422, 429, 503 |

## Telas
- `/trocar-senha`: senha atual, nova e confirmação; erro no campo certo, com foco nele; aviso de
  sucesso. Entrada pelo menu do usuário ("Trocar senha") e, no portal, por Minha conta.
- Auditoria: rótulos e filtro dos três eventos.

## Casos de borda
- Senha atual errada → 401, registro `senha_falha`, nada muda.
- Tentativas esgotadas → 429 com `Retry-After`, sem Argon2 e sem registro.
- Sessão encerrada durante a troca → 401; credencial alterada durante a troca → 409.

## Permissões
- Cada um troca só a própria senha: o alvo sai da sessão, nunca do corpo.
- `auditoria_auth` segue com RLS e sem acesso direto; a leitura é do gestor, no próprio inquilino.

## Dados pessoais envolvidos
- Na auditoria, só o e-mail mascarado e o IP truncado, por 5 anos. Senha, hash e token nunca vão para
  log, erro ou auditoria.

## Critérios de aceite
- **Dado** duas sessões do usuário **quando** ele troca a senha em uma **então** só essa continua, a
  senha antiga deixa de entrar e a nova entra.
- **Dado** a senha atual errada **quando** tenta trocar **então** 401, nada muda e há `senha_falha`.
- **Dado** a senha nova igual à atual **então** 422.
- **Dado** seis tentativas erradas **então** a sexta é 429 e há cinco registros.
- **Dado** login com senha errada **então** a resposta é idêntica com e sem conta, e só a conta real
  gera `login_falha`, com e-mail mascarado.
- **Dado** o gestor de outro inquilino **quando** lista a auditoria **então** não vê esses registros.

## Fora do escopo
- Recuperar senha esquecida sem o gestor.
- Avisar por e-mail que a senha mudou.
- Força da senha além do tamanho, ou consulta a senhas vazadas.
