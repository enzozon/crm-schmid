# Spec 027 — Robô Suhai: cadastro pelo formulário público (Pipefy) no padrão Excelsior

- **Status:** aprovada (pré-aprovada pelo Enzo em 12/12/2026; as 5 perguntas da primeira versão
  foram decididas pelo orquestrador em 12/12/2026, ver "Decisões do orquestrador")
- **Issue:** #286
- **Tamanho (/maestro):** crítica (integração externa com envio irreversível, dados pessoais de
  sócio e bancários, documentos, migração)
- **Autor / data:** executor (Claude) — 2026-12-12
- **Depende de:** 026 (sócios, perguntas novas e declaração do Simples no pedido; #285), 017i e
  017j (fila, prévia com hash, aprovação, intenção, `envio_indeterminado`, canário), 019 (saúde
  dos robôs), 022 (diagnóstico e avisos), 024 (prints da prévia), 025 (fila por seguradora,
  `seguradora_tem_robo`, catálogo `<robo>.<motivo>`, migração `0052`)
- **Implementação:** só depois da 026 mesclada. Esta PR traz só a spec.

## Objetivo
Hoje a equipe preenche à mão o formulário público de cadastro de corretor da Suhai (Pipefy). O
robô Suhai faz esse preenchimento com as garantias da Excelsior: preparar, prévia com prints,
aprovação do gestor amarrada ao hash e envio idempotente. O gestor só aprova o que viu, e nada
sai duas vezes. Se o site pedir um desafio de captcha no envio, o robô para sem enviar e a
equipe envia à mão com a prévia.

## O site (resumo do mapeamento de 12/12/2026)
- Formulário público do Pipefy, **página única**, sem login e sem etapas:
  `https://app.pipefy.com/public/form/sNjIU2vu` (o ID tem **I maiúsculo** depois de `Nj`).
  Título "Cadastro Corretor | Suhai Seguradora". Mensagem depois do envio: "Pedido de cadastro
  enviado."
- Todo campo tem `id="publicForm-<Tipo>-<field_id>"`, estável, vindo do schema. O schema vivo
  sai da consulta GraphQL pública `getPublicFormPublicAPI(formId)` em
  `POST https://app.pipefy.com/public_api`, sem autenticação: ids, rótulos, tipos, obrigatórios,
  `displayState` e opções dos selects.
- Campos condicionais: cada resposta que é gatilho chama `getConditionalFields(formId,
  currentFieldValues)` e o campo novo aparece em 1 a 2 s.
- O envio é a mutation `submitPublicForm(formId, filledFields, captchaToken, ...)`, disparada
  pelo botão `#submit-form-button` ("Enviar Cadastro") **depois** do hCaptcha invisível. O
  hCaptcha pode mostrar um desafio visual em navegador headless.
- Anexos: escolher o arquivo já faz o upload (`GET /upload_attachments/new` devolve a URL
  assinada e o navegador faz `PUT` no S3 do Pipefy), sem enviar o formulário.
- O Pipefy manda analytics sem parar (mixpanel, faro, `/analytics/track_event`): o robô **nunca**
  espera `networkidle`, só condições concretas.
- O formulário não confere duplicidade: dois envios criam dois cartões na Suhai. A idempotência
  é toda do CRM.
- O formulário público não dá acompanhamento: depois do envio, a equipe marca "Concluído" à mão,
  como hoje.

## Regras de negócio
1. **Fila, lease e worker (igual à 025, regra 1):**
   - uma execução ativa por par em `robo_execucoes`, reivindicada com `FOR UPDATE SKIP LOCKED`
     e filtro `seguradora = 'suhai'` (o `reivindicar` de `excelsior.py` e o `_REIVINDICAR` de
     `finalizar.py` já recebem a seguradora);
   - `preparar`: até 3 tentativas, esperas de 10 s e 30 s entre elas
     (`ESPERAS_RETENTATIVA`), só para motivos transitórios (regra 11);
   - `finalizar`: 1 tentativa, nunca refeita sozinha;
   - lease: 900 s no preparar e 900 s no finalizar (a página é uma só; os uploads do
     finalizar cabem com folga);
   - **worker próprio:** `python -m app.robos.suhai --intervalo 30`, serviço
     `crm-robo-suhai.service`, no molde do `crm-robo-excelsior.service`. Decidido aqui: worker
     separado, como a MAPFRE, para uma falha do Pipefy não parar a fila da Excelsior. Cada
     worker só abre um Chromium por vez.
2. **Disparar (preparar):** rota e função de hoje (`POST /cadastros/pares/{id}/robo`,
   `cadastro_disparar_robo`), para gestor e administrativo. Par `suhai` em
   `pronto_para_envio`, com aceite cuja Ciência inclui a Suhai, sem `duplicado_de` pendente.
   `seguradora_tem_robo` passa a incluir `'suhai'`.
3. **Preparar: preenche tudo e para antes de "Enviar Cadastro":**
   1. lê o snapshot (`robo_snapshot`) e confere, **antes de abrir o navegador**, os bloqueios
      (aceite, status, duplicidade, config) e os dados (regra 6). Qualquer falta para aqui, sem
      tocar no site;
   2. abre um Chromium headless sem sessão em `SUHAI_URL` e espera
      `#publicForm-Select-como_nos_conheceu` visível (60 s);
   3. lê o schema por `getPublicFormPublicAPI` (de dentro da página, mesma origem) e o compara
      com o esperado: cada `field_id` da tabela da regra 5 existe, com o mesmo tipo e o mesmo
      obrigatório; as opções usadas existem ("Assessoria", o nome da assessoria da config, o
      banco do pedido, a UF e o estado). Diferença: `formulario_mudou` ou o motivo específico
      (`banco_nao_listado`, `assessoria_nao_listada`);
   4. preenche os campos na ordem da página (regra 5), esperando cada condicional aparecer;
   5. **não anexa nada** (regra 8): a prévia lista os anexos a partir do storage;
   6. confere os zeros à esquerda e, se o site os perde, põe o aviso na prévia (regra 7);
   7. lê de volta cada campo da página e monta a prévia; tira os prints (regra 9);
   8. relê `robo_dados_sha256`; se mudou durante o preparo, `revisao_manual/dados_mudaram`.
   - **Travas do preparar:** o robô nunca clica em `#submit-form-button`; a rota do contexto
     aborta qualquer `POST /public_api` cujo corpo tenha `mutation` (só passam as `query`
     `getPublicFormPublicAPI` e `getConditionalFields`), qualquer `/upload_attachments/` e
     qualquer requisição ao S3. Os rastreadores são abortados como na Excelsior
     (`previa.rastreador`). Os scripts do hCaptcha carregam normalmente.
4. **Valores fixos (`seguradora_config.valores_fixos` da `suhai`):**

   | Chave | Campo do site | Valor |
   |---|---|---|
   | `como_conheceu` | Como você conheceu a Suhai? | "Assessoria" (único valor aceito; outro dá `config_incompleta`) |
   | `assessoria_nome` | Lista Nome Assessoria | a razão social da Schmid **exatamente** como está na lista da Suhai (sem acento, caixa alta) |
   | `assessoria_email` | E-mail da assessoria | o e-mail da assessoria, por exemplo `<email-da-assessoria>`. Fica **só no banco**, nunca no repositório, em fixture ou em prompt |

   - O gestor preenche uma vez na tela de configuração. O `PUT /cadastros/config/suhai` confere
     o formato do e-mail ao salvar. A mudança gera versão nova da config e invalida as prévias
     abertas, sem código novo (como na 025).
   - Sem algum dos três, o preparo para antes de abrir o site: `config_incompleta`.
5. **Mapa campo → origem → seletor.** Seletor = `#publicForm-<Tipo>-<field_id>`. "Pedido" =
   `pedidos_cadastro`; "bancários" = `pedido_dados_bancarios`; "responsável" = a linha de
   `pedido_socios` com `responsavel = true` (026). Ordem = ordem da página.

   | Campo do site | Seletor (sem o `#publicForm-`) | Tipo | Origem no CRM |
   |---|---|---|---|
   | Como você conheceu a Suhai? | `Select-como_nos_conheceu` | select, gatilho | `valores_fixos.como_conheceu` |
   | Lista Nome Assessoria | `Select-lista_nome_assessoria` | select pesquisável | `valores_fixos.assessoria_nome` |
   | E-mail da assessoria | `Email-e_mail_da_assessoria` | e-mail | `valores_fixos.assessoria_email` |
   | Razão Social | `ShortText-raz_o_social` | texto | pedido `razao_social` |
   | Nome Fantasia | `ShortText-nome_corretor_a` | texto | pedido `nome_fantasia`; vazio → `razao_social` |
   | CNPJ | `Document-cnpj` | documento | pedido `cnpj`, só dígitos (o site põe a máscara) |
   | SUSEP | `Numeric-susep` | number | pedido `susep`, só dígitos |
   | CEP | `Numeric-cep` | number | pedido `cep`, só dígitos |
   | Endereço | `ShortText-endere_o` | texto | pedido `logradouro` |
   | Número | `Numeric-n_mero_da_resid_ncia` | number | pedido `numero` (regra 7) |
   | Complemento | `ShortText-complemento` | texto, opcional | pedido `complemento` |
   | Bairro | `ShortText-copy_of_complemento` (id enganoso) | texto | pedido `bairro` |
   | Cidade | `ShortText-copy_of_bairro` (id enganoso) | texto | pedido `cidade` |
   | Estado | `Select-estado` | select, nome por extenso | pedido `uf` → nome (mapa fixo das 27 UFs no código) |
   | UF | `Select-uf` | select, sigla | pedido `uf` |
   | Possui Cadastro CCM | `Radio-copy_of_possui_cadastro_ccm-0` (Sim) / `-1` (Não) | radio, gatilho | regra 6.3 |
   | Código CCM | `Numeric-c_digo_ccm` | number, só se Sim | pedido `inscricao_municipal`, só dígitos |
   | Email Principal da Corretora | `Email-email` | e-mail | pedido `email` |
   | Número Celular | `Phone-n_mero_celular` | telefone | pedido `whatsapp`, senão `telefone`; precisa ter 11 dígitos (regra 6.4) |
   | Banco | `Select-banco` | select "NNN - Nome" | bancários `banco_codigo`: a opção que começa com `NNN - ` |
   | Agência | `Numeric-ag_ncia` | number | bancários `agencia`, só dígitos |
   | Conta | `Numeric-conta` | number | bancários `conta`, só dígitos |
   | Dígito da conta | `Numeric-d_gito_da_conta` | number | bancários `digito` (regra 7) |
   | Nome Usuário Master | `ShortText-nome_cadastro_cotador_usu_rio_1` | texto | responsável `nome` |
   | CPF para Usuário Master | `Document-cpf_cadastro_cotador_usu_rio_2` | documento | responsável `cpf`, só dígitos |
   | E-mail do Usuário Master | `Email-email_cadastro_cotador_usu_rio_1` | e-mail | responsável `email` |
   | Celular do Usuário Master | `Phone-celular_cadastro_cotador_usu_rio_1` | telefone, opcional | responsável `celular` (vazio: fica em branco) |
   | Retém INSS com outra seguradora? | `Select-retem_inss_com_outra_seguradora` | select SIM/NÃO, gatilho | pedido `retem_inss` |
   | Qual seguradora retém o INSS? | `ShortText-qual_seguradora_retem_o_inss` | texto, só se SIM | pedido `retem_inss_seguradora` |
   | CNPJ da seguradora que retém | `Document-cnpj_da_seguradora_que_retem_o_inss` | documento, só se SIM | pedido `retem_inss_cnpj` |
   | Possui outra corretora na Suhai? | `Radio-possui_outra_corretora_cadastrada_na_suhai-0` / `-1` | radio, gatilho | pedido `outra_corretora` |
   | Outro CNPJ, 2º, 3º | `Numeric-caso_possua_outra_corretora_cadastrada_na_companhia_informe_o_outro_cnpj_ou_cpf`, `Numeric-copy_of_caso_possua_...`, `Numeric-copy_of_informe_o_2_cnpj_ou_cpf_caso_tenha` | number, só se Sim | pedido `outras_corretoras_cnpj`, na ordem, só dígitos (regra 7) |
   | Data de fundação | `Date-informar_a_data_de_funda_o_da_corretora` | data em 3 segmentos | pedido `data_fundacao` (regra 5.1) |
   | Anexos (6 campos) | `Attachment-*` | arquivo | regra 8; **só no finalizar** |
   | Nome do Executivo, Por onde nos conheceu | — | — | nunca aparecem com "Assessoria"; não preencher |
   | CADASTRO CORRETOR # | `cadastro_corretor` | id automático | não preencher |

   **5.1. Como preencher cada tipo (mecânica do mapeamento):**
   - texto e e-mail: `fill`;
   - number (`Numeric-*`): `fill` só com dígitos (texto com ponto ou hífen faz o Playwright
     falhar com "Cannot type text into input[type=number]");
   - documento (`Document-*`): digitar só dígitos e sair do campo (Tab); esperar a máscara e a
     ausência de "Invalid document ID" (5 s). Com a mensagem: `documento_invalido`;
   - select: clicar no seletor, digitar o texto para filtrar, clicar na opção por **texto exato**
     escopada ao menu aberto (a lista de países dos telefones também tem `[role=option]`) e
     esperar o `input_value` do select ser o texto escolhido;
   - radio: `.check(force=True)` em `-0` (Sim) ou `-1` (Não);
   - telefone: clicar `.iti__selected-country` do campo (0 = celular da corretora, 1 = master),
     clicar `#iti-0__item-br` ou `#iti-1__item-br`, esperar o placeholder `(99) 99999-9999`
     e digitar DDD + número, sem 55. O padrão do site é Estados Unidos +1: esquecer a troca é o
     erro mais provável e a leitura de volta confere a bandeira;
   - data: a ordem é **MM/DD/AAAA**. Clicar `[data-testid=month-input]` dentro de
     `[data-testid=date-input-wrapper]` do campo e digitar `mm`, `dd` e `aaaa` em sequência;
     esperar os três segmentos com os valores certos;
   - condicional: depois do gatilho, esperar o seletor do campo novo visível (10 s). Não
     apareceu: `campo_nao_apareceu` (transitório).
6. **Validações antes de abrir o site (todas sem tocar no Pipefy):**
   1. **Pedido sem os dados da 026** (pedido antigo): sem sócio `responsavel`, ou sem `nome`,
      `cpf` ou `email` dele, ou com `data_fundacao`, `retem_inss` ou `outra_corretora` nulos,
      ou `retem_inss = true` sem seguradora e CNPJ, ou `outra_corretora = true` sem CNPJ →
      `revisao_manual/faltam_dados_socios`. O diagnóstico lista os **nomes** dos campos que
      faltam, nunca valores. A equipe completa o pedido (017m) e prepara de novo.
   2. Mais de 3 em `outras_corretoras_cnpj` → `revisao_manual/outras_corretoras_demais`.
   3. **CCM (decidido aqui):** "Possui CCM" = Sim **só** se a corretora é de São Paulo/SP
      (`uf = 'SP'` e `cidade` igual a "São Paulo", comparando sem acento e sem caixa) **e** tem
      `inscricao_municipal` com algum dígito; o Código CCM é a inscrição só com dígitos. Em
      qualquer outro caso, Não. Motivo: o CCM é o cadastro de contribuintes da Prefeitura de
      São Paulo; a inscrição municipal de outra cidade não é CCM.
   4. Celular da corretora: `whatsapp` com 11 dígitos, senão `telefone` com 11 dígitos. Nenhum
      → `revisao_manual/celular_ausente` (o campo é obrigatório e a máscara Brasil é de celular).
   5. Banco: nenhuma opção começa com o código de 3 dígitos → `revisao_manual/banco_nao_listado`
      (conferido no schema, regra 3.3).
   6. Documentos: regra 8.
7. **Campos numéricos: S/N, X e zero à esquerda:**
   - `numero` que não é só dígitos depois de tirar espaços (ex.: "S/N", "12A", "km 5") →
     `revisao_manual/numero_nao_numerico`. O robô nunca inventa um número.
   - `digito` da conta que não é só dígitos (ex.: "X") → `revisao_manual/digito_conta_x`.
   - **Zero à esquerda (decisão do orquestrador: não bloqueia):** os campos `type=number` podem
     perder o zero no envio (CEP de São Paulo começa com 0, agências e CNPJs também). Quem
     preenche à mão sofre a mesma perda no mesmo formulário, então o robô segue e avisa. O
     mapeamento não confirmou o comportamento, porque só a mutation mostra o valor final. A
     verificação, sem enviar, é em duas camadas:
     1. **No preparar (aviso na prévia):** o robô responde o último gatilho ("Possui outra
        corretora") **depois** de todos os campos numéricos e lê o corpo do
        `getConditionalFields` que o site manda (interceptado na rota, sem alterar). Se
        `currentFieldValues` traz os campos numéricos e algum veio sem o zero ou como número
        JSON, a prévia ganha o item `{etapa: 'aviso', campo: 'zero_a_esquerda', valor: 'o
        formulário da Suhai remove o zero à esquerda do <CEP/agência/...>'}`, com os
        **rótulos** dos campos afetados, nunca os valores. O aviso entra no hash e aparece em
        destaque no card. Se o Pipefy não mandar os campos numéricos nesse corpo, a camada 1
        não conclui nada e vale a camada 2.
     2. **No finalizar (barreira, regra 10.4):** o corpo da `submitPublicForm` é interceptado
        antes de sair e comparado com a prévia. Nos campos numéricos, a comparação ignora os
        zeros à esquerda: a perda do zero não aborta. Se a perda aparecer sem o aviso na prévia,
        o diagnóstico da execução registra `zeros_perdidos = true` (sem valores), para corrigir
        a camada 1.
   - **Calibração antes do 1º envio:** a primeira tarefa da implementação é ver no site real,
     com dados fictícios e **sem anexar nem enviar** (como no mapeamento), se a camada 1 traz os
     campos numéricos e se o zero se perde. O primeiro envio supervisionado confirma pelo
     `filledFields` (seção Estratégia de teste).
   - Valores sem zero à esquerda nunca são afetados.
8. **Anexos (decidido aqui: só no finalizar):**

   | Campo do site (`Attachment-…`) | Obrigatório | Origem (`pedido_documentos` ok) | Nome enviado |
   |---|---|---|---|
   | `anexar_c_pia_rg` | sim | `socio_rg` do responsável (`socio_id`) | `rg_socio.<ext>` |
   | `anexar_c_pia_cpf` | sim | `socio_cpf` do responsável; sem ele, o mesmo arquivo do `socio_rg` (RG novo e CNH trazem o CPF) | `cpf_socio.<ext>` |
   | `cadastro_de_contribuintes_mobili_rios_ccm` | não | nenhum (o CRM não tem o documento do CCM); fica vazio | — |
   | `anexar_c_pia_contrato_social_e_ltima_altera_o` | sim | `contrato_social` (até 2 arquivos, os dois no mesmo campo) | `contrato_social_1.<ext>`, `contrato_social_2.<ext>` |
   | `anexar_declara_o_de_optante_pelo_simples` | só para optante sediada na cidade de São Paulo | `declaracao_simples`; nas demais, anexa se existir | `declaracao_simples.<ext>` |
   | `anexar_declara_o_de_isen_es_tribut_rias_se_houver` | não | `declaracao_isencoes`, se houver | `declaracao_isencoes.<ext>` |

   - Os anexos de RG e CPF são **sempre** do sócio `responsavel` (o mesmo do usuário master),
     pelo `socio_id` do documento.
   - Falta `socio_rg` e `socio_cpf` do responsável (os dois), falta `contrato_social`, ou falta
     `declaracao_simples` com `simples = true` e corretora sediada no **município** de São Paulo
     (`uf = 'SP'` e cidade "São Paulo", comparação da regra 6.3) →
     `revisao_manual/documento_ausente`, no preparar, antes de abrir o site. Só um dos dois
     (RG ou CPF): o arquivo que existe vai nos dois campos.
   - No preparar, o robô lê cada arquivo do storage e confere tamanho e SHA-256 contra
     `pedido_documentos` (`documento_alterado`), como na 025. A prévia lista os anexos com
     campo, nome enviado, mime, tamanho e SHA-256. O arquivo vai como está (PDF, JPG ou PNG):
     o Pipefy aceita qualquer tipo, sem conversão.
   - O nome enviado é canônico: o nome original pode conter o nome da pessoa.
   - **Por que só no finalizar:** escolher o arquivo já sobe o documento para o S3 do Pipefy,
     mesmo sem enviar o formulário. Anexar no preparar mandaria RG, CPF e contrato social para
     um terceiro **antes** da aprovação do gestor, a cada preparo e a cada retentativa, e
     deixaria cópias órfãs sem cartão (o mapeamento já deixou 2 PDFs fictícios órfãos). A
     aprovação do gestor é o portão para os dados saírem do CRM. Custo: o print da prévia
     mostra os campos de anexo vazios; a lista da prévia (nome, tamanho, SHA-256) substitui a
     imagem.
   - **Risco que fica:** um finalizar que para depois dos uploads e antes do envio (desafio de
     captcha, barreira, queda) deixa órfãos no S3 do Pipefy, já com a aprovação do gestor para
     mandar esses dados à Suhai. Não há como apagá-los pelo formulário público. Registrado no
     diagnóstico da execução (`anexos_orfaos = true`, sem nomes).
   - Os bytes lidos no preparar ficam em `$CRM_RAIZ/robo-anexos/<execução>/<nome>` (pasta 0700,
     arquivo 0600, 24 h), como na 025. O finalizar sobe **exatamente** esses bytes, conferidos
     de novo pelo SHA-256 da prévia.
9. **Prévia e prints (024):**
   - `previa` = lista de `{etapa, campo, valor}` lida **de volta da página** (`input_value`,
     `is_checked`, texto dos segmentos da data, bandeira e número dos telefones). `etapa` é a
     seção: `assessoria`, `empresa`, `endereco`, `ccm`, `contato`, `banco`, `master`,
     `tributos`, `fundacao`; mais `aviso` (regra 7) e `anexo` (`campo` = campo do site,
     `valor` = SHA-256, com `nome`, `mime` e `tamanho`). Ordem da página: a mesma tabela serve
     à equipe para enviar à mão (regra 10.8).
   - `dados_sha256` = `robo_dados_sha256(tenant, par)`. O snapshot passa a incluir
     `pedido_socios` do pedido (se a 026 já não incluir) e os documentos ok com o SHA-256.
   - `previa_sha256` = `previa.previa_sha256(dados_sha256, previa)`, como na Excelsior.
     Validade 24 h e imutabilidade (`robo_previa_imutavel`) iguais à 017i.
   - **Prints** (viewport 1280×900, a página é longa): `assessoria_empresa`,
     `endereco_ccm`, `contato_banco`, `master_tributos` e `final` (rolada até o botão
     "Enviar Cadastro", sem clicar). Cada print rola até o primeiro campo da seção. Em
     `$CRM_RAIZ/robo-prints/<execução>/<n>.png`, lidos só pelo gestor, 24 h. Na falha final
     (revisão manual) ficam os já tirados mais `falha`, como na 024.
   - Tempos por passo em `robo_execucoes.tempos`. Passos do preparo: `snapshot`, `abrir`,
     `schema`, `assessoria`, `empresa`, `endereco`, `ccm`, `contato`, `banco`, `master`,
     `tributos`, `fundacao`, `zeros`, `previa`, `prints`. Passos do envio: `recheque`, `abrir`,
     `preencher`, `anexos`, `barreira`, `enviar`, `intencao`, `confirmar`.
10. **Finalizar (só depois da aprovação do gestor):**
    1. **Recheque no banco, antes de abrir o navegador:** `robo_motivo_finalizar` (status,
       `envio_real_ativo`, canário, Ciência, prazo de 24 h, hash). Recusa → `abortada` com o
       motivo do catálogo.
    2. **Refaz o preenchimento** (rotina do preparar, com a mesma comparação de schema) e lê a
       prévia de volta. O hash recalculado precisa ser igual ao aprovado; diferente →
       `abortada/hash_divergente`, sem anexar.
    3. **Anexa** os bytes guardados (regra 8), um campo por vez, escopado por
       `#publicForm-Attachment-<id> [data-testid=attachments-input-file]`, e espera o nome de
       cada arquivo na lista do campo (60 s por arquivo). Falhou → `abortada/upload_falhou`.
    4. **Barreira na rede (decidido aqui; diferença da Excelsior):** o clique em "Enviar
       Cadastro" só dispara o hCaptcha; o efeito irreversível é a `submitPublicForm`. Por
       isso a intenção é gravada no momento em que a mutation passa pela rota do contexto, e
       não antes do clique:
       - o robô clica em `#submit-form-button`;
       - a rota intercepta o `POST /public_api` com `submitPublicForm` e, **antes** de deixar
         sair: (a) compara `filledFields` com a prévia (textos iguais; números como texto, com
         zeros à esquerda ignorados, regra 7; CNPJ e CPF pelos dígitos; telefone e data pelos
         dígitos) e (b) chama
         `robo_registrar_intencao_clique(execução, dono, hash)` em `COMMIT` próprio;
       - só com as duas OK a rota faz `continue`. Divergência → `route.abort()` e
         `abortada/valor_divergente`; recusa da função →
         `route.abort()` e `abortada` com o motivo dela. O diagnóstico de divergência leva só
         os `fieldId`, nunca valores;
       - formato exato de telefone, data e anexo no `filledFields` ainda não foi visto: a
         comparação desses três é por dígitos e por quantidade de anexos por campo até a
         primeira execução supervisionada confirmar o formato.
    5. **Captcha (decisão do Enzo):** depois do clique, o robô espera até 30 s o primeiro de
       três sinais:
       - a mutation interceptada → segue para o passo 6;
       - o desafio visível (iframe do hCaptcha com o desafio aberto) → `abortada/captcha_desafio`;
       - nenhum dos dois → `abortada/captcha_sem_resposta`.
       Nos dois últimos casos a rota não viu a mutation, então **nada foi enviado**, com certeza
       (toda requisição da página passa pela rota). O robô **nunca** resolve o captcha, nem por
       serviço externo, e não tenta de novo sozinho. O par fica em `pronto_para_envio` e libera
       o envio manual (regra 10.6). Um print `captcha` fica só no disco (`robo-falhas`), como
       os retratos de falha da Excelsior.
    6. **Confirmação:** com a mutation liberada, o robô espera a resposta (30 s):
       - 200 com `data.submitPublicForm.repoItem.id` → `robo_concluir_finalizacao` com
         `protocolo_seguradora = <repoItem.id>`; o par vai para `enviado` (histórico
         `origem = 'robo'`). A mensagem "Pedido de cadastro enviado." é conferida como reforço,
         não como prova;
       - resposta com `errors`, sem `repoItem.id`, 5xx, timeout ou queda →
         `robo_marcar_indeterminado` (`envio_sem_confirmacao` ou `envio_recusado`); o par vai
         para `envio_indeterminado`. Nunca reenvia: a reconciliação é humana
         (`cadastro_reconciliar_envio`), como na Excelsior, porque o formulário público não
         permite consultar se o cartão foi criado.
    7. **Depois de `enviado`:** o Pipefy público não dá acompanhamento. A equipe marca
       Concluído (ou Recusado) à mão quando a Suhai responder, como hoje.
    8. **Envio manual (decidido aqui; muda a regra da `0052`):** além de "seguradora sem robô
       ou com `envio_real_ativo = false`" (025, D5), a transição manual para `enviado` passa a
       valer quando a última execução do par terminou em `revisao_manual` (preparar) ou em
       `abortada` com `captcha_desafio` ou `captcha_sem_resposta`, e não há execução com
       intenção sem reconciliação. A equipe abre o formulário, preenche pela tabela da prévia
       (mesma ordem da página) e registra o envio manual com observação. A regra é genérica:
       vale também para Excelsior e MAPFRE em revisão manual.
11. **Esperas e retentativas (sempre por condição concreta, nunca `networkidle`):**

    | Espera | Condição | Teto |
    |---|---|---|
    | carregar a página | `#publicForm-Select-como_nos_conheceu` visível | 60 s |
    | schema | resposta da `getPublicFormPublicAPI` | 30 s |
    | ação local (preencher, clicar) | padrão do contexto | 15 s |
    | condicional | seletor do campo novo visível | 10 s |
    | documento (CNPJ/CPF) | máscara aplicada e sem "Invalid document ID" | 5 s |
    | select | `input_value` = opção escolhida | 5 s |
    | telefone | placeholder `(99) 99999-9999` | 5 s |
    | upload (finalizar) | nome do arquivo na lista do campo | 60 s por arquivo |
    | captcha (finalizar) | mutation, desafio ou nada | 30 s |
    | confirmação (finalizar) | resposta da mutation | 30 s |

    Transitórios (refeitos até 3 tentativas no preparar): `site_fora`, `suhai.timeout`,
    `campo_nao_apareceu`. Todo o resto para na primeira vez. O finalizar nunca é refeito.
12. **Canário Suhai (no worker, 1× por dia útil, como o da MAPFRE):**
    - abre a página, espera o campo inicial e lê o schema por `getPublicFormPublicAPI`;
    - compara com o esperado (todos os `field_id` da regra 5, tipos, obrigatórios, "Assessoria"
      e o nome da assessoria da config na lista);
    - não digita, não clica, aborta todo `POST` que não seja `query` de leitura;
    - grava com `robo_registrar_canario(..., 'suhai', ...)`. Falha cancela as execuções
      pendentes sem intenção e bloqueia aprovações, como hoje.
13. **Isolamento de ambiente (017i, regra 8):** `SUHAI_URL` vem do `crm-robo.env`. Fora de
    `APP_ENV=production`, só URL loopback (página falsa) e toda requisição para fora do
    loopback é abortada (`validar_url`, `pode_requisitar`). Nenhum teste, canário ou
    homologação clica em "Enviar Cadastro" no site real.
14. **Diagnóstico (022):** falha de página passa pelo saneador e pelo diagnóstico com IA, como na
    Excelsior. Motivos de dado (regra 6 e 7) usam só o catálogo, sem IA.

## Motivos (catálogo `suhai.<motivo>`, `Robo` ganha `"suhai"`)
| Código | Tipo | `causa` | Etapa | Quando |
|---|---|---|---|---|
| `duplicado` | bloqueio | dado_invalido | preparar | pedido com `duplicado_de` sem revisão |
| `config_incompleta` | técnico | outro | preparar | falta `como_conheceu`, `assessoria_nome` ou `assessoria_email` |
| `faltam_dados_socios` | dado | dado_invalido | preparar | pedido sem os dados da 026 (regra 6.1) |
| `outras_corretoras_demais` | dado | dado_invalido | preparar | mais de 3 CNPJs de outras corretoras |
| `celular_ausente` | dado | dado_invalido | preparar | nem whatsapp nem telefone com 11 dígitos |
| `numero_nao_numerico` | dado | dado_invalido | preparar | número do endereço com letras ("S/N") |
| `digito_conta_x` | dado | dado_invalido | preparar | dígito da conta não numérico ("X") |
| `documento_ausente` | dado | dado_invalido | preparar | falta RG e CPF do responsável, contrato social ou declaração do Simples exigida |
| `documento_alterado` | dado | dado_invalido | ambas | tamanho ou SHA-256 do arquivo diferente do banco |
| `documento_invalido` | dado | dado_invalido | ambas | o site recusou CNPJ ou CPF ("Invalid document ID") |
| `banco_nao_listado` | dado | dado_invalido | preparar | banco do pedido fora da lista da Suhai |
| `assessoria_nao_listada` | técnico | outro | preparar | `assessoria_nome` da config não está na lista |
| `formulario_mudou` | técnico | seletor | ambas | schema diferente do esperado (campo, tipo, obrigatório) |
| `campo_nao_apareceu` | técnico | timeout | ambas | condicional não apareceu no prazo (transitório) |
| `dados_mudaram` | técnico | outro | preparar | snapshot mudou durante o preparo |
| `upload_falhou` | técnico | site_fora | finalizar | arquivo não apareceu na lista do campo |
| `valor_divergente` | técnico | outro | finalizar | `filledFields` diferente da prévia |
| `captcha_desafio` | técnico | outro | finalizar | hCaptcha abriu desafio; nada enviado; envio manual |
| `captcha_sem_resposta` | técnico | timeout | finalizar | nem mutation nem desafio em 30 s; nada enviado |
| `envio_sem_confirmacao` | técnico | site_fora | finalizar | mutation saiu sem resposta conclusiva (`envio_indeterminado`) |
| `envio_recusado` | dado | dado_invalido | finalizar | resposta com `errors` (`envio_indeterminado`) |

`site_fora`, `suhai.timeout`, `suhai.seletor` e os códigos de recusa da `robo_motivo_finalizar`
(`hash_divergente`, `previa_expirada`, `envio_real_desligado`, `canario_falhou`,
`sem_aceite_seguradora`, `transicao_invalida`, `lease_vencida`) ganham textos `suhai.*`. O
teste do catálogo garante que todo motivo gravado pelo worker tem entrada com
`explicacao_pt`.

## Modelo de dados
Sem coluna nova em `robo_execucoes`.

- `seguradora_tem_robo(text)`: `('excelsior', 'mapfre', 'suhai')`.
- `CHECK` de `robo_batimentos.robo` e `robo_avisos.robo`: ganham `'suhai'`.
- `robo_snapshot` e `robo_dados_sha256`: incluem `pedido_socios` do pedido, se a 026 não incluir.
- Transição manual para `enviado` (`0046`/`0052`): regra 10.8.
- Config `suhai`: `valores_fixos` com `como_conheceu`, `assessoria_nome` e `assessoria_email`
  (regra 4). `requisitos.documentos`: `socio_rg`, `socio_cpf`, `contrato_social` (máximo 2),
  `declaracao_simples` e `declaracao_isencoes` (opcionais na config; a regra 8 decide).

Migração: a próxima livre depois da 026. Reversível: a descida devolve as funções da `0052` byte
a byte e tira `'suhai'` dos `CHECK` (recusa se houver linha com `'suhai'` sem
`CRM_PERMITIR_DOWNGRADE_COM_DADOS=1`).

## Contrato da API
Sem rota nova: as da Excelsior servem a qualquer seguradora com robô.

| Método | Rota | Permissão | Observação |
|---|---|---|---|
| POST | `/cadastros/pares/{id}/robo` | gestor, administrativo | preparar |
| GET | `/cadastros/pares/{id}/previa` | gestor, administrativo | prévia; máscara por papel |
| GET | `/robos/execucoes/{id}/prints/{n}` | gestor | 5 prints (regra 9) |
| POST | `/cadastros/pares/{id}/robo/confirmar` | gestor | aprova e cria o finalizar |
| GET | `/cadastros/pares/{id}/finalizacao` | gestor, administrativo | estado do envio |
| POST | `/cadastros/pares/{id}/reconciliar` | gestor, administrativo | reconciliação humana |
| PUT | `/cadastros/config/suhai` e `/cadastros/config/suhai/robo` | gestor | valores fixos; liga e desliga o envio real |

## Telas
- Card do par Suhai: o componente do robô já generalizado na 025, com o botão "Preparar
  cadastro", a prévia por seção na ordem da página, a tabela dos anexos (campo, nome, tamanho,
  SHA-256 curto), os 5 prints (só gestor) e "Aprovar e enviar" (gestor).
- Em `captcha_desafio`, `captcha_sem_resposta` ou revisão manual: o texto do catálogo e a ação
  de envio manual (regra 10.8), com a prévia aberta para copiar.
- Configuração da Suhai: os três valores fixos (regra 4).

## Casos de borda
- Pedido importado do legado, sem sócios → `faltam_dados_socios`, sem abrir o site.
- Corretora de Campinas/SP com inscrição municipal → CCM = Não.
- CEP `01310100` e o Pipefy guarda como número → a prévia mostra o aviso "o formulário da
  Suhai remove o zero à esquerda do CEP"; o gestor aprova e o envio segue.
- Agência `0123` idem, com o aviso da agência.
- Sócio responsável só com `socio_rg` (CNH) → o mesmo arquivo vai em RG e em CPF.
- Corretora optante de Campinas/SP sem `declaracao_simples` → segue sem o anexo; com ela,
  anexa.
- Bandeira do telefone continua +1 → a leitura de volta mostra a bandeira errada; a prévia não
  fica pronta (`formulario_mudou`) em vez de enviar número americano.
- Desafio do hCaptcha → `abortada/captcha_desafio`, par em `pronto_para_envio`, envio manual
  liberado; anexos já no S3 do Pipefy ficam órfãos (regra 8).
- Worker cai depois do clique e antes da mutation → sem intenção: o recuperador marca
  `abortada/lease_vencida`; nada saiu.
- Worker cai depois da intenção → `envio_indeterminado`; reconciliação humana; nunca reenvia.
- Segunda aprovação com intenção pendente → 409 (índice `robo_execucoes_sem_reconciliar`).
- CPF do master já cadastrado na Suhai (dica do form: "não pode ser dado já cadastrado") → o
  formulário não confere; a Suhai recusa depois e a equipe trata pelo Recusado manual.
- Gestor troca o e-mail da assessoria depois da prévia → versão nova da config, prévia
  invalidada, aprovação recusada (`hash_divergente`).

## Permissões
- Disparar e ver a prévia: gestor e administrativo. Aprovar e ver os prints: só gestor. Comercial
  recebe 403; outro inquilino recebe 404.
- `robo_execucoes` continua com RLS `FORCE` e acesso só do operador; o app lê pelas funções.
- `valores_fixos` só para o gestor, com a RLS de `seguradora_config`.
- Testes de isolamento: inquilino B não dispara, não lê prévia, prints, finalização nem a config
  `suhai` do inquilino A.

## Dados pessoais envolvidos
- **Campos:** dados da corretora; nome, CPF, e-mail e celular do sócio responsável (usuário
  master); bancários; RG, CPF e contrato social; e-mail da assessoria (config).
- **Finalidade:** cadastro da corretora na Suhai. **Base legal:** o aceite com a Ciência da
  Suhai, conferido no preparo e de novo na intenção.
- **Saída para terceiro:** só no finalizar, depois da aprovação do gestor (regra 8). O Pipefy
  guarda os anexos no S3 da AWS (região `us-east-1`), escolha do operador da Suhai.
- **Máscara por papel:** `SENSIVEIS` (`previa.py`) ganha `celular`, `master_cpf`,
  `master_email` e `master_celular`; `email`, `agencia`, `conta` e `digito` já estão lá. O
  administrativo vê a prévia mascarada e não vê prints.
- **Log:** só ids, situação, motivo, passo e ms. Nunca valores de campo, corpo de requisição ou
  resposta do Pipefy, nomes de arquivo, CPF, e-mail ou telefone. Erros do Pipefy passam por
  `diagnostico._mascarar` antes do banco e do Telegram. A divergência da barreira leva só
  `fieldId`.
- **Retenção:** prints e `robo-anexos` 24 h (ou apagados logo depois de `enviado`); prévia 12
  meses depois do estado final (`robo_expurgar_execucoes`).
- **Testes:** só dados fictícios (CNPJ e CPF gerados com DV válido, `@example.invalid`, PDFs
  sintéticos, assessoria "ASSESSORIA EXEMPLO LTDA"). Nem o e-mail real da assessoria nem a lista
  real de 189 assessorias entram no repositório.

## Fonte de dados
- Banco do CRM (pedido, sócios da 026, bancários, documentos ok, config, aceite) e storage
  privado dos documentos.
- Saída: o formulário público da Suhai no Pipefy (`SUHAI_URL`). Em teste, só a página falsa.

## Estratégia de teste
- **Página falsa** `backend/tests/fixtures/suhai_falsa/index.html`, servida em 127.0.0.1 como a
  `excelsior_falsa`, com os mesmos `id` `publicForm-*`, `data-testid` e comportamentos:
  - condicionais com atraso (Assessoria, CCM, Retém INSS, outra corretora);
  - `type=number`, documento com máscara e DV, select pesquisável, radio escondido, telefone com
    bandeira +1 padrão e `#iti-N__item-br`, data em 3 segmentos MM/DD/AAAA;
  - schema fictício servido em `/public_api` (`getPublicFormPublicAPI`, `getConditionalFields`
    com `currentFieldValues`) com bancos e assessorias fictícios;
  - upload falso em `/upload_attachments/new` + `PUT` local, com o nome do arquivo na lista;
  - `submitPublicForm` local que guarda `filledFields` em memória e responde `repoItem.id`;
  - modos por query string: `captcha=passa|desafio|mudo`, `zeros=perde|guarda`,
    `schema=mudou`, `upload=falha`, `resposta=erro|timeout`,
    `condicional=lenta|sem_numericos`.
- **`backend/tests/test_robo_suhai.py`** (banco por worker, pytest-xdist):
  - preparo feliz: prévia na ordem da página, 5 prints, anexos listados; **nenhum** upload e
    nenhuma mutation no servidor falso;
  - valores fixos e `config_incompleta`; nome fantasia vazio usa razão social;
  - CCM: São Paulo/SP com inscrição → Sim e código só dígitos; Campinas/SP → Não; SP sem
    inscrição → Não;
  - motivos da regra 6 e 7 sem abrir o navegador (o teste confere que a página falsa não
    recebeu requisição);
  - `zeros=perde`: aviso na prévia (camada 1) e envio liberado no finalizar (camada 2, zeros
    ignorados); `zeros=perde` com `condicional=sem_numericos` (a camada 1 não vê os números):
    envio liberado e `zeros_perdidos = true` no diagnóstico;
  - anexos: só `socio_rg` → o mesmo arquivo nos dois campos; sem os dois → `documento_ausente`;
    optante do município de São Paulo sem declaração → `documento_ausente`; optante de outra
    cidade → segue, e anexa se existir;
  - data `15/03/2010` vira `03`, `15`, `2010`; telefone com bandeira Brasil;
  - `schema=mudou` → `formulario_mudou`; `condicional=lenta` → retentativa;
  - hash: editar sócio, documento, pedido ou config invalida a prévia;
  - finalizar feliz: uploads, 1 mutation, `protocolo_seguradora = repoItem.id`, par `enviado`;
  - `captcha=desafio` e `captcha=mudo` → `abortada`, nenhuma mutation recebida, nenhuma
    intenção gravada, envio manual liberado;
  - `resposta=timeout` → `envio_indeterminado`, sem reenvio;
  - barreira: `filledFields` adulterado → `valor_divergente`, mutation abortada;
  - queda do worker antes e depois da intenção (padrão do `test_queda_reconciliacao.py`);
  - fora de produção, URL não loopback é recusada;
  - RLS, papéis e máscara do administrativo;
  - o `caplog` de um envio completo não contém nenhum valor fictício de CPF, e-mail, telefone
    ou nome de arquivo;
  - catálogo: todo motivo gravado tem entrada `suhai.*`.
- **Migração:** subida e descida na `test_robo_migracoes.py`.
- **Canário:** contra a página falsa, verde e com `schema=mudou`.
- **Frontend:** vitest do card (seções, anexos, envio manual liberado em `captcha_desafio`).
- **Homologação real (fora do CI):** o formulário da Suhai não tem ambiente de teste; enviar
  dado fictício criaria um cartão falso no pipe da Suhai. Por isso:
  1. preparar com um pedido real aprovado, no site real, sem anexar nem enviar (o preparar
     nunca faz os dois);
  2. calibrar os zeros (regra 7) nesse preparo: a camada 1 traz os campos numéricos? o zero se
     perde?
  3. o primeiro envio real é supervisionado pelo gestor (017j, regra 7), com o envio real
     ligado só para esse par e desligado logo depois, para ver o formato do `filledFields` e
     da resposta.

## Deploy
- `deploy/local/crm-robo-suhai.service`, cópia do `crm-robo-excelsior.service` com
  `ExecStart=... -m app.robos.suhai --intervalo 30`. **Desabilitada por padrão:** o
  `instalar.sh` não instala nem habilita. README-local ganha a seção, com `SUHAI_URL` e
  `APP_ENV=production` no `crm-robo.env`.
- `envio_real_ativo` da config `suhai` começa `false`; só o gestor liga.

## Critérios de aceite
- **Dado** um par Suhai pronto, com aceite, dados da 026, config completa e documentos ok,
  **quando** o gestor prepara **então** a prévia mostra todos os campos na ordem da página, os
  anexos com tamanho e SHA-256 e 5 prints, e nada foi anexado nem enviado ao Pipefy.
- **Dado** um pedido antigo sem sócios **quando** prepara **então**
  `revisao_manual/faltam_dados_socios`, sem abrir o site.
- **Dado** número "S/N" ou dígito "X" **então** revisão manual com o motivo próprio.
- **Dado** um CEP ou agência com zero à esquerda que o site perde **então** a prévia mostra o
  aviso e o envio não é bloqueado.
- **Dado** a aprovação **quando** o worker envia **então** sai exatamente 1 mutation, com
  `filledFields` igual à prévia, e o par vai para `enviado` com o `repoItem.id`.
- **Dado** um desafio de hCaptcha **então** nenhuma mutation sai, a execução fica
  `abortada/captcha_desafio` e a equipe pode registrar o envio manual.
- **Dado** um timeout depois da intenção **então** `envio_indeterminado`, sem reenvio.
- **Dado** `APP_ENV` diferente de production **então** só a página falsa local é aberta.

## Fora do escopo
- Resolver captcha (por qualquer meio).
- Acompanhar o cartão no Pipefy depois do envio (`concluido`/`recusado` continuam manuais).
- Anexo do CCM (o CRM não tem o documento).
- Disparo automático sem o clique de preparar.

## Decisões do orquestrador (12/12/2026)
Respostas às 5 perguntas da primeira versão, já aplicadas nas regras acima.

1. **Zero à esquerda:** não bloqueia. Se a camada 1 mostrar que o Pipefy perde o zero, o robô
   segue e põe o aviso na prévia; a calibração confirma o comportamento antes do 1º envio
   (regra 7).
2. **Envio manual depois de revisão manual:** liberado de forma genérica, Excelsior e MAPFRE
   inclusive (regra 10.8).
3. **CPF do sócio:** sem `socio_cpf` e com `socio_rg`, o arquivo do RG vai também no campo CPF;
   sem nenhum dos dois, `documento_ausente` (regra 8).
4. **Sócio dos anexos e do usuário master:** sempre o `responsavel` (regras 5 e 8).
5. **Declaração do Simples:** obrigatória só para o município de São Paulo, como diz o
   formulário; nos demais, anexa se existir (regra 8).

## Decisões de implementação (13/12/2026, #286)
A spec foi escrita antes da 026. Onde nome ou tipo diverge, vale a 026; as divergências e as
escolhas da implementação ficam aqui.

- **Migração `0054`** (a próxima depois da `0053` da 026; a 028/Bradesco migra depois):
  `seguradora_tem_robo` com `'suhai'`; `CHECK` de `robo_batimentos`/`robo_avisos`;
  `robo_snapshot` ganha `socios` (todas as colunas de `pedido_socios` menos `tenant_id` e
  `pedido_id`, na ordem) e `socio_id` em cada documento; o hash passa a mudar com edição de sócio.
  A regra 10.8 ficou genérica: o envio manual para `enviado` vale quando a execução mais recente do
  par é `preparar` em `revisao_manual` ou `finalizar` `abortada` por `captcha_desafio`/
  `captcha_sem_resposta`, sem intenção de clique pendente. A descida devolve `0052`/`0032`.
- **Snapshot com todos os sócios, fora da auditoria D4:** o `robo_snapshot` leva todos os sócios
  com todos os campos (não só o responsável), porque o robô Bradesco (028) precisa deles. A
  auditoria D4 da 026 (`cadastro_ler_socios`) vale para a leitura por uma **pessoa** na tela. O
  snapshot é leitura do **servidor**: só o operador (`crm_owner`, processo do robô) chama, sempre
  ligado a uma linha de `robo_execucoes` que já registra quem disparou, quem aprovou e quando; o
  conteúdo não vai para a tela (a prévia mostra só o que o site recebe, com máscara por papel).
  Auditar cada leitura do robô repetiria a execução sem dizer nada novo.
- **Hash:** como o snapshot mudou, as prévias prontas de Excelsior e MAPFRE no momento do deploy
  viram `hash_divergente` e precisam ser preparadas de novo (nota na PR).
- **Campos da 026 usados:** `data_fundacao` (date), `nome_fantasia` (vazio = razão social),
  `retem_inss`/`retem_inss_seguradora`/`retem_inss_cnpj`, `outra_corretora`/
  `outras_corretoras_cnpj` (lista; até 3), `simples`, `inscricao_municipal`. O sócio é sempre o
  `responsavel` do snapshot; RG e CPF são `socio_rg`/`socio_cpf` com `socio_id` do responsável
  (o RG pode ter 2 arquivos: vão os 2, `rg_socio_1`, `rg_socio_2`). `declaracao_isencoes`
  (026) é opcional: anexa se houver.
- **Faltas de dado** (`faltam_dados_socios`) cobrem também data de fundação, retenção de INSS,
  outra corretora e o básico do pedido (pedido antigo, de antes da 026). O diagnóstico lista só
  os nomes dos campos que faltam, nunca valores.
- **Celular:** WhatsApp com 11 dígitos, senão telefone com 11 (um `55` na frente sai); nenhum =
  `celular_ausente`. O celular do master (sócio) é opcional, como no site.
- **CCM:** "Sim" só com uf `SP`, cidade "São Paulo" (sem acento e caixa) e inscrição municipal
  com dígitos; o código vai só com os dígitos.
- **Prévia:** `CampoPrevia.etapa` passou a `int | str` (a Suhai usa a seção da página:
  `assessoria`, `empresa`, `endereco`, `ccm`, `contato`, `banco`, `master`, `tributos`,
  `fundacao`, mais `anexo`; `aviso` fica reservado) e ganhou `nome` (nome canônico do anexo). A
  máscara do
  administrativo também cobre `celular`, `master_cpf`, `master_email`, `master_celular` e
  `assessoria_email`.
- **Condicionais no preparo só com os gatilhos (decisão do orquestrador, revisão da #286):** a
  rota reescreve o corpo do `getConditionalFields` (`route.continue_(post_data=...)`) e deixa só
  `como_nos_conheceu`, `copy_of_possui_cadastro_ccm`, `retem_inss_com_outra_seguradora` e
  `possui_outra_corretora_cadastrada_na_suhai`. CPF, e-mails, celulares e bancários não saem no
  preparo. Corpo que não dá para reescrever = abortado (o campo condicional não aparece e o preparo
  para). No finalizar o corpo segue inteiro: os mesmos dados saem no envio logo depois.
- **Zero à esquerda: só a camada 2.** A camada 1 dependia dos números no corpo das condicionais,
  que o preparo não manda mais. Fica a barreira do envio: números aceitam a perda do zero, o
  envio segue (decisão 1) e o diagnóstico ganha `zeros_perdidos: true`. Sem aviso na prévia; a
  calibração e o primeiro envio supervisionado dizem se o Pipefy perde o zero.
- **Barreira:** toda escrita (POST, PUT, PATCH), em qualquer host e caminho, é classificada pelo
  corpo. Mutation que não seja a `submitPublicForm` no `public_api` do próprio site é abortada e
  encerra o envio (`requisicao_inesperada`, nada sai). Depois do clique, só saem a
  `submitPublicForm` (pela barreira) e o hCaptcha (`hcaptcha.com`). A rota da `submitPublicForm`
  compara `filledFields` com a prévia aprovada (texto exato; números aceitam só a perda do zero à
  esquerda; CNPJ/CPF e telefone por dígitos, com `55` opcional; data como (ano, mês, dia), ISO ou
  MM/DD/AAAA; anexos pela quantidade por campo, e campo de anexo sem arquivo aceita vazio; outro
  campo fora da prévia precisa estar vazio). Diverge = `valor_divergente`; erro que não é de banco
  na conferência = `barreira_falhou`; nos dois casos abortada e nada sai. Confere = grava a
  intenção (COMMIT próprio) e só então deixa a mutation sair (`route.fetch` + `fulfill`); uma só.
- **Captcha fecha o envio:** no desafio ou sem resposta, o envio é marcado como fechado antes do
  print, do close e do raise; um submit atrasado da página é abortado na rota.
- **Navegador:** contexto sem sessão e com `service_workers="block"` (requisição de service
  worker escaparia da rota). Bloqueados também mixpanel, Faro (`grafana.net`, host `faro*`) e
  `/analytics/track_event` (mesmo no host do site).
- **Artefatos de falha:** o trace do preparo é gravado sem snapshots nem screenshots, mas ainda
  leva a rede (com dados do par): vai como `trace-suhai.zip` e o worker apaga com mais de 24 h
  (`limpar_traces`). A tela da falha segue a retenção de 30 dias de `robo-falhas`.
- **Documento (CNPJ/CPF):** depois do blur, espera a validação (`aria-invalid` decidido, classe
  de erro ou "Invalid document ID") com teto de 5 s; inválido = `documento_invalido`; nada
  decidido no teto = `formulario_mudou` (a calibração confirma o `aria-invalid` do Pipefy).
- **Anexos órfãos:** upload feito e envio abortado antes da mutation marca `anexos_orfaos: true`
  no diagnóstico (os arquivos ficam no S3 do Pipefy sem cartão; não há como apagar).
- **Config:** `PUT /cadastros/config/suhai` recusa `assessoria_email` não vazio sem cara de e-mail
  (422 `valores_fixos`); vazio é aceito e o preparo para com `config_incompleta`. O modelo de
  "Habilitar seguradora" traz os 3 valores fixos vazios (só `como_conheceu = "Assessoria"`) e os
  mesmos requisitos de todas as seguradoras (decisão de 12/12/2026).
- **Tela:** os botões seguem os da Excelsior ("Disparar (preparar)", "Confirmar envio"); o
  interruptor de envio real aparece para Excelsior e Suhai.
- **Worker:** `python -m app.robos.suhai --intervalo 30` (`SUHAI_URL`), unit
  `deploy/local/crm-robo-suhai.service` desabilitada; o canário roda dentro do worker 1x por dia
  útil (sem timer próprio).
