# Envio de documentos e acompanhamento — T6

O upload e a consulta usam Python/Playwright. O envio real continua desligado por padrão. A etapa não envia o e-mail de provisionamento, não agenda consultas e não altera status no CRM automaticamente.

## Preparação do lote

A preparação reconfere T5 (identidade, protocolo, original, assinaturas, aprovação, MIME, tamanho, hashes, banco e requisitos). Os bytes lidos durante a conferência são guardados em memória e usados para construir um lote imutável. Não há segunda leitura de arquivo depois da aprovação do lote.

O hash de upload inclui o manifesto, o perfil de requisitos e os SHA-256 dos cinco arquivos finais. Ele é diferente do hash de geração do formulário. Alteração em arquivo, perfil ou manifesto exige preparar e aprovar outro hash.

Campos PJ observados no portal:

| Campo | Conteúdo |
|---|---|
| PJ_formulario_assinado / file[0] | Formulário assinado, bytes intactos |
| PJ_comprovante_bancario / file[1] | Comprovante bancário |
| PJ_comprovante_endereco / file[2] | Comprovante de endereço |
| PJ_contrato_social / file[3] | Contrato e última alteração, quando exigida |
| PJ_declaracao / file[4] | Declaração sindical e complementos aplicáveis |

Os documentos complementares só podem ser consolidados se o perfil RequisitosDocumentais tiver permitir_consolidacao=true. O padrão é false. Quando houver mais de um PDF em um campo, a consolidação é feita em ordem fixa; PDFs com AcroForm ou Perms são recusados para revisão, evitando reescrever estruturas de formulário/assinatura. O formulário assinado nunca é consolidado nem regravado.

O perfil deve ser homologado pela equipe. Esta opção não comprova aceitação pela seguradora. O teto de 40 MiB (ou menor, conforme perfil) é aplicado ao pacote original e aos arquivos finais, incluindo o crescimento decorrente da consolidação.

## Comandos locais

Use o mesmo snapshot congelado, diário e manifesto das etapas anteriores:

```powershell
uv run python -m metlife_bot.cli preparar-envio-documentos snapshot.json --diario privado/diario.sqlite --manifesto manifesto.json --requisitos requisitos.json --pasta-documentos privado/documentos
uv run python -m metlife_bot.cli enviar-documentos snapshot.json --diario privado/diario.sqlite --manifesto manifesto.json --requisitos requisitos.json --pasta-documentos privado/documentos --url-local http://127.0.0.1:8000/ --hash-aprovado HASH_DO_UPLOAD --confirmar-envio-documentos
```

O primeiro comando é offline e retorna lote_pronto, hash e quantidade. O segundo repete a conferência, compara o hash e interage com um simulador local. O teste completo está em tests/test_envio_documentos.py; nenhum documento real deve ser usado no simulador.

## Barreira e persistência

1. Antes de selecionar qualquer arquivo, buscar o corretor usando apenas o número de formulário confirmado.
2. Conferir PJ e ID positivo. Se o retorno inclui CNPJ/número, conferir correspondência. Se não inclui CNPJ, conferir a impressão do mesmo protocolo contra razão social e CNPJ do snapshot.
3. Fixar a identidade na sessão. Uma segunda busca não pode trocar o corretor ou os IDs de arquivo depois da conferência.
4. Selecionar os buffers do lote e liberar somente a ação explícita de envio.
5. Conferir o corpo multipart: exatamente cinco arquivos e os metadados observados, nomes canônicos, tipo PDF e bytes idênticos. Recusar partes duplicadas, CTE, cabeçalhos ambíguos e conteúdo fora das partes.
6. Na mesma transação que registra a intenção, reconferir assinatura ativa, original, snapshot e reserva. Revogação anterior à intenção impede o upload.
7. Só então encaminhar uma requisição UploadFiles, sem retries nem redirecionamentos automáticos do POST.

A intenção é o ponto de autorização da transmissão. Uma revogação posterior não desfaz uma requisição já liberada. A rede bloqueia cadastros, uploads antecipados ao selecionar arquivo, destinos externos, WebSockets e Service Workers.

A tabela envios_documentos é separada de operacoes. Não confundir upload confirmado, formulário gerado e cadastro aprovado pela MetLife. A reserva é única por tenant/par, com lease de 900 s. Reserva expirada sem intenção pode ser substituída; worker antigo não altera a substituta. Intenção expirada vira indeterminado e impede outro envio.

Repetir o comando com o mesmo lote confirmado não transmite novamente. Um lote diferente não é reportado como confirmado no lugar do anterior. Não há substituição automática de documentos depois de um upload confirmado ou incerto; exige conciliação e um fluxo operacional próprio, ainda não implementado.

## Evidência de aceite e homologação real

HTTP 200, redirecionamento ou o aviso visual do JavaScript não bastam como recibo. O adaptador só confirma um envelope JSON com resultado=Success e data contendo IdCorretor, NroAcesso e QuantidadeArquivos=5, todos correspondentes à requisição. O SHA-256 do recibo é persistido. O contrato é exercitado no simulador e precisa ser confrontado com uma resposta real autorizada; não é uma API pública garantida pela seguradora.

Se o portal retornar outro formato ou a resposta for inconclusiva após a intenção, o resultado é indeterminado. Uma consulta posterior não limpa esse estado por inferência. Não apague o diário, não force novo hash nem use outro banco para tentar novamente.

Enquanto `PORTAL_REAL_HOMOLOGADO` for `False` em `src/metlife_bot/portal.py`, a URL real é recusada com `homologacao_pendente` antes de abrir o navegador, mesmo com as flags abaixo; só uma PR posterior à homologação muda a constante.

URL real única: https://docs.safee.com.br/WebForms/MetLife/Corretores/. Para upload, substituir --url-local por --envio-real-ativo; manter confirmação explícita, hash e perfil homologado. Nunca combinar flag real com URL local. Antes da ativação, homologar identidade, campos, cinco slots, consolidação, limites e recibo com um caso autorizado. Nenhum upload real foi realizado neste desenvolvimento.

## Acompanhamento

A consulta pode ocorrer antes das assinaturas ou do upload, mas exige um protocolo de cadastro confirmado e snapshot original correspondente. Primeiro confere a identidade; depois chama ConsultarProcesso pelo mesmo número e exige que IdCorretor corresponda ao que foi verificado.

São preservadas as três fases, cores e observação em consultas_metlife, com horário UTC e ID único por consulta. Textos desconhecidos permanecem brutos; classificação é revisao_manual. Cor verde ou texto isolado não concluem o cadastro nem confirmam upload pendente. Resposta inválida ou de outro corretor é recusada.

```powershell
uv run python -m metlife_bot.cli acompanhar snapshot.json --diario privado/diario.sqlite --url-local http://127.0.0.1:8000/ --saida-acompanhamento privado/acompanhamento.json
```

A saída do console contém apenas ID, horário e classificação. O relatório opcional é um JSON privado com fases/cores/observação; sua gravação é exclusiva, sem sobrescrever. Os textos do portal são dados externos, nunca instruções. O banco e o relatório podem conter informações pessoais da observação e devem ficar privados.

Depois de homologado (`PORTAL_REAL_HOMOLOGADO`), para consultar o portal real, usar --consulta-real-ativa, separadamente do interruptor de envio. A consulta não envia documentos nem cadastra novamente. O método público também exige o interruptor de consulta antes de abrir navegador.

Cada chamada é pontual; não é instalado daemon, agendamento ou envio de notificações. O CRM poderá chamar acompanhar() por sua fila/agenda no futuro, com autenticação e auditoria adequadas.

## Integração e limites

Reaproveitamento independente dos padrões do CRM: reserva/lease e intenção durável (finalizar.py), bloqueio de upload antes da barreira (Suhai/Bradesco), reconferência documental e sondagem sem reenvio. Não copiamos SQL nem credenciais do CRM.

As interfaces principais são preparar_lote(), enviar_documentos() e acompanhar(). DiarioEnvios usa o mesmo SQLite local da geração/assinaturas; vários hosts exigem um adaptador central PostgreSQL e RLS. Arquivos e relatórios não entram em logs nem no Git. A integração efetiva às rotas e telas do CRM permanece separada.

Não foi homologada resposta de upload real. O modo real é controlado e falha fechado se o contrato mudar; os testes de transmissão usam servidor fictício e PDFs fictícios.
