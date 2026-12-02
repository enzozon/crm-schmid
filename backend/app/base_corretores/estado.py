"""Estado do vínculo corretor × seguradora e alerta SUSEP (spec 011, Q28, Q31, Q32).

`listar_base` roda na transação do chamador (crm_app com app.tenant, ou crm_owner filtrando
tenant_id explícito).
"""

from collections import defaultdict
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Connection, text

POSITIVOS = {"cadastrado", "filial", "produtor", "em_processo"}
# shortcut: ordem fixa em código porque crm_app não lê seguradoras.ordem; trocar por
# `ORDER BY ordem` depois que a 0008a conceder SELECT(ordem)
ORDEM = (
    "bradesco", "suhai", "ezze", "excelsior", "justos", "mapfre", "pottencial",
    "darwin", "sompo", "youse", "zurich", "axa", "metlife",
)  # fmt: skip


def regra_vinculo(
    status_planilha: str, status_verificado: str | None, seguradora_tem_fonte: bool
) -> tuple[str, str]:
    """(estado, regra): a linha da Q28 que decidiu, na ordem em que é avaliada."""
    if status_verificado in POSITIVOS:
        return "confirmado", "Q28.1 confirmado pela fonte"
    if status_planilha in POSITIVOS:
        if seguradora_tem_fonte:
            return "nao_achado_portal", "Q28.2 planilha diz cadastrado, fonte não tem"
        return "so_planilha", "Q28.4 seguradora sem fonte: vale a planilha"
    if status_planilha == "outra_assessoria":
        return "outra_assessoria", "Q28.3 outra assessoria (planilha)"
    if not seguradora_tem_fonte and status_planilha not in ("nao_verificado", "sem_cadastro"):
        return "so_planilha", "Q28.4 seguradora sem fonte: vale a planilha"
    return "sem_cadastro", "Q28.5 sem cadastro"


def estado_vinculo(
    status_planilha: str, status_verificado: str | None, seguradora_tem_fonte: bool
) -> str:
    return regra_vinculo(status_planilha, status_verificado, seguradora_tem_fonte)[0]


def mascarar_documento(documento: str | None) -> str | None:
    """CNPJ (14 dígitos) como está; CPF só `***.XXX.XXX-**` (miolo); outro tamanho: `***`."""
    if documento is None:
        return None
    d = "".join(ch for ch in documento if ch.isdigit())
    if len(d) == 14:
        return d
    return f"***.{d[3:6]}.{d[6:9]}-**" if len(d) == 11 else "***"


def susep_alerta(susep_situacao: str | None, susep_consultada_em: datetime | None) -> str | None:
    if susep_consultada_em is None:
        return None
    if susep_situacao is None:
        return "nao_encontrada"
    return None if susep_situacao.strip().upper() in ("ATIVO", "ATIVA") else "suspensa"


def _norm(s: str) -> str:
    return " ".join(s.split()).casefold()


def listar_base(conn: Connection, tenant: UUID) -> list[dict[str, Any]]:
    def sql(q: str) -> Any:
        return conn.execute(text(q), {"t": tenant})

    codigos = [r.codigo for r in sql("SELECT codigo FROM seguradoras")]
    pos = {c: i for i, c in enumerate(ORDEM)}
    codigos.sort(key=lambda c: (pos.get(c, len(ORDEM)), c))
    com_fonte = {
        r.seguradora
        for r in sql(
            "SELECT DISTINCT seguradora FROM vinculos_seguradora"
            " WHERE tenant_id = :t AND fonte IN ('portal', 'csv')"
        )
    }
    por_corretor: dict[UUID, dict[str, Any]] = defaultdict(dict)
    for v in sql(
        "SELECT corretor_id, seguradora, status_planilha::text AS sp,"
        " status_verificado::text AS sv, fonte::text AS fonte, codigo_na_seguradora AS cod"
        " FROM vinculos_seguradora WHERE tenant_id = :t"
    ):
        por_corretor[v.corretor_id][v.seguradora] = v

    itens = []
    for c in sql(
        "SELECT id, nome, documento, situacao_receita, razao_social_receita,"
        " nome_fantasia_receita, cidade, uf,"
        " municipio_receita, uf_receita, susep_situacao, susep_consultada_em"
        " FROM corretores WHERE tenant_id = :t AND anonimizado_em IS NULL"
        " ORDER BY coalesce(razao_social_receita, nome), id"
    ):
        razao = c.razao_social_receita or c.nome
        fantasia = c.nome_fantasia_receita or (
            c.nome if c.nome and _norm(c.nome) != _norm(razao) else None
        )
        vinculos = {}
        for cod in codigos:
            v = por_corretor[c.id].get(cod)
            sp = v.sp if v else "nao_verificado"
            vinculos[cod] = {
                "estado": estado_vinculo(sp, v.sv if v else None, cod in com_fonte),
                "fonte": v.fonte if v else None,
                "texto_planilha": None if sp == "nao_verificado" else sp,
                "status_planilha": sp,
                "tag": (v.sv if v else None) or (None if sp == "nao_verificado" else sp),
                "status_verificado": v.sv if v else None,
                "codigo": v.cod if v else None,
                "seguradora_tem_fonte": cod in com_fonte,
            }
        itens.append(
            {
                "id": str(c.id),
                "razao_social": razao,
                "documento_mascarado": mascarar_documento(c.documento),
                "situacao_receita": c.situacao_receita,
                "nome_fantasia": fantasia,
                "cidade": c.cidade or c.municipio_receita,
                "uf": c.uf or c.uf_receita,
                "susep_alerta": susep_alerta(c.susep_situacao, c.susep_consultada_em),
                "susep_situacao": c.susep_situacao,
                "vinculos": vinculos,
            }
        )
    return itens
