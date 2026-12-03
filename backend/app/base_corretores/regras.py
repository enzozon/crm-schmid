"""Regras de fechamento da base (spec 011, Q14, Q27, Q31), aplicadas depois de cruzar as fontes.

Roda como crm_owner na transação do chamador (como `cruzar`). Idempotente: só age sobre item
aberto, campo vazio e etapa prospecto, então a segunda execução devolve zeros.
"""

from collections import Counter
from datetime import date
from uuid import UUID

from sqlalchemy import Connection

from app.base_corretores.adapters import FONTES
from app.base_corretores.estado import POSITIVOS, susep_alerta
from app.base_corretores.importador import (
    CADASTRO,
    FONTE_SUBSTITUIDA,
    SUFIXO_SUBSTITUIDA,
    _Carga,
    _hash,
)

CHAVES = (
    "fechado_susep_faltando", "fechado_divergencia_status", "fechado_divergencia_susep",
    "cidade_preenchida", "bairro_preenchido", "uf_preenchida", "etapa_ativo",
)  # fmt: skip
_POS = sorted(POSITIVOS)
_PROMOVE = sorted(CADASTRO)  # em_processo ainda não é cadastro: não promove (Q14)


def aplicar_regras(conn: Connection, tenant: UUID) -> Counter[str]:
    carga = _Carga(conn, tenant, date.today())
    contagem: Counter[str] = Counter(dict.fromkeys(CHAVES, 0))

    def fechar(regra: str, filtro: str, **p: object) -> int:
        n: int = carga.sql(
            "UPDATE fila_revisao f SET decisao = :regra, resolvido_por = :u, resolvido_em = now()"
            " WHERE f.tenant_id = :t AND f.decisao IS NULL AND f.resolvido_em IS NULL AND "
            + filtro,
            regra=regra,
            u=carga.importacao,
            **p,
        ).rowcount
        return n

    contagem["fechado_susep_faltando"] = fechar("fechado_regra_q31", "f.tipo = 'susep_faltando'")
    contagem["fechado_divergencia_status"] = fechar(
        "fechado_regra_q27",
        "f.tipo = 'divergencia_status' AND f.payload->>'motivo' LIKE '%\\_na\\_fonte'"
        " AND f.payload->>'motivo' <> 'ausente_na_fonte' AND EXISTS ("
        " SELECT 1 FROM vinculos_seguradora v JOIN seguradoras s ON s.codigo = v.seguradora"
        " WHERE v.tenant_id = f.tenant_id AND v.corretor_id = f.corretor_id"
        " AND s.nome = f.payload->>'seguradora'"
        " AND v.status_verificado::text = ANY(:pos))",
        pos=_POS,
    )
    # susep_alerta decide em Python: uma só definição do alerta
    ids = [
        r.id
        for r in carga.sql(
            "SELECT f.id, c.susep_situacao, c.susep_consultada_em FROM fila_revisao f"
            " JOIN corretores c ON c.tenant_id = f.tenant_id AND c.id = f.corretor_id"
            " WHERE f.tenant_id = :t AND f.tipo = 'divergencia_susep' AND f.decisao IS NULL"
            " AND f.resolvido_em IS NULL AND f.payload->>'motivo' <> 'numero'"
            " AND c.susep_consultada_em IS NOT NULL AND c.anonimizado_em IS NULL"
        )
        if susep_alerta(r.susep_situacao, r.susep_consultada_em) is None
    ]
    if ids:
        contagem["fechado_divergencia_susep"] = fechar(
            "fechado_regra_q31", "f.id = ANY(:ids)", ids=ids
        )

    for campo, coluna, chave in (
        ("cidade", "municipio_receita", "cidade_preenchida"),
        ("bairro", "bairro_receita", "bairro_preenchido"),
        ("uf", "uf_receita", "uf_preenchida"),
    ):
        vazios = carga.sql(
            f"SELECT id, {coluna} AS valor, {campo} AS antigo FROM corretores WHERE tenant_id = :t"
            f" AND anonimizado_em IS NULL AND situacao_receita = 'ATIVA'"
            f" AND coalesce(btrim({campo}), '') = '' AND coalesce(btrim({coluna}), '') <> ''"
        ).all()
        for c in vazios:
            carga.sql(
                f"UPDATE corretores SET {campo} = :v WHERE tenant_id = :t AND id = :c",
                v=c.valor,
                c=c.id,
            )
            # como adotar_receita: o marcador impede a carga seguinte de divergir da planilha
            for chave_proc, fonte, valor in (
                (campo, "receita", c.valor),
                (campo + SUFIXO_SUBSTITUIDA, FONTE_SUBSTITUIDA, (c.antigo or "").strip() or None),
            ):
                carga.sql(
                    "INSERT INTO procedencia_campos (tenant_id, corretor_id, campo, valor_hash,"
                    " fonte) VALUES (:t, :c, :campo, :h, :f)"
                    " ON CONFLICT (tenant_id, corretor_id, campo) DO UPDATE"
                    " SET valor_hash = EXCLUDED.valor_hash, fonte = EXCLUDED.fonte,"
                    " gravado_em = now()",
                    c=c.id,
                    campo=chave_proc,
                    h=_hash(valor),
                    f=fonte,
                )
        contagem[chave] = len(vazios)

    promover = [
        c.id
        for c in carga.sql(
            "SELECT c.id, c.susep_situacao, c.susep_consultada_em FROM corretores c"
            " WHERE c.tenant_id = :t AND c.etapa = 'prospecto' AND c.anonimizado_em IS NULL"
            " AND c.susep_consultada_em IS NOT NULL AND EXISTS ("
            " SELECT 1 FROM vinculos_seguradora v WHERE v.tenant_id = c.tenant_id"
            " AND v.corretor_id = c.id AND v.status_verificado::text = ANY(:pos))",
            pos=_PROMOVE,
        )
        if susep_alerta(c.susep_situacao, c.susep_consultada_em) is None
    ]
    if promover:
        contagem["etapa_ativo"] = carga.sql(
            "UPDATE corretores SET etapa = 'ativo' WHERE tenant_id = :t AND id = ANY(:ids)"
            " AND etapa = 'prospecto'",
            ids=promover,
        ).rowcount
    return contagem


def fechar_ausentes(conn: Connection, tenant: UUID, seguradoras: list[str]) -> Counter[str]:
    """Q38: planilha "Cadastrado" ausente da lista completa da seguradora vira Sem cadastro e o
    item ausente_na_fonte fecha (aprovar, decisao_lote Q38). Vínculo manual não é tocado (o item
    segue aberto). Só `cadastrado`: Filial fica como está (Q39)."""
    carga = _Carga(conn, tenant, date.today())
    contagem: Counter[str] = Counter(
        dict.fromkeys(("vinculo_sem_cadastro", "fechado", "pulado_manual", "pulado_mudou"), 0)
    )
    # o payload é só o filtro: o estado atual do vínculo é que decide (pode ter mudado depois)
    abertos = carga.sql(
        "SELECT f.id, f.corretor_id, s.codigo, v.fonte::text AS fonte,"
        " (v.status_planilha = 'cadastrado' AND coalesce(v.status_verificado::text,"
        " 'nao_verificado') = 'nao_verificado') AS atual FROM fila_revisao f"
        " JOIN seguradoras s ON s.nome = f.payload->>'seguradora'"
        " LEFT JOIN vinculos_seguradora v ON v.tenant_id = f.tenant_id"
        " AND v.corretor_id = f.corretor_id AND v.seguradora = s.codigo"
        " WHERE f.tenant_id = :t AND f.tipo = 'divergencia_status' AND f.decisao IS NULL"
        " AND f.resolvido_em IS NULL AND f.corretor_id IS NOT NULL"
        " AND f.payload->>'motivo' = 'ausente_na_fonte'"
        " AND f.payload->>'status_planilha' = 'cadastrado' AND s.codigo = ANY(:cods)"
        " ORDER BY f.id",
        cods=seguradoras,
    ).all()
    for item in abertos:
        if item.fonte == "manual":
            contagem["pulado_manual"] += 1
            continue
        if not item.atual:  # sem vínculo, planilha mudou ou a fonte já o confirmou
            contagem["pulado_mudou"] += 1
            continue
        carga.sql(
            "UPDATE vinculos_seguradora SET status_verificado = 'sem_cadastro',"
            " fonte = CAST(:f AS fonte_vinculo), verificado_em = now(), verificado_por = :u"
            " WHERE tenant_id = :t AND corretor_id = :c AND seguradora = :s",
            c=item.corretor_id,
            s=item.codigo,
            f=FONTES.get(item.codigo, "portal"),
            u=carga.importacao,
        )
        contagem["vinculo_sem_cadastro"] += 1
        contagem["fechado"] += carga.sql(
            "UPDATE fila_revisao SET decisao = 'aprovar', resolvido_por = :u, resolvido_em = now(),"
            " payload = payload || jsonb_build_object('decisao_lote', 'Q38')"
            " WHERE tenant_id = :t AND id = :i AND decisao IS NULL",
            u=carga.importacao,
            i=item.id,
        ).rowcount
    return contagem
