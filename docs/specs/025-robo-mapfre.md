# Spec 025 — Robô MAPFRE: cadastro por e-mail no padrão Excelsior

- **Status:** aprovada (PORTÃO 1, Enzo, 12/12/2026; D4 é interpretação a confirmar, ver
  "Decisões do Enzo")
- **Issue:** a abrir (parte do rascunho da PR #227, `bots/mapfre`)
- **Tamanho (/maestro):** crítica (integração externa com envio irreversível, dados pessoais e
  bancários, migração, autorização de caixa de e-mail)
- **Autor / data:** executor (Claude) — 2026-12-12
- **Substitui:** a antiga `023-bot-mapfre.md` da PR #227 (o número 023 já é da
  `023-ritmo-meta-bradesco`)
- **Depende de:** 017i/017j (fila, prévia com hash, aprovação, intenção, `envio_indeterminado`,
  canário), 019 (saúde dos robôs), 022 (diagnóstico e avisos), 024 (prints da prévia),
  migrações `0029`, `0030`, `0050` e `0051`

## Objetivo
Hoje a Hevelyn monta à mão o cadastro na MAPFRE: um e-mail com 7 campos e 4 anexos, enviado da
caixa dela. O robô MAPFRE faz esse trabalho com as mesmas garantias da Excelsior: preparar,
prévia com prints, aprovação do gestor amarrada ao hash e envio idempotente com reconciliação.
O gestor só aprova o que viu, e nada sai duas vezes.

## O que muda em relação ao protótipo da PR #227
O protótipo (`bots/mapfre`) validou o conteúdo do e-mail, a leitura estrita dos PDFs, o hash
dos documentos e a reconciliação depois de um timeout. Ele tem estado próprio em SQLite, um
webhook e um menu do Windows. Esta spec leva a lógica para o worker do backend, no padrão da
Excelsior:

| Peça do protótipo | Destino |
|---|---|
| `montar_email`, `validar_pdf`, `ANEXOS` (`bot_mapfre.py`) | `backend/app/robos/mapfre.py` |
| `preparar_pedido` e `LeituraCRM` (`contrato_crm.py`) | etapa `preparar` do worker, lendo `robo_snapshot` no banco |
| caixa SQLite, webhook, outbox, `.bat` | saem: a fila é `robo_execucoes` (lease) e o transporte simulado é a classe `TransporteFalso` |
| testes (`test_*.py`) | portados para `backend/tests/test_robo_mapfre.py` com dados fictícios |

O PR de implementação apaga `bots/mapfre` e `.github/workflows/mapfre.yml` depois de portar os
testes. O protótipo fica no histórico do git.

## Regras de negócio
1. **Fila, lease e trava (igual à 017i, regra 1):**
   - uma execução ativa por par em `robo_execucoes`, reivindicada com `FOR UPDATE SKIP LOCKED`;
   - `trava_dono` e `trava_ate` (300 s);
   - `preparar`: até 3 tentativas;
   - `enviar` (`etapa = 'finalizar'`): 1 tentativa, nunca refeita sozinha.
   - Cada worker reivindica só execuções da própria seguradora (`JOIN pedido_seguradoras`). Hoje
     o `_REIVINDICAR` da Excelsior não filtra por seguradora. Ele ganha o filtro no mesmo PR,
     senão o worker da Excelsior pegaria pares MAPFRE.
   - Worker próprio: `python -m app.robos.mapfre --intervalo 30`, serviço
     `crm-robo-mapfre.service`.
2. **Disparar (preparar):**
   - rota e função de hoje (`POST /cadastros/pares/{id}/robo`, `cadastro_disparar_robo`), para
     gestor e administrativo;
   - par `mapfre` em `pronto_para_envio`, com aceite cuja Ciência inclui a MAPFRE;
   - pedido sem `duplicado_de` pendente;
   - recusas iguais às de hoje (`robo_indisponivel`, `status_invalido`, `sem_aceite`,
     `ja_na_fila`);
   - a lista fixa `('excelsior')` da `0029` e da `0046` vira a função
     `seguradora_tem_robo(text)`, `IMMUTABLE`, com `('excelsior', 'mapfre')`. Ela resolve o
     `shortcut:` da `0046`.
3. **Preparar: monta o e-mail e os anexos sem enviar nada:**
   - lê o snapshot (`robo_snapshot`) e confere os bloqueios: aceite, status, duplicidade e a
     configuração, incluindo os 4 campos de acesso (regra 5);
   - **corpo:** saudação e destinatário vêm de `seguradora_config.valores_fixos`. Os 7 campos
     seguem a ordem do protótipo: razão social, CNPJ e SUSEP da corretora (do pedido); nome,
     CPF, e-mail e telefone de acesso ao MAPFRE Negócios (da config, regra 5), sob o título
     "Dados do sócio para cadastro no Mapfre Negócios" (o título também vem da config). Um
     valor vazio ou com quebra de linha recusa o preparo, como no `montar_email`;
   - **anexos (4, nomes canônicos):**

     | Anexo | Origem |
     |---|---|
     | `formulario_mapfre.<ext>` | ficha gerada a partir dos dados (regra 6; formato na D1) |
     | `contrato_social.pdf` | `pedido_documentos` `contrato_social` ok. Com 2 arquivos, o robô junta os dois num PDF só (pypdf), em ordem de envio, e o e-mail continua com 4 anexos |
     | `cartao_cnpj.pdf` | `cartao_cnpj` ok |
     | `cartao_susep.pdf` | `comprovante_susep` ok |

   - o robô lê cada documento do storage e confere tamanho e SHA-256 contra
     `pedido_documentos`. Uma diferença dá `documento_alterado`;
   - um JPG ou PNG vira PDF pelo Chromium do Playwright (`page.pdf`, rede bloqueada), uma
     imagem por página; reportlab e Pillow são só de dev;
   - todo PDF passa pela leitura estrita do protótipo (`validar_pdf`). Uma falha dá
     `documento_ilegivel`;
   - a soma dos anexos precisa ficar até `valores_fixos.anexos_max_mb`, com teto rígido de
     3 MB por requisição à Graph (padrão 3 MB; um valor maior na config é limitado a 3). Acima
     disso, `anexos_grandes` e o envio fica manual. A sessão de upload da Graph, para anexos
     maiores, fica para a fase do envio real;
   - os bytes gerados (ficha, PDF juntado ou convertido) ficam em
     `$CRM_RAIZ/robo-anexos/<execução>/<nome>`. O envio usa **exatamente** esses bytes:
     nenhum arquivo é gerado de novo depois da aprovação. Assim, as datas internas do
     XLSX ou do PDF não mudam o hash;
   - no fim, o robô relê `robo_dados_sha256`. Se o valor mudou durante o preparo, o resultado é
     `revisao_manual/dados_mudaram`. A regra vem do protótipo, que relia o snapshot depois dos
     downloads.
4. **Prévia (estrutura da 017i, regra 6, com o conteúdo do e-mail):**
   - `previa` é uma lista de `{etapa, campo, valor}`. Os itens de `anexo` levam também `mime`
     e `tamanho`:

     | `etapa` | `campo` | `valor` |
     |---|---|---|
     | `email` | `de`, `para`, `cc`, `assunto` | cabeçalhos como serão enviados |
     | `email` | `corpo` | texto completo renderizado |
     | `corpo` | `razao_social`, `cnpj`, `susep`, `acesso_nome`, `acesso_cpf`, `acesso_email`, `acesso_telefone` | os 7 campos |
     | `ficha` | nome da coluna | as 21 colunas (regra 6) |
     | `anexo` | nome do arquivo | SHA-256 hex; mais `mime` e `tamanho` em bytes |

   - `dados_sha256` = `robo_dados_sha256(tenant, par)`, sem mudança na função. O snapshot já
     inclui a linha inteira de `pedidos_cadastro`, os bancários, dos documentos ok com o SHA-256, de `valores_fixos` e da versão da
     config (destinatário, saudação, assunto, os 4 campos de acesso e os fixos da ficha) e o
     último aceite.
   - `previa_sha256` = sha256(`dados_sha256` ‖ JSON canônico da prévia), calculado por
     `previa.previa_sha256` como na Excelsior. Ele cobre os cabeçalhos, o corpo e o SHA-256 de
     cada anexo.
   - O `Message-ID` e a fronteira MIME não entram no hash: o hash amarra o conteúdo, não os
     bytes do `.eml`.
   - Validade de 24 h e imutabilidade iguais às da 017i (trigger `robo_previa_imutavel`).
   - **Prints (spec 024):**
     - `prints = ['email', 'ficha']`;
     - `email.png` é o e-mail renderizado em HTML local (cabeçalhos, corpo e a tabela dos anexos
       com nome, tamanho e SHA-256 curto);
     - `ficha.png` é a ficha preenchida;
     - os dois são fotografados pelo Chromium headless que o worker já tem, com toda requisição
       de rede abortada;
     - eles ficam em `$CRM_RAIZ/robo-prints/<execução>/<n>.png` e são lidos por
       `cadastro_ler_prints`, só pelo gestor, por 24 h;
   - Tempos por passo em `robo_execucoes.tempos` (formato da `0051`). Passos do preparo:
     `snapshot`, `documentos`, `converter`, `ficha`, `email`, `prints`. Passos do envio:
     `recheque`, `rascunho`, `intencao`, `enviar`, `confirmar`.
5. **Os 4 campos "do sócio" vêm da config, não do pedido (D4, interpretação a confirmar):**
   - em todos os pedidos, o remetente e a pessoa de contato e acesso ao MAPFRE Negócios são a
     Hevelyn;
   - nome, CPF, e-mail e telefone ficam em `seguradora_config.valores_fixos` da `mapfre`:
     `acesso_nome`, `acesso_cpf` (11 dígitos, com DV), `acesso_email` e `acesso_telefone`;
   - eles ficam **no banco**, nunca no repositório, em fixture ou em prompt; testes usam
     valores fictícios;
   - o gestor preenche uma vez na tela de configuração. A mudança gera uma versão nova da
     config (`seguradora_config_versoes`), o que invalida as prévias abertas sem código novo;
   - sem algum dos 4 campos, ou com o CPF inválido, o preparo para antes de tudo com
     `config_incompleta`;
   - nada muda no portal nem em `pedidos_cadastro`. O contato do pedido continua sendo o da
     corretora e só aparece na ficha;
   - o robô nunca extrai CPF de documento ou de chave PIX, como no protótipo;
   - se o Enzo não confirmar a interpretação e os dados tiverem de ser do sócio de cada
     corretora, a alternativa é a da versão anterior desta spec: 4 colunas em
     `pedidos_cadastro`, pedidas no portal quando a MAPFRE é escolhida.
6. **Ficha MAPFRE (aba `Formulário`, 21 colunas):**
   - gerada com openpyxl (XLSX) a partir do modelo vazio (`MAPFRE_FICHA_MODELO`), conforme a D1;
   - layout com os 21 cabeçalhos do modelo vazio, nunca com o arquivo da MAPFRE copiado para o
     repositório público;
   - um teste fixa os 21 cabeçalhos e a ordem;
   - um valor sem dado no CRM vem de `valores_fixos`, nunca inventado. Sem o valor, o robô para
     antes de gerar a ficha (`ficha_campo_ausente`), como os campos novos da Excelsior.
   - Mapeamento **provisório**. Os grupos vêm da PR #227 (cadastro da corretora, endereço,
     contato, agência, banco, assessoria e solicitação). Os rótulos exatos e a ordem saem do
     modelo vazio (D1):

     | # | Grupo | Coluna (rótulo provisório) | Fonte no CRM |
     |---|---|---|---|
     | 1 | corretora | Razão social | `pedidos_cadastro.razao_social` |
     | 2 | corretora | CNPJ | `cnpj` (formatado `00.000.000/0000-00`) |
     | 3 | corretora | Código SUSEP | `susep` |
     | 4 | corretora | Inscrição municipal | `inscricao_municipal` |
     | 5 | corretora | Optante pelo Simples | `simples` (Sim/Não) |
     | 6 | endereço | CEP | `cep` |
     | 7 | endereço | Logradouro | `logradouro` |
     | 8 | endereço | Número | `numero` |
     | 9 | endereço | Complemento | `complemento` (pode ficar vazio) |
     | 10 | endereço | Bairro | `bairro` |
     | 11 | endereço | Cidade | `cidade` |
     | 12 | endereço | UF | `uf` |
     | 13 | contato | Nome do contato | `contato_nome` |
     | 14 | contato | E-mail | `email` |
     | 15 | contato | Telefone | `telefone`, senão `whatsapp` |
     | 16 | banco | Banco | `pedido_dados_bancarios.banco_codigo` (código e nome) |
     | 17 | agência | Agência | `agencia` |
     | 18 | banco | Conta com dígito | `conta` + `digito` |
     | 19 | assessoria | Assessoria | `valores_fixos.assessoria_nome` |
     | 20 | assessoria | CNPJ da assessoria | `valores_fixos.assessoria_documento` |
     | 21 | solicitação | Data da solicitação | data do preparo (America/Sao_Paulo) |

   - O contato da ficha (13–15) é o do pedido. Os 4 campos de acesso (regra 5) vão só no corpo
     do e-mail, como pede a PR #227.
7. **Aprovação do gestor amarra o hash (017j, regra 1, sem mudança):**
   - rota de hoje: `POST /cadastros/pares/{id}/robo/confirmar` com `{execucao_previa_id,
     previa_hash}`, só para o gestor;
   - `robo_confirmar_envio` e `robo_motivo_finalizar` já são genéricos por seguradora. Eles
     conferem status, `envio_real_ativo`, canário, Ciência, prazo de 24 h e hash, e servem como
     estão;
   - a aprovação cria a execução `finalizar` (`aprovada_por`, `aprovada_em`, `aprovada_hash`);
   - na tela o botão se chama "Aprovar e enviar e-mail".
8. **Enviar (só depois da aprovação, idempotente):**
   1. **Recheque antes de tocar no provedor:** o worker reconstrói a prévia com o banco atual e
      com os bytes guardados (regra 3), recalcula o hash e chama `robo_motivo_finalizar`.
      Qualquer recusa aborta (`abortada`, com o motivo do catálogo), e o par continua em
      `pronto_para_envio`.
   2. **Rascunho (sem efeito externo):**
      - o worker cria um rascunho na caixa da Hevelyn com
        `Message-ID: <mapfre.<execução>@crm.tschmid.com.br>` e o cabeçalho `X-CRM-Execucao:
        <execução>`;
      - o id do rascunho fica em `robo_execucoes.provedor_rascunho_id`;
      - se o worker cair aqui, sobra só um rascunho, que o recuperador apaga;
      - um rascunho separa o upload dos anexos (lento) do envio (rápido e irreversível) e diminui
        a janela de dúvida;
      - o rascunho também devolve o id antes do envio: o `sendMail` direto da Graph responde
        202 sem id, e o `internetMessageId` só pode ser fixado em rascunho (D3).
   3. **Intenção:** `robo_registrar_intencao_clique(execução, dono, hash)` em `COMMIT` próprio.
      Ela recusa se a lease, o hash, o prazo, o envio real, o canário ou o status mudaram. Se a
      função recusar, o e-mail não sai e o rascunho é apagado. A coluna
      `intencao_clique_em` mantém o nome e passa a significar "intenção de envio".
   4. **Envio:** o worker manda o rascunho pela Graph
      (`POST /users/{id}/messages/{id}/send`). Uma resposta de sucesso leva a
      `robo_concluir_finalizacao(execução, dono, protocolo)`, com `protocolo_seguradora` = o
      `Message-ID`, que tem até 100 caracteres e é estável (o id interno da Graph passa disso). O par vai para `enviado` com histórico `origem = 'robo'`.
   5. **Timeout ou queda depois da intenção:** `robo_marcar_indeterminado`, e o par vai para
      `envio_indeterminado`. O recuperador de lease faz o mesmo se o worker morrer.
   - **Idempotência:**
     - o `Message-ID` é fixo por execução;
     - o índice `robo_execucoes_sem_reconciliar` (`0030`) impede uma segunda execução enquanto a
       anterior tem intenção sem reconciliação;
     - antes de criar o rascunho, o worker procura o `Message-ID` em Enviados. Se achar,
       conclui como `enviado` sem mandar de novo.
   - Se a Graph reescrever o `Message-ID` no envio, um caso a conferir na homologação, o worker
     guarda o `internetMessageId` devolvido e busca por `X-CRM-Execucao`.
9. **Reconciliação (a MAPFRE permite conferir sozinho, ao contrário do site da Excelsior):**
   - **Automática:** para cada execução MAPFRE em `envio_indeterminado`, o worker procura o
     `Message-ID` em Enviados da caixa da Hevelyn em 1, 5 e 15 min:
     - encontrou: chama a função nova `robo_reconciliar_automatico(execução, protocolo)`, só
       do operador. Ela leva `envio_indeterminado` para `enviado` na execução e no par, com
       histórico `origem = 'robo'` e motivo `reconciliado_auto`;
     - não encontrou ou a busca não foi conclusiva: o par continua em
       `envio_indeterminado`, com aviso no Telegram (spec 022, regra 7).
   - **Humana:** `cadastro_reconciliar_envio` de hoje, com observação obrigatória. A tela mostra
     o resultado da última busca ("não encontrado em Enviados às HH:MM").
   - **Nunca reenviar sozinho** (017j, regra 3): a ausência em Enviados não libera um novo envio
     automático. Só a reconciliação humana para `pronto_para_envio` libera uma nova aprovação.
10. **Ativação, canário e envio manual:**
    - `envio_real_ativo` da config `mapfre` começa em `false`. Só o gestor liga, pela rota de
      hoje.
    - **Canário MAPFRE** (dias úteis, 1×, timer do canário de hoje):
      - `etapa1_ok`: obtém o token (certificado) e lista 1 mensagem de Enviados da caixa da
        Hevelyn (`Mail.ReadWrite`), sem enviar;
      - `fixtures_ok`: monta o e-mail e a ficha com dados fictícios e confere a renderização;
      - grava com `robo_registrar_canario(..., 'mapfre', ...)`. Uma falha cancela as execuções
        pendentes sem intenção, como hoje.
    - **Envio manual:** com `envio_real_ativo = false`, a equipe continua marcando o par como
      `enviado` à mão, com observação. Hoje a `0046` bloqueia o envio manual de toda seguradora
      com robô. A regra passa a ser "sem robô **ou** robô desligado", como já prevê a 017j,
      regra 4 (D5).
11. **Motivos, catálogo e `explicacao_pt`:**
    - `motivo` continua um código curto (`^[a-z_]{1,40}$`);
    - o catálogo (`backend/app/robos/catalogo.py`) ganha o robô `mapfre` no `Literal`. As
      entradas MAPFRE usam a chave `mapfre.<motivo>`, na convenção de `excelsior.seletor`. A
      leitura tenta `<robo>.<motivo>` e depois `<motivo>`, para que códigos comuns
      (`sem_aceite`, `status_invalido`) não mostrem texto da Excelsior;
    - o MAPFRE **não chama a IA**: não há página para sanear, e o erro vem de uma API com
      código. O worker grava em `robo_execucoes.diagnostico` o mesmo JSON da spec 022, montado
      pelo catálogo: `causa`, `explicacao_pt` (o `o_que_aconteceu`, até 300 caracteres) e
      `confianca` = 1, sem `seletor_sugerido`. A tela Saúde dos robôs mostra esse diagnóstico
      sem mudança;
    - motivos novos:

      | Código | Tipo | `causa` | Quando |
      |---|---|---|---|
      | `duplicado` | bloqueio | dado_invalido | pedido com `duplicado_de` sem revisão |
      | `documento_ausente` | dado | dado_invalido | falta cartão CNPJ, cartão SUSEP ou contrato social ok |
      | `documento_alterado` | dado | dado_invalido | tamanho ou SHA-256 do arquivo diferente do banco |
      | `documento_ilegivel` | dado | dado_invalido | PDF ou imagem que não abre na leitura estrita |
      | `anexos_grandes` | dado | dado_invalido | soma dos anexos acima do limite |
      | `ficha_campo_ausente` | dado | dado_invalido | coluna obrigatória da ficha sem dado nem valor fixo |
      | `config_incompleta` | técnico | outro | falta destinatário, saudação, assunto, limite ou campo de acesso; CPF de acesso com DV errado |
      | `dados_mudaram` | técnico | outro | snapshot mudou durante o preparo |
      | `transporte_auth` | técnico | login | token expirado, revogado ou sem o escopo |
      | `transporte_fora` | técnico | site_fora | timeout ou 5xx **antes** da intenção (`abortada`) |
      | `transporte_recusou` | dado | dado_invalido | 4xx definitivo (destinatário inválido, anexo bloqueado) |
      | `envio_sem_confirmacao` | técnico | site_fora | timeout ou queda **depois** da intenção (`envio_indeterminado`) |
      | `reconciliado_auto` | — | — | achado em Enviados (regra 9) |

    - Os códigos de recusa da `robo_motivo_finalizar` (`hash_divergente`, `previa_expirada`,
      `envio_real_desligado`, `canario_falhou`, `sem_aceite_seguradora`,
      `transicao_invalida`) e `lease_vencida` ganham textos `mapfre.*`.
12. **Isolamento de ambiente (017i, regra 8, adaptada ao e-mail):**
    - `MAPFRE_TRANSPORTE` = `falso` (padrão) ou `smtp` (Emenda 1; antes `graph`, D3);
    - fora de `APP_ENV=production`, um transporte real é recusado antes de qualquer chamada, e
      o destinatário precisa terminar em `.invalid`. O `TransporteFalso` também recusa outros
      domínios.

## Modelo de dados
| Tabela | Campo | Tipo | Nulo? | Observação (FK, índice, RLS) |
|---|---|---|---|---|
| `robo_execucoes` | `provedor_rascunho_id` | text | sim | até 300; só `etapa = 'finalizar'` |
| | `reconciliacao_busca` | jsonb | sim | `[{em, achado: true\|false\|null}]`, sem dados |

- Funções novas:
  - `seguradora_tem_robo(text)`: `IMMUTABLE`, usada por `cadastro_disparar_robo` e pela regra de
    envio manual;
  - `robo_reconciliar_automatico(uuid, text)`: `SECURITY DEFINER` e `search_path` fixo, sem
    `EXECUTE` para `PUBLIC`, `crm_app` ou `crm_publico`;
  - a busca da regra 9 é gravada pelo worker (operador) direto em
    `robo_execucoes.reconciliacao_busca`, sem função própria.
- `cadastro_disparar_robo` troca `<> 'excelsior'` por `NOT seguradora_tem_robo(...)`.
- A transição manual para `enviado` (`0046`) passa a valer para seguradora sem robô **ou** com
  `envio_real_ativo = false`.
- Os `CHECK` de `robo_batimentos.robo` (`0035`) e `robo_avisos.robo` (`0042`) ganham
  `'mapfre'`, e a leitura da Saúde dos robôs deixa de supor `'excelsior'` em toda execução: a
  seguradora vem do par.
- Config `mapfre`: `valores_fixos` ganha `destinatario`, `cc` (opcional), `saudacao`,
  `assunto`, `titulo_acesso`, `acesso_nome`, `acesso_cpf`, `acesso_email`,
  `acesso_telefone`, `anexos_max_mb`, `assessoria_nome` e `assessoria_documento`. O
  `PUT /cadastros/config/mapfre` confere o DV do CPF e o formato do e-mail e do telefone ao
  salvar. `requisitos.campos` não muda. Os documentos exigidos são `cartao_cnpj`,
  `comprovante_susep` e `contrato_social` (máximo 2).

Migração: a próxima livre (hoje `0052`). Ela é reversível. A descida devolve as funções da
`0029`, da `0030` e da `0046` byte a byte, como a `0051` faz. A descida também recusa apagar
colunas com dados sem `CRM_PERMITIR_DOWNGRADE_COM_DADOS=1`.

## Contrato da API
Sem rota nova: as rotas da Excelsior já recebem o par e servem a qualquer seguradora com robô.

| Método | Rota | Permissão | Observação |
|---|---|---|---|
| POST | `/cadastros/pares/{id}/robo` | gestor, administrativo | preparar (regra 2) |
| GET | `/cadastros/pares/{id}/previa` | gestor, administrativo | prévia; máscara por papel (seção Permissões) |
| GET | `/robos/execucoes/{id}/prints/{n}` | gestor | `email.png` e `ficha.png` |
| POST | `/cadastros/pares/{id}/robo/confirmar` | gestor | aprova e cria o envio |
| GET | `/cadastros/pares/{id}/finalizacao` | gestor, administrativo | estado do envio e última busca em Enviados |
| POST | `/cadastros/pares/{id}/reconciliar` | gestor, administrativo (como hoje) | reconciliação humana |
| PUT | `/cadastros/config/mapfre/robo` | gestor | liga e desliga o envio real |

- `ExecucaoRobo` e o OpenAPI ganham a lista de anexos (`nome`, `mime`, `tamanho`, `sha256`) e
  `reconciliacao_busca`.
- Escritas exigem `X-Requested-With: crm`, como hoje.

## Telas
- **Card do par MAPFRE, seção "Robô MAPFRE":** reaproveita `RoboExcelsior.tsx`, generalizado
  por seguradora:
  - o selo, o motivo em português (catálogo) e o botão "Preparar e-mail";
  - a prévia em três blocos: o e-mail (de, para, cc, assunto e corpo), as 21 colunas da ficha e
    a tabela dos anexos (nome, tamanho legível e SHA-256 curto com o completo no título);
  - os prints `email` e `ficha`, só para o gestor;
  - "Aprovar e enviar e-mail" (gestor), com a validade e os alertas de prévia expirada ou
    invalidada;
  - em `envio_indeterminado`, o resultado da busca em Enviados e a ação de reconciliar.
- **Aba Robô de Cadastros (`0041`):** lista os envios das duas seguradoras, com filtro por
  seguradora.
- **Portal:** seção "Sócio para o MAPFRE Negócios" (regra 5). **Edição do pedido:** os mesmos
  4 campos.

## Casos de borda
- Dois workers (Excelsior e MAPFRE) com fila comum → cada um só pega a própria seguradora
  (regra 1).
- Um campo de acesso ou o destinatário é editado na config depois da prévia → a versão da config
  muda, a prévia fica `invalidada` e a aprovação é recusada (`hash_divergente`).
- Um documento é trocado no storage sem mudar o banco → `documento_alterado` no preparo. No
  envio, os bytes guardados são conferidos contra a prévia.
- 2 contratos sociais → um PDF só, juntado. 3 ou mais é impossível (`max: 2` na config).
- Um documento em JPG → convertido para PDF, com o SHA-256 do PDF na prévia.
- O worker cai depois do rascunho e antes da intenção → `abortada`, rascunho apagado e nada
  enviado.
- O worker cai entre a intenção e a resposta → `envio_indeterminado`, depois a busca em
  Enviados. Achou: `enviado`. Não achou: fica com o humano.
- Token revogado → `transporte_auth` no envio (antes da intenção, `abortada`) e no canário.
  O canário falhando bloqueia as aprovações.
- O provedor responde 4xx definitivo no envio (depois da intenção) → `envio_indeterminado`
  com `transporte_recusou`. A busca em Enviados confirma que não saiu, e o humano decide.
- O envio real é desligado com um envio pendente → cancelado (`robo_alterar_ativacao` de hoje).
  Com a intenção já gravada, o envio termina em `enviado` ou `envio_indeterminado`.
- Execução repetida com o mesmo par já `enviado` → `transicao_invalida`. O status mudou e não há
  segundo envio.

## Permissões
- Disparar e ver a prévia: gestor e administrativo. Aprovar e ver os prints: só o gestor.
  O comercial recebe 403, e outro inquilino recebe 404.
- `robo_execucoes` continua com RLS `FORCE` e acesso só do operador. O app lê pelas funções,
  que conferem tenant e papel.
- `valores_fixos` (com os campos de acesso) só aparece para o gestor (`ConfigGestor`), como
  hoje, e segue a RLS de `seguradora_config`. Testes de isolamento:
  - inquilino B não dispara, não lê a prévia, os prints nem a finalização de um par MAPFRE do
    inquilino A (404);
  - inquilino B não lê a config `mapfre` do A;
  - o comercial recebe 403 nas rotas do robô.

## Dados pessoais envolvidos
- **Campos:** nome, CPF, e-mail e telefone da Hevelyn (acesso ao MAPFRE Negócios, na config);
  dados da corretora; contato; bancários (ficha); documentos (contrato social, cartões).
- **Finalidade:** cadastro da corretora; os dados da Hevelyn servem só como contato e acesso
  da Schmid no MAPFRE Negócios, com a concordância dela por escrito (D3 e D4).
- **Base legal:** o aceite com a Ciência da MAPFRE (regra 14 da 017), conferido no preparo e de
  novo na intenção.
- **Máscara por papel:** `SENSIVEIS` (`previa.py`) ganha `acesso_cpf`, `acesso_email`,
  `acesso_telefone` e `corpo`, porque o corpo contém o CPF. O administrativo vê a prévia
  mascarada e não vê os prints; o gestor vê tudo. A leitura é auditada (`ler_previa`).
- **Log:** só ids, situação, motivo, passo e ms. O log nunca leva:
  - o corpo, o `.eml` ou os anexos;
  - os endereços de e-mail (no máximo o domínio);
  - o CPF, o telefone ou o token.
- **Erros do provedor:** passam por `diagnostico._mascarar` antes de ir para o banco ou para o
  Telegram.
- **Retenção:**
  - prints e `robo-anexos`: 24 h, ou apagados logo depois de `enviado`;
  - prévia: 12 meses depois do estado final (`robo_expurgar_execucoes`);
  - a cópia do e-mail enviado fica só em Enviados da caixa da Hevelyn. O CRM guarda o
    `Message-ID` e os hashes.
- **Credenciais:** o certificado do app (D3) e os ids de tenant e app ficam em
  `~/.config/secrets/` (via `mise`), só no ambiente do worker, nunca no banco nem no
  repositório.
- **Testes:** só dados fictícios (CPF e CNPJ gerados com DV válido, `@example.invalid`, PDFs
  sintéticos). Dados reais da ficha da Hevelyn nunca entram no repositório nem em prompts.

## Fonte de dados
- Banco do CRM (pedido, bancários, documentos ok, config com os campos de acesso, aceite) e storage privado dos
  documentos.
- Ficha: o layout vem do modelo **vazio** (sem dados) que a Hevelyn fornece (D1). Os 21
  cabeçalhos são transcritos no código e no teste. O arquivo original não é commitado.
- Saída: a API de e-mail da caixa da Hevelyn (D3). Em teste, só o `TransporteFalso`.

## Estratégia de teste (provedor simulado)
- **`TransporteFalso`** implementa o `Protocol` `Transporte`: `autenticar`, `criar_rascunho`,
  `apagar_rascunho`, `enviar_rascunho`, `buscar_enviado(message_id) -> bool | None`. Ele guarda
  as mensagens em memória e tem modos de falha:
  - `ok`;
  - `timeout_antes` (no rascunho);
  - `timeout_depois_enviou` e `timeout_depois_nao_enviou`;
  - `auth_revogado`;
  - `recusa_4xx`;
  - `busca_inconclusiva`;
  - `reescreve_message_id`.
- **`backend/tests/test_robo_mapfre.py`**, com banco por worker (pytest-xdist, #251):
  - preparo feliz: prévia com 7 campos, 21 colunas, 4 anexos com tamanho e SHA-256 e 2 prints;
    nenhuma chamada a `enviar_rascunho`;
  - config sem campo de acesso ou com CPF de DV errado: `config_incompleta`, sem abrir nada;
  - os testes portados do protótipo: PDF truncado, mudança durante o preparo, identidade
    divergente, campo com quebra de linha e documento com SHA-256 divergente;
  - junção dos 2 contratos sociais, conversão de JPG e limite de tamanho;
  - hash: editar um campo de acesso, um documento ou o pedido invalida a prévia; aprovar com hash velho
    dá `hash_divergente`;
  - envio feliz: `enviado`, `protocolo_seguradora` = `Message-ID` e exatamente 1 mensagem no
    falso;
  - idempotência:
    - dois workers e uma reentrega dão 1 mensagem;
    - com a mensagem já em Enviados antes do rascunho, o robô conclui sem mandar de novo;
    - uma segunda aprovação com intenção pendente dá 409;
  - queda real de processo (padrão do `test_queda_reconciliacao.py`) antes da intenção (nada
    sai) e depois do envio (`envio_indeterminado`, depois `enviado` pela busca);
  - `timeout_depois_nao_enviou`: fica `envio_indeterminado`, nunca reenvia; a reconciliação
    humana libera;
  - canário com `auth_revogado`: aprovação recusada (`canario_falhou`);
  - fora de produção, um transporte real ou um destinatário fora de `.invalid` é recusado;
  - RLS e papéis (seção Permissões); máscara do administrativo;
  - o log de um envio completo não contém CPF, e-mail, telefone nem o corpo (o teste procura os
    valores fictícios no `caplog`);
  - catálogo: todo motivo gravado pelo worker tem entrada `mapfre.*` com `explicacao_pt`.
- **Migração:** subida e descida na `test_robo_migracoes.py`; a descida devolve as funções da
  `0029`, da `0030` e da `0046` byte a byte.
- **Frontend:** vitest do card generalizado (blocos da prévia, anexos, botão só para o gestor).
- **Homologação real (fora do CI):**
  1. `MAPFRE_TRANSPORTE` real com destinatário interno controlado;
  2. um envio, conferido em Enviados;
  3. depois, o primeiro envio real supervisionado, como na 017j, regra 7.

## Critérios de aceite
- **Dado** um par MAPFRE pronto, com aceite, config completa e 3 documentos ok, **quando** o gestor
  prepara **então** a prévia mostra o e-mail, as 21 colunas, os 4 anexos com tamanho e SHA-256
  e os 2 prints, e nada é enviado.
- **Dado** uma prévia pronta **quando** um campo de acesso da config é editado **então** ela aparece invalidada e a
  aprovação é recusada.
- **Dado** a aprovação do gestor **quando** o worker envia **então** sai exatamente 1 e-mail,
  com o conteúdo idêntico ao da prévia, e o par vai para `enviado` com o `Message-ID`.
- **Dado** um timeout depois da intenção **quando** a busca acha a mensagem **então** o par vai
  para `enviado`. Quando a busca não acha, o par fica em `envio_indeterminado` até o humano
  decidir, sem reenvio.
- **Dado** o comercial ou outro inquilino **então** 403 ou 404 em todas as rotas do robô.
- **Dado** `APP_ENV` diferente de production **então** nenhum transporte real é usado.
- **Dado** qualquer motivo de parada **então** a tela mostra o texto do catálogo e
  `explicacao_pt`.

## Fora do escopo
- Ler as respostas da MAPFRE e levar o par de `enviado` a `concluido`/`recusado`. Fica para
  uma fase seguinte.
- Disparo automático sem o clique de preparar.
- Dados de sócio por pedido no portal (só se a D4 mudar).
- Diagnóstico por IA no MAPFRE (não há página; o diagnóstico vem do catálogo).

## Decisões do Enzo
Decididas pelo Enzo em 12/12/2026 (PORTÃO 1). A D4 é uma interpretação a confirmar.

- **D1. Ficha em XLSX — APROVADO.**
  - O CRM gera o XLSX (openpyxl) a partir dos cabeçalhos do modelo **vazio** que a Hevelyn
    fornece, sem commitar o arquivo da MAPFRE.
  - Ela também passa a regra das colunas sem dado no CRM (assessoria e solicitação).
  - PDF só se a MAPFRE exigir.
- **D2. Destinatário na config `mapfre` — APROVADO.**
  - Fica em `valores_fixos.destinatario`: versionado, auditado e dentro do hash.
  - De preferência, a caixa de função da equipe de cadastro da MAPFRE. Se não houver, o
    contato atual, confirmado por escrito pela Hevelyn.
  - A saudação vai junto, na config. O endereço nunca entra no repositório.
- **D3. Transporte: Outlook / Microsoft 365 pela Microsoft Graph — DECIDIDO.** Nunca senha nem
  SMTP.
  - **Permissões mínimas** (fluxo da regra 8: rascunho, envio do rascunho, busca em Enviados):
    - `Mail.ReadWrite` para criar e apagar o rascunho (`POST /users/{id}/messages`) e ler
      Enviados. Ela não inclui envio;
    - `Mail.Send` para `POST /users/{id}/messages/{id}/send`, sem alternativa de privilégio
      maior. Com ela o provedor também salva a cópia em Enviados;
    - o `internetMessageId` só pode ser alterado enquanto a mensagem é rascunho (`isDraft`).
      Isso confirma o fluxo de rascunho para fixar o `Message-ID` da regra 8;
    - os cabeçalhos `x-` (`X-CRM-Execucao`) só são aceitos na criação;
    - fonte: Microsoft Graph, "Permissions reference" (`Mail.Send`, `Mail.ReadWrite`),
      "message: send", "Create message" e "Update message"
      (`learn.microsoft.com/graph/permissions-reference`,
      `learn.microsoft.com/graph/api/message-send`,
      `learn.microsoft.com/graph/api/user-post-messages`,
      `learn.microsoft.com/graph/api/message-update`), consultados em 12/12/2026 pelo Context7
      (`/microsoftgraph/microsoft-graph-docs-contrib`);
    - a cota de 3 MB por anexo simples, acima da qual entra a sessão de upload: nesta fase o
      CRM aplica teto rígido de 3 MB por requisição (`anexos_grandes` acima disso, envio
      manual); a sessão de upload fica para a fase do envio real.
  - **Restringir a uma caixa só: dá, e a forma atual é o RBAC for Applications do Exchange
    Online.**
    - Fonte: "Role Based Access Control for Applications in Exchange Online"
      (`learn.microsoft.com/exchange/permissions-exo/application-rbac`, atualizada em
      27/10/2026), lida em 12/12/2026.
    - A página diz que o RBAC for Applications "replaces Application Access Policies", então a
      application access policy não entra.
    - Passos:
      1. `New-ServicePrincipal`;
      2. `New-ManagementScope` com filtro que pegue só a caixa da Hevelyn;
      3. `New-ManagementRoleAssignment` dos papéis `Application Mail.Send` e
         `Application Mail.ReadWrite` com `-CustomResourceScope`;
      4. conferir com `Test-ServicePrincipalAuthorization`.
    - **O app não pode ter `Mail.Send`/`Mail.ReadWrite` consentidos no Entra ID.** As
      permissões se somam, e um consentimento sem escopo no Entra anula o escopo.
    - Uma mudança de permissão leva de 30 min a 2 h para valer (cache).
  - **Comparação com o OAuth delegado da Hevelyn:**
    - o delegado já fica preso à caixa dela;
    - mas depende de um refresh token pessoal, que expira, é revogado com troca de senha ou
      MFA e exige que ela faça login de novo;
    - para um worker no systemd, esse token é o ponto frágil.
  - **Recomendação:** aplicativo no Entra ID com permissão de aplicativo, sem consentimento de
    mail no Entra.
    - Acesso só pelo RBAC for Applications, escopo = a caixa da Hevelyn.
    - Credencial por **certificado**, não segredo, só no ambiente do worker
      (`~/.config/secrets/`).
    - Quem configura e consente é o **administrador do domínio** (Exchange Administrator e
      Organization Management). A **Hevelyn concorda por escrito** com o envio em nome dela.
    - O delegado fica como plano B, se o admin não puder montar o RBAC.
  - **MCP como alternativa:**
    - Um servidor MCP de Outlook serve a um agente interativo, não a um worker headless com
      lease, intenção e `Message-ID` fixo. Ele também põe mais uma camada entre o CRM e a caixa.
    - Fica para consultas manuais. O robô fala direto com a Graph.
- **D4. Remetente e acesso em nome da Hevelyn — INTERPRETAÇÃO A CONFIRMAR COM O ENZO.**
  - A frase do Enzo foi "pode mandar tudo no nome da Hevelyn".
  - Leitura adotada: em todos os pedidos, o remetente e a pessoa de contato e acesso ao MAPFRE
    Negócios são a Hevelyn.
  - Os 4 campos saem do portal e vêm da config `mapfre`, no banco (regra 5).
  - Se a leitura estiver errada, volta a alternativa de 4 colunas por pedido.
- **D5. Envio manual com o robô desligado — APROVADO.**
  - Envio manual permitido quando a seguradora não tem robô **ou** está com
    `envio_real_ativo = false`, para a MAPFRE e a Excelsior (017j, regra 4).

## Emenda 1 (14/12/2026) — transporte por SMTP/IMAP (substitui a D3)
Aprovada pelo Enzo em 14/12/2026 (issue #297).

- **Motivo:** o e-mail do domínio é da GoDaddy (MX `secureserver.net`), não do Microsoft 365.
  A Graph, o Entra ID e o RBAC for Applications da D3 não se aplicam. O `TransporteGraph` sai
  do código.
- **Remetente:** a caixa de suporte do domínio (config `mapfre`, `valores_fixos.remetente`). A
  D4 segue valendo para os dados de acesso (Hevelyn). O robô recusa (`transporte_recusou`)
  quando o remetente da config difere do usuário SMTP: nunca manda em nome de outra caixa.
- **Credenciais:** `MAPFRE_SMTP_USUARIO` e `MAPFRE_SMTP_SENHA` no env do robô (fora do repo),
  como os outros segredos. Servidores com padrão no código e troca por env:
  `MAPFRE_SMTP_HOST=smtpout.secureserver.net`, `MAPFRE_SMTP_PORTA=465` (TLS implícito),
  `MAPFRE_IMAP_HOST=imap.secureserver.net`, `MAPFRE_IMAP_PORTA=993`. Sem TLS, recusa.
- **`TransporteSmtp`** cumpre o mesmo contrato (`Transporte`) e o mesmo fluxo da regra 8:
  - `autenticar`: login no IMAP e no SMTP;
  - `criar_rascunho`: IMAP `APPEND` do `.eml` na pasta de rascunhos (flag `\Draft`); o id do
    rascunho é o `Message-ID`, que o CRM já fixa (regra 8). Sobrevive a reinício do worker;
  - `enviar_rascunho`: lê o rascunho pelo `Message-ID`, envia por SMTP, grava a cópia em
    Enviados (IMAP `APPEND`, flag `\Seen`) e apaga o rascunho. Falha da cópia depois do SMTP
    aceito não vira erro (o e-mail saiu): só um aviso sem dado pessoal;
  - `buscar_enviado`: IMAP `SEARCH HEADER Message-ID` em Enviados; erro de rede = `None`;
  - pastas achadas pelas flags `\Drafts` e `\Sent` do `LIST` (RFC 6154), com nome padrão de
    reserva.
  - Erros: login recusado = `transporte_auth`; rede, timeout e código 4xx do SMTP =
    `transporte_fora`; 5xx definitivo (destinatário, tamanho) = `transporte_recusou`.
- **Ligar:** `MAPFRE_TRANSPORTE=smtp` só vale com `APP_ENV=production` e
  `MAPFRE_ENVIO_REAL=1`; fora disso continua o `TransporteDesligado` (ou o falso fora de
  produção). O teto de 3 MB por anexo continua igual nesta fase.
- **Serviço:** `crm-robo-mapfre` (systemd de usuário), no molde do `crm-robo-suhai`.
- **Homologação:** antes do primeiro envio à MAPFRE, um envio com o destinatário trocado para
  uma caixa nossa, conferindo a chegada, a cópia em Enviados e a busca pelo `Message-ID`.
- **Testes:** servidor SMTP/IMAP falso em memória (sem rede), cobrindo os modos do
  `TransporteFalso` (timeout antes e depois, login recusado, recusa definitiva, busca
  inconclusiva) e a recusa de remetente diferente.

## Emenda 2 (14/12/2026) — ficha nova e acesso pelo sócio responsável (substitui a D4)
Aprovada pelo Enzo em 14/12/2026 (issue #310).

- **Acesso ao MAPFRE Negócios (substitui a regra 5 e a D4):** nome, CPF, e-mail e celular vêm do
  **sócio responsável do pedido** (`pedido_socios.responsavel`, já no `robo_snapshot`), não da
  config. Sem sócio responsável, ou sem algum dos 4 dados, ou com CPF inválido, o preparo para
  com `socio_responsavel_incompleto` (revisão manual). O robô nunca escolhe outro sócio.
- **Config `mapfre` (`valores_fixos`):** obrigatórios `remetente`, `destinatario`, `saudacao`,
  `assunto`, `assessoria_nome`, `assessoria_documento`, `agencia_cadastro`,
  `descricao_solicitacao` e `deseja_email_contato`; opcionais `email_adicional_contato` e `cc`.
  Os 4 `acesso_*` saem da lista (chaves antigas na config são ignoradas).
- **Ficha (substitui a regra 6 e a tabela da D1):** modelo novo da MAPFRE, aba `Formulário` (como hoje),
  21 colunas nesta ordem. O cabeçalho do modelo traz um sufixo (`* (id)`); o robô confere só o
  nome antes do sufixo. Sem modelo (`MAPFRE_FICHA_MODELO` vazio), gera a aba com os nomes.

  | # | Coluna | Fonte |
  |---|---|---|
  | 1 | nomeCorretora | `razao_social` |
  | 2 | cnpjCorretora | `cnpj` (00.000.000/0000-00) |
  | 3 | susep | `susep` |
  | 4 | cep | `cep` |
  | 5 | endereco | `logradouro` |
  | 6 | numeroEndereco | `numero` |
  | 7 | bairroEndereco | `bairro` |
  | 8 | cidadeEndereco | `cidade` |
  | 9 | complementoEndereco | `complemento` (opcional) |
  | 10 | ufEndereco | `uf` |
  | 11 | telefone | `telefone` |
  | 12 | email | `email` |
  | 13 | agenciaCadastro | config `agencia_cadastro` |
  | 14 | banco | código do banco (3 dígitos) |
  | 15 | agencia | agência |
  | 16 | numero_conta | conta com dígito |
  | 17 | cnpjAssessoria | config `assessoria_documento` |
  | 18 | nomeAssessoria | config `assessoria_nome` |
  | 19 | descricaoSolicitacao | config `descricao_solicitacao` |
  | 20 | desejaEmailContato | config `deseja_email_contato` |
  | 21 | emailAdicionalContato | config `email_adicional_contato` (opcional) |

  Inscrição municipal, Simples e data da solicitação saem da ficha. Campo obrigatório vazio
  continua `ficha_campo_ausente`.
- **Corpo do e-mail:** igual, com o bloco de acesso preenchido pelo sócio responsável.
- **Dados pessoais:** CPF, e-mail e celular do sócio já são do pedido (mesma base legal do
  cadastro). Nunca em log; prévia e e-mail só para o gestor e a MAPFRE.
- **Testes:** fictícios; casos sem responsável, responsável sem celular, CPF inválido, cabeçalho
  com sufixo, modelo com aba errada, e os 21 nomes na ordem.
