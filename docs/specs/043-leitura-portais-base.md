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
4. **Login.** O robô pode entrar no site só pelo preenchimento automático do Chrome: nunca lê, digita nem guarda senha, como o coletor do Bradesco. No máximo 2 tentativas por dia. Captcha, código de verificação, senha vencida ou campo vazio param na hora e geram aviso.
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
