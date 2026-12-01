"""Cruzamento de uma lista de seguradora com a base (spec 010, regras 10–12).

Roda como crm_owner na transação do chamador (uma só por arquivo). Só CNPJ ou alias aprovado
gravam vínculo verificado; casamento por nome vira alias pendente + item match_nome, nunca
vínculo. Ausência numa fonte parcial vira "conferir no portal", nunca divergência.
"""

import json
from collections import Counter
from datetime import date
from uuid import UUID

from sqlalchemy import Connection

from app.base_corretores.importador import _Carga, inserir_revisao
from app.base_corretores.matcher import CorretorBase, RegistroFonte, casar
from app.base_corretores.planilha import mapear_status

NEGATIVOS = {
    "sem_cadastro", "nao_verificado", "nao_tem_interesse", "outra_assessoria", "nao_aprovado",
}  # fmt: skip


def cruzar(
    conn: Connection,
    tenant: UUID,
    seguradora: str,
    registros: list[RegistroFonte],
    parcial: bool,
    fonte: str = "portal",
) -> Counter[str]:
    """Chaves: registros, auto, pendente, nao_encontrada, match_nome (itens novos),
    divergencia_status (itens novos), conferir_no_portal."""
    carga = _Carga(conn, tenant, date.today())  # fixa app.tenant, seed e usuários de sistema
    nome = next((n for n in carga.seguradoras if n.lower() == seguradora.lower()), None)
    if nome is None:
        raise ValueError("seguradora desconhecida")
    seg = carga.seguradoras[nome]
    base = [
        CorretorBase(*r)
        for r in carga.sql(
            "SELECT id, documento, nome FROM corretores WHERE tenant_id = :t"
            " AND documento IS NOT NULL AND anonimizado_em IS NULL"
        ).all()
    ]
    aprovados = dict(
        carga.sql(
            "SELECT codigo, corretor_id FROM aliases_seguradora WHERE tenant_id = :t"
            " AND seguradora_id = :s AND status_revisao = 'aprovado'",
            s=seg,
        ).all()
    )
    contagem: Counter[str] = Counter(registros=len(registros))
    casados: set[UUID] = set()
    for r in casar(registros, base, aprovados):
        reg = r.registro
        contagem[r.status] += 1
        if r.status != "auto":
            carga.sql(
                "INSERT INTO aliases_seguradora"
                " (tenant_id, seguradora_id, codigo, nome_na_seguradora, confianca, status_revisao)"
                " VALUES (:t, :s, :cod, :n, :conf, 'pendente')"
                " ON CONFLICT (tenant_id, seguradora_id, codigo) DO UPDATE"
                " SET nome_na_seguradora = EXCLUDED.nome_na_seguradora,"
                " confianca = EXCLUDED.confianca"
                " WHERE aliases_seguradora.status_revisao = 'pendente'",
                s=seg,
                cod=reg.codigo,
                n=reg.nome,
                conf=r.candidatos[0].score if r.candidatos else None,
            )
            if r.status == "pendente":
                payload = {
                    "seguradora": nome,
                    "codigo": reg.codigo,
                    "nome_na_seguradora": reg.nome,
                    "pre_aprovar": r.pre_aprovar,
                    "candidatos": [
                        {"corretor_id": str(c.corretor_id), "score": c.score} for c in r.candidatos
                    ],
                }
                # dedup por (seguradora, código), mesmo resolvido: scores podem mudar
                contagem["match_nome"] += carga.sql(
                    "INSERT INTO fila_revisao (tenant_id, tipo, payload)"
                    " SELECT :t, 'match_nome', CAST(:p AS jsonb) WHERE NOT EXISTS"
                    " (SELECT 1 FROM fila_revisao f WHERE f.tenant_id = :t"
                    " AND f.tipo = 'match_nome' AND f.payload->>'seguradora' = :n"
                    " AND f.payload->>'codigo' = :cod)",
                    p=json.dumps(payload, ensure_ascii=False),
                    n=nome,
                    cod=reg.codigo,
                ).rowcount
            continue
        assert r.corretor_id is not None
        casados.add(r.corretor_id)
        mapeado = mapear_status(reg.status_no_portal) if reg.status_no_portal else None
        status = mapeado if mapeado and mapeado != "nao_verificado" else "cadastrado"
        carga.sql(
            "INSERT INTO aliases_seguradora (tenant_id, seguradora_id, codigo,"
            " nome_na_seguradora, corretor_id, confianca, status_revisao)"
            " VALUES (:t, :s, :cod, :n, :c, 100, 'auto')"
            " ON CONFLICT (tenant_id, seguradora_id, codigo) DO UPDATE"
            " SET nome_na_seguradora = EXCLUDED.nome_na_seguradora,"
            " corretor_id = EXCLUDED.corretor_id, confianca = 100, status_revisao = 'auto'"
            " WHERE aliases_seguradora.status_revisao <> 'aprovado'",
            s=seg,
            cod=reg.codigo,
            n=reg.nome,
            c=r.corretor_id,
        )
        planilha = carga.sql(
            "INSERT INTO vinculos_seguradora (tenant_id, corretor_id, seguradora_id,"
            " status_verificado, codigo_na_seguradora, fonte, verificado_em, verificado_por)"
            " VALUES (:t, :c, :s, CAST(:v AS status_vinculo), :cod,"
            " CAST(:f AS fonte_vinculo), now(), :u)"
            " ON CONFLICT (tenant_id, corretor_id, seguradora_id) DO UPDATE"
            " SET status_verificado = EXCLUDED.status_verificado,"
            " codigo_na_seguradora = EXCLUDED.codigo_na_seguradora, fonte = EXCLUDED.fonte,"
            " verificado_em = EXCLUDED.verificado_em, verificado_por = EXCLUDED.verificado_por"
            " RETURNING status_planilha",
            c=r.corretor_id,
            s=seg,
            v=status,
            cod=reg.codigo,
            f=fonte,
            u=carga.importacao,
        ).scalar_one()
        if planilha in NEGATIVOS and planilha != status:
            contagem["divergencia_status"] += inserir_revisao(
                conn,
                tenant,
                "divergencia_status",
                r.corretor_id,
                {
                    "seguradora": nome,
                    "motivo": "cadastrado_na_fonte",
                    "codigo": reg.codigo,
                    "status_planilha": planilha,
                    "status_verificado": status,
                },
            )
    ausentes = carga.sql(
        "SELECT v.corretor_id, v.status_planilha FROM vinculos_seguradora v"
        " JOIN corretores c ON c.tenant_id = v.tenant_id AND c.id = v.corretor_id"
        " WHERE v.tenant_id = :t AND v.seguradora_id = :s AND c.anonimizado_em IS NULL"
        " AND v.status_planilha IN ('cadastrado', 'filial')",
        s=seg,
    ).all()
    for corretor, planilha in ausentes:
        if corretor in casados:
            continue
        if parcial:
            contagem["conferir_no_portal"] += 1
            continue
        contagem["divergencia_status"] += inserir_revisao(
            conn,
            tenant,
            "divergencia_status",
            corretor,
            {"seguradora": nome, "motivo": "ausente_na_fonte", "status_planilha": planilha},
        )
    return contagem
