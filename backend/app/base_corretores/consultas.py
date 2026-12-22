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

from app.base_corretores import estado
from app.base_corretores import schemas as s
from app.base_corretores.revisao import (
    Decisao,
    ErroDecisao,
    Item,
    _Aplicacao,
    _aplicar_linha,
    _ler_decisao,
)
from app.corretores.schemas import so_digitos
from app.logs import OMITIDO, mascarar_valor

# trocar:<corretor_id> só faz sentido onde a decisão escolhe corretor
TROCA_POR_CORRETOR = {"match_nome", "contato_sem_corretor", "novo_no_portal"}


def seguradoras(db: Session) -> list[s.Seguradora]:
    linhas = db.execute(
        text("SELECT codigo, nome, ordem FROM seguradoras ORDER BY ordem NULLS LAST, codigo")
    ).all()
    return [s.Seguradora(codigo=c, nome=n, ordem=o) for c, n, o in linhas]


def situacao(tag: str | None) -> s.Situacao | None:
    return None if tag in (None, "nao_verificado") else tag  # type: ignore[return-value]


def listar_base(
    db: Session,
    tenant: uuid.UUID,
    busca: str | None,
    seguradora: str | None,
    situacoes: list[s.FiltroSituacao] | None,
    pagina: int = 1,
    por_pagina: int | None = None,
) -> s.PaginaBase:
    """Linhas e vínculos de estado.listar_base; situação = tag (verificado senão planilha).
    Filtro de situação (nomes da planilha; "vazio" = sem informação) naquela seguradora ou,
    sem seguradora, em qualquer uma. contagem_situacao ignora o filtro de situação."""
    filtro, params = "true", {}
    if busca and busca.strip():
        params["b"] = busca.strip().lower()
        filtro = (
            "(position(:b IN lower(c.nome)) > 0"
            " OR position(:b IN lower(coalesce(c.razao_social_receita, ''))) > 0"
            " OR position(:b IN lower(coalesce(c.nome_fantasia, ''))) > 0"
            " OR position(:b IN lower(coalesce(c.nome_fantasia_receita, ''))) > 0"
            " OR position(:b IN lower(coalesce(c.susep, ''))) > 0"
        )
        if digitos := so_digitos(busca):
            params["d"] = digitos
            filtro += (
                " OR (c.tipo = 'pj' AND length(c.documento) = 14"
                " AND starts_with(c.documento, :d))"
                " OR (c.tipo = 'pf' AND length(c.documento) = 11"
                " AND starts_with(substr(c.documento, 4, 6), :d))"
            )
        filtro += ")"
    # só os ids e as situações de quem passa na busca, na ordem de estado.listar_base; a linha
    # completa é montada apenas para a página (a exportação monta todas)
    if seguradora:
        params["seg"] = seguradora
    tags = (
        "coalesce(nullif(coalesce(v.status_verificado, v.status_planilha)::text,"
        " 'nao_verificado'), 'vazio')"
    )
    juncao = "vinculos_seguradora v ON v.tenant_id = c.tenant_id AND v.corretor_id = c.id"
    if seguradora:  # a seguradora pedida, mesmo desconhecida (vira "vazio")
        fonte = f"corretores c LEFT JOIN {juncao} AND v.seguradora = :seg"
        ordem = "1"
    else:
        fonte = (
            f"corretores c CROSS JOIN seguradoras s LEFT JOIN {juncao} AND v.seguradora = s.codigo"
        )
        ordem = "s.ordem, s.codigo"
    achados = db.execute(
        text(
            f"SELECT c.id, c.susep, c.nome_fantasia, array_agg({tags} ORDER BY {ordem}) AS tags"
            f" FROM {fonte}"
            f" WHERE c.tenant_id = :t AND c.anonimizado_em IS NULL AND {filtro}"
            " GROUP BY c.id"
            " ORDER BY coalesce(c.razao_social_receita, c.nome), c.id"
        ),
        params | {"t": tenant},
    ).all()
    pedidas = set(situacoes or ())
    contagem: dict[str, int] = {}
    extras = {}
    for r in achados:
        presentes = set(r.tags)
        for p in presentes:
            contagem[p] = contagem.get(p, 0) + 1
        if not pedidas or pedidas & presentes:
            extras[r.id] = r
    total = len(extras)
    ids = list(extras)
    if por_pagina is not None:
        inicio = (pagina - 1) * por_pagina
        ids = ids[inicio : inicio + por_pagina]
    itens = []
    for linha in estado.listar_base(db.connection(), tenant, ids):
        extra = extras[uuid.UUID(linha["id"])]
        itens.append(
            s.CorretoraBase(
                id=linha["id"],
                razao_social=linha["razao_social"],
                nome_fantasia=extra.nome_fantasia or linha["nome_fantasia"],
                documento=linha["documento_mascarado"],
                susep=extra.susep,
                cidade=linha["cidade"],
                uf=linha["uf"],
                susep_alerta=linha["susep_alerta"],
                vinculos={
                    cod: s.Vinculo(
                        estado=v["estado"],
                        fonte=v["fonte"],
                        texto_planilha=v["texto_planilha"],
                        situacao=situacao(v["tag"]),
                    )
                    for cod, v in linha["vinculos"].items()
                    if v["fonte"] is not None  # só vínculos gravados
                },
            )
        )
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
        seg: (situacao(verificado or pl), fonte)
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


_CAMPOS_LINHA = ("nome", "grupo", "cidade", "bairro", "susep")
_CAMPOS_CADASTRO = (
    "email", "telefone", "whatsapp", "cep", "logradouro", "numero", "complemento", "uf",
    "multicalculo",
)  # fmt: skip
_ENDERECO_PESSOAL = {"cep", "logradouro", "numero", "complemento"}
_CAMPOS_RESUMO = {
    "sem_cnpj": ("motivo", *_CAMPOS_LINHA),
    "cnpj_invalido": ("motivo", *_CAMPOS_LINHA),
    "match_nome": ("seguradora", "codigo", "nome_na_seguradora", "motivo"),
    "contato_sem_corretor": ("corretora", "contato", "telefone", "email"),
    "divergencia_planilha": ("motivo", "campo", *_CAMPOS_LINHA, "origem", "protocolo"),
    "divergencia_susep": ("motivo", "situacao", "oficial", "planilha"),
    "inativar_receita": ("situacao",),
    "divergencia_status": (
        "motivo",
        "seguradora",
        "codigo",
        "status_no_portal",
        "status_planilha",
        "status_manual",
        "status_verificado",
        "status_anterior",
        "origem",
        "protocolo",
    ),
    "atribuir_responsavel": ("seguradora", "motivo"),
    # spec 043: documento sai mascarado (ajuste 10)
    "novo_no_portal": (
        "seguradora",
        "codigo",
        "nome_na_seguradora",
        "motivo",
        "documento",
        "susep",
    ),
    "saiu_do_portal": ("seguradora", "codigo", "desde"),
}


def _texto_fila(campo: str, valor: object) -> str:
    # spec 011b P2 (decisão do controlador): papéis internos leem a fila sem máscara
    if not isinstance(valor, (str, int, float)) or not valor:
        return ""
    if campo == "documento":  # CPF/CNPJ do portal (spec 043)
        return str(mascarar_valor(valor, campo))
    return str(valor)


def _resumo_fila(item: Item, nome: str | None) -> str:
    p = item.payload
    partes = [_texto_fila("nome", nome)]
    if type(linha := p.get("linha")) is int:
        partes.append(f"linha {linha}")
    for campo in _CAMPOS_RESUMO.get(item.tipo, ()):
        if valor := _texto_fila(campo, p.get(campo)):
            partes.append(f"{campo}: {valor}")
    if item.tipo == "duplicado":
        mantida, outra = p.get("mantida"), p.get("outra")
        if isinstance(mantida, dict) and isinstance(outra, dict):
            for campo in _CAMPOS_LINHA:
                antes = _texto_fila(campo, mantida.get(campo))
                depois = _texto_fila(campo, outra.get(campo))
                if antes != depois:
                    partes.append(f"{campo}: {antes} | outra: {depois}")
    campo_divergente = p.get("campo")
    campo_cadastro = (
        campo_divergente
        if p.get("origem") == "cadastro" and isinstance(campo_divergente, str)
        else None
    )
    if item.tipo == "divergencia_planilha" and (
        campo_divergente in _CAMPOS_LINHA or campo_cadastro in _CAMPOS_CADASTRO
    ):
        for chave in ("planilha", "sistema", "valor"):
            valor = _texto_fila(chave, p.get(chave))
            if valor and campo_cadastro in _ENDERECO_PESSOAL:
                valor = OMITIDO
            elif valor and campo_cadastro in ("email", "telefone", "whatsapp"):
                mascarado = str(mascarar_valor(valor, campo_cadastro))
                valor = mascarado if mascarado != valor else OMITIDO
            if valor or (campo_cadastro is not None and chave in p):
                partes.append(f"{chave}: {valor or '—'}")
    if item.tipo == "divergencia_receita" and isinstance(campos := p.get("campos"), dict):
        for campo in ("nome", "cidade", "bairro"):
            if isinstance(par := campos.get(campo), dict):
                antes = _texto_fila(campo, par.get("planilha"))
                depois = _texto_fila(campo, par.get("receita"))
                partes.append(f"{campo}: {antes} | receita: {depois}")
    return "; ".join(filter(None, partes))


def _principal(item: Item) -> tuple[str | None, float | None]:
    if item.tipo not in TROCA_POR_CORRETOR:
        return None, None
    cands = item.payload.get("candidatos")
    if not isinstance(cands, list) or not cands:
        return None, None
    c = cands[0]
    cid, score = (c.get("corretor_id"), c.get("score")) if isinstance(c, dict) else (c, None)
    if not isinstance(cid, str):
        return None, None
    try:
        cid = str(uuid.UUID(cid))
    except ValueError:
        return None, None
    return cid, score if isinstance(score, (int, float)) and not isinstance(
        score, bool
    ) and 0 <= score <= 100 else None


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
    principais = {i.id: _principal(i) for i in itens}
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
                corretor_nome=_texto_fila("nome", nome) or None,
                resumo=_resumo_fila(i, nome),
                candidato=s.Candidato(
                    corretor_id=uuid.UUID(cand_id),
                    nome=_texto_fila("nome", nomes.get(cand_id)) or None,
                    score=score,
                )
                if cand_id is not None and cand_id in nomes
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
    achado = db.execute(
        text("SELECT tipo::text, documento FROM corretores WHERE id = :c"), {"c": cid}
    ).first()
    if achado is not None and achado.tipo == "pf" and tipo == "novo_no_portal":
        return Decisao("trocar", cid)  # o CPF não entra no texto da decisão
    if achado is None or achado.tipo != "pj" or achado.documento is None:
        raise ErroDecisao("corretor_indisponivel")
    return Decisao("trocar", achado.documento)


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
    return e.acao


# Chave de cadastro_mudar_status, que trava o CNPJ antes do corretor e do vínculo. Mesma ordem
# aqui, senão as duas transações se cruzam (deadlock).
_TRAVAR_CNPJS = """
    SELECT pg_advisory_xact_lock(
               hashtextextended(format('cadastro:%s:%s', app_current_tenant(), x.cnpj), 0))
      FROM (SELECT DISTINCT d.cnpj FROM ({documentos}) d(cnpj)
             WHERE d.cnpj IS NOT NULL ORDER BY d.cnpj) x
"""


def travar_corretor(db: Session, corretor_id: uuid.UUID) -> None:
    """Antes de gravar o vínculo do corretor."""
    db.execute(
        text(_TRAVAR_CNPJS.format(documentos="SELECT documento FROM corretores WHERE id = :c")),
        {"c": corretor_id},
    )


def travar_decisao(db: Session, fila_id: int, e: s.DecisaoEntrada) -> None:
    """Antes da decisão individual: todo corretor que ela pode ligar, e o documento do novo."""
    db.execute(
        text(
            _TRAVAR_CNPJS.format(
                documentos="""
            SELECT c.documento FROM corretores c JOIN fila_revisao f ON f.id = :f
             WHERE c.id = f.corretor_id OR c.id = CAST(:c AS uuid)
                OR c.id::text IN (SELECT k->>'corretor_id'
                                    FROM jsonb_path_query(f.payload, '$.candidatos[*]') k)
            UNION ALL
            SELECT payload->>'documento' FROM fila_revisao WHERE id = :f"""
            )
        ),
        {"f": fila_id, "c": e.corretor_id},
    )


def concluir_pedidos(db: Session) -> s.PedidosConcluidos:
    """Na transação da gravação: conclui os pedidos que as situações gravadas nela resolvem."""
    linha = db.execute(text("SELECT * FROM cadastro_concluir_pela_base()")).mappings().one()
    return s.PedidosConcluidos.model_validate(dict(linha))


def inativacoes(db: Session, status: s.StatusInativacao) -> list[s.SolicitacaoInativacao]:
    linhas = db.execute(
        text(
            "SELECT i.id, i.corretor_id, c.nome AS corretor_nome, c.etapa::text AS etapa,"
            " i.motivo, i.seguradoras, i.data_pedido, i.status, p.nome AS criado_por_nome,"
            " d.nome AS decidido_por_nome, i.decidido_em, i.motivo_decisao"
            " FROM solicitacoes_inativacao i JOIN corretores c ON c.id = i.corretor_id"
            " LEFT JOIN usuarios p ON p.id = i.criado_por"
            " LEFT JOIN usuarios d ON d.id = i.decidido_por"
            " WHERE i.status = :s ORDER BY i.decidido_em DESC NULLS LAST, i.data_pedido, i.id"
        ),
        {"s": status},
    ).mappings()
    return [s.SolicitacaoInativacao.model_validate(dict(i)) for i in linhas]


def decidir_inativacao(
    db: Session, gestor: uuid.UUID, solicitacao: uuid.UUID, e: s.InativacaoDecisao
) -> None:
    """A política solicitacoes_inativacao_aprovar garante "só gestor" e "decisão final"."""
    corretor = db.execute(
        text(
            "UPDATE solicitacoes_inativacao i SET status = :s, motivo_decisao = :m,"
            " decidido_por = :u, decidido_em = now(), etapa_anterior ="
            " (SELECT c.etapa FROM corretores c WHERE c.id = i.corretor_id)"
            " WHERE i.id = :i AND i.status = 'pendente' RETURNING i.corretor_id"
        ),
        {"s": e.decisao, "m": e.motivo, "u": gestor, "i": solicitacao},
    ).scalar()
    if corretor is None:
        existe = db.execute(
            text("SELECT 1 FROM solicitacoes_inativacao WHERE id = :i"), {"i": solicitacao}
        ).scalar()
        raise ErroDecisao("ja_resolvido" if existe else "item_inexistente")
    if e.decisao == "aprovada":
        # encerrado/perdido ficam: trocar a etapa limparia fim_parceria_em (prazo de retenção)
        db.execute(
            text(
                "UPDATE corretores SET etapa = 'inativo' WHERE id = :c"
                " AND etapa NOT IN ('inativo', 'encerrado', 'perdido')"
            ),
            {"c": corretor},
        )


def codigo_sql(erro: DBAPIError) -> str:
    sqlstate = getattr(erro.orig, "sqlstate", None) or ""
    return {"42501": "sem_permissao", "CR404": "item_inexistente", "CR409": "conflito"}.get(
        sqlstate, "banco"
    )


def desfazer(db: Session, fila_id: int) -> None:
    """revisao_desfazer (0008a/0010) restaura o estado de antes e reabre o item. ErroDecisao
    decisao_final (sem estado guardado ou mais de 90 dias), alterado_depois (mudou depois da
    decisão) ou corretor_anonimizado."""
    try:
        with db.begin_nested():
            db.execute(text("SELECT revisao_desfazer(:f)"), {"f": fila_id})
    except DBAPIError as erro:
        if getattr(erro.orig, "sqlstate", None) != "CR409":
            raise
        mensagem = getattr(getattr(erro.orig, "diag", None), "message_primary", None) or ""
        if mensagem.startswith("alterado"):
            raise ErroDecisao("alterado_depois") from None
        if mensagem.startswith("corretor anonimizado"):
            raise ErroDecisao("corretor_anonimizado") from None
        raise ErroDecisao("decisao_final") from None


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
