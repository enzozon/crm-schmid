# MetLife no runtime do CRM

Pacote canônico em `bots/metlife`, origem fixada em `origem.json`. A continuação da spec 040 conecta o worker Python `app.robos.metlife_worker`, as rotas autenticadas e os controles da página do pedido. A homologação continua pendente. Nenhum serviço foi instalado ou iniciado por esta PR.

## Antes de executar

1. Reinstalar as cópias dos scripts de atualização local/staging: elas precisam transportar `bots/metlife` junto ao backend. Fazer backup privado dos dados e artefatos.
2. Aplicar a migração 0069 com `crm_owner`, e instalar o backend com `uv sync --locked`. A aplicação web continua em `crm_app`, nunca no papel dono. O worker segue o papel operador já usado pelos demais bots; não expor esse papel na API.
3. O serviço opcional `deploy/local/crm-robo-metlife.service` não entra no instalador por padrão. Copiar com a substituição de `@RAIZ@` usada no deploy, fornecer o ambiente privado do worker e iniciar somente quando a equipe quiser preparar pedidos no CRM.
4. Testar primeiro com banco isolado, documentos fictícios e sem transporte externo. CLI: no backend, `uv run python -m app.robos.metlife_worker --uma-vez`; contínuo: `--intervalo 30`. O worker não instala ou abre Chromium no fluxo normal desta etapa.

## Operação

Na página do pedido, gestor e administrativo usam **Preparar MetLife na fila**. O serviço precisa ter batido nos últimos cinco minutos e o par estar pronto para envio. A fila, a lease e a conclusão do preparo reutilizam a implementação comum; o painel dos robôs mostra MetLife e sua fila.

O gestor salva dados específicos (com versão otimista), controladores e PEP declarados. Campos comuns e aceite continuam no pedido. O resumo de sócios não é convertido automaticamente em controlador. Complementos pessoais têm leitura auditada e não são expostos ao administrativo.

Os anexos internos oferecem tipos MetLife, incluindo formulário assinado, endereço, alteração e declarações sindicais. A classificação é conferida com o metadado do próprio anexo. A validação baixa somente PDFs aprovados do mesmo tenant/pedido e confere MIME, tamanho, SHA e estrutura. Titularidade bancária é atestação explícita do gestor; o bot não extrai nem autentica o conteúdo do comprovante.

A fila de ações locais permite validar documentos, confirmar ou revogar a conferência manual de todos os signatários e criar o rascunho de provisionamento com o e-mail da conta solicitante como remetente. O destinatário vem de `valores_fixos.destinatario_provisionamento` na configuração da MetLife; sem ele, a ação termina bloqueada com a pendência. O rascunho nunca é enviado. Assinatura e rascunho exigem formulário original confirmado e snapshot congelado; na instalação atual, um cadastro novo ainda não terá esse original porque a geração real está bloqueada. A interface registra a pendência.

Downloads protegidos de rascunho/PDF são exclusivos do gestor, auditados, sem cache e com conferência de hash/tamanho e da versão atual da fonte. Rascunhos antigos após edição precisam ser gerados novamente. A interface nunca recebe caminho de armazenamento. Uma ação ativa por par; alterações do pedido/anexos que entram no snapshot da MetLife ficam bloqueadas durante a ação; promoção à carteira, link do portal e expurgo passam. No portal público, a edição responde 503 `repetir`. Cancelar só funciona enquanto pendente. Ações com lease perdida terminam em erro e exigem conferência, sem repetição automática. Ação pendente há mais de 24 horas ou com lease vencida é encerrada na primeira edição do pedido ou no expurgo. O worker mantém a linha travada durante o processamento e conclui com o mesmo token.

## Limites da homologação

Gerar formulário/PDF, enviar documentos e consultar o portal permanecem desabilitados na UI, API, gatilhos e worker, inclusive se uma flag de configuração for adulterada. O executor chama as operações do pacote somente quando recebe adaptadores injetados pelo código de testes; o worker instalado nunca fornece transportes. A suíte usa portal falso e PDF fictício, sem registro na seguradora. Uma liberação futura exige migração e implementação de transporte homologado; alterar uma variável não libera o portal.

O perfil documental continua `homologado=false`; confirmação humana de assinatura não representa validação criptográfica. Campos de emissão, faixas financeiras, contratos de resposta do portal e documentos sindicais ainda precisam de homologação operacional. Não produzir protocolo manualmente nem importar um PDF como se tivesse sido gerado pelo bot.

## Dados privados, expurgo e rollback

`$CRM_RAIZ/metlife/<tenant UUID>/<par UUID>` guarda diário SQLite, snapshot original congelado e artefatos. Pastas privadas 0700 e serviço com UMask 0077; em Windows usar ACL restrita se esse ambiente for usado operacionalmente. Web e worker precisam de armazenamento privado compartilhado somente quando a API oferecer downloads, nunca de pasta pública.

O expurgo (`python -m app.cadastros.expurgo`) e o worker removem complementos e a pasta privada, sem ação ativa, quando o par está encerrado há 12 meses ou abandonado há 6, ou quando o pedido já possui marca de expurgo de documentos ou sócios. O expurgo não depende do worker ligado. RLS e as rotas recusam o par expurgado. Metadados de auditoria/ações permanecem sem conteúdo pessoal. Faça backup privado coerente de banco e diretório; nunca copiar os artefatos para Git ou logs.

A descida da 0069 funciona sem dados MetLife. Com complementos, ações, auditoria, execuções ou telemetria, ela recusa para preservar evidências. Para rollback operacional, parar o serviço e usar código compatível com a 0069; não forçar downgrade nem apagar evidências.

## Verificação

CI obrigatório: migrações sobe/desce/sobe, RLS entre tenants, testes do CRM e pacote, lint/types, frontend e gitleaks. No Windows, a suíte local do backend usa `-o timeout_method=thread`, e o mypy usa `--platform linux` pelos módulos POSIX já existentes. Homologação real segue `docs/homologacao.md` em tarefa posterior e com caso autorizado.
