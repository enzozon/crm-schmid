"""Cruzamento de uma lista de seguradora com a base (spec 011, regras 10–12).

Roda como crm_owner na transação do chamador (uma só por arquivo). Só CNPJ ou alias aprovado
gravam vínculo verificado; casamento por nome vira alias pendente + item match_nome, nunca
vínculo. Ausência numa fonte parcial vira "conferir no portal", nunca divergência. Vínculo
manual só é sobrescrito quando diz "sem cadastro" e a lista, mais nova, traz a corretora como
cadastrada, por CNPJ da própria lista ou alias aprovado e sem status conflitante (spec 033, D5);
código com dois CNPJs no arquivo não liga alias.
"""

import json
from collections import Counter, defaultdict
from datetime import UTC, date, datetime
from typing import Any, NamedTuple
from uuid import UUID

from sqlalchemy import Connection

from app.base_corretores.importador import _Carga, inserir_revisao
from app.base_corretores.matcher import Candidato, CorretorBase, RegistroFonte, casar
from app.base_corretores.planilha import mapear_status_portal

NEGATIVOS = {
    "sem_cadastro", "nao_verificado", "nao_tem_interesse", "outra_assessoria", "nao_aprovado",
}  # fmt: skip


class ResultadoCruzamento(NamedTuple):
    contagem: Counter[str]
    ausentes: list[UUID]  # cadastrado/filial na planilha e não casados nesta execução


def _status(reg: RegistroFonte) -> tuple[str | None, str | None]:
    """(status bruto, status mapeado ou None se desconhecido). Bruto None = fonte sem coluna de
    status (presença = cadastrado); "" = status em branco."""
    if reg.status_no_portal is None:
        return None, "cadastrado"
    bruto = reg.status_no_portal.strip()
    return bruto, mapear_status_portal(bruto)


def _codigo_vinculo(reg: RegistroFonte) -> str | None:
    """Código derivado do nome (MAPFRE) não vai ao vínculo: fica o que já estava."""
    return None if reg.codigo.startswith("nome-") else reg.codigo


def cruzar(
    conn: Connection,
    tenant: UUID,
    seguradora: str,
    registros: list[RegistroFonte],
    parcial: bool,
    fonte: str = "portal",
    extras: dict[str, dict[str, Any]] | None = None,
    lista_em: datetime | None = None,
    *,
    ausente_na_fonte: bool = True,
) -> ResultadoCruzamento:
    """lista_em: data da lista, gravada em verificado_em e comparada com a da marcação manual
    (D5) e com a verificação já gravada (lista mais velha não sobrescreve); None = agora.

    Chaves da contagem: registros, auto, pendente, nao_encontrada, codigo_ambiguo,
    match_nome (itens novos), divergencia_status (itens novos), manual_substituido (D5),
    lista_mais_antiga (vínculo com verificação mais nova que a lista: não mexe),
    ausentes (cadastrado/filial na planilha, fora da fonte e sem verificação mais nova),
    conferir_no_portal (ausentes quando parcial)."""
    carga = _Carga(conn, tenant, date.today())  # fixa app.tenant e usuários de sistema
    seg = seguradora  # chave do CLI == seguradoras.codigo
    nome = carga.sql("SELECT nome FROM seguradoras WHERE codigo = :s", s=seg).scalar_one_or_none()
    if nome is None:
        raise ValueError("seguradora desconhecida")
    base = [
        CorretorBase(*r)
        for r in carga.sql(
            "SELECT id, documento, nome FROM corretores WHERE tenant_id = :t"
            " AND documento IS NOT NULL AND anonimizado_em IS NULL"
        ).all()
    ]
    aprovados: dict[str, UUID] = {}
    anonimos: set[str] = set()  # alias aprovado de corretor anonimizado: volta para revisão
    for codigo, corretor, vivo in carga.sql(
        "SELECT a.codigo, a.corretor_id, c.anonimizado_em IS NULL FROM aliases_seguradora a"
        " JOIN corretores c ON c.tenant_id = a.tenant_id AND c.id = a.corretor_id"
        " WHERE a.tenant_id = :t AND a.seguradora = :s AND a.status_revisao = 'aprovado'",
        s=seg,
    ):
        if vivo:
            aprovados[codigo] = corretor
        else:
            anonimos.add(codigo)
    cnpjs: dict[str, set[str]] = defaultdict(set)
    for reg in registros:
        if doc := (reg.cnpj or reg.cpf):
            cnpjs[reg.codigo].add(doc)
    ambiguos = {codigo for codigo, docs in cnpjs.items() if len(docs) > 1}
    contagem: Counter[str] = Counter(registros=len(registros))
    lista_em = lista_em or datetime.now(UTC)

    def revisar_match(
        reg: RegistroFonte, pre: bool, cands: list[Candidato], motivo: str | None
    ) -> None:
        payload: dict[str, Any] = {
            "seguradora": nome,
            "codigo": reg.codigo,
            "nome_na_seguradora": reg.nome,
            "pre_aprovar": pre,
            "candidatos": [{"corretor_id": str(c.corretor_id), "score": c.score} for c in cands],
        }
        if motivo:
            payload["motivo"] = motivo
        if reg.origem_cnpj:
            payload["origem_cnpj"] = reg.origem_cnpj
        if reg.cnpj_sugerido:
            payload["cnpj_sugerido"] = reg.cnpj_sugerido
            payload["observacao"] = reg.observacao
        ex = (extras or {}).get(reg.codigo, {})
        if ex.get("candidatos_susep"):
            payload["candidatos_susep"] = ex["candidatos_susep"]
        if ex.get("cnpj_resolvido"):
            payload["cnpj_resolvido"] = ex["cnpj_resolvido"]
        # dedup por (seguradora, código, motivo), mesmo resolvido: scores podem mudar
        contagem["match_nome"] += carga.sql(
            "INSERT INTO fila_revisao (tenant_id, tipo, payload)"
            " SELECT :t, 'match_nome', CAST(:p AS jsonb) WHERE NOT EXISTS"
            " (SELECT 1 FROM fila_revisao f WHERE f.tenant_id = :t"
            " AND f.tipo = 'match_nome' AND f.payload->>'seguradora' = :n"
            " AND f.payload->>'codigo' = :cod"
            " AND f.payload->>'motivo' IS NOT DISTINCT FROM CAST(:m AS text))",
            p=json.dumps(payload, ensure_ascii=False),
            n=nome,
            cod=reg.codigo,
            m=motivo,
        ).rowcount

    def alias_pendente(reg: RegistroFonte, confianca: float | None, soltar: bool) -> None:
        """soltar: desliga também alias auto (código ambíguo); aprovado/rejeitado ficam."""
        carga.sql(
            "INSERT INTO aliases_seguradora"
            " (tenant_id, seguradora, codigo, nome_na_seguradora, confianca, status_revisao)"
            " VALUES (:t, :s, :cod, :n, :conf, 'pendente')"
            " ON CONFLICT (tenant_id, seguradora, codigo) DO UPDATE"
            " SET nome_na_seguradora = EXCLUDED.nome_na_seguradora,"
            " confianca = EXCLUDED.confianca, corretor_id = NULL, status_revisao = 'pendente'"
            " WHERE aliases_seguradora.status_revisao = 'pendente'"
            " OR (CAST(:soltar AS boolean) AND aliases_seguradora.status_revisao = 'auto')",
            s=seg,
            cod=reg.codigo,
            n=reg.nome,
            conf=confianca,
            soltar=soltar,
        )

    def divergencia(corretor: UUID, **campos: Any) -> None:
        contagem["divergencia_status"] += inserir_revisao(
            conn, tenant, "divergencia_status", corretor, {"seguradora": nome, **campos}
        )

    def substituir_manual(corretor: UUID, reg: RegistroFonte, manual: Any) -> None:
        """D5: a lista vence. O item novo guarda o antes e o depois; resolvê-lo por UPDATE, junto
        com os manual_diverge ainda abertos do par, grava auditoria_revisao (0010)."""
        carga.sql(
            "UPDATE vinculos_seguradora SET status_verificado = 'cadastrado',"
            " codigo_na_seguradora = COALESCE(:cod, codigo_na_seguradora),"
            " fonte = CAST(:f AS fonte_vinculo),"
            " verificado_em = :em, verificado_por = :u"
            " WHERE tenant_id = :t AND corretor_id = :c AND seguradora = :s",
            cod=_codigo_vinculo(reg),
            f=fonte,
            em=lista_em,
            u=carga.importacao,
            c=corretor,
            s=seg,
        )
        inserir_revisao(
            conn,
            tenant,
            "divergencia_status",
            corretor,
            {
                "seguradora": nome,
                "motivo": "manual_diverge",
                "codigo": reg.codigo,
                "status_planilha": manual.status_planilha,
                "status_manual": manual.status_verificado,
                "status_verificado": "cadastrado",
                # distinguem cada troca na chave da fila
                "manual_em": manual.verificado_em,
                "manual_por": manual.verificado_por,
            },
        )
        carga.sql(
            "UPDATE fila_revisao SET decisao = 'aprovar', resolvido_por = :u, resolvido_em = now(),"
            " payload = payload || jsonb_build_object('decisao_lote', 'D5')"
            " WHERE tenant_id = :t AND corretor_id = :c AND tipo = 'divergencia_status'"
            " AND decisao IS NULL AND payload->>'motivo' = 'manual_diverge'"
            " AND payload->>'seguradora' = :n",
            u=carga.importacao,
            c=corretor,
            n=nome,
        )
        contagem["manual_substituido"] += 1

    casados: set[UUID] = set()
    por_nome: set[UUID] = set()  # candidatos de match_nome: achados só pelo nome, não ausentes
    ambiguos_regs: dict[str, tuple[RegistroFonte, list[Candidato]]] = {}
    resultados = casar(registros, base, aprovados)
    status_na_lista: dict[UUID, set[str]] = defaultdict(set)
    for r in resultados:
        if r.status == "auto" and r.corretor_id:
            status_na_lista[r.corretor_id].add(_status(r.registro)[1] or "nao_verificado")
    for r in resultados:
        reg = r.registro
        contagem[r.status] += 1
        if r.status != "auto":
            por_nome.update(c.corretor_id for c in r.candidatos)
            alias_pendente(reg, r.candidatos[0].score if r.candidatos else None, soltar=False)
            nova = "cnpj_resolvido" in (extras or {}).get(reg.codigo, {})  # possível nova
            if r.status == "pendente" or reg.codigo in anonimos or nova:
                motivo = (
                    "documento_diverge"
                    if r.metodo == "alias"
                    else ("alias_anonimizado" if reg.codigo in anonimos else None)
                )
                revisar_match(reg, r.pre_aprovar, r.candidatos, motivo)
            continue
        assert r.corretor_id is not None
        casados.add(r.corretor_id)
        if reg.codigo in ambiguos:
            alias_pendente(reg, None, soltar=True)
            ambiguos_regs.setdefault(reg.codigo, (reg, []))[1].append(
                Candidato(r.corretor_id, 100.0)
            )
        else:
            carga.sql(
                "INSERT INTO aliases_seguradora (tenant_id, seguradora, codigo,"
                " nome_na_seguradora, corretor_id, confianca, status_revisao)"
                " VALUES (:t, :s, :cod, :n, :c, :conf, 'auto')"
                " ON CONFLICT (tenant_id, seguradora, codigo) DO UPDATE"
                " SET nome_na_seguradora = EXCLUDED.nome_na_seguradora,"
                " corretor_id = EXCLUDED.corretor_id, confianca = EXCLUDED.confianca,"
                " status_revisao = 'auto'"
                " WHERE aliases_seguradora.status_revisao <> 'aprovado'",
                s=seg,
                cod=reg.codigo,
                n=reg.nome,
                c=r.corretor_id,
                conf=95 if (reg.origem_cnpj or "").startswith("fonte_unica") else 100,
            )
            # a prova (CNPJ/alias aprovado) encerra a revisão por nome do mesmo código
            carga.sql(
                "UPDATE fila_revisao SET decisao = 'fechado_por_cnpj', resolvido_por = :u,"
                " resolvido_em = now(), corretor_id = :c"
                " WHERE tenant_id = :t AND tipo = 'match_nome'"
                " AND decisao IS NULL AND payload->>'seguradora' = :n"
                " AND payload->>'codigo' = :cod",
                u=carga.importacao,
                c=r.corretor_id,
                n=nome,
                cod=reg.codigo,
            )
        bruto, mapeado = _status(reg)
        status = mapeado or "nao_verificado"  # desconhecido nunca vira cadastrado
        planilha = carga.sql(
            "INSERT INTO vinculos_seguradora (tenant_id, corretor_id, seguradora,"
            " status_verificado, codigo_na_seguradora, fonte, verificado_em, verificado_por)"
            " VALUES (:t, :c, :s, CAST(:v AS status_vinculo), :cod,"
            " CAST(:f AS fonte_vinculo), :em, :u)"
            " ON CONFLICT (tenant_id, corretor_id, seguradora) DO UPDATE"
            " SET status_verificado = EXCLUDED.status_verificado,"
            " codigo_na_seguradora = COALESCE(EXCLUDED.codigo_na_seguradora,"
            " vinculos_seguradora.codigo_na_seguradora), fonte = EXCLUDED.fonte,"
            " verificado_em = EXCLUDED.verificado_em, verificado_por = EXCLUDED.verificado_por"
            " WHERE vinculos_seguradora.fonte <> 'manual'"
            " AND (vinculos_seguradora.verificado_em IS NULL"
            " OR vinculos_seguradora.verificado_em <= EXCLUDED.verificado_em)"
            " RETURNING status_planilha",
            c=r.corretor_id,
            s=seg,
            v=status,
            cod=_codigo_vinculo(reg),
            f=fonte,
            em=lista_em,
            u=carga.importacao,
        ).scalar_one_or_none()
        if planilha is None:  # vínculo manual: fora da D5, a discordância vai à revisão
            manual = carga.sql(
                "SELECT fonte, status_planilha, status_verificado, verificado_em, verificado_por"
                " FROM vinculos_seguradora"
                " WHERE tenant_id = :t AND corretor_id = :c AND seguradora = :s FOR UPDATE",
                c=r.corretor_id,
                s=seg,
            ).one()
            if manual.fonte != "manual":  # verificação mais nova que a lista: não rebaixa
                contagem["lista_mais_antiga"] += 1
            elif (
                (status, manual.status_verificado) == ("cadastrado", "sem_cadastro")
                and manual.verificado_em is not None
                and manual.verificado_em < lista_em
                and (r.metodo == "alias" or reg.origem_cnpj is None)  # nome não é prova
                and len(status_na_lista[r.corretor_id]) == 1
            ):
                substituir_manual(r.corretor_id, reg, manual)
            elif manual.status_verificado != status:
                divergencia(
                    r.corretor_id,
                    motivo="manual_diverge",
                    codigo=reg.codigo,
                    status_planilha=manual.status_planilha,
                    status_manual=manual.status_verificado,
                    status_verificado=status,
                )
        elif mapeado is None:
            divergencia(
                r.corretor_id,
                motivo="status_desconhecido",
                codigo=reg.codigo,
                status_no_portal=bruto,
                status_planilha=planilha,
                status_verificado=status,
            )
        elif planilha in NEGATIVOS and planilha != status:
            divergencia(
                r.corretor_id,
                motivo=f"{status}_na_fonte",
                codigo=reg.codigo,
                status_planilha=planilha,
                status_verificado=status,
            )
    for reg, cands in ambiguos_regs.values():
        revisar_match(reg, False, cands, "codigo_ambiguo")
    if ambiguos:
        contagem["codigo_ambiguo"] = len(ambiguos)
    ausentes = carga.sql(
        "SELECT v.corretor_id, v.status_planilha FROM vinculos_seguradora v"
        " JOIN corretores c ON c.tenant_id = v.tenant_id AND c.id = v.corretor_id"
        " WHERE v.tenant_id = :t AND v.seguradora = :s AND c.anonimizado_em IS NULL"
        " AND v.status_planilha IN ('cadastrado', 'filial')"
        # faltar numa lista mais velha que a verificação não prova nada
        " AND (v.verificado_em IS NULL OR v.verificado_em <= :em)",
        s=seg,
        em=lista_em,
    ).all()
    por_nome.update(
        carga.sql(
            "SELECT (e->>'corretor_id')::uuid FROM fila_revisao f,"
            " jsonb_array_elements(f.payload->'candidatos') e WHERE f.tenant_id = :t"
            " AND f.tipo = 'match_nome' AND f.decisao IS NULL AND f.resolvido_em IS NULL"
            " AND f.payload->>'seguradora' = :n"
            " AND jsonb_typeof(f.payload->'candidatos') = 'array'",
            n=nome,
        ).scalars()
    )
    fora: list[UUID] = []
    for corretor, planilha in ausentes:
        if corretor in casados or corretor in por_nome:
            continue
        fora.append(corretor)
        contagem["ausentes"] += 1
        if parcial:
            contagem["conferir_no_portal"] += 1
        elif ausente_na_fonte:  # leitura automática (spec 043, ajuste 8): conta a saída à parte
            divergencia(corretor, motivo="ausente_na_fonte", status_planilha=planilha)
    return ResultadoCruzamento(contagem, fora)
