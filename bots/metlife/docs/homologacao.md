# Roteiro de homologação MetLife

Este roteiro prepara a validação operacional. O diagnóstico e o ensaio local não certificam o portal real, não conectam o CRM e não ativam envios. O bot ainda precisa de um caso autorizado e de conferência dos contratos reais da MetLife.

## 1. Preparar o ambiente

Usar Python 3.12 ou 3.13 e a revisão exata da PR. Na raiz:

```powershell
uv sync --locked
uv run playwright install chromium
uv run python -m metlife_bot.cli diagnosticar
uv run python scripts/ensaio_local.py
uv run pytest -q
uv build --wheel
```

Em Linux, instalar as dependências do Chromium com `uv run playwright install --with-deps chromium`.

diagnosticar apenas verifica versão mínima do Python, presença/versões das dependências e existência do executável Chromium, sem abrir navegador ou página. Não testa todas as APIs das bibliotecas nem dependências do sistema; o ensaio e a suíte completam essa verificação. runtime_pronto não significa portal homologado, credencial válida ou envio autorizado. O relatório não lê flags de outros processos.

O ensaio roda um teste integrado com portais fictícios em loopback, um banco temporário e dados inteiramente fictícios. Percorre geração/PDF, rascunho, ateste simulado de assinatura, lote, upload, consulta e repetição sem duplicação. A assinatura do ensaio é um ateste de teste, não uma assinatura digital real. Artefatos são temporários e ficam fora do Git.

A CI executa a suíte em Windows/Linux com Python 3.12/3.13, além de diagnóstico, lint, formatação e build. Registrar URL da execução e SHA do commit. Os servidores fictícios não reproduzem todas as validações, cookies, mudanças de layout ou respostas do portal.

## 2. Resolver as informações operacionais

Antes do primeiro caso real:
- Confirmar significado e fonte de órgão/país/data de emissão PJ. Fundação não substitui emissão.
- Conferir faixas de patrimônio/faturamento e payload form-urlencoded completo emitido pelo portal. Não derivar essas respostas de capital social ou produção anual.
- Definir todos os representantes/controladores, qualificação, PEP e esclarecimentos; conferir quem efetivamente assina.
- Homologar o perfil documental, opção sindical, documentos condicionais e modelo da declaração ainda não fornecido nesta conversa. O bot não decide isenção legal.
- Validar os cinco campos de anexos e a consolidação autorizada de contrato/alteração e declarações. O formulário assinado precisa manter seus bytes.
- Definir operador, remetente do rascunho, destinatário e processo corporativo de envio do provisionamento. Criar .eml não envia nada.
- Definir pasta privada, ACL, retenção e responsáveis por conciliar resultados incertos. SQLite é para um host, com um único diário compartilhado entre processos.

Revisar os detalhes em geracao-formulario-pdf.md, assinaturas-documentos-provisionamento.md e envio-acompanhamento.md. Um perfil homologado=true é uma declaração operacional da equipe, não evidência automática de aceite da seguradora.

## 3. Executar um único caso autorizado

Não usar protocolo fictício ou de terceiro no portal real. Separar o caso de homologação das bases de testes; não anexar dados ou documentos reais à issue/PR.

Copiar registro-homologacao.template.json para uma pasta privada e registrar commit, versão do perfil, IDs do caso, hashes e evidências nessa cópia. Manter o modelo versionado vazio. O registro é manual, não um interruptor de autorização.

| Fase | Verificação esperada |
|---|---|
| Prévia | Todos os campos conferidos, sem cadastro ou upload; hash aprovado corresponde ao snapshot |
| Geração | Uma CadastrarCorretor; intenção no diário antes da requisição; número retornado salvo |
| PDF | Número, razão social e CNPJ correspondem; PDF abre; hash registrado |
| Rascunho | Destinatário/remetente/corpo conferidos; envio continua sendo responsabilidade do operador |
| Assinatura | Todos os representantes atestados por operador identificado; PDF original e assinado vinculados |
| Lote | Requisitos aprovados; MIME/tamanho/hash e titular bancário conferidos; cinco buffers correspondem aos documentos |
| Upload | Identidade fixada; corpo multipart confere; uma UploadFiles; recibo é evidência verificável |
| Consulta | IdCorretor corresponde ao mesmo protocolo; fases/cores/observação arquivadas privadamente |
| Repetição | Geração/upload confirmados não são reenviados; não usar repetição para descobrir o que ocorreu num resultado incerto |

Enquanto `PORTAL_REAL_HOMOLOGADO` for `False` em `src/metlife_bot/portal.py`, a URL real é recusada com `homologacao_pendente` antes de abrir o navegador, mesmo com as flags abaixo; só uma PR posterior à homologação muda a constante.

Flags reais devem ser usadas apenas pelo operador no caso autorizado. Geração exige --envio-real-ativo, --confirmar-geracao, hash aprovado e o perfil operacional documentado. Upload exige --envio-real-ativo, --confirmar-envio-documentos e hash do lote. Acompanhamento usa seu próprio --consulta-real-ativa. O diagnóstico não configura nenhuma dessas flags.

## 4. Conferir os contratos do portal

A análise pública identificou nomes de páginas/endpoints e o envelope JSON usado pelo JavaScript. Não foi obtido recibo de um upload real.

O adaptador de upload exige resultado=Success e IdCorretor/NroAcesso/QuantidadeArquivos correspondentes. Se a resposta real for diferente, não afrouxar a validação para aceitar apenas HTTP 200 ou toast visual. Preservar evidência privada, registrar resultado indeterminado e adaptar o parser com fixture sanitizada e teste de regressão antes de continuar.

Se a identidade não vier com CNPJ, o bot confere a impressão pelo mesmo protocolo. Validar essa trajetória no caso autorizado. Campos, metadados e mensagens desconhecidos devem interromper a operação, não gerar valores presumidos.

Para levar respostas reais aos testes, remover dados pessoais/credenciais/IDs de cliente e substituir por valores fictícios coerentes. Nunca versionar corpo de requisição, PDF, screenshot ou trace real. Relatórios de observação também podem conter dados pessoais.

## 5. Tratar falhas sem duplicar o cadastro

| Ponto da falha | Tratamento |
|---|---|
| Antes da intenção | Operação abortada; resolver causa e preparar nova tentativa |
| Após a intenção, sem confirmação clara | Indeterminado; conciliar com evidência, sem repetição automática |
| Protocolo confirmado, PDF pendente | Reexecutar com snapshot original e mesmo diário para recuperar PDF |
| Hash/arquivo/perfil divergente | Repreparar e revisar; não usar hash de outra versão |
| Assinatura revogada/original alterado | Nova conferência humana antes de upload |
| Upload confirmado, lote diferente | Fluxo de substituição manual ainda não implementado |
| Consulta desconhecida | Revisão manual; não concluir por cor nem usar para liberar reenvio incerto |

Não apagar tabelas, recriar o diário, trocar tenant/par ou alterar SQL para contornar indeterminado. A conciliação operacional e sua futura tela/rota no CRM ainda precisam ser implementadas; até lá, caso incerto é bloqueio de continuidade.

## 6. Encerrar o ensaio

Marcar o resultado como aprovado, reprovado ou pendente, com referência privada das evidências e responsável. Aprovação de CI não substitui essa revisão. Não fazer release nem habilitar automação do CRM enquanto os contratos necessários não estiverem validados.

Entregar ao time CRM: commit homologado, perfil e versões, contratos sanitizados, resultados do caso, limitações conhecidas e plano em integracao-crm-planejada.md.
