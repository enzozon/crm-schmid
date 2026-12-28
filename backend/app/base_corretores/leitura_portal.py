"""Leitura automática dos portais: o que fazer com cada registro depois da coleta (spec 043).

Quem já existe segue o `cruzar` de sempre (só vínculo e alias). Quem não existe vira cadastro só
com documento válido do portal, sem par por documento (anonimizado incluído), sem filial na base,
cadastrado no portal, sem nome parecido, ATIVA na Receita (CNPJ) e na SUSEP. O resto vai à
revisão (novo_no_portal); mais de FREIO novos numa leitura mandam todos à revisão. Corretor
cadastrado pelo portal ausente em AUSENCIAS_PARA_SAIDA leituras, em dias diferentes, vira item
saiu_do_portal; o vínculo não muda sozinho.

Receita e SUSEP rodam antes da transação de escrita; dentro dela o documento é conferido de novo
e o INSERT usa ON CONFLICT com releitura. Documento e nome nunca vão a log nem à saída.
"""

import hashlib
import json
import os
from collections import Counter, defaultdict
from datetime import UTC, date, datetime
from typing import Any, Literal, NamedTuple, Protocol
from uuid import UUID
from zoneinfo import ZoneInfo

from rapidfuzz import fuzz
from sqlalchemy import Connection, Engine, text

from app.base_corretores.adapters import FONTES, PARCIAIS
from app.base_corretores.adapters.mapfre_csv import TRUNCADO_EM
from app.base_corretores.cruzamento import _status, cruzar
from app.base_corretores.importador import _Carga, inserir_revisao
from app.base_corretores.matcher import (
    Candidato,
    CorretorBase,
    RegistroFonte,
    _prefixo,
    casar,
)
from app.base_corretores.normalizacao import normalizar_nome
from app.base_corretores.receita import DadosReceita
from app.base_corretores.susep import ATIVAS, RegistroSusep

SEGURADORAS = ("zurich", "ezze", "suhai", "justos", "youse", "mapfre")  # entregas 1 e 3
SEM_DOCUMENTO = frozenset({"zurich", "mapfre"})  # nunca criam cadastro nem contam saída
FREIO = 10
AUSENCIAS_PARA_SAIDA = 3
# Único lugar do limiar de "nome parecido" (ajuste 2). Medido só com nomes fictícios
# (tests/base_corretores/test_leitura_portal.py); o orquestrador mede na base real.
LIMIAR_NOME = int(os.environ.get("CRM_LEITURA_LIMIAR_NOME", "85"))
GENERICAS = frozenset(
    {
        "CORRETORA", "CORRETORES", "CORRETOR", "CORRETAGEM", "CORRETAGENS", "SEGUROS",
        "SEGURO", "SEGURADORA", "ADMINISTRADORA", "ADMINISTRACAO", "CONSULTORIA",
        "ASSESSORIA", "PLANEJAMENTO", "LTDA", "ME", "EPP", "EIRELI", "SA", "S", "A", "CIA",
        "COMPANHIA", "E", "&", "DE", "DA", "DO", "DAS", "DOS", "EM", "SOCIEDADE", "SOC",
        "SERVICOS", "NEGOCIOS", "GRUPO",
    }
)  # fmt: skip


class ListaDiferente(ValueError):
    pass


class Consultas(Protocol):
    def receita(self, cnpj: str) -> DadosReceita | None: ...

    def susep(self, documento: str) -> RegistroSusep | None | Literal["falha"]: ...


class Base(NamedTuple):
    corretores: list[CorretorBase]  # vivos com documento (como no cruzar)
    documentos: frozenset[str]  # todos, anonimizados não têm documento
    hashes: frozenset[str]  # documento_hash dos anonimizados (só PJ)
    raizes: frozenset[str]  # raiz de 8 dígitos dos CNPJ vivos
    nomes: list[tuple[UUID, str]]  # (id, nome sem palavras genéricas) dos vivos
    aprovados: dict[str, UUID]  # alias aprovado desta seguradora
    itens: frozenset[tuple[str, str | None]]  # (código, documento) de novo_no_portal
    razoes: list[CorretorBase] = []  # os vivos, pela razão social da Receita
    recusados: frozenset[str] = frozenset()  # alias rejeitado ou match_nome decidido nova
    aliases_nome: dict[str, frozenset[UUID]] = {}  # nome normalizado -> corretores (código real)


class Avaliacao(NamedTuple):
    reg: RegistroFonte
    documento: str | None
    motivo: str | None  # None = apta a criar
    candidatos: list[Candidato] = []
    susep: RegistroSusep | None = None
    receita: DadosReceita | None = None


class Resultado(NamedTuple):
    contagem: Counter[str]
    total: int


def chave_nome(nome: str) -> str:
    tokens = normalizar_nome(nome).split()
    sem = [t for t in tokens if t not in GENERICAS]
    return " ".join(sem or tokens)


def parecidos(nome: str, nomes: list[tuple[UUID, str]]) -> list[Candidato]:
    alvo = chave_nome(nome)
    pontos = ((i, float(fuzz.token_set_ratio(alvo, outro))) for i, outro in nomes)
    return sorted((Candidato(i, s) for i, s in pontos if s >= LIMIAR_NOME), key=lambda c: -c.score)[
        :3
    ]


def _hash(documento: str) -> str:
    return hashlib.sha256(documento.encode()).hexdigest()


def pf_codigo(cpf: str) -> str:
    """Mesmo código de listas._linha e _portal_csv: CPF nunca vira código."""
    return "pf-" + _hash(cpf)[:12]


def _fixar(conn: Connection, tenant: UUID) -> None:
    conn.execute(text("SELECT set_config('app.tenant', :t, true)"), {"t": str(tenant)})


def _nome_seguradora(conn: Connection, seguradora: str) -> str:
    return str(
        conn.execute(
            text("SELECT nome FROM seguradoras WHERE codigo = :s"), {"s": seguradora}
        ).scalar_one()
    )


def carregar_base(conn: Connection, tenant: UUID, seguradora: str) -> Base:
    _fixar(conn, tenant)
    p = {"t": tenant, "s": seguradora}
    linhas = conn.execute(
        text(
            "SELECT id, tipo::text, documento, documento_hash, nome, razao_social_receita,"
            " anonimizado_em IS NOT NULL FROM corretores WHERE tenant_id = :t"
        ),
        p,
    ).all()
    vivos = [r for r in linhas if not r[6] and r[2]]
    nome_seg = _nome_seguradora(conn, seguradora)
    itens = conn.execute(
        text(
            "SELECT payload->>'codigo', payload->>'documento' FROM fila_revisao"
            " WHERE tenant_id = :t AND tipo = 'novo_no_portal' AND payload->>'seguradora' = :n"
        ),
        {"t": tenant, "n": nome_seg},
    ).all()
    aprovados: dict[str, UUID] = dict(
        conn.execute(
            text(
                "SELECT a.codigo, a.corretor_id FROM aliases_seguradora a JOIN corretores c"
                " ON c.tenant_id = a.tenant_id AND c.id = a.corretor_id"
                " WHERE a.tenant_id = :t AND a.seguradora = :s AND a.status_revisao = 'aprovado'"
                " AND c.anonimizado_em IS NULL"
            ),
            p,
        ).all()
    )
    aliases_nome: dict[str, set[UUID]] = defaultdict(set)
    for nome_alias, corretor_id in conn.execute(
        text(
            "SELECT a.nome_na_seguradora, a.corretor_id FROM aliases_seguradora a"
            " JOIN corretores c ON c.tenant_id = a.tenant_id AND c.id = a.corretor_id"
            " WHERE a.tenant_id = :t AND a.seguradora = :s"
            " AND a.codigo NOT LIKE 'nome-%'"
            " AND a.status_revisao IN ('aprovado', 'auto')"
            " AND a.nome_na_seguradora IS NOT NULL AND c.anonimizado_em IS NULL"
        ),
        p,
    ).all():
        if norm := normalizar_nome(nome_alias):
            aliases_nome[norm].add(corretor_id)
    return Base(
        corretores=[CorretorBase(r[0], r[2], r[4]) for r in vivos],
        documentos=frozenset(r[2] for r in linhas if r[2]),
        hashes=frozenset(r[3] for r in linhas if r[3]),
        raizes=frozenset(r[2][:8] for r in vivos if r[1] == "pj"),
        nomes=[(r[0], chave_nome(n)) for r in vivos for n in (r[4], r[5]) if n],
        aprovados=aprovados,
        itens=frozenset((c, d) for c, d in itens),
        razoes=[CorretorBase(r[0], r[2], r[5]) for r in vivos if r[5]],
        recusados=frozenset(
            conn.execute(
                text(
                    "SELECT codigo FROM aliases_seguradora WHERE tenant_id = :t"
                    " AND seguradora = :s AND status_revisao = 'rejeitado'"
                    " UNION"
                    " SELECT payload->>'codigo' FROM fila_revisao WHERE tenant_id = :t"
                    " AND tipo = 'match_nome' AND payload->>'seguradora' = :n"
                    " AND decisao = 'nova' AND payload->>'codigo' IS NOT NULL"
                ),
                {"t": tenant, "s": seguradora, "n": nome_seg},
            ).scalars()
        ),
        aliases_nome={k: frozenset(v) for k, v in aliases_nome.items()},
    )


def _inferir_doc(reg: RegistroFonte, doc: str, origem: str) -> RegistroFonte:
    pf = len(doc) == 11
    return reg._replace(
        origem_cnpj=origem,
        cnpj=None if pf else doc,
        cpf=doc if pf else None,
    )


def resolver_cortados(
    registros: list[RegistroFonte], base: Base
) -> tuple[list[RegistroFonte], set[UUID]]:
    """Lista só com o nome cortado (MAPFRE). Primeiro casa pelo nome exato já ligado a um código
    real da seguradora (sem outro candidato quando truncado); depois, um único corretor candidato,
    e pelo prefixo, recebe o documento como inferido (nome não é prova); o resto segue sem
    documento, para a revisão.
    Devolve também todos os candidatos: estão na lista, para a trava de composição."""
    nomes = base.corretores + base.razoes
    por_id = {b.id: b.documento for b in base.corretores}
    bloqueados = {*base.aprovados, *base.recusados}
    saida: list[RegistroFonte] = []
    candidatos: set[UUID] = set()
    for reg in registros:
        reg = reg._replace(truncado_em=TRUNCADO_EM)
        ids = {c.corretor_id for c in casar([reg], nomes, {})[0].candidatos}
        candidatos |= ids
        alias_ids = base.aliases_nome.get(normalizar_nome(reg.nome))
        if alias_ids:
            if len(alias_ids) == 1 and reg.codigo not in bloqueados:
                cid = next(iter(alias_ids))
                truncado = len(reg.nome.strip()) >= TRUNCADO_EM
                if (not truncado or not (ids - {cid})) and (doc := por_id.get(cid)):
                    candidatos.add(cid)
                    saida.append(_inferir_doc(reg, doc, "fonte_unica_alias"))
                    continue
            saida.append(reg)
            continue
        prefixo = _prefixo(reg)
        # cortado com uma palavra só no prefixo é pouco para casar sozinho
        curto = len(reg.nome.strip()) >= TRUNCADO_EM and len(prefixo.split()) < 2
        if len(ids) == 1 and not curto and reg.codigo not in bloqueados:
            achados = [
                b
                for b in nomes
                if b.id in ids and f"{normalizar_nome(b.nome)} ".startswith(f"{prefixo} ")
            ]
            if achados:
                reg = _inferir_doc(reg, achados[0].documento, "fonte_unica_nome")
        saida.append(reg)
    return saida, candidatos


def _tem_item(itens: frozenset[tuple[str, str | None]], codigo: str, doc: str | None) -> bool:
    # CPF sai do item decidido: o pf-<hash> do código já prova o mesmo documento
    return (codigo, doc) in itens or (codigo.startswith("pf-") and (codigo, None) in itens)


def triar(
    registros: list[RegistroFonte],
    seguradora: str,
    base: Base,
    *,
    outros_cnpjs: set[str] | None = None,
) -> list[Avaliacao]:
    """Registros sem par: apta (motivo None) ou motivo da revisão. Quem casa, é anonimizado ou
    já tem item novo_no_portal (aberto ou decidido) fica de fora."""
    saida: list[Avaliacao] = []
    documentos_lote = {r.cnpj for r in registros if r.cnpj} | (outros_cnpjs or set())
    raizes_lote = Counter(d[:8] for d in documentos_lote)
    for r in casar(registros, base.corretores, base.aprovados):
        reg = r.registro
        doc = reg.cnpj or reg.cpf
        if r.status != "nao_encontrada":
            continue  # casou ou virou match_nome no cruzar
        if doc and (doc in base.documentos or _hash(doc) in base.hashes):
            continue  # anonimizado nunca renasce nem volta à fila
        if _tem_item(base.itens, reg.codigo, doc):
            continue
        if seguradora in SEM_DOCUMENTO or not doc:
            saida.append(Avaliacao(reg, doc, "sem_documento"))
            continue
        if cands := parecidos(reg.nome, base.nomes):
            saida.append(Avaliacao(reg, doc, "nome_parecido", cands))
            continue
        if _status(reg)[1] != "cadastrado":
            saida.append(Avaliacao(reg, doc, "status"))
            continue
        if reg.cnpj and (reg.cnpj[:8] in base.raizes or raizes_lote[reg.cnpj[:8]] > 1):
            saida.append(Avaliacao(reg, doc, "filial"))
            continue
        saida.append(Avaliacao(reg, doc, None))
    return saida


def _consultar_um(av: Avaliacao, consultas: Consultas) -> Avaliacao:
    assert av.documento is not None
    receita: DadosReceita | None = None
    if av.reg.cnpj:
        receita = consultas.receita(av.reg.cnpj)
        if receita is None:
            return av._replace(motivo="indisponivel")
        if (receita.situacao or "").upper() != "ATIVA":
            return av._replace(motivo="receita", receita=receita)
    susep = consultas.susep(av.documento)
    if susep == "falha":
        return av._replace(motivo="indisponivel")
    if susep is None or susep.situacao.upper() not in ATIVAS or not susep.numero:
        return av._replace(motivo="susep", receita=receita)
    return av._replace(susep=susep, receita=receita)


def consultar(avaliacoes: list[Avaliacao], consultas: Consultas) -> tuple[list[Avaliacao], int]:
    """Receita (CNPJ) e SUSEP das aptas, fora de transação. Fora do ar = fica para a próxima
    leitura (sai da lista e conta em indisponivel); outra resposta = revisão."""
    saida: list[Avaliacao] = []
    vistos: dict[str, Avaliacao] = {}  # mesmo documento com dois códigos: uma consulta só
    indisponivel = 0
    for av in avaliacoes:
        if av.motivo is not None:
            saida.append(av)
            continue
        assert av.documento is not None
        if av.documento not in vistos:
            vistos[av.documento] = _consultar_um(av, consultas)
        feito = vistos[av.documento]._replace(reg=av.reg)
        if feito.motivo == "indisponivel":
            indisponivel += 1
        else:
            saida.append(feito)
    return saida, indisponivel


def frear(avaliacoes: list[Avaliacao]) -> tuple[list[Avaliacao], bool]:
    aptos = {av.documento for av in avaliacoes if av.motivo is None}
    if len(aptos) <= FREIO:
        return avaliacoes, False
    return [av._replace(motivo="freio") if av.motivo is None else av for av in avaliacoes], True


def _payload(nome_seg: str, av: Avaliacao) -> dict[str, Any]:
    p: dict[str, Any] = {
        "seguradora": nome_seg,
        "codigo": av.reg.codigo,
        "nome_na_seguradora": av.reg.nome,
        "motivo": av.motivo,
    }
    if av.documento:
        p["documento"] = av.documento
    if av.candidatos:
        p["candidatos"] = [
            {"corretor_id": str(c.corretor_id), "score": c.score} for c in av.candidatos
        ]
    if av.susep:
        p["susep"] = av.susep.numero
        p["susep_situacao"] = av.susep.situacao
    return p


def _revisar(conn: Connection, tenant: UUID, nome_seg: str, av: Avaliacao) -> bool:
    """Item repetido (ajuste 9): aberto ou decidido, por tipo + seguradora + código + documento."""
    existe = conn.execute(
        text(
            "SELECT 1 FROM fila_revisao WHERE tenant_id = :t AND tipo = 'novo_no_portal'"
            " AND payload->>'seguradora' = :n AND payload->>'codigo' = :cod"
            " AND (payload->>'documento' IS NOT DISTINCT FROM CAST(:doc AS text)"
            " OR (payload->>'documento' IS NULL AND :cod LIKE 'pf-%'))"
            " AND (CAST(:doc AS text) IS NOT NULL OR CAST(:motivo AS text) <> 'codigo_ambiguo'"
            " OR payload->>'nome_na_seguradora' = :nome)"
        ),
        {
            "t": tenant,
            "n": nome_seg,
            "cod": av.reg.codigo,
            "doc": av.documento,
            "motivo": av.motivo or "",
            "nome": av.reg.nome,
        },
    ).first()
    if existe:
        return False
    return inserir_revisao(conn, tenant, "novo_no_portal", None, _payload(nome_seg, av))


def _criar(
    conn: Connection,
    carga: _Carga,
    seguradora: str,
    grupo: list[Avaliacao],
    lista_em: datetime,
) -> bool:
    """Um cadastro por documento; códigos extras viram alias. Devolve True se criou."""
    av = grupo[0]
    doc = av.documento
    assert doc is not None and av.susep is not None
    p: dict[str, Any] = {"t": carga.tenant, "d": doc, "s": seguradora}
    ja = conn.execute(
        text(
            "SELECT id, anonimizado_em IS NOT NULL FROM corretores WHERE tenant_id = :t"
            " AND (documento = :d OR documento_hash = encode(sha256(convert_to(:d, 'UTF8')),"
            " 'hex'))"
        ),
        p,
    ).first()
    if ja is not None and ja[1]:
        return False  # anonimizado entre a consulta e a gravação
    criado = False
    corretor = ja[0] if ja else None
    if corretor is None:
        corretor = conn.execute(
            text(
                "INSERT INTO corretores (tenant_id, tipo, nome, documento, susep, susep_situacao,"
                " susep_consultada_em, razao_social_receita, situacao_receita,"
                " receita_consultada_em, etapa, responsavel_id, origem)"
                " VALUES (:t, CAST(:tipo AS tipo_pessoa), :nome, :d, :susep, :sit, now(),"
                " :razao, :sit_rec, CASE WHEN CAST(:sit_rec AS text) IS NOT NULL THEN now() END,"
                " 'ativo', :resp, 'portal')"
                " ON CONFLICT (tenant_id, documento) DO NOTHING RETURNING id"
            ),
            p
            | {
                "tipo": "pj" if len(doc) == 14 else "pf",
                "nome": av.reg.nome,
                "susep": av.susep.numero,
                "sit": av.susep.situacao,
                "razao": av.receita.razao_social if av.receita else None,
                "sit_rec": av.receita.situacao if av.receita else None,
                "resp": carga.a_distribuir,
            },
        ).scalar_one_or_none()
        criado = corretor is not None
        if corretor is None:  # outra leitura criou no meio: releitura
            corretor = conn.execute(
                text("SELECT id FROM corretores WHERE tenant_id = :t AND documento = :d"), p
            ).scalar_one()
    conn.execute(
        text(
            "INSERT INTO vinculos_seguradora (tenant_id, corretor_id, seguradora,"
            " status_verificado, codigo_na_seguradora, fonte, verificado_em, verificado_por)"
            " VALUES (:t, :c, :s, 'cadastrado', :cod, CAST(:f AS fonte_vinculo), :em, :u)"
            " ON CONFLICT (tenant_id, corretor_id, seguradora) DO UPDATE"
            " SET status_verificado = EXCLUDED.status_verificado,"
            " codigo_na_seguradora = EXCLUDED.codigo_na_seguradora, fonte = EXCLUDED.fonte,"
            " verificado_em = EXCLUDED.verificado_em, verificado_por = EXCLUDED.verificado_por"
            " WHERE vinculos_seguradora.fonte <> 'manual'"
            " AND (vinculos_seguradora.verificado_em IS NULL"
            " OR vinculos_seguradora.verificado_em <= EXCLUDED.verificado_em)"
        ),
        p
        | {
            "c": corretor,
            "cod": av.reg.codigo,
            "f": FONTES.get(seguradora, "portal"),
            "em": lista_em,
            "u": carga.importacao,
        },
    )
    for outro in grupo:
        conn.execute(
            text(
                "INSERT INTO aliases_seguradora (tenant_id, seguradora, codigo,"
                " nome_na_seguradora, corretor_id, confianca, status_revisao)"
                " VALUES (:t, :s, :cod, :n, :c, 100, 'auto')"
                " ON CONFLICT (tenant_id, seguradora, codigo) DO UPDATE"
                " SET nome_na_seguradora = EXCLUDED.nome_na_seguradora,"
                " corretor_id = EXCLUDED.corretor_id, confianca = 100, status_revisao = 'auto'"
                " WHERE aliases_seguradora.status_revisao <> 'aprovado'"
            ),
            p | {"cod": outro.reg.codigo, "n": outro.reg.nome, "c": corretor},
        )
    return criado


def _saidas(
    conn: Connection,
    tenant: UUID,
    seguradora: str,
    nome_seg: str,
    lista_em: datetime,
    autor: UUID,
    confirmados: set[UUID],
    presentes: set[UUID],
) -> int:
    """Regra 11 / ajuste 8: só vínculo cadastrado pelo portal, sem candidatos por nome em aberto.

    Quem está na lista em conflito (código ou documento divergente) não é ausente nem confirmado.
    """
    hoje = lista_em.astimezone(ZoneInfo("America/Sao_Paulo")).date()
    p: dict[str, Any] = {"t": tenant, "s": seguradora, "n": nome_seg, "em": lista_em, "hoje": hoje}
    p |= {"confirmados": list(confirmados), "presentes": list(presentes | confirmados)}
    conn.execute(
        text(
            "UPDATE fila_revisao SET decisao='retornou_ao_portal', resolvido_por=:u,"
            " resolvido_em=now() WHERE tenant_id=:t AND tipo='saiu_do_portal'"
            " AND resolvido_em IS NULL"
            " AND payload->>'seguradora'=:n AND corretor_id=ANY(CAST(:confirmados AS uuid[]))"
        ),
        p | {"u": autor},
    )
    ausentes = conn.execute(
        text(
            "SELECT v.corretor_id, v.codigo_na_seguradora FROM vinculos_seguradora v"
            " JOIN corretores c ON c.tenant_id = v.tenant_id AND c.id = v.corretor_id"
            " WHERE v.tenant_id = :t AND v.seguradora = :s AND c.anonimizado_em IS NULL"
            " AND v.status_verificado = 'cadastrado' AND v.fonte = 'portal'"
            " AND v.verificado_em < :em AND NOT (v.corretor_id=ANY(CAST(:presentes AS uuid[])))"
            " AND NOT EXISTS (SELECT 1 FROM fila_revisao f,"
            " jsonb_array_elements(CASE WHEN jsonb_typeof(f.payload->'candidatos') = 'array'"
            " THEN f.payload->'candidatos' ELSE '[]' END) e"
            " WHERE f.tenant_id = :t AND f.tipo IN ('match_nome', 'novo_no_portal')"
            " AND f.resolvido_em IS NULL"
            " AND f.payload->>'seguradora' = :n AND e->>'corretor_id' = v.corretor_id::text)"
        ),
        p,
    ).all()
    ids = [a[0] for a in ausentes]
    # reaparecer zera a contagem
    conn.execute(
        text(
            "DELETE FROM ausencias_portal WHERE tenant_id = :t AND seguradora = :s"
            " AND NOT (corretor_id = ANY(CAST(:ids AS uuid[])))"
        ),
        p | {"ids": ids},
    )
    novos = 0
    for corretor, codigo in ausentes:
        contagem = conn.execute(
            text(
                "INSERT INTO ausencias_portal (tenant_id, corretor_id, seguradora, contagem,"
                " ultima_leitura) VALUES (:t, :c, :s, 1, :hoje)"
                " ON CONFLICT (tenant_id, corretor_id, seguradora) DO UPDATE"
                " SET contagem = ausencias_portal.contagem + 1, ultima_leitura = :hoje"
                " WHERE ausencias_portal.ultima_leitura < :hoje RETURNING contagem"
            ),
            p | {"c": corretor},
        ).scalar_one_or_none()
        if contagem != AUSENCIAS_PARA_SAIDA:
            continue
        aberto = conn.execute(
            text(
                "SELECT 1 FROM fila_revisao WHERE tenant_id = :t AND tipo = 'saiu_do_portal'"
                " AND corretor_id = :c AND payload->>'seguradora' = :n AND resolvido_em IS NULL"
            ),
            p | {"c": corretor},
        ).first()
        if aberto is None:
            novos += inserir_revisao(
                conn,
                tenant,
                "saiu_do_portal",
                corretor,
                {
                    "seguradora": nome_seg,
                    "codigo": codigo,
                    "motivo": "ausente_na_fonte",  # aprovar = sem_cadastro (revisao_gravar_vinculo)
                    "desde": hoje.isoformat(),
                },
            )
    return novos


def _separar_conflitos(
    registros: list[RegistroFonte],
    base: Base,
) -> tuple[list[RegistroFonte], list[Avaliacao]]:
    por_codigo: dict[str, set[str]] = defaultdict(set)
    for reg in registros:
        por_codigo[reg.codigo].add(reg.cnpj or reg.cpf or normalizar_nome(reg.nome))
    por_doc = {c.documento: c.id for c in base.corretores}
    livres, conflitos = [], []
    for reg in registros:
        doc = reg.cnpj or reg.cpf
        aprovado = base.aprovados.get(reg.codigo)
        if len(por_codigo[reg.codigo]) > 1:
            conflitos.append(Avaliacao(reg, doc, "codigo_ambiguo"))
        elif doc and aprovado and por_doc.get(doc) != aprovado:
            conflitos.append(Avaliacao(reg, doc, "documento_diverge"))
        else:
            livres.append(reg)
    return livres, conflitos


def _conferir_composicao(
    conn: Connection,
    tenant: UUID,
    seguradora: str,
    registros: list[RegistroFonte],
    por_nome: set[UUID],
) -> set[UUID]:
    """Corretores com vínculo ativo que aparecem na lista, por documento ou código."""
    conhecidos = conn.execute(
        text("""
        SELECT v.corretor_id, c.documento, v.codigo_na_seguradora, a.codigo
        FROM vinculos_seguradora v JOIN corretores c
          ON c.tenant_id=v.tenant_id AND c.id=v.corretor_id
        LEFT JOIN aliases_seguradora a ON a.tenant_id=v.tenant_id AND a.seguradora=v.seguradora
          AND a.corretor_id=v.corretor_id AND a.status_revisao IN ('aprovado','auto')
        WHERE v.tenant_id=:t AND v.seguradora=:s AND c.anonimizado_em IS NULL
          AND v.status_verificado IN ('cadastrado','filial','produtor','em_processo')
    """),
        {"t": tenant, "s": seguradora},
    ).all()
    docs = {r.cnpj or r.cpf for r in registros} - {None}
    codigos = {r.codigo for r in registros}
    presentes = {
        c for c, d, v, a in conhecidos if d in docs or v in codigos or a in codigos or c in por_nome
    }
    if 10 * len(presentes) < 7 * len({r[0] for r in conhecidos}):
        raise ListaDiferente("conta_ou_lista_diferente")
    return presentes


def _filtrar_pf(conn: Connection, tenant: UUID, avaliacoes: list[Avaliacao]) -> list[Avaliacao]:
    saida: list[Avaliacao] = []
    cache: dict[str, str | None] = {}
    for av in avaliacoes:
        if av.reg.cpf:
            if av.reg.cpf not in cache:
                cache[av.reg.cpf] = conn.execute(
                    text("SELECT portal_impedimento_pf(:t, :d)"),
                    {"t": tenant, "d": av.reg.cpf},
                ).scalar_one()
            impedimento = cache[av.reg.cpf]
            if impedimento == "anonimizada":
                continue
            if impedimento:
                av = av._replace(motivo=impedimento)
        saida.append(av)
    return saida


def aplicar(
    engine: Engine,
    tenant: UUID,
    seguradora: str,
    registros: list[RegistroFonte],
    consultas: Consultas,
    lista_em: datetime | None = None,
    *,
    dry_run: bool = False,
) -> Counter[str]:
    """Cruza, cria, manda à revisão e conta as saídas numa transação. Chaves: as do cruzar,
    novos, revisao, saidas, freio (0/1), indisponivel, e revisao:<motivo> (ensaio)."""
    lista_em = lista_em or datetime.now(UTC)
    params = {"t": tenant, "s": seguradora, "em": lista_em}
    with engine.begin() as conn:
        if conn.execute(
            text(
                "SELECT 1 FROM controle_leitura_portal WHERE tenant_id=:t AND seguradora=:s"
                " AND aplicada_em > :em"
            ),
            params,
        ).first():
            return Counter(lista_mais_antiga=1)
        base = carregar_base(conn, tenant, seguradora)
        lidos, por_nome = registros, set[UUID]()
        if seguradora == "mapfre":
            lidos, por_nome = resolver_cortados(registros, base)
        _conferir_composicao(conn, tenant, seguradora, lidos, por_nome)
        livres, conflitos = _separar_conflitos(lidos, base)
        cnpjs_conflito = {av.reg.cnpj for av in conflitos if av.reg.cnpj}
        previa = _filtrar_pf(
            conn, tenant, triar(livres, seguradora, base, outros_cnpjs=cnpjs_conflito)
        )
    consultadas, _ = consultar(previa, consultas)
    por_reg = {av.reg: av for av in consultadas}
    with engine.begin() as conn:
        _fixar(conn, tenant)
        conn.execute(
            text("SELECT pg_advisory_xact_lock(hashtext('leitura_portal:' || :t))"),
            {"t": str(tenant)},
        )
        superada = conn.execute(
            text(
                "SELECT 1 FROM controle_leitura_portal WHERE tenant_id=:t AND seguradora=:s"
                " AND aplicada_em > :em"
            ),
            params,
        ).first()
        if superada:
            return Counter(lista_mais_antiga=1)
        base = carregar_base(conn, tenant, seguradora)
        lidos, por_nome = registros, set[UUID]()
        if seguradora == "mapfre":
            lidos, por_nome = resolver_cortados(registros, base)
        presentes = _conferir_composicao(conn, tenant, seguradora, lidos, por_nome)
        livres, conflitos = _separar_conflitos(lidos, base)
        cnpjs_conflito = {av.reg.cnpj for av in conflitos if av.reg.cnpj}
        avaliadas = list(conflitos)
        contagem: Counter[str] = Counter()
        for av in _filtrar_pf(
            conn, tenant, triar(livres, seguradora, base, outros_cnpjs=cnpjs_conflito)
        ):
            if av.motivo is None:
                consulta = por_reg.get(av.reg)
                if consulta is None:
                    contagem["indisponivel"] += 1
                    continue
                av = consulta
            avaliadas.append(av)
        avaliadas, freou = frear(avaliadas)
        contagem["freio"] = int(freou)
        aptas: dict[str, list[Avaliacao]] = defaultdict(list)
        revisar: list[Avaliacao] = []
        for av in avaliadas:
            if av.motivo is None:
                assert av.documento is not None
                aptas[av.documento].append(av)
            else:
                revisar.append(av)
        if dry_run:
            contagem.update(novos=len(aptas), revisao=len(revisar))
            contagem.update(f"revisao:{av.motivo}" for av in revisar)
            return contagem
        conn.execute(
            text(
                "INSERT INTO controle_leitura_portal (tenant_id,seguradora,aplicada_em)"
                " VALUES (:t,:s,:em) ON CONFLICT (tenant_id,seguradora) DO UPDATE"
                " SET aplicada_em=GREATEST(controle_leitura_portal.aplicada_em,"
                " EXCLUDED.aplicada_em)"
            ),
            params,
        )
        confirmados = {
            r.corretor_id
            for r in casar(livres, base.corretores, base.aprovados)
            if r.status == "auto" and r.corretor_id is not None
        }
        resultado = cruzar(
            conn,
            tenant,
            seguradora,
            livres,
            seguradora in PARCIAIS,
            "portal",
            None,
            lista_em,
            ausente_na_fonte=False,
        )
        contagem.update(resultado.contagem)
        carga = _Carga(conn, tenant, date.today())
        nome_seg = _nome_seguradora(conn, seguradora)
        for grupo in aptas.values():
            contagem["novos"] += _criar(conn, carga, seguradora, grupo, lista_em)
        for av in revisar:
            contagem["revisao"] += _revisar(conn, tenant, nome_seg, av)
        if seguradora not in SEM_DOCUMENTO:
            contagem["saidas"] = _saidas(
                conn,
                tenant,
                seguradora,
                nome_seg,
                lista_em,
                carga.importacao,
                confirmados,
                presentes,
            )
    return contagem


def payload_log(contagem: Counter[str]) -> str:
    """Só contagens: nada de documento ou nome."""
    return json.dumps(dict(sorted(contagem.items())), ensure_ascii=False)
