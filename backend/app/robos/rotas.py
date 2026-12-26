import re
from collections.abc import Sequence
from datetime import date, datetime, timedelta
from pathlib import Path as Caminho
from typing import Annotated, Any, Literal, NamedTuple
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response
from pydantic import BaseModel, StringConstraints
from sqlalchemy import Row, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.auth.deps import DbDep, UsuarioAtual, exige_papel
from app.producao.coletas import GestorDep, pedir_coleta
from app.robos import batimento
from app.robos.avisos import manutencao_bradesco
from app.robos.campos import CampoComErro, citar_campos, ler_campos
from app.robos.catalogo import CATALOGO, Orientacao, Robo, Tipo
from app.robos.diagnostico import CONFIANCA_SELETOR, Diagnostico
from app.robos.fila import (
    _POR_SEGURADORA,
    SEGURADORAS,
    Disparo,
    ItemFila,
    Selecao,
    itens,
    preparar_lote,
    todas_filas,
)
from app.robos.fontes import Fonte, fontes
from app.robos.historico import MOTIVOS, motivo_info, pasta_rodada
from app.robos.previa import caminho_print
from app.robos.rotinas import Rotina, rotinas

router = APIRouter(prefix="/robos", tags=["robos"], responses={401: {}, 403: {}})
Leitor = Annotated[UsuarioAtual, Depends(exige_papel("gestor", "administrativo"))]
Interno = Annotated[UsuarioAtual, Depends(exige_papel("gestor", "administrativo", "comercial"))]
Origem = Literal["canario", "execucao", "pedido", "coleta"]
Estado = Literal["no_ar", "parado", "sem_dados", "com_erro"]
LIMITES = batimento.LIMITES


class UltimoErro(BaseModel):
    resolvida: bool
    codigo: str
    em: datetime
    campos: list[CampoComErro]


class UltimaRodada(BaseModel):
    resultado: Literal["ok", "parcial", "erro"]
    terminada_em: datetime


class MotivoInfo(BaseModel):
    titulo: str
    explicacao: str
    acao: str


class Rodada(BaseModel):
    id: UUID
    robo: Robo
    iniciada_em: datetime
    terminada_em: datetime
    duracao_s: float
    resultado: Literal["ok", "parcial", "erro"]
    resumo: str
    motivo: str | None
    motivo_info: MotivoInfo | None
    detalhe: dict[str, Any]
    campos: list[CampoComErro]
    o_que_aconteceu: str
    prints: int


class Etapas(BaseModel):
    falta_dado: int = 0
    pronto: int = 0
    previa: int = 0
    esperando: int = 0


class SeteDias(BaseModel):
    preparados: int = 0
    enviados: int = 0
    falhas: int = 0


class Versao(BaseModel):
    codigo: str
    data: date
    atual: bool


def versao_batimento(valor: str | None) -> Versao | None:
    if not valor or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2} [a-f0-9]{7}", valor):
        return None
    dia, codigo = valor.split()
    try:
        data = date.fromisoformat(dia)
    except ValueError:
        return None
    # só o commit conta (a data é a da pasta do release); API sem versão conhecida não acusa ninguém
    da_api = batimento.VERSAO
    return Versao(codigo=codigo, data=data, atual=da_api is None or da_api.split()[-1] == codigo)


class Pausa(BaseModel):
    motivo: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=200)]
        | None
    )


class Cartao(BaseModel):
    robo: Robo
    estado: Estado
    ultimo_batimento: datetime | None
    ultima_execucao: datetime | None
    proxima_execucao: datetime | None
    taxa_7d: float | None
    taxa_30d: float | None
    ultimo_erro: UltimoErro | None
    manutencao: str | None = None  # "Bradesco em manutenção até 27/12" (#583)
    canario_falhas: list[Robo] = []
    etapas: Etapas | None
    sete_dias: SeteDias | None
    envio_real: bool | None
    pausado_motivo: str | None
    versao: Versao | None
    bloqueio: str | None
    acionavel: bool
    pedido_pendente: bool
    rodando: bool
    ultima_rodada: UltimaRodada | None
    ultima_previa_em: datetime | None  # última prévia pronta; nulo nas rotinas


class ErroRobo(UltimoErro):
    origem: Origem
    id: str
    robo: Robo
    tipo: Tipo
    titulo: str
    par_id: UUID | None
    pedido_id: UUID | None
    protocolo: str | None
    corretora: str | None
    seguradora: Robo | None = None
    o_que_aconteceu: str


class DetalheErro(ErroRobo):
    como_corrigir: str
    tentativas: int | None
    seletores_falhos: list[str] | None
    passo: str | None = None
    diagnostico: Diagnostico | None = None


class SeletorProposto(BaseModel):
    """Sugestão da IA para o gestor conferir; nunca aplicada pelo robô (spec 022, regra 5)."""

    execucao_id: str
    em: datetime
    passo: str | None
    seletor_sugerido: str
    confianca: float
    explicacao_pt: str


class Erros(BaseModel):
    itens: list[ErroRobo]
    proximo: str | None


class VisaoRobos(BaseModel):
    """P3 (#390): estado, filas e rodadas numa chamada; comercial recebe só rodadas."""

    cartoes: list[Cartao] | None = None
    filas: dict[Robo, list[ItemFila]] | None = None
    rodadas: dict[Robo, list[Rodada]]
    fontes: list[Fonte] | None = None


def orientacao(codigo: str, robo: Robo) -> Orientacao:
    guia = CATALOGO.get(f"{robo}.{codigo}") or CATALOGO.get(codigo)
    return guia or Orientacao(
        robo=robo,
        tipo="tecnico",
        titulo=codigo,
        o_que_aconteceu=codigo,
        como_corrigir="Sem orientação cadastrada.",
    )


@router.get(
    "/catalogo", dependencies=[Depends(exige_papel("gestor", "administrativo", "comercial"))]
)
def catalogo() -> dict[str, Orientacao]:
    return CATALOGO


def taxas(db: Session, dias: int) -> dict[str, float]:
    contagens: dict[str, list[int]] = {}
    for robo, codigo, sucesso, n in db.execute(
        text("SELECT * FROM robos_taxas(:dias)"), {"dias": dias}
    ):
        if sucesso or (codigo and orientacao(codigo, robo).tipo == "tecnico"):
            totais = contagens.setdefault(robo, [0, 0])
            totais[0] += n if sucesso else 0
            totais[1] += n
    return {robo: 100 * ok / total for robo, (ok, total) in contagens.items()}


class Quadro(NamedTuple):
    estados: dict[Robo, Estado]
    batidas: dict[tuple[str, str], Row[Any]]
    ultimas: dict[str, Row[Any]]
    erros: Sequence[Row[Any]]  # o mais recente de cada robô
    canario_falhas: list[Robo]


def quadro_saude(db: Session) -> Quadro:
    agora = db.execute(text("SELECT now()")).scalar_one()
    batidas = {(r.robo, r.etapa): r for r in db.execute(text("SELECT * FROM robos_saude()"))}
    sessao = batidas.get(("bradesco", "sessao"))
    ultimas = {
        r.robo: r
        for r in db.execute(
            # previa_em: sucesso é prévia pronta (vencida também conta) ou envio feito. O envio é
            # sempre a última finalização do par (dali o par não volta à fila); só o conciliado
            # pelo robô pode ter outra depois, e o código o denuncia. Do mais novo para o mais
            # antigo, para no primeiro que não é envio.
            text("""
        WITH eventos AS MATERIALIZED (SELECT * FROM robos_eventos() WHERE origem <> 'pedido'),
        ultimos AS (
            SELECT DISTINCT ON (robo) robo,em,codigo FROM eventos
             WHERE codigo IS DISTINCT FROM 'cancelada_pela_equipe'
             ORDER BY robo,em DESC,id DESC
        )
        SELECT u.*, p.em AS previa_em FROM ultimos u LEFT JOIN LATERAL (
            SELECT s.em FROM (
                SELECT e.id,e.par_id,e.em FROM eventos e
                 WHERE e.robo = u.robo AND e.origem = 'execucao' AND e.sucesso
                   AND e.codigo IS DISTINCT FROM 'reconciliado_auto'
                 ORDER BY e.em DESC OFFSET 0
            ) s
             WHERE NOT EXISTS (
                SELECT FROM cadastro_ler_finalizacao(s.par_id) f WHERE f.id::text = s.id)
             ORDER BY s.em DESC LIMIT 1
        ) p ON true
    """)
        )
    }
    linhas_erro = db.execute(
        text("""
        WITH erros AS MATERIALIZED (SELECT * FROM robos_erros(30)), ultimos AS (
            SELECT DISTINCT ON (robo) robo, em, codigo, resolvida, origem, id
            FROM erros
            -- o canário é um cartão só: a falha aberta de uma seguradora vence a resolvida de outra
            ORDER BY robo, (robo = 'canario' AND resolvida), em DESC, id DESC
        )
        SELECT u.*, d.diagnostico, CASE WHEN u.robo = 'canario' THEN ARRAY(
                   SELECT DISTINCT seguradora FROM erros
                    WHERE origem = 'canario' AND NOT resolvida ORDER BY 1) END AS seguradoras
        FROM ultimos u LEFT JOIN robos_diagnosticos() d ON (d.origem, d.id) = (u.origem, u.id)
    """)
    ).all()
    canario_falhas = [
        _POR_SEGURADORA[s] for r in linhas_erro for s in r.seguradoras or () if s in _POR_SEGURADORA
    ]
    estados: dict[Robo, Estado] = {}
    for robo, limite in LIMITES.items():
        b = batidas.get((robo, "ciclo"))
        ultima = ultimas.get(robo)
        estado: Estado = "sem_dados"
        if b:
            prazo = b.ultimo_em + limite
            if robo == "canario" and b.proxima_em:
                prazo = b.proxima_em + timedelta(minutes=10)
            if agora >= prazo:
                estado = "parado"
            elif (
                (robo in ("backup", "excelsior") and b.resultado == "erro")
                or (robo == "canario" and canario_falhas)
                or (ultima and ultima.codigo and orientacao(ultima.codigo, robo).tipo == "tecnico")
            ):
                estado = "com_erro"
            else:
                estado = "no_ar"
        if robo == "bradesco" and sessao and sessao.resultado == "login":
            desde = sessao.resultado_desde or sessao.ultimo_em
            if agora - desde >= timedelta(minutes=15):
                estado = "com_erro"
        estados[robo] = estado
    return Quadro(estados, batidas, ultimas, linhas_erro, canario_falhas)


@router.get("")
def saude(db: DbDep, usuario: Leitor) -> list[Cartao]:
    db.execute(text("SELECT robo_expirar()"))
    estados, batidas, ultimas, linhas_erro, canario_falhas = quadro_saude(db)
    falhas = {
        r.robo: UltimoErro(
            codigo=r.codigo, em=r.em, resolvida=r.resolvida, campos=ler_campos(r.diagnostico)
        )
        for r in linhas_erro
    }
    pedidos = db.execute(
        text("""
        SELECT robo, situacao FROM robo_pedidos WHERE situacao IN ('pendente','rodando') UNION
        SELECT 'bradesco', situacao FROM coletas_bradesco
         WHERE situacao IN ('pendente','rodando')
    """)
    ).all()
    pendentes = {p.robo for p in pedidos}
    executando = {p.robo for p in pedidos if p.situacao == "rodando"}
    sete, trinta = taxas(db, 7), taxas(db, 30)
    rodadas = {
        r.robo: r
        for r in db.execute(
            text("""
        SELECT DISTINCT ON (robo) robo, terminada_em, resultado
        FROM robo_rodadas WHERE tenant_id IS NULL OR tenant_id = :t
        ORDER BY robo, terminada_em DESC, id DESC
    """),
            {"t": usuario.tenant_id},
        )
    }
    etapas: dict[str, dict[str, int]] = {}
    for r in db.execute(
        text(
            "SELECT seguradora,etapa,count(*) n FROM robos_pedidos(NULL) GROUP BY seguradora,etapa"
        )
    ):
        etapas.setdefault(r.seguradora, {})[r.etapa] = r.n
    totais = {
        r["robo"]: SeteDias.model_validate(r)
        for r in db.execute(text("SELECT * FROM robos_sete_dias()")).mappings()
    }
    configs = {
        r.seguradora: r
        for r in db.execute(
            text(
                "SELECT seguradora,envio_real_ativo,robo_pausado_motivo FROM seguradora_config "
                "WHERE tenant_id=:t"
            ),
            {"t": usuario.tenant_id},
        )
    }
    cartoes = []
    manutencao = manutencao_bradesco(db)
    sessao = batidas.get(("bradesco", "sessao"))
    sessao_login_desde = None
    if sessao and sessao.resultado == "login":
        desde = sessao.resultado_desde or sessao.ultimo_em
        agora = db.execute(text("SELECT now()")).scalar_one()
        if agora - desde >= timedelta(minutes=15):
            sessao_login_desde = desde
    for robo, estado in estados.items():
        seguradora = SEGURADORAS.get(robo)
        config = configs.get(seguradora or "")
        b = batidas.get((robo, "ciclo"))
        rodada = rodadas.get(robo)
        ultima = ultimas.get(robo)
        if robo == "bradesco" and sessao_login_desde is not None:
            falhas[robo] = UltimoErro(
                codigo="sessao_login", em=sessao_login_desde, resolvida=False, campos=[]
            )
        aviso_manutencao = manutencao if robo == "bradesco" else None
        if aviso_manutencao:  # portal fora de propósito: nem erro, nem pedido de login
            estado = "no_ar" if estado == "com_erro" else estado
            falhas.pop(robo, None)
        bloqueio = None
        if robo == "backup":
            bloqueio = BLOQUEIO_BACKUP
        elif robo in {"zurich", "metlife", "youse"} and estado in ("sem_dados", "parado"):
            bloqueio = {"metlife": "Serviço da MetLife desligado"}.get(
                robo, f"Serviço da {robo.capitalize()} desligado"
            )
        elif robo not in SEGURADORAS:
            if usuario.papel != "gestor":
                bloqueio = "Somente o gestor pode disparar esta rotina"
            elif robo in pendentes:
                bloqueio = "Pedido em andamento"
            elif robo == "canario" and "excelsior" not in configs:
                bloqueio = "Seguradora sem configuração"
        cartoes.append(
            Cartao(
                robo=robo,
                estado=estado,
                ultimo_batimento=b.ultimo_em if b else None,
                ultima_execucao=b.ultimo_em
                if b and robo == "backup"
                else ultima.em
                if ultima
                else None,
                proxima_execucao=b.proxima_em if b else None,
                taxa_7d=sete.get(robo),
                taxa_30d=trinta.get(robo),
                ultimo_erro=falhas.get(robo),
                manutencao=aviso_manutencao,
                canario_falhas=canario_falhas if robo == "canario" else [],
                acionavel=robo in SEGURADORAS
                or (usuario.papel == "gestor" and robo in ("canario", "bradesco")),
                bloqueio=bloqueio,
                etapas=Etapas.model_validate(etapas.get(seguradora, {})) if seguradora else None,
                sete_dias=totais.get(robo, SeteDias()) if seguradora else None,
                envio_real=(
                    bool(
                        config
                        and config.envio_real_ativo
                        and seguradora not in {"zurich", "metlife", "youse"}
                    )
                    if seguradora
                    else None
                ),
                pausado_motivo=config.robo_pausado_motivo if config else None,
                versao=versao_batimento(b.versao) if b and seguradora else None,
                pedido_pendente=robo in pendentes,
                rodando=robo in executando,
                ultima_rodada=UltimaRodada(
                    resultado=rodada.resultado, terminada_em=rodada.terminada_em
                )
                if rodada
                else None,
                ultima_previa_em=ultima.previa_em if ultima else None,
            )
        )
    return cartoes


@router.get("/erros")
def erros(
    db: DbDep,
    _usuario: Leitor,
    robo: Robo | None = None,
    tipo: Tipo | None = None,
    todos: bool = False,
    dias: Annotated[int, Query(ge=1, le=30)] = 7,
    cursor: Annotated[str | None, Query(max_length=160)] = None,
) -> Erros:
    db.execute(text("SELECT robo_expirar()"))
    filtros = ["true"]
    params: dict[str, object] = {"dias": dias}
    if robo:
        filtros.append("robo=:robo")
        params["robo"] = robo
    # o mesmo código que orientacao() mostra: "<robo>.<codigo>" quando existe no catálogo
    efetivo = "CASE WHEN robo||'.'||codigo = ANY(:catalogo) THEN robo||'.'||codigo ELSE codigo END"
    if tipo == "tecnico":
        filtros.append(f"{efetivo} <> ALL(:codigos)")
        params["codigos"] = [c for c, v in CATALOGO.items() if v.tipo != "tecnico"]
    elif tipo:
        filtros.append(f"{efetivo} = ANY(:codigos)")
        params["codigos"] = [c for c, v in CATALOGO.items() if v.tipo == tipo]
    elif not todos:
        filtros.append(f"{efetivo} <> ALL(:codigos)")
        params["codigos"] = [c for c, v in CATALOGO.items() if v.tipo == "dado"]
    if "codigos" in params:
        params["catalogo"] = list(CATALOGO)
    if cursor:
        try:
            hora, origem, ident = cursor.split("|")
            em = datetime.fromisoformat(hora)
            if em.tzinfo is None or origem not in ("execucao", "canario", "pedido", "coleta"):
                raise ValueError
        except ValueError as exc:
            raise HTTPException(422, "Cursor inválido") from exc
        filtros.append("(em,origem,id)<(:em,:origem,:id)")
        params.update(em=em, origem=origem, id=ident)
    rows = (
        db.execute(
            text(
                "WITH erros AS (SELECT * FROM robos_erros(:dias) WHERE "
                + " AND ".join(filtros)
                + " ORDER BY em DESC,origem DESC,id DESC LIMIT 51)"
                " SELECT e.*, d.diagnostico FROM erros e"
                " LEFT JOIN robos_diagnosticos() d ON d.origem=e.origem AND d.id=e.id"
                " ORDER BY e.em DESC,e.origem DESC,e.id DESC"
            ),
            params,
        )
        .mappings()
        .all()
    )
    itens = []
    for row in rows[:50]:
        guia = orientacao(row["codigo"], row["robo"])
        campos = ler_campos(row["diagnostico"])
        itens.append(
            ErroRobo.model_validate(
                {
                    **row,
                    "seguradora": _POR_SEGURADORA.get(row["seguradora"]),
                    "tipo": guia.tipo,
                    "titulo": guia.titulo,
                    "campos": campos,
                    "o_que_aconteceu": citar_campos(guia.o_que_aconteceu, campos),
                }
            )
        )
    proximo = None
    if len(rows) > 50:
        ultimo = itens[-1]
        proximo = f"{ultimo.em.isoformat()}|{ultimo.origem}|{ultimo.id}"
    return Erros(itens=itens, proximo=proximo)


# Os canários gravam identificadores, seletores ou caminhos. Os quatro textos com
# espaços são os rótulos estáticos que o canário do Bradesco procura no bundle.
CAMPO_CANARIO = re.compile(r'(?=[^ ]*[^\W\d_])[\w#.\[\]="()/%:-]{1,120}')
ROTULOS_CANARIO_BRADESCO = {
    "PROTOCOLO - ",
    "cadastro em andamento",
    "localizado cadastro na CIA",
    "Inclua um Sócio",
}


@router.get("/erros/{origem}/{id}", responses={404: {}})
def detalhe(origem: Origem, id: str, db: DbDep, _usuario: Leitor) -> DetalheErro:
    db.execute(text("SELECT robo_expirar()"))
    row = (
        db.execute(
            text("SELECT * FROM robos_erros(30) WHERE origem=:origem AND id=:id"),
            {"origem": origem, "id": id},
        )
        .mappings()
        .one_or_none()
    )
    if not row:
        raise HTTPException(404, "Erro não encontrado")
    guia = orientacao(row["codigo"], row["robo"])
    seletores = row["seletores_falhos"]
    ia = db.execute(
        text("SELECT passo, diagnostico FROM robos_diagnosticos() WHERE origem=:origem AND id=:id"),
        {"origem": origem, "id": id},
    ).one_or_none()
    campos = ler_campos(ia.diagnostico if ia else None)
    return DetalheErro.model_validate(
        {
            **row,
            **guia.model_dump(),
            "seguradora": _POR_SEGURADORA.get(row["seguradora"]),
            "campos": campos,
            "o_que_aconteceu": citar_campos(guia.o_que_aconteceu, campos),
            "seletores_falhos": [
                s
                for s in seletores
                if isinstance(s, str)
                and (CAMPO_CANARIO.fullmatch(s) or s in ROTULOS_CANARIO_BRADESCO)
            ]
            if seletores is not None
            else None,
            "passo": ia.passo if ia else None,
            "diagnostico": ia.diagnostico if ia else None,
        }
    )


@router.get("/seletores-propostos", dependencies=[Depends(exige_papel("gestor"))])
def seletores_propostos(db: DbDep) -> list[SeletorProposto]:
    rows = db.execute(
        text("""
        SELECT id, em, passo, diagnostico FROM robos_diagnosticos()
        WHERE diagnostico->>'seletor_sugerido' IS NOT NULL
          AND (diagnostico->>'confianca')::numeric >= :minimo
          AND em >= now() - interval '30 days'
        ORDER BY em DESC LIMIT 20
    """),
        {"minimo": CONFIANCA_SELETOR},
    )
    return [
        SeletorProposto(
            execucao_id=r.id,
            em=r.em,
            passo=r.passo,
            seletor_sugerido=r.diagnostico["seletor_sugerido"],
            confianca=r.diagnostico["confianca"],
            explicacao_pt=r.diagnostico["explicacao_pt"],
        )
        for r in rows
    ]


BLOQUEIO_BACKUP = "Roda todos os dias às 12h30"


@router.put("/{robo}/pausa", status_code=204, responses={404: {}})
def pausar(robo: str, pausa: Pausa, db: DbDep, _usuario: GestorDep) -> Response:
    seguradora = SEGURADORAS.get(_robo(robo))
    if not seguradora:
        raise HTTPException(404, "Robô sem pausa")
    try:
        db.execute(text("SELECT robo_pausar(:s,:m)"), {"s": seguradora, "m": pausa.motivo})
    except DBAPIError as erro:
        if getattr(erro.orig, "sqlstate", None) != "P0002":
            raise
        raise HTTPException(404, "Seguradora sem configuração") from erro
    return Response(status_code=204)


@router.get("/{robo}/fila", responses={404: {}})
def fila(robo: str, db: DbDep, _usuario: Leitor) -> list[ItemFila]:
    seguradora = SEGURADORAS.get(_robo(robo))
    return itens(db, seguradora) if seguradora else []


@router.post(
    "/{robo}/disparar",
    status_code=202,
    responses={404: {}, 409: {}, 423: {}},
    response_model_exclude_none=True,
)
def disparar(
    robo: str, db: DbDep, usuario: Leitor, response: Response, selecao: Selecao | None = None
) -> Disparo:
    nome = _robo(robo)
    if nome in SEGURADORAS:
        if selecao is None:
            raise HTTPException(422, "par_ids")
        return preparar_lote(db, SEGURADORAS[nome], selecao.par_ids)
    if usuario.papel != "gestor":
        raise HTTPException(403, "Somente o gestor pode disparar esta rotina")
    if nome == "backup":
        raise HTTPException(409, BLOQUEIO_BACKUP)
    if nome == "bradesco":
        pedir_coleta(db, usuario, response)
        if response.status_code == 409:
            raise HTTPException(409, "Pedido em andamento")
        return Disparo(disparados=1, ignorados=[])
    try:
        db.execute(text("SELECT robo_pedir(:robo)"), {"robo": nome})
    except DBAPIError as exc:
        codigo = getattr(exc.orig, "sqlstate", None)
        mensagens = {
            "RB403": "Sem permissão",
            "RB404": "Robô não acionável",
            "RB409": "Pedido em andamento",
            "RB423": "Seguradora sem configuração",
        }
        if codigo in mensagens:
            raise HTTPException(int(codigo[2:]), mensagens[codigo]) from exc
        raise
    return Disparo(disparados=1, ignorados=[])


@router.get(
    "/execucoes/{id}/prints/{n}",
    response_class=Response,
    responses={200: {"content": {"image/png": {}}}, 404: {}},
)
def print_da_previa(
    id: UUID, n: Annotated[int, Path(ge=1, le=20)], db: DbDep, _usuario: Interno
) -> Response:
    """Spec 024: o n-ésimo print (1 = primeira etapa) da prévia ou da revisão manual (o último
    é a tela da falha); papéis internos do tenant, por 24 h, com registro de quem abriu (#370)."""
    visto = db.execute(text("SELECT cadastro_ver_print(:id, :n)"), {"id": id, "n": n})
    return _entregar_print(db, visto.scalar_one(), caminho_print(id, n))


def _entregar_print(db: Session, visto: bool, caminho: Caminho) -> Response:
    if not visto:
        raise HTTPException(404, "Print indisponível")
    try:
        png = caminho.read_bytes()
    except FileNotFoundError:
        raise HTTPException(404, "Print indisponível") from None
    db.commit()  # o registro de quem abriu vale antes de a imagem sair
    return Response(png, media_type="image/png", headers={"Cache-Control": "no-store"})


class LeituraPortal(BaseModel):
    """Última leitura automática de uma seguradora (spec 043): só contagens, nunca nomes."""

    seguradora: str
    situacao: Literal["rodando", "concluida", "falha", "precisa_login", "freio"]
    motivo: str | None
    iniciada_em: datetime
    concluida_em: datetime | None
    total_portal: int | None
    novos: int
    revisao: int
    saidas: int


@router.get("/leituras-portal")
def leituras_portal(db: DbDep, _usuario: Leitor) -> list[LeituraPortal]:
    linhas = db.execute(
        text("""
        SELECT DISTINCT ON (seguradora) seguradora, situacao, motivo, iniciada_em, concluida_em,
               total_portal, novos, revisao, saidas
        FROM leituras_portal ORDER BY seguradora, iniciada_em DESC, id DESC
    """)
    ).mappings()
    return [LeituraPortal.model_validate(dict(linha)) for linha in linhas]


@router.get("/rotinas")
def saude_das_rotinas(db: DbDep, usuario: Leitor) -> list[Rotina]:
    return rotinas(db, usuario.papel)


@router.get("/motivos")
def motivos(_usuario: Interno) -> dict[str, MotivoInfo]:
    return {
        codigo: MotivoInfo(titulo=titulo, explicacao=explicacao, acao=acao)
        for codigo, (titulo, explicacao, acao) in MOTIVOS.items()
    }


def _robo(robo: str) -> Robo:
    if robo not in batimento.LIMITES:
        raise HTTPException(404, "Robô desconhecido")
    return robo


def _montar_rodada(nome: Robo, r: Any) -> Rodada:
    info = motivo_info(nome, r.motivo)
    if r.motivo and info is None:
        info = (r.motivo, "Sem explicação cadastrada.", "Sem explicação cadastrada.")
    return Rodada(
        id=r.id,
        robo=nome,
        iniciada_em=r.iniciada_em,
        terminada_em=r.terminada_em,
        duracao_s=(r.terminada_em - r.iniciada_em).total_seconds(),
        resultado=r.resultado,
        resumo=r.resumo,
        motivo=r.motivo,
        motivo_info=MotivoInfo(titulo=info[0], explicacao=info[1], acao=info[2]) if info else None,
        detalhe=r.detalhe,
        campos=ler_campos(r.detalhe),
        o_que_aconteceu=r.detalhe.get("o_que_aconteceu") or (info[1] if info else r.resumo),
        prints=r.prints,
    )


def _todas_rodadas(db: Session, tenant_id: UUID) -> dict[Robo, list[Rodada]]:
    resultado: dict[Robo, list[Rodada]] = {robo: [] for robo in LIMITES}
    rows = db.execute(
        text("""
        SELECT robo, id, iniciada_em, terminada_em, resultado, resumo, motivo, detalhe,
               cardinality(prints) AS prints
        FROM (
            SELECT robo, id, iniciada_em, terminada_em, resultado, resumo, motivo, detalhe, prints,
                   row_number() OVER (PARTITION BY robo ORDER BY terminada_em DESC, id DESC) AS rn
            FROM robo_rodadas
            WHERE (tenant_id IS NULL OR tenant_id = :t)
              AND terminada_em > now() - interval '30 days'
        ) r
        WHERE rn <= 3
        ORDER BY robo, terminada_em DESC, id DESC
    """),
        {"t": tenant_id},
    )
    for r in rows:
        if r.robo in resultado:
            resultado[r.robo].append(_montar_rodada(r.robo, r))
    return resultado


@router.get("/visao")
def visao(db: DbDep, usuario: Interno) -> VisaoRobos:
    """P3 (#390): cartões, filas e rodadas numa chamada com as mesmas permissões por papel."""
    rodadas_por_robo = _todas_rodadas(db, usuario.tenant_id)
    if usuario.papel not in ("gestor", "administrativo"):
        return VisaoRobos(rodadas=rodadas_por_robo)
    return VisaoRobos(
        cartoes=saude(db, usuario),
        filas=todas_filas(db, LIMITES),
        rodadas=rodadas_por_robo,
        fontes=fontes(db),
    )


@router.get("/{robo}/rodadas", responses={404: {}})
def rodadas(robo: str, db: DbDep, usuario: Interno) -> list[Rodada]:
    """Spec 031: as 3 últimas rodadas, a mais nova primeiro."""
    nome = _robo(robo)
    rows = db.execute(
        text("""
        SELECT id, iniciada_em, terminada_em, resultado, resumo, motivo, detalhe,
               cardinality(prints) AS prints
        FROM robo_rodadas
        WHERE robo = :robo AND (tenant_id IS NULL OR tenant_id = :t)
          AND terminada_em > now() - interval '30 days'
        ORDER BY terminada_em DESC, id DESC LIMIT 3
    """),
        {"robo": nome, "t": usuario.tenant_id},
    )
    return [_montar_rodada(nome, r) for r in rows]


@router.get(
    "/{robo}/rodadas/{id}/prints/{n}",
    response_class=Response,
    responses={200: {"content": {"image/png": {}}}, 404: {}},
)
def print_da_rodada(
    robo: str, id: UUID, n: Annotated[int, Path(ge=1, le=21)], db: DbDep, _usuario: Interno
) -> Response:
    """Spec 031: o n-ésimo print da rodada; papéis internos do tenant, com registro (#370)."""
    nome = _robo(robo)
    visto = db.execute(
        text("SELECT robo_ver_print_rodada(:robo, :id, :n)"), {"robo": nome, "id": id, "n": n}
    )
    return _entregar_print(db, visto.scalar_one(), pasta_rodada(nome, id) / f"{n}.png")
