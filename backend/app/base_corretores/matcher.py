"""Casamento de registros de seguradoras com a base de corretores."""

from typing import Literal, NamedTuple
from uuid import UUID

from rapidfuzz import fuzz

from app.base_corretores.normalizacao import normalizar_nome

LIMIAR = 75


class RegistroFonte(NamedTuple):
    codigo: str
    nome: str
    cnpj: str | None
    status_no_portal: str | None
    truncado_em: int | None
    origem_cnpj: str | None = None  # como o CNPJ foi resolvido pelo nome (Q29)
    cnpj_sugerido: str | None = None  # CNPJ deduzido pela fonte, nunca prova (Q30)
    observacao: str | None = None  # texto da fonte sobre a dedução (Q30)
    cpf: str | None = None  # spec 043, regra 10: casa por documento; nunca vai a log


class CorretorBase(NamedTuple):
    id: UUID
    documento: str
    nome: str


class Candidato(NamedTuple):
    corretor_id: UUID
    score: float


class ResultadoMatch(NamedTuple):
    registro: RegistroFonte
    metodo: Literal["cnpj", "alias", "nome", "nenhum"]
    corretor_id: UUID | None
    status: Literal["auto", "pendente", "nao_encontrada"]
    pre_aprovar: bool
    candidatos: list[Candidato]


def _prefixo(reg: RegistroFonte) -> str:
    """Nome normalizado sem o último token se o nome pode ter sido cortado.

    O último token é descartado após normalizar: a expansão de L/LT/LTD para LTDA
    só afeta esse token, que sai de qualquer forma.
    """
    norm = normalizar_nome(reg.nome)
    if reg.truncado_em and len(reg.nome.strip()) >= reg.truncado_em:
        return norm.rpartition(" ")[0]
    return norm


def _score(reg: RegistroFonte, prefixo: str, base: CorretorBase) -> float:
    nb = normalizar_nome(base.nome)
    n = reg.truncado_em or len(nb)
    corte = nb[:n]
    # prefixo termina em limite de palavra do nome da base
    if prefixo and corte.startswith(prefixo) and nb[len(prefixo) :][:1] in ("", " "):
        return 100.0
    return float(fuzz.token_set_ratio(normalizar_nome(reg.nome), corte))


def casar(
    registros: list[RegistroFonte],
    base: list[CorretorBase],
    aliases_aprovados: dict[str, UUID],
) -> list[ResultadoMatch]:
    por_cnpj = {b.documento: b.id for b in base}
    doc_por_id = {b.id: b.documento for b in base}
    saida: list[ResultadoMatch] = []
    for reg in registros:
        aprovado = aliases_aprovados.get(reg.codigo)
        # alias aprovado vence CNPJ inferido do nome, mas não documento real divergente
        inferido = reg.origem_cnpj is not None and aprovado is not None
        documento = reg.cnpj or reg.cpf
        if (
            aprovado is not None
            and documento
            and not inferido
            and doc_por_id.get(aprovado) != documento
        ):
            cands = [Candidato(aprovado, 100.0)]
            if (outro := por_cnpj.get(documento)) and outro != aprovado:
                cands.append(Candidato(outro, 100.0))
            saida.append(ResultadoMatch(reg, "alias", None, "pendente", False, cands))
            continue
        if documento and documento in por_cnpj and not inferido:
            saida.append(ResultadoMatch(reg, "cnpj", por_cnpj[documento], "auto", False, []))
            continue
        if aprovado is not None:
            saida.append(ResultadoMatch(reg, "alias", aprovado, "auto", False, []))
            continue
        prefixo = _prefixo(reg)
        pontuados = sorted(
            ((b.id, _score(reg, prefixo, b)) for b in base), key=lambda t: t[1], reverse=True
        )
        cands = [Candidato(i, s) for i, s in pontuados if s >= LIMIAR][:3]
        if not cands:
            saida.append(ResultadoMatch(reg, "nenhum", None, "nao_encontrada", False, []))
            continue
        pre = sum(c.score >= 92 for c in cands) == 1
        saida.append(ResultadoMatch(reg, "nome", None, "pendente", pre, cands))
    return saida
