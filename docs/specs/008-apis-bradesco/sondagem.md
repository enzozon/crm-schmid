# Sondagem anônima (nível 2) — APIs Bradesco Seguros, ambiente dsv

- Data: 30/11/2026. Script: `backend/scripts/sondar_bradesco.py --ambiente dsv` (rodado uma vez).
- Método: 1 chamada por endpoint, `POST` com corpo sintético `{}`, **sem token**, timeout 8 s, host `sauto.dsv.bradescoseguros.com.br`.
- Caminhos tirados dos Swaggers públicos (`servers` de dsv). Só endpoints de consulta; nada de escrita, nada de produção.
- hml **não** foi sondado, para respeitar o limite de 1 chamada por endpoint (os Swaggers mostram o mesmo caminho em hml).
- Registrado só: status, cabeçalhos relevantes (sem cookies), formato do erro (chaves do JSON, sem valores). Nenhum token, cookie ou IP.

| Endpoint (dsv) | Status | TLS | Cabeçalhos relevantes | Formato do erro |
|---|---|---|---|---|
| `/V2/Auth` (sem credencial) | 500 | handshake ok sem certificado de cliente | `content-type: application/json;charset=UTF-8`; HSTS | JSON, chave `Result` |
| `WSBL-GerenciaCarteiraCsp/service/apolicesRenovar` | 400 | idem | `content-type: application/json`; HSTS | JSON, chave `Result` |
| `WSBL-GerenciaCarteiraCsp/service/parcelas` | 400 | idem | idem | JSON, chave `Result` |
| `WSBL-GerenciaCarteiraCsp/service/pendentes` | 400 | idem | idem | JSON, chave `Result` |
| `WSBL-GerenciaCarteiraCsp/service/lista-endossos` | 400 | idem | idem | JSON, chave `Result` |
| `WSBL-CotacaoCSP/service/historicoApolices` | 400 | idem | idem | JSON, chave `Result` |
| `WSBL-CotacaoCSP/service/historicoApoliceCompleto` | 400 | idem | idem | JSON, chave `Result` |
| `WSBL-CotacaoCSP/service/parcelas-abertas` | 400 | idem | idem | JSON, chave `Result` |
| `WSBL-CotacaoCSP/service/listarParcelasApolice` | 400 | idem | idem | JSON, chave `Result` |

## Leitura

- **Hosts dsv respondem da internet** e o handshake TLS conclui **sem certificado de cliente**: não há sinal de mTLS na borda. Ainda pode haver exigência de certificado depois do token (página "Certificados" do portal) — só a chamada real (nível 3) confirma.
- Sem token, os serviços devolvem **400** (não 401) e nenhum `WWW-Authenticate`: o gateway valida a requisição antes ou junto da autenticação. O erro vem em JSON com envelope `Result`.
- `/V2/Auth` com corpo vazio devolve **500** em vez de 400: o tratamento de erro do token é frágil; o adapter deve tratar 5xx no token como "credencial inválida ou ausente" e não repetir em laço.
- Nenhum cabeçalho de limite de chamadas (`X-RateLimit-*`, `Retry-After`) apareceu: perguntar os limites à TI Bradesco.
- Não sondados: `v2/recuperarCalculo` (provável inútil), `ConsultarSaldoDCE` (área de DCE, perto de escrita), RE parceiros (hosts dsv/hml do digiseg não documentados nos Swaggers lidos).
- Próximo passo (nível 3) depende de credencial em `.env.bradesco`; ver `politica-credenciais.md`.
