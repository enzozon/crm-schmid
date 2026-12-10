# Metas: configuração

### GET /metas/configuracao

Retorna a configuração funcional de Metas e Ponto do tenant: pessoas internas com código comercial e indicação de editor, catálogo de seguradoras, vigências de ponto, acumulado e carteira de produtos (com histórico completo), aliases de seguradora para a importação e datas do programa (todas as versões; a vigente é a mais recente por chave).

**Acesso.** Usuário interno com `editor_metas_ponto` ou com código comercial ativo. Os demais recebem `403`.

**Resposta.** `200` · `Configuracao` com `editor`, `codigo_comercial` (da própria sessão), `pessoas`, `seguradoras`, `vigencias`, `aliases` (`do_tenant = false` indica alias global) e `datas`.

### PATCH /metas/configuracao

O editor encerra vigências (`vigencias_encerrar`: `id` e `active_until`), cria vigências (`vigencias_novas`: `tipo` `ponto`, `acumulado` ou `produto`, `usuario_id`, `seguradora_codigo`, `produto`, `active_from` e `active_until` opcional), remove ou cria aliases (`aliases_novos`: o alias é normalizado sem acento, minúsculo e só com letras e dígitos) e acrescenta datas do programa (`datas`: `inicio_programa`, `inicio_ponto`, `referencia_recorrencia`). Tudo ocorre numa transação, e a resposta traz a configuração atualizada.

**Acesso.** Somente `editor_metas_ponto` (`403` para os demais). `editor_metas_ponto`, `codigo_comercial` e `comercial_ativo` não são editáveis pela API: campos fora do contrato recebem `422`. A concessão é feita só pelo operador com `python -m app.cli metas-vincular-usuario`.

**Erros.**
- `404` · Vigência ou alias inexistente ou de outro tenant.
- `409` · Vigência sobreposta para a mesma pessoa e chave, alteração de período já encerrado no passado ou alias repetido.
- `422` · Pessoa de outro tenant, seguradora fora do catálogo, combinação inválida de tipo e campos, acumulado ou produto para quem não tem código comercial ativo.

**Efeitos.** Vigências guardam autor e data. Ao encerrar uma vigência, o servidor registra quem encerrou. Nada é apagado: desabilitar uma pessoa preserva os períodos anteriores.

**Exemplo fictício de requisição.**

```http
PATCH /api/metas/configuracao HTTP/1.1
Host: crm.tschmid.com.br
Origin: https://crm.tschmid.com.br
X-Requested-With: crm
Cookie: __Host-crm_sessao=<sessão fictícia>
Content-Type: application/json

{"vigencias_novas": [{"tipo": "ponto", "usuario_id": "11111111-1111-4111-8111-111111111111", "active_from": "2026-11-01"}], "datas": {"inicio_programa": "2026-11-01"}}
```

## Regras de negócio

Um usuário é responsável de carteira quando está ativo, não pendente, não é de sistema e tem código comercial ativo, seja qual for o papel. Na transição, o papel `comercial` sem vínculo de metas também é aceito; com vínculo, vale só o código ativo. O sentinela "A distribuir" continua como fallback na promoção do cadastro.

Specs do módulo.

- [021 · Metas e Ponto](../specs/021-metas-e-ponto.md)
- [021a · Modelo e acesso](../specs/021a-modelo-e-acesso.md)
