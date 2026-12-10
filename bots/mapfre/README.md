# Bot MAPFRE da Schmid

Remetente definido pelo responsável do projeto em 10/12/2026: **hevelyn@tschmid.com.br**. A mensagem de demonstração já usa esse From. O destinatário de demonstração é mapfre@example.invalid e o provedor grava em SQLite. O endereço de remetente, por si só, não concede autenticação na caixa.

## Começar pelo Windows

Na pasta bots/mapfre, crie um ambiente Python 3.12 ou superior e instale a dependência.

```powershell
py -3 -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt
.venv/Scripts/Activate.ps1
```

Depois dê dois cliques em **Iniciar Robo MAPFRE.bat**. O inicializador procura primeiro .venv e depois o Python do sistema. As cinco opções são envio normal, timeout com aceite, timeout sem aceite, testes e prévia do e-mail. A tecla 0 encerra. Cada rodada usa uma pasta nova em demonstracoes. No Linux, use python3 e .venv/bin/python nos comandos equivalentes.

```powershell
.venv/Scripts/python -B -m unittest discover -v
.venv/Scripts/python -B webhook_mapfre.py --caixa normal.sqlite3
.venv/Scripts/python -B webhook_mapfre.py --caixa com-aceite.sqlite3 --timeout-provedor
.venv/Scripts/python -B webhook_mapfre.py --caixa sem-aceite.sqlite3 --timeout-sem-aceite
```

## Catálogo para o Enzo

| Arquivo | Responsabilidade |
|---|---|
| bot_mapfre.py | Sete campos, quatro PDFs, From definido, validação com pypdf, caixa SQLite, API HTTP fictícia e reconciliação local. |
| webhook_mapfre.py | Servidor local do webhook, emissão do evento e cenários de reentrega e timeout. |
| contrato_crm.py | Contrato tipado de leitura do CRM e preparação sem efeitos externos. Confere tenant, par, autorização, duplicidade, versão, documentos e dados explícitos do sócio. |
| test_bot_mapfre.py | Conteúdo da mensagem, download, status, idempotência e retorno ao CRM fictício. |
| test_webhook_mapfre.py | Eventos, contratos inválidos, indisponibilidade do banco, PDFs ilegíveis, timeouts e reconciliação. |
| test_queda_reconciliacao.py | Quedas reais de processos antes do POST e após a gravação remota, com reinício dos mesmos bancos. |
| test_contrato_crm.py | Adaptador substituível, identidade, bloqueios, hashes, leitura de PDF e alteração da versão durante o preparo. |
| INTEGRACAO.md | Contratos atuais do CRM, mapeamentos e trabalho restante para homologação. |
| AUDITORIA.md | Achados, correções e limites da validação. |
| pyproject.toml / requirements.txt | Python e dependência independente do backend. |

## Preparar uma tarefa com o adaptador

O Enzo implementa LeituraCRM.consultar_par e LeituraCRM.baixar_documento com autenticação e escopo de tenant. preparar_pedido(crm, tenant_id, par_id) devolve PedidoPreparado. pedido contém os sete campos e PDFs já verificados, versao representa o snapshot e chave_idempotencia inclui tenant e par. O resultado pode ser encaminhado ao futuro executor de envio.

Os contratos da demonstração por HTTP são locais. A ponte com o serviço real usa o contrato tipado em contrato_crm.py. O adaptador de autenticação, a reserva atômica e o transporte corporativo dependem dos acordos em INTEGRACAO.md. As credenciais devem ser fornecidas pelo ambiente de execução homologado.

## Verificação de desenvolvimento

```powershell
py -m pip install ruff mypy
py -m ruff check .
py -m ruff format --check .
py -m mypy --config-file pyproject.toml contrato_crm.py
py -B -m unittest discover -v
```

O módulo tipado de preparação é o alvo do mypy estrito. A demonstração histórica tem tipagem parcial. Os testes de PDFs danificados podem produzir avisos de leitura do pypdf antes de o bot devolver o bloqueio.
