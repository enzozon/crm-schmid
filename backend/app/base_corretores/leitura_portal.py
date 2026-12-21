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

from rapidfuzz import fuzz
from sqlalchemy import Connection, Engine, text

from app.base_corretores.adapters import FONTES, PARCIAIS
from app.base_corretores.cruzamento import _status, cruzar
from app.base_corretores.importador import _Carga, inserir_revisao
from app.base_corretores.matcher import Candidato, CorretorBase, RegistroFonte, casar
from app.base_corretores.normalizacao import normalizar_nome
from app.base_corretores.receita import DadosReceita
from app.base_corretores.susep import ATIVAS, RegistroSusep

SEGURADORAS = ("zurich", "ezze", "suhai", "justos", "youse")  # entrega 1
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


class Consultas(Protocol):
    def receita(self, cnpj: str) -> DadosReceita | None: ...

    def susep(self, documento: str) -> RegistroSusep | None | Literal["falha"]: ...


class Base(NamedTuple):
    corretores: list[CorretorBase]  # vivos com documento (como no cruzar)
    documentos: frozenset[str]  # todos, anonimizados não têm documento
    hashes: frozenset[str]  # documento_hash dos anonimizados (só PJ)
    raizes: frozenset[str]  # raiz de 8 dígitos dos CNPJ vivos
    nomes: list[tuple[UUID, str]]  # (id, nome sem palavras genéricas) dos vivos
    pf_anonimos: frozenset[str]  # pf-<hash> em alias ou vínculo de anonimizado
    aprovados: dict[str, UUID]  # alias aprovado desta seguradora
    itens: frozenset[tuple[str, str | None]]  # (código, documento) de novo_no_portal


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
    pf_anonimos = conn.execute(
        text(
            "SELECT a.codigo FROM aliases_seguradora a JOIN corretores c"
            " ON c.tenant_id = a.tenant_id AND c.id = a.corretor_id"
            " WHERE a.tenant_id = :t AND c.anonimizado_em IS NOT NULL AND a.codigo LIKE 'pf-%'"
            " UNION SELECT v.codigo_na_seguradora FROM vinculos_seguradora v JOIN corretores c"
            " ON c.tenant_id = v.tenant_id AND c.id = v.corretor_id"
            " WHERE v.tenant_id = :t AND c.anonimizado_em IS NOT NULL"
            " AND v.codigo_na_seguradora LIKE 'pf-%'"
        ),
        p,
    ).scalars()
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
    return Base(
        corretores=[CorretorBase(r[0], r[2], r[4]) for r in vivos],
        documentos=frozenset(r[2] for r in linhas if r[2]),
        hashes=frozenset(r[3] for r in linhas if r[3]),
        raizes=frozenset(r[2][:8] for r in vivos if r[1] == "pj"),
        nomes=[(r[0], chave_nome(n)) for r in vivos for n in (r[4], r[5]) if n],
        pf_anonimos=frozenset(pf_anonimos),
        aprovados=aprovados,
        itens=frozenset((c, d) for c, d in itens),
    )


def _tem_item(itens: frozenset[tuple[str, str | None]], codigo: str, doc: str | None) -> bool:
    # CPF sai do item decidido: o pf-<hash> do código já prova o mesmo documento
    return (codigo, doc) in itens or (codigo.startswith("pf-") and (codigo, None) in itens)


def triar(registros: list[RegistroFonte], seguradora: str, base: Base) -> list[Avaliacao]:
    """Registros sem par: apta (motivo None) ou motivo da revisão. Quem casa, é anonimizado ou
    já tem item novo_no_portal (aberto ou decidido) fica de fora."""
    saida: list[Avaliacao] = []
    for r in casar(registros, base.corretores, base.aprovados):
        reg = r.registro
        doc = reg.cnpj or reg.cpf
        if r.status != "nao_encontrada":
            continue  # casou ou virou match_nome no cruzar
        if doc and (doc in base.documentos or _hash(doc) in base.hashes):
            continue  # anonimizado nunca renasce nem volta à fila
        if reg.cpf and reg.codigo in base.pf_anonimos:
            continue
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
        if reg.cnpj and reg.cnpj[:8] in base.raizes:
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
        ),
        {"t": tenant, "n": nome_seg, "cod": av.reg.codigo, "doc": av.documento},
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
    conn: Connection, tenant: UUID, seguradora: str, nome_seg: str, lista_em: datetime
) -> int:
    """Regra 11 / ajuste 8: só vínculo cadastrado pelo portal, sem candidatos por nome em aberto."""
    hoje = lista_em.date()
    p = {"t": tenant, "s": seguradora, "n": nome_seg, "em": lista_em, "hoje": hoje}
    ausentes = conn.execute(
        text(
            "SELECT v.corretor_id, v.codigo_na_seguradora FROM vinculos_seguradora v"
            " JOIN corretores c ON c.tenant_id = v.tenant_id AND c.id = v.corretor_id"
            " WHERE v.tenant_id = :t AND v.seguradora = :s AND c.anonimizado_em IS NULL"
            " AND v.status_verificado = 'cadastrado' AND v.fonte = 'portal'"
            " AND v.verificado_em < :em"
            " AND NOT EXISTS (SELECT 1 FROM fila_revisao f,"
            " jsonb_array_elements(CASE WHEN jsonb_typeof(f.payload->'candidatos') = 'array'"
            " THEN f.payload->'candidatos' ELSE '[]' END) e"
            " WHERE f.tenant_id = :t AND f.tipo = 'match_nome' AND f.resolvido_em IS NULL"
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
    with engine.begin() as conn:
        base = carregar_base(conn, tenant, seguradora)
    avaliacoes, indisponivel = consultar(triar(registros, seguradora, base), consultas)
    avaliacoes, freou = frear(avaliacoes)
    contagem: Counter[str] = Counter(freio=int(freou), indisponivel=indisponivel)
    aptas: dict[str, list[Avaliacao]] = defaultdict(list)
    revisar: list[Avaliacao] = []
    for av in avaliacoes:
        if av.motivo is None:
            assert av.documento is not None
            aptas[av.documento].append(av)
        else:
            revisar.append(av)
    if dry_run:
        contagem["novos"] = len(aptas)
        contagem["revisao"] = len(revisar)
        contagem.update(f"revisao:{av.motivo}" for av in revisar)
        return contagem
    with engine.begin() as conn:
        _fixar(conn, tenant)
        # duas leituras da mesma seguradora nunca gravam juntas
        conn.execute(
            text("SELECT pg_advisory_xact_lock(hashtext('leitura_portal:' || :t || :s))"),
            {"t": str(tenant), "s": seguradora},
        )
        resultado = cruzar(
            conn,
            tenant,
            seguradora,
            registros,
            seguradora in PARCIAIS,
            FONTES.get(seguradora, "portal"),
            None,
            lista_em,
            ausente_na_fonte=False,
        )
        contagem.update(resultado.contagem)
        carga = _Carga(conn, tenant, date.today())
        nome_seg = _nome_seguradora(conn, seguradora)
        itens = carregar_base(conn, tenant, seguradora).itens  # releitura na transação
        for doc, grupo in aptas.items():
            if any(_tem_item(itens, av.reg.codigo, doc) for av in grupo):
                continue  # ajuste 7: quem tem item novo_no_portal nunca é criado sozinho
            contagem["novos"] += _criar(conn, carga, seguradora, grupo, lista_em)
        for av in revisar:
            contagem["revisao"] += _revisar(conn, tenant, nome_seg, av)
        if seguradora not in SEM_DOCUMENTO:
            contagem["saidas"] = _saidas(conn, tenant, seguradora, nome_seg, lista_em)
    return contagem


def payload_log(contagem: Counter[str]) -> str:
    """Só contagens: nada de documento ou nome."""
    return json.dumps(dict(sorted(contagem.items())), ensure_ascii=False)
