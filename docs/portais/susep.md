# SUSEP — consulta pública de corretores

Levantado em 2026-12-01 (sem dados reais neste documento).

- O ZIP citado no PDF da API (`/safe/corretoresapig/seguradoras/baixarArquivo`) exige autenticação de seguradora: **HTTP 401**. Não usar.
- Consulta pública (sem login, sem captcha): página `https://www2.susep.gov.br/safe/Corretores/pesquisa`, que chama
  `GET https://www2.susep.gov.br/safe/corretoresapig/dadospublicos/pesquisar?<filtro>&page=<n>`.
- Filtros que funcionam: `cpfCnpj=<14 dígitos>`, `nome=<texto>`, `tipoPessoa=PJ`. Parâmetros desconhecidos (`cnpj`, `documento`) são **ignorados** e devolvem a base inteira (~171 mil) — sempre conferir `totalRegistros`.
- Página fixa de 25 registros (`tamanhoPagina` não é aceito como parâmetro).
- Resposta:
  ```json
  {"retorno": {"paginaAtual": 1, "tamanhoPagina": 25, "totalRegistros": 1,
               "registros": [{"corretorId": "str", "cpfCnpj": "str", "protocolo": "str", "nome": "str",
                              "recadastrado": true, "situacao": "str", "produtos": "str"}]},
   "mensagem": null, "validacoes": [], "protocolo": "str"}
  ```
- O número de registro SUSEP não aparece como campo próprio na listagem; `corretorId` pode ser o código (validar com 1 caso conhecido na Task 7).
- Uso: uma consulta por CNPJ, pausa ≥ 1 s, cache em `dados-reais/cache_susep/<cnpj>.json`. `totalRegistros == 0` → "não encontrada".
