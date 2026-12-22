import json
from datetime import date
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import Form, HTTPException, Response, UploadFile
from pydantic import BaseModel, Field, TypeAdapter, ValidationError
from sqlalchemy import text

from app.auth.deps import erros_de_negocio
from app.metas.arquivos import MIB, MODELO, ler_arquivo
from app.metas.contexto import Contexto, Ctx, escrita, router
from app.metas.motor import centavos, chave, janela_venda
from app.metas.rotas import normalizar_alias


class Contagens(BaseModel):
    novos: int = 0
    alterados: int = 0
    iguais: int = 0


class Previa(Contagens):
    id: UUID


class Corte(BaseModel):
    data: date
    seguradora: str
    produtos: Annotated[dict[str, str], Field(min_length=1, max_length=100)]
    total_mapa: str | None = None
    origem: Literal["manual", "mapa"] = "manual"


def _catalogo(ctx: Contexto) -> dict[str, str]:
    nomes = {}
    for codigo, nome in ctx.sql("SELECT codigo,nome FROM seguradoras"):
        nomes[normalizar_alias(codigo)] = nomes[normalizar_alias(nome)] = codigo
    for alias, codigo in ctx.sql(
        "SELECT alias,seguradora_codigo FROM metas_seguradora_aliases "
        "ORDER BY tenant_id NULLS FIRST"
    ):
        nomes[alias] = codigo
    return nomes


def _seguradora(catalogo: dict[str, str], nome: str) -> str:
    try:
        return catalogo[normalizar_alias(nome)]
    except KeyError:
        raise HTTPException(422, "Seguradora desconhecida") from None


def _janela(ctx: Contexto, dia: date) -> None:
    if not janela_venda(ctx.hoje) <= dia <= ctx.hoje:
        raise HTTPException(409, "Data fora da janela de vendas")


def _sem_coleta_justos(ctx: Contexto, seg: str, mes: date) -> None:
    """Spec 045: lançamento manual e coleta publicada não convivem no mês, no tenant inteiro.
    O gatilho da 0082 repete a regra; aqui ela já aparece na prévia."""
    if (
        seg == "justos"
        and ctx.sql("SELECT 1 FROM justos_renda_competencias WHERE competencia=:m", m=mes).first()
    ):
        raise HTTPException(409, "Competência Justos com coleta publicada")


def _travar(ctx: Contexto, grupo: str, chaves: set[tuple[str, str]]) -> None:
    """Primeiro estabiliza os IDs de venda, depois trava as competências antigas e novas.
    O namespace das vendas é por seguradora no tenant, mesmo entre titulares diferentes.
    """
    prefixo = [grupo, str(ctx.tenant)]
    if grupo == "competencia":
        prefixo.append(str(ctx.usuario))
    ordenadas = [json.dumps([*prefixo, a, b]) for a, b in sorted(chaves)]
    ctx.sql(
        """SELECT pg_advisory_xact_lock(hashtextextended(chave,0))
        FROM unnest(CAST(:chaves AS text[])) WITH ORDINALITY AS lote(chave,posicao)
        ORDER BY posicao""",
        chaves=ordenadas,
    ).all()


def _normalizar(ctx: Contexto, linhas: list[dict[str, str]]) -> list[dict[str, Any]]:
    catalogo = _catalogo(ctx)
    vistas = set()
    variantes: dict[tuple[str, str], str] = {}
    saida = []
    for n, r in enumerate(linhas, 1):
        seg = _seguradora(catalogo, r["seguradora"])
        ident = r["id_venda"]
        if not 1 <= len(ident) <= 120 or (seg, ident) in vistas:
            raise HTTPException(422, f"Linha {n}: id_venda inválido ou repetido")
        vistas.add((seg, ident))
        if r["comercial"] != ctx.codigo:
            raise HTTPException(422, f"Linha {n}: comercial inválido")
        valor = centavos(r["valor"])
        if valor <= 0:
            raise HTTPException(422, f"Linha {n}: valor deve ser positivo")
        try:
            dia = date.fromisoformat(r["data"])
        except ValueError:
            raise HTTPException(422, f"Linha {n}: data inválida") from None
        if str(dia) != r["data"]:
            raise HTTPException(422, f"Linha {n}: use AAAA-MM-DD")
        _janela(ctx, dia)
        linha: dict[str, Any] = dict(seg=seg, ident=ident, data=dia.isoformat(), valor=valor)
        if "produto" in r:
            nome = r["produto"]
            key = chave(nome)
            if variantes.setdefault((seg, key), nome) != nome:
                raise HTTPException(422, f"Linha {n}: grafias de produto em conflito")
            linha["produto"] = nome or None
        saida.append(linha)
    return saida


def _vendas(ctx: Contexto, lote: list[dict[str, Any]], gravar: bool) -> Contagens:
    ids = {(r["seg"], r["ident"]) for r in lote}
    if len(ids) != len(lote):
        raise HTTPException(422, "ID repetido no lote")
    if gravar:
        _travar(ctx, "venda", ids)
    antigas = {
        (r.seguradora_codigo, r.id_venda): r
        for r in ctx.sql(
            """
        SELECT usuario_id,seguradora_codigo,id_venda,data,produto,valor FROM metas_vendas
        WHERE id_venda=ANY(:ids)""",
            ids=list({b for _, b in ids}),
        )
        if (r.seguradora_codigo, r.id_venda) in ids
    }
    grupos = set()
    resultado = Contagens()
    alteradas = []
    for r in lote:
        antiga = antigas.get((r["seg"], r["ident"]))
        dia = date.fromisoformat(r["data"])
        _janela(ctx, dia)
        grupos.add((r["seg"], str(dia.replace(day=1))))
        if antiga is not None:
            if antiga.usuario_id != ctx.usuario:
                raise HTTPException(409, "Conflito de registro")
            _janela(ctx, antiga.data)
            grupos.add((r["seg"], str(antiga.data.replace(day=1))))
        produto = r.get("produto", antiga.produto if antiga else None)
        if antiga is None:
            resultado.novos += 1
        elif (antiga.data, antiga.valor, antiga.produto) == (dia, r["valor"], produto):
            resultado.iguais += 1
            continue
        else:
            resultado.alterados += 1
        alteradas.append(
            r
            | {"produto": produto, "produto_key": chave(produto) if produto else None, "data": dia}
        )
    if gravar:
        _travar(ctx, "competencia", grupos)
    for seg, mes in grupos:
        _sem_coleta_justos(ctx, seg, date.fromisoformat(mes))
        if ctx.sql(
            """SELECT 1 FROM metas_acumulados WHERE usuario_id=app_current_usuario()
        AND seguradora_codigo=:s AND date_trunc('month',data)=CAST(:m AS date) LIMIT 1""",
            s=seg,
            m=mes,
        ).first():
            raise HTTPException(409, "Competência com acumulado")
    if gravar and alteradas:
        ctx.db.execute(
            text("""INSERT INTO metas_vendas
            (seguradora_codigo,id_venda,data,valor,produto,produto_key)
        VALUES (:seg,:ident,:data,:valor,:produto,:produto_key)
            ON CONFLICT (tenant_id,seguradora_codigo,id_venda)
        DO UPDATE SET data=excluded.data, valor=excluded.valor, produto=excluded.produto,
                      produto_key=excluded.produto_key"""),
            alteradas,
        )
    return resultado


def _previa(ctx: Contexto, tipo: str, payload: Any, contagens: Contagens) -> Previa:
    ctx.sql("DELETE FROM metas_importacoes_previas WHERE expira_em<=now()")
    ident = ctx.sql(
        """INSERT INTO metas_importacoes_previas(tipo,payload)
        VALUES (:t,CAST(:p AS jsonb)) RETURNING id""",
        t=tipo,
        p=json.dumps(payload),
    ).scalar_one()
    return Previa(id=ident, **contagens.model_dump())


@router.get("/importacoes/modelo", response_class=Response)
def modelo(ctx: Ctx) -> Response:
    ctx.comercial()
    return Response(
        MODELO,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="vendas.csv"'},
    )


@router.post("/importacoes", max_body_size=6 * MIB, responses={413: {}})
def importar(
    ctx: Ctx,
    arquivo: UploadFile,
    aba: Annotated[str | None, Form()] = None,
    cabecalho: Annotated[int, Form(ge=1, le=5000)] = 1,
    colunas: Annotated[str, Form()] = "{}",
) -> Previa:
    ctx.comercial()
    try:
        mapa = TypeAdapter(dict[str, str]).validate_json(colunas)
    except ValidationError:
        raise HTTPException(422, "Mapa de colunas inválido") from None
    nome = arquivo.filename or ""
    limite = 5 * MIB if nome.lower().endswith(".xlsx") else MIB
    linhas = ler_arquivo(nome, arquivo.file.read(limite + 1), aba, cabecalho, mapa)
    dados = _normalizar(ctx, linhas)
    return _previa(ctx, "vendas", dados, _vendas(ctx, dados, False))


def _corte(ctx: Contexto, r: dict[str, Any], gravar: bool) -> Contagens:
    dia = date.fromisoformat(r["data"])
    _janela(ctx, dia)
    seg = r["seg"]
    if gravar:
        _travar(ctx, "competencia", {(seg, str(dia.replace(day=1)))})
    if not ctx.sql(
        """SELECT 1 FROM metas_vigencias WHERE tipo='acumulado'
        AND usuario_id=app_current_usuario() AND seguradora_codigo=:s
        AND active_from<=:d AND (active_until IS NULL OR active_until>=:d)""",
        s=seg,
        d=dia,
    ).first():
        raise HTTPException(403, "Acumulado não habilitado")
    if ctx.sql(
        """SELECT 1 FROM metas_coleta_vinculos WHERE usuario_id=app_current_usuario()
        AND seguradora_codigo=:s AND automatico""",
        s=seg,
    ).first():
        raise HTTPException(409, "Acumulado automático pela coleta")
    if ctx.sql(
        """SELECT 1 FROM metas_vendas WHERE usuario_id=app_current_usuario()
        AND seguradora_codigo=:s AND date_trunc('month',data)=:m LIMIT 1""",
        s=seg,
        m=dia.replace(day=1),
    ).first():
        raise HTTPException(409, "Competência com vendas individuais")
    _sem_coleta_justos(ctx, seg, dia.replace(day=1))
    anterior = ctx.sql(
        """SELECT produtos FROM metas_acumulados WHERE usuario_id=app_current_usuario()
        AND seguradora_codigo=:s AND data=:d""",
        s=seg,
        d=dia,
    ).scalar_one_or_none()
    if gravar:
        ctx.sql(
            """INSERT INTO metas_acumulados(seguradora_codigo,data,produtos)
            VALUES (:s,:d,CAST(:p AS jsonb))
            ON CONFLICT (tenant_id,usuario_id,seguradora_codigo,data)
            DO UPDATE SET produtos=excluded.produtos,origem='manual',importacao_producao_id=NULL,
            confirmado_em_origem=NULL""",
            s=seg,
            d=dia,
            p=json.dumps(r["produtos"]),
        )
    return Contagens(
        novos=int(anterior is None),
        iguais=int(anterior == r["produtos"]),
        alterados=int(anterior is not None and anterior != r["produtos"]),
    )


@router.post("/acumulados")
def acumulado(ctx: Ctx, corte: Corte) -> Previa:
    ctx.comercial()
    if any("\0" in k or len(k) > 120 for k in corte.produtos):
        raise HTTPException(422, "Nome de produto inválido")
    produtos = {chave(k): centavos(v) for k, v in corte.produtos.items()}
    if "" in produtos or len(produtos) != len(corte.produtos):
        raise HTTPException(422, "Produtos vazios ou repetidos")
    if corte.origem == "mapa" and corte.total_mapa is None:
        raise HTTPException(422, "Informe o Total do Mapa")
    if corte.total_mapa is not None and centavos(corte.total_mapa) != sum(produtos.values()):
        raise HTTPException(422, "Total diverge dos produtos")
    r = dict(
        seg=_seguradora(_catalogo(ctx), corte.seguradora), data=str(corte.data), produtos=produtos
    )
    return _previa(ctx, "acumulado", r, _corte(ctx, r, False))


@router.post("/importacoes/{id}/confirmar")
def confirmar(id: UUID, ctx: Ctx) -> Contagens:
    ctx.comercial()
    with escrita(), erros_de_negocio():
        previa = ctx.sql(
            """DELETE FROM metas_importacoes_previas WHERE id=:id AND expira_em>now()
            RETURNING tipo,payload""",
            id=id,
        ).first()
        if previa is None:
            raise HTTPException(404, "Prévia não encontrada")
        if previa.tipo == "acumulado":
            return _corte(ctx, previa.payload, True)
        return _vendas(ctx, previa.payload, True)
