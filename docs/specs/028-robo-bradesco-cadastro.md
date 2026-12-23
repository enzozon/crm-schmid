# Spec 028 — Robô Bradesco: pré-credenciamento de corretora PJ

- **Status:** aprovada (decisões do Enzo e do orquestrador de 12/12/2026). Implementação
  só depois da spec 026 mesclada.
- **Issue:** #287
- **Tamanho (/maestro):** crítica (envio irreversível a site externo, dados pessoais de sócios,
  dados bancários, anexos, migração)
- **Autor / data:** executor (Claude) — 2026-12-12
- **Depende de:**
  - 026 (sócios, campos da Receita e documentos por sócio, em paralelo na `.worktrees/t285`);
  - 017i/017j (fila com lease, prévia com hash, aprovação, intenção, `envio_indeterminado`,
    canário), 022 (diagnóstico e avisos), 024 (prints da prévia);
  - 025 (`seguradora_tem_robo`, reivindicação filtrada por seguradora, catálogo por robô, bytes
    gerados guardados em `robo-anexos`).
- **Material (fora do git, `.orq/material/sites/`):** `bradesco.md` (mapa do site e do bundle) e
  `bradesco-status.md` (caminhos de acompanhamento sem captcha).

## Objetivo
Hoje a equipe preenche à mão o pré-credenciamento da corretora no site público do Bradesco
("Seja um corretor"): um formulário longo com sócios e anexos. O robô faz esse trabalho no padrão
da Excelsior: preparar, prévia com prints, aprovação do gestor amarrada ao hash, envio
idempotente. Depois ele acompanha o andamento sem captcha e guarda o protocolo no par.

## O site, no que importa ao robô
- Página pública `https://www.bradescoseguros.com.br/clientes/atendimento/seja-um-corretor`.
  App Angular 21 dentro do IBM WebSphere Portal, sem iframe, rotas por hash. Sem login e sem
  captcha no cadastro. O estado entre telas fica no `history.state` do roteador: o robô anda tela
  a tela e nunca abre `#/pessoa-juridica` direto.
- Rotas: `#/credenciamento` (tipo de pessoa e CNPJ) → `#/lista-sucursal` → `#/pessoa-juridica`
  (formulário único) → `#/protocolo`. `#/acompanhamento` tem reCAPTCHA e o robô nunca abre.
- Back-end (BFF) em `https://susc.bradescoseguros.com.br/V2/bssi-bff-cadastro-api/v1/` e
  `.../v2/icmc-bff-receitasusep/v1/`. O robô dirige a interface e nunca chama a API direto.
- O passo 2 só avança com o CNPJ **ativo na Receita** e, para matriz, **SUSEP ativa**. Sem CNPJ
  real o formulário não abre: o passo 4 só foi lido no bundle, nunca visto na tela.
- **Anexos sobem ao servidor na seleção do arquivo** (`save-file/`), antes do envio. Por isso o
  preparar não anexa nada.
- **"Salvar" do sócio é local** (conferido no bundle: `onAdicionarSocio` só emite o sócio para a
  lista da tela, sem chamada ao servidor). Mas ele **exige os anexos do sócio já enviados**
  (`validaFormAnexoSocio`). Logo, no preparar o sócio é preenchido, fotografado e cancelado; a
  inclusão na lista só acontece no finalizar.
- O botão do formulário é um só: o 1º clique ("Validar") valida no cliente e mostra a tela
  "Validação do Dados"; o 2º ("Salvar") envia `cadastro/pj/`. O "Validar" exige antes os 4 anexos
  da empresa (`validacaoAnexosForm`): **também só no finalizar**.

## Regras de negócio
1. **Fila, lease e worker (iguais à 025, regra 1):**
   - uma execução ativa por par em `robo_execucoes`, `FOR UPDATE SKIP LOCKED`, filtrada pela
     seguradora `bradesco`;
   - `preparar`: até 3 tentativas, esperas de 10 s e 30 s, só para motivos transitórios
     (regra 13); `finalizar`: 1 tentativa, nunca refeita sozinha;
   - worker próprio `python -m app.robos.bradesco_cadastro --intervalo 30`, serviço
     `crm-robo-bradesco-cadastro.service`. Lease do preparar 2400 s; do finalizar 1800 s (refaz
     tudo e sobe até ~10 anexos);
   - Chromium headless próprio, sem perfil e sem sessão. **Nunca** o Chrome do robô de coleta
     (perfil `chrome-bradesco`, CDP 9223) nem os serviços `crm-bradesco*`. O identificador do
     robô é `bradesco_cadastro`, para não se misturar com a coleta (`bradesco`) no catálogo, nos
     avisos e na Saúde dos robôs.
2. **Disparar (preparar):** rota e função de hoje (`POST /cadastros/pares/{id}/robo`,
   `cadastro_disparar_robo`), gestor e administrativo; par `bradesco` em `pronto_para_envio`, com
   aceite cuja Ciência inclui o Bradesco; sem `duplicado_de` pendente. `seguradora_tem_robo`
   ganha `'bradesco'`.
3. **Conferências no CRM, antes de abrir o navegador** (`conferir_antes`, parada sem tocar no
   site):
   - status, aceite e config como na Excelsior (`bloqueado`: `status_invalido`, `sem_aceite`,
     `seguradora_sem_robo`; `revisao_manual`: `config_incompleta`);
   - campos da empresa (regra 4), sócios e composição (regra 5), proposta de atuação (regra 6),
     documentos (seção Anexos), banco e Simples (mapa de campos). Cada falha vai para
     `revisao_manual` com o motivo da tabela da regra 14. O `diagnostico.explicacao_pt` diz qual
     campo e de qual sócio (posição), nunca o valor.
4. **Formatos (o robô transforma só o que é máscara; o resto vai para revisão):**
   - **Razão social:** tira acentos (NFKD), remove todo caractere fora de `[A-Za-z0-9 ]` e
     junta espaços (`"Seguros & Cia. Ltda."` → `"Seguros Cia Ltda"`). Acima de 40 caracteres, abrevia
     palavras de uma lista fixa (`CORRETORA` → `CORR`, `SEGUROS` → `SEG`…) até caber; se não couber →
     `razao_social_longa`. A prévia mostra o valor transformado.
   - **Só máscara:** CNPJ, CPF, CEP, telefones, RG, inscrição municipal, agência e conta perdem
     `.`, `-`, `/` e espaços. Sobrou caractere fora do padrão do site → `formato_invalido`.
   - **Limites do site** (fora deles → `formato_invalido`, sem truncar): número
     `^[A-Za-z0-9 ]+$` até 20 (`"S/N"` → `"SN"` é máscara aceita); complemento até 10;
     logradouro até 100; bairro até 40; e-mail até 120 e regex do site; RG até 16 alfanumérico;
     órgão emissor até 20; nome do sócio até 120; inscrição municipal `^[0-9A-Za-z]+$`.
   - **Celular** obrigatório com 11 dígitos: `whatsapp`, senão `telefone` se tiver 11 dígitos;
     senão `celular_ausente`. Telefone fixo (10 dígitos) é opcional.
   - **Datas** (`input[type=date]`): `yyyy-mm-dd`. Fundação e emissão do RG não podem ser
     futuras → `formato_invalido`.
   - **Valores em reais** (capital, quotas): digitados como centavos, só dígitos, e a diretiva de
     moeda do site formata. A leitura de volta tem de bater com o centavo.
5. **Sócios e composição (dados da spec 026, `pedido_socios`):**
   - pedido sem sócio (pedido antigo, anterior à 026) → `faltam_dados_socios`;
   - composição aceita pelo site, conferida antes: **exatamente 1 `com_susep` e 0 ou mais
     `sem_susep`**, ou **exatamente 1 `responsavel_tecnico` e 1 ou mais `sem_susep`**. Outra
     combinação → `composicao_societaria_invalida`;
   - `sem_susep` e `com_susep` com `quota > 0`; o responsável técnico não leva quota (o site
     dispensa). Soma das quotas ≠ `capital_social` (em centavos) → `capital_diferente_das_quotas`;
     `capital_social` vazio ou zero → `capital_ausente`;
   - todo sócio é pessoa física (a 026 só tem CPF). Campos obrigatórios: CPF com DV, nome,
     nascimento, RG, órgão, UF e data de emissão do RG, celular, e-mail e endereço completo
     (complemento opcional). Faltou → `faltam_dados_socios`;
   - `com_susep` e `responsavel_tecnico` exigem `susep` de 9 dígitos → `socio_susep_ausente`;
   - no site o SUSEP e o ramo do sócio vêm da consulta SUSEP pelo CPF; o robô confere o SUSEP
     lido com o do pedido (`socio_susep_divergente`) e o ramo marcado (V ou T) vai para a prévia;
   - limite de 15 sócios (prints, regra 9) → acima, `socios_demais`.
6. **Proposta de atuação (≥ 1 obrigatório no site):** vem do `foco` do pedido pela tabela
   `valores_fixos.proposta_por_foco` (config, editável pelo gestor, dentro do hash). Proposta
   aprovada:

   | Foco no CRM | Checkbox no Bradesco (`formControlName`) |
   |---|---|
   | Automóvel Individual | Automóvel (`produtoAuto`) |
   | Automóvel Frota | Automóvel (`produtoAuto`) |
   | Residencial | Residencial (`produtoRE`) |
   | Empresarial (abaixo de R$30MM de IS) | Residencial (`produtoRE`, ramos elementares) |
   | Empresarial (acima de R$30MM de IS) | Residencial (`produtoRE`) |
   | RD Máquinas e Equipamentos | Residencial (`produtoRE`) |
   | Saúde e benefícios | Saúde (`produtoSaude`), Dental (`produtoDental`), Vida (`produtoVida`) |
   | Garantia | — (sem equivalente) |
   | Consórcio | — (sem equivalente) |

   Previdência (`produtoPrevidencia`) nunca sai do foco: só se o gestor puser na tabela. Foco que
   não gera nenhum produto → `proposta_vazia`.
7. **Preparar: preenche tudo e para antes de "Validar"; nada é anexado nem salvo.** Passo a
   passo, cada espera por uma condição concreta com teto (regra 13):
   1. abre a página; se aparecer o banner de cookies, clica em recusar (ou "Aceitar Cookies" se
      for o único); clica no 1º "Clique aqui" (`button.bs-button`, nth 0). Espera `#/credenciamento`
      e `#cnpj`;
   2. clica no `mat-radio-button` "Jurídica", digita o CNPJ em `#cnpj` com atraso por tecla e dá
      Tab. Espera "Avançar" (`button[type=submit]`) habilitado **ou** uma mensagem de erro:
      "falha na autenticação de dados" → `receita_nao_localizada`; "Susep inválida." →
      `susep_invalida`; SUSEP indisponível → `susep_indisponivel`. CNPJ de filial (não `0001`)
      → `filial_nao_suportada` (o robô só cadastra matriz). **Print `documento`**;
   3. clica "Avançar" (texto conferido) e espera um de: `#/lista-sucursal`; "cadastro em
      andamento" → `cadastro_em_andamento` (bloqueio); "já possui cadastro" → `ja_cadastrado`
      (bloqueio); 429 → `limite_consultas`; 504 → `servico_indisponivel`;
   4. lista de sucursais: marca o radio `flagFiltraSegmento` = `valores_fixos.sucursal_segmento`
      (`CORPORATE_MERCADO`, o "Não" das agências), espera `select#estado` habilitado, escolhe
      `sucursal_uf` (`ES`), espera `select#cidade` com `sucursal_cidade` (`VITORIA`), escolhe e
      espera `#listSucursal`. Acha o único item cujo texto contém `sucursal_nome`
      (`VITORIA MERCADO`); zero ou mais de um → `sucursal_nao_encontrada`. **Print `sucursal`**.
      Clica no "Continuar" desse item e espera `#/pessoa-juridica` com `#nome` visível (de novo
      `consulta-doc`, com os mesmos desfechos do passo 3);
   5. formulário: espera `#susep` com 9 dígitos e o `mat-radio-group#ramoSusepe` marcado (a
      consulta SUSEP roda ao abrir). Se em 60 s não vier, clica uma vez no ícone de recarregar
      (`i.icon-nav-atualizar`, consulta de leitura) e espera mais 60 s. Sem SUSEP →
      `susep_consulta_lenta` (transitório); SUSEP diferente do pedido → `susep_divergente`; sem
      ramo → `ramo_susep_vazio`;
   6. preenche dados empresariais, contato e endereço fiscal (mapa de campos). Para o CEP: digita,
      Tab, espera `#rua` preenchido ou "CEP inválido" (`cep_invalido`). Cidade e UF do CEP
      prevalecem; diferentes das do pedido (sem acento e sem caixa) → `cep_divergente`. Depois
      escreve logradouro, número, complemento e bairro do pedido. "Endereço comercial é o mesmo"
      fica marcado (padrão do site): o CRM tem um endereço só. **Print `empresa`**;
   7. preenche banco, proposta de atuação e Simples (com o termo de ISS, se optante).
      **Print `banco_atuacao`**;
   8. para cada sócio, na ordem do pedido: abre o painel "Inclua um Sócio", espera, marca
      Física e o tipo, digita o CPF e dá Tab, espera o fim das consultas (e `#susepS` com 9
      dígitos para tipos 2 e 3), preenche o resto, CEP com a mesma espera do passo 6. **Print
      `socio_<n>`**. Lê os campos para a prévia e clica em **"Cancelar"** do painel (local);
      espera o painel fechar;
   9. marca a declaração `#declaracao1` (o aceite com Ciência do Bradesco já foi conferido),
      rola até o botão do formulário e confere que o texto é "Validar". **Print `final`.** Fim:
      **não** clica em "Validar", **não** seleciona arquivo, **não** clica em "Salvar" do sócio.
8. **Trava de rede por etapa** (rota do Playwright; além de `pode_requisitar` e do bloqueio de
   rastreadores de hoje):
   - permitidos sempre: GET nos hosts do site e do BFF; POST só em `auth-fed/`,
     `consulta-rbrf`, `consulta-susep` e `consulta-doc/`;
   - `save-file/`: só no finalizar, depois da barreira 1 (regra 10);
   - `cadastro/pj/`: só no finalizar, depois da intenção gravada;
   - nunca: `cadastro/pf/`, `cancelar-wf/`, `cadastro/detalhar/`, `captcha-google/`, qualquer
     outro POST e qualquer host fora da lista;
   - uma requisição barrada por esta trava para a execução na hora com `trava_rede` (técnico):
     é sinal de mudança no site ou de bug, nunca segue adiante.
9. **Prévia, prints e hash (formato da 017i e da 024):**
   - `previa` = lista de `{etapa, campo, valor}` **lida de volta da página** (como `ler_previa`
     da Excelsior). Etapas: `documento`, `sucursal`, `empresa`, `contato`, `endereco`, `banco`,
     `atuacao`, `simples`, `socio_<n>`, `declaracao`; mais `anexo` com os arquivos **planejados**
     (tipo no Bradesco, tipo no CRM, sócio, nome, `mime`, `tamanho`, SHA-256);
   - os bytes gerados no preparo (contrato social de 2 arquivos juntado; RG frente e verso
     juntado; imagem convertida em PDF) ficam em `$CRM_RAIZ/robo-anexos/<execução>/` e o
     finalizar usa exatamente esses bytes (padrão da 025, regra 3);
   - `dados_sha256` = `robo_dados_sha256(tenant, par)`. O `robo_snapshot` passa a incluir
     `pedido_socios` (ordem estável) e os documentos com `socio_id` e SHA-256, se a 026 ainda
     não o fizer. `previa_sha256` = sha256(`dados_sha256` ‖ prévia canônica). Validade 24 h;
   - prints: `documento`, `sucursal`, `empresa`, `banco_atuacao`, `socio_1`…`socio_n`, `final`
     (viewport rolado até a seção), mais `falha` na revisão manual. O limite de prints sobe de
     10 para 20 (por isso no máximo 15 sócios).
10. **Finalizar (só depois de "Aprovar e enviar ao Bradesco" do gestor):**
    1. recheque no banco antes do navegador (`robo_motivo_finalizar`: status, envio real,
       canário, Ciência, prazo, hash). Recusa → `abortada`, par em `pronto_para_envio`;
    2. refaz os passos 1 a 7 e 8 (sem cancelar o sócio ainda) com a mesma rotina do preparar;
    3. **barreira 1, antes de qualquer anexo:** lê a prévia da página e recalcula o hash com os
       bytes guardados. Diferente do aprovado → `hash_divergente`, `abortada`, nada subiu;
    4. anexa os 4 documentos da empresa (`input[type=file]` de cada `id`; espera a resposta de
       `save-file/` com status 200 e `zidP8`, o diálogo "anexando" fechar e o rótulo mostrar o
       nome do arquivo). Para cada sócio: preenche o painel, anexa os documentos dele (mesma
       espera), clica "Salvar" do painel e espera a linha na "Lista de Sócios" (CPF, tipo,
       quota). No fim, o total das quotas tem de bater com o capital;
    5. clica no botão do formulário com o texto "Validar" e espera a tela "Validação do Dados"
       **ou** um modal de erro. Modal → `abortada` com o motivo do texto (regra 14:
       `validacao_recusada` e os específicos de capital, composição, anexos e campos). Os
       anexos que já subiram ficam órfãos no Bradesco, sem cadastro (risco aceito, seção Riscos);
    6. **barreira 2:** relê a prévia na tela de validação, recalcula o hash e grava a intenção
       (`robo_registrar_intencao_clique`, `COMMIT` próprio). Recusa → `abortada`;
    7. confere que o botão diz "Salvar" (`botao_inesperado` se não) e clica. Espera a resposta de
       `cadastro/pj/` e a rota `#/protocolo` com "PROTOCOLO - <n>." (até 120 s);
    8. **protocolo:** `ZNUM_PROTOC` da resposta (sem zeros à esquerda) e o número da tela têm de
       concordar; vale o que existir se só um vier. Com protocolo → `robo_concluir_finalizacao`
       (par `enviado`, `pedido_seguradoras.protocolo_seguradora` = número, histórico
       `origem = 'robo'`). Sem protocolo claro, `ZMSG_RETORNO` de erro, HTTP de erro, timeout ou
       queda depois da intenção → `robo_marcar_indeterminado` (`envio_sem_confirmacao`).
11. **Envio indeterminado e reconciliação:**
    - nunca reenviar sozinho (017j, regra 3);
    - o worker faz a sondagem da regra 12 no par indeterminado aos 5 e aos 30 min e grava o
      resultado em `robo_execucoes.reconciliacao_busca` (coluna da 025):
      - "em andamento" = o cadastro foi criado (o preparo viu o CNPJ livre). A tela mostra
        "Bradesco: cadastro em andamento às HH:MM"; o humano reconcilia para `enviado` e informa
        o protocolo (do e-mail da corretora ou do acompanhamento);
      - "livre" = não foi criado. O humano reconcilia para `pronto_para_envio`;
    - a reconciliação continua humana (`cadastro_reconciliar_envio`, observação obrigatória): o
      protocolo não vem na sondagem.
12. **Acompanhamento do status sem captcha (recomendação de `bradesco-status.md`):**
    - **sondagem pelo passo 2:** para cada par `bradesco` em `enviado` ou `em_analise`, 1 vez por dia útil a
      partir de `valores_fixos.sondagem_hora` (padrão 10:00), com 120 s entre pares e no máximo
      `sondagem_max_dia` (padrão 30). O robô faz só os passos 1 a 3 da regra 7 e para na
      mensagem: não escolhe sucursal nem abre o formulário. Mesma trava de rede do preparar;
    - grava `pedido_seguradoras.sondagem_em` e `sondagem_resultado`; o aviso no celular só sai
      quando o resultado muda:
      - `em_andamento` → nada muda (em análise; inclui "pendente de ajustes", que a sondagem não
        distingue);
      - `ja_cadastrado` → **fase assistida** (`valores_fixos.sondagem_conclui_sozinha = false`,
        padrão): aviso ao gestor (spec 022) e selo "Bradesco: cadastro encontrado — confirmar
        concluído" no par, com a ação de hoje de marcar `concluido`. Depois de 5 casos seguidos
        confirmados, o gestor liga a flag e o robô leva o par a `concluido` sozinho
        (`origem = 'robo'`, motivo `bradesco_cadastro_encontrado`);
      - `livre` → aviso "o Bradesco não mostra mais o cadastro em andamento: protocolo
        encerrado, cancelado ou expirado; confira no acompanhamento"; o par fica em `enviado`
        com a equipe;
      - `falhou` → só log e batimento; tenta no dia útil seguinte;
    - **acompanhamento manual pela equipe** continua para "pendente de ajustes", recusas e
      motivos: a equipe abre "Acompanhe sua solicitação", resolve o captcha ela mesma e usa o
      protocolo guardado no par. O robô **nunca** abre essa tela nem resolve captcha;
    - a caixa da Schmid no e-mail de contato e a "Lista de vínculos" do Portal de Negócios ficam
      para a fase 2 (fora desta spec).
13. **Esperas e retentativas:**
    - toda espera é por condição concreta (elemento, rota, resposta de rede, texto), com teto;
      nada de pausa fixa, exceto a digitação com atraso por tecla;
    - tetos iniciais (calibrados na regra de Calibração, tempos em `robo_execucoes.tempos`):
      página 60 s; Receita + SUSEP do passo 2 90 s; `consulta-doc` 60 s; lista de sucursais
      30 s; SUSEP do formulário 120 s (com 1 recarga); CEP 30 s; consultas do sócio 90 s; cada
      anexo 60 s; validação 30 s; protocolo 120 s;
    - transitórios (refazem o preparar inteiro, até 3 tentativas): `timeout`, `site_fora`,
      `servico_indisponivel`, `susep_indisponivel`, `susep_consulta_lenta`. `limite_consultas`
      (429) espera 5 min antes da próxima tentativa. `receita_nao_localizada` é refeito 1 vez
      (a mensagem do site é a mesma para "não achou" e "falhou") e depois vai para revisão;
    - o finalizar nunca é refeito sozinho; a sondagem não tem retentativa no mesmo dia.
14. **Motivos (catálogo `bradesco_cadastro.<motivo>`, com `explicacao_pt`; sem IA, como a 025):**

    | Código | Tipo | Quando |
    |---|---|---|
    | `ja_cadastrado` | bloqueio | passo 2: "já possui cadastro no SAP" |
    | `cadastro_em_andamento` | bloqueio | passo 2: "cadastro em andamento no SAP" |
    | `filial_nao_suportada` | dado | CNPJ que não é matriz |
    | `receita_nao_localizada` | dado | Receita não achou o CNPJ ativo |
    | `susep_invalida` | dado | SUSEP da corretora não ativa no site |
    | `susep_socio_invalida` | dado | passo do sócio: site recusa a SUSEP ligada ao CPF dele |
    | `susep_indisponivel`, `susep_consulta_lenta` | técnico | consulta SUSEP fora ou lenta |
    | `susep_divergente` | dado | SUSEP do site ≠ do pedido |
    | `ramo_susep_vazio` | dado | ramo não marcado pela consulta |
    | `limite_consultas` | técnico | HTTP 429 do site |
    | `servico_indisponivel` | técnico | HTTP 504 do site |
    | `sucursal_nao_encontrada` | técnico | item da sucursal ausente ou ambíguo |
    | `razao_social_longa` | dado | razão social transformada > 40 |
    | `formato_invalido` | dado | campo fora do padrão do site (campo em `explicacao_pt`) |
    | `celular_ausente` | dado | sem celular de 11 dígitos |
    | `cep_invalido`, `cep_divergente` | dado | CEP recusado; cidade/UF ≠ pedido |
    | `capital_ausente`, `capital_diferente_das_quotas` | dado | regra 5 |
    | `faltam_dados_socios`, `composicao_societaria_invalida`, `socio_susep_ausente`, `socio_susep_divergente`, `socios_demais` | dado | regra 5 |
    | `proposta_vazia` | dado | regra 6 |
    | `banco_ambiguo`, `agencia_digito_ausente`, `aliquota_iss_sem_codigo` | dado | mapa de campos |
    | `documento_ausente`, `documento_alterado`, `documento_ilegivel`, `anexo_grande` | dado | seção Anexos |
    | `config_incompleta` | técnico | falta chave de `valores_fixos` |
    | `trava_rede` | técnico | regra 8 |
    | `botao_inesperado` | técnico | texto do botão ≠ esperado |
    | `anexo_recusado` | técnico | `save-file/` sem 200/`zidP8` ou snackbar de erro (finalizar) |
    | `validacao_recusada` | dado | modal no "Validar" (finalizar) |
    | `envio_sem_confirmacao` | técnico | regra 10.8 |
    | `timeout`, `site_fora`, `dados_mudaram` | técnico | como na Excelsior e na 025 |

    Os códigos de recusa da `robo_motivo_finalizar` e `lease_vencida` ganham textos
    `bradesco_cadastro.*`.
15. **Ativação e canário:**
    - `envio_real_ativo` da config `bradesco` começa `false`; com ele desligado, o envio manual
      vale (025, D5) e a equipe registra o protocolo à mão;
    - **canário Bradesco** (dias úteis, timer de hoje, só GET, não digita nem clica):
      1. abre `<página>#/credenciamento` e confere `#cnpj`, o radio "Jurídica" e "Avançar";
      2. GET de `listaSucursais.json`: existe `sucursal_codigo` com `sucursal_nome` e o segmento
         esperados;
      3. GET de `bancos.json` e `simples.json`: os códigos usados pela config existem;
      4. **contrato do bundle:** acha o `main.<hash>.js` nas tags da página (o hash muda a cada
         deploy) e confere que contém todos os `id`/`formControlName` do mapa de campos, os
         tipos de documento, os caminhos `consulta-doc/`, `save-file/` e `cadastro/pj/`, os
         textos "Validar", "Salvar", "PROTOCOLO - " e as duas mensagens do `consulta-doc`;
      - falha cancela a fila sem intenção e bloqueia disparos (017j, regra 13).
16. **Isolamento de ambiente (017i, regra 8):** `BRADESCO_CADASTRO_URL`; fora de
    `APP_ENV=production`, só a página falsa local e toda requisição fora do loopback é abortada.

## Mapa campo → origem → seletor
Seletores do bundle (ids e `formControlName`); a confirmar na tela na calibração. "Pedido" =
`pedidos_cadastro`; "026" = campos novos da spec 026; "fixo" = `valores_fixos` da config
`bradesco`.

**Passos 2 e 3**

| Campo | Origem | Seletor |
|---|---|---|
| Tipo de pessoa | fixo "Jurídica" | `mat-radio-button[value="j"]` (o rótulo do site é "Juridica"; calibração #293) |
| CNPJ | pedido `cnpj` | `#cnpj` (digitar, Tab) |
| Agências como apoio | fixo `sucursal_segmento` | radio `name=flagFiltraSegmento` value `CORPORATE_MERCADO` |
| Estado / Cidade | fixo `sucursal_uf` / `sucursal_cidade` | `select#estado` / `select#cidade` |
| Sucursal | fixo `sucursal_nome` (código `sucursal_codigo` = 617) | item de `#listSucursal`, `button.bs-button__sucursal` "Continuar" |

**Formulário — empresa**

| Campo | Origem | Seletor | Observação |
|---|---|---|---|
| Razão social | pedido `razao_social` transformada | `#nome` | regra 4 |
| CNPJ | do passo 2 | `#cpfCNPJ` | só leitura; conferido |
| Data de fundação | 026 `data_fundacao` | `#dataFundacao` | |
| Capital social | 026 `capital_social` | `#capital` | centavos |
| SUSEP | site (consulta) | `#susep` | conferido com pedido `susep` |
| Inscrição municipal | pedido `inscricao_municipal` | `#inscrMunicipal` | |
| Ramo SUSEP | site (consulta) | `mat-radio-group#ramoSusepe` | V ou T, conferido marcado |
| Telefone fixo | pedido `telefone` (10 dígitos) | `#telefone` | opcional |
| Celular | pedido `whatsapp` ou `telefone` (11) | `#celular` | |
| E-mail | pedido `email` | `#email` | e-mail da corretora (caixa da Schmid é fase 2) |
| CEP | pedido `cep` | `#cep` | Tab e espera |
| Logradouro / Número / Complemento / Bairro | pedido | `#rua` / `#numeroCasa` / `#numeroCasa2` / `#bairro` | |
| Cidade / UF / País | site (CEP) | `#cidade` / `select#estado` / `#pais` | conferidos |
| Mesmo endereço comercial | fixo marcado | `mat-checkbox[formcontrolname=mesmoEndereco]` | já vem marcado |
| Banco | `pedido_dados_bancarios.banco_codigo` | `select#banco` | por rótulo; código repetido usa `bancos_duplicados` (ex.: `237` → "Banco Bradesco"); sem entrada → `banco_ambiguo` |
| Agência | `agencia` | `#agencia` | |
| Dígito da agência | 026 `pedido_dados_bancarios.agencia_digito` (opcional) | `#digitoAgencia` | só bancos 001, 237, 041; sem dígito nesses bancos → `agencia_digito_ausente` |
| Conta / Dígito | `conta` / `digito` | `#conta` / `#digitoConta` | conta da corretora (o site declara) |
| Proposta de atuação | pedido `foco` + `proposta_por_foco` | `mat-checkbox` `produtoVida`, `produtoAuto`, `produtoPrevidencia`, `produtoRE`, `produtoSaude`, `produtoDental` | regra 6 |
| Simples | pedido `simples` | `mat-radio-group#simples` (Optante `X` / Não Optante vazio) | |
| Alíquota ISS | pedido `aliquota_iss` | `select#alicotaISS` | percentual → código de `simples.json` (percentuais são únicos); sem código → `aliquota_iss_sem_codigo` |
| Termo de ISS | 026 declaração do Simples | `#aceiteTermo` | só optante |
| Declaração | aceite com Ciência do Bradesco | `#declaracao1` | |

**Formulário — sócio (painel "Inclua um Sócio")**

| Campo | Origem (026, `pedido_socios`) | Seletor |
|---|---|---|
| Física/Jurídica | fixo Física | `mat-radio-group#tipoPessoa` value `f` |
| Tipo | `tipo`: `sem_susep` → `1`, `com_susep` → `2`, `responsavel_tecnico` → `3` | `mat-radio-group#tipoSocio` |
| CPF | `cpf` | `#cpfCnpjS` (Tab e espera) |
| Nome | `nome` | `#nomeS` |
| Nascimento | `nascimento` | `#nascimentoS` |
| RG / emissão / UF / órgão | `rg` / `rg_emissao` / `rg_uf` / `rg_orgao` | `#registroRNES` / `#dataExpedicaoS` / `select#ufRGS` / `#orgaoEmissorS` |
| SUSEP / ramo | site (consulta); conferido com `susep` | `#susepS` / `mat-radio-group#ramoSusepe` do painel |
| Quota | `quota` (não para tipo 3) | `#montanteS` |
| Telefone fixo / celular / e-mail | `telefone_fixo` / `celular` / `email` | `#telefoneS` / `#celularS` / `#emailS` |
| Endereço | `cep`, `logradouro`, `numero`, `complemento`, `bairro`, `cidade`, `uf` | `#cepS #ruaS #numeroS #numero2S #bairroS #cidadeS select#estadoS #paisS` |
| Botões | — | cabeçalho "Inclua um Sócio" abre o painel; no painel "Cancelar" (preparar) e "Salvar" (finalizar) |

Não usados: `contato_nome`, `multicalculo`, `producao_ano`, `pix_*`, `comprovante_bancario`,
`nome_fantasia` (o formulário PJ não tem o campo), `retem_inss`, `outra_corretora` e o campo
`responsavel` do sócio (o site não pede).

## Valores fixos (config `bradesco`, `valores_fixos`, versionada e no hash)
| Chave | Valor inicial | Uso |
|---|---|---|
| `sucursal_codigo` | `"617"` | conferência no canário e na prévia |
| `sucursal_nome` | `"VITORIA MERCADO"` | item da lista |
| `sucursal_segmento` | `"CORPORATE_MERCADO"` | "Não" para agências |
| `sucursal_uf` / `sucursal_cidade` | `"ES"` / `"VITORIA"` | filtros da lista |
| `proposta_por_foco` | tabela da regra 6 | proposta de atuação |
| `bancos_duplicados` | `{"237": "Banco Bradesco", ...}` (os 7 códigos repetidos de `bancos.json`) | rótulo do banco |
| `sondagem_hora` | `"10:00"` | regra 12 |
| `sondagem_max_dia` | `30` | regra 12 |
| `sondagem_conclui_sozinha` | `false` | regra 12 |

Sucursal 617 para **todas** as corretoras, inclusive de fora do ES (decisão do Enzo). Sem uma
chave obrigatória → `config_incompleta`.

## Anexos (só no finalizar)
| Documento no CRM | Tipo no Bradesco | `id` do input | Limite | Regra |
|---|---|---|---|---|
| `cartao_cnpj` | `CNPJ` | `#labelAnexoCNPJ` | 2 MB | |
| `contrato_social` | `ESTTO_SCIAL` | `#labelAnexoContratoSocial` | 10 MB | 2 arquivos → 1 PDF juntado (pypdf, como a 025) |
| `comprovante_susep` | `HBLTC_SUSEP_PSSOA_JURID` | `#labelAnexoSusep` | 2 MB | Habilitação SUSEP PJ |
| `inscricao_municipal` | `ISS` | `#labelAnexoInscricaoMunicipal` | 2 MB | |
| `socio_rg` (com `socio_id`) | `CART_ID_SOCIO` | mesmo `id` no painel | 2 MB | frente e verso no mesmo arquivo: 2 arquivos → 1 PDF |
| `socio_cpf` (com `socio_id`) | `CPF_SOCIO` | mesmo `id` no painel | 2 MB | sem `socio_cpf`, o robô reusa o arquivo de `socio_rg` (mesma regra da 027) |
| `socio_susep` (com `socio_id`; tipo pedido à 026) | `HBLTC_SUSEP_PSSOA_FIS_SOCIO` | mesmo `id` no painel | 2 MB | obrigatório para `com_susep` e `responsavel_tecnico`; ausente → `documento_ausente` |

- Formatos aceitos pelo site: PDF, PNG, JPG, JPEG. Os documentos `ok` do pedido são lidos do
  storage e conferidos por tamanho e SHA-256 (`documento_alterado`); PDF passa pela leitura
  estrita da 025 (`documento_ilegivel`). Junção e conversão só quando a regra pede.
- Acima do limite → `anexo_grande` (revisão manual; o robô não comprime).
- Sem comprovante de endereço comercial (endereço comercial = fiscal) e sem foto 3x4 (só
  sucursal REDE).
- O upload exige a razão social (empresa) ou o nome do sócio já preenchidos: a ordem da regra 10
  garante isso.

## Modelo de dados
| Tabela | Campo | Tipo | Nulo? | Observação (FK, índice, RLS) |
|---|---|---|---|---|
| `pedido_seguradoras` | `sondagem_em` | timestamptz | sim | última sondagem (regra 12); RLS da tabela |
| | `sondagem_resultado` | text | sim | `CHECK IN ('em_andamento','ja_cadastrado','livre','falhou')` |
| `robo_execucoes` | `prints` | text[] | sim | `CHECK` passa de 1..10 para 1..20 itens |

- `seguradora_tem_robo`: `('excelsior', 'mapfre', 'bradesco')`.
- `CHECK` de `robo_batimentos.robo` e `robo_avisos.robo` ganham `'bradesco_cadastro'`.
- `robo_snapshot` inclui `pedido_socios` e os documentos por sócio, se a 026 ainda não incluir.
- A sondagem grava pelo operador (worker, `crm_owner`), direto no par e em `pedido_historico`
  nas transições; a transição automática para `concluido` (com a flag ligada) usa a função de
  transição de hoje com `origem = 'robo'`.
- Config `bradesco`: chaves da seção Valores fixos; `PUT /cadastros/config/bradesco` valida
  tipos e a tabela `proposta_por_foco` (só os 6 produtos).

Migração: a próxima livre no PR (a 026 e a 027 também migram). Reversível: a descida devolve a
`seguradora_tem_robo`, os `CHECK` e a função de snapshot byte a byte, e recusa apagar colunas
com dados sem `CRM_PERMITIR_DOWNGRADE_COM_DADOS=1`.

## Contrato da API
Sem rota nova: as rotas da Excelsior servem a qualquer seguradora com robô.

| Método | Rota | Permissão | Observação |
|---|---|---|---|
| POST | `/cadastros/pares/{id}/robo` | gestor, administrativo | preparar |
| GET | `/cadastros/pares/{id}/previa` | gestor, administrativo | máscara por papel |
| GET | `/robos/execucoes/{id}/prints/{n}` | gestor | `n` passa a 1..20 |
| POST | `/cadastros/pares/{id}/robo/confirmar` | gestor | aprova e cria o finalizar |
| GET | `/cadastros/pares/{id}/finalizacao` | gestor, administrativo | inclui `reconciliacao_busca` |
| POST | `/cadastros/pares/{id}/reconciliar` | gestor, administrativo | humana, com protocolo |
| PUT | `/cadastros/config/bradesco/robo` | gestor | liga/desliga o envio real |

O schema do par ganha `sondagem_em` e `sondagem_resultado`. Escritas exigem
`X-Requested-With: crm`.

## Telas
- **Card do par Bradesco, seção "Robô Bradesco"** (componente generalizado pela 025): selo,
  motivo do catálogo, "Preparar cadastro"; prévia em blocos (sucursal, empresa, contato,
  endereço, banco, atuação, Simples, um bloco por sócio, declaração) e a tabela de anexos
  planejados (tipo, sócio, nome, tamanho, SHA-256 curto); prints só para o gestor; "Aprovar e
  enviar ao Bradesco" (gestor), com validade e alertas de prévia vencida ou invalidada.
- **Par enviado:** protocolo do Bradesco; "Última consulta ao Bradesco: em andamento em
  12/12 10:03"; com `ja_cadastrado` na fase assistida, o selo e a ação "Marcar concluído"; com
  `livre`, o aviso para conferir no acompanhamento.
- **Envio indeterminado:** resultado da sondagem aos 5 e 30 min e a reconciliação humana, com o
  campo de protocolo.
- **Matriz de acompanhamento:** coluna/selo com `sondagem_resultado` dos pares Bradesco.

## Casos de borda
- CNPJ já cadastrado ou em andamento no preparar → `bloqueado` na hora, sem prints parciais
  (024, regra 3).
- CNPJ de filial → `filial_nao_suportada`.
- Corretora sem sócios (pedido antigo) → `faltam_dados_socios`.
- 16 sócios → `socios_demais`.
- Capital 100.000,00 e quotas 99.999,99 → `capital_diferente_das_quotas`, antes de abrir o site.
- Razão social com 41 caracteres depois da transformação → `razao_social_longa`.
- Complemento "SALA 1001 BLOCO B" (17) → `formato_invalido` (complemento).
- Banco 237 sem `agencia_digito` → `agencia_digito_ausente`.
- Foco só "Garantia" → `proposta_vazia`.
- O site trocou o deploy (hash do bundle) → o canário confere o contrato; se faltar seletor,
  falha e bloqueia disparos antes de qualquer preparar.
- Pedido, sócio, documento ou config editado depois da prévia → hash diferente, aprovação
  recusada (`hash_divergente`).
- Queda entre anexos e intenção → `abortada`; anexos órfãos no Bradesco, nenhum cadastro; um novo
  finalizar sobe de novo.
- Modal de erro no "Validar" → `abortada` com motivo; par em `pronto_para_envio`.
- Timeout depois do "Salvar" → `envio_indeterminado`; a sondagem dos 5/30 min ajuda o humano.
- 429 no meio da sondagem diária → para a rodada e retoma no dia útil seguinte.
- Sondagem `ja_cadastrado` num par que o gestor já marcou `concluido` → nada muda.

## Permissões
- Disparar e ver a prévia: gestor e administrativo. Aprovar e ver prints: só gestor. Comercial
  403; outro inquilino 404.
- `robo_execucoes` com RLS `FORCE`, só operador; leitura pelas funções que conferem tenant e
  papel. `sondagem_*` segue a RLS de `pedido_seguradoras`.
- Testes de isolamento: inquilino B não dispara, não lê prévia, prints, finalização nem
  sondagem de um par Bradesco do A; não lê a config `bradesco` do A.

## Dados pessoais envolvidos
- **Campos:** dados da corretora e bancários; dos sócios CPF, nome, nascimento, RG (número,
  órgão, UF, emissão), celular, telefone, e-mail, endereço e quota; documentos (RG, CPF,
  contrato social, cartões).
- **Finalidade:** pré-credenciamento da corretora no Bradesco. **Base legal:** aceite com a
  Ciência do Bradesco, conferido no preparo e de novo na intenção.
- **Máscara:** `SENSIVEIS` (`previa.py`) ganha os campos de sócio (`cpf`, `rg`, `nascimento`,
  `celular`, `telefone`, `email`, endereço). O administrativo vê a prévia mascarada e nenhum
  print; o gestor vê tudo; a leitura é auditada (`ler_previa`).
- **Log:** só ids, situação, motivo, passo e ms. Nunca CNPJ, CPF, nome, e-mail, telefone,
  endereço, protocolo junto com dado, nem conteúdo de página. Erros passam por
  `diagnostico._mascarar`.
- **Retenção:** prints e `robo-anexos` 24 h (ou apagados logo depois de `enviado`); prévia 12
  meses após o estado final (`robo_expurgar_execucoes`); `robo-falhas` 30 dias, 0700.
- **Testes:** só dados fictícios (CNPJ e CPF gerados com DV, `@example.invalid`, PDFs
  sintéticos). Nenhum dado real entra no repositório, em fixture, em issue ou em prompt.

## Fonte de dados
- Banco do CRM (pedido, sócios, bancários, documentos `ok`, config, aceite) e storage privado.
- Site público do Bradesco (produção) e JSONs estáticos públicos (`listaSucursais.json`,
  `bancos.json`, `simples.json`).
- Em teste, só a página falsa local `backend/tests/fixtures/bradesco_falsa/`.

## Estratégia de teste (página falsa local)
- **Página falsa** (`bradesco_falsa/index.html` + JS sem dependência): rotas por hash e os mesmos
  ids, `formControlName`, textos e máscaras do mapa; servidor local simula `auth-fed`,
  `consulta-rbrf`, `consulta-susep`, `consulta-doc/`, `consulta_cep`, `save-file/` e
  `cadastro/pj/` com atrasos configuráveis e respostas por CNPJ fictício (livre, já cadastrado,
  em andamento, filial, Receita não localizada, SUSEP inválida, 429, 504). Reproduz as
  validações do bundle: padrão da razão social, capital = quotas, composição, anexos antes do
  "Validar", painel aberto, "Salvar" do sócio exigindo anexos, segundo clique enviando.
- **`backend/tests/test_robo_bradesco_cadastro.py`** (banco por worker, #251):
  - preparo feliz: prévia com todas as etapas, anexos planejados com SHA-256, prints na ordem;
    **zero** chamadas a `save-file/` e `cadastro/pj/` (contador do servidor falso), nenhum
    clique em "Validar";
  - conferências do CRM sem abrir o navegador: cada motivo da regra 3 a 6;
  - transformação da razão social e máscaras (tabela de casos);
  - trava de rede: uma página falsa "maliciosa" que tenta `save-file/` no preparar →
    `trava_rede`;
  - desfechos do passo 2 e da sucursal; transitórios refazem até 3 vezes; 429 espera;
  - finalizar feliz: ordem barreira 1 → anexos → sócios salvos → "Validar" → barreira 2 →
    intenção → "Salvar"; protocolo gravado no par; exatamente 1 `cadastro/pj/`;
  - hash: editar pedido, sócio, documento ou config invalida; barreira 1 com hash diferente não
    sobe anexo;
  - modal no "Validar" → `abortada`; timeout depois do "Salvar" → `envio_indeterminado`, sem
    reenvio; dois workers e reentrega → 1 envio;
  - sondagem: `em_andamento`, `ja_cadastrado` (assistida e automática), `livre`, `falhou`;
    nunca passa do passo 3; respeita hora, limite diário e intervalo;
  - canário: contrato do bundle falso sem um seletor → falha e bloqueia disparos;
  - RLS, papéis e máscara; o log de um ciclo completo não contém nenhum valor fictício
    (`caplog`); todo motivo gravado tem entrada `bradesco_cadastro.*`.
- **Migração:** subida e descida em `test_robo_migracoes.py`.
- **Frontend:** vitest do card (blocos por sócio, anexos planejados, botão só do gestor,
  sondagem).

## Calibração (com a corretora de teste da Excelsior, autorizada pelo Enzo)
Objetivo: ver o passo 4 na tela pela primeira vez e ajustar seletores, máscaras e tetos **sem
Validar, sem Salvar e sem anexar**.
1. Pré-condição: a corretora de teste **não pode ter cadastro nem processo em andamento no
   Bradesco** (senão o passo 2 barra e o formulário não abre). O robô confere isso no passo 3;
   se o formulário não abrir (`ja_cadastrado` ou `cadastro_em_andamento`), a calibração para ali
   e avisa o Enzo (risco listado em Riscos).
2. O Enzo cadastra no CRM (produção) o pedido Bradesco dela com sócios (026); dados reais só no
   banco, nunca no repositório nem em prompt.
3. Canário verde em produção.
4. `envio_real_ativo = false`. Dispara o preparar: a trava de rede (regra 8) garante que nada é
   anexado nem enviado mesmo com seletor errado.
5. O Enzo confere os prints contra o mapa (sucursal, cada bloco, cada sócio, máscara do capital e
   das quotas, datas, ramo SUSEP) e a prévia contra o pedido. Os tempos de `robo_execucoes.tempos`
   ajustam os tetos.
6. Ajustes de seletor viram PR pequeno; repete até 2 preparos seguidos sem correção.
7. A sondagem é calibrada com CNPJs cuja situação o Enzo conhece (livre e já cadastrado).
8. O 2º clique só se vê num envio real: o **primeiro envio real é supervisionado** (017j,
   regra 7), com o Enzo acompanhando, `envio_real_ativo` ligado só para ele e o protocolo
   conferido no e-mail da corretora. Depois de 5 envios seguidos sem erro, segue normal.

## Deploy
- `deploy/local/crm-robo-bradesco-cadastro.service` (worker com a sondagem no mesmo laço, que
  confere a hora). Nome diferente de `crm-bradesco.service` (coleta), sem compartilhar Chrome,
  perfil, porta CDP nem pasta de downloads.
- Canário pelo timer de hoje (`crm-robo-canario`), para tenants com config `bradesco`.
- Variáveis: `BRADESCO_CADASTRO_URL` (em `mise.toml`, sem segredo). Nenhuma credencial: o site é
  público.
- Ordem: migração → worker com `envio_real_ativo = false` → canário verde → calibração → envio
  supervisionado → ativação.

## Riscos
- **Passo 4 nunca visto:** seletores e máscaras vêm do bundle. Mitigação: contrato do bundle no
  canário, trava de rede e calibração antes de ligar o envio.
- **Anexos antes do envio:** o finalizar sobe arquivos que ficam órfãos se o "Validar" falhar ou
  o worker cair antes da intenção. Não criam cadastro. Mitigação: conferências do CRM antes
  (capital, composição, formatos), barreira 1 antes do primeiro anexo.
- **Deploy do site:** o bundle muda de hash a cada deploy; seletores podem mudar. O canário
  bloqueia os disparos.
- **429 e consultas Receita/SUSEP:** cada preparo, finalizar e sondagem consulta a Receita e a
  SUSEP pelo site. Mitigação: limite diário e intervalo na sondagem; 429 é transitório com
  espera.
- **Sondagem "já possui cadastro":** significado deduzido do código; fase assistida até 5 acertos.
- **Complemento até 10 caracteres** pode mandar muitos pedidos para revisão; medir na calibração.
- **E-mail de contato da corretora:** o status detalhado e o primeiro acesso vão para ela, não
  para a Schmid (caixa da Schmid no `#email` fica para a fase 2).
- **Sucursal fixa:** corretora de fora do ES fica na sucursal de Vitória (decisão do Enzo).
- **Corretora de teste com processo no Bradesco:** o formulário não abre e a calibração para e
  avisa; aí é preciso outra corretora autorizada.

## Critérios de aceite
- **Dado** um par Bradesco pronto, com aceite, sócios válidos e documentos ok, **quando** o
  gestor prepara **então** a prévia mostra todos os blocos e os anexos planejados, há prints de
  cada etapa e de cada sócio, e o servidor do site não recebeu `save-file/` nem `cadastro/pj/`.
- **Dado** soma das quotas diferente do capital **quando** prepara **então** revisão manual
  `capital_diferente_das_quotas` sem abrir o site.
- **Dado** a aprovação do gestor **quando** o worker finaliza **então** sobe os anexos, valida,
  envia exatamente uma vez e grava o protocolo no par, que vai para `enviado`.
- **Dado** qualquer edição depois da prévia **quando** o gestor aprova **então** recusa por hash.
- **Dado** timeout depois do "Salvar" **então** `envio_indeterminado`, sem reenvio, com o
  resultado da sondagem na tela.
- **Dado** um par `enviado` **quando** chega a hora da sondagem **então** o resultado é gravado e,
  com "já possui cadastro", o gestor recebe a sugestão de concluir.
- **Dado** o bundle do site sem um seletor usado **então** o canário falha e os disparos param.
- **Dado** `APP_ENV` diferente de production **então** só a página falsa é aberta.

## Fora do escopo
- Abrir a tela de acompanhamento, resolver ou contornar o reCAPTCHA, chamar a API do site direto.
- Ajustes de cadastro pendente (`#/ajuste-cadastro-pj`) e cancelamento (`cancelar-wf/`).
- Pessoa física, filial e sócio pessoa jurídica.
- Endereço comercial diferente do fiscal e sucursal REDE (foto 3x4).
- Fase 2: caixa da Schmid com subendereço (`cadastro+<id>@...`) no e-mail de contato e leitura
  dos e-mails do Bradesco; "Lista de vínculos" do Portal de Negócios no coletor.
- Compressão de anexos grandes.

## Decisões do Enzo (aprovadas em 12/12/2026)
- Fluxo da Excelsior: preparar preenche tudo e para antes de "Validar/Salvar", sem anexar nada;
  anexos (empresa e por sócio) só no finalizar confirmado.
- Sucursal fixa 617 Vitória Mercado ("Não" para agências), para todas as corretoras, na config.
- Data de fundação, capital social e nome fantasia vêm do pedido (Receita, spec 026).
- Razão social: robô tira acentos e caracteres não aceitos; acima de 40 → revisão manual. Outros
  valores fora do formato → revisão manual com motivo.
- Soma das quotas ≠ capital → revisão manual. Pedido sem sócios → `faltam_dados_socios`.
- Proposta de atuação mapeada do foco pela tabela da regra 6 (aprovada).
- Ramo SUSEP preenchido pelo site; o robô confere.
- Calibração com a corretora de teste da Excelsior, sem Validar/Salvar e sem anexar.
- Protocolo devolvido no envio guardado no par.
- Acompanhamento: sondagem pelo `consulta-doc/` do passo 2, sem captcha (regra 12), assistida
  até 5 acertos seguidos e depois automática; acompanhamento manual da equipe para ajustes e
  recusas. Caixa "+" da Schmid e "Lista de vínculos" ficam para a fase 2.
- Habilitação SUSEP PF do sócio: documento `socio_susep` (com `socio_id`), pedido à 026,
  obrigatório para `com_susep` e `responsavel_tecnico`.
- Dígito da agência: campo opcional `agencia_digito` pedido à 026; sem ele nos bancos 001, 237
  e 041 → `agencia_digito_ausente`.
- Sem `socio_cpf`, o robô reusa o arquivo do RG como `CPF_SOCIO` (mesma regra da 027).
- Corretora de teste com processo no Bradesco: risco da calibração; ela para e avisa.

## Itens em aberto
Nenhum. As perguntas da primeira versão foram decididas em 12/12/2026 (seção acima). Dependem da
spec 026 (t285): o tipo de documento `socio_susep` e o campo `agencia_digito`.

## Decisões de implementação (13/12/2026, #287)
Onde a spec diverge do código da 026/027, vale o código; as divergências e as escolhas da
implementação ficam aqui. Tudo foi testado só com a página falsa local
(`backend/tests/fixtures/bradesco_falsa`); o site real não foi aberto.

- **Migração `0055`** (depois da `0054` da 027): `seguradora_tem_robo` com `'bradesco'`;
  `CHECK` de `robo_batimentos`/`robo_avisos` com `'bradesco_cadastro'`; `prints` até 20;
  `pedido_seguradoras.sondagem_em`/`sondagem_resultado`. `robos_eventos` rotula execuções de pares
  `bradesco` como `bradesco_cadastro` (o robô `bradesco` é a coleta, que não se mistura). A descida
  recusa com dados sem `CRM_PERMITIR_DOWNGRADE_COM_DADOS=1`, cancela a fila bradesco, corta os
  prints em 10 e devolve funções e `CHECK` da `0054`. O `robo_snapshot` da `0054` já traz sócios
  e `socio_id`: não mudou.
- **Sócios:** o limite passou a 14 (`MAX_SOCIOS = 20 prints − 6`: documento, sucursal, empresa,
  banco_atuacao, final e falha, mais um por sócio; com 15 a revisão manual depois do print
  `final` estouraria o `CHECK`). O banco (026) limita `ordem` a 1..10, então `socios_demais` só
  protege contra mudança futura. O responsável técnico fica fora da soma das quotas e sem `#montanteS`.
  Telefone fixo do sócio fora de 10 dígitos é ignorado (opcional no site).
- **Filial:** `filial_nao_suportada` é conferido no CNPJ do pedido (`0001`) antes de abrir o site.
- **Prévia:** etapas `documento`, `sucursal`, `empresa`, `contato`, `endereco`, `banco`,
  `atuacao`, `simples`, `socio_<n>`, `declaracao` e `anexo`. Campos do sócio com prefixo
  `socio_` (a máscara do administrativo cobre CPF, RG, nascimento, emissão, contato e endereço do
  sócio e `agencia_digito`). Anexo: `campo` = tipo do Bradesco (`CNPJ`, `ESTTO_SCIAL`...),
  `valor` = SHA-256, `nome` = `<tipo CRM>[_socio_<n>].<ext>` (o sócio vai no nome). Vários
  arquivos do mesmo tipo (ex.: contrato social em 2) viram um PDF só.
- **Trava de rede:** no preparo, além dos POSTs proibidos, todo POST fora das leituras
  (`auth-fed/`, `consulta-rbrf`, `consulta-susep`, `consulta-doc/`) é barrado e vira
  `trava_rede`. GET para outro host (fontes, CDN) é abortado em silêncio, sem `trava_rede`.
  No finalizar, `save-file/` só abre depois da barreira 1 e `cadastro/pj/` só depois da
  intenção gravada, e só uma vez.
- **Revisão (13/12/2026):**
  - Contexto com `service_workers="block"`: o tráfego de Service Worker não passa pelo
    `context.route` e furaria a trava (teste com um SW malicioso na página falsa).
  - Mensagens do site ("já possui cadastro", "cadastro em andamento", Receita, SUSEP, CEP) só
    valem se aparecerem **depois** da ação: o robô conta as ocorrências antes do clique. O portal
    em volta do app (FAQ) pode ter as mesmas frases; a página falsa tem uma FAQ com todas elas.
  - "Avançar" é `form:has(#cnpj) button[type=submit]` (o portal tem outros forms).
  - `save-file/` e `cadastro/pj/` só seguem para o host do site ou do BFF.
  - Pré-voo de CORS: conferido em 13/12/2026 que o `context.route` do Chromium não recebe o
    OPTIONS (o Playwright responde sozinho); a regra de OPTIONS na trava é só defensiva.
  - No finalizar cada sócio é preenchido uma vez (em `salvar_socios`) e conferido com a prévia
    aprovada antes do "Salvar" dele; a barreira 1 usa os sócios aprovados.
  - Lease renovada a cada passo (`renovar()`, só pelo dono e só antes da intenção); perdeu =
    para sem clicar (`lease_perdida`).
  - Falha ao gravar o envio depois do Salvar: o par vai para `envio_indeterminado` e o protocolo
    lido fica no log e em `diagnostico.protocolo_lido`.
  - Reconciliação e sondagem: no máximo uma consulta por volta, a cada 120 s (`Agenda`).
  - Lista de sócios: o CPF é conferido pelos dígitos que a linha mostra (máscara aceita, mínimo
    3 dígitos), linha a linha na ordem.
  - Fase automática da sondagem: `robo_bradesco_concluir_sondagem` (0055) faz a transição
    `enviado → concluido` com a trava do CNPJ de `cadastro_mudar_status`, histórico `origem =
    robo`, auditoria e a promoção para a carteira (`carteira_promover_pedido_como`, o corpo da
    promoção sem sessão; `carteira_promover_pedido` virou o invólucro com a permissão).
- **Barreira 2:** relê os campos da empresa na tela de validação (assume que os inputs continuam
  no DOM, desabilitados) e compara com a prévia aprovada.
- **Visibilidade:** modal e campos são conferidos por `getClientRects()`, não `offsetParent`
  (que é `null` em `position: fixed`, como o overlay do Angular CDK).
- **Sondagem (regra 12):** guardada no par (`sondagem_resultado`: `em_andamento`,
  `ja_cadastrado`, `livre`, `falhou`), que é o que a spec chama de em análise/aprovado/encerrado.
  A fase automática é a flag `sondagem_conclui_sozinha` que o **gestor** liga depois dos 5 acertos
  seguidos (não há contador automático); aí o robô conclui pela função da 0055 (acima). Na fase
  assistida, `ja_cadastrado` avisa (`robo_avisos.motivo = cadastro_encontrado`) e o gestor
  conclui pela transição normal do par;
  `livre` avisa (`cadastro_livre`). HTTP 429 para as sondagens do dia.
- **Reconciliação (regra 11):** reusa `robo_execucoes.reconciliacao_busca` da MAPFRE:
  `achado = true` (em andamento ou cadastrado), `false` (livre), `null` (falhou).
- **Canário:** dentro do worker, 1x por dia útil, como a Suhai (sem unit própria).
- **Config:** `PUT /cadastros/config/bradesco` valida tipos da sucursal, `proposta_por_foco`
  (só os 6 produtos), `bancos_duplicados`, `sondagem_hora` (HH:MM), `sondagem_max_dia` (1..500)
  e `sondagem_conclui_sozinha` (bool) → 422 `{"campo": "valores_fixos"}`. O modelo do front traz
  a sucursal 617 e a tabela da regra 6; `bancos_duplicados` só com `237` (os outros 6 códigos
  repetidos saem da calibração).
- **Telas:** prévia do Bradesco reusa a da Suhai (seções + "Sócio n" + anexos). Selo da sondagem
  no par. A coluna na matriz de acompanhamento **não** foi feita (fica para depois).
- **Suposições que só a calibração confirma** (revistas na calibração de 13/12, abaixo): caminhos dos JSONs (`listaSucursais.json`,
  `bancos.json`, `simples.json`) e o formato dos itens; ids dos inputs de anexo
  (`labelAnexoCNPJ`... `labelAnexoRgSocio`, `labelAnexoCpfSocio`, `labelAnexoSusepSocio`);
  `#formSocio`, `#formPJ button[type=submit]`, `#listaSocios`, `.modal-erro`,
  `.dialogo-anexando`; texto da opção do banco (`NNN - Nome`) e da alíquota (percentual);
  resposta de `save-file/` (`zidP8`) e de `cadastro/pj/` (`ZNUM_PROTOC`); texto da tela de
  validação ("Validação do Dados") e do protocolo (`PROTOCOLO - N.`); textos de erro do passo 2.

## Calibração no site real (13/12/2026, #293)
O canário de produção falhou em 13/12 (`#cnpj`, `Jurídica`, `bundle` e os 3 JSONs). O site foi
aberto em Chromium headless (4 aberturas, 2 consultas do passo 2 com minutos de intervalo), sem
clicar em Validar/Salvar, sem anexo e sem abrir o acompanhamento. Os passos 1 e 2 foram vistos na
tela; lista de sucursais e formulário PJ **não** (ver o último item), e foram conferidos só no
bundle do site (`main.<hash>.js`, o mesmo hash do mapeamento de 12/12).

- **Bundle e JSONs:** vêm do WCM do portal, com o nome no parâmetro, não no caminho:
  `.../wcm/connect/cl_institucional_sal/sta_cadastrodigital_prd/cnt_cadastro_digital_prd?SRV=cmpnt&cmpntname=main.<hash>.js&...`.
  Os JSONs são o mesmo endereço com `cmpntname=assets/dados/<nome>` (sem `subtype`). O canário
  acha o bundle pelo `cmpntname=main.<hash>.js` e deriva dele os JSONs (`url_do_json`).
- **Formato dos JSONs:** sucursal com `codigoSucursal`, `nomeSucursal`, `descricaoCanalVenda`
  (`REDE`, `MERCADO`, `CORPORATE`; o "Não" do site, `CORPORATE_MERCADO`, junta MERCADO e
  CORPORATE), `enderecoUf`, `enderecoCidade`; banco com `codigo` e `descricao`.
- **Passo 1:** o rótulo é "Juridica" (sem acento); o robô usa
  `mat-radio-group#tipoPessoa mat-radio-button[value="j"]`. O `#cnpj` existe com `hidden` até
  escolher Jurídica (o canário espera `attached`, não visível). "Voltar" é `button` sem atributo
  `type`, então `form:has(#cnpj) button[type=submit]` é só o "Avançar". Abrir direto
  `#/credenciamento` funciona.
- **Passo 2:** Receita e SUSEP responderam em ~1 s. SUSEP fora do ar mostra o mesmo texto da
  Receita ("Tente novamente mais tarde, falha na autenticação de dados."); "Susep inválida." é o
  único texto próprio da SUSEP.
- **Passo 3:** a tela **não** mostra o `ZMSG_RETORNO` da API. "já possui cadastro" vira "Foi
  localizado cadastro na CIA para o CPF/CNPJ. Favor entrar em contato..." (frase do robô:
  `localizado cadastro na cia`); "em andamento" vira "Foi localizado cadastro em andamento na
  Cia..." (frase `cadastro em andamento`, igual). Visto na tela com a corretora de teste.
- **Trava de rede:** o portal faz POST de telemetria a cada página (Dynatrace, goadopt, Google).
  POST para host que não é do site nem do BFF passa a ser abortado em silêncio (antes virava
  `trava_rede` e pararia toda execução real). `save-file/`, `cadastro/` e os proibidos continuam
  barrados em qualquer host; POST não listado no host do site/BFF continua `trava_rede`.
- **Lista de sucursais (do bundle):** radios `mat-radio-button[name=flagFiltraSegmento]` (o input
  leva o nome do grupo; o robô clica no `mat-radio-button`); `select#estado` usa `[ngValue]` (o
  `value` da opção é do Angular, "N: ES"), então UF e cidade são escolhidas pelo texto da opção;
  itens `#listSucursal .bs-media__item` com "Ver no mapa" (`a.bs-button__sucursal`) e
  "Continuar" (`button.bs-button__sucursal`).
- **Formulário PJ (do bundle):** não existe `#formPJ`, `#formSocio`, `#listaSocios`,
  `.modal-erro` nem `.dialogo-anexando`. "Validar" e depois "Salvar" são `button.bs-button` de
  `app-pessoa-juridica` (fora do `app-socio`, que tem outro "Salvar"), trocados por outro
  elemento na tela de validação (com "Editar"). O sócio abre pelo cabeçalho "Inclua um Sócio"
  (`mat-expansion-panel-header`; não há botão "Incluir Sócio"); o painel fica sempre no DOM e
  aberto tem `mat-expanded`. Lista de sócios: `table.table-header`, com a última linha
  `tr.ln-totais` ("Total"). Modal: `app-modal .bs-alert`. Anexando: `app-anexando-arquivo-dialog`.
  Anexos do sócio: `labelAnexoRGSocio`, `labelAnexoCPFSocio`, `labelAnexoSusepSocio`
  (`labelAnexoCNPJSocio` e `labelAnexoFoto3x4Socio` existem, não usados). Simples: valores `X`
  ("Optante") e vazio ("Não Optante"); os radios são escolhidos pelo `value` do
  `mat-radio-button`.
- **Banco:** a opção do `select#banco` tem `value` = código, repetido em 7 códigos (237 = "Banco
  NEXT" e "Banco Bradesco"); o robô escolhe pelo índice da opção com o nome da config.
- **Revisão do PR #294:**
  - Trava de rede: `save-file/`, `cadastro/` e os proibidos são barrados antes de qualquer outra
    regra (rastreador inclusive). O POST abortado em silêncio vale só para host fora de
    `bradescoseguros.com.br`/`bradesco.com.br`; host do Bradesco fora da lista continua barrado.
    Nas gravações de rede da calibração nenhum beacon (Dynatrace `/bf`, `rb_*`) foi para o host
    do site: todos foram para hosts de terceiros.
  - "Não foi localizado cadastro na CIA" contém a frase do já cadastrado: é a 1ª chave de
    `FRASES_DOC`, com o código neutro `consulta_doc_inconclusiva` (revisão manual; na sondagem,
    `falhou`).
  - Banco: com rótulo na config o robô sempre filtra por ele e, depois do select, confere o
    índice que ficou selecionado (diferente = `banco_ambiguo`).
  - URL dos JSONs: o bundle do site pede `cmpntname=assets%2Fdados%2F<nome>&source=content&__SPNS__=...`
    (com `%2F`, sem `subtype`), igual ao que `url_do_json` monta; conferido com GET no site.
    O contrato do canário inclui `cmpntname=assets%2Fdados%2F`, os 3 nomes de JSON e "Inclua um
    Sócio" (o bundle escapa o acento como `\xNN`, e o contrato aceita essa forma).
- **Página falsa** atualizada para tudo acima (bundle e JSONs pelo `cmpntname`, componentes,
  textos e chaves do site).
- **Ainda não visto na tela:** lista de sucursais, formulário PJ, painel do sócio, máscaras,
  modal, anexos, tela de validação e protocolo. A corretora de teste já tem cadastro no Bradesco:
  o passo 3 para em `ja_cadastrado` (a sondagem confirma o estado "já cadastrado"). O pedido de
  teste também não tem par Bradesco, data de fundação, capital social nem sócios. Para ver o
  formulário é preciso uma corretora sem cadastro no Bradesco (calibração, regra 1).
