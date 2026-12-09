# Spec 017m — Editar dados do pedido de cadastro no CRM

- **Status:** aprovada
- **Issue:** #178
- **Tamanho (/maestro):** crítica (dados pessoais e bancários, migração de banco)
- **Autor / data:** Claude (executor t178), decisões do usuário — 2026-12-09

## Objetivo
Os pedidos importados do Forms chegaram sem CEP, número, bairro, cidade, UF, contato e banco.
Gestor e administrativo precisam completar ou corrigir esses dados no CRM, em pedidos
importados ou vindos do portal, sem mexer na identidade da corretora (CNPJ e razão social).

## Regras de negócio
1. **Quem edita:** só gestor e administrativo. Comercial e corretor recebem 403.
2. **O que é editável** (`PATCH /cadastros/pedidos/{id}`, campos parciais):
   - endereço: `cep`, `logradouro`, `numero`, `complemento`, `bairro`, `cidade`, `uf`;
   - contato e empresa: `contato_nome`, `email`, `telefone`, `whatsapp`, `susep`,
     `inscricao_municipal`, `simples`, `aliquota_iss`.
   Campo ausente no corpo não muda; `null` ou texto vazio apaga o valor.
3. **Travados:** `cnpj` e `razao_social` (e qualquer outro campo) são recusados com 422; o
   banco também recusa chaves fora da lista.
4. **Validação igual à do portal** (`publico_criar_pedido` / `app.publico.pedido`):
   textos com até 200 caracteres; CEP com 8 dígitos (aceita `.` e `-`, grava só dígitos);
   UF com 2 letras (grava em maiúsculas); e-mail `x@y.z`; telefone e WhatsApp com 10 a 13
   dígitos; alíquota de ISS entre 0,01 e 5; D7: ISS só com Simples = sim.
5. **Banco** (`PUT /cadastros/pedidos/{id}/bancarios`): substitui o registro inteiro. Exige
   conta completa (banco, agência, conta e dígito) ou PIX completo (tipo e chave compatível
   com o tipo), as mesmas regras do portal (regra 9 da 017f). Campo omitido grava vazio.
6. **Dados atuais mascarados:** o modal mostra os bancários atuais mascarados
   (`GET /cadastros/pedidos/{id}/bancarios/mascarados`): banco e tipo de PIX em claro;
   agência, conta, dígito e chave PIX só com os 2 últimos caracteres (e-mail: 1ª letra e
   domínio). Para trocar, o usuário redigita tudo. A leitura mascarada não é auditada (não
   expõe o dado); a leitura completa continua em `GET .../bancarios`, auditada.
7. **CEP com autopreenchimento:** `GET /cadastros/cep/{cep}` reaproveita a consulta do portal
   (`app.publico.cep`: ViaCEP com reserva, cache em memória). Só gestor e administrativo.
8. **Auditoria:** cada edição que muda algo grava `auditoria_cadastro` com a ação
   `editar_pedido` ou `editar_bancarios` e, na coluna nova `campos`, **só os nomes** dos campos
   alterados, nunca os valores. Edição sem mudança não grava nada e devolve lista vazia.
9. **Robô:**
   - execução `pendente` ou `rodando` em qualquer par do pedido bloqueia a edição: 409
     `robo_em_execucao`. A trava é a linha do par (`FOR UPDATE`), a mesma que
     `cadastro_disparar_robo` usa, então edição e disparo se serializam;
   - prévia pronta fica inválida: o snapshot (`robo_snapshot`) inclui o pedido e os bancários,
     então `dados_sha256` muda e `robo_motivo_finalizar` devolve `hash_divergente` na
     confirmação. Nada novo no robô; um teste prova isso.

## Modelo de dados
| Tabela | Campo | Tipo | Nulo? | Observação (FK, índice, RLS) |
|---|---|---|---|---|
| auditoria_cadastro | campos | text[] | sim | nomes dos campos alterados; sem valores |
| auditoria_cadastro | acao (CHECK) | text | não | + `editar_pedido`, `editar_bancarios` |

Funções novas (`SECURITY DEFINER`, `search_path` fixo, EXECUTE só para `crm_app`), no padrão de
`cadastro_mudar_status`: exigem tenant, usuário da sessão e papel gestor ou administrativo
(senão `42501`); pedido fora do tenant é `P0002`.
- `cadastro_editar_pedido(p_pedido uuid, p_dados jsonb) RETURNS text[]`;
- `cadastro_editar_bancarios(p_pedido uuid, p_dados jsonb) RETURNS text[]`;
- `cadastro_bancarios_mascarados(p_pedido uuid)` → linha mascarada (ou nenhuma).
Falha de validação sai como `P0001 'pedido_invalido'` com `DETAIL` = nome do campo, nunca o
valor; robô em execução sai como `P0001 'robo_em_execucao'`.

Migração `0033`; reversível: o downgrade recusa se houver auditoria das ações novas (salvo
`CRM_PERMITIR_DOWNGRADE_COM_DADOS=1`), apaga essas linhas, remove as funções e a coluna e volta
o CHECK da 0031.

## Contrato da API
| Método | Rota | Permissão | Request (schema) | Response (schema) | Erros |
|---|---|---|---|---|---|
| PATCH | /cadastros/pedidos/{id} | gestor, administrativo | `EditarPedido` (parcial, sem extras) | `PedidoEditado` `{campos_alterados: string[]}` | 403, 404, 409 `robo_em_execucao`, 422 `{campo}` |
| PUT | /cadastros/pedidos/{id}/bancarios | gestor, administrativo | `EditarBancarios` (6 campos) | `PedidoEditado` | 403, 404, 409 `robo_em_execucao`, 422 `{campo}` |
| GET | /cadastros/pedidos/{id}/bancarios/mascarados | gestor, administrativo | — | `Bancarios` mascarado ou `null` | 403, 404 |
| GET | /cadastros/cep/{cep} | gestor, administrativo | — | `CepSaida` | 403, 404 `cep_nao_encontrado`, 503 |

## Telas
- Pedido (`CadastroPedidoPage`): botão **Editar dados** ao lado de "Ver dados bancários", só
  para gestor e administrativo. Abre um modal (`ModalDialog`) com 3 blocos:
  - **Endereço:** CEP (ao completar 8 dígitos busca e preenche logradouro, bairro, cidade e
    UF sem apagar número e complemento), logradouro, número, complemento, bairro, cidade, UF;
  - **Contato e empresa:** contato, e-mail, telefone, WhatsApp, SUSEP, inscrição municipal,
    Simples, alíquota do ISS (só com Simples = sim);
  - **Banco:** os dados atuais mascarados e a caixa "Trocar dados bancários"; marcada, pede
    banco, agência, conta e dígito, ou tipo e chave PIX.
- CNPJ e razão social aparecem só para leitura.
- Salvar envia o PATCH (só os campos mudados) e, se marcado, o PUT; erro 422 marca o campo
  e mostra a mensagem; 409 explica que o robô está rodando. Ao salvar, recarrega o pedido.

## Casos de borda
- Corpo com `cnpj`/`razao_social` → 422, nada muda.
- Edição sem mudança real → 200 com `campos_alterados: []`, sem auditoria.
- `aliquota_iss` com `simples` diferente de sim (após a edição) → 422 `aliquota_iss`.
- Pedido sem bancários (importado) → mascarados `null`; o PUT cria o registro.
- Pedido de outro tenant → 404, igual a inexistente.
- Prévia pronta e edição → confirmação recusada com `hash_divergente`; é preciso preparar de
  novo.

## Permissões
- Ler/editar: gestor e administrativo do tenant (funções `SECURITY DEFINER` checam papel e
  tenant; RLS isola os demais acessos). Comercial e corretor: 403.

## Dados pessoais envolvidos
- E-mail, telefone, WhatsApp, contato, endereço e dados bancários da corretora. Finalidade:
  completar o cadastro nas seguradoras. Acesso: gestor e administrativo.
- Logs e respostas de erro nunca trazem valores (422 só com o nome do campo; o DETAIL do
  PostgreSQL não é repassado). A auditoria guarda só nomes de campos.
- Dados reais nunca entram no repositório, em fixtures ou em prompts.

## Fonte de dados
- CEP: ViaCEP/BrasilAPI pela consulta já existente do portal (017f). Testes usam dublê.

## Critérios de aceite
- **Dado** um administrativo **quando** envia PATCH com CEP, número e e-mail válidos **então**
  recebe 200, os campos mudam e a auditoria `editar_pedido` lista só os nomes.
- **Dado** comercial ou corretor **quando** envia PATCH ou PUT **então** recebe 403.
- **Dado** PATCH com `cnpj` ou `razao_social` **então** 422 e nada muda.
- **Dado** e-mail, telefone, UF, CEP ou ISS inválidos **então** 422 `{campo}`.
- **Dado** gestor de outro tenant **então** 404 e o pedido não muda.
- **Dado** execução do robô `pendente` ou `rodando` **então** 409 `robo_em_execucao`.
- **Dado** prévia pronta **quando** o pedido é editado **então** confirmar o envio dá
  `hash_divergente`.
- **Dado** o modal **quando** o usuário salva **então** o pedido é recarregado.

## Fora do escopo
- Editar CNPJ, razão social, multicálculo, foco, produção anual e documentos.
- Histórico de valores anteriores (a auditoria guarda só nomes).
