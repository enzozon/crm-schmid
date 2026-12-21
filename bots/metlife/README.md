# Bot MetLife

Bot Python de cadastro PJ com prévia, diário durável, geração e recuperação de PDF, preparado para futura integração ao CRM Schmid.

## Executar

Instale Python >=3.12 e uv. Na raiz:

```powershell
uv sync --locked
uv run playwright install chromium
uv run python -m metlife_bot.cli diagnosticar
uv run python -m metlife_bot.cli validar caminho/privado/snapshot.json
uv run python -m metlife_bot.cli preparar caminho/privado/snapshot.json --url-local http://127.0.0.1:8000/
```

O segundo comando exige um simulador HTML local com os IDs documentados em src/metlife_bot/seletores.py e #linkPJ. Os testes incluem servidor fictício completo para os cenários exercitados.

Snapshot: schema_version=1, tenant_id/par_id/pedido_id (UUID), versao, aceite_metlife explícito, dados_pj (IDs → texto/bool), controladores (nome, cpf, qualificacao, pep e esclarecimento se PEP), documentos (id, sha256, situacao), config.requisitos (campos adicionais). Referência: tests/test_snapshot.py, somente dados fictícios.

A saída do comando contém situação, hash e quantidade; dados pessoais e conteúdo do formulário ficam fora dos logs. Arquivos reais e artefatos devem ficar em diretório privado fora do Git.

## Entrega

- Validação estrutural, consentimento, até quatro controladores, PEP explícito, condicionais e requisitos configurados.
- Hash de dados, identidade, versão, config, aceite e metadados documentais.
- Preenchimento e releitura Playwright, incluindo selects com value vazio.
- Bloqueio de rede para escritas e destinos fora do documento local.
- Geração com hash aprovado, intenção SQLite antes do POST e captura durável do protocolo.
- Impressão PDF em Chromium e retomada do PDF sem repetir cadastro.
- Conferência humana auditada das assinaturas, ligada aos PDFs original e assinado.
- Validação de integridade documental e requisitos condicionais.
- Rascunho local do e-mail de provisionamento, sem envio automático.
- Upload com reconferência, lote imutável, intenção durável e proteção contra duplicação.
- Consulta pontual com histórico privado, sem concluir cadastro por inferência.

Para os comandos de geração, limites e homologação do adaptador real, leia
[Geração de formulário e PDF](docs/geracao-formulario-pdf.md).
O envio real está desligado por padrão; os testes usam exclusivamente servidor fictício local.

Para confirmar/revogar assinaturas, conferir documentos e criar o rascunho, leia
[Assinaturas, documentos e provisionamento](docs/assinaturas-documentos-provisionamento.md).

Para preparar/aprovar o lote, enviar anexos e consultar as fases do cadastro, leia
[Envio e acompanhamento](docs/envio-acompanhamento.md). Envio e consulta reais têm
interruptores separados e dependem de homologação operacional.

Para preparar o ambiente, executar o ensaio completo e registrar as evidências, leia
[Homologação](docs/homologacao.md). O ensaio reproduzível usa apenas portais e dados fictícios:

```powershell
uv run python scripts/ensaio_local.py
```

Os contratos Python da futura integração estão em
[Integração CRM planejada](docs/integracao-crm-planejada.md).
Eles não incluem transporte autenticado ou mudanças no CRM de produção.

A validação é técnica e configurável; não substitui homologação dos requisitos MetLife nem validação cadastral de documentos. Leia docs/integracao-crm.md e o plano para as fases seguintes.

## Verificação

```powershell
uv run ruff check .
uv run ruff format --check .
uv run pytest -q
```

Especificação e decisões de projeto: `docs/specs/040-robo-metlife.md`, na raiz do CRM.
