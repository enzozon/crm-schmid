# Spec 017g — Cadastro nas seguradoras: upload de documentos, link interno e expurgo (F2b3)

- **Status:** implementada (detalha a spec 017, aprovada no PORTÃO 1 em 2026-12-07)
- **Issue:** #133
- **Tamanho (/maestro):** crítica (upload em endpoint público, documentos com dados pessoais,
  migração, backup)
- **Autor / data:** executor (Claude) — 2026-12-08
- **Depende de:** 017a (`pedido_documentos`, `auditoria_cadastro`), 017e (ingresso, Turnstile,
  limites), 017f (token "completar", união dos requisitos)

## Objetivo
O corretor envia, no passo de documentos de `/cadastro` e de `/cadastro/completar`, cada
documento exigido pelas seguradoras escolhidas. Os arquivos ficam num diretório privado do
notebook, entram num backup cifrado próprio e saem do CRM só por link interno de 5 minutos,
auditado. Pedidos abandonados perdem os documentos em 6 meses (D9).

## Regras de negócio
1. **Abordagem D (017):** diretório privado fora do `www`, `$CRM_RAIZ/uploads/<tenant>/<uuid>`
   (diretórios `0700`, arquivos `0600`), nome aleatório (UUID v4), sem extensão nem nome original.
   `CRM_RAIZ` é a mesma variável do `deploy/local/comum.sh` (padrão `~/.local/state/crm`).
2. **Escopo do envio:** o token do pedido (o mesmo do link "completar", 017f regra 5) vai no
   cabeçalho `X-Completar-Token`. Só vale token não expirado nem revogado. O `tipo` precisa estar na
   união de `requisitos.documentos` das seguradoras do pedido (017f regra 6).
3. **Turnstile** com action `documento`, validado antes de ler o corpo. Cada arquivo gasta um
   token (uso único).
4. **Limites e cotas** (cada um recusa sem gravar nada):
   - por arquivo: até **10 MB** (`Content-Length` obrigatório; a leitura em streaming corta no
     primeiro byte acima → 413);
   - prazo total de leitura: 120 segundos → 408;
   - por pedido e tipo: até o `max` da união; por pedido: até 20 arquivos e 60 MB;
   - por IP e global: janela por minuto, como as demais rotas públicas;
   - disco: reserva por processo para envios concorrentes, com margem de 1 GB; falta de
     espaço retorna 503 `sem_espaco`.
5. **Tipo real pelos bytes:** só PDF (`%PDF-`), JPEG (`FF D8 FF`) e PNG (assinatura de 8 bytes).
   A extensão declarada (`pdf`, `jpg`, `jpeg`, `png`) precisa bater com o tipo real; um `.pdf`
   com conteúdo PNG, ou qualquer outro conteúdo, é **422** `{campo: "arquivo"}`.
6. **Quarentena:** o corpo é gravado em `uploads/<tenant>/.quarentena/<uuid>` enquanto chega, com
   SHA-256 calculado no caminho. Só depois de validado (tamanho, tipo, cota) ele é renomeado para
   `uploads/<tenant>/<uuid>` e registrado. Falha em qualquer etapa apaga o arquivo.
7. **Banco e disco reconciliados:** o registro é feito por `publico_registrar_documento`
   (`SECURITY DEFINER`) em uma transação após a leitura do corpo. A preparação devolve a
   conexão ao pool antes do streaming. O registro revalida o token com `clock_timestamp()`,
   o tipo e as cotas sob a mesma trava por identidade do complemento. Se o banco recusar,
   o arquivo é apagado. Um arquivo sem linha (queda entre o rename e o commit) é removido pelo
   expurgo.
8. **Leitura interna (D4):** só gestor e administrativo. O comercial recebe 403. O link:
   - é gerado por `POST /api/cadastros/documentos/{id}/link`, vale **5 minutos**, é de **uso
     único** e fica preso ao usuário e à sessão que o gerou. O Caddy mascara a URI no log;
   - ao ser usado, `cadastro_ler_documento` grava `ler_documento` em `auditoria_cadastro` antes de
     entregar o arquivo;
   - a resposta sai com `Content-Disposition: attachment`, `X-Content-Type-Options: nosniff`,
     `Cache-Control: no-store` e o MIME real conferido no envio.
9. **Expurgo (regra 16, D9):** `uv run python -m app.cadastros.expurgo` (operador, `crm_owner`),
   idempotente. Apaga as linhas com `excluir_em <= now()` e as de **pedido abandonado** (nenhum par
   fora de `pendente`/`documentacao_incompleta`) sem mudança há 6 meses; depois apaga os arquivos.
   Também remove arquivos sem linha e restos da quarentena com mais de 1 hora.
10. **Backup cifrado próprio:** `backup.sh` gera, além do dump, `AAAA-MM-DD.uploads.tar.age`
    (tar de `uploads/`, sem quarentena, cifrado com a mesma chave pública age). `restaurar.sh --uploads` restaura
    num diretório novo. Depois de restaurar um backup, rodar o expurgo de novo (regra 16).
11. **Cópia externa dos documentos (#525), opcional e desligada por padrão:**
    - **o que vai:** só o `AAAA-MM-DD.uploads.tar.age` do dia, para uma pasta do Google Drive para
      computador. As provas da Justos (spec 053) não saem do notebook;
    - **ligar e desligar:** existir ou não o arquivo
      `~/.config/crm/backup-documentos-destino-windows`, com o caminho Windows da pasta. É separado
      da configuração do dump: ter a do dump não envia documento algum. Desligar não apaga o que já
      foi enviado; isso é manual (README-local.md);
    - **cifra:** só sai arquivo com o cabeçalho `age-encryption.org/v1`; a chave privada nunca vai
      para o Drive;
    - **integridade:** a cópia entra como `.parcial`, tem tamanho e SHA-256 comparados com o original
      e só então é renomeada. Se a cópia ou a conferência falhar, o `.parcial` é apagado. Se só a
      troca de nome falhar, ele fica, já conferido, até a próxima cópia que der certo. Nos dois
      casos as cópias de outros dias ficam;
    - **retenção:** 7 cópias, igual à local, para o prazo de exclusão valer também fora. Depois de a
      cópia nova ser conferida, ela e as 6 mais novas ficam e saem as excedentes e os `.parcial` esquecidos, só com o padrão exato
      de nome. A lixeira do Drive ainda guarda o que foi apagado por até 30 dias;
    - **falha:** não impede o backup local nem a cópia do dump; o serviço termina com erro. O log não
      mostra o caminho do destino nem nome de arquivo de cliente.

## Modelo de dados
| Tabela | Campo | Tipo | Nulo? | Observação |
|---|---|---|---|---|
| `pedido_documentos` (0017) | `storage_chave` | text | não | `<tenant>/<uuid>`; o tenant confere com o do pedido |
| | `mime` | text | não | `application/pdf`, `image/jpeg` ou `image/png` (pelos bytes) |
| | `situacao` | text | não | `ok` ao registrar (a quarentena é o arquivo, antes da linha) |

Migração 0022 (`down_revision` 0021): `publico_documento_preparar(bytea, text)`,
`publico_registrar_documento(bytea, text, text, text, bigint, bytea)`,
`publico_completar_documentos(bytea)`, `cadastro_documento_tipos(uuid, uuid)`,
`cadastro_ler_documento(uuid)` e `cadastro_expurgar_documentos(integer)`. `EXECUTE` revogado de
`PUBLIC`; as funções `publico_*` só para `crm_publico`;
`cadastro_ler_documento` só para `crm_app`; o expurgo só para o dono (`crm_owner`). Reversível:
o down apaga as funções adicionadas.

## Contrato da API
| Método | Rota | Permissão | Request | Response | Erros |
|---|---|---|---|---|---|
| POST | `/api/publico/documentos?tipo=&extensao=` | token + Turnstile | corpo bruto (o arquivo) | 201 `{id}` | 403, 408, 413, 422 `{campo}`, 429, 503 |
| POST | `/api/publico/completar/ler` | token | `{token}` | `{expira_em, documentos: [{tipo, max}]}` | 403, 413, 422, 429 |
| POST | `/api/cadastros/documentos/{id}/link` | gestor, administrativo | — | `{caminho, expira_em_segundos}` | 403, 404 |
| GET | `/api/cadastros/documentos/baixar/{token}` | mesma sessão e usuário | — | o arquivo (anexo) | 403, 404 |

`campo` do 422 público: `token`, `tipo`, `extensao`, `arquivo` ou `cota`. Nenhuma resposta ecoa
nome, conteúdo ou hash do arquivo.

## Telas
- Portal, passo de documentos de `/cadastro` (depois do envio do pedido, com o token recebido) e
  de `/cadastro/completar`: um campo por documento exigido, barra de progresso por arquivo,
  mensagens claras de tipo e de tamanho (checadas antes de enviar e confirmadas pelo servidor).
  O arquivo não é guardado no navegador além do envio (sem `localStorage`/IndexedDB).

## Casos de borda
- `.pdf` com conteúdo PNG, ou executável renomeado → 422 `arquivo`, nada gravado.
- 10 MB + 1 byte, ou sem `Content-Length` → 413, nada gravado.
- Cota do tipo ou do pedido estourada → 422 `cota`, nada gravado.
- Disco com menos de 1 GB livre → 503 `sem_espaco`.
- Link interno usado duas vezes, depois de 5 min, por outro usuário ou outra sessão → 404.
- Linha sem arquivo (disco perdido) → 404 no download.

## Permissões
- Público: só as duas `publico_*` pelo `crm_publico`; o tenant vem de `portal_inquilino`.
- Interno: gestor e administrativo leem (auditado); comercial não vê documentos (D4).
- Expurgo: só o operador (`crm_owner`).

## Dados pessoais envolvidos
- Os documentos trazem CPF/RG, dados de sócios e do responsável técnico. Nunca vão para log nem
  para prompt. O log não registra nome de arquivo (a rota não recebe o nome original).
- Retenção: 12 meses após o último par final (`excluir_em`) ou 6 meses de abandono (D9).

## Critérios de aceite
- **Dado** um `.pdf` com conteúdo PNG **quando** enviado **então** recebe 422 e nada é gravado.
- **Dado** um arquivo de 10 MB + 1 byte **quando** enviado **então** recebe 413 e nada é gravado.
- **Dado** a cota do tipo cheia **quando** outro arquivo do tipo chega **então** recebe 422 `cota`.
- **Dado** um comercial **quando** pede o link **então** recebe 403.
- **Dado** um link com mais de 5 minutos ou já usado **quando** acessado **então** recebe 404.
- **Dado** um pedido abandonado há mais de 6 meses **quando** o expurgo roda **então** linhas e
  arquivos somem, e rodar de novo não muda nada.
- **Dado** um backup dos uploads **quando** restaurado num diretório novo **então** os arquivos são
  idênticos aos originais.
- **Dado** que só a configuração do dump existe **quando** o backup roda **então** nenhum documento sai.
- **Dado** um arquivo sem cifra ou uma cópia que não confere **quando** o backup roda **então** nada fica
  pela metade no destino, as cópias antigas permanecem e o serviço termina com erro.

## Desvios e pendências
- O `main.py` (corte de 8 KB no `/publico`) e o `Caddyfile` (16 KB) precisam liberar só
  `/publico/documentos` para o streaming de 10 MB; ficam fora da lista da tarefa e vão num commit
  separado. O CORS do portal (`main.py`) também passa a liberar o cabeçalho `X-Completar-Token`.
- A cópia dos documentos para o Google Drive (regra 11) só começa quando o dono criar a configuração.
- Os links internos ficam em memória (1 processo uvicorn), como os limites da 017e.
- A tela interna com o botão de download e o cálculo de `excluir_em` (12 meses após o último par
  final) ficam para a fase que mexer no detalhe do pedido.

## Fora do escopo
- Extração por IA (F3), antivírus, limpeza de metadados dos arquivos.
