"""Gravador do Cotador Auto da Ezze (spec 060): python -m app.cli ezze-cotador-gravar <arquivo>

Sem navegador e com o papel crm_owner. Só insere: cada mudança é uma versão nova da apólice. A saída
leva só códigos, contagens e totais; nunca nome nem número de apólice.
"""

import json
import re
import sys
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Annotated, Any
from uuid import UUID

from pydantic import StringConstraints, TypeAdapter
from sqlalchemy import Connection, create_engine, text
from sqlalchemy.exc import SQLAlchemyError

from app.base_corretores.leitura_portal import carregar_base
from app.base_corretores.normalizacao import normalizar_nome
from app.cadastros.vistoria import FalhaVistoria, _tenant
from app.db import sqlalchemy_url
from app.ezze.coletor import Falha
from app.ezze.gravar import (
    Texto,
    Valor,
    Versao,
    _atuais,
    _centavos,
    _inserir,
    _ler,
    _Modelo,
    _sem_repetir,
    _travar,
)
from app.ezze.juncao import (
    Cotada,
    Estado,
    boleto_longo,
    corretoras_ativas,
    grupo,
    ler_cotador,
    origem,
    situacao,
)
from app.ezze.valor import classificar_ramo, liquido_endosso

NUMERO = re.compile(r"[0-9]{1,40}")
MAX_MOTIVO = 200
Codigo = Annotated[str, StringConstraints(strip_whitespace=True, max_length=40)]


class Proposta(_Modelo):
    """Vazio só é aceito na linha que não entra (com endosso ou sem apólice)."""

    apolice: Codigo | int | None
    codigo: Codigo | int | None
    nome: Texto | None
    emissao: date | None
    situacao: Texto | None
    valor: Valor | None
    endosso: Codigo | int | bool | None


_PROPOSTAS = TypeAdapter(dict[str, Proposta])


def _abrir(dados: bytes) -> list[Proposta]:
    try:
        json.loads(dados, object_pairs_hook=_sem_repetir)
        propostas = list(_PROPOSTAS.validate_json(dados).values())
    except (ValueError, RecursionError):  # inclui ValidationError e texto que não é UTF-8
        raise Falha("pacote_invalido") from None
    if not propostas:
        raise Falha("pacote_vazio")
    return propostas


def ler_motivos(itens: Iterable[str], falha: str) -> dict[str, str]:
    """`NUM=motivo` de cada --fora ou --corretora-do-cotador."""
    fora: dict[str, str] = {}
    for item in itens:
        numero, _, motivo = (parte.strip() for parte in item.partition("="))
        if (
            not NUMERO.fullmatch(numero)
            or not motivo
            or len(motivo) > MAX_MOTIVO
            or "\0" in motivo
            or numero in fora
        ):
            raise Falha(falha)
        fora[numero] = motivo
    return fora


def _ligacoes(conn: Connection, tenant: UUID) -> Callable[[str], set[UUID]]:
    """Nome → corretores do CRM com esse nome, razão social ou apelido já aprovado da Ezze."""
    base = carregar_base(conn, tenant, "ezze")
    por_nome: dict[str, set[UUID]] = defaultdict(set)
    for c in (*base.corretores, *base.razoes):
        por_nome[normalizar_nome(c.nome)].add(c.id)
    for apelido, ids in base.aliases_nome.items():
        por_nome[apelido] |= ids

    def achar(nome: str) -> set[UUID]:
        chave = normalizar_nome(nome)
        return por_nome.get(chave, set()) if chave else set()

    return achar


def _cotadas(
    propostas: list[Proposta], achar: Callable[[str], set[UUID]]
) -> tuple[dict[str, Cotada], Counter[str]]:
    """Uma linha por apólice, com as contagens do que não entrou e do que ficou sem corretora."""
    vistas: Counter[str] = Counter(propostas=len(propostas))
    por_apolice: dict[str, list[tuple[Cotada, int]]] = defaultdict(list)
    for p in propostas:
        numero = str(p.apolice if p.apolice is not None else "")
        if (
            p.endosso
            if isinstance(p.endosso, bool)
            else str(p.endosso if p.endosso is not None else "").strip("0")
        ):
            vistas["com_endosso"] += 1
            continue
        if not numero:
            vistas["sem_apolice"] += 1
            continue
        if not NUMERO.fullmatch(numero):
            raise Falha("apolice_invalida")
        codigo = str(p.codigo if p.codigo is not None else "")
        if not (codigo and p.nome and p.emissao and p.situacao and p.situacao.strip() and p.valor):
            raise Falha("campo_vazio")
        ids = achar(p.nome)
        ligado = next(iter(ids)) if len(ids) == 1 else None
        linha = Cotada(p.emissao, p.situacao.strip(), _centavos(p.valor), codigo, ligado)
        por_apolice[numero].append((linha, len(ids)))
    cotadas = {}
    for numero, linhas in por_apolice.items():
        emitidas = [li for li in linhas if situacao(li[0].situacao) == "producao"]
        if len(emitidas) > 1:
            raise Falha("apolice_repetida")  # dois valores para o mesmo número: não escolhe
        escolhida, corretores = max(
            emitidas or linhas, key=lambda li: (li[0].emissao, li[0].situacao, li[0].valor_centavos)
        )
        cotadas[numero] = escolhida
        vistas["repetidas"] += len(linhas) - 1
        vistas["sem_vinculo"] += corretores == 0
        vistas["nome_ambiguo"] += corretores > 1
    return cotadas, vistas


def _diferencas(
    portal: Mapping[str, Versao], estado: Estado, ativas: Mapping[UUID, str]
) -> dict[str, dict[str, int]]:
    """Nas apólices dos dois portais, somando ou não: onde um diz uma coisa e o outro, outra.

    Mês do Portal: o do primeiro endosso. Corretora: só quando os dois lados têm vínculo.
    """
    valor, mes, corretora = [0, 0], [0, 0], [0, 0]
    nao_comparaveis = 0
    for numero in portal.keys() & estado.cotadas.keys():
        versao, cotada = portal[numero], estado.cotadas[numero]
        endossos = versao["endossos"].values()
        classe = classificar_ramo(versao["ramo"])
        parcelas = max((len(e["parcelas"]) for e in endossos), default=0)
        if classe in ("transporte", "a_parte") or boleto_longo(versao["forma_pagamento"], parcelas):
            nao_comparaveis += 1
        else:
            liquido = sum(liquido_endosso(e["valor_total_centavos"], classe) for e in endossos)
            if liquido != cotada.valor_centavos:
                valor[0] += 1
                valor[1] += cotada.valor_centavos - liquido
        primeira = min((e["emissao"] for e in endossos), default=None)
        if primeira and primeira.replace(day=1) != cotada.emissao.replace(day=1):
            mes[0] += 1
            mes[1] += cotada.valor_centavos
        ids = (versao["corretor_id"], cotada.corretor_id)
        if all(i in ativas for i in ids) and ids[0] != ids[1]:
            corretora[0] += 1
            corretora[1] += cotada.valor_centavos
    return {
        "valor": {"apolices": valor[0], "cotador_menos_portal_centavos": valor[1]},
        "nao_comparaveis": {"apolices": nao_comparaveis},
        "mes": {"apolices": mes[0], "liquido_centavos": mes[1]},
        "corretora": {"apolices": corretora[0], "liquido_centavos": corretora[1]},
    }


def totais(
    portal: Mapping[str, Versao], estado: Estado, ativas: Mapping[UUID, str]
) -> dict[str, Any]:
    """Apólices e líquido por origem (só o que soma), à parte por grupo, e as diferenças."""
    por_origem = {o: [0, 0] for o in ("cotador", "portal", "os_dois")}
    a_parte = {
        g: [0, 0] for g in ("fora", "cancelada", "situacao_a_conferir", "boleto_a_conferir")
    } | {g: [0, 0] for g in ("transporte", "a_parte")}
    extra = 0
    for numero in portal.keys() | estado.cotadas.keys():
        versao, cotada = portal.get(numero), estado.cotadas.get(numero)
        endossos = list(versao["endossos"].values()) if versao else []
        resumo = versao and {
            "ramo": versao["ramo"],
            "forma_pagamento": versao["forma_pagamento"],
            "parcelas": max((len(e["parcelas"]) for e in endossos), default=0),
        }
        if cotada:
            liquido = cotada.valor_centavos
        else:
            assert versao is not None
            classe = classificar_ramo(versao["ramo"])
            liquido = sum(liquido_endosso(e["valor_total_centavos"], classe) for e in endossos)
        onde = grupo(numero, resumo, estado)
        soma = (
            por_origem[origem(versao is not None, cotada is not None)]
            if onde == "producao"
            else a_parte[onde]
        )
        soma[0] += 1
        soma[1] += liquido
        if cotada and onde == "producao":
            extra += sum(e["valor_total_centavos"] != 0 for e in endossos) > 1

    def saida(grupos: dict[str, list[int]]) -> dict[str, dict[str, int]]:
        return {g: {"apolices": n, "liquido_centavos": v} for g, (n, v) in grupos.items()}

    return {
        "por_origem": saida(por_origem),
        "fora_do_total": saida(a_parte),
        # o Cotador só dá o valor da emissão: o que o Portal cobrou ou devolveu depois não soma
        "os_dois_com_mais_de_um_endosso": extra,
        "diferencas_os_dois": _diferencas(portal, estado, ativas),
    }


def _gravar(
    conn: Connection,
    tenant: UUID,
    dados: bytes,
    fora: dict[str, str],
    do_cotador: dict[str, str],
    dry_run: bool,
) -> dict[str, Any]:
    if dry_run:
        conn.execute(text("SET TRANSACTION READ ONLY"))
    propostas = _abrir(dados)
    _travar(conn, tenant)
    antes = ler_cotador(conn, tenant).ate(datetime.max.replace(tzinfo=UTC))
    lidas, vistas = _cotadas(propostas, _ligacoes(conn, tenant))
    portal = _atuais(conn, tenant)
    novas = {n: c for n, c in lidas.items() if antes.cotadas.get(n) != c}
    fora_novas = {n: m for n, m in fora.items() if antes.fora.get(n) != m}
    do_cotador_novas = {n: m for n, m in do_cotador.items() if antes.do_cotador.get(n) != m}
    depois = Estado(
        {**antes.cotadas, **lidas}, {**antes.fora, **fora}, {**antes.do_cotador, **do_cotador}
    )
    ativas = corretoras_ativas(
        conn,
        tenant,
        [c.corretor_id for c in depois.cotadas.values()]
        + [v["corretor_id"] for v in portal.values()],
    )
    nos_dois = depois.cotadas.keys() & portal.keys()
    fixadas_nos_dois = depois.do_cotador.keys() & nos_dois
    contagens = {
        **{
            c: vistas[c]
            for c in (
                "propostas", "com_endosso", "sem_apolice", "repetidas", "sem_vinculo",
                "nome_ambiguo",
            )
        },
        "novas": len(novas.keys() - antes.cotadas.keys()),
        "alteradas": len(novas.keys() & antes.cotadas.keys()),
        # daqui em diante, o total do CRM depois desta gravação
        "apolices": len(depois.cotadas),
        "fora": len(depois.fora),
        "fora_nao_encontradas": len(depois.fora.keys() - depois.cotadas.keys() - portal.keys()),
        "corretora_do_cotador": len(depois.do_cotador),
        "corretora_do_cotador_nao_encontradas": len(depois.do_cotador.keys() - nos_dois),
        "corretora_do_cotador_sem_vinculo": sum(
            depois.cotadas[n].corretor_id not in ativas
            for n in fixadas_nos_dois
        ),
        "corretora_fixada_sem_vinculo_no_portal": sum(
            portal[n]["corretor_id"] not in ativas for n in fixadas_nos_dois
        ),
    }  # fmt: skip
    mudou = novas or fora_novas or do_cotador_novas
    resultado = "ensaio" if dry_run else "gravada" if mudou else "repetida"
    if resultado == "gravada":
        leitura = conn.execute(
            text(
                "INSERT INTO ezze_cotador_leituras (tenant_id, contagens)"
                " VALUES (:t, CAST(:c AS jsonb)) RETURNING id"
            ),
            {"t": tenant, "c": json.dumps(contagens)},
        ).scalar_one()
        chaves = ("tenant_id", "leitura_id", "numero")
        base = {"tenant_id": tenant, "leitura_id": leitura}
        _inserir(
            conn, "ezze_cotador_apolices", chaves, Cotada._fields,
            [{**base, "numero": n, **c._asdict()} for n, c in novas.items()],
        )  # fmt: skip
        _inserir(
            conn, "ezze_fora", chaves, ("motivo",),
            [{**base, "numero": n, "motivo": m} for n, m in fora_novas.items()],
        )  # fmt: skip
        _inserir(
            conn, "ezze_corretora_cotador", chaves, ("motivo",),
            [{**base, "numero": n, "motivo": m} for n, m in do_cotador_novas.items()],
        )  # fmt: skip
    return {
        "resultado": resultado,
        "contagens": contagens,
        "totais": totais(portal, depois, ativas),
    }


def ezze_cotador_gravar_cli(
    url: str | None,
    arquivo: Path,
    tenant: str,
    fora: list[str],
    do_cotador: list[str],
    dry_run: bool,
) -> int:
    """Sai 0 gravada, repetida ou ensaio; 1 recusada; 2 sem configuração."""
    if not url:
        print("Defina MIGRATION_DATABASE_URL (papel crm_owner).", file=sys.stderr)
        return 2
    engine = create_engine(sqlalchemy_url(url), hide_parameters=True)
    try:
        with engine.begin() as conn:
            saida = _gravar(
                conn,
                _tenant(conn, tenant),
                _ler(arquivo),
                ler_motivos(fora, "fora_invalida"),
                ler_motivos(do_cotador, "corretora_do_cotador_invalida"),
                dry_run,
            )
    except FalhaVistoria as erro:
        print(str(erro), file=sys.stderr)
        return 2
    except (Falha, SQLAlchemyError) as erro:
        motivo = erro.codigo if isinstance(erro, Falha) else "falha_banco"
        saida = {"resultado": "recusada", "motivo": motivo}
    finally:
        engine.dispose()
    print(json.dumps(saida))
    return 1 if "motivo" in saida else 0
