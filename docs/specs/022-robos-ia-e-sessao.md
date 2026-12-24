# Spec 022 — Robôs: IA no diagnóstico, sessão do Bradesco sempre ativa e aviso no celular

- **Status:** aprovada (PORTÃO 1, Enzo, 10/12/2026)
- **Issue:** #205
- **Tamanho (/maestro):** crítica (integração externa: API de IA; robôs de produção)
- **Autor / data:** maestro — 2026-12-10

## Objetivo
Reduzir as falhas dos robôs (Excelsior e Bradesco) e o tempo até alguém agir quando falham. A IA entra só onde há ganho real: explicar a falha e propor seletor novo quando o site mudar. Ela nunca age sozinha.

## Contexto (diagnóstico de 10/12, reproduzido)
- Excelsior:
  - espera `networkidle` que nunca chega (rastreadores);
  - APIs do site lentas (1–8 s);
  - `ERR_NETWORK_CHANGED` local. Tratado na t207, sem IA.
- Bradesco, 7 dias:
  - 6× `precisa_login` (o login automático pelo autofill do Chrome não passou);
  - 2× rede ou portal (`ERR_EMPTY_RESPONSE`);
  - 1× elemento vazio;
  - 1× colisão de coletas.

## Regras de negócio
1. **Novas tentativas (Bradesco):**
   - falha de rede ou portal (`ERR_*`, timeout, 5xx) tenta de novo até 3× na mesma coleta, com espera de 30 s e 120 s;
   - `precisa_login` dispara antes o relogin (regra 3);
   - a trava impede duas coletas ao mesmo tempo, e a segunda espera em vez de virar `erro`.
2. **Sessão viva (Bradesco):**
   - um timer a cada 10 min, 24h por dia (decisão do Enzo em 10/12: sessão sempre no ar; depois de uma queda são no máximo 2 logins e então só confere; #217), faz uma navegação leve no portal, no mesmo Chrome da coleta, para a sessão não expirar por inatividade;
   - não baixa nada;
   - registra a batida em `robo_batimentos` (spec 019).
3. **Relogin automático:**
   - se o keep-alive ou a coleta acharem a tela de login, o robô repete o fluxo atual: documento já preenchido, Continuar, senha do gerenciador do Chrome, vínculo;
   - até 2 tentativas, com 2 min de intervalo;
   - o robô nunca lê, digita nem guarda senha;
   - token, captcha ou troca de senha param o robô e geram o aviso da regra 5.
4. **Diagnóstico por IA (as duas seguradoras):**
   - na falha final de uma execução, o robô monta um **retrato saneado** da página:
     - árvore de elementos com tag, id, name, classes, role, rótulos e textos de títulos e botões;
     - **sem** valores de inputs, **sem** texto de nós com dígitos, e-mail ou nome próprio vindo dos dados do par;
     - só saem palavras da lista fixa do saneador, os ids exatos usados nos seletores dos nossos robôs, espaço e pontuação ASCII; o resto vira "…" (#526);
     - **sem** screenshot;
   - o retrato vai para a API da Anthropic, junto com o passo em que parou, o seletor esperado e o erro;
     - seletor que é constante dos nossos robôs vai inteiro, só por igualdade exata; os demais passam pela mesma lista;
   - a resposta é JSON com:
     - `causa`: uma de layout_mudou, lentidao, login, captcha, site_fora, dado_invalido, outro;
     - `explicacao_pt`: até 300 caracteres;
     - `seletor_sugerido`: opcional;
     - `elemento`: opcional, o número do campo ou botão provável no retrato (spec 048);
     - `confianca`: 0 a 1;
   - o resultado fica na execução e aparece na tela Saúde dos robôs, em "Últimos erros".
5. **Seletor proposto:**
   - o robô **nunca** aplica sozinho; a sugestão vira um item "Seletor proposto" para o gestor ver, com uma issue aberta automaticamente, sem dados;
   - a correção entra por PR normal.
   - A IA nunca clica, nunca decide Finalizar ou enviar, e nunca vê dado de cliente.
6. **Custo:**
   - no máximo 1 chamada por execução que falhou e 30 chamadas por dia no total;
   - modelo `claude-haiku-5-5`, com até 4k tokens de saída;
   - sem a chave `ANTHROPIC_API_KEY` no ambiente do robô, o diagnóstico fica desligado e o robô segue igual.
7. **Aviso no celular:**
   - mensagens para `precisa_login` não resolvido em 15 min, falha final de qualquer robô, canário falhando e envio indeterminado;
   - texto sem dados pessoais (robô, motivo, link para o CRM);
   - no máximo 1 aviso por motivo a cada 60 min;
   - canal: **Telegram** (bot próprio; token e chat_id só no ambiente do robô).

## Modelo de dados
- `robo_execucoes`: colunas novas
  - `diagnostico jsonb` (resposta da IA, saneada);
  - `passo text`.
- `coletas_bradesco`:
  - `diagnostico jsonb`;
  - `tentativas int`.
- Tabela `robo_avisos` (tenant, robô, motivo, enviado_em), com RLS, para o limite de 1 aviso por hora.
- Migração reversível.

## Contrato da API
- Leitura do diagnóstico nas rotas existentes da Saúde dos robôs (`/robos/...`), só para gestor e administrativo.

## Dados pessoais envolvidos
- Nenhum dado de corretora ou cliente sai para a IA nem para o canal de aviso:
  - o saneador tem teste com página fictícia cheia de CPF, CNPJ, e-mail e telefone, que prova que nada passa;
  - o saneador também remove os valores conhecidos do snapshot do par (correspondência exata).
  - nome que não esteja no snapshot também não sai, porque só passam palavras da lista fixa; as que também são nome ou sobrenome ficam fora dela.
- Traces e prints locais, da t207, ficam fora da IA.

## Critérios de aceite
- Uma falha de rede do Bradesco simulada se recupera sozinha na 2ª tentativa.
- Duas coletas simultâneas: a segunda espera, sem `erro`.
- O keep-alive roda a cada 10 min e bate o batimento; com a tela de login, dispara o relogin.
- O saneador remove 100% dos valores da página fictícia; sem chave de IA, nada quebra.
- Com resposta de IA simulada, a Saúde dos robôs mostra a explicação; a issue do seletor sai sem dados.
- O aviso respeita 1 por hora por motivo e não leva dados pessoais.
