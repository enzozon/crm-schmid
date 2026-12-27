"""Gravador da produção da Suhai (spec 061, partes 4 e 5): python -m app.cli suhai-gravar <pacote>

Sem navegador e com o papel crm_owner. Confere de novo o pacote do leitor e grava numa transação só.
Só insere: cada mudança é uma linha nova, ligada à coleta que a viu. A saída leva só códigos de
motivo e contagens.
"""

import hashlib
import json
import sys
from calendar import monthrange
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any, Literal, NamedTuple, Self
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    TypeAdapter,
    model_validator,
)
from sqlalchemy import Connection, create_engine, text
from sqlalchemy.exc import SQLAlchemyError

from app.base_corretores.leitura_portal import pf_codigo
from app.cadastros.vistoria import FalhaVistoria, _tenant
from app.corretores.schemas import cnpj_valido
from app.db import sqlalchemy_url

MAX_PACOTE = 16 * 1024 * 1024
FUSO = ZoneInfo("America/Sao_Paulo")
FOLGA_RELOGIO = timedelta(minutes=5)
INICIO = datetime(2026, 12, 1, tzinfo=UTC)  # não havia coleta antes: data menor é relógio errado
# o que o leitor sabe dizer; outro texto no lugar do código não é repetido na saída
FALHAS_DO_LEITOR = frozenset(
    {
        "captcha_no_portal", "chrome_ocupado", "codigo_repetido", "erro_portal", "falha_na_coleta",
        "formato_novo", "lista_incompleta", "navegador_sem_login", "tempo_esgotado",
        "termo_no_portal", "teto_de_chamadas", "valor_ilegivel",
    }
)  # fmt: skip


class Falha(Exception):
    def __init__(self, codigo: str) -> None:
        super().__init__(codigo)
        self.codigo = codigo


def _agora() -> datetime:
    return datetime.now(UTC)


# --- pacote ---


def _seguidos(meses: list[str]) -> list[str]:
    # a coleta guarda só o início e o fim: um buraco no meio passaria por mês lido
    ordem = sorted(int(m[:4]) * 12 + int(m[5:]) for m in meses)
    if ordem != list(range(ordem[0], ordem[0] + len(ordem))):
        raise ValueError("meses repetidos ou com buraco")
    return sorted(meses)


def _cnpj(valor: str) -> str:
    if not cnpj_valido(valor):
        raise ValueError("cnpj inválido")
    return valor


Mes = Annotated[str, StringConstraints(pattern=r"^20[0-9]{2}-(0[1-9]|1[0-2])$")]
Meses = Annotated[list[Mes], Field(min_length=1), AfterValidator(_seguidos)]
Documento = Literal["apolice", "endosso"]
Codigo = Annotated[str, StringConstraints(pattern=r"^[0-9]{1,40}$")]
Cnpj = Annotated[str, StringConstraints(pattern=r"^[0-9]{14}$"), AfterValidator(_cnpj)]
Pf = Annotated[str, StringConstraints(pattern=r"^pf-[0-9a-f]{12}$")]
Quantidade = Annotated[int, Field(ge=-(2**31), lt=2**31)]
Centavos = Annotated[int, Field(ge=-(2**63), lt=2**63)]
NomeContagem = Annotated[str, StringConstraints(pattern=r"^[a-z_]{1,40}$")]
Contagem = Annotated[int, Field(ge=0, le=1_000_000)]  # o teto não deixa passar documento
# sem dígito, para não deixar passar documento; hífen e barra passam e a regra 17a decide
NomeStatus = Annotated[str, StringConstraints(pattern=r"^[^0-9]{1,40}$")]


class _Modelo(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


class _Linha(_Modelo):
    mes: Mes
    documento: Documento
    quantidade: Quantidade
    valor_centavos: Centavos


class Status(_Linha):
    nome: NomeStatus | None  # rótulo do portal; não vai para saída nem log

    @model_validator(mode="after")
    def _nulo_so_vazio(self) -> Self:
        if self.nome is None and (self.quantidade or self.valor_centavos):
            raise ValueError("produção sem status")
        return self


class Total(_Linha):
    codigo: Codigo


class Corretor(_Modelo):
    codigo: Codigo
    cnpj: Cnpj | None = None
    pf: Pf | None = None

    @model_validator(mode="after")
    def _um_documento(self) -> Self:
        if self.cnpj and self.pf:
            raise ValueError("cnpj e pf juntos")
        return self


class _Cabecalho(_Modelo):
    versao: Literal[1]
    coletada_em: AwareDatetime
    meses: Meses

    @model_validator(mode="after")
    def _sem_mes_futuro(self) -> Self:
        if self.meses[-1] > _mes_de(self.coletada_em):
            raise ValueError("mês depois da coleta")
        return self


class PacoteFalha(_Cabecalho):
    tipo: Literal["coleta", "canario"]
    falha: str


class PacoteCanario(_Cabecalho):
    tipo: Literal["canario"]
    falha: None
    contagens: dict[NomeContagem, Contagem]


class PacoteColeta(_Cabecalho):
    tipo: Literal["coleta"]
    falha: None
    totais: list[Total]
    status: list[Status]
    corretores: list[Corretor]

    @model_validator(mode="after")
    def _sem_repetir_nem_faltar(self) -> Self:
        pedidos = {(m, d) for m in self.meses for d in ("apolice", "endosso")}
        pares = [(s.mes, s.documento) for s in self.status]
        if (
            set(pares) != pedidos
            or len({(s.mes, s.documento, s.nome) for s in self.status}) != len(self.status)
            or any(s.nome is None and pares.count((s.mes, s.documento)) > 1 for s in self.status)
            or any(t.mes not in self.meses for t in self.totais)
            or len({(t.mes, t.documento, t.codigo) for t in self.totais}) != len(self.totais)
            or len({c.codigo for c in self.corretores}) != len(self.corretores)
        ):
            raise ValueError("linha repetida, faltando ou de mês não pedido")
        return self


class _ComData(BaseModel):
    model_config = ConfigDict(strict=True, hide_input_in_errors=True)
    coletada_em: AwareDatetime


class Recebido(NamedTuple):
    tipo: str
    coletada_em: datetime
    meses: list[str]
    pacote: PacoteColeta | PacoteCanario | PacoteFalha | None  # None: não segue o modelo


def _mes_de(quando: datetime) -> str:
    return f"{quando.astimezone(FUSO):%Y-%m}"


def _sem_repetir(pares: list[tuple[str, Any]]) -> dict[str, Any]:
    if len({chave for chave, _ in pares}) != len(pares):
        raise ValueError("chave repetida")  # o JSON ficaria calado com a última
    return dict(pares)


def _abrir(dados: bytes) -> Recebido:
    """Sem JSON ou sem data confiável é Falha; com data, o que foge do modelo volta sem pacote."""
    try:
        bruto = json.loads(dados, object_pairs_hook=_sem_repetir)
        quando = _ComData.model_validate_json(dados).coletada_em
    except (ValueError, RecursionError):  # inclui ValidationError e texto que não é UTF-8
        raise Falha("pacote_ilegivel") from None
    if not INICIO <= quando <= _agora() + FOLGA_RELOGIO:
        raise Falha("pacote_ilegivel")
    canario = bruto.get("tipo") == "canario"
    modelo: type[PacoteColeta | PacoteCanario | PacoteFalha]
    if bruto.get("falha") is not None:
        modelo = PacoteFalha
    else:
        modelo = PacoteCanario if canario else PacoteColeta
    tipo = "canario" if canario else "coleta"
    try:
        pacote = modelo.model_validate_json(dados)
    except ValueError:
        try:
            meses = TypeAdapter(Meses).validate_python(bruto.get("meses"), strict=True)
        except ValueError:
            meses = [_mes_de(quando)]  # a coleta exige um período; o do pacote não se lê
        return Recebido(tipo, quando, meses, None)
    return Recebido(tipo, quando, pacote.meses, pacote)


def _periodo(meses: list[str]) -> tuple[date, date]:
    fim = _dia_1(meses[-1])
    return _dia_1(meses[0]), fim.replace(day=monthrange(fim.year, fim.month)[1])


def _dia_1(mes: str) -> date:
    return date.fromisoformat(f"{mes}-01")


# --- conferência e versões ---

Chave = tuple[str, str, str]  # mês, documento, código


class Valor(NamedTuple):
    quantidade: int
    valor_centavos: int
    pf_codigo: str | None
    corretor_id: UUID | None


class Candidatos(NamedTuple):
    """Regra 7, na ordem: em cada passo, valor (código, `pf-…` ou CNPJ) → corretores do CRM."""

    vinculos: dict[str, set[UUID]]
    aliases: dict[str, set[UUID]]
    documentos: dict[str, set[UUID]]


def _ligar(candidatos: Candidatos, codigo: str, pf: str | None, cnpj: str | None) -> UUID | None:
    """O primeiro passo com candidato decide; com mais de um corretor nele, "sem corretora"."""
    for passo, valores in (
        (candidatos.vinculos, (codigo, pf)),
        (candidatos.aliases, (codigo, pf)),
        (candidatos.documentos, (cnpj, pf)),
    ):
        achados = {c for v in valores if v for c in passo.get(v, ())}
        if achados:
            return achados.pop() if len(achados) == 1 else None
    return None


def _conferir_status(pacote: PacoteColeta) -> None:
    """Regra 17a: só "Emitida" pode ter produção."""
    for s in pacote.status:
        if (s.quantidade or s.valor_centavos) and (s.nome or "").strip().casefold() != "emitida":
            raise Falha("status_desconhecido")


def _somar(linhas: Sequence[_Linha], par: tuple[str, str]) -> tuple[int, int]:
    do_par = [x for x in linhas if (x.mes, x.documento) == par]
    return sum(x.quantidade for x in do_par), sum(x.valor_centavos for x in do_par)


def _conferir_somas(pacote: PacoteColeta) -> None:
    """Regra 17: por mês e documento, a soma por Corretor é igual à soma por Status."""
    for par in {(s.mes, s.documento) for s in pacote.status}:
        if _somar(pacote.totais, par) != _somar(pacote.status, par):
            raise Falha("painel_nao_fecha")


def _mudancas(
    pacote: PacoteColeta,
    atuais: dict[Chave, Valor],
    candidatos: Candidatos,
    guardados: dict[str, str | None],
) -> dict[Chave, Valor]:
    """Só o que mudou, inclusive só o vínculo (regra 22). `atuais` tem só os meses do pacote."""
    # quem não veio na lista de corretores mantém o pseudônimo que já tinha, também em mês novo
    pfs = guardados | {c.codigo: c.pf for c in pacote.corretores}
    cnpjs = {c.codigo: c.cnpj for c in pacote.corretores}

    def valor(chave: Chave) -> Valor:
        # quem sumiu do painel fica com zero
        pf = pfs.get(chave[2])
        ligada = _ligar(candidatos, chave[2], pf, cnpjs.get(chave[2]))
        return Valor(*lidos.get(chave, (0, 0)), pf, ligada)

    lidos: dict[Chave, tuple[int, int]] = {
        (t.mes, t.documento, t.codigo): (t.quantidade, t.valor_centavos) for t in pacote.totais
    }
    com_valor = {chave[:2] for chave, (q, v) in lidos.items() if q or v}
    if any(
        (a.quantidade or a.valor_centavos) and c[:2] not in com_valor for c, a in atuais.items()
    ):
        raise Falha("portal_vazio")  # regra 18
    depois = {c: valor(c) for c in atuais.keys() | lidos.keys()}
    return {c: v for c, v in sorted(depois.items()) if v != atuais.get(c)}


def _contar(
    pacote: PacoteColeta, atuais: dict[Chave, Valor], novas: dict[Chave, Valor]
) -> dict[str, int]:
    lidas = {(t.mes, t.documento, t.codigo) for t in pacote.totais}
    valem = atuais | novas
    return {
        "linhas": len(lidas),
        "corretores": len(pacote.corretores),
        "novas": len(novas.keys() - atuais.keys()),
        "alteradas": len(novas.keys() & atuais.keys() & lidas),
        "zeradas": sum(
            1 for c in novas.keys() - lidas if atuais[c].quantidade or atuais[c].valor_centavos
        ),
        # corretoras do painel, não linhas
        "sem_corretora": len({c[2] for c in lidas if valem[c].corretor_id is None}),
    }


# --- banco ---


def _travar(conn: Connection, tenant: UUID) -> None:
    conn.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended('suhai-gravar:' || :t, 0))"),
        {"t": str(tenant)},
    )


def _atuais(conn: Connection, tenant: UUID, periodo: tuple[date, date]) -> dict[Chave, Valor]:
    """A versão que vale de cada linha: a da coleta mais recente que a gravou."""
    return {
        (f"{r.mes:%Y-%m}", r.documento, r.corretor_codigo): Valor(
            r.quantidade, r.valor_centavos, r.pf_codigo, r.corretor_id
        )
        for r in conn.execute(
            text(
                "SELECT DISTINCT ON (s.mes, s.documento, s.corretor_codigo) s.*"
                " FROM suhai_totais s"
                " JOIN suhai_coletas c ON (c.tenant_id, c.id) = (s.tenant_id, s.coleta_id)"
                " WHERE s.tenant_id = :t AND s.mes BETWEEN :ini AND :fim"
                " ORDER BY s.mes, s.documento, s.corretor_codigo, c.coletada_em DESC"
            ),
            {"t": tenant, "ini": periodo[0], "fim": periodo[1]},
        )
    }


def _pfs_guardados(conn: Connection, tenant: UUID) -> dict[str, str | None]:
    """O último `pf-…` de cada código, em qualquer mês ou documento."""
    return {
        r.corretor_codigo: r.pf_codigo
        for r in conn.execute(
            text(
                "SELECT DISTINCT ON (s.corretor_codigo) s.corretor_codigo, s.pf_codigo"
                " FROM suhai_totais s"
                " JOIN suhai_coletas c ON (c.tenant_id, c.id) = (s.tenant_id, s.coleta_id)"
                " WHERE s.tenant_id = :t ORDER BY s.corretor_codigo, c.coletada_em DESC"
            ),
            {"t": tenant},
        )
    }


def _candidatos(conn: Connection, tenant: UUID) -> Candidatos:
    """Só corretores deste tenant e não anonimizados. O `pf-…` do CPF é calculado em memória."""
    achados = Candidatos({}, {}, {})
    for passo, valor, corretor in conn.execute(
        text(
            "WITH vivos AS (SELECT id, tipo, documento FROM corretores"
            " WHERE tenant_id = :t AND anonimizado_em IS NULL)"
            " SELECT 'vinculos', v.codigo_na_seguradora, c.id FROM vinculos_seguradora v"
            " JOIN vivos c ON c.id = v.corretor_id WHERE v.tenant_id = :t"
            " AND v.seguradora = 'suhai' AND v.codigo_na_seguradora IS NOT NULL"
            " UNION ALL SELECT 'aliases', a.codigo, c.id FROM aliases_seguradora a"
            " JOIN vivos c ON c.id = a.corretor_id WHERE a.tenant_id = :t"
            " AND a.seguradora = 'suhai' AND a.status_revisao IN ('auto', 'aprovado')"
            " UNION ALL SELECT tipo::text, documento, id FROM vivos WHERE documento IS NOT NULL"
        ),
        {"t": tenant},
    ):
        if passo == "vinculos":
            achados.vinculos.setdefault(valor, set()).add(corretor)
        elif passo == "aliases":
            achados.aliases.setdefault(valor, set()).add(corretor)
        else:
            chave = pf_codigo(valor) if passo == "pf" else valor
            achados.documentos.setdefault(chave, set()).add(corretor)
    return achados


def _inserir_totais(
    conn: Connection, tenant: UUID, coleta: UUID, novas: dict[Chave, Valor]
) -> None:
    if novas:
        conn.execute(
            text(
                "INSERT INTO suhai_totais (tenant_id, coleta_id, mes, documento, corretor_codigo,"
                " quantidade, valor_centavos, pf_codigo, corretor_id) VALUES (:t, :coleta, :mes,"
                " :documento, :codigo, :quantidade, :valor_centavos, :pf_codigo, :corretor_id)"
            ),
            [
                {
                    "t": tenant,
                    "coleta": coleta,
                    "mes": _dia_1(mes),
                    "documento": documento,
                    "codigo": codigo,
                    **valor._asdict(),
                }
                for (mes, documento, codigo), valor in novas.items()
            ],
        )


def _gravar(conn: Connection, tenant: UUID, dados: bytes, dry_run: bool) -> dict[str, Any]:
    if dry_run:
        conn.execute(text("SET TRANSACTION READ ONLY"))
    recebido = _abrir(dados)
    pacote, periodo = recebido.pacote, _periodo(recebido.meses)
    sha = hashlib.sha256(dados).hexdigest()
    _travar(conn, tenant)
    if conn.scalar(
        text("SELECT EXISTS (SELECT 1 FROM suhai_coletas WHERE tenant_id = :t AND sha256 = :s)"),
        {"t": tenant, "s": sha},
    ):
        return {"resultado": "repetida"}
    novas: dict[Chave, Valor] = {}
    contagens: dict[str, int] = {}
    falha = None
    if pacote is None:
        falha = "pacote_invalido"
    elif isinstance(pacote, PacoteFalha):
        falha = pacote.falha if pacote.falha in FALHAS_DO_LEITOR else "falha_na_coleta"
    elif isinstance(pacote, PacoteCanario):
        contagens = pacote.contagens
    else:
        try:
            _conferir_status(pacote)
            _conferir_somas(pacote)
            if conn.scalar(
                text(
                    "SELECT EXISTS (SELECT 1 FROM suhai_coletas WHERE tenant_id = :t"
                    " AND tipo = 'coleta' AND situacao = 'ok' AND coletada_em >= :em"
                    " AND periodo_ini <= :fim AND periodo_fim >= :ini)"
                ),
                {"t": tenant, "em": pacote.coletada_em, "ini": periodo[0], "fim": periodo[1]},
            ):
                # sem linha: não é falha da coleta, e como coleta boa mudaria o número fechado
                return {"resultado": "recusada", "motivo": "pacote_antigo"}
            atuais = _atuais(conn, tenant, periodo)
            novas = _mudancas(
                pacote, atuais, _candidatos(conn, tenant), _pfs_guardados(conn, tenant)
            )
            contagens = _contar(pacote, atuais, novas)
        except Falha as erro:
            falha = erro.codigo
    if not dry_run:
        coleta = conn.execute(
            text(
                "INSERT INTO suhai_coletas (tenant_id, tipo, sha256, coletada_em, periodo_ini,"
                " periodo_fim, situacao, falha, contagens) VALUES (:t, :tipo, :sha, :em, :ini,"
                " :fim, :situacao, :falha, CAST(:contagens AS jsonb)) RETURNING id"
            ),
            {
                "t": tenant,
                "tipo": recebido.tipo,
                "sha": sha,
                "em": recebido.coletada_em,
                "ini": periodo[0],
                "fim": periodo[1],
                "situacao": "falha" if falha else "ok",
                "falha": falha,
                "contagens": json.dumps(contagens),
            },
        ).scalar_one()
        _inserir_totais(conn, tenant, coleta, novas)
    if falha:
        return {"resultado": "recusada", "motivo": falha}
    return {
        "resultado": "ensaio" if dry_run else "gravada",
        "tipo": recebido.tipo,
        "contagens": contagens,
    }


# --- comando ---


def _ler(arquivo: Path) -> bytes:
    try:
        with arquivo.open("rb") as fonte:
            dados = fonte.read(MAX_PACOTE + 1)
    except OSError:
        raise Falha("pacote_ilegivel") from None
    if len(dados) > MAX_PACOTE:
        raise Falha("pacote_ilegivel")
    return dados


def suhai_gravar_cli(url: str | None, arquivo: Path, tenant: str, dry_run: bool) -> int:
    """Sai 0 gravada, repetida ou ensaio; 1 recusada ou em falha; 2 sem configuração."""
    if not url:
        print("Defina MIGRATION_DATABASE_URL (papel crm_owner).", file=sys.stderr)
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
        try:
            dados = _ler(arquivo)
            with engine.begin() as conn:
                saida = _gravar(conn, tenant_id, dados, dry_run)
        except (Falha, SQLAlchemyError) as erro:
            motivo = erro.codigo if isinstance(erro, Falha) else "falha_banco"
            saida = {"resultado": "recusada", "motivo": motivo}
        print(json.dumps(saida))
        return 1 if "motivo" in saida else 0
    finally:
        engine.dispose()
