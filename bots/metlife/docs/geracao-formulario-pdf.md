# Geração de formulário e PDF — T3/T4

A PR implementa diário SQLite, geração PJ via Playwright e impressão A4 pelo número retornado. O envio real permanece desligado por padrão. Não foi executado cadastro real durante desenvolvimento.

## Operação local

Use o servidor fictício em tests/test_geracao.py como referência para homologação técnica. O snapshot deve conter config.payload_cadastro: dicionário completo do corpo form-urlencoded aprovado (chave → string). Esse manifesto faz parte do hash; o corpo emitido pela página deve ser exatamente igual, inclusive campos vazios e booleanos serializados. Ele não é um endpoint novo no CRM.

1. Validar o snapshot e obter o hash:
   `uv run python -m metlife_bot.cli validar snapshot.json`
2. Gerar no simulador:
   `uv run python -m metlife_bot.cli gerar snapshot.json --url-local http://127.0.0.1:8000/ --hash-aprovado HASH --confirmar-geracao --diario DIRETORIO_PRIVADO/diario.sqlite --pasta-pdf DIRETORIO_PRIVADO/pdfs`
3. Repetir o mesmo comando com o snapshot original para recuperar um PDF pendente. O diário reconhece o protocolo e não repete o cadastro.

Saída operacional: situação, operation_id e pdf_disponivel. O protocolo e hash do PDF ficam no diário, e o PDF fica em <operation_id>.pdf. O programa retorna 0 somente com PDF disponível; retorna 2 para pendência/erro/resultado incerto. Um cadastro confirmado com PDF pendente continua confirmado: não confundir código de saída com autorização para recadastrar.

## Persistência e retomada

Use um único arquivo SQLite em disco local por instalação, compartilhado por todos os processos que trabalham nos mesmos pares. Não use um banco novo para tentar de novo, não apague o diário nem o coloque em pasta temporária. Vários hosts precisam de um adaptador PostgreSQL/fila central no CRM; SQLite em rede não é suportado.

A reserva usa tenant/par/tipo. Lease inicial: 900 segundos. Uma reserva expirada sem intenção pode ser substituída, com novo ID. O worker antigo não pode mudar a substituta. Com intenção, o resultado é conservadoramente incerto; nenhuma versão nova libera outro cadastro. Não existe reconciliação automática nesta fase.

O corpo aprovado e o hash são conferidos antes de registrar a intenção em transação própria. A chamada externa ocorre uma única vez por reserva, sem seguir redirecionamentos do POST. O protocolo é extraído do envelope JSON do portal e salvo antes de a resposta chegar à página e antes de imprimir. Uma resposta sem evidência clara exige conciliação operacional.

PDF é recuperado em contexto novo apenas em ImpressaoPJ?nroAcesso=<protocolo>. Conferimos protocolo, razão social e CNPJ na página antes de imprimir; o arquivo inclui o formulário da página, não um template inventado. A publicação usa arquivo exclusivo, fsync, troca atômica e registro do SHA-256 sob a mesma trava SQLite. Uma queda entre arquivo e commit deixa divergência detectável na próxima leitura.

## Adaptador real e homologação pendente

Enquanto `PORTAL_REAL_HOMOLOGADO` for `False` em `src/metlife_bot/portal.py`, a URL real é recusada com `homologacao_pendente` antes de abrir o navegador, mesmo com as flags abaixo; só uma PR posterior à homologação muda a constante.

A única URL de cadastro real permitida é https://docs.safee.com.br/WebForms/MetLife/Corretores/Cadastro. Exige flag --envio-real-ativo, confirmação da geração, hash aprovado e config.homologacao_metlife=true. Não combine --url-local e --envio-real-ativo.

Esses controles habilitam o adaptador; não comprovam homologação. Antes de ativá-lo, validar com a equipe:
- manifesto form-urlencoded completo e correspondência dos campos; faixas e textos reais;
- campos obrigatórios completos, emissão do documento PJ e todos os controladores;
- comportamento de abas/termos/validações, impressão e acesso pelo protocolo;
- caso autorizado, retenção e acesso aos artefatos.

O perfil parcial do MVP não é suficiente para operação real. Campos/recursos desconhecidos falham fechados, sem ampliar a lista de destinos automaticamente. A CI usa só loopback; não valida disponibilidade ou aceite do servidor real.

A rede permite o documento cadastral, recursos estáticos do mesmo host, BuscarFaixas/BuscarTextoLGPD e uma única CadastrarCorretor após a intenção. UploadFiles, outros cadastros, WebSockets e Service Workers permanecem bloqueados. A impressão só abre o protocolo confirmado; consultas genéricas ficam bloqueadas.

Diretório privado: em Unix criamos arquivos com modo 0600 e diretório 0700; no Windows, configure ACL privada da pasta (os modos não substituem ACL). Banco contém identificadores e protocolo; PDFs contêm dados pessoais. Não versionar, enviar para logs nem anexar estes artefatos à PR.

## Reaproveitamento do CRM

Padrão de finalizar.py: prévia aprovada, intenção durável, falha após intenção indeterminada e proibição de reenvio. Implementação independente, sem copiar SQL ou conceder acesso ao banco CRM.
Preenchimento/releitura reutiliza preencher_pagina do MVP. Integração futura substitui Diario por fila/lease PostgreSQL, preservando o contrato operacional e RLS.
