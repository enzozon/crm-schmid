"""Gravador da produção da Ezze (spec 060, parte 4): python -m app.cli ezze-gravar <pacote>

Sem navegador e com o papel crm_owner. Confere de novo o pacote do leitor, grava numa transação só
e, depois dela, escreve as apólices conhecidas que o leitor usa na rodada seguinte. Só insere: cada
mudança é uma versão inteira da apólice, com endossos e parcelas. A saída leva só códigos e
contagens.
"""

import hashlib
import json
import os
import sys
from collections import Counter
from collections.abc import Mapping
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Annotated, Any, Literal
from uuid import UUID

from psycopg.types.json import Jsonb
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.exc import SQLAlchemyError

from app.base_corretores.dias_uteis import proxima_visita
from app.cadastros.vistoria import FalhaVistoria, _tenant
from app.db import sqlalchemy_url
from app.ezze.coletor import RESTITUICAO, STATUS_CONHECIDOS, TIPOS_ENDOSSO_CONHECIDOS, Falha
from app.ezze.leitura import FUSO, PASTA, Conhecida, Conhecidas, _hoje
from app.robos import avisos

CONHECIDAS = PASTA / "conhecidas.json"
MARCA = "rodada"  # tocada pela unit do leitor antes de ele começar
MAX_PACOTE = 64 * 1024 * 1024
FOLGA_RELOGIO = timedelta(minutes=5)
DIAS_APOS_VENCER = 60  # regra 6
RODIZIO = 5  # um quinto por dia útil (regra 6)
PRAZO = timedelta(days=7)  # mudança em apólice antiga aparece em até 7 dias corridos (aceite)
# o que o leitor sabe dizer; outro texto no lugar do código não é repetido na saída
FALHAS_DO_LEITOR = frozenset(
    {
        "aba_nao_abriu", "apolice_repetida", "arquivo_formato", "arquivo_inseguro",
        "captcha_no_portal", "chrome_ocupado", "data_ilegivel", "documento_invalido",
        "erro_portal", "falha_na_coleta", "formato_novo", "interrompida",
        "navegador_indisponivel", "navegador_sem_login", "paginacao_incompleta",
        "portal_vazio", "registro_invalido", "resposta_faltando",
        "tela_inesperada_ou_incompleta", "tempo_esgotado", "valor_ilegivel",
    }
)  # fmt: skip

# --- pacote ---


class FalhaDoLeitor(Falha):
    """O pacote é de uma rodada que falhou: não há o que gravar."""


Numero = Annotated[str, StringConstraints(pattern=r"^[0-9]{1,40}$")]
# código do vínculo: CodigoPessoa ou o resumo do CPF; um nome no lugar é recusado
Codigo = Annotated[str, StringConstraints(pattern=r"^([0-9]{1,20}|pf-[0-9a-f]{12})$")]
Valor = Annotated[str, StringConstraints(pattern=r"^-?[0-9]+(\.[0-9]+)?(E[+-]?[0-9]+)?$")]
Texto = Annotated[str, StringConstraints(max_length=200)]


class _Modelo(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


class Parcela(_Modelo):
    NumeroParcela: Annotated[int, Field(ge=0, lt=2**31)]
    DataVencimento: date
    ValorParcela: Valor
    NomeStatusParcela: Texto


class Endosso(_Modelo):
    NumeroEndosso: int
    NomeTipoEndosso: Texto
    DataEmissao: date
    ValorTotal: Valor
    SituacaoParcela: Texto | None
    parcelas: list[Parcela]
    diverge: bool


class Comissao(_Modelo):
    CodigoCorretor: Codigo | None
    PeComissao: Valor
    CorretorLider: bool | None


class Apolice(_Modelo):
    NumeroApolice: Numero
    NomeProduto: Texto
    NomeRamo: Texto
    DataEmissao: date
    valor_detalhe_informativo: Valor
    DescricaoStatus: Texto
    DataInicioVigencia: date
    DataFimVigencia: date
    FormaPagamento: Texto
    endossos: Annotated[list[Endosso], Field(min_length=1)]
    valor_endossos: Valor
    comissoes: list[Comissao]
    corretor_codigo: Codigo | None
    a_conferir: list[Texto]


class Listada(_Modelo):
    NumeroApolice: Numero
    NomeProduto: Texto
    NomeRamo: Texto
    DataEmissao: date
    listada_em: Annotated[list[Codigo], Field(min_length=1)]


class Pacote(_Modelo):
    versao: Literal[1]
    falha: None
    coletada_em: AwareDatetime
    periodo_ini: date
    periodo_fim: date
    corretoras: Annotated[int, Field(ge=1)]
    incompleta: bool
    listas_cortadas: bool = False  # o teto cortou antes do fim das listas; pacote antigo não traz
    listadas: dict[Numero, Listada]
    apolices: dict[Numero, Apolice]
    refazer_nao_encontradas: list[Numero]
    refazer_encontradas: dict[Numero, Codigo]  # apólice → corretora onde a procura a achou


def _sem_repetir(pares: list[tuple[str, Any]]) -> dict[str, Any]:
    if len({chave for chave, _ in pares}) != len(pares):
        raise Falha("pacote_invalido")  # o JSON ficaria calado com a última
    return dict(pares)


def _abrir(dados: bytes, historico: bool) -> Pacote:
    """Formato e datas do pacote; o do leitor que falhou sai com o código da falha."""
    try:
        bruto = json.loads(dados, object_pairs_hook=_sem_repetir)
        if isinstance(bruto, dict) and (falha := bruto.get("falha")) is not None:
            conhecida = isinstance(falha, str) and falha in FALHAS_DO_LEITOR
            raise FalhaDoLeitor(falha if conhecida else "falha_na_coleta")
        pacote = Pacote.model_validate_json(dados)
    except (ValueError, RecursionError):  # inclui ValidationError e texto que não é UTF-8
        raise Falha("pacote_invalido") from None
    sem_achar = set(pacote.refazer_nao_encontradas)
    na_lista = pacote.listadas.keys() | pacote.refazer_encontradas.keys()
    try:
        mes_anterior = (pacote.periodo_fim.replace(day=1) - timedelta(days=1)).replace(day=1)
        dia_da_coleta = pacote.coletada_em.astimezone(FUSO).date()
    except ArithmeticError:  # data no limite do calendário
        raise Falha("pacote_invalido") from None
    if (
        pacote.coletada_em > datetime.now(UTC) + FOLGA_RELOGIO
        # regra 4; a carga histórica aceita qualquer início, só não depois do fim
        or (
            pacote.periodo_ini > pacote.periodo_fim
            if historico
            else pacote.periodo_ini != mes_anterior
        )
        or pacote.periodo_fim > dia_da_coleta
        or any(n != a.NumeroApolice for n, a in pacote.apolices.items())
        or any(n != a.NumeroApolice for n, a in pacote.listadas.items())
        or pacote.listadas.keys() & pacote.refazer_encontradas.keys()
        or pacote.apolices.keys() - na_lista  # lida sem dizer onde foi achada
        or sem_achar & na_lista
        or (pacote.incompleta and sem_achar)
        or (pacote.listas_cortadas and not pacote.incompleta)
    ):
        raise Falha("pacote_invalido")
    return pacote


def _decimal(valor: str) -> Decimal:
    try:
        numero = Decimal(valor)
    except ArithmeticError:  # expoente que nem o Decimal aceita
        raise Falha("valor_ilegivel") from None
    # o tamanho vem antes da conta: 1E+999999999 é um texto curto
    if numero and not -12 < numero.adjusted() < 12:
        raise Falha("valor_ilegivel")
    return numero


def _centavos_ou_nulo(valor: str) -> int | None:
    """Exato: nulo se há fração de centavo, que não é arredondada."""
    numero = _decimal(valor)
    centavos = numero.quantize(Decimal("0.01"))
    return int(centavos * 100) if centavos == numero else None


def _centavos(valor: str) -> int:
    centavos = _centavos_ou_nulo(valor)
    if centavos is None:
        raise Falha("valor_ilegivel")
    return centavos


# --- versão: as colunas de ezze_apolices, mais os endossos com as parcelas ---

Versao = dict[str, Any]


def _comissoes(a: Apolice) -> list[dict[str, Any]]:
    """Código, líder e % de cada corretora; nem a ordem do portal nem 5 contra 5.0 é mudança."""
    return sorted(
        (
            {
                "codigo": c.CodigoCorretor,
                "lider": c.CorretorLider,
                "pct": f"{(_decimal(c.PeComissao) + 0).normalize():f}",
            }
            for c in a.comissoes
        ),
        key=str,
    )


def _endosso(e: Endosso) -> Versao:
    parcelas: dict[int, Versao] = {
        p.NumeroParcela: {
            "vencimento": p.DataVencimento,
            "valor_centavos": _centavos(p.ValorParcela),
            "status": p.NomeStatusParcela,
        }
        for p in e.parcelas
    }
    valor = _centavos(e.ValorTotal)
    diverge = sum(p["valor_centavos"] for p in parcelas.values()) != valor  # regra 16
    somada = e.NomeTipoEndosso == RESTITUICAO and valor > 0  # pacote de antes do desconto
    if len(parcelas) != len(e.parcelas) or diverge != e.diverge or somada:
        raise Falha("conferencia_diferente")
    return {
        "tipo": e.NomeTipoEndosso,
        "emissao": e.DataEmissao,
        "valor_total_centavos": valor,
        "situacao_parcela": e.SituacaoParcela,
        "diverge": diverge,
        "parcelas": parcelas,
    }


def _lida(a: Apolice) -> Versao:
    """O que as quatro chamadas dizem da apólice, com as contas refeitas (regras 3 e 15)."""
    endossos = {str(e.NumeroEndosso): _endosso(e) for e in a.endossos}
    total = sum(e["valor_total_centavos"] for e in endossos.values())
    lideres = [c for c in a.comissoes if c.CorretorLider]
    unica = len(lideres) == 1 and all(c.CorretorLider is not None for c in a.comissoes)
    lider = lideres[0] if unica and lideres[0].CodigoCorretor else None
    codigo = lider.CodigoCorretor if lider else None
    if (
        len(endossos) != len(a.endossos)
        or total != _centavos(a.valor_endossos)
        or codigo != a.corretor_codigo
    ):
        raise Falha("conferencia_diferente")
    a_conferir = {
        "status_desconhecido": a.DescricaoStatus not in STATUS_CONHECIDOS,
        "tipo_endosso_desconhecido": any(
            e.NomeTipoEndosso not in TIPOS_ENDOSSO_CONHECIDOS for e in a.endossos
        ),
        "lider": codigo is None,
    }
    return {
        "produto": a.NomeProduto,
        "ramo": a.NomeRamo,
        "emissao": a.DataEmissao,
        "vigencia_ini": a.DataInicioVigencia,
        "vigencia_fim": a.DataFimVigencia,
        "status": a.DescricaoStatus,
        "forma_pagamento": a.FormaPagamento,
        "valor_total_centavos": total,
        "valor_detalhe_informativo_centavos": _centavos_ou_nulo(a.valor_detalhe_informativo),
        "corretor_codigo": codigo,
        "comissao_pct": _decimal(lider.PeComissao) if lider else None,
        "comissoes": _comissoes(a),
        "a_conferir": [motivo for motivo, vale in a_conferir.items() if vale],
        "endossos": endossos,
    }


def _versoes(
    pacote: Pacote, atuais: Mapping[str, Versao], vinculos: Mapping[str, UUID]
) -> dict[str, Versao]:
    """As apólices que mudaram, já com o estado novo."""
    lidas = {numero: _lida(a) for numero, a in pacote.apolices.items()}
    if (
        not pacote.listadas
        and not pacote.listas_cortadas
        and any(
            pacote.periodo_ini <= a["emissao_lista"] <= pacote.periodo_fim for a in atuais.values()
        )
    ):
        raise Falha("portal_vazio")
    sem_base = pacote.refazer_encontradas.keys() | set(pacote.refazer_nao_encontradas)
    if sem_base - atuais.keys() or (
        not pacote.incompleta and pacote.listadas.keys() - lidas.keys() - atuais.keys()
    ):
        # o leitor deixou de abrir uma apólice que o CRM não tem
        raise Falha("conhecidas_desatualizadas")

    novas: dict[str, Versao] = {}
    for numero in atuais.keys() | lidas.keys():
        antes = atuais.get(numero, {})
        agora = {**antes, **lidas.get(numero, {})}
        if listada := pacote.listadas.get(numero):
            agora["emissao_lista"] = listada.DataEmissao
            # sem todas as listas, a corretora que falta pode só não ter sido lida
            antigas = antes.get("listada_em", ()) if pacote.listas_cortadas else ()
            agora["listada_em"] = sorted({*listada.listada_em, *antigas})
            agora["na_lista"] = True
        elif achada_em := pacote.refazer_encontradas.get(numero):  # mesmo sem ter sido aberta
            if achada_em not in agora["listada_em"]:  # a procura para na primeira que a lista
                agora["listada_em"] = [achada_em]
            agora["na_lista"] = True
        elif (
            numero in pacote.refazer_nao_encontradas
            or not pacote.listas_cortadas
            and pacote.periodo_ini <= agora["emissao_lista"] <= pacote.periodo_fim
        ):
            agora["na_lista"] = False  # regra 18: fica, marcada
        agora["corretor_id"] = vinculos.get(agora["corretor_codigo"])
        if agora != antes:
            novas[numero] = agora
    return novas


# --- banco ---

_APOLICE = (
    "produto", "ramo", "emissao", "emissao_lista", "vigencia_ini", "vigencia_fim", "status",
    "forma_pagamento", "valor_total_centavos", "valor_detalhe_informativo_centavos",
    "corretor_codigo", "corretor_id", "comissao_pct", "comissoes", "listada_em", "na_lista",
    "a_conferir",
)  # fmt: skip
_ENDOSSO = ("tipo", "emissao", "valor_total_centavos", "situacao_parcela", "diverge")
_PARCELA = ("vencimento", "valor_centavos", "status")
# a versão que vale: a da coleta mais recente que gravou a apólice
_VIGENTE = """
    SELECT DISTINCT ON (a.numero) a.* FROM ezze_apolices a
      JOIN ezze_coletas c ON (c.tenant_id, c.id) = (a.tenant_id, a.coleta_id)
     WHERE a.tenant_id = :t ORDER BY a.numero, c.coletada_em DESC"""


def _travar(conn: Connection, tenant: UUID) -> None:
    conn.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended('ezze-gravar:' || :t, 0))"),
        {"t": str(tenant)},
    )


def _atuais(conn: Connection, tenant: UUID) -> dict[str, Versao]:
    p = {"t": tenant}
    apolices: dict[str, Versao] = {
        r["numero"]: {**{c: r[c] for c in _APOLICE}, "endossos": {}}
        for r in conn.execute(text(_VIGENTE), p).mappings()
    }
    for tabela, colunas in (("ezze_endossos", _ENDOSSO), ("ezze_parcelas", _PARCELA)):
        for r in conn.execute(
            text(
                f"SELECT f.* FROM {tabela} f JOIN ({_VIGENTE}) v"
                " ON (v.tenant_id, v.numero, v.coleta_id)"
                " = (f.tenant_id, f.numero_apolice, f.coleta_id)"
            ),
            p,
        ).mappings():
            valores = {c: r[c] for c in colunas}
            endossos = apolices[r["numero_apolice"]]["endossos"]
            if tabela == "ezze_endossos":
                endossos[r["endosso"]] = {**valores, "parcelas": {}}
            else:
                endossos[r["endosso"]]["parcelas"][r["parcela"]] = valores
    return apolices


def _vinculos(conn: Connection, tenant: UUID) -> dict[str, UUID]:
    """Código da Ezze → corretor. Código em mais de um corretor não escolhe nenhum."""
    return {
        codigo: ids[0]
        for codigo, ids in conn.execute(
            text(
                "SELECT codigo_na_seguradora, array_agg(corretor_id) FROM vinculos_seguradora"
                " WHERE tenant_id = :t AND seguradora = 'ezze'"
                " AND codigo_na_seguradora IS NOT NULL GROUP BY 1"
            ),
            {"t": tenant},
        )
        if len(ids) == 1
    }


def _inserir(
    conn: Connection, tabela: str, chaves: tuple[str, ...], colunas: tuple[str, ...],
    linhas: list[dict[str, Any]],
) -> None:  # fmt: skip
    if linhas:
        nomes = (*chaves, *colunas)
        conn.execute(
            text(
                f"INSERT INTO {tabela} ({', '.join(nomes)})"
                f" VALUES ({', '.join(f':{n}' for n in nomes)})"
            ),
            linhas,
        )


def _inserir_versoes(
    conn: Connection, tenant: UUID, coleta: UUID, versoes: Mapping[str, Versao]
) -> None:
    base = {"tenant_id": tenant, "coleta_id": coleta}
    apolices, endossos, parcelas = [], [], []
    for numero, versao in versoes.items():
        valores = {c: versao[c] for c in _APOLICE} | {"comissoes": Jsonb(versao["comissoes"])}
        apolices.append({**base, "numero": numero, **valores})
        for endosso, e in versao["endossos"].items():
            chave = {**base, "numero_apolice": numero, "endosso": endosso}
            endossos.append({**chave, **{c: e[c] for c in _ENDOSSO}})
            parcelas += [{**chave, "parcela": n, **p} for n, p in e["parcelas"].items()]
    _inserir(conn, "ezze_apolices", ("tenant_id", "numero", "coleta_id"), _APOLICE, apolices)
    chaves = ("tenant_id", "numero_apolice", "endosso", "coleta_id")
    _inserir(conn, "ezze_endossos", chaves, _ENDOSSO, endossos)
    _inserir(conn, "ezze_parcelas", (*chaves, "parcela"), _PARCELA, parcelas)


def _contar(
    pacote: Pacote, atuais: Mapping[str, Versao], novas: Mapping[str, Versao]
) -> dict[str, int]:
    depois = {**atuais, **novas}
    sairam = (1 for n, v in novas.items() if n in atuais and atuais[n]["na_lista"] > v["na_lista"])
    motivos = Counter(m for v in depois.values() for m in v["a_conferir"])
    return {
        "corretoras": pacote.corretoras,
        "listadas": len(pacote.listadas),
        "lidas": len(pacote.apolices),
        "pendentes": len(pacote.listadas.keys() - depois.keys()),
        "novas": len(novas.keys() - atuais.keys()),
        "alteradas": len(novas.keys() & atuais.keys()),
        "sairam_da_lista": sum(sairam),
        # daqui em diante, o total do CRM depois desta coleta
        "apolices": len(depois),
        "fora_da_lista": sum(not v["na_lista"] for v in depois.values()),
        "sem_corretora": sum(
            v["corretor_codigo"] is not None and v["corretor_id"] is None for v in depois.values()
        ),
        "lider_a_conferir": motivos["lider"],
        "status_desconhecido": motivos["status_desconhecido"],
        "tipo_endosso_desconhecido": motivos["tipo_endosso_desconhecido"],
        "detalhe_com_fracao": sum(
            v["valor_detalhe_informativo_centavos"] is None for v in depois.values()
        ),
        "endossos_divergentes": sum(
            e["diverge"] for v in depois.values() for e in v["endossos"].values()
        ),
    }


def _gravar(
    conn: Connection, tenant: UUID, dados: bytes, dry_run: bool, automatica: bool, historico: bool
) -> dict[str, Any]:
    if dry_run:
        conn.execute(text("SET TRANSACTION READ ONLY"))
    pacote = _abrir(dados, historico)
    sha = hashlib.sha256(dados).hexdigest()
    _travar(conn, tenant)
    if conn.scalar(
        text("SELECT EXISTS (SELECT 1 FROM ezze_coletas WHERE tenant_id = :t AND sha256 = :s)"),
        {"t": tenant, "s": sha},
    ):
        return {"resultado": "repetida"}
    ultima = conn.scalar(
        text(
            "SELECT max(coletada_em) FROM ezze_coletas WHERE tenant_id = :t AND situacao <> 'falha'"
        ),
        {"t": tenant},
    )
    if ultima is not None and pacote.coletada_em <= ultima:
        raise Falha("pacote_antigo")
    atuais = _atuais(conn, tenant)
    novas = _versoes(pacote, atuais, _vinculos(conn, tenant))
    situacao = "incompleta" if pacote.incompleta else "ok"
    contagens = _contar(pacote, atuais, novas)
    if not dry_run:
        coleta = conn.execute(
            text(
                "INSERT INTO ezze_coletas (tenant_id, sha256, coletada_em, periodo_ini,"
                " periodo_fim, situacao, contagens, verificadas) VALUES (:t, :sha, :em, :ini, :fim,"
                " :situacao, CAST(:contagens AS jsonb), :verificadas) RETURNING id"
            ),
            {
                "t": tenant,
                "sha": sha,
                "em": pacote.coletada_em,
                "ini": pacote.periodo_ini,
                "fim": pacote.periodo_fim,
                "situacao": situacao,
                # a marca diz a /robos que a agenda já rodou: só então há atraso a medir
                "contagens": json.dumps(contagens | ({"automatica": 1} if automatica else {})),
                # a não encontrada também foi procurada: não pode prender a vez das outras
                "verificadas": sorted({*pacote.apolices, *pacote.refazer_nao_encontradas}),
            },
        ).scalar_one()
        _inserir_versoes(conn, tenant, coleta, novas)
    return {
        "resultado": "ensaio" if dry_run else "gravada",
        "situacao": situacao,
        "contagens": contagens,
    }


# --- conhecidas ---


def _conhecidas(conn: Connection, tenant: UUID, hoje: date) -> Conhecidas:
    """Tudo o que o CRM tem e o que refazer na próxima rodada, a conferida há mais tempo primeiro.

    Refaz um quinto e, além dele, toda a que passaria do prazo se ficasse para a rodada seguinte.
    """
    linhas = conn.execute(
        text(f"""
            SELECT v.numero, v.emissao_lista, v.listada_em, v.vigencia_fim, u.em
              FROM ({_VIGENTE}) v
              LEFT JOIN (SELECT numero, max(coletada_em) AS em
                           FROM ezze_coletas, unnest(verificadas) AS numero
                          WHERE tenant_id = :t GROUP BY 1) u USING (numero)
             ORDER BY u.em NULLS FIRST, v.numero"""),
        {"t": tenant},
    ).all()
    corte = hoje - timedelta(days=DIAS_APOS_VENCER)
    vivas = [r for r in linhas if r.vigencia_fim > corte]
    quinto = -(-len(vivas) // RODIZIO)
    seguinte = proxima_visita(hoje, 2)  # a próxima rodada é a do 1º dia útil; esta, a do 2º
    assert seguinte is not None
    return Conhecidas(
        apolices={
            r.numero: Conhecida(emissao=r.emissao_lista, listada_em=r.listada_em[0]) for r in linhas
        },
        refazer=[
            r.numero
            for i, r in enumerate(vivas)
            if i < quinto or r.em is None or r.em.astimezone(FUSO).date() + PRAZO < seguinte
        ],
    )


def _escrever_conhecidas(engine: Engine, tenant: UUID, destino: Path) -> None:
    """Troca atômica, 0600. Lê e escreve com a trava: o último a escrever tem o dado mais novo."""
    with engine.begin() as conn:
        _travar(conn, tenant)
        dados = _conhecidas(conn, tenant, _hoje()).model_dump_json().encode()
        destino.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        with NamedTemporaryFile(
            dir=destino.parent, prefix=f"{destino.name}.", delete=False
        ) as temporario:
            rascunho = Path(temporario.name)
            try:
                temporario.write(dados)
                temporario.flush()
                os.fsync(temporario.fileno())
                rascunho.replace(destino)
            finally:
                rascunho.unlink(missing_ok=True)


# --- rodada agendada (parte 5) ---


def _pacote_da_rodada(consumir: bool) -> Path:
    """O pacote mais novo que a marca do leitor; a marca vale uma vez: o anterior não volta."""
    marca = PASTA / MARCA
    try:
        desde = marca.stat().st_mtime_ns
        novos = [p for p in PASTA.glob("ezze_*.json") if p.stat().st_mtime_ns >= desde]
        if consumir:  # também sem pacote: um ensaio solto depois não passa por rodada
            marca.unlink()
    except FileNotFoundError:
        novos = []
    except OSError:
        raise Falha("pacote_ilegivel") from None
    if not novos:
        raise FalhaDoLeitor("sem_pacote")  # o leitor morreu antes de guardar
    return max(novos, key=lambda p: p.name)


def _registrar_falha(engine: Engine, tenant: UUID, codigo: str) -> None:
    """Linha de situação 'falha', sem apólice: é o que /robos mostra."""
    hoje = _hoje()
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO ezze_coletas (tenant_id, sha256, coletada_em, periodo_ini,"
                " periodo_fim, situacao, falha, contagens) VALUES (:t, :sha, now(), :ini, :fim,"
                " 'falha', :falha, CAST(:contagens AS jsonb))"
            ),
            {
                "t": tenant,
                "sha": os.urandom(32).hex(),  # não é o do pacote: ele ainda pode ser gravado
                "ini": (hoje.replace(day=1) - timedelta(days=1)).replace(day=1),
                "fim": hoje,
                "falha": codigo,
                "contagens": json.dumps({"automatica": 1}),
            },
        )


def _motivo_aviso(codigo: str) -> str:
    if codigo in ("navegador_sem_login", "captcha_no_portal"):
        return "ezze_coleta_login"
    if codigo == "formato_novo":
        return "ezze_coleta_portal_mudou"
    return "ezze_coleta_falha"


def _avisar(engine: Engine, tenant: UUID, falha: str | None) -> None:
    """Falha: um por dia por situação. Sucesso: "voltou" uma vez depois de falha. Só códigos."""
    if falha:
        hoje = datetime.combine(datetime.now(FUSO).date(), time.min, FUSO)
        avisos.avisar(engine, tenant, "ezze", _motivo_aviso(falha), falha, desde=hoje)
        return
    with engine.begin() as conn:
        queda = conn.execute(
            text(
                "SELECT max(enviado_em) FROM robo_avisos WHERE tenant_id = :t AND robo = 'ezze'"
                " AND starts_with(motivo, 'ezze_coleta_')"
            ),
            {"t": tenant},
        ).scalar_one()
    if queda:
        avisos.avisar(engine, tenant, "ezze", "voltou", "", desde=queda)


def _fechar_rodada(engine: Engine, tenant: UUID, falha: str | None) -> None:
    """Estado e aviso, um sem depender do outro; nenhum muda o resultado da gravação."""
    if falha:
        try:
            _registrar_falha(engine, tenant, falha)
        except SQLAlchemyError:
            print("estado_nao_gravado", file=sys.stderr)
    try:
        _avisar(engine, tenant, falha)
    except Exception as erro:  # noqa: BLE001 — a mensagem pode levar a URL com token: só o tipo
        print(f"aviso_nao_enviado {type(erro).__name__}", file=sys.stderr)


# --- comando ---


def _ler(arquivo: Path) -> bytes:
    try:
        with arquivo.open("rb") as fonte:
            dados = fonte.read(MAX_PACOTE + 1)
    except OSError:
        raise Falha("pacote_ilegivel") from None
    if len(dados) > MAX_PACOTE:
        raise Falha("pacote_invalido")
    return dados


def ezze_gravar_cli(
    url: str | None,
    arquivo: Path | None,
    tenant: str,
    conhecidas: Path,
    dry_run: bool,
    historico: bool = False,
) -> int:
    """Sem arquivo é a rodada agendada: o pacote dela, com estado e aviso.

    Sai 0 gravada, repetida ou ensaio; 1 recusada ou em falha; 2 sem configuração."""
    if not url:
        print("Defina MIGRATION_DATABASE_URL (papel crm_owner).", file=sys.stderr)
        return 2
    if historico and arquivo is None:
        print("--historico não vale na rodada agendada (--rodada).", file=sys.stderr)
        return 2
    engine = create_engine(sqlalchemy_url(url), hide_parameters=True)
    try:
        try:
            with engine.begin() as conn:
                tenant_id = _tenant(conn, tenant)
        except FalhaVistoria as erro:
            print(str(erro), file=sys.stderr)
            return 2
        except SQLAlchemyError:
            print("falha_banco", file=sys.stderr)
            return 1
        rodada = arquivo is None
        try:
            dados = _ler(arquivo or _pacote_da_rodada(consumir=not dry_run))
            with engine.begin() as conn:
                saida = _gravar(conn, tenant_id, dados, dry_run, rodada, historico)
        except Exception as erro:
            if isinstance(erro, Falha):
                motivo = erro.codigo
            elif isinstance(erro, SQLAlchemyError):
                motivo = "falha_banco"
            elif rodada:  # agendada não pode morrer calada
                motivo = "falha_na_gravacao"
                print(f"{motivo} {type(erro).__name__}", file=sys.stderr)
            else:
                raise
            saida = {"resultado": "recusada", "motivo": motivo}
            # a rodada perdida também gasta o prazo: o rodízio é refeito para a próxima
            refazer_arquivo = isinstance(erro, FalhaDoLeitor)
        else:
            refazer_arquivo = True  # na repetida também: refaz o arquivo que faltou
        if refazer_arquivo and not dry_run:
            try:
                _escrever_conhecidas(engine, tenant_id, conhecidas)
            except Exception as erro:
                if not rodada and not isinstance(erro, (OSError, SQLAlchemyError)):
                    raise
                print(f"conhecidas_nao_gravadas {type(erro).__name__}", file=sys.stderr)
                saida.setdefault("motivo", "conhecidas_nao_gravadas")
        if rodada and not dry_run:
            _fechar_rodada(engine, tenant_id, saida.get("motivo"))
        print(json.dumps(saida))
        return 1 if "motivo" in saida else 0
    finally:
        engine.dispose()
