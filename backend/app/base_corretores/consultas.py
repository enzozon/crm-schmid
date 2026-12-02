"""Leitura da base e decisões da fila pela API (crm_app, RLS da 0008). A fila reaproveita o
efeito de cada decisão de revisao.py: nenhum valor vindo do HTTP vai direto para
revisao_gravar_vinculo (status/fonte/código/seguradora saem do payload do item; o corretor, de
uma consulta sob RLS)."""

import uuid
from datetime import date, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.base_corretores import schemas as s
from app.base_corretores.revisao import (
    Decisao,
    ErroDecisao,
    Item,
    _Aplicacao,
    _aplicar_linha,
    _ler_decisao,
    _resumo,
)
from app.corretores.schemas import so_digitos

# Ordem das colunas da planilha (0008, SEGURADORAS). crm_app não lê seguradoras.ordem (grant
# por coluna da 0008), então a ordem vem daqui.
# shortcut: cópia da lista da 0008; trocar por SELECT ordem quando a sessão de dados conceder.
ORDEM = (
    "bradesco", "suhai", "ezze", "excelsior", "justos", "mapfre", "pottencial",
    "darwin", "sompo", "youse", "zurich", "axa", "metlife",
)  # fmt: skip
POSITIVOS = {"cadastrado", "filial", "produtor"}
SUSEP_ATIVAS = {"ATIVO", "ATIVA"}  # susep.ATIVAS
# trocar:<corretor_id> só faz sentido onde a decisão escolhe corretor
TROCA_POR_CORRETOR = {"match_nome", "contato_sem_corretor"}


def estado_vinculo(status_planilha: str, status_verificado: str | None, fonte: str) -> s.Vinculo:
    """Provisório (a sessão de dados vai substituir). Mapeamento:
    - verificado cadastrado/filial/produtor -> confirmado (fonte = fonte do vínculo);
    - verificado outra_assessoria, ou sem verificação e planilha outra_assessoria
      -> outra_assessoria;
    - verificado sem_cadastro e planilha cadastrado/filial/produtor -> nao_achado_portal;
    - sem verificação (nulo ou nao_verificado) e planilha diferente de sem_cadastro/
      nao_verificado -> so_planilha (texto_planilha = status da planilha);
    - o resto (sem_cadastro, nao_verificado, em_processo/nao_aprovado/nao_tem_interesse
      verificados) -> sem_cadastro.
    """
    verificado = None if status_verificado == "nao_verificado" else status_verificado
    if verificado in POSITIVOS:
        return s.Vinculo(estado="confirmado", fonte=fonte)
    if verificado == "outra_assessoria" or (
        verificado is None and status_planilha == "outra_assessoria"
    ):
        return s.Vinculo(estado="outra_assessoria")
    if verificado == "sem_cadastro" and status_planilha in POSITIVOS:
        return s.Vinculo(estado="nao_achado_portal", fonte=fonte)
    if verificado is None and status_planilha not in ("sem_cadastro", "nao_verificado"):
        return s.Vinculo(estado="so_planilha", texto_planilha=status_planilha)
    return s.Vinculo(estado="sem_cadastro")


def susep_alerta(situacao: str | None, consultada_em: Any) -> s.SusepAlerta | None:
    """Provisório: consultada e ausente no arquivo -> nao_encontrada; situação fora de ATIVO/ATIVA
    -> suspensa; não consultada -> sem alerta."""
    if consultada_em is None:
        return None
    if situacao is None:
        return "nao_encontrada"
    return None if situacao.upper() in SUSEP_ATIVAS else "suspensa"


def seguradoras(db: Session) -> list[s.Seguradora]:
    linhas = db.execute(text("SELECT codigo, nome FROM seguradoras")).all()
    pos = {c: i for i, c in enumerate(ORDEM, 1)}
    itens = [s.Seguradora(codigo=c, nome=n, ordem=pos.get(c)) for c, n in linhas]
    return sorted(itens, key=lambda x: (x.ordem is None, x.ordem or 0, x.codigo))


_BASE = """
SELECT c.id, coalesce(c.razao_social_receita, c.nome) AS razao_social,
       coalesce(c.nome_fantasia, c.nome_fantasia_receita) AS nome_fantasia, c.cidade, c.uf,
       CASE WHEN c.tipo = 'pj' THEN c.documento END AS cnpj, c.susep,
       c.susep_situacao, c.susep_consultada_em,
       coalesce(json_agg(json_build_object('seguradora', v.seguradora,
                'planilha', v.status_planilha, 'verificado', v.status_verificado,
                'fonte', v.fonte)) FILTER (WHERE v.seguradora IS NOT NULL), '[]') AS vinculos
  FROM corretores c
  LEFT JOIN vinculos_seguradora v ON v.tenant_id = c.tenant_id AND v.corretor_id = c.id
 WHERE c.anonimizado_em IS NULL AND {filtro}
 GROUP BY c.id
 ORDER BY razao_social, c.id
"""


def situacao(status_planilha: str, status_verificado: str | None, fonte: str) -> s.Situacao | None:
    status = status_verificado if fonte == "manual" else status_planilha
    return None if status == "nao_verificado" else status  # type: ignore[return-value]


def listar_base(
    db: Session,
    busca: str | None,
    seguradora: str | None,
    situacoes: list[s.FiltroSituacao] | None,
    pagina: int = 1,
    por_pagina: int | None = None,
) -> s.PaginaBase:
    """Filtro de situação (nomes da planilha; "vazio" = sem informação) naquela seguradora ou,
    sem seguradora, em qualquer uma. contagem_situacao ignora o filtro de situação."""
    filtro, params = "true", {}
    if busca and busca.strip():
        params["b"] = busca.strip().lower()
        filtro = (
            "(position(:b IN lower(c.nome)) > 0"
            " OR position(:b IN lower(coalesce(c.razao_social_receita, ''))) > 0"
            " OR position(:b IN lower(coalesce(c.nome_fantasia, ''))) > 0"
            " OR position(:b IN lower(coalesce(c.susep, ''))) > 0"
        )
        if digitos := so_digitos(busca):
            params["d"] = digitos
            filtro += " OR starts_with(c.documento, :d)"
        filtro += ")"
    pedidas = set(situacoes or ())
    contagem: dict[str, int] = {}
    # shortcut: filtro e contagem em Python sobre a base inteira (~650 linhas); levar para SQL
    # se a base crescer.
    itens = []
    for linha in db.execute(text(_BASE.format(filtro=filtro)), params).mappings():
        vinculos = {}
        for v in linha["vinculos"]:
            vinculo = estado_vinculo(v["planilha"], v["verificado"], v["fonte"])
            vinculo.situacao = situacao(v["planilha"], v["verificado"], v["fonte"])
            vinculos[v["seguradora"]] = vinculo
        if seguradora:
            v = vinculos.get(seguradora)
            presentes = {(v.situacao if v else None) or "vazio"}
        else:
            presentes = {v.situacao or "vazio" for v in vinculos.values()}
            if len(vinculos) < len(ORDEM):  # seguradora sem vínculo também é "vazio"
                presentes.add("vazio")
        for p in presentes:
            contagem[p] = contagem.get(p, 0) + 1
        if pedidas and not pedidas & presentes:
            continue
        itens.append(
            s.CorretoraBase(
                id=linha["id"],
                razao_social=linha["razao_social"],
                nome_fantasia=linha["nome_fantasia"],
                cnpj=linha["cnpj"],
                susep=linha["susep"],
                cidade=linha["cidade"],
                uf=linha["uf"],
                susep_alerta=susep_alerta(linha["susep_situacao"], linha["susep_consultada_em"]),
                vinculos=vinculos,
            )
        )
    total = len(itens)
    if por_pagina is not None:
        inicio = (pagina - 1) * por_pagina
        itens = itens[inicio : inicio + por_pagina]
    return s.PaginaBase(itens=itens, total=total, contagem_situacao=contagem)


def ficha(db: Session, corretor_id: uuid.UUID) -> s.Ficha | None:
    """None se inexistente, anonimizado ou invisível pela RLS (outro tenant/fora da carteira)."""
    c = db.execute(
        text(
            "SELECT id, ultima_visita, intervalo_visita_dias FROM corretores"
            " WHERE id = :c AND anonimizado_em IS NULL"
        ),
        {"c": corretor_id},
    ).first()
    if c is None:
        return None
    vinc = {
        seg: (situacao(pl, verificado, fonte), fonte)
        for seg, pl, verificado, fonte in db.execute(
            text(
                "SELECT seguradora, status_planilha::text, status_verificado::text, fonte::text"
                " FROM vinculos_seguradora"
                " WHERE corretor_id = :c"
            ),
            {"c": corretor_id},
        )
    }
    situacoes = []
    for seg in seguradoras(db):
        status, fonte = vinc.get(seg.codigo, (None, None))
        situacoes.append(s.SituacaoFicha(seguradora=seg.codigo, situacao=status, fonte=fonte))
    contatos = [
        s.Contato.model_validate(r, from_attributes=True)
        for r in db.execute(
            text(
                "SELECT id, nome, telefone, email, cargo, principal FROM contatos_corretor"
                " WHERE corretor_id = :c ORDER BY principal DESC, nome NULLS LAST, id"
            ),
            {"c": corretor_id},
        )
    ]
    proxima = (
        c.ultima_visita + timedelta(days=c.intervalo_visita_dias)
        if c.ultima_visita
        and c.intervalo_visita_dias
        and c.intervalo_visita_dias <= (date.max - c.ultima_visita).days
        else None
    )
    return s.Ficha(
        id=c.id,
        situacoes=situacoes,
        contatos=contatos,
        ultima_visita=c.ultima_visita,
        intervalo_visita_dias=c.intervalo_visita_dias,
        proxima_visita=proxima,
    )


# --- fila (variação C: só itens abertos; as regras automáticas já não geram item) ---


def _nomes(db: Session, ids: set[str]) -> dict[str, str]:
    if not ids:
        return {}
    linhas = db.execute(
        text("SELECT id::text, nome FROM corretores WHERE id::text = ANY(:ids)"), {"ids": list(ids)}
    ).all()
    return dict(linhas)


def _principal(payload: dict[str, Any]) -> tuple[str | None, float | None]:
    cands = payload.get("candidatos") or []
    if not cands:
        return None, None
    c = cands[0]
    return (str(c["corretor_id"]), c.get("score")) if isinstance(c, dict) else (str(c), None)


def fila(db: Session, tipo: str | None, pagina: int, por_pagina: int) -> s.FilaRevisao:
    abas: dict[str, int] = dict(
        db.execute(
            text(
                "SELECT tipo::text, count(*) FROM fila_revisao WHERE resolvido_em IS NULL"
                " GROUP BY tipo"
            )
        ).all()
    )
    params: dict[str, Any] = {"tipo": tipo, "lim": por_pagina, "off": (pagina - 1) * por_pagina}
    itens = [
        Item(*r)
        for r in db.execute(
            text(
                "SELECT id, tipo::text, corretor_id, payload FROM fila_revisao"
                " WHERE resolvido_em IS NULL"
                " AND (CAST(:tipo AS text) IS NULL OR tipo::text = :tipo)"
                " ORDER BY tipo, id LIMIT :lim OFFSET :off"
            ),
            params,
        )
    ]
    principais = {i.id: _principal(i.payload) for i in itens}
    ids = {str(i.corretor_id) for i in itens if i.corretor_id}
    ids |= {c for c, _ in principais.values() if c}
    nomes = _nomes(db, ids)
    saida = []
    for i in itens:
        cand_id, score = principais[i.id]
        nome = nomes.get(str(i.corretor_id)) if i.corretor_id else None
        saida.append(
            s.ItemRevisao(
                id=i.id,
                tipo=i.tipo,
                corretor_id=i.corretor_id,
                corretor_nome=nome,
                resumo=_resumo(i, nome),
                candidato=s.Candidato(
                    corretor_id=uuid.UUID(cand_id), nome=nomes.get(cand_id), score=score
                )
                if cand_id
                else None,
                pre_aprovado=bool(i.payload.get("pre_aprovar")),
            )
        )
    total = sum(abas.values()) if tipo is None else abas.get(tipo, 0)
    return s.FilaRevisao(abas=abas, itens=saida, total=total)


def _decisao(db: Session, tipo: str, payload: dict[str, Any], e: s.DecisaoEntrada) -> Decisao:
    """Traduz o corpo HTTP na Decisao de revisao.py (mesma validação do xlsx)."""
    if e.acao != "trocar":
        if e.corretor_id or e.valor:
            raise ErroDecisao("decisao_invalida")
        return Decisao(e.acao, None)
    if (e.corretor_id is None) == (e.valor is None):
        raise ErroDecisao("decisao_invalida")
    if e.valor is not None:
        if tipo in TROCA_POR_CORRETOR:
            raise ErroDecisao("decisao_invalida")
        d = _ler_decisao(f"trocar:{e.valor}")
        if d is None:
            raise ErroDecisao("decisao_invalida")
        return d
    if tipo not in TROCA_POR_CORRETOR:
        raise ErroDecisao("decisao_nao_se_aplica")
    cid = str(e.corretor_id)
    for n, c in enumerate(payload.get("candidatos") or [], 1):
        if (c["corretor_id"] if isinstance(c, dict) else c) == cid:
            return Decisao("aprovar", str(n))  # candidato listado (vale PF também)
    documento = db.execute(
        text("SELECT documento FROM corretores WHERE id = :c AND tipo = 'pj'"), {"c": cid}
    ).scalar()
    if documento is None:
        raise ErroDecisao("corretor_indisponivel")
    return Decisao("trocar", documento)


def decidir(
    db: Session, tenant: uuid.UUID, gestor: uuid.UUID, fila_id: int, e: s.DecisaoEntrada
) -> str:
    """Resolve o item e aplica o efeito na transação da requisição. ErroDecisao com
    item_inexistente/ja_resolvido ou o código de revisao.py."""
    atual = db.execute(
        text("SELECT tipo::text, payload, resolvido_em FROM fila_revisao WHERE id = :i"),
        {"i": fila_id},
    ).first()
    if atual is None:
        raise ErroDecisao("item_inexistente")
    if atual.resolvido_em is not None:
        raise ErroDecisao("ja_resolvido")
    d = _decisao(db, atual.tipo, atual.payload, e)
    if _aplicar_linha(_Aplicacao(db.connection(), tenant, gestor), fila_id, atual.tipo, d) != (
        "aplicado"
    ):
        raise ErroDecisao("ja_resolvido")
    return d.acao if d.arg is None else f"{d.acao}:{d.arg}"


def codigo_sql(erro: DBAPIError) -> str:
    sqlstate = getattr(erro.orig, "sqlstate", None) or ""
    return {"42501": "sem_permissao", "CR409": "conflito"}.get(sqlstate, "banco")


def aprovar_pre_aprovados(
    db: Session, tenant: uuid.UUID, gestor: uuid.UUID
) -> tuple[int, list[tuple[int, str]]]:
    """aprovar em cada item aberto pré-marcado, um savepoint por item (erro não derruba os
    outros)."""
    ids = db.execute(
        text(
            "SELECT id FROM fila_revisao WHERE resolvido_em IS NULL"
            " AND (payload->>'pre_aprovar')::boolean ORDER BY id"
        )
    ).scalars()
    aplicados, erros = 0, []
    for fila_id in list(ids):
        try:
            with db.begin_nested():
                decidir(db, tenant, gestor, fila_id, s.DecisaoEntrada(acao="aprovar"))
        except ErroDecisao as erro:
            erros.append((fila_id, str(erro)))
        except (KeyError, TypeError, ValueError):
            erros.append((fila_id, "payload_invalido"))
        except DBAPIError as erro:  # 42501: RLS/função recusou; CR409: conflito
            erros.append((fila_id, codigo_sql(erro)))
        else:
            aplicados += 1
    return aplicados, erros
