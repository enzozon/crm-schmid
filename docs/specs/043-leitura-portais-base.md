# Spec 043 — Leitura automática dos portais para a base de corretores

- **Status:** aprovada (decisões do dono em 21/12/2026)
- **Issue:** #385
- **Tamanho (/maestro):** crítica
- **Autor / data:** orquestrador — 2026-12-21
- **Emenda:** 011 (coletor recorrente "só sob pedido") e 033 (coleta agendada fora do escopo).

## Objetivo
Em cada dia útil, ler a lista de corretores de cada portal, atualizar os vínculos e cadastrar quem falta, sem trabalho manual e sem estragar a base.

## Regras de negócio
1. **Seguradoras.** Entrega 1: Zurich, Ezze, Suhai, Justos (leitores de `cadastros/listas.py`) e Youse (`cadastros/vistoria.py`). Entrega 2: Bradesco. Entrega 3: MAPFRE, depois de mapear a tela. AXA, Excelsior e Pottencial seguem por planilha. Darwin, Sompo e MetLife ficam de fora até o dono mostrar a tela.
2. **Quando.** Uma leitura por seguradora por dia útil, uma por vez, começando às 07:30. Em falha de tela ou rede, mais uma tentativa no dia. Bradesco usa a mesma trava da coleta de produção.
3. **Só leitura.** O robô navega, pagina e exporta. Nunca clica em ação que altere cadastro, vínculo ou acesso no portal.
4. **Login.** O robô pode entrar no site só pelo preenchimento automático do Chrome: nunca lê, digita nem guarda senha, como o coletor do Bradesco. No máximo uma tentativa por seguradora por dia, somando leitura, vistoria e cadastro na Youse. Captcha, código de verificação, senha vencida ou campo vazio param na hora e geram aviso.
5. **Lista confiável.** Mantém as travas atuais: total igual ao do portal, lista não vazia e ao menos 80% da última. Fora disso, nada é gravado.
6. **Quem já existe.** `cruzar` como hoje. O robô grava só vínculo e alias: nunca nome, contato, etapa ou responsável.
7. **Quem não existe.** Registro sem par gera cadastro só com todas estas condições: documento válido vindo do portal (CNPJ ou CPF); nenhum corretor com o mesmo documento, `documento_hash` incluído (anonimizado nunca renasce); CNPJ com situação ATIVA na Receita; status no portal cadastrado ou ativo; nenhum candidato por nome com nota de revisão. O cadastro nasce `ativo`, `origem = 'portal'`, responsável "A distribuir", com o vínculo `cadastrado`.
8. **O resto vai à revisão.** Item `novo_no_portal` com seguradora, código, nome, motivo e documento. Zurich e MAPFRE não trazem documento e nunca criam cadastro.
9. **Freio.** Mais de 10 cadastros novos por seguradora numa leitura: nenhum é criado, todos vão à revisão, com aviso.
10. **Pessoa física.** O leitor deixa de descartar o CPF: ele casa por documento, é guardado só em `corretores.documento` e no item de revisão, e nunca vai a log.
11. **Saída do portal.** Depois de 3 leituras completas seguidas, em dias diferentes, sem o corretor que estava `cadastrado` pelo portal, cria um item de revisão `saiu_do_portal`, com a data. O vínculo não muda sozinho. Reaparecer zera a contagem.
12. **Batimento e avisos.** Cada leitura grava data, resultado e contagens, visíveis em /robos. O Telegram avisa login pendente, falha repetida, freio e cadastros criados (só contagem).
13. **Liga e desliga.** Cada seguradora tem uma chave de configuração, desligada por padrão. A primeira leitura de cada uma é `--dry-run`, conferida pelo orquestrador antes de ligar.

## Modelo de dados
Uma migração: valor `portal` em `origem`; tipos `novo_no_portal` e `saiu_do_portal` em `tipo_revisao`; tabela `leituras_portal` (tenant_id, id, seguradora, iniciada_em, concluida_em, situacao, motivo, total_portal, novos, revisao, saidas) com RLS por tenant e leitura só por internos; contagem de ausências por corretor e seguradora. Downgrade recusa se houver dado novo que ele apagaria, como a 0066.

## Contrato da API
| Rota | Permissão | Resposta |
|---|---|---|
| `GET /robos/leituras-portal` | internos | última leitura por seguradora: situação, motivo, contagens |
| Fila de revisão existente | como hoje | dois tipos novos: criar cadastro, ligar a existente ou descartar |

## Telas
- Revisão: item "Nova no portal" (criar, ligar, descartar) e "Saiu do portal" (marcar sem cadastro ou manter).
- /robos: bloco "Leitura dos portais", com a última leitura e o aviso de login.

## Casos de borda
- Mesmo documento em dois portais no mesmo dia → um cadastro, dois vínculos.
- Mesmo CNPJ com dois códigos no portal → um cadastro; códigos extras viram alias.
- Receita fora do ar → não cria; tenta na próxima leitura.
- Item já descartado por alguém → não reabre enquanto código e documento forem iguais.
- Queda no meio da gravação → tudo em uma transação; nada parcial.

## Permissões e dados pessoais
RLS por tenant. Documento, nome de pessoa física e contato nunca em log, aviso, issue ou PR. CSV bruto expira em 30 dias, pasta 0700. Testes só com dados fictícios.

## Critérios de aceite
- **Dado** um CNPJ novo, ativo na Receita, na lista do portal **quando** a leitura termina **então** existe um cadastro ativo em "A distribuir" com vínculo; repetir a leitura não cria outro.
- **Dado** o documento de um corretor anonimizado **então** nada é criado.
- **Dado** nome parecido com um cadastro existente **então** vai à revisão, sem criar.
- **Dado** 11 novos numa leitura **então** nenhum é criado e há aviso.
- **Dado** uma lista com 70% da anterior **então** nada é gravado.
- **Dado** captcha no login **então** para, avisa e não tenta de novo no dia.
- **Dado** um corretor ausente em 2 leituras **então** nada muda; na 3ª, um item de revisão.
- **Dado** outro tenant **então** não vê leituras nem itens.

## Fora do escopo
- Mudar cadastro nos portais; resolver captcha; planilhas de AXA, Excelsior e Pottencial.

## Ajustes da revisão adversarial (21/12/2026) — prevalecem sobre o texto acima
1. **SUSEP (R7):** o banco recusa `ativo` sem SUSEP (`corretores_ativo_susep`). Antes de gravar, consultar a SUSEP (`consultar_susep`). Ativa: grava número e situação e cria. Outra resposta: revisão, motivo `susep`.
2. **Nome parecido (R7):** comparar sem palavras genéricas (corretora, corretagem, seguros, administradora, consultoria, ltda, me, abreviações). Medir o limiar na base antes de fixar e registrar a medida aqui.
3. **Pessoa física (R7):** `documento_hash` só existe para PJ. Para CPF, checar também `pf-<hash>` em alias ou vínculo de corretor anonimizado; sem prova, revisão.
4. **Filial (R7):** mesma raiz de 8 dígitos já cadastrada → revisão, motivo `filial`.
5. **Status (R7):** portal sem coluna de status (Justos): estar na lista = cadastrado.
6. **Consultas externas:** Receita (`renovar=True`) e SUSEP rodam antes da transação. Dentro dela, rechecar o documento e usar `ON CONFLICT (tenant_id, documento) DO NOTHING` com releitura.
7. **Freio (R9):** quem tem item `novo_no_portal`, aberto ou decidido, nunca é criado automaticamente depois.
8. **Saída (R11):** na leitura automática, `cruzar` não gera `ausente_na_fonte`. A contagem usa `status_verificado = 'cadastrado'` e `fonte = 'portal'`, sem Zurich, MAPFRE nem pendentes por nome. Tabela `ausencias_portal` (tenant_id, corretor_id, seguradora, contagem, ultima_leitura), RLS por tenant.
9. **Item repetido (R8, R11):** antes de inserir, procurar item aberto ou decidido por tipo + seguradora + código + documento. Data fora da chave. "Manter" só reabre depois de reaparecer e sumir de novo.
10. **CPF (R10):** `RegistroFonte` ganha o documento de PF; o CSV de 30 dias (pasta 0700) também o contém. A API da fila devolve o documento mascarado. Ao decidir, grava `corretor_id` ou apaga o CPF do item.
11. **Revisão:** criar e ligar por função SECURITY DEFINER com papel de gestor ou administrativo. Atualizar `EFEITOS`, `DESFAZIVEIS`, `revisao_gravar_vinculo`, `revisao_registrar_estado` e rótulos da tela.
12. **Migração:** o enum é `origem_cadastro`. Valor de `ADD VALUE` não pode ser usado na mesma transação. O downgrade recria tipo, índice `fila_revisao_chave` e funções. Incluir os robôs novos nos CHECKs de `robo_batimentos` e `robo_avisos`.
13. **Produção pendente:** depois de criar ou ligar, chamar o revínculo da spec 042 para o corretor.
14. **Chrome (R2, R4):** trava única por Chrome (9224 é o mesmo da vistoria e do Drive). As tentativas de login do Bradesco somam com as do coletor. A leitura do Bradesco termina ou desiste antes das 08:45.
15. **Papéis:** `leituras_portal` só para gestor e administrativo, como os diagnósticos de robô.
16. **Testes a mais:** SUSEP inativa; PF nova e PF anonimizada; mesma raiz; item descartado; mesmo CNPJ em dois portais; Receita fora do ar; Zurich nunca cria; duas execuções simultâneas; downgrade com dados.

## Ajustes da revisão independente (22/12/2026) — prevalecem sobre o texto acima
1. **Saída pendente (R11):** o retorno confirmado do corretor ao portal encerra o item `saiu_do_portal` em aberto (`decisao = 'retornou_ao_portal'`, auditada em `auditoria_revisao`). Ao decidir (`aprovar`/`ignorar`), o banco trava `ausencias_portal` e `vinculos_seguradora` (`FOR UPDATE`) sob `pg_advisory_xact_lock` do tenant e recusa com `409` se a ausência não estiver vigente.
2. **Piso e composição (R5):** o piso de 80% compara contra o maior total aplicado nos últimos 30 dias (não apenas o último arquivo). Se menos de 70% dos vínculos positivos conhecidos da seguradora aparecerem na leitura, a aplicação pausa com `conta_ou_lista_diferente`, sem criar cadastros, contar ausências ou alterar vínculos.
3. **Youse (R5):** `nossas()` exige que o total declarado pelo portal bata também com a contagem de CNPJs distintos coletados.
4. **Conflitos de código e documento (R6–R8):** alias aprovado que reaparece com documento real divergente (`documento_diverge`) e código repetido em duas identidades distintas no mesmo lote (`codigo_ambiguo`) não gravam vínculo nem alias automático; todas as entradas conflitantes seguem para revisão.
5. **Filial e serialização (R7):** a checagem de raiz de 8 dígitos considera também os demais CNPJs do próprio lote. A escrita e as decisões de portal serializam por tenant via `pg_advisory_xact_lock`, reconsultando a base após obter a trava.
6. **Ordem temporal (R6, R7, R11):** `_criar` aplica a mesma guarda de `verificado_em` usada em `cruzar`; leituras com `lista_em` anterior à última leitura aplicada (`controle_leitura_portal.aplicada_em`) são descartadas sem rebaixar status/data nem contar ausência.
7. **PF anonimizada e cache SUSEP (R7, R10, LGPD):** `portal_impedimento_pf` unifica no banco a checagem de marcadores `pf-<hash>` em `aliases_seguradora` e `vinculos_seguradora` para o robô e para `revisao_portal_aplicar`; se existir PF anonimizada sem marcador (`pf_sem_prova`), o robô encaminha à revisão em vez de criar. Consultas à SUSEP feitas pelo robô não gravam arquivo de cache em disco.
8. **Operação, login e permissões (R2, R4, R11, R12):** data de ausência usa o fuso `America/Sao_Paulo`; `cliente_drive_navegador` adquire `trava_chrome` na entrada sem aninhar na Youse; `entrar` valida o autofill de usuário e senha no formulário único imediatamente antes do envio sem ler os valores; há no máximo 1 tentativa de login por seguradora por dia (`controle_leitura_portal.dia_login`), contando `--dry-run` e `login_recusado`; leituras `rodando` abandonadas são encerradas como `interrompida` logo após obter `trava_chrome`; a Youse classifica captcha visível como `captcha_no_portal`; decisões na revisão permanecem restritas a `gestor` também em `revisao_portal_aplicar` e na RLS; a guarda de downgrade da migração inclui `controle_leitura_portal`, `robo_batimentos` e `robo_avisos` de `leitura_portais`.

## Entrega 3: MAPFRE (#463) — prevalece sobre o texto acima
1. **Lista.** Itens do seletor de corretora no Chrome dos robôs. Com o seletor fechado, o robô recarrega `/tela-principal`, abre o seletor com um clique, lê e fecha com Esc. Depois do login, a janela “Selecione o código interno” cobre a tela e traz a mesma lista no campo Corretora (conferido no portal em 22/12/2026: 301 de 301): o robô lê ali, sem escolher nem salvar. O seletor de corretoras é apenas aberto para leitura. Qualquer outra janela que encubra o seletor interrompe a leitura. "TODOS" fica fora; sem ele a lista é recusada (`tela_inesperada_ou_incompleta`). Sessão vencida ou aba fechada: `navegador_sem_login`. Login automático como nas outras (ajuste 8), com duas diferenças: com a sessão morta o robô clica em “Sair” para o login abrir, e o CPF conta como preenchido se não estiver vazio, porque a máscara do portal apaga a marca do Chrome (a senha continua exigindo a marca).
2. **Sem código nem documento.** O código é `nome-<hash do nome normalizado>`, usado em alias e revisão; o vínculo mantém o código que já tinha, também na aprovação pela fila de revisão (migração 0089).
3. **Casamento.** Nome cortado em 30 caracteres, por prefixo (nome ou razão social). Casa só com um único corretor candidato e, se cortado, com ao menos duas palavras no prefixo. Alias aprovado vence; alias rejeitado não casa sozinho. Ambíguo, parecido ou desconhecido vai à revisão. Nunca cria cadastro nem conta saída.
4. **Travas.** As mesmas: 80% da última lista e 70% dos vínculos conhecidos (candidato por nome conta como presente).
5. **Ligar** só depois de um `--dry-run` bem-sucedido no portal real.
