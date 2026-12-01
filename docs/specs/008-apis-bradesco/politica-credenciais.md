# Política de credenciais — APIs Bradesco Seguros (#37)

## Onde ficam
- **Local:** só em `.env.bradesco` na raiz do repo (ignorado pelo `.gitignore` via `.env*`). Modelo versionado: `.env.bradesco.example` (só nomes e comentários).
- **CI:** só como *secret* do GitHub Actions, injetado como variável de ambiente no job. Nunca em `mise.toml`, workflow, fixture ou arquivo versionado.
- **Certificado/chave mTLS:** arquivos fora do repo (ex.: `~/.config/secrets/bradesco/`); no `.env.bradesco` vai só o caminho. Senha do certificado só em `BRADESCO_CERT_PASSWORD`.
- O código lê só do ambiente ou do `.env.bradesco` (`backend/app/integracoes/bradesco/config.py`); o caminho pode ser trocado por `BRADESCO_ENV_FILE`.

## Ambientes
- Só `dsv` e `hml`. `config.py` recusa `BRADESCO_AMBIENTE` diferente disso e qualquer URL `*_URL` fora da lista de hosts HTTPS permitidos para o serviço e o ambiente (produção é recusada).
- Produção só com decisão explícita do Enzo, em outra tarefa, com revisão desta política.

## Quem acessa
- Enzo (dono da credencial junto à Bradesco) preenche o `.env.bradesco` e cadastra o secret do CI.
- Agentes (Claude, Codex, agy) **nunca** leem, imprimem nem copiam `.env.bradesco`; usam só o objeto de configuração, que não expõe valores em `repr`/erros.
- Desenvolvedores do projeto: só se o Enzo repassar por canal seguro, nunca por chat, e-mail aberto ou issue.

## Rotação
- Trocar `client_secret` e certificado: a cada 90 dias, na saída de alguém com acesso, ou imediatamente se houver suspeita de vazamento (log, PR, print, prompt).
- Ao rotacionar: gerar novo segredo no portal (Credenciais/Certificados), atualizar `.env.bradesco` e o secret do CI, revogar o antigo, registrar a data no DevVault (sem o valor).

## Nunca pode ir para log, PR, issue, prompt ou commit
- `client_id`, `client_secret`, `access_token`, senha/caminho de certificado, cookies, cabeçalho `Authorization`.
- CPF/CNPJ, CPD e sucursal de corretor, dados de segurado. Exemplos só mascarados ou sintéticos.
- Corpo de resposta real das APIs: registrar só a **forma** (tipos, nulos, formatos, volume, latência).
- Login ou senha de corretor (`autenticacao.usuario/senha`): se um endpoint pedir, parar e perguntar ao Enzo.

## Checagens automáticas
- `backend/tests/integracoes/test_config.py`: recusa de prd/URL de produção, nomes faltantes por endpoint, `repr` e erros sem valores.
- `backend/tests/integracoes/test_sem_producao_nem_escrita.py`: varre `backend/app/integracoes`, `backend/tests` e `backend/scripts/sondar_bradesco.py` atrás de host de produção (`sauto`/`parceiros` sem dsv/hml) ou rota de escrita (cálculo, efetivação, cancelamento, transmissão, reserva, impressão, pagamento/PIX, emissão de endosso). Falha se achar.
- `gitleaks` no pre-commit (lefthook) e no CI com regras padrão, sem allowlist: cobre `.env.bradesco.example` e qualquer arquivo novo.

## Fora de escopo (nunca chamar, em nenhum ambiente)
Cotação, efetivação, endosso, cancelamento, transmitir, reservar/cancelar verba DCE, impressão, pagamento/PIX, Análise Comercial RE.
