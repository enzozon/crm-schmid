"""Consultas de cadastro com o contexto de RLS da sessão HTTP."""

import re
from collections import defaultdict
from datetime import UTC, datetime, time
from typing import Any
from uuid import UUID

from sqlalchemy import RowMapping, text
from sqlalchemy.orm import Session

from app.cadastros import schemas as s
from app.cadastros.dashboard import SEM_PRODUCAO, hoje

COLUNAS_PAR = """
    id, pedido_id, seguradora, cnpj, status, responsavel_id, protocolo_seguradora,
    corretor_avisado_em, corretor_avisado_obs, criado_em, atualizado_em, sondagem_em,
    sondagem_resultado
"""
COLUNAS_HISTORICO = "id, par_id, de, para, usuario_id, origem, observacao, criado_em"


def par(db: Session, id: UUID) -> RowMapping | None:
    return (
        db.execute(text(f"SELECT {COLUNAS_PAR} FROM pedido_seguradoras WHERE id = :id"), {"id": id})
        .mappings()
        .one_or_none()
    )


def ultimo_historico(db: Session, id: UUID) -> s.Historico:
    linha = (
        db.execute(
            text(f"""
            SELECT {COLUNAS_HISTORICO} FROM pedido_historico
            WHERE par_id = :id ORDER BY id DESC LIMIT 1
        """),
            {"id": id},
        )
        .mappings()
        .one()
    )
    return s.Historico.model_validate(linha)


INICIO_STATUS = """coalesce((
    SELECT max(h.criado_em)
    FROM pedido_historico h
    WHERE (h.tenant_id, h.par_id) = (s.tenant_id, s.id)
      AND h.de IS DISTINCT FROM h.para
      AND (p.origem <> 'importado' OR h.origem <> 'importacao')
), CASE WHEN p.origem = 'importado' THEN p.criado_em ELSE s.criado_em END)"""


def filtros_pares(filtros: s.FiltrosPares) -> tuple[str, dict[str, Any]]:
    condicoes = []
    params: dict[str, Any] = {"offset": (filtros.pagina - 1) * 50}
    if filtros.status is not None:
        condicoes.append("s.status = CAST(:status AS status_pedido_seguradora)")
        params["status"] = filtros.status
    if filtros.seguradora is not None:
        condicoes.append("s.seguradora = :seguradora")
        params["seguradora"] = filtros.seguradora
    if filtros.desde is not None:
        condicoes.append("s.atualizado_em >= :desde")
        params["desde"] = datetime.combine(filtros.desde, time.min, UTC)
    if filtros.ate is not None:
        condicoes.append("s.atualizado_em <= :ate")
        params["ate"] = datetime.combine(filtros.ate, time.max, UTC)
    if filtros.q and (busca := filtros.q.strip()):
        alternativas = [
            "strpos(lower(p.razao_social), lower(:busca)) > 0",
            "strpos(lower(p.protocolo), lower(:busca)) > 0",
        ]
        params["busca"] = busca
        if (digitos := re.sub(r"[^0-9]", "", busca)) and re.fullmatch(r"[0-9./\s-]+", busca):
            alternativas.append("strpos(s.cnpj, :digitos) > 0")
            params["digitos"] = digitos
        condicoes.append("(" + " OR ".join(alternativas) + ")")
    if filtros.dias_parado is not None:
        condicoes.append("s.status NOT IN ('concluido', 'recusado', 'cancelado')")
        condicoes.append(f"{INICIO_STATUS} <= now() - make_interval(days => :dias_parado)")
        params["dias_parado"] = filtros.dias_parado
    return " AND ".join(condicoes) if condicoes else "true", params


def listar(db: Session, filtros: s.FiltrosPares) -> s.ListaPares:
    onde, params = filtros_pares(filtros)
    linhas = (
        db.execute(
            text(f"""
            WITH filtrados AS (
                SELECT s.id AS par_id, s.pedido_id, p.protocolo, s.cnpj, p.razao_social,
                       s.seguradora, s.status, s.atualizado_em, s.corretor_avisado_em,
                       p.duplicado_de IS NOT NULL AS duplicado
                FROM pedido_seguradoras s
                JOIN pedidos_cadastro p ON (p.tenant_id, p.id) = (s.tenant_id, s.pedido_id)
                WHERE {onde}
            )
            SELECT pagina.*, contagem.total
            FROM (SELECT count(*) AS total FROM filtrados) contagem
            LEFT JOIN (
                SELECT * FROM filtrados ORDER BY atualizado_em DESC, par_id LIMIT 50 OFFSET :offset
            ) pagina ON true
            ORDER BY pagina.atualizado_em DESC, pagina.par_id
        """),
            params,
        )
        .mappings()
        .all()
    )
    return s.ListaPares(
        itens=[s.ItemPar.model_validate(linha) for linha in linhas if linha["par_id"] is not None],
        total=linhas[0]["total"],
    )


def acompanhamento(db: Session, filtros: s.FiltrosAcompanhamento) -> s.Acompanhamento:
    onde, params = filtros_pares(filtros)
    if filtros.grupo is not None:
        onde += " AND s.status = ANY(CAST(:grupo AS status_pedido_seguradora[]))"
        params["grupo"] = list(s.STATUS_DO_GRUPO[filtros.grupo])
    if filtros.ja_cadastrado:
        onde += (
            " AND EXISTS (SELECT 1 FROM cadastro_pares_ja_cadastrado() jc WHERE jc.par_id = s.id)"
        )
    params.update(
        comercial=filtros.comercial, hoje=hoje(), origem=None, seguradora=filtros.seguradora
    )
    # A RLS isola tenants. Para o comercial, a matriz restringe também a carteira.
    resultado = (
        db.execute(
            text(f"""
        WITH visiveis AS (
            SELECT p.id, p.tenant_id, p.cnpj, p.razao_social, p.protocolo, p.corretor_id,
                   p.origem, p.criado_em,
                   u.id AS comercial_id, u.nome AS comercial
            FROM pedidos_cadastro p
            LEFT JOIN corretores c ON (c.tenant_id, c.id) = (p.tenant_id, p.corretor_id)
            LEFT JOIN usuarios u ON (u.tenant_id, u.id) =
                (p.tenant_id, coalesce(p.responsavel_id, c.responsavel_id))
            WHERE app_current_papel() <> 'comercial' OR u.id = app_current_usuario()
        ), filtrados AS (
            SELECT p.id, p.tenant_id, max(s.atualizado_em) AS atualizado_em
            FROM visiveis p
            JOIN pedido_seguradoras s ON (p.tenant_id, p.id) = (s.tenant_id, s.pedido_id)
            WHERE ({onde}) AND (CAST(:comercial AS uuid) IS NULL OR p.comercial_id = :comercial)
            GROUP BY p.id, p.tenant_id
        ), pagina AS (
            SELECT * FROM filtrados ORDER BY atualizado_em DESC, id LIMIT 50 OFFSET :offset
        ), sem_producao AS (
            {SEM_PRODUCAO}
        ), totais AS (
            SELECT s.seguradora, s.status, count(*) AS total
            FROM filtrados f
            JOIN pedido_seguradoras s ON (f.tenant_id, f.id) = (s.tenant_id, s.pedido_id)
            GROUP BY s.seguradora, s.status
        ), comerciais AS (
            SELECT DISTINCT comercial_id AS id, comercial AS nome
            FROM visiveis WHERE comercial_id IS NOT NULL
        )
        SELECT
            (SELECT count(*) FROM filtrados) AS total,
            (SELECT array_agg(codigo ORDER BY ordem) FROM seguradoras
             WHERE ordem IS NOT NULL) AS seguradoras,
            (SELECT coalesce(jsonb_agg(t ORDER BY seguradora, status), '[]') FROM totais t)
                AS totais_por_seguradora,
            (SELECT coalesce(jsonb_agg(c ORDER BY nome, id), '[]') FROM comerciais c) AS comerciais,
            (SELECT coalesce(jsonb_agg(jc ORDER BY detectado_em DESC, par_id), '[]')
               FROM cadastro_pares_ja_cadastrado() jc) AS ja_cadastrados,
            (SELECT coalesce(jsonb_agg(jsonb_build_object(
                'pedido_id', p.id, 'razao_social', p.razao_social, 'cnpj', p.cnpj,
                'comercial', p.comercial, 'pares', celulas.pares,
                'sem_producao', sp.id IS NOT NULL
            ) ORDER BY pg.atualizado_em DESC, pg.id), '[]')
             FROM pagina pg
             JOIN visiveis p ON (p.tenant_id, p.id) = (pg.tenant_id, pg.id)
             LEFT JOIN sem_producao sp ON (sp.tenant_id, sp.id) = (p.tenant_id, p.corretor_id)
             CROSS JOIN LATERAL (
                SELECT jsonb_object_agg(s.seguradora, jsonb_build_object(
                    'par_id', s.id, 'status', s.status, 'robo', cadastro_ponto_robo(s.id),
                    'dias_no_status', greatest(0, floor(
                        extract(epoch FROM (now() - {INICIO_STATUS})) / 86400
                    )::int)
                )) AS pares
                FROM pedido_seguradoras s WHERE (s.tenant_id, s.pedido_id) = (pg.tenant_id, pg.id)
             ) celulas) AS itens
        """),
            params,
        )
        .mappings()
        .one()
    )
    return s.Acompanhamento.model_validate(resultado)


# #550: identifica a marca ativa; a tela devolve no descarte para provar qual marca viu
MARCA_JA_CADASTRADO = (
    "concat_ws(':', execucao_id, extract(epoch FROM execucao_em), extract(epoch FROM sondagem_em))"
)
STATUS_FINAIS = ("concluido", "recusado", "cancelado")


def marcar_ja_cadastrado(db: Session, pedido: UUID, pares: list[s.ParDetalhado]) -> None:
    marcas = {
        m.par_id: m
        for m in db.execute(
            text(
                f"SELECT par_id, {MARCA_JA_CADASTRADO} AS marca, execucao_id IS NOT NULL AS robo,"
                " sondagem_em IS NOT NULL AS sondagem"
                " FROM cadastro_pares_ja_cadastrado() WHERE pedido_id = :id"
            ),
            {"id": pedido},
        )
    }
    for par in pares:
        if par.status in STATUS_FINAIS:
            continue  # a função não lista par final: não dá para saber se houve descarte
        marca = marcas.get(par.id)
        par.marca_ja_cadastrado = marca.marca if marca else None
        par.robo_sem_marca = not (marca and marca.robo)
        par.sondagem_descartada = par.sondagem_resultado == "ja_cadastrado" and not (
            marca and marca.sondagem
        )


def detalhe(db: Session, id: UUID, *, pode_ver_aceite: bool) -> s.Pedido | None:
    pedido = (
        db.execute(
            text("""
            SELECT id, protocolo, cnpj, razao_social, susep, cep, logradouro, numero,
                   complemento, bairro, cidade, uf, contato_nome, email, telefone, whatsapp,
                   multicalculo, foco, producao_ano, simples, aliquota_iss, inscricao_municipal,
                   origem, duplicado_de, autopreenchimento_falhou, requisitos_versao, corretor_id,
                   responsavel_id, token_expira_em, token_revogado_em, criado_em,
                   data_fundacao, capital_social, nome_fantasia, retem_inss,
                   retem_inss_seguradora, retem_inss_cnpj, outra_corretora, outras_corretoras_cnpj,
                   relacao_youse, relacao_youse_tipo, relacao_youse_nome, relacao_youse_area,
                   producao_zurich, linha_negocio_zurich, pep, regime_tributario,
                   ranking_seguradoras,
                   patrimonio_liquido
            FROM pedidos_cadastro WHERE id = :id
        """),
            {"id": id},
        )
        .mappings()
        .one_or_none()
    )
    if pedido is None:
        return None
    historicos: dict[UUID, list[s.Historico]] = defaultdict(list)
    for linha in db.execute(
        text(f"""
            SELECT {COLUNAS_HISTORICO} FROM pedido_historico
            WHERE par_id IN (SELECT id FROM pedido_seguradoras WHERE pedido_id = :id)
            ORDER BY id
        """),
        {"id": id},
    ).mappings():
        historico = s.Historico.model_validate(linha)
        historicos[historico.par_id].append(historico)
    pares = [
        s.ParDetalhado.model_validate({**linha, "historico": historicos[linha["id"]]})
        for linha in db.execute(
            text(f"""
                SELECT {COLUNAS_PAR}, motivo_recusa, motivo_recusa_texto, enviado_por_fora_em,
                       cadastro_trava_equipe(tenant_id, pedido_id, seguradora,
                                             enviado_por_fora_em) AS trava
                FROM pedido_seguradoras
                WHERE pedido_id = :id ORDER BY seguradora
            """),
            {"id": id},
        ).mappings()
    ]
    aceite, documentos, socios = None, None, None
    if pode_ver_aceite:
        marcar_ja_cadastrado(db, id, pares)
        # spec 026: só o resumo (a política de coluna não deixa ler CPF, RG, nascimento...)
        socios = (
            db.execute(
                text("""
                SELECT id, ordem, tipo, responsavel, nome, quota, susep
                FROM pedido_socios WHERE pedido_id = :id ORDER BY ordem
            """),
                {"id": id},
            )
            .mappings()
            .all()
        )
        aceite = (
            db.execute(
                text("""
                SELECT id, termo_versao, itens, encode(texto_sha256, 'hex') AS texto_sha256,
                       seguradoras_ciencia, aceito_em
                FROM pedido_aceites WHERE pedido_id = :id AND termo_versao <> 'forms-legado'
                ORDER BY aceito_em DESC, id DESC LIMIT 1
            """),
                {"id": id},
            )
            .mappings()
            .one_or_none()
        )
        documentos = (
            db.execute(
                text("""
                SELECT id, tipo, mime, tamanho, encode(sha256, 'hex') AS sha256, situacao,
                       excluir_em, criado_em, socio_id
                FROM pedido_documentos WHERE pedido_id = :id ORDER BY criado_em, id
            """),
                {"id": id},
            )
            .mappings()
            .all()
        )
    return s.Pedido.model_validate(
        {**pedido, "pares": pares, "aceite": aceite, "documentos": documentos, "socios": socios}
    )


def config(db: Session, *, gestor: bool) -> list[s.Config | s.ConfigGestor]:
    colunas = "seguradora, requisitos, versao, disparo_automatico, envio_real_ativo"
    if gestor:
        colunas += ", valores_fixos"
    modelo = s.ConfigGestor if gestor else s.Config
    return [
        modelo.model_validate(linha)
        for linha in db.execute(
            text(f"SELECT {colunas} FROM seguradora_config ORDER BY seguradora")
        ).mappings()
    ]


def resumo(db: Session) -> list[s.TotalStatus]:
    return [
        s.TotalStatus.model_validate(linha)
        for linha in db.execute(
            text("""
                SELECT seguradora, status, count(*) AS total
                FROM pedido_seguradoras GROUP BY seguradora, status ORDER BY seguradora, status
            """)
        ).mappings()
    ]


ENVIOS_POR_PAGINA = 50
CONTADORES_ENVIOS = """
SELECT count(*) FILTER (WHERE situacao = 'pendente') AS na_fila,
       count(*) FILTER (WHERE situacao = 'rodando') AS enviando,
       count(*) FILTER (WHERE situacao = 'enviado' AND protocolo_seguradora IS NOT NULL)
           AS concluidos,
       count(*) FILTER (WHERE situacao = 'envio_indeterminado' AND reconciliada_em IS NULL)
           AS indeterminados,
       count(*) FILTER (WHERE (situacao IN ('ja_cadastrado', 'revisao_manual', 'abortada')
                          OR situacao = 'faltam_documentos' AND reconciliada_em IS NULL)
           -- #550: marca "já cadastrado" sem efeito (descartada ou superada) sai da revisão
           AND NOT ((situacao = 'ja_cadastrado' OR motivo IS NOT DISTINCT FROM 'ja_cadastrado')
                    AND par_id IN (SELECT id FROM pedido_seguradoras
                                    WHERE status NOT IN ('concluido', 'recusado', 'cancelado'))
                    AND id NOT IN (SELECT execucao_id FROM cadastro_pares_ja_cadastrado()
                                    WHERE execucao_id IS NOT NULL)))
           AS em_revisao
  FROM cadastro_envios_robo()
"""


def envios_robo(
    db: Session, filtros: s.FiltrosEnvios, cursor: tuple[datetime, UUID] | None
) -> s.EnviosRobo:
    """#109: execuções 'finalizar', mais recentes primeiro; contadores ignoram situação e cursor."""
    periodo: list[str] = []
    params: dict[str, Any] = {}
    if filtros.de is not None:
        periodo.append("dia >= :de")
        params["de"] = filtros.de
    if filtros.ate is not None:
        periodo.append("dia <= :ate")
        params["ate"] = filtros.ate
    condicoes = list(periodo)
    if filtros.situacao is not None:
        condicoes.append("situacao = :situacao")
        params["situacao"] = filtros.situacao
    if cursor is not None:
        condicoes.append("(criado_em, id) < (:em, :id)")
        params.update(em=cursor[0], id=cursor[1])

    def onde(c: list[str]) -> str:
        return " WHERE " + " AND ".join(c) if c else ""

    linhas = (
        db.execute(
            text(
                "SELECT * FROM cadastro_envios_robo()"
                + onde(condicoes)
                + f" ORDER BY criado_em DESC, id DESC LIMIT {ENVIOS_POR_PAGINA + 1}"
            ),
            params,
        )
        .mappings()
        .all()
    )
    itens = [s.EnvioRobo.model_validate(linha) for linha in linhas[:ENVIOS_POR_PAGINA]]
    proximo = None
    if len(linhas) > ENVIOS_POR_PAGINA:
        proximo = f"{itens[-1].criado_em.isoformat()}|{itens[-1].id}"
    contadores = db.execute(text(CONTADORES_ENVIOS + onde(periodo)), params).mappings().one()
    return s.EnviosRobo(
        itens=itens, proximo=proximo, contadores=s.ContadoresEnvios.model_validate(contadores)
    )
