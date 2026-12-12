# Auditoria da preparação MAPFRE

Revisão do protótipo e dos contratos do CRM sobre 4c3e858f71d4c1b38d55d96542f212841e9da67b. A revisão de código foi realizada por leitura e por testes locais com fixtures fictícias.

| Grau | Situação |
|---|---|
| P4 | Reentregas e concorrência da caixa local preservam um aceite por par. Os testes cobrem os dois desfechos de timeout e reinício real de processos. |
| P3 | Preparação da mensagem, quatro PDFs, retorno ao CRM fictício e inicializador Windows funcionam no ambiente exercitado. |
| P2 corrigida | Queda entre liberação local e confirmação do CRM retoma pelo webhook. Contrato CRM incompleto agora devolve erro estruturado, e indisponibilidade SQLite retorna 503. |
| P1 corrigida | PDFs truncados são recusados por leitura estrita das páginas. A preparação tipada confere também tamanho e SHA-256, versão e identidade do tenant. |
| P0 | Nenhuma identificada nos cenários locais verificados. |

## Limites operacionais documentados

A exclusão do simulador é a restrição SQLite por par em uma única caixa compartilhada. Caixas independentes exigem reserva atômica e idempotência no serviço/provedor real. A intenção durável antes de operações externas e a evidência de reconciliação devem fazer parte desse executor.

A revalidação de snapshot reduz o risco de dados mistos durante o preparo. Entre o fim da preparação e o envio real, o executor deve reservar a versão esperada no CRM. O preparo tipado retorna essa versão e uma chave com tenant e par.

A saúde dos robôs, autenticação de máquina e a fila durável de reconciliação dependem da integração descrita em INTEGRACAO.md. A validação pypdf é estrutural. A seleção do sócio, o conteúdo do formulário oficial e a aprovação comercial precisam de dados concretos e revisão da equipe.

## Evidência local

Foram executados 26 testes com Python 3.15.2. O lint e o formatador Ruff passaram. O mypy estrito passou no novo módulo contrato_crm.py. O menu Windows foi exercitado com ambiente virtual local e todos os cenários.

As migrações e a suíte do backend usam infraestrutura própria e permanecem fora do conjunto de arquivos alterados. A preparação desta branch usa exclusivamente bancos SQLite fictícios do módulo. O workflow específico do módulo permite repetir lint, tipos e testes em uma revisão futura por pull request.
