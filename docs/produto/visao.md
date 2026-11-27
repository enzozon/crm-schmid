# Visão do produto — CRM Schmid

- **Origem:** entrevista de descoberta (issue #10) com o Enzo, em 27/11/2026. As respostas consideram o que já se sabe do Lucas. Itens marcados **(confirmar com o Lucas)** ainda precisam de validação.
- **Direção visual:** 02 Grafite Pro (`docs/design/revisao-skills.md`).

## O negócio
A Schmid é uma **assessoria de corretores de seguros**. Os corretores parceiros vendem usando o código da Schmid nas seguradoras. A Schmid recebe a comissão das seguradoras, repassa a parte de cada corretor e dá suporte comercial.

**O cliente da Schmid é o corretor.** O segurado (cliente final) aparece nos dados de apólices e de extratos, mas não é quem a Schmid atende.

## Usuários e papéis
| Papel | Quem é | O que vê |
|---|---|---|
| **Comercial** | Equipe que cuida da carteira de corretores | **Só os corretores sob sua responsabilidade** (carteira), com a produção e as comissões deles. |
| **Administrativo** | Backoffice: cadastro, documentos, financeiro | Todos os corretores, comissões e dados bancários para repasse. |
| **Gestor** | Lucas e gestores | Tudo, incluindo relatórios e metas. |
| **Corretor (externo)** | Corretor parceiro | **Depois do MVP**: portal com os próprios dados, solicitações e documentos. |

## Isolamento (regra de RLS)
- O sistema atende uma assessoria só (a Schmid). O `tenant_id` da base (#12) é a Schmid, o que deixa o banco pronto caso surja outra operação no futuro **(confirmar com o Lucas)**.
- Dentro da Schmid, o acesso é **por carteira**:
  - o comercial enxerga só os corretores dos quais é responsável;
  - administrativo e gestor enxergam todos.
  - Essa regra fica no banco (política de RLS por papel + responsável), não só na tela.
- Portal do corretor, depois do MVP: o corretor vê só os próprios registros. O modelo já nasce com `corretor_id` em produção, comissões e documentos.

## Módulos do MVP (prazo: 1 mês)
Ordem de entrega sugerida, uma por semana:

1. **Corretores (carteira):**
   - cadastro do corretor (PF ou PJ, SUSEP), contatos e status;
   - responsável comercial;
   - histórico de interações e pipeline de prospecção.
2. **Produção / apólices:** propostas e apólices por corretor, seguradora e ramo, com renovações.
3. **Comissões:**
   - comissão recebida das seguradoras;
   - repasse por corretor;
   - extrato e conferência.
4. **Relatórios / metas:** produção por corretor, seguradora e período; ranking e metas do comercial.

**Depois do MVP:** portal do corretor e integrações por API com as seguradoras.

## Fontes de dados
- **Hoje:**
  - planilhas internas;
  - extratos das seguradoras baixados dos portais. Os formatos (PDF, CSV, XLSX, TXT de layout fixo) variam por seguradora **(levantar quais seguradoras e formatos)**.
- **Import no MVP:**
  - planilhas e extratos com mapeamento por seguradora e conferência antes de gravar;
  - os arquivos de exemplo nos testes são **anonimizados** (`tests/fixtures/`).
- **Futuro:** APIs das seguradoras (integração externa, que é tarefa crítica).

## Dados pessoais (LGPD)
| Categoria | Exemplos | Quem vê | Cuidados |
|---|---|---|---|
| Identificação do corretor | nome, CPF/CNPJ, SUSEP, nascimento | comercial (da carteira), administrativo, gestor | CPF/CNPJ mascarado em logs |
| Contato do corretor | telefone, WhatsApp, e-mail, endereço | comercial (da carteira), administrativo, gestor | mascarado em logs |
| Dados bancários | banco, agência, conta, Pix | **só administrativo e gestor** | coluna restrita; nunca em logs; trilha de auditoria |
| Dados dos segurados | nome, CPF nas apólices e extratos | quem vê a apólice/corretor | mínimo necessário; mascarado em logs e relatórios exportados |

- **Finalidade:** gestão da parceria e cálculo/pagamento de comissões.
- **Retenção:** **(definir com o Lucas)**, considerando as obrigações fiscais sobre comissões.
- **Dados reais** de corretores e segurados **nunca** entram no repositório, em issues, em logs nem em prompts.

## Impacto nas fundações
- **#12 (banco/RLS):** a base em revisão (PR #24) já atende. As políticas por carteira entram com a tabela de corretores (módulo 1).
- **#13 (autenticação e papéis):** papéis `comercial`, `administrativo` e `gestor`, mais `corretor` reservado para o portal. O vínculo do usuário define tenant e carteira.
- **#16 (logs LGPD):** mascarar CPF/CNPJ, telefone, e-mail e dados bancários; o SQL já sai sem parâmetros nos erros (`hide_parameters`).
- **#15 (staging):** necessário antes de a equipe testar o módulo 1.

## Perguntas em aberto (para o Lucas)
- Há gestores de equipe comercial (supervisor que vê as carteiras do time)?
- Quais seguradoras entram primeiro no import e com que frequência chegam os extratos?
- Quais são as regras de repasse: percentual fixo por corretor, por seguradora/ramo, faixas, estornos?
- Por quanto tempo guardar os dados de corretores que saem da parceria?
