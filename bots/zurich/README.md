# Zurich — pacote canônico integrado ao CRM

Leia [spec 036](../../docs/specs/036-robo-zurich.md) para escopo, configuração, implantação e homologação pendente. Este pacote somente prepara documentos; o serviço é opcional e o envio real está bloqueado.

A fonte é [bot-zurich](https://github.com/lucas-favero027/bot-zurich). `origem.json` identifica o commit exportado e o SHA-256 de cada arquivo. O backend instala este diretório por dependência local em `pyproject.toml`/`uv.lock`; CI e release não dependem de credenciais do repositório privado. Em regra, não editar a cópia isoladamente: modificar/testar o canônico e exportar novamente.

> **A cópia do CRM divergiu da origem.** As correções da revisão da PR #353 foram feitas aqui, sobre a revisão citada em `origem.json`. Os arquivos alterados estão em `divergentes_da_origem` (os hashes já são os da cópia do CRM). Leve essas mudanças ao repositório canônico **antes** de exportar de novo; exportar sem isso desfaz as correções. Depois da exportação, a lista deve sumir.

```powershell
# No checkout bot-zurich, após publicar o commit canônico:
python tools/exportar_crm.py --destino <checkout-crm>/bots/zurich --revisao <sha-completo>
```

Revise o diff e hashes; remova explicitamente arquivos obsoletos caso a fonte os exclua (o exportador não apaga arquivos). Rode checks do CRM, gere OpenAPI/tipos quando mudar contrato e abra PR. O fluxo de release conserva este diretório ao exportar backend/frontend. Não versionar documentos de corretoras ou segredos.
