# Spec 016 — Atualização automática do Bradesco (Mapa de Produção e Prêmio Aceito)

- **Status:** aprovada (07/12/2026)
- **Issue:** #94
- **Tamanho (/maestro):** crítica (integração externa, publicação automática de produção)
- **Autor / data:** orquestrador — 2026-12-07

## Objetivo
Manter a Produção do CRM sempre atualizada com o portal Bradesco sem o gestor baixar e importar arquivos à mão: rotina diária, comando manual e botão no CRM.

## Regras de negócio
1. **Coletor** (roda no notebook, fora da API): usa o Chrome do Windows com o perfil `chrome-bradesco` (CDP 127.0.0.1:9223), já logado pelo usuário. Se o Chrome não estiver aberto, abre-o com esse perfil.
2. **Mapa de Produção:** abre Relatórios Gerenciais BARE → MAPA DE PRODUÇÃO, lê "Dados até: dd/mm/aaaa" do cabeçalho do relatório e exporta a tabela por "Exportar dados → Dados com layout atual (.xlsx)". A referência da importação é a data "Dados até".
3. **Prêmio Aceito:** exporta a competência do mês corrente e a do mês anterior (Remunerações → relatório .XLS). Competência sem detalhe (só cabeçalho) é ignorada.
4. **Publicação automática** pelo CLI de operador já existente (`app.cli importar-producao`), atribuída a um gestor ativo, só quando: estrutura completa, totais conferem e a referência é ≥ a última ativa da fonte. Se falhar algum critério, fica como prévia no CRM e o gestor é avisado.
5. **Sem novidade** → não reimporta nem grava prévia, registra "sem novidade": (a) mesmo SHA-256 de uma importação ativa; (b) mesmo conteúdo lido (impressão SHA-256 determinística das linhas de grupo, produção e parcelas extraídas pelo importador, guardada em `resumo.conteudo_sha256`) de uma importação ativa da mesma fonte e referência — o xlsx do Power BI nunca sai byte a byte igual (#100); (c) Prêmio Aceito com cabeçalho válido e zero parcelas (mês ainda sem movimento, #97).
6. **Sessão expirada:** o coletor abre a tela de login. Na tela de login nova (CPF/CNPJ já preenchido) clica em "Continuar"; se o gerenciador de senhas do Chrome preencher a senha, envia; se o portal voltar sem corretora escolhida ("Lista de vínculos"), filtra pelo nome exato em `CRM_BRADESCO_VINCULO` e clica em "Acessar" (só com exatamente uma linha); o coletor **nunca lê, digita ou guarda senha**. Se pedir token/captcha ou não houver preenchimento, avisa o usuário ("Entre no Bradesco no Chrome") e tenta de novo a cada 15 minutos até 18h.
7. **Agenda:** dias úteis às 09:00 e 14:00 (timer do systemd do usuário no WSL). Do dia 28 ao dia 5, também no fim de semana nos mesmos horários e todo dia às 18:30, para não perder a última posição do mês. Comando manual: `crm-bradesco-atualizar`.
7a. **Mês sem posição final:** quando já existe corte publicado do mês corrente e o último corte anterior a ele (BI ou Mapa) deixou passar um dia útil do mês passado, sai um aviso no Telegram, uma vez por mês. Só avisa: não grava nem deduz valor. Meses mais antigos não geram aviso.
7b. **Issue automática de erro:** coleta com erro (coletor, importação, início ou falha do script) abre issue no GitHub (`CRM_ISSUES_REPO`, padrão o repositório do CRM) com título do tipo de erro, explicação e possível solução; se já houver issue aberta com o mesmo título, só comenta. "Precisa de login" vira issue uma vez quando não se resolve em 3 h. O texto do erro vai sem números longos (CPF/CNPJ/códigos) e sem os nomes configurados; falha ao abrir a issue não interrompe a coleta.
8. **Botão no CRM** (Produção → Importar, só gestor): "Atualizar do Bradesco agora" cria um pedido; o coletor consulta pedidos pendentes a cada 2 minutos e executa. A tela mostra o estado do último pedido (pendente, rodando, concluído, precisa de login, erro) e o resumo.
9. Um coletor por vez (trava de arquivo); pedido repetido enquanto um roda é ignorado.
10. Os arquivos baixados vão para `%USERPROFILE%\Downloads\crm-bradesco` e são apagados após 30 dias.

## Modelo de dados
| Tabela | Campo | Tipo | Nulo? | Observação |
|---|---|---|---|---|
| coletas_bradesco | id | uuid | não | PK |
| | tenant_id | uuid | não | FK inquilinos, RLS por tenant |
| | pedido_por | uuid | sim | FK usuarios; nulo = agenda |
| | situacao | text | não | pendente, rodando, concluida, precisa_login, erro |
| | criado_em / iniciado_em / concluido_em | timestamptz | sim | |
| | resumo | jsonb | sim | por fonte: referência, publicada/prévia/sem novidade, contagens (sem nomes nem documentos) |

Migração 0016: cria a tabela com RLS; reversível (drop).

## Contrato da API
| Método | Rota | Permissão | Request | Response | Erros |
|---|---|---|---|---|---|
| POST | /api/producao/coletas | gestor | — | ColetaBradesco | 409 se já há pendente/rodando (devolve a existente) |
| GET | /api/producao/coletas/ultima | gestor, administrativo | — | ColetaBradesco \| null | — |

## Telas
- Importar: card "Bradesco" com última coleta (quando, situação, resumo) e botão "Atualizar do Bradesco agora". Estado "precisa de login": texto "Entre no portal Bradesco no Chrome do escritório".

## Casos de borda
- Portal fora do ar ou relatório não carrega em 2 min → situação erro, nova tentativa na próxima agenda.
- "Dados até" igual à última referência ativa e arquivo diferente → publica substituindo (Bradesco reprocessou o dia).
- Export com colunas novas/removidas → importador recusa; fica erro com a mensagem do importador.
- Notebook desligado no horário → roda na próxima vez que o timer disparar (Persistent=true).

## Permissões
- Pedido e leitura: gestor (leitura também administrativo). Publicação: CLI de operador como hoje.

## Dados pessoais envolvidos
- Os arquivos têm nome e documento de corretoras e, no Prêmio Aceito, segurados. Ficam só no notebook (Downloads) e no banco, como na importação manual. Logs e `resumo` só com contagens. Nada sai do notebook.

## Fonte de dados
- Portal Bradesco (Power BI embutido e Remunerações), diário.

## Critérios de aceite
- **Dado** Chrome logado **quando** a agenda dispara **então** Mapa e PA são exportados e publicados com a referência "Dados até", e a coleta fica concluída.
- **Dado** sessão expirada sem preenchimento automático **quando** a agenda dispara **então** a coleta fica "precisa de login", o usuário é avisado e, depois do login, a próxima tentativa publica.
- **Dado** um gestor **quando** clica "Atualizar do Bradesco agora" **então** em até 2 min a coleta começa e a tela mostra o resultado.
- **Dado** totais que não conferem **quando** a coleta importa **então** fica prévia (não publica) e o gestor é avisado.
- **Dado** arquivo idêntico ao ativo **quando** a coleta roda **então** nada é publicado e o resumo diz "sem novidade".
- **Dado** um BI com bytes diferentes mas o mesmo conteúdo do ativo da mesma referência **quando** a coleta roda **então** sai 5 e nada é gravado; conteúdo diferente publica normalmente.
- **Dado** um Prêmio Aceito só com cabeçalho **quando** a coleta roda **então** sai 5, sem prévia e sem aviso.

## Fora do escopo
- Guardar senha do Bradesco ou automatizar 2FA/captcha.
- Outros relatórios BARE (issue #84).

## Contrato interno coletor ↔ backend (CLI de operador, `python -m app.cli`)
- `coleta-iniciar --tenant T [--agenda]` → imprime o id da coleta que passa a `rodando` (a pendente mais antiga; com `--agenda`, cria uma se não houver). Sai 3 se já houver uma `rodando` há menos de 30 min; sai 4 sem pendente e sem `--agenda`.
- `coleta-finalizar --tenant T --id ID --situacao concluida|precisa_login|erro --resumo ARQ.json`.
- `importar-producao ARQ --tenant T --referencia D --automatico` → com `--automatico`: SHA igual a importação ativa, mesmo conteúdo lido (`resumo.conteudo_sha256`) de importação ativa da mesma fonte e referência, ou Prêmio Aceito sem parcelas → sai 5 e não grava nada ("sem novidade"); prévia sem estrutura completa, sem total conferido ou com referência < última ativa da fonte → mantém a prévia, não publica, sai 6; publica → sai 0. Imprime uma linha JSON `{"fonte","referencia","situacao","corretoras","linhas","parcelas","pendencias"}`.
