"""Relatórios xlsx da base de corretores (spec 011, "Relatórios"), lidos do banco.

Contêm dado real: só gravados em disco (dados-reais/relatorios/), nunca impressos. Rodam como
crm_owner (a política dele não filtra tenant: todo SELECT filtra tenant_id).
"""

from collections import Counter
from collections.abc import Iterable, Sequence
from datetime import date
from pathlib import Path
from typing import Any
from uuid import UUID

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from sqlalchemy import Connection, text

from app.base_corretores.cruzamento import ResultadoCruzamento
from app.base_corretores.dias_uteis import proxima_visita
from app.base_corretores.estado import listar_base, regra_vinculo
from app.base_corretores.receita import INATIVAS

CADASTRO = {"cadastrado", "filial", "produtor"}
ROTULOS = {
    "cadastrado": "Cadastrado", "filial": "Filial", "em_processo": "Em processo",
    "outra_assessoria": "Outra Assessoria", "nao_tem_interesse": "Não tem interesse",
    "sem_cadastro": "Sem cadastro", "nao_aprovado": "Não aprovado", "produtor": "Produtor",
    "nao_verificado": "",
}  # fmt: skip


COLUNAS_REGRAS = (
    "razao_social", "cnpj", "seguradora", "status_planilha", "status_fonte", "fonte",
    "origem_cnpj", "susep_situacao", "situacao_receita", "estado", "regra",
)  # fmt: skip


def _sql(conn: Connection, tenant: UUID, sql: str, **p: Any) -> Any:
    return conn.execute(text(sql), {"t": tenant, **p})


def _aba(
    wb: Workbook, titulo: str, cabecalho: Sequence[str], linhas: Iterable[Sequence[Any]]
) -> None:
    """Texto sempre como texto: nome vindo de portal/CSV começando com "=" não vira fórmula, e
    caractere de controle ilegal no XML sai."""
    ws = wb.create_sheet(titulo)
    for linha in (cabecalho, *linhas):
        ws.append([ILLEGAL_CHARACTERS_RE.sub("", v) if isinstance(v, str) else v for v in linha])
        for celula in ws[ws.max_row]:
            if isinstance(celula.value, str):
                celula.data_type = "s"
    ws.freeze_panes = "A2"


def _salvar(wb: Workbook, saida: Path) -> None:
    wb.remove(wb.worksheets[0])  # aba vazia padrão
    saida.parent.mkdir(parents=True, exist_ok=True)
    wb.save(saida)


def _seguradora(conn: Connection, tenant: UUID, codigo: str) -> tuple[str, str]:
    nome = _sql(
        conn, tenant, "SELECT nome FROM seguradoras WHERE codigo = :s", s=codigo
    ).scalar_one_or_none()
    if nome is None:
        raise ValueError("seguradora desconhecida")
    return codigo, nome


def _nomes(conn: Connection, tenant: UUID) -> list[str]:
    """Seguradoras da planilha (colunas dos relatórios), na ordem dela."""
    return list(
        _sql(
            conn, tenant, "SELECT nome FROM seguradoras WHERE ordem IS NOT NULL ORDER BY ordem"
        ).scalars()
    )


def gerar_cruzamento_xlsx(
    conn: Connection,
    tenant: UUID,
    seguradora: str,
    saida: Path,
    resultado: ResultadoCruzamento,
    codigos: Iterable[str],
    parcial: bool = False,
) -> None:
    """Escopo = o arquivo cruzado agora (`codigos` e o resultado de `cruzar`), não o acumulado."""
    seg, nome = _seguradora(conn, tenant, seguradora)
    contagem = resultado.contagem
    cods = sorted(set(codigos))
    corretores = {
        r.id: r
        for r in _sql(
            conn, tenant, "SELECT id, nome, documento FROM corretores WHERE tenant_id = :t"
        )
    }
    casadas = _sql(
        conn, tenant,
        "SELECT a.codigo, a.nome_na_seguradora, c.nome, c.documento, a.status_revisao,"
        " v.status_planilha, v.status_verificado FROM aliases_seguradora a"
        " JOIN corretores c ON c.tenant_id = a.tenant_id AND c.id = a.corretor_id"
        " LEFT JOIN vinculos_seguradora v ON v.tenant_id = a.tenant_id"
        " AND v.corretor_id = a.corretor_id AND v.seguradora = a.seguradora"
        " WHERE a.tenant_id = :t AND a.seguradora = :s AND a.codigo = ANY(:cods)"
        " AND a.status_revisao IN ('auto', 'aprovado') ORDER BY a.codigo",
        s=seg, cods=cods,
    ).all()  # fmt: skip
    revisar = []
    for (p,) in _sql(
        conn, tenant,
        "SELECT payload FROM fila_revisao WHERE tenant_id = :t AND tipo = 'match_nome'"
        " AND decisao IS NULL AND payload->>'seguradora' = :n"
        " AND payload->>'codigo' = ANY(:cods) ORDER BY payload->>'codigo', id",
        n=nome, cods=cods,
    ):  # fmt: skip
        linha: list[Any] = [p["codigo"], p["nome_na_seguradora"], "sim" if p["pre_aprovar"] else ""]
        for c in p["candidatos"]:
            b = corretores.get(UUID(c["corretor_id"]))
            linha += [f"{b.nome} ({b.documento})" if b else c["corretor_id"], c["score"]]
        revisar.append(linha)
    so_seguradora = _sql(
        conn, tenant,
        "SELECT a.codigo, a.nome_na_seguradora FROM aliases_seguradora a"
        " WHERE a.tenant_id = :t AND a.seguradora = :s AND a.corretor_id IS NULL"
        " AND a.codigo = ANY(:cods) AND NOT EXISTS (SELECT 1 FROM fila_revisao f"
        " WHERE f.tenant_id = :t AND f.tipo = 'match_nome' AND f.decisao IS NULL"
        " AND f.payload->>'seguradora' = :n AND f.payload->>'codigo' = a.codigo)"
        " ORDER BY a.codigo",
        s=seg, n=nome, cods=cods,
    ).all()  # fmt: skip
    # ausentes = exatamente os que cruzar() não casou nesta execução
    ausentes = set(resultado.ausentes)
    so_base = _sql(
        conn, tenant,
        "SELECT c.nome, c.documento, v.status_planilha FROM vinculos_seguradora v"
        " JOIN corretores c ON c.tenant_id = v.tenant_id AND c.id = v.corretor_id"
        " WHERE v.tenant_id = :t AND v.seguradora = :s"
        " AND v.corretor_id = ANY(CAST(:ids AS uuid[])) ORDER BY c.nome",
        s=seg, ids=list(ausentes),
    ).all()  # fmt: skip
    divergencias = [
        r[2:]
        for r in _sql(
            conn, tenant,
            "SELECT f.corretor_id, f.payload->>'codigo' AS cod, c.nome, c.documento,"
            " f.payload->>'motivo', f.payload->>'status_planilha',"
            " f.payload->>'status_verificado', f.payload->>'codigo' FROM fila_revisao f"
            " JOIN corretores c ON c.tenant_id = f.tenant_id AND c.id = f.corretor_id"
            " WHERE f.tenant_id = :t AND f.tipo = 'divergencia_status' AND f.decisao IS NULL"
            " AND f.payload->>'seguradora' = :n AND f.payload ? 'motivo' ORDER BY c.nome, f.id",
            n=nome,
        )
        if r.cod in cods or (r.cod is None and not parcial and r.corretor_id in ausentes)
    ]  # fmt: skip
    titulo_base = "Conferir no portal" if parcial else "Só na base"
    total, auto = contagem["registros"], contagem["auto"]
    wb = Workbook()
    _aba(wb, "Casadas", ("Código", "Nome na seguradora", "Corretora", "CNPJ", "Método",
                         "Status planilha", "Status verificado"), casadas)  # fmt: skip
    _aba(wb, "Revisar", ("Código", "Nome na seguradora", "Pré-aprovar", "Candidato 1", "Score 1",
                         "Candidato 2", "Score 2", "Candidato 3", "Score 3"), revisar)  # fmt: skip
    _aba(wb, "Só na seguradora", ("Código", "Nome na seguradora"), so_seguradora)
    _aba(wb, titulo_base, ("Corretora", "CNPJ", "Status planilha"), so_base)
    _aba(wb, "Divergência de status", ("Corretora", "CNPJ", "Motivo", "Status planilha",
                                       "Status verificado", "Código"), divergencias)  # fmt: skip
    _aba(wb, "Resumo", ("Indicador", "Valor"), [
        ("Seguradora", nome),
        ("Registros na fonte", total),
        ("Casados (automático)", auto),
        ("Por nome (revisão)", contagem["pendente"]),
        ("Não encontrados na base", contagem["nao_encontrada"]),
        ("Códigos ambíguos", contagem["codigo_ambiguo"]),
        (titulo_base, len(so_base)),
        ("Divergência de status", len(divergencias)),
        ("Cobertura (%)", round(100 * auto / total, 1) if total else 0.0),
    ])  # fmt: skip
    _salvar(wb, saida)


def _resultado(planilha: str, verificado: str | None) -> str:
    if verificado is None:
        return "não verificado"
    confere = planilha == verificado or {planilha, verificado} <= CADASTRO
    return "confere" if confere else "diverge"


def gerar_conferencia_xlsx(
    conn: Connection, tenant: UUID, saida: Path, hoje: date | None = None
) -> None:
    hoje = hoje or date.today()
    corretores = _sql(
        conn, tenant,
        "SELECT c.id, c.nome, c.documento, c.cidade, c.situacao_receita, c.ultima_visita,"
        " c.intervalo_visita_dias, EXISTS (SELECT 1 FROM contatos_corretor k"
        " WHERE k.tenant_id = c.tenant_id AND k.corretor_id = c.id) AS tem_contato"
        " FROM corretores c WHERE c.tenant_id = :t AND c.anonimizado_em IS NULL ORDER BY c.nome",
    ).all()  # fmt: skip
    seguradoras = _nomes(conn, tenant)
    vinculos: dict[UUID, dict[str, Any]] = {}
    for v in _sql(
        conn, tenant,
        "SELECT v.corretor_id, s.nome AS seguradora, v.status_planilha, v.status_verificado,"
        " v.fonte, v.verificado_em FROM vinculos_seguradora v JOIN seguradoras s"
        " ON s.codigo = v.seguradora WHERE v.tenant_id = :t",
    ):  # fmt: skip
        vinculos.setdefault(v.corretor_id, {})[v.seguradora] = v
    matriz: list[tuple[Any, ...]] = []
    detalhe: list[tuple[Any, ...]] = []
    acoes: list[tuple[Any, ...]] = []
    divergencias: Counter[str] = Counter()
    verificados = total_vinculos = 0
    inativas = sem_contato = sem_cidade = atrasadas = 0
    for c in corretores:
        celulas = []
        for s in seguradoras:
            v = vinculos.get(c.id, {}).get(s)
            if v is None:
                celulas.append("")
                continue
            res = _resultado(v.status_planilha, v.status_verificado)
            celulas.append(res)
            total_vinculos += 1
            verificados += v.status_verificado is not None
            verificado_em = v.verificado_em.replace(tzinfo=None) if v.verificado_em else None
            detalhe.append((c.nome, c.documento, s, v.status_planilha, v.status_verificado,
                            v.fonte, verificado_em, res))  # fmt: skip
            if res == "diverge":
                divergencias[s] += 1
                detalhe_acao = (
                    f"{s}: planilha {v.status_planilha}, verificado {v.status_verificado}"
                )
                acoes.append(("Conferir status", c.nome, c.documento, detalhe_acao))
        matriz.append((c.nome, c.documento, c.cidade, *celulas))
        if c.situacao_receita in INATIVAS:
            inativas += 1
            acoes.append(("Inativar? (Receita)", c.nome, c.documento, c.situacao_receita))
        if not c.tem_contato:
            sem_contato += 1
            acoes.append(("Cadastrar contato", c.nome, c.documento, ""))
        if not c.cidade:
            sem_cidade += 1
            acoes.append(("Preencher cidade", c.nome, c.documento, ""))
        proxima = proxima_visita(c.ultima_visita, c.intervalo_visita_dias)
        if proxima and proxima < hoje:
            atrasadas += 1
            acoes.append(("Visita atrasada", c.nome, c.documento, proxima))
    pct = round(100 * verificados / total_vinculos, 1) if total_vinculos else 0.0
    wb = Workbook()
    _aba(wb, "Matriz", ("Corretora", "CNPJ", "Cidade", *seguradoras), matriz)
    _aba(wb, "Vínculos", ("Corretora", "CNPJ", "Seguradora", "Status planilha",
                          "Status verificado", "Fonte", "Verificado em", "Resultado"),
         detalhe)  # fmt: skip
    _aba(wb, "KPIs", ("Indicador", "Valor"), [
        ("Corretoras", len(corretores)),
        ("Vínculos verificados (%)", pct),
        *((f"Divergências — {s}", divergencias[s]) for s in seguradoras),
        ("Inativas na Receita", inativas),
        ("Sem contato", sem_contato),
        ("Sem cidade", sem_cidade),
        ("Visitas atrasadas", atrasadas),
    ])  # fmt: skip
    _aba(wb, "Ações", ("Ação", "Corretora", "CNPJ", "Detalhe"), acoes)
    _salvar(wb, saida)


def gerar_base_digital_xlsx(conn: Connection, tenant: UUID, saida: Path) -> None:
    """Layout da planilha original; status = verificado quando houver, senão o da planilha."""
    seguradoras = _nomes(conn, tenant)
    status: dict[UUID, dict[str, str]] = {}
    for v in _sql(
        conn, tenant,
        "SELECT v.corretor_id, s.nome, coalesce(v.status_verificado, v.status_planilha) AS st"
        " FROM vinculos_seguradora v JOIN seguradoras s"
        " ON s.codigo = v.seguradora WHERE v.tenant_id = :t",
    ):  # fmt: skip
        status.setdefault(v.corretor_id, {})[v.nome] = ROTULOS[v.st]
    linhas = []
    for c in _sql(
        conn, tenant,
        "SELECT c.*, (SELECT concat_ws(' ', k.nome, k.telefone) FROM contatos_corretor k"
        " WHERE k.tenant_id = c.tenant_id AND k.corretor_id = c.id"
        " ORDER BY k.principal DESC, k.criado_em LIMIT 1) AS contato"
        " FROM corretores c WHERE c.tenant_id = :t AND c.anonimizado_em IS NULL ORDER BY c.nome",
    ):  # fmt: skip
        st = status.get(c.id, {})
        linhas.append((
            c.nome, c.documento, c.cidade, *(st.get(s, "") for s in seguradoras), c.susep,
            c.bairro, c.multicalculo, c.contato, c.ultima_visita, c.intervalo_visita_dias,
            proxima_visita(c.ultima_visita, c.intervalo_visita_dias), c.situacao_receita,
            c.susep_situacao,
        ))  # fmt: skip
    wb = Workbook()
    _aba(wb, "BASE DIGITAL", (
        "Corretoras", "CNPJ", "Cidade", *seguradoras, "Susep", "Bairro", "Multicálculo",
        "Contato", "Ultima Visita", "Dias", "Proxima Visita", "Situação Receita", "Situação SUSEP",
    ), linhas)  # fmt: skip
    _salvar(wb, saida)


def gerar_carga_xlsx(conn: Connection, tenant: UUID, saida: Path) -> None:
    """Só contagens: base, fila de revisão por tipo, Receita e SUSEP por situação."""
    linhas: list[tuple[str, int]] = [
        (f"Corretores — origem {o}", n)
        for o, n in _sql(
            conn, tenant,
            "SELECT origem, count(*) FROM corretores WHERE tenant_id = :t"
            " AND anonimizado_em IS NULL GROUP BY 1 ORDER BY 1",
        )
    ]  # fmt: skip
    for rotulo, sql in (
        ("Revisão", "SELECT tipo::text, count(*) FROM fila_revisao WHERE tenant_id = :t"),
        ("Receita", "SELECT coalesce(situacao_receita, 'não consultada'), count(*) FROM corretores"
                    " WHERE tenant_id = :t AND anonimizado_em IS NULL"),
        ("SUSEP", "SELECT coalesce(susep_situacao, 'não consultada/não encontrada'), count(*)"
                  " FROM corretores WHERE tenant_id = :t AND anonimizado_em IS NULL"),
    ):  # fmt: skip
        linhas += [
            (f"{rotulo} — {k}", n) for k, n in _sql(conn, tenant, sql + " GROUP BY 1 ORDER BY 1")
        ]
    wb = Workbook()
    _aba(wb, "Resumo", ("Indicador", "Valor"), linhas)
    _salvar(wb, saida)


def _doc_relatorio(documento: str | None) -> str | None:
    """CPF (PF) nunca sai inteiro: `***.XXX.XXX-**`; CNPJ sai com 14 dígitos."""
    if documento and len(documento) == 11:
        return f"***.{documento[3:6]}.{documento[6:9]}-**"
    return documento


def _origem_cnpj(confianca: Any, status: str) -> str:
    if status == "aprovado":
        return "aprovado_gestor"
    if confianca is not None and confianca >= 100:
        return "cnpj/base+susep"
    if confianca is not None and confianca >= 95:
        return "fonte_unica"
    return ""


def gerar_regras_xlsx(conn: Connection, tenant: UUID, saida: Path) -> None:
    """Auditoria (Q33): por corretor × seguradora, o que cada fonte disse e qual regra decidiu."""
    origens = {
        (r.seguradora, r.codigo): _origem_cnpj(r.confianca, r.status_revisao)
        for r in _sql(
            conn, tenant,
            "SELECT seguradora, codigo, confianca, status_revisao::text AS status_revisao"
            " FROM aliases_seguradora WHERE tenant_id = :t AND corretor_id IS NOT NULL",
        )
    }  # fmt: skip
    nomes = dict(_sql(conn, tenant, "SELECT codigo, nome FROM seguradoras").all())
    confer: list[tuple[Any, ...]] = []
    sem_susep: list[tuple[Any, ...]] = []
    for c in listar_base(conn, tenant):
        doc = _doc_relatorio(c["documento"])
        if c["susep_alerta"]:
            sem_susep.append((c["razao_social"], doc, c["susep_situacao"], c["susep_alerta"]))
        for seg, v in c["vinculos"].items():
            estado, regra = regra_vinculo(
                v["status_planilha"], v["status_verificado"], v["seguradora_tem_fonte"]
            )
            origem = origens.get((seg, v["codigo"]), "") if v["codigo"] else ""
            confer.append((
                c["razao_social"], doc, nomes.get(seg, seg), v["status_planilha"],
                v["status_verificado"], v["fonte"], origem, c["susep_situacao"],
                c["situacao_receita"], estado, regra,
            ))  # fmt: skip
    por_estado = Counter((r[9], r[2]) for r in confer)
    resumo = [(f"Estado {e} — {s}", n) for (e, s), n in sorted(por_estado.items())]
    resumo += [
        (f"SUSEP alerta — {k}", n) for k, n in sorted(Counter(r[3] for r in sem_susep).items())
    ]
    resumo += [
        (f"Origem CNPJ — {k or 'sem origem'}", n)
        for k, n in sorted(Counter(r[6] for r in confer).items())
    ]
    wb = Workbook()
    _aba(wb, "Conferência", COLUNAS_REGRAS, confer)
    _aba(wb, "Resumo", ("Indicador", "Valor"), resumo)
    _aba(wb, "Sem SUSEP", ("razao_social", "cnpj", "susep_situacao", "susep_alerta"), sem_susep)
    _salvar(wb, saida)
