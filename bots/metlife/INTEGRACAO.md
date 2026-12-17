# MetLife dentro do CRM

O pacote importado de `lucas-favero027/bot-metlife` está em `bots/metlife`. A origem exata está em `origem.json`; os módulos Python foram preservados. A documentação importada descreve também operações CLI e contratos futuros; prevalece a spec 040 para o que esta integração oferece no CRM.

O backend instala a dependência local por `uv sync --locked`. Os scripts de atualização local e staging arquivam o pacote junto ao backend. Antes do primeiro deploy, reinstalar as cópias dos scripts de atualização (local e staging); cópias antigas só transportam Zurich e não incluem a nova dependência. Não há serviço MetLife instalado ou iniciado automaticamente.

Gestor e administrativo encontram **Conferir dados MetLife** no par MetLife da página do pedido. A API usa a sessão e `consultas.detalhe` sob RLS, mapeia campos comuns e chama a validação do bot. Retorna nomes de campos e pendências, sem valores pessoais e sem alterar status. O hash `versao_fonte` identifica o pedido lido; não aprova cadastro ou upload.

## Limites atuais

Homologação não executada. Ainda faltam coleta/persistência dos complementos MetLife, qualificação e PEP dos controladores, ligação da fila/worker, armazenamento privado e exposição no CRM das etapas de PDF, assinatura, manifesto documental e acompanhamento. O pacote contém esses mecanismos, mas a tela atual só expõe a conferência parcial. Nenhuma chave ou flag da API libera envio real.

Próxima tarefa: completar o runtime do CRM e o contrato dos campos específicos; depois homologar um caso autorizado seguindo `docs/homologacao.md`, registrando evidências privadas. Não repetir operações indeterminadas. Não mesclar ou implantar esta branch automaticamente.

## Verificar

No backend: `uv sync --locked`, `uv run ruff check .`, `uv run mypy .`, `uv run pytest -q` com PostgreSQL de teste e papéis do CRM. Em Windows usar `-o timeout_method=thread` e `mypy --platform linux` para os módulos POSIX existentes.

Nesta pasta: `uv sync --locked`, `uv run playwright install chromium`, `uv run pytest -q`, `uv build --wheel`. Só portais simulados e dados fictícios. O CI obrigatório do CRM executa também essa suíte. Nenhuma homologação real ocorre no CI.
