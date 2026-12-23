# APIs do CRM
> resumo: Referência das rotas internas, do portal do corretor e do cadastro público.

## Endereços e acesso

- `https://crm.tschmid.com.br/api/*` atende o CRM e o portal do corretor, atrás do Cloudflare Access. O aplicativo também verifica a própria sessão nas rotas protegidas.
- `https://hero-api.tschmid.com.br/api/publico/*` atende o formulário público. Essas rotas aplicam limites de frequência. Os POSTs exigem o cabeçalho `Origin` com uma das origens do portal: `https://tschmid.com.br` (canônica, usada nos links enviados às corretoras), `https://www.tschmid.com.br` ou `https://hero.tschmid.com.br` (transição). Qualquer outra recebe 403 e fica sem CORS; o hostname do Turnstile precisa ser um desses três.
- Os títulos de cada rota usam o caminho do OpenAPI. Ao chamar o host correspondente, inclua o prefixo `/api`, como em `GET /api/auth/me`.

As mutações internas, inclusive login e aceite de convite, exigem a origem do frontend configurado e o cabeçalho `X-Requested-With: crm`. O servidor consulta `Referer` quando `Origin` está ausente.

O navegador recebe a sessão em `__Host-crm_sessao`. Quando o segundo fator é exigido, a senha abre um desafio de até dez minutos em `__Host-crm_2fa`. O aplicativo conclui a entrada com o código do autenticador ou, quando a etapa permite, um código de recuperação. A configuração da conta pode autorizar dispensa ou adiamento do segundo fator. Os cookies de produção têm os atributos `Secure`, `HttpOnly` e `SameSite=Lax`.

| Papel | Acesso típico |
| --- | --- |
| `gestor` | Administração de usuários e acesso às operações gerenciais do tenant. |
| `administrativo` | Operações internas de cadastro, carteira e produção permitidas para o papel. |
| `comercial` | Consultas e operações comerciais com as restrições de carteira da rota. |
| `corretor` | Portal da corretora vinculada ao acesso, sujeito ao aceite do termo vigente. |

O banco aplica segurança por linha (RLS). O tenant identifica a organização. Dentro da organização, as regras de carteira limitam quais registros comerciais ficam visíveis ou podem ser alterados. Em rotas que procuram um registro no escopo autorizado, um registro fora desse escopo pode receber o mesmo `404` que um registro inexistente.

## Erros

| Código | Significado e exemplo de corpo |
| --- | --- |
| `401` | Sessão ausente ou expirada, ou prova de identidade recusada. `{"detail":"Não autenticado"}` |
| `403` | Papel, origem ou verificação insuficiente. `{"detail":"Sem permissão"}` |
| `404` | Recurso inexistente ou fora do escopo. `{"detail":"Corretor não encontrado"}` |
| `409` | O estado atual impede a operação. `{"detail":"Conflito na produção"}` ou `{"codigo":"transicao_invalida"}` nas transições de cadastro. Ao pedir uma coleta que já está ativa, o corpo é a própria coleta. |
| `422` | Entrada interna inválida. `{"detail":[{"type":"missing","loc":["body","email"],"msg":"Campo obrigatório"}]}`. No público, a validação usa `{"detail":{"campo":"cnpj"}}`. Regras de negócio também podem devolver texto ou objeto em `detail`. |
| `429` | Limite atingido. `{"detail":"muitas_requisicoes"}` no público e `{"detail":"Muitas tentativas; tente mais tarde"}` na autenticação. O cabeçalho `Retry-After` informa a espera em segundos. |

## Turnstile e limites do público

Os limites abaixo são por minuto. O limite global conta as chamadas atendidas pela mesma instância do aplicativo. O Turnstile usa o cabeçalho `X-Turnstile-Token` com a ação indicada.

| Operação | Por IP | Por CNPJ | Global | Ação do Turnstile |
| --- | ---: | ---: | ---: | --- |
| CNPJ | 10 | 5 | 60 | `cnpj` |
| CEP | 10 | — | 60 | — |
| Requisitos | 60 | — | — | — |
| Eventos | 30 | — | 600 | — |
| Criar pedido | 5 | 3 | 30 | `pedido` |
| Ler complementação | 20 | — | — | — |
| Gravar complementação | 5 | — | 30 | `completar` |
| Enviar documento | 20 | — | 120 | `documento` |
| Criar rascunho | 5 | — | 60 | `rascunho` |
| Salvar rascunho | 30 | — | 600 | — |
| Ler rascunho | 20 | — | 300 | — |
| Descartar rascunho | 10 | — | 120 | — |
| Funil | 60 | — | 1200 | — |

Os POSTs públicos de JSON aceitam até 8 KiB. O envio de documentos trabalha com os bytes do arquivo e tem limite de 10 MiB.

## Paginação, datas e privacidade

A paginação começa na página 1. Dependendo da rota, `por_pagina` é ajustável ou fixo, e o retorno pode informar `total`, `tem_proxima` ou ambos conforme o contrato da operação. Datas seguem `AAAA-MM-DD`. Instantes usam data e hora ISO 8601 com fuso, por exemplo `2026-12-01T12:00:00-03:00`. A auditoria usa o fuso `America/Sao_Paulo` para os limites de filtros informados só como data. A competência mensal de produção usa o primeiro dia do mês.

Os exemplos são fictícios. As respostas aplicam mascaramento conforme o campo e o papel, como o documento na listagem de produção e os dados de contato e bancários na prévia do robô para o administrativo. A validação evita repetir valores de entrada. O acesso a informações bancárias e documentos segue os controles e registros de auditoria das respectivas rotas.

## Módulos

- [Autenticação](auth.md)
- [Usuários](usuarios.md)
- [Corretores](corretores.md)
- [Base de corretores](base-corretores.md)
- [Produção](producao.md)
- [Youse: produção mensal](producao-youse.md)
- [Alertas comerciais Bradesco](alertas.md)
- [Portal do corretor](portal.md)
- [Painel do gestor](painel.md)
- [Auditoria](auditoria.md)
- [Cadastros em seguradoras](cadastros.md)
- [Portal público](publico.md)
- [Disponibilidade](health.md)
