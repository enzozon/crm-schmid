# Spec 031 — Histórico dos robôs com prints, página por robô e gamificação

- **Status:** rascunho (aguarda aprovação do Enzo)
- **Issue:** #331
- **Tamanho (/maestro):** crítica (migração + prints que podem ter dado pessoal)
- **Autor / data:** orquestrador — 2026-12-14

## Objetivo
Na tela `/robos`, o gestor abre cada robô e vê as 3 últimas rodadas, com sucesso ou falha. Cada rodada traz prints, um resumo e, se falhou, o motivo em português e o que fazer. A última rodada aparece em destaque. A tela ganha visual moderno, animações e gamificação no estilo do card de ritmo da meta Bradesco (`RitmoMetaCard`).

## Regras de negócio
1. **Rodada** é um ciclo do robô que fez algo: processou ao menos 1 par, coletou, fez backup ou falhou. Um ciclo vazio ("nada a fazer") não vira rodada, para não apagar o histórico útil.
2. Guardamos só as **3 últimas rodadas por robô e por tenant**. Ao registrar a 4ª, a mais antiga e os prints dela são apagados. Teto de 30 dias: rodada mais velha que isso some, mesmo que o robô tenha parado.
3. Cada rodada tem de 0 a 21 prints, sem máscara: os da prévia mais o print final, no sucesso e na falha (seção "Prints sem máscara"). A coleta Bradesco guarda os prints dela. Robô sem tela (backup, canario) registra rodada sem print.
4. `resumo` é texto técnico curto (até 300 caracteres) **sem dado pessoal**: contagens e passos, nunca nome, CPF/CNPJ, e-mail ou telefone.
5. `motivo` é um código estável (`captcha`, `sessao_meia`, `mapa_500`, …). Um dicionário no backend traduz cada código para título, explicação ("por quê") e ação sugerida. Código desconhecido mostra o código cru e "sem explicação cadastrada".
6. O estado da tela se atualiza sozinho a cada 30 s, sem recarregar a página.

## Prints sem máscara (#370, aprovado em 21/12/2026)
Esta seção vale sobre qualquer trecho anterior desta spec e das specs 024, 025, 027, 028 e 034 que fale de máscara ou de "só o gestor".
- Os prints saem **sem máscara**, com os dados preenchidos. A captura é da página inteira, em todos os robôs que abrem página e na coleta Bradesco.
- Os prints da prévia (ou da falha) também entram na rodada, seguidos do print final. O limite por rodada passa de 5 para 21 (até 20 da prévia e um final).
- Leitura: gestor, administrativo e comercial do próprio tenant. O papel corretor e o portal nunca leem: a API devolve 403 e o banco recusa. O comercial abre em `/robos` só o histórico, sem estado, fila nem disparo.
- Cada print entregue grava em `auditoria_cadastro` quem abriu, quando e qual (`ver_print_previa` ou `ver_print_rodada`; `print_de` = execução ou rodada, `print_n` = número). Sem o registro, a imagem não sai. A galeria carrega as miniaturas ao abrir a página, e isso já conta como abertura.
- A retenção não muda: 3 rodadas e 30 dias no histórico, 24 h na prévia.
- O retrato enviado à IA de diagnóstico continua saneado, sem dado pessoal, e nenhum print vai para a IA.
- Migração 0066: colunas e ações novas na auditoria, funções `cadastro_ver_print` e `robo_ver_print_rodada`, leitura de `robo_rodadas` pelo comercial. O downgrade recusa se já houver print aberto registrado.

## Modelo de dados
| Tabela | Campo | Tipo | Nulo? | Observação |
|---|---|---|---|---|
| robo_rodadas | id | uuid | não | PK, `gen_random_uuid()` |
| | tenant_id | uuid | sim | FK `inquilinos`; nulo = rodada global (backup, canário), que todos os tenants veem e nunca tem print (CHECK) |
| | robo | text | não | CHECK nos robôs de `LIMITES` (`app/robos/rotas.py`) |
| | iniciada_em / terminada_em | timestamptz | não | |
| | resultado | text | não | CHECK `ok`, `parcial`, `erro` |
| | resumo | text | não | ≤ 300 caracteres, sem dado pessoal |
| | motivo | text | sim | código; nulo quando `ok` |
| | detalhe | jsonb | não | contagens (`{"pares": 3, "erros": 1}`), default `{}` |
| | prints | text[] | não | nomes `1.png`…`21.png`, CHECK de 0 a 21 itens |

Índice `(robo, tenant_id, terminada_em desc)`. RLS: o `crm_app` só lê (SELECT), só papéis internos, e só as rodadas do próprio tenant e as globais; a escrita passa por função `SECURITY DEFINER` `robo_registrar_rodada(...)`. Ela insere, apaga o excedente (>3 por robô e tenant ou >30 dias) e devolve os ids apagados, para o chamador apagar as pastas.
Prints em disco: `$CRM_RAIZ/robo-historico/<robo>/<id>/<n>.png` (padrão `~/.local/state/crm`), fora do repositório e do banco.
`robo_rodadas_resumo(robo, tenant_id, primeira_em, ultima_falha_em)`, única por `(robo, tenant_id)`, com a mesma RLS, atualizada pela mesma função; `dias_sem_falha = hoje - coalesce(ultima_falha_em, primeira_em)` (`parcial` não é falha).
Migração 0058: reversível (o downgrade apaga as tabelas e a função; pastas com mais de 30 dias saem em `limpar_prints()`, órfãs no expurgo).

## Contrato da API
| Método | Rota | Permissão | Response | Erros |
|---|---|---|---|---|
| GET | `/robos` | gestor, administrativo | igual hoje + `dias_sem_falha: int \| null` e `ultima_rodada: {resultado, terminada_em} \| null` por cartão | |
| GET | `/robos/{robo}/rodadas` | gestor, administrativo, comercial | `Rodada[]` (≤ 3, a mais nova primeiro) | 404 robô desconhecido |
| GET | `/robos/{robo}/rodadas/{id}/prints/{n}` | gestor, administrativo, comercial (registrado) | PNG, `Cache-Control: no-store` | 403, 404 (inclui rodada de outro tenant) |
| GET | `/robos/motivos` | gestor, administrativo, comercial | `{codigo: {titulo, explicacao, acao}}` | |

`Rodada = {id, robo, iniciada_em, terminada_em, duracao_s, resultado, resumo, motivo, motivo_info: {titulo, explicacao, acao} | null, detalhe, prints: int}`. `prints` é a quantidade.

## Gravação pelos robôs
Helper único `app/robos/historico.py`: `registrar_rodada(robo, iniciada_em, resultado, resumo, motivo=None, detalhe=None, prints=[Path | bytes], *, tenant)`; a fila passa o tenant da execução, e `tenant=None` é rodada global, sem print. Ele copia os PNGs para a pasta da rodada, chama a função do banco e apaga as pastas excedentes. Nunca derruba o robô: um erro aqui só vira log sem dado pessoal. CLI `robo-rodada` para o coletor Bradesco (`deploy/local/bradesco.sh`) (com `--tenant`) e para o backup (sem), no mesmo modelo de `robo-bater`.

## Telas
- **/robos (visão geral):** card herói "Saúde da frota" (anel animado com contador crescente; pontuação = média da `taxa_7d` dos robôs no ar, zerada para parado/com erro), confete quando todos estão no ar com 7 dias sem falha (respeita `prefers-reduced-motion`). Cada robô tem um cartão: estado com pulso suave, selo "N dias sem falha" (sequência), mini-linha das 3 últimas rodadas (bolinhas verde/âmbar/vermelha) e link para a página do robô. A lista de erros e os seletores propostos continuam.
- **/robos/:robo:** cabeçalho com estado e próxima execução. A última rodada vem em destaque: prints grandes com ampliação (lightbox), resumo e, se falhou, o bloco "o que aconteceu / por quê / o que fazer". As outras 2 rodadas vêm menores, abaixo, em linha do tempo.
- Estados: carregando (skeleton), vazio ("ainda sem rodadas registradas"), erro da API.
- Animações só em CSS (`@keyframes` como `ritmo-*` em `global.css`), sem biblioteca nova.

## Casos de borda
- Robô sem rodada → página com estado vazio. O cartão mostra "sem histórico".
- Print apagado do disco, mas presente no banco → 404 no PNG; a tela mostra "print indisponível".
- Duas rodadas terminadas no mesmo segundo → desempate por `id`.
- Falha ao gravar o print → rodada registrada sem print.

## Permissões
- Ver estado: gestor e administrativo. Ver rodadas, motivos e prints (inclusive `GET /robos/execucoes/{id}/prints/{n}`): todos os papéis internos.

## Dados pessoais envolvidos
- Os prints podem mostrar dados de corretoras e sócios (nome, CNPJ/CPF, e-mail). Finalidade: diagnosticar o robô. Acesso: papéis internos do mesmo tenant, com registro de quem abriu. Retenção: 3 rodadas por robô e tenant, no máximo 30 dias.
- Testes com dados e imagens fictícios. Nada de print real em repositório, issue ou PR.

## Fora do escopo
Histórico maior que 3 rodadas, vídeo, notificações novas e vistoria Youse como robô da tela.
