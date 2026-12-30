"""uv run python -m app.cli criar-gestor --email ... --nome ...  (senha pedida via getpass).
uv run python -m app.cli anonimizar-corretores  (retenção LGPD da carteira, spec 006).
uv run python -m app.cli anonimizar-producao  (segurado do prêmio aceito, 5 anos; spec 007).
uv run python -m app.cli importar-producao <arquivo> --tenant <id>
uv run python -m app.cli importar-youse <pacote.zip> --tenant <id>  (spec 055)
uv run python -m app.cli youse-arquivo-gravar <totais.json> --tenant <id> [--dry-run]  (spec 055)
uv run python -m app.cli suhai-gravar <pacote.json> --tenant <id> [--dry-run]
    (spec 061; grava o pacote do leitor da Suhai; o ensaio confere e mostra só contagens)
uv run python -m app.cli ezze-gravar <pacote.json|--rodada> --tenant <id> [--dry-run] [--historico]
    (spec 060; grava o pacote do leitor da Ezze; o ensaio confere e mostra só contagens)
uv run python -m app.cli ezze-cotador-gravar <propostas.json> --tenant <id> [--fora NUM=motivo]...
    [--corretora-do-cotador NUM=motivo]... [--dry-run]
    (spec 060; Cotador Auto da Ezze; mostra o total por origem)
uv run python -m app.cli youse-coleta --tenant <id> [--dry-run]  (spec 059)
uv run python -m app.cli bradesco-consulta-gravar <pagina.html> --tenant <id> --de AAAA-MM-DD
    --ate AAAA-MM-DD [--mais <pagina.html> <de> <ate>]... [--fora <código>]... [--dry-run]
    (spec 067; grava um mês da Consulta Expressa; o ensaio mostra só contagens e totais)
uv run python -m app.cli producao-revincular --tenant <id> [--arquivo <tsv>] [--dry-run]
    (spec 042; só preenche linha sem corretor; tsv: chave_origem, nome, corretor_id, nome do
    cadastro, com ligações aprovadas)
uv run python -m app.cli limpar-previas-producao  (prévias expiradas, todos os tenants; spec 007).
uv run python -m app.cli expurgar-auditoria  (auditorias com mais de 5 anos; spec 012).
uv run python -m app.cli resetar-2fa --email ... (gestor único sem fator; spec 013).
uv run python -m app.cli expurgar-fila-revisao  (retenção da fila de revisão; spec 011b).
uv run python -m app.cli base-corretores importar <xlsx> --tenant <id> [--data-carga AAAA-MM-DD]
uv run python -m app.cli base-corretores enriquecer-receita --tenant <id> [--renovar] [--cache dir]
uv run python -m app.cli base-corretores cruzar-susep --tenant <id> [--renovar] [--cache dir]
uv run python -m app.cli base-corretores cruzar <seguradora> <arquivo> --tenant <id> [--parcial]
uv run python -m app.cli base-corretores relatorio carga|conferencia|base-digital --tenant <id>
uv run python -m app.cli base-corretores relatorio regras --tenant <id>  (Q33)
uv run python -m app.cli base-corretores gerar-revisao --tenant <id> [--saida arquivo.xlsx]
uv run python -m app.cli base-corretores aplicar-revisao <xlsx> --tenant <id> --gestor <email>
uv run python -m app.cli base-corretores adotar-receita --tenant <id>  (Q26, em lote)
uv run python -m app.cli base-corretores aplicar-regras --tenant <id>  (Q14, Q27, Q31)
uv run python -m app.cli base-corretores fechar-ausentes --seguradoras a,b --tenant <id>  (Q38)
uv run python -m app.cli cadastros conciliar-base --tenant <slug|id> [--dry-run]
    (017l e spec 033)
uv run python -m app.cli metas-vincular-usuario --email ... [--codigo c] [--comercial on|off]
    [--editor on|off]  (spec 021a; revoga as sessões do alvo)
uv run python -m app.cli metas-importar-legado <dump> --tenant <id> [--aplicar] [--detalhar]
    [--referencia HH:MM,HH:MM,HH:MM,HH:MM]  (horários presumidos da referência legada;
    padrão 08:00,12:00,13:00,18:00, decisão do Enzo de 11/12)
uv run python -m app.cli metas-conta-historica --tenant <id> --codigo <c> --nome <nome>
    (spec 021d, item 3; conta histórica inativa para ator legado sem pessoa ativa; idempotente)
    (spec 021d; padrão é ensaio, sem gravar; --aplicar grava em uma transação)
uv run python -m app.cli metas-vinculo-bradesco --tenant <id> --email ... [--automatico on|off]
    (spec 021e; vínculo novo começa em conferência: a leitura não conta no acumulado)
uv run python -m app.cli metas-sincronizar-bradesco --tenant <id>  (spec 021e; idempotente)
uv run python -m app.cli producao-completar-segmentos [--tenant <id>] [--dry-run]
    (completa segmentos do grupo no histórico BI e reprocessa leituras pendentes)
uv run python -m app.cli corrigir-susep-uuid --tenant <id> [--aplicar]
    (troca o UUID interno da SUSEP gravado como número; padrão é ensaio; só contagens)
uv run python -m app.cli localizar-corretoras --arquivo <csv do IBGE> [--tenant <id>] [--gravar]
    (spec 049; padrão é ensaio; imprime só contagens)

Atômico e único: auth_criar_primeiro_gestor usa pg_advisory_xact_lock e recusa se já existir
qualquer gestor; cria o inquilino Schmid se faltar. Só o operador roda: conecta como crm_owner
(MIGRATION_DATABASE_URL); crm_app não tem EXECUTE na função.
"""

import argparse
import csv
import getpass
import hashlib
import json
import logging
import math
import os
import re
import secrets
import sys
from collections.abc import Callable
from datetime import UTC, date, datetime, time
from pathlib import Path
from typing import Any, cast
from uuid import UUID

import httpx
from fastapi import HTTPException
from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.auth.seguranca import EMAIL_PADRAO, canonizar_email, email_historico, gerar_hash_senha
from app.base_corretores import leitura_portal, relatorios
from app.base_corretores.adapters import ADAPTERS, FONTES, PARCIAIS
from app.base_corretores.adapters._portal_csv import ler_coletado
from app.base_corretores.cruzamento import cruzar
from app.base_corretores.exportar_prototipo import exportar
from app.base_corretores.importador import importar as importar_planilha
from app.base_corretores.planilha import ErroPlanilha, ler_planilha
from app.base_corretores.receita import adotar_receita, cliente_http, enriquecer
from app.base_corretores.regras import aplicar_regras, fechar_ausentes
from app.base_corretores.resolver_nome import buscar_susep_nome, resolver_registros
from app.base_corretores.revisao import aplicar_revisao_xlsx, gerar_revisao_xlsx
from app.base_corretores.susep import corrigir_susep_uuid, cruzar_susep
from app.cadastros import drive_legados, listas
from app.cadastros.conciliar_base import conciliar_base
from app.cadastros.importador import importar_historico
from app.cadastros.vincular_corretor import vincular_corretor_cli
from app.cadastros.vistoria import vistoria_cli
from app.db import make_app_engine, sqlalchemy_url
from app.ezze.cotador import ezze_cotador_gravar_cli
from app.ezze.gravar import CONHECIDAS, ezze_gravar_cli
from app.logs import configurar_logs
from app.metas import coleta
from app.producao.bradesco_consulta import bradesco_consulta_gravar_cli
from app.producao.coletas import travar_fila
from app.producao.importacoes import MAX_ARQUIVO, gravar_previa, impressao_conteudo, publicar
from app.producao.importadores import ErroImportacao, LoteNormalizado, ler_arquivo
from app.producao.importadores.bi_xlsx import SegmentosPeriodo, completar_segmentos
from app.producao.importadores.modelos import LinhaGrupo, Periodo, Produto
from app.producao.revincular import abrir_sessao, fechar_sessao, revincular
from app.producao.schemas import (
    ConfirmarImportacaoRequest,
    Entrada,
    PreviaImportacao,
    ResumoColeta,
)
from app.producao.youse import MAX_PACOTE, importar_pacote
from app.producao.youse_arquivo import youse_arquivo_gravar_cli
from app.producao.youse_coleta import youse_coleta_cli
from app.robos.batimento import bater, proxima_do_timer
from app.robos.catalogo import CATALOGO
from app.robos.conexao import abrir_engine
from app.robos.diagnostico import Falha, diagnosticar_execucao
from app.robos.saneador import retrato
from app.settings import get_settings
from app.suhai_producao.gravar import suhai_gravar_cli


def criar_gestor(email: str, nome: str) -> int:
    url = get_settings().migration_database_url
    if not url:
        print("Defina MIGRATION_DATABASE_URL (papel crm_owner).", file=sys.stderr)
        return 2
    email = canonizar_email(email)
    if not re.match(EMAIL_PADRAO, email) or not nome.strip():
        print("E-mail ou nome inválido.", file=sys.stderr)
        return 2
    senha = getpass.getpass("Senha (12 a 256 caracteres): ")
    if not 12 <= len(senha) <= 256:
        print("A senha precisa ter entre 12 e 256 caracteres.", file=sys.stderr)
        return 2
    if getpass.getpass("Confirme a senha: ") != senha:
        print("As senhas não conferem.", file=sys.stderr)
        return 2
    engine = create_engine(sqlalchemy_url(url), hide_parameters=True)
    try:
        with Session(engine) as session, session.begin():
            session.execute(
                text("SELECT auth_criar_primeiro_gestor(:e, :n, :h)"),
                {"e": email, "n": nome.strip(), "h": gerar_hash_senha(senha)},
            )
    except DBAPIError as erro:
        if getattr(erro.orig, "sqlstate", None) == "CR409":
            print(
                "Recusado: já existe um gestor (ou o e-mail já está cadastrado).", file=sys.stderr
            )
            return 1
        raise
    finally:
        engine.dispose()
    print("Gestor criado.")
    return 0


def resetar_2fa(email: str) -> int:
    """Recuperação operacional (spec 013, regra 6): só com identidade comprovada e autorização
    fora do CRM. Apaga fator, códigos, desafios e sessões; a senha fica e o próximo login exige
    novo cadastro. Auditado como mfa_reset_operacional."""
    url = get_settings().migration_database_url
    if not url:
        print("Defina MIGRATION_DATABASE_URL (papel crm_owner).", file=sys.stderr)
        return 2
    engine = create_engine(sqlalchemy_url(url), hide_parameters=True)
    try:
        with Session(engine) as session, session.begin():
            session.execute(
                text("SELECT auth_2fa_reset_operacional(:e)"), {"e": canonizar_email(email)}
            )
    except DBAPIError as erro:
        if getattr(erro.orig, "sqlstate", None) in {"CR404", "CR409"}:
            print("Recusado: a recuperação operacional exige gestor único ativo.", file=sys.stderr)
            return 1
        raise
    finally:
        engine.dispose()
    print("2FA zerado; o próximo login exige novo cadastro.")
    return 0


def _horarios_referencia(valor: str) -> tuple[str, str | None, str | None, str]:
    from app.metas.legado import horarios_referencia

    return horarios_referencia(valor)


def metas_importar_legado(
    dump: Path,
    tenant: UUID,
    aplicar: bool,
    detalhar: bool,
    referencia: tuple[str, str | None, str | None, str],
) -> int:
    """Spec 021d: importa o dump do Metas. Ensaio por padrão; --aplicar só grava sem pendências."""
    from app.metas import legado

    url = get_settings().migration_database_url
    if not url:
        print("Defina MIGRATION_DATABASE_URL (papel crm_owner).", file=sys.stderr)
        return 2
    try:
        copia = legado.extrair(dump)
    except legado.ErroLegado as erro:
        print(f"Recusado: {erro}", file=sys.stderr)
        return 1
    engine = create_engine(sqlalchemy_url(url), hide_parameters=True)
    try:
        with engine.connect() as conn:
            transacao = conn.begin()
            try:
                rel = legado.importar(conn, tenant, copia, aplicar, detalhar, referencia)
                print(legado.formatar(rel))
                if aplicar and not rel.bloqueado:
                    transacao.commit()
                    print("Gravado.")
                    return 0
                transacao.rollback()
            except legado.ErroLegado as erro:
                transacao.rollback()
                print(f"Recusado: {erro}", file=sys.stderr)
                return 1
            except BaseException:
                transacao.rollback()
                raise
    finally:
        engine.dispose()
    if aplicar:
        print("Nada gravado: resolva as pendências.", file=sys.stderr)
        return 1
    return 0


def metas_sincronizar_bradesco(tenant: UUID) -> int:
    """Spec 021e: reaplica as coletas bi_xlsx ativas da janela aberta (idempotente)."""
    url = get_settings().migration_database_url
    if not url:
        print("Defina MIGRATION_DATABASE_URL (papel crm_owner).", file=sys.stderr)
        return 2
    engine = create_engine(sqlalchemy_url(url), hide_parameters=True)
    try:
        print(json.dumps(coleta.sincronizar_tenant(engine, tenant), sort_keys=True))
    finally:
        engine.dispose()
    return 0


def _motivo_segmento_pulado(periodo: SegmentosPeriodo) -> str:
    if periodo.motivo_pulado == "soma_divergente":
        return (
            f"soma_divergente (total={periodo.total_grupo},"
            f" soma={periodo.soma_segmentos}, tolerancia={periodo.tolerancia})"
        )
    if periodo.motivo_pulado == "sem_segmentos_corretoras":
        return f"sem_segmentos_corretoras (total={periodo.total_grupo})"
    return periodo.motivo_pulado or "sem_segmentos"


def _linhas_grupo_db(
    conn: Connection, tabela: str, tenant_id: UUID, importacao_id: UUID
) -> list[LinhaGrupo]:
    rows = conn.execute(
        text(
            f"SELECT produto::text AS produto, periodo::text AS periodo, realizado, itens"
            f" FROM {tabela} WHERE tenant_id = :t AND importacao_id = :i"
        ),
        {"t": tenant_id, "i": importacao_id},
    ).mappings()
    return [
        LinhaGrupo(
            produto=cast(Produto, row["produto"]),
            periodo=cast(Periodo, row["periodo"]),
            realizado=row["realizado"],
            itens=row["itens"],
        )
        for row in rows
    ]


def producao_completar_segmentos(tenant: UUID | None, dry_run: bool) -> int:
    """Completa segmentos do grupo em importações BI antigas e reprocessa leituras pendentes."""
    url = get_settings().migration_database_url
    if not url:
        print("Defina MIGRATION_DATABASE_URL (papel crm_owner).", file=sys.stderr)
        return 2
    engine = create_engine(sqlalchemy_url(url), hide_parameters=True)
    try:
        with engine.connect() as conn:
            if conn.scalar(text("SELECT current_user")) != "crm_owner":
                print("O comando exige conexão como crm_owner.", file=sys.stderr)
                return 2
        relatorio_imp: list[dict[str, Any]] = []
        completadas = 0
        puladas = 0
        segmentos_gravados = 0
        with engine.begin() as conn:
            alvo = conn.execute(
                text("""
                    SELECT i.id, i.tenant_id, i.referencia
                      FROM importacoes_producao i
                     WHERE (CAST(:tenant AS uuid) IS NULL OR i.tenant_id = CAST(:tenant AS uuid))
                       AND i.fonte = 'bi_xlsx'
                       AND i.seguradora = 'bradesco'
                       AND i.situacao = 'ativo'
                       AND EXISTS (
                           SELECT 1 FROM producao_grupo g
                            WHERE g.tenant_id = i.tenant_id AND g.importacao_id = i.id
                              AND g.produto = 'total'
                       )
                       AND NOT EXISTS (
                           SELECT 1 FROM producao_grupo g
                            WHERE g.tenant_id = i.tenant_id AND g.importacao_id = i.id
                              AND g.produto <> 'total'
                       )
                     ORDER BY i.referencia NULLS LAST, i.confirmado_em, i.id
                """),
                {"tenant": tenant},
            ).all()
            for imp in alvo:
                grupo = _linhas_grupo_db(conn, "producao_grupo", imp.tenant_id, imp.id)
                producao = _linhas_grupo_db(conn, "producao_corretor", imp.tenant_id, imp.id)
                novos, periodos = completar_segmentos(grupo, producao)
                referencia = imp.referencia.isoformat() if imp.referencia else None
                totais = {
                    p.periodo: {
                        "total": str(p.total_grupo),
                        "soma_segmentos": str(p.soma_segmentos),
                    }
                    for p in periodos
                }
                pulados = {
                    p.periodo: _motivo_segmento_pulado(p) for p in periodos if p.motivo_pulado
                }
                if novos:
                    if not dry_run:
                        conn.execute(
                            text("""
                                INSERT INTO producao_grupo
                                    (tenant_id, importacao_id, produto, periodo, realizado, itens)
                                VALUES (:t, :i, CAST(:produto AS produto_producao),
                                        CAST(:periodo AS periodo_producao), :realizado, :itens)
                                ON CONFLICT (importacao_id, produto, periodo) DO NOTHING
                            """),
                            [
                                {
                                    "t": imp.tenant_id,
                                    "i": imp.id,
                                    "produto": g.produto,
                                    "periodo": g.periodo,
                                    "realizado": g.realizado,
                                    "itens": g.itens,
                                }
                                for g in novos
                            ],
                        )
                    completadas += 1
                    segmentos_gravados += len(novos)
                    item: dict[str, Any] = {
                        "referencia": referencia,
                        "situacao": "completada",
                        "segmentos_gravados": len(novos),
                        "totais": totais,
                    }
                    if pulados:
                        item["periodos_pulados"] = pulados
                    relatorio_imp.append(item)
                else:
                    puladas += 1
                    motivo = "; ".join(f"{k}: {v}" for k, v in pulados.items()) or "sem_segmentos"
                    relatorio_imp.append(
                        {
                            "referencia": referencia,
                            "situacao": "pulada",
                            "motivo": motivo,
                            "totais": totais,
                        }
                    )
        with engine.begin() as conn:
            pendentes = conn.execute(
                text("""
                    SELECT l.tenant_id, l.importacao_producao_id
                      FROM metas_leituras_coleta l
                      JOIN importacoes_producao i
                        ON (i.tenant_id, i.id) = (l.tenant_id, l.importacao_producao_id)
                     WHERE (CAST(:tenant AS uuid) IS NULL OR l.tenant_id = CAST(:tenant AS uuid))
                       AND l.situacao = 'pendente'
                       AND l.motivo IN ('segmentos_incompletos', 'falha')
                       AND i.situacao = 'ativo'
                     ORDER BY i.referencia, i.confirmado_em, l.importacao_producao_id
                """),
                {"tenant": tenant},
            ).all()
        resultados_sinc: dict[str, int] = {}
        if not dry_run:
            for item_pendente in pendentes:
                situacao = coleta.sincronizar(
                    engine, item_pendente.tenant_id, item_pendente.importacao_producao_id
                )
                resultados_sinc[situacao] = resultados_sinc.get(situacao, 0) + 1
    finally:
        engine.dispose()
    print(
        json.dumps(
            {
                "dry_run": dry_run,
                "analisadas": len(relatorio_imp),
                "completadas": completadas,
                "puladas": puladas,
                "segmentos_gravados": segmentos_gravados,
                "importacoes": relatorio_imp,
                "sincronizacao": {
                    "pendentes_encontradas": len(pendentes),
                    "resultados": resultados_sinc,
                },
            },
            sort_keys=True,
        )
    )
    return 1 if resultados_sinc.get("falha") else 0


def metas_vinculo_bradesco(tenant: UUID, email: str, automatico: bool | None) -> int:
    """Spec 021e: define quem recebe o acumulado da coleta e liga/desliga a contagem automática
    (decisão do gestor). Vínculo novo começa em modo conferência; a troca é auditada."""
    url = get_settings().migration_database_url
    if not url:
        print("Defina MIGRATION_DATABASE_URL (papel crm_owner).", file=sys.stderr)
        return 2
    engine = create_engine(sqlalchemy_url(url), hide_parameters=True)
    try:
        with engine.begin() as conn:
            conn.execute(text("SELECT set_config('app.tenant', :t, true)"), {"t": str(tenant)})
            usuario = conn.execute(
                text("""SELECT m.usuario_id FROM metas_usuarios m JOIN usuarios u
                    ON u.tenant_id = m.tenant_id AND u.id = m.usuario_id
                    WHERE m.tenant_id = :t AND u.email = :e AND m.comercial_ativo"""),
                {"t": tenant, "e": canonizar_email(email)},
            ).scalar_one_or_none()
            if usuario is None:
                print("Recusado: comercial ativo não encontrado no tenant.", file=sys.stderr)
                return 1
            antes = conn.execute(
                text("""SELECT usuario_id, automatico FROM metas_coleta_vinculos
                    WHERE tenant_id = :t AND seguradora_codigo = 'bradesco' FOR UPDATE"""),
                {"t": tenant},
            ).first()
            if automatico is None:
                automatico = bool(antes and antes.usuario_id == usuario and antes.automatico)
            conn.execute(
                text("""INSERT INTO metas_coleta_vinculos
                    (tenant_id, seguradora_codigo, usuario_id, automatico)
                    VALUES (:t, 'bradesco', :u, :a)
                    ON CONFLICT (tenant_id, seguradora_codigo) DO UPDATE
                    SET usuario_id = EXCLUDED.usuario_id, automatico = EXCLUDED.automatico,
                        atualizado_em = now()"""),
                {"t": tenant, "u": usuario, "a": automatico},
            )
            depois = {"coleta_bradesco": {"usuario_id": str(usuario), "automatico": automatico}}
            conn.execute(
                text("""INSERT INTO auditoria_metas (tenant_id, alvo_id, operador, antes, depois)
                    VALUES (:t, :u, :op, CAST(:antes AS jsonb), CAST(:depois AS jsonb))"""),
                {
                    "t": tenant,
                    "u": usuario,
                    "op": f"cli:{getpass.getuser()}"[:120],
                    "antes": json.dumps(
                        {
                            "coleta_bradesco": {
                                "usuario_id": str(antes.usuario_id),
                                "automatico": antes.automatico,
                            }
                        }
                    )
                    if antes
                    else None,
                    "depois": json.dumps(depois),
                },
            )
    finally:
        engine.dispose()
    modo = "automático" if automatico else "conferência (não conta no acumulado)"
    print(f"Vínculo da coleta Bradesco gravado; modo {modo}.")
    return 0


_RECUSAS_VINCULO = {
    "CR404": "Recusado: usuário interno não encontrado.",
    "CR409": "Recusado: código comercial já definido ou usado por outra pessoa.",
    "CR422": "Recusado: código inválido ou comercial ativo sem código.",
}


def metas_conta_historica(tenant: UUID, codigo: str, nome: str) -> int:
    """Spec 021d, item 3: conta histórica inativa para um ator do legado que não tem conta ativa
    (ex-colaborador, conta de suporte), para não atribuir eventos ao operador. Inativa, sem
    senha (sem convite, redefinição nem sessão), e-mail não roteável `<codigo>@legado.invalid`
    (RFC 2606), papel interno mais restrito (comercial) e vínculo de metas sem acesso comercial.
    Idempotente: repetir com a conta já provisionada não muda nada."""
    url = get_settings().migration_database_url
    if not url:
        print("Defina MIGRATION_DATABASE_URL (papel crm_owner).", file=sys.stderr)
        return 2
    if not re.fullmatch(r"[a-z][a-z0-9_]{1,31}", codigo) or not nome.strip():
        print("Recusado: código inválido ou nome vazio.", file=sys.stderr)
        return 1
    email = f"{codigo}@legado.invalid"
    engine = create_engine(sqlalchemy_url(url), hide_parameters=True)
    try:
        with Session(engine) as session, session.begin():
            if (
                session.execute(
                    text("SELECT 1 FROM inquilinos WHERE id = :t"), {"t": tenant}
                ).first()
                is None
            ):
                print("Recusado: inquilino não encontrado.", file=sys.stderr)
                return 1
            # ON CONFLICT: execução simultânea espera a outra e segue para a conferência
            criada = session.execute(
                text(
                    "INSERT INTO usuarios (tenant_id, email, nome, papel, senha_hash, ativo)"
                    " VALUES (:t, :e, :n, 'comercial', NULL, false)"
                    " ON CONFLICT (email) DO NOTHING RETURNING id"
                ),
                {"t": tenant, "e": email, "n": nome.strip()},
            ).first()
            atual = session.execute(
                text(
                    "SELECT tenant_id, ativo, senha_hash IS NULL AS sem_senha, nome FROM usuarios"
                    " WHERE email = :e"
                ),
                {"e": email},
            ).one()
            if atual.tenant_id != tenant or atual.ativo or not atual.sem_senha:
                print("Recusado: o e-mail histórico já pertence a outra conta.", file=sys.stderr)
                return 1
            if criada is None and atual.nome != nome.strip():
                print("Aviso: a conta histórica já existia, nome mantido.")
            session.execute(
                text("SELECT metas_vincular_usuario(:e, :c, false, false, :op)"),
                {"e": email, "c": codigo, "op": f"cli:{getpass.getuser()}"[:120]},
            )
    except DBAPIError as erro:
        estado = getattr(erro.orig, "sqlstate", None) or ""
        motivo = _RECUSAS_VINCULO.get(estado) or (
            "Recusado: conflito com outra execução simultânea; rode de novo."
            if estado.startswith("23")
            else None
        )
        if motivo is None:
            raise
        print(motivo, file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    print(f"Conta histórica inativa pronta para o código {codigo}.")
    return 0


def metas_vincular_usuario(
    email: str, codigo: str | None, comercial: bool | None, editor: bool | None
) -> int:
    """Única via de conceder editor_metas_ponto e codigo_comercial (spec 021a, item 2). O código
    não muda depois de definido nem passa a outra pessoa; a mudança é auditada, sobe
    credencial_versao e encerra as sessões do alvo."""
    url = get_settings().migration_database_url
    if not url:
        print("Defina MIGRATION_DATABASE_URL (papel crm_owner).", file=sys.stderr)
        return 2
    if email_historico(email) and (comercial or editor):
        print(
            "Recusado: conta histórica do legado não recebe acesso comercial nem de editor.",
            file=sys.stderr,
        )
        return 1
    engine = create_engine(sqlalchemy_url(url), hide_parameters=True)
    try:
        with Session(engine) as session, session.begin():
            session.execute(
                text("SELECT metas_vincular_usuario(:e, :c, :com, :ed, :op)"),
                {
                    "e": canonizar_email(email),
                    "c": codigo,
                    "com": comercial,
                    "ed": editor,
                    "op": f"cli:{getpass.getuser()}"[:120],
                },
            )
    except DBAPIError as erro:
        motivo = _RECUSAS_VINCULO.get(getattr(erro.orig, "sqlstate", None) or "")
        if motivo is None:
            raise
        print(motivo, file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    print("Vínculo de metas atualizado; as sessões do usuário foram encerradas.")
    return 0


def mfa_exigido(estado: str, tenant: UUID | None) -> int:
    """Liga/desliga o 2FA obrigatório do inquilino (spec 015, regra 2). Ao religar, contas sem
    fator ganham 7 dias de carência. Auditado como mfa_politica_alterada."""
    url = get_settings().migration_database_url
    if not url:
        print("Defina MIGRATION_DATABASE_URL (papel crm_owner).", file=sys.stderr)
        return 2
    engine = create_engine(sqlalchemy_url(url), hide_parameters=True)
    try:
        with Session(engine) as session, session.begin():
            session.execute(
                text("SELECT auth_mfa_politica(:x, :t)"), {"x": estado == "on", "t": tenant}
            )
    except DBAPIError as erro:
        if getattr(erro.orig, "sqlstate", None) in {"CR404", "CR409"}:
            print("Recusado: informe um --tenant existente.", file=sys.stderr)
            return 1
        raise
    finally:
        engine.dispose()
    print(f"2FA obrigatório: {estado}.")
    return 0


def redefinir_senha(email: str) -> int:
    """Recuperação operacional de senha (operador, crm_owner): só com identidade comprovada fora
    do CRM. Troca a senha, preserva o 2FA (spec 013, regra 6), derruba as sessões e audita como
    acesso_redefinido. Contas pendentes, inativas ou de sistema usam o convite."""
    url = get_settings().migration_database_url
    if not url:
        print("Defina MIGRATION_DATABASE_URL (papel crm_owner).", file=sys.stderr)
        return 2
    email = canonizar_email(email)
    senha = getpass.getpass("Nova senha (12 a 256 caracteres): ")
    if not 12 <= len(senha) <= 256:
        print("A senha precisa ter entre 12 e 256 caracteres.", file=sys.stderr)
        return 2
    if getpass.getpass("Confirme a senha: ") != senha:
        print("As senhas não conferem.", file=sys.stderr)
        return 2
    engine = create_engine(sqlalchemy_url(url), hide_parameters=True)
    try:
        with Session(engine) as session, session.begin():
            alvo = session.execute(
                text(
                    "SELECT tenant_id, id FROM usuarios WHERE email = :e AND ativo"
                    " AND NOT sistema AND senha_hash IS NOT NULL FOR UPDATE"
                ),
                {"e": email},
            ).one_or_none()
            if alvo is None:
                print("Recusado: usuário ativo com senha não encontrado.", file=sys.stderr)
                return 1
            session.execute(
                text(
                    "UPDATE usuarios SET senha_hash = :h, atualizado_em = now(),"
                    " credencial_versao = credencial_versao + 1"
                    " WHERE tenant_id = :t AND id = :u"
                ),
                {"h": gerar_hash_senha(senha), "t": alvo.tenant_id, "u": alvo.id},
            )
            session.execute(
                text("DELETE FROM sessoes WHERE tenant_id = :t AND usuario_id = :u"),
                {"t": alvo.tenant_id, "u": alvo.id},
            )
            session.execute(
                text("SELECT auth_auditar(:t, :u, 'acesso_redefinido', NULL)"),
                {"t": alvo.tenant_id, "u": alvo.id},
            )
    finally:
        engine.dispose()
    print("Senha redefinida; as sessões abertas foram encerradas.")
    return 0


def rotina_do_dono(funcao: str, rotulo: str) -> int:
    """Roda uma rotina sem argumentos como crm_owner; imprime só a contagem."""
    url = get_settings().migration_database_url
    if not url:
        print("Defina MIGRATION_DATABASE_URL (papel crm_owner).", file=sys.stderr)
        return 2
    engine = create_engine(sqlalchemy_url(url), hide_parameters=True)
    try:
        with Session(engine) as session, session.begin():
            total = session.execute(text(f"SELECT {funcao}()")).scalar_one()
    finally:
        engine.dispose()
    print(f"{rotulo}: {total}")
    return 0


def coleta_iniciar(db: Session, tenant: UUID, agenda: bool) -> tuple[int, UUID | None]:
    travar_fila(db, tenant)
    db.execute(
        text("""
            UPDATE coletas_bradesco SET situacao = 'erro', concluido_em = now()
            WHERE tenant_id = :t AND situacao = 'rodando'
              AND (iniciado_em IS NULL OR iniciado_em <= now() - interval '30 minutes')
        """),
        {"t": tenant},
    )
    ativa = db.execute(
        text("""
            SELECT id, situacao FROM coletas_bradesco
            WHERE tenant_id = :t AND situacao IN ('pendente', 'rodando')
            ORDER BY criado_em ASC NULLS LAST, id LIMIT 1
        """),
        {"t": tenant},
    ).one_or_none()
    if ativa is not None:
        if ativa.situacao == "rodando":
            return 3, None
        db.execute(
            text("""
                UPDATE coletas_bradesco SET situacao = 'rodando', iniciado_em = now()
                WHERE tenant_id = :t AND id = :id
            """),
            {"t": tenant, "id": ativa.id},
        )
        return 0, ativa.id
    if not agenda:
        return 4, None
    nova: UUID = db.execute(
        text("""
            INSERT INTO coletas_bradesco (tenant_id, situacao, iniciado_em)
            VALUES (:t, 'rodando', now()) RETURNING id
        """),
        {"t": tenant},
    ).scalar_one()
    return 0, nova


class _ResumoColetaArquivo(Entrada):
    resumo: ResumoColeta


def _diagnosticar_coleta(
    engine: Engine, id_coleta: UUID, codigo: str, passo: str, html: Path
) -> None:
    """Spec 022, regra 4: só o retrato saneado da aba que falhou vai para a IA; nunca levanta."""
    try:
        conteudo = html.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return
    diagnosticar_execucao(
        engine,
        id_coleta,
        Falha(passo, codigo, retrato(conteudo, com_texto=False)),
        tabela="coletas_bradesco",
    )


def coleta_cli(
    tenant: UUID,
    agenda: bool = False,
    *,
    finalizar: tuple[UUID, str, Path] | None = None,
    codigo_erro: str | None = None,
    pagina: tuple[str, Path] | None = None,
    tentativas: int | None = None,
) -> int:
    url = get_settings().migration_database_url
    if not url:
        print("Defina MIGRATION_DATABASE_URL (papel crm_owner).", file=sys.stderr)
        return 2
    resumo = None
    if finalizar is not None:
        id_coleta, situacao, arquivo = finalizar
        try:
            resumo = _ResumoColetaArquivo.model_validate(
                {"resumo": json.loads(arquivo.read_text(encoding="utf-8"))}
            )
        except (OSError, ValueError):
            print("Arquivo de resumo inválido.", file=sys.stderr)
            return 2
    engine = create_engine(sqlalchemy_url(url), hide_parameters=True)
    try:
        with Session(engine) as db, db.begin():
            if resumo is not None:
                travar_fila(db, tenant)
                concluida = db.execute(
                    text("""
                        UPDATE coletas_bradesco
                        SET situacao = :situacao, concluido_em = now(),
                            resumo = CAST(:resumo AS jsonb), tentativas = :tentativas
                        WHERE tenant_id = :t AND id = :id AND situacao = 'rodando'
                        RETURNING id
                    """),
                    {
                        "t": tenant,
                        "id": id_coleta,
                        "situacao": situacao,
                        "tentativas": tentativas,
                        "resumo": json.dumps(
                            resumo.model_dump(mode="json", exclude_unset=True)["resumo"]
                            | ({"codigo": codigo_erro} if codigo_erro else {})
                        ),
                    },
                ).scalar_one_or_none()
                if concluida is None:
                    print("Coleta em andamento não encontrada.", file=sys.stderr)
                    return 1
            else:
                codigo, iniciada = coleta_iniciar(db, tenant, agenda)
        if finalizar is not None:
            if pagina is not None:  # erro, ou concluída com o Mapa em erro
                _diagnosticar_coleta(engine, finalizar[0], codigo_erro or "coletor", *pagina)
            return 0
    except DBAPIError:
        print("Falha de banco na coleta.", file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    if iniciada is not None:
        print(iniciada)
    return codigo


def coleta_manutencao(tenant: UUID, ate: date | None) -> int:
    """Manutenção vista pelo keep-alive: uma linha por manutenção, sem coleta em andamento."""
    url = get_settings().migration_database_url
    if not url:
        print("Defina MIGRATION_DATABASE_URL (papel crm_owner).", file=sys.stderr)
        return 2
    engine = create_engine(sqlalchemy_url(url), hide_parameters=True)
    try:
        with Session(engine) as db, db.begin():
            travar_fila(db, tenant)
            db.execute(
                text("""
                    INSERT INTO coletas_bradesco (tenant_id, situacao, concluido_em, resumo)
                    SELECT :t, 'manutencao', now(), CAST(:resumo AS jsonb)
                     WHERE NOT EXISTS (
                        SELECT 1 FROM (
                            SELECT situacao, resumo FROM coletas_bradesco
                             WHERE tenant_id = :t AND situacao NOT IN ('pendente', 'rodando')
                             ORDER BY concluido_em DESC NULLS LAST, id DESC LIMIT 1
                        ) u
                        WHERE u.situacao = 'manutencao'
                          AND u.resumo->>'manutencao_ate'
                              IS NOT DISTINCT FROM CAST(:ate AS text))
                """),
                {
                    "t": tenant,
                    "ate": ate.isoformat() if ate else None,
                    "resumo": json.dumps({"manutencao_ate": ate.isoformat()} if ate else {}),
                },
            )
    except DBAPIError:
        print("Falha de banco na coleta.", file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    return 0


def _sem_novidade(fonte: str, referencia: date | None, **contagens: int) -> dict[str, Any]:
    return {
        "fonte": fonte,
        "referencia": referencia.isoformat() if referencia else None,
        "situacao": "sem_novidade",
        "corretoras": 0,
        "linhas": 0,
        "parcelas": 0,
        "pendencias": 0,
        **contagens,
    }


def _importacao_identica(
    db: Session, tenant: UUID, dados: bytes, lote: LoteNormalizado | None, referencia: date | None
) -> dict[str, Any] | None:
    ref = (lote.referencia or referencia) if lote else None
    if lote is not None and (
        (referencia and lote.referencia and referencia != lote.referencia)
        or (lote.fonte == "premio_aceito_xls" and ref is not None and ref.day != 1)
    ):
        return None
    if lote is not None and lote.fonte == "premio_aceito_xls" and not lote.parcelas:
        # Prêmio Aceito só com cabeçalho: o mês ainda não tem parcelas, não é falha (#97).
        return _sem_novidade(lote.fonte, ref)
    ativa = db.execute(
        text("""
            SELECT id, fonte, referencia, resumo,
                   (SELECT count(DISTINCT linha_origem) FROM producao_corretor
                     WHERE tenant_id = :t AND importacao_id = i.id AND corretor_id IS NULL)
                 + (SELECT count(*) FROM premio_aceito_parcelas
                     WHERE tenant_id = :t AND importacao_id = i.id AND corretor_id IS NULL)
                   AS pendencias
              FROM importacoes_producao i
             WHERE tenant_id = :t AND situacao = 'ativo'
               AND (arquivo_sha256 = :sha
                    OR (fonte::text = :fonte AND referencia = :ref
                        AND resumo ->> 'conteudo_sha256' = :conteudo))
             ORDER BY referencia DESC, id
        """),
        {
            "t": tenant,
            "sha": hashlib.sha256(dados).hexdigest(),
            "fonte": lote.fonte if lote else None,
            "ref": ref,
            "conteudo": impressao_conteudo(lote) if lote else None,
        },
    )
    filtros = lote.filtros_bi if lote else None
    for linha in ativa:
        anteriores = linha.resumo.get("filtros_bi")
        if _filtros_sem_datas(anteriores) != _filtros_sem_datas(filtros):
            continue
        return _sem_novidade(
            linha.fonte,
            linha.referencia,
            corretoras=linha.resumo.get("corretoras", 0),
            linhas=linha.resumo.get("linhas", 0),
            parcelas=linha.resumo.get("parcelas", 0),
            pendencias=linha.pendencias,
        )
    return None


_DATA_FILTRO = re.compile(r"\b(?:\d{1,2}/\d{1,2}/\d{4}|\d{4}-\d{2}-\d{2})\b")
_FILTRO_ALTERADO = "Os filtros do Power BI mudaram."


def _filtros_sem_datas(filtros: str | None) -> str:
    return " ".join(_DATA_FILTRO.sub("", filtros or "").split())


def _publicavel_automaticamente(db: Session, tenant: UUID, previa: PreviaImportacao) -> bool:
    ultima, anterior, atual, confere = db.execute(
        text("""
            SELECT anterior.referencia, anterior.resumo ->> 'filtros_bi',
                   i.resumo ->> 'filtros_bi', producao_total_confere(i.resumo -> 'total_confere')
              FROM importacoes_producao i
              LEFT JOIN LATERAL (
                SELECT referencia, resumo FROM importacoes_producao
                 WHERE tenant_id = i.tenant_id AND seguradora = 'bradesco'
                   AND fonte = i.fonte AND situacao = 'ativo'
                 ORDER BY referencia DESC, id DESC LIMIT 1
              ) anterior ON true
             WHERE i.tenant_id = :t AND i.id = :id
        """),
        {"t": tenant, "id": previa.id},
    ).one()
    if anterior and _filtros_sem_datas(anterior) != _filtros_sem_datas(atual):
        previa.avisos.append(_FILTRO_ALTERADO)
        return False
    return bool(
        previa.estrutura_completa
        and previa.referencia is not None
        and confere
        and (ultima is None or previa.referencia >= ultima)
    )


def alertas_gerar(tenant: UUID, competencia: date | None) -> int:
    url = get_settings().migration_database_url
    if not url:
        print("Defina MIGRATION_DATABASE_URL (papel crm_owner).", file=sys.stderr)
        return 2
    engine = create_engine(sqlalchemy_url(url), hide_parameters=True)
    try:
        with Session(engine) as session, session.begin():
            session.execute(
                text("SELECT set_config('app.tenant', :tenant, true)"), {"tenant": str(tenant)}
            )
            resultado = (
                session.execute(
                    text("SELECT * FROM alertas_gerar(:competencia)"), {"competencia": competencia}
                )
                .mappings()
                .one()
            )
    except DBAPIError as erro:
        codigo = getattr(erro.orig, "sqlstate", None)
        mensagem = {
            "AL409": "Cálculo já em andamento.",
            "AL422": "Competência deve ser um mês fechado.",
        }.get(codigo or "", "Falha de banco no cálculo de alertas.")
        print(mensagem, file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    print(json.dumps(dict(resultado)))
    return 0


def importar_producao(
    arquivo: Path,
    tenant: UUID,
    referencia: date | None,
    forcar_motivo: str | None,
    automatico: bool = False,
) -> int:
    url = get_settings().migration_database_url
    if not url:
        print("Defina MIGRATION_DATABASE_URL (papel crm_owner).", file=sys.stderr)
        return 2
    try:
        with arquivo.open("rb") as entrada:
            dados = entrada.read(MAX_ARQUIVO + 1)
    except OSError:
        print("Não foi possível ler o arquivo.", file=sys.stderr)
        return 2
    engine = create_engine(sqlalchemy_url(url), hide_parameters=True)
    try:
        with Session(engine) as session, session.begin():
            if automatico:
                # Protege a checagem de SHA e referência também contra publicação manual.
                session.execute(text("LOCK TABLE importacoes_producao IN EXCLUSIVE MODE"))
                try:
                    lote = ler_arquivo(arquivo.name, dados) if len(dados) <= MAX_ARQUIVO else None
                except ErroImportacao:
                    lote = None  # gravar_previa recusa com a mensagem do importador
                if identica := _importacao_identica(session, tenant, dados, lote, referencia):
                    print(json.dumps(identica))
                    return 5
            sessao = abrir_sessao(
                session, tenant, ("gestor",) if automatico else ("gestor", "administrativo")
            )
            if sessao is None:
                papel = "gestor ativo" if automatico else "gestor ou administrativo ativo"
                print(f"A importação exige crm_owner e {papel} no tenant.", file=sys.stderr)
                return 2
            previa = gravar_previa(session, tenant, arquivo.name, dados, referencia, automatico)
            publicada = not automatico or _publicavel_automaticamente(session, tenant, previa)
            if publicada:
                publicar(
                    session,
                    previa.id,
                    ConfirmarImportacaoRequest(
                        substitui_esperado=previa.substitui.id if previa.substitui else None,
                        forcar_motivo=forcar_motivo,
                        vinculos=[],
                    ),
                )
            fechar_sessao(session, sessao)
            previa_id = previa.id if publicada and previa.fonte == "bi_xlsx" else None
        if previa_id is not None:
            # Transação própria, depois do commit: o Metas nunca derruba a Produção (spec 021e).
            coleta.sincronizar(engine, tenant, previa_id)
    except HTTPException as erro:
        detalhe = f" {erro.detail}" if automatico and erro.status_code in {413, 415, 422} else ""
        print(f"Importação recusada ({erro.status_code}).{detalhe}", file=sys.stderr)
        return 1
    except DBAPIError:
        print("Falha de banco na importação.", file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    if automatico:
        print(
            json.dumps(
                {
                    "fonte": previa.fonte,
                    "referencia": previa.referencia.isoformat() if previa.referencia else None,
                    "situacao": "publicada" if publicada else "previa",
                    **previa.contagens.model_dump(),
                    "pendencias": len(previa.nao_vinculados),
                    **({"filtros_bi_alterados": True} if _FILTRO_ALTERADO in previa.avisos else {}),
                }
            )
        )
        return 0 if publicada else 6
    print(
        f"Importação publicada ({previa.fonte}, {previa.referencia}). "
        f"Corretoras: {previa.contagens.corretoras} | Linhas: {previa.contagens.linhas} | "
        f"Parcelas: {previa.contagens.parcelas} | Pendências: {len(previa.nao_vinculados)}"
    )
    return 0


def importar_youse(arquivo: Path, tenant: UUID) -> int:
    """Pacote do coletor da Youse (spec 055). Sai 0 publicado, 5 repetido, 6 com mês em prévia."""
    url = get_settings().migration_database_url
    if not url:
        print("Defina MIGRATION_DATABASE_URL (papel crm_owner).", file=sys.stderr)
        return 2
    try:
        with arquivo.open("rb") as entrada:
            dados = entrada.read(MAX_PACOTE + 1)
    except OSError:
        print("Não foi possível ler o arquivo.", file=sys.stderr)
        return 2
    engine = create_engine(sqlalchemy_url(url), hide_parameters=True)
    try:
        with Session(engine) as session, session.begin():
            sessao = abrir_sessao(session, tenant, ("gestor",))
            if sessao is None:
                print("A importação exige crm_owner e gestor ativo no tenant.", file=sys.stderr)
                return 2
            resultado = importar_pacote(session, tenant, dados)
            fechar_sessao(session, sessao)
    except HTTPException as erro:
        print(f"Importação recusada ({erro.status_code}). {erro.detail}", file=sys.stderr)
        return 1
    except DBAPIError:
        print("Falha de banco na importação.", file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    situacoes = [m.situacao for m in resultado.meses]
    previas = situacoes.count("previa")
    print(
        json.dumps(
            {
                "coletado_em": resultado.coletado_em.isoformat(),
                "repetida": resultado.repetida,
                "publicados": situacoes.count("ativo"),
                "previas": previas,
            }
        )
    )
    return 5 if resultado.repetida else 6 if previas else 0


def importar_base_corretores(arquivo: Path, tenant: UUID, data_carga: date | None) -> int:
    """Carga da planilha (spec 011) numa transação; imprime só contagens (nada da planilha)."""
    url = get_settings().migration_database_url
    if not url:
        print("Defina MIGRATION_DATABASE_URL (papel crm_owner).", file=sys.stderr)
        return 2
    try:
        linhas, contatos = ler_planilha(arquivo)
    except ErroPlanilha as erro:  # mensagem só com nomes de abas/colunas
        print(f"Planilha inválida: {erro}", file=sys.stderr)
        return 2
    except Exception:  # noqa: BLE001 — erro do leitor pode citar conteúdo de célula
        print("Não foi possível ler a planilha.", file=sys.stderr)
        return 2
    engine = create_engine(sqlalchemy_url(url), hide_parameters=True)
    try:
        with engine.begin() as conn:
            rel = importar_planilha(conn, tenant, linhas, contatos, data_carga or date.today())
    except DBAPIError:
        print("Falha de banco na carga; nada foi gravado.", file=sys.stderr)
        return 1
    except Exception:  # noqa: BLE001 — sem traceback: a mensagem pode citar dado da planilha
        print("Erro inesperado na carga; nada foi gravado.", file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    print(
        f"Linhas: {rel.total_linhas} | Inseridos: {rel.inseridos} | "
        f"Atualizados: {rel.atualizados} | Inalterados: {rel.inalterados} | "
        f"Só revisão: {rel.rejeitadas}"
    )
    print("Revisão: " + (", ".join(f"{t}={n}" for t, n in sorted(rel.em_revisao.items())) or "0"))
    return 0


def enriquecer_receita(tenant: UUID, cache: Path, renovar: bool) -> int:
    """Consulta a Receita (spec 011, regra 8); imprime só o Counter (nada de dado de corretor)."""
    url = get_settings().migration_database_url
    if not url:
        print("Defina MIGRATION_DATABASE_URL (papel crm_owner).", file=sys.stderr)
        return 2
    engine = create_engine(sqlalchemy_url(url), hide_parameters=True)
    try:
        with cliente_http() as http:
            contagem = enriquecer(engine, tenant, cache, http, renovar=renovar)
    except DBAPIError:
        print("Falha de banco no enriquecimento; reexecute para retomar.", file=sys.stderr)
        return 1
    except Exception:  # noqa: BLE001 — sem traceback: a mensagem pode citar dado de corretor
        print("Erro inesperado no enriquecimento; reexecute para retomar.", file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    print(dict(contagem))
    if contagem["nao_consultado"] and not contagem["consultado"]:
        print("Nenhuma consulta à Receita deu certo; nada foi atualizado.", file=sys.stderr)
        return 1
    return atualizar_posicoes(tenant)


def atualizar_posicoes(tenant: UUID) -> int:
    """Spec 049: recalcula o mapa se algo mudou. Desligado sem CNEFE_ARQUIVO."""
    caminho = (get_settings().cnefe_arquivo or "").strip()
    if not caminho:
        return 0
    if not Path(caminho).is_file():
        print("Arquivo do IBGE não encontrado; posições não recalculadas.", file=sys.stderr)
        return 0
    return localizar_corretoras(Path(caminho), tenant, gravar=True, so_pendentes=True)


def adotar_receita_cli(tenant: UUID) -> int:
    """Q26: adota nome/cidade/bairro da Receita (corretor ATIVA); imprime só contagens."""
    url = get_settings().migration_database_url
    if not url:
        print("Defina MIGRATION_DATABASE_URL (papel crm_owner).", file=sys.stderr)
        return 2
    engine = create_engine(sqlalchemy_url(url), hide_parameters=True)
    try:
        contagem = adotar_receita(engine, tenant)
    except DBAPIError:
        print("Falha de banco na adoção; reexecute para retomar.", file=sys.stderr)
        return 1
    except Exception:  # noqa: BLE001 — sem traceback: a mensagem pode citar dado de corretor
        print("Erro inesperado na adoção; reexecute para retomar.", file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    print(dict(contagem))
    return 0


def aplicar_regras_cli(tenant: UUID) -> int:
    """Q14/Q27/Q31: fecha a fila já resolvida, preenche campos vazios, promove a ativo."""
    url = get_settings().migration_database_url
    if not url:
        print("Defina MIGRATION_DATABASE_URL (papel crm_owner).", file=sys.stderr)
        return 2
    engine = create_engine(sqlalchemy_url(url), hide_parameters=True)
    try:
        with engine.begin() as conn:
            contagem = aplicar_regras(conn, tenant)
    except DBAPIError:
        print("Falha de banco ao aplicar as regras; nada foi gravado.", file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    print(dict(contagem))
    return 0


def fechar_ausentes_cli(tenant: UUID, seguradoras: list[str]) -> int:
    """Q38: planilha Cadastrado ausente da lista completa vira Sem cadastro."""
    url = get_settings().migration_database_url
    if not url:
        print("Defina MIGRATION_DATABASE_URL (papel crm_owner).", file=sys.stderr)
        return 2
    engine = create_engine(sqlalchemy_url(url), hide_parameters=True)
    try:
        with engine.begin() as conn:
            conhecidos = set(conn.execute(text("SELECT codigo FROM seguradoras")).scalars())
            if desconhecidos := sorted(set(seguradoras) - conhecidos):
                print(f"Seguradora desconhecida: {', '.join(desconhecidos)}", file=sys.stderr)
                return 2
            contagem = fechar_ausentes(conn, tenant, seguradoras)
    except DBAPIError:
        print("Falha de banco ao fechar os ausentes; nada foi gravado.", file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    print(dict(contagem))
    return 0


def cruzar_susep_cli(tenant: UUID, cache: Path, renovar: bool) -> int:
    """Cruza com a SUSEP (spec 011, regra 9); imprime só o Counter."""
    url = get_settings().migration_database_url
    if not url:
        print("Defina MIGRATION_DATABASE_URL (papel crm_owner).", file=sys.stderr)
        return 2
    engine = create_engine(sqlalchemy_url(url), hide_parameters=True)
    try:
        with cliente_http() as http:
            contagem = cruzar_susep(engine, tenant, cache, http, renovar=renovar)
    except DBAPIError:
        print("Falha de banco no cruzamento; reexecute para retomar.", file=sys.stderr)
        return 1
    except Exception:  # noqa: BLE001 — sem traceback: a mensagem pode citar dado de corretor
        print("Erro inesperado no cruzamento; reexecute para retomar.", file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    print(dict(contagem))
    return 0


def corrigir_susep_uuid_cli(tenant: UUID, aplicar: bool) -> int:
    """Pedidos e corretores com o UUID da SUSEP no lugar do número; imprime só contagens."""
    url = get_settings().migration_database_url
    if not url:
        print("Defina MIGRATION_DATABASE_URL (papel crm_owner).", file=sys.stderr)
        return 2
    engine = create_engine(sqlalchemy_url(url), hide_parameters=True)
    try:
        with cliente_http() as http:
            contagem = corrigir_susep_uuid(engine, tenant, CACHE_SUSEP, http, aplicar)
    except DBAPIError:
        print("Falha de banco na correção; reexecute para retomar.", file=sys.stderr)
        return 1
    except Exception:  # noqa: BLE001 — sem traceback: a mensagem pode citar dado de corretor
        print("Erro inesperado na correção; reexecute para retomar.", file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    print("aplicado" if aplicar else "ensaio (nada gravado)", dict(sorted(contagem.items())))
    return 0


def cruzar_cli(
    seguradora: str,
    arquivo: Path,
    tenant: UUID,
    parcial: bool,
    saida: Path | None,
    resolver: bool = True,
    data_lista: date | None = None,
    *,
    coleta_portal: bool = False,
) -> int:
    """Cruza a lista numa transação e imprime as contagens (spec 011, regras 10–12).

    O comando avulso também imprime, antes de gravar, a data da lista (a do arquivo, ou
    --data-lista) e gera o relatório XLSX.
    """
    url = get_settings().migration_database_url
    if not url:
        print("Defina MIGRATION_DATABASE_URL (papel crm_owner).", file=sys.stderr)
        return 2
    agora = datetime.now(UTC)
    if data_lista and data_lista > agora.date():
        print("--data-lista não pode ser futura.", file=sys.stderr)
        return 2
    try:
        if coleta_portal:
            registros = ler_coletado(arquivo, sem_status=seguradora in {"justos", "zurich"})
        else:
            registros = ADAPTERS[seguradora](arquivo)
        lista_em = (
            # fim do dia: verificação da mesma data não é mais nova que a lista
            min(datetime.combine(data_lista, time(23, 59, 59), UTC), agora)
            if data_lista
            else datetime.fromtimestamp(arquivo.stat().st_mtime, UTC)
        )
    except ValueError as erro:  # mensagem do adapter só cita o número da linha
        print(f"Arquivo inválido: {erro}", file=sys.stderr)
        return 2
    except OSError:
        print("Não foi possível ler o arquivo.", file=sys.stderr)
        return 2
    if not coleta_portal:
        print(f"data da lista: {lista_em:%Y-%m-%d %H:%M} UTC")
    parcial = parcial or seguradora in PARCIAIS
    extras: dict[str, dict[str, Any]] = {}
    saida = saida or RELATORIOS / f"cruzamento_{seguradora}_{date.today()}.xlsx"
    engine = create_engine(sqlalchemy_url(url), hide_parameters=True)
    try:
        # observacao = dúvida humana da fonte (Q30): só revisão; PF não tem SUSEP de corretora PJ
        duvida = frozenset(
            r.codigo for r in registros if r.observacao or r.codigo.startswith("pf-")
        )
        if resolver and any(r.cnpj is None and r.codigo not in duvida for r in registros):
            # leitura curta; a rede (SUSEP) roda fora de qualquer transação de escrita
            with engine.begin() as conn:
                conn.execute(text("SELECT set_config('app.tenant', :s, true)"), {"s": str(tenant)})
                base = [
                    (d, n)
                    for d, nome, razao in conn.execute(
                        text(
                            "SELECT documento, nome, razao_social_receita FROM corretores"
                            " WHERE tenant_id = :t AND tipo = 'pj' AND documento IS NOT NULL"
                            " AND anonimizado_em IS NULL"
                        ),
                        {"t": tenant},
                    )
                    for n in (nome, razao)
                    if n
                ]
                aprovados = frozenset(
                    conn.execute(
                        text(
                            "SELECT codigo FROM aliases_seguradora WHERE tenant_id = :t"
                            " AND seguradora = :s AND status_revisao = 'aprovado'"
                        ),
                        {"t": tenant, "s": seguradora},
                    ).scalars()
                )
            with httpx.Client(timeout=30) as http:
                registros, origens = resolver_registros(
                    registros,
                    base,
                    lambda t: buscar_susep_nome(t, http),
                    extras,
                    pular=aprovados | duvida,
                )
            print(f"CNPJ pelo nome: {dict(origens)}")
        with engine.begin() as conn:
            resultado = cruzar(
                conn,
                tenant,
                seguradora,
                registros,
                parcial,
                FONTES.get(seguradora, "portal"),
                extras,
                lista_em,
            )
            if not coleta_portal:
                relatorios.gerar_cruzamento_xlsx(
                    conn,
                    tenant,
                    seguradora,
                    saida,
                    resultado,
                    {r.codigo for r in registros},
                    parcial,
                )
    except DBAPIError:
        print("Falha de banco no cruzamento; nada foi gravado.", file=sys.stderr)
        return 1
    except Exception:  # noqa: BLE001 — sem traceback: a mensagem pode citar dado de corretor
        print("Erro inesperado no cruzamento; nada foi gravado.", file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    print(dict(resultado.contagem))
    return 0


def relatorio_cli(tipo: str, tenant: UUID, saida: Path | None) -> int:
    """Gera o xlsx a partir do banco (dado real só no disco); não imprime conteúdo."""
    url = get_settings().migration_database_url
    if not url:
        print("Defina MIGRATION_DATABASE_URL (papel crm_owner).", file=sys.stderr)
        return 2
    gerar, nome = RELATORIOS_TIPOS[tipo]
    engine = create_engine(sqlalchemy_url(url), hide_parameters=True)
    try:
        with engine.begin() as conn:
            gerar(conn, tenant, saida or RELATORIOS / f"{nome}_{date.today()}.xlsx")
    except DBAPIError:
        print("Falha de banco no relatório.", file=sys.stderr)
        return 1
    except Exception:  # noqa: BLE001 — sem traceback: a mensagem pode citar dado de corretor
        print("Erro inesperado no relatório.", file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    print("Relatório gerado.")
    return 0


def gerar_revisao_cli(tenant: UUID, saida: Path | None) -> int:
    """xlsx com os itens abertos da fila (dado real só no disco); imprime só a contagem."""
    url = get_settings().migration_database_url
    if not url:
        print("Defina MIGRATION_DATABASE_URL (papel crm_owner).", file=sys.stderr)
        return 2
    engine = create_engine(sqlalchemy_url(url), hide_parameters=True)
    try:
        with engine.begin() as conn:
            total = gerar_revisao_xlsx(
                conn, tenant, saida or RELATORIOS / f"revisao_{date.today()}.xlsx"
            )
    except DBAPIError:
        print("Falha de banco na revisão.", file=sys.stderr)
        return 1
    except Exception:  # noqa: BLE001 — sem traceback: a mensagem pode citar dado de corretor
        print("Erro inesperado na revisão.", file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    print(f"Itens na revisão: {total}")
    return 0


def exportar_prototipo_cli(tenant: UUID, saida: Path) -> int:
    """Grava o dados.js dos protótipos (dado real só no disco); imprime só contagens."""
    url = get_settings().migration_database_url
    if not url:
        print("Defina MIGRATION_DATABASE_URL (papel crm_owner).", file=sys.stderr)
        return 2
    engine = create_engine(sqlalchemy_url(url), hide_parameters=True)
    try:
        with engine.begin() as conn:
            n_corretores, n_fila = exportar(conn, tenant, saida)
    except DBAPIError:
        print("Falha de banco na exportação.", file=sys.stderr)
        return 1
    except Exception:  # noqa: BLE001 — sem traceback: a mensagem pode citar dado de corretor
        print("Erro inesperado na exportação.", file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    print(f"Corretores: {n_corretores}; fila: {n_fila}")
    return 0


def aplicar_revisao_cli(arquivo: Path, tenant: UUID, email: str) -> int:
    """Aplica as decisões como crm_app na sessão do gestor (a RLS garante "só gestor"); o dono
    só resolve o gestor e abre/fecha a sessão. Imprime contagens e erros como linha + código."""
    config = get_settings()
    if not (config.migration_database_url and config.database_url):
        print("Defina MIGRATION_DATABASE_URL e DATABASE_URL.", file=sys.stderr)
        return 2
    dono = create_engine(sqlalchemy_url(config.migration_database_url), hide_parameters=True)
    app_engine = make_app_engine(config.database_url, pool_size=1, max_overflow=0)
    sessao = secrets.token_bytes(32)
    try:
        with dono.begin() as conn:
            gestor = conn.execute(
                text(
                    "INSERT INTO sessoes (token_hash, tenant_id, usuario_id)"
                    " SELECT :h, tenant_id, id FROM usuarios WHERE tenant_id = :t AND email = :e"
                    " AND papel = 'gestor' AND ativo AND NOT sistema AND senha_hash IS NOT NULL"
                    " RETURNING usuario_id"
                ),
                {"h": sessao, "t": tenant, "e": canonizar_email(email)},
            ).scalar_one_or_none()
        if gestor is None:
            print("Recusado: e-mail não é de gestor ativo neste tenant.", file=sys.stderr)
            return 2
        erros: list[tuple[int, str]] = []
        with app_engine.connect() as conn:
            conn.execute(text("SELECT set_config('app.sessao', :s, false)"), {"s": sessao.hex()})
            conn.commit()
            contagem = aplicar_revisao_xlsx(conn, tenant, gestor, arquivo, erros)
    except PermissionError:
        print("Recusado: sessão sem papel gestor.", file=sys.stderr)
        return 2
    except DBAPIError:
        print("Falha de banco na revisão.", file=sys.stderr)
        return 1
    except Exception:  # noqa: BLE001 — sem traceback: a mensagem pode citar célula do xlsx
        print("Erro ao ler ou aplicar o xlsx da revisão.", file=sys.stderr)
        return 2
    finally:
        try:
            with dono.begin() as conn:
                conn.execute(text("DELETE FROM sessoes WHERE token_hash = :h"), {"h": sessao})
        except Exception:  # noqa: BLE001 — não mascara o erro real; a sessão expira sozinha
            print("Aviso: sessão temporária não foi apagada.", file=sys.stderr)
        app_engine.dispose()
        dono.dispose()
    for linha, codigo in erros:
        print(f"linha {linha}: {codigo}")
    print(dict(sorted(contagem.items())))
    print(
        f"Aguardam a próxima importação: {contagem['aguarda_importar']}"
        " (trocar CNPJ / nova versão do duplicado: rode base-corretores importar de novo)"
    )
    return 1 if erros else 0  # linha recusada: o commit por linha ficou, mas o script precisa saber


# dado real fica fora do repositório e dos worktrees; CRM_DADOS_REAIS troca a pasta
DADOS_REAIS = Path(
    os.environ.get("CRM_DADOS_REAIS") or Path.home() / "dados" / "ops-base-dados" / "dados-reais"
)
RELATORIOS = DADOS_REAIS / "relatorios"
RELATORIOS_TIPOS: dict[str, tuple[Callable[[Connection, UUID, Path], None], str]] = {
    "carga": (relatorios.gerar_carga_xlsx, "relatorio_carga"),
    "conferencia": (relatorios.gerar_conferencia_xlsx, "conferencia_base"),
    "base-digital": (relatorios.gerar_base_digital_xlsx, "base_digital"),
    "regras": (relatorios.gerar_regras_xlsx, "conferencia_regras"),
}
CACHE_CNPJ = DADOS_REAIS / "cache_cnpj"
CACHE_SUSEP = DADOS_REAIS / "cache_susep"

ROTINAS = {
    "limpar-previas-metas": (
        "metas_limpar_previas",
        "Prévias removidas",
        "limpa prévias vencidas de metas",
    ),
    "expurgar-2fa": (
        "auth_2fa_expurgar",
        "Registros de 2FA expurgados",
        "apaga desafios vencidos e falhas de 2FA fora da janela de bloqueio",
    ),
    "anonimizar-corretores": (
        "corretores_anonimizar_vencidos",
        "Corretores anonimizados",
        "anonimiza corretores com retenção vencida (LGPD)",
    ),
    "anonimizar-producao": (
        "producao_anonimizar_vencidos",
        "Parcelas anonimizadas",
        "anula o segurado de parcelas com retenção vencida (LGPD)",
    ),
    "anonimizar-ponto": (
        "ponto_anonimizar_vencidos",
        "Registros de ponto anonimizados",
        "consolida o banco e anonimiza ponto com competência fechada há 5 anos (spec 021c)",
    ),
    "limpar-previas-producao": (
        "producao_limpar_previas",
        "Prévias limpas",
        "descarta prévias de produção expiradas e apaga suas linhas",
    ),
    "expurgar-auditoria": (
        "auditoria_expurgar",
        "Registros de auditoria expurgados",
        "apaga auditorias com mais de 5 anos (todas as tabelas auditoria_*)",
    ),
    "expurgar-fila-revisao": (
        "fila_revisao_expurgar",
        "Itens da fila de revisão expurgados",
        "retenção da fila de revisão: desfazer 90 dias, payload 2 anos, aberto sem corretor 1 ano",
    ),
}


def _passo(valor: str) -> str:
    if not re.fullmatch(r"[a-z0-9_]{1,40}", valor):
        raise argparse.ArgumentTypeError("passo inválido")
    return valor


def _codigo_motivo(valor: str) -> str:
    if not re.fullmatch(r"[a-z0-9_.]{1,60}", valor):
        raise argparse.ArgumentTypeError("motivo inválido")
    return valor


def baixar_documentos_legados_cli(limite: int, pausa: float, *, navegador: bool = False) -> int:
    engine = abrir_engine(get_settings().migration_database_url)
    if engine is None:
        print("Defina MIGRATION_DATABASE_URL (papel crm_owner).", file=sys.stderr)
        return 2
    try:
        with engine.connect() as conn:
            if conn.scalar(text("SELECT current_user")) != "crm_owner":
                print("O lote exige conexão como crm_owner.", file=sys.stderr)
                return 2
        if navegador:
            with drive_legados.cliente_drive_navegador() as drive:
                resultado = drive_legados.baixar_lote(engine, drive, limite, pausa)
        else:
            with httpx.Client(timeout=15) as http:
                conta_servico = drive_legados.cliente_drive(http)
                resultado = drive_legados.baixar_lote(engine, conta_servico, limite, pausa)
    except drive_legados.FalhaDrive as falha:
        print(falha, file=sys.stderr)
        return 2
    except drive_legados.DriveDesligado:
        print("drive_desligado", file=sys.stderr)
        return 2
    finally:
        engine.dispose()
    print(
        f"Baixados: {resultado.baixados}. Já existiam: {resultado.ja_existiam}. "
        f"Falhas: {len(resultado.falhas)}."
    )
    return int(bool(resultado.falhas))


def regioes_cobertura(tenant: UUID) -> int:
    """O dono abre a sessão temporária. As contagens usam crm_app sob RLS."""
    from app.db import tenant_session
    from app.producao import consultas as q
    from app.producao.regioes.calculo import FiltrosRegioes, carteira
    from app.producao.regioes.localizacao import endereco
    from app.producao.regioes.municipios import carregar_municipios, normalizar_cidade

    url = get_settings().migration_database_url
    if not url:
        return 2
    dono = create_engine(sqlalchemy_url(url), hide_parameters=True)
    token = secrets.token_bytes(32)
    try:
        with dono.begin() as conn:
            gestor = conn.execute(
                text("""
              INSERT INTO sessoes(token_hash,tenant_id,usuario_id)
              SELECT :h,tenant_id,id FROM usuarios WHERE tenant_id=:t AND papel='gestor'
                AND ativo AND NOT pendente AND NOT sistema AND senha_hash IS NOT NULL
              ORDER BY id LIMIT 1 RETURNING usuario_id
            """),
                {"h": token, "t": tenant},
            ).scalar_one_or_none()
        if gestor is None:
            print("É necessário um gestor ativo no tenant.", file=sys.stderr)
            return 2
        with tenant_session(tenant) as db:
            db.execute(text("SELECT set_config('app.sessao', :s, true)"), {"s": token.hex()})
            municipios = carregar_municipios(db)
            locais = [endereco(c) for c in carteira(db, None, FiltrosRegioes()).values()]
            no_es = sum(uf == "ES" for _, uf in locais)
            fora = sum(bool(uf) and uf != "ES" for _, uf in locais)
            casados = sum(
                uf == "ES" and normalizar_cidade(nome) in municipios for nome, uf in locais
            )
            ref = q.contexto(db, None, None)[0]
            livres = sum(k[0] is None for k in q.agrupar(q.pel(db, ref, "mes")))
            print(
                json.dumps(
                    dict(
                        total=len(locais),
                        no_es=no_es,
                        localizados=casados,
                        sem_municipio=len(locais) - fora - casados,
                        fora_es=fora,
                        nao_vinculados=livres,
                    )
                )
            )
        return 0
    finally:
        try:
            with dono.begin() as conn:
                conn.execute(text("DELETE FROM sessoes WHERE token_hash=:h"), {"h": token})
        finally:
            dono.dispose()


def localizar_corretoras(
    arquivo: Path, tenant: UUID | None, gravar: bool, so_pendentes: bool = False
) -> int:
    """Spec 049: só contagens na saída; erro nunca leva conteúdo do arquivo nem do banco."""
    from app.producao.regioes.localizacao import ArquivoInvalido, localizar, pendentes

    url = get_settings().migration_database_url
    if not url:
        print("Defina MIGRATION_DATABASE_URL (papel crm_owner).", file=sys.stderr)
        return 2
    dono = create_engine(sqlalchemy_url(url), hide_parameters=True)
    try:
        if tenant is None:
            with dono.connect() as conn:
                tenants = conn.execute(text("SELECT id FROM inquilinos LIMIT 2")).scalars().all()
            if len(tenants) != 1:
                print("Informe --tenant: o banco não tem um único inquilino.", file=sys.stderr)
                return 2
            tenant = tenants[0]
        if so_pendentes and not pendentes(dono, tenant):
            print("Posições do mapa em dia.")
            return 0
        print(json.dumps(localizar(dono, tenant, arquivo, gravar)))
        return 0
    except ArquivoInvalido as erro:
        print(erro, file=sys.stderr)
    except (OSError, csv.Error):
        print("Não foi possível ler o arquivo.", file=sys.stderr)
    except DBAPIError:
        print("Falha de banco na localização.", file=sys.stderr)
    finally:
        dono.dispose()
    return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    comandos = parser.add_subparsers(dest="comando", required=True)
    gestor = comandos.add_parser("criar-gestor", help="cria o primeiro gestor (uma única vez)")
    gestor.add_argument("--email", required=True)
    gestor.add_argument("--nome", required=True)
    reset2fa = comandos.add_parser("resetar-2fa", help="zera o 2FA (gestor único; operador)")
    reset2fa.add_argument("--email", required=True)
    politica = comandos.add_parser("mfa-exigido", help="liga/desliga o 2FA obrigatório (operador)")
    politica.add_argument("estado", choices=("on", "off"))
    politica.add_argument("--tenant", type=UUID)
    metas = comandos.add_parser(
        "metas-vincular-usuario", help="concede código comercial/editor de metas (operador)"
    )
    metas.add_argument("--email", required=True)
    metas.add_argument("--codigo")
    metas.add_argument("--comercial", choices=("on", "off"))
    metas.add_argument("--editor", choices=("on", "off"))
    legado = comandos.add_parser(
        "metas-importar-legado", help="importa o dump do Metas (ensaio por padrão; operador)"
    )
    legado.add_argument("dump", type=Path)
    legado.add_argument("--tenant", required=True, type=UUID)
    legado.add_argument("--aplicar", action="store_true")
    legado.add_argument("--detalhar", action="store_true")
    legado.add_argument(
        "--referencia", type=_horarios_referencia, default="08:00,12:00,13:00,18:00"
    )
    historica = comandos.add_parser(
        "metas-conta-historica", help="conta histórica inativa para ator do legado (operador)"
    )
    historica.add_argument("--tenant", required=True, type=UUID)
    historica.add_argument("--codigo", required=True)
    historica.add_argument("--nome", required=True)
    sinc = comandos.add_parser(
        "metas-sincronizar-bradesco", help="reaplica o acumulado Bradesco da coleta (operador)"
    )
    sinc.add_argument("--tenant", required=True, type=UUID)
    comp_seg = comandos.add_parser(
        "producao-completar-segmentos",
        help="completa segmentos do grupo em BI antigos e reprocessa leituras pendentes (operador)",
    )
    comp_seg.add_argument("--tenant", type=UUID)
    comp_seg.add_argument("--dry-run", action="store_true")
    vinc = comandos.add_parser(
        "metas-vinculo-bradesco", help="define o titular do acumulado da coleta (operador)"
    )
    vinc.add_argument("--tenant", required=True, type=UUID)
    vinc.add_argument("--email", required=True)
    vinc.add_argument("--automatico", choices=("on", "off"))
    senha = comandos.add_parser("redefinir-senha", help="troca a senha de um usuário (operador)")
    senha.add_argument("--email", required=True)
    importar = comandos.add_parser("importar-producao", help="publica um arquivo de produção")
    importar.add_argument("arquivo", type=Path)
    importar.add_argument("--tenant", required=True, type=UUID)
    importar.add_argument("--referencia", type=date.fromisoformat)
    modo = importar.add_mutually_exclusive_group()
    modo.add_argument("--forcar-motivo")
    modo.add_argument("--automatico", action="store_true")
    youse = comandos.add_parser("importar-youse", help="importa um pacote do coletor da Youse")
    youse.add_argument("arquivo", type=Path)
    youse.add_argument("--tenant", required=True, type=UUID)
    youse_arq = comandos.add_parser(
        "youse-arquivo-gravar",
        help="grava totais mensais históricos da Youse vindos de arquivo (spec 055)",
    )
    youse_arq.add_argument("arquivo", type=Path)
    youse_arq.add_argument("--tenant", required=True)
    youse_arq.add_argument("--dry-run", action="store_true", help="confere e imprime, sem gravar")
    suhai = comandos.add_parser(
        "suhai-gravar", help="grava um pacote da produção da Suhai (spec 061)"
    )
    suhai.add_argument("arquivo", type=Path)
    suhai.add_argument("--tenant", required=True)
    suhai.add_argument("--dry-run", action="store_true", help="confere e conta, sem gravar")
    ezze = comandos.add_parser("ezze-gravar", help="grava um pacote da produção da Ezze (spec 060)")
    origem = ezze.add_mutually_exclusive_group(required=True)
    origem.add_argument("arquivo", type=Path, nargs="?")
    origem.add_argument("--rodada", action="store_true", help="o pacote da rodada agendada")
    ezze.add_argument("--tenant", required=True)
    ezze.add_argument("--conhecidas", type=Path, default=CONHECIDAS, help="arquivo para o leitor")
    ezze.add_argument("--dry-run", action="store_true", help="confere e conta, sem gravar")
    ezze.add_argument("--historico", action="store_true", help="carga antiga: período livre")
    cotador = comandos.add_parser(
        "ezze-cotador-gravar", help="grava as apólices do Cotador Auto da Ezze (spec 060)"
    )
    cotador.add_argument("arquivo", type=Path)
    cotador.add_argument("--tenant", required=True)
    cotador.add_argument(
        "--fora",
        action="append",
        default=[],
        metavar="NUM=motivo",
        help="apólice que não entra na produção; pode repetir",
    )
    cotador.add_argument(
        "--corretora-do-cotador",
        action="append",
        default=[],
        metavar="NUM=motivo",
        help="apólice em que vale a corretora do Cotador, não a do Portal; pode repetir",
    )
    cotador.add_argument("--dry-run", action="store_true", help="mostra os totais, sem gravar")
    consulta = comandos.add_parser(
        "bradesco-consulta-gravar", help="grava um mês da Consulta Expressa (spec 067)"
    )
    consulta.add_argument("arquivo", type=Path)
    consulta.add_argument("--tenant", required=True)
    consulta.add_argument("--de", type=date.fromisoformat, required=True, help="início lido")
    consulta.add_argument("--ate", type=date.fromisoformat, required=True, help="fim lido")
    consulta.add_argument("--fora", action="append", default=[], help="código que não conta")
    consulta.add_argument("--dry-run", action="store_true", help="confere e soma, sem gravar")
    consulta.add_argument(
        "--mais",
        action="append",
        nargs=3,
        default=[],
        metavar=("ARQUIVO", "DE", "ATE"),
        help="outra página do mesmo mês (repetível)",
    )
    coleta_youse = comandos.add_parser(
        "youse-coleta", help="coleta a produção da Youse no Chrome dos robôs (spec 059)"
    )
    coleta_youse.add_argument("--tenant", required=True)
    coleta_youse.add_argument("--dry-run", action="store_true", help="coleta e confere, sem gravar")
    alertas = comandos.add_parser("alertas-gerar", help="recalcula alertas comerciais")
    alertas.add_argument("--tenant", required=True, type=UUID)
    alertas.add_argument("--competencia", metavar="AAAA-MM")
    resumo = comandos.add_parser("resumo-diario", help="envia o resumo diário ao gestor")
    resumo.add_argument("--tenant", type=UUID, help="padrão: o único inquilino do banco")
    resumo.add_argument("--dry-run", action="store_true")
    iniciar = comandos.add_parser("coleta-iniciar", help="assume um pedido de coleta Bradesco")
    iniciar.add_argument("--tenant", required=True, type=UUID)
    iniciar.add_argument("--agenda", action="store_true")
    manutencao = comandos.add_parser(
        "coleta-manutencao", help="registra o portal do Bradesco em manutenção"
    )
    manutencao.add_argument("--tenant", required=True, type=UUID)
    manutencao.add_argument("--ate", type=date.fromisoformat, help="fim anunciado (AAAA-MM-DD)")
    finalizar = comandos.add_parser("coleta-finalizar", help="registra o resultado da coleta")
    finalizar.add_argument("--tenant", required=True, type=UUID)
    finalizar.add_argument("--id", required=True, type=UUID)
    finalizar.add_argument(
        "--situacao",
        required=True,
        choices=("concluida", "parcial", "precisa_login", "manutencao", "erro"),
    )
    finalizar.add_argument(
        "--codigo", choices=[c for c, v in CATALOGO.items() if v.robo == "bradesco"]
    )
    finalizar.add_argument("--passo", type=_passo, default="coletor")
    finalizar.add_argument("--pagina", type=Path, help="HTML da aba que falhou (diagnóstico IA)")
    finalizar.add_argument(
        "--tentativas", type=int, choices=range(101), metavar="N", help="maior nº de tentativas"
    )
    comandos.add_parser("telegram-teste", help="manda uma mensagem de teste no Telegram")
    catalogo = comandos.add_parser("catalogo", help="consulta a orientação para um código")
    catalogo.add_argument("codigo", choices=CATALOGO)
    batimento = comandos.add_parser("robo-bater", help="registra o fim de um ciclo do timer")
    batimento.add_argument("robo", choices=["bradesco", "backup", "expurgo"])
    batimento.add_argument("--etapa", choices=["sessao"], help="keep-alive do Bradesco")
    batimento.add_argument(
        "resultado", choices=["ok", "erro", *(c for c in CATALOGO if "." not in c)]
    )
    rodada = comandos.add_parser("robo-rodada", help="registra uma rodada no histórico (spec 031)")
    rodada.add_argument("robo", choices=["bradesco", "backup", "canario"])
    rodada.add_argument("resultado", choices=["ok", "parcial", "erro"])
    rodada.add_argument("--tenant", type=UUID, help="sem ele a rodada é global e vai sem print")
    rodada.add_argument("--iniciada", required=True, type=int, help="início (epoch em segundos)")
    rodada.add_argument("--resumo", required=True, help="contagens e passos, sem dado pessoal")
    rodada.add_argument("--motivo", type=_codigo_motivo, help="código do motivo (sem ok)")
    rodada.add_argument("--print", dest="prints", action="append", type=Path, default=[])
    rodada.add_argument(
        "--detalhe", action="append", default=[], metavar="CHAVE=N", help="contagem (repetível)"
    )
    finalizar.add_argument("--resumo", required=True, type=Path)
    for nome, (_, _, ajuda) in ROTINAS.items():
        comandos.add_parser(nome, help=ajuda)
    base = comandos.add_parser("base-corretores", help="base de corretores (spec 011)")
    base_acoes = base.add_subparsers(dest="acao", required=True)
    carga = base_acoes.add_parser("importar", help="carga idempotente do xlsx da planilha")
    carga.add_argument("arquivo", type=Path)
    carga.add_argument("--tenant", required=True, type=UUID)
    carga.add_argument("--data-carga", type=date.fromisoformat)
    rec = base_acoes.add_parser("enriquecer-receita", help="consulta CNPJ na Receita (cache)")
    rec.add_argument("--tenant", required=True, type=UUID)
    rec.add_argument("--renovar", action="store_true", help="ignora o cache existente")
    rec.add_argument("--cache", type=Path, default=CACHE_CNPJ)
    sus = base_acoes.add_parser("cruzar-susep", help="cruza com a consulta pública da SUSEP")
    sus.add_argument("--tenant", required=True, type=UUID)
    sus.add_argument("--renovar", action="store_true", help="ignora o cache existente")
    sus.add_argument("--cache", type=Path, default=CACHE_SUSEP)
    cru = base_acoes.add_parser("cruzar", help="cruza a lista de uma seguradora com a base")
    cru.add_argument("seguradora", choices=sorted(ADAPTERS))
    cru.add_argument("arquivo", type=Path)
    cru.add_argument("--tenant", required=True, type=UUID)
    cru.add_argument("--parcial", action="store_true", help="ausência vira conferir no portal")
    cru.add_argument("--saida", type=Path)
    cru.add_argument("--sem-resolver", action="store_true", help="não resolve CNPJ pelo nome")
    cru.add_argument(
        "--data-lista",
        type=date.fromisoformat,
        help="AAAA-MM-DD: data da lista (padrão: data de modificação do arquivo)",
    )
    rel = base_acoes.add_parser("relatorio", help="gera relatório xlsx a partir do banco")
    rel.add_argument("tipo", choices=sorted(RELATORIOS_TIPOS))
    rel.add_argument("--tenant", required=True, type=UUID)
    rel.add_argument("--saida", type=Path)
    ger = base_acoes.add_parser("gerar-revisao", help="xlsx com os itens abertos da revisão")
    ger.add_argument("--tenant", required=True, type=UUID)
    ger.add_argument("--saida", type=Path)
    exp = base_acoes.add_parser("exportar-prototipo", help="gera o dados.js dos protótipos")
    exp.add_argument("--tenant", required=True, type=UUID)
    exp.add_argument("--saida", required=True, type=Path)
    apl = base_acoes.add_parser("aplicar-revisao", help="aplica a coluna DECISAO (só gestor)")
    apl.add_argument("arquivo", type=Path)
    apl.add_argument("--tenant", required=True, type=UUID)
    apl.add_argument("--gestor", required=True, help="e-mail do gestor que decide")
    ado = base_acoes.add_parser("adotar-receita", help="Q26: adota os dados da Receita (ATIVA)")
    ado.add_argument("--tenant", required=True, type=UUID)
    reg = base_acoes.add_parser("aplicar-regras", help="Q14/Q27/Q31: fecha fila e ajusta etapa")
    reg.add_argument("--tenant", required=True, type=UUID)
    fec = base_acoes.add_parser(
        "fechar-ausentes", help="Q38: Cadastrado ausente da lista = Sem cadastro"
    )
    fec.add_argument("--tenant", required=True, type=UUID)
    fec.add_argument("--seguradoras", required=True, help="códigos separados por vírgula")
    corrigir = comandos.add_parser(
        "corrigir-susep-uuid", help="troca o UUID interno da SUSEP pelo número (padrão: ensaio)"
    )
    corrigir.add_argument("--tenant", required=True, type=UUID)
    corrigir.add_argument("--aplicar", action="store_true", help="grava (sem isso, só conta)")
    legados = comandos.add_parser("documentos-legados")
    acoes_legados = legados.add_subparsers(dest="acao", required=True)
    baixar_legados = acoes_legados.add_parser("baixar", help="baixa documentos pendentes do Drive")
    baixar_legados.add_argument("--navegador", action="store_true", help="usa a sessão do Chrome")
    baixar_legados.add_argument("--limite", type=int, default=100)
    baixar_legados.add_argument("--pausa", type=float, default=1, help="segundos entre arquivos")
    listas_parser = comandos.add_parser("listas", help="coleta e cruza listas dos portais")
    # MAPFRE só pela leitura-portais: o `cruzar` do CSV dela exige código
    listas_parser.add_argument("seguradora", choices=sorted(set(listas.LEITORES) - {"mapfre"}))
    listas_parser.add_argument("--tenant", required=True)
    listas_parser.add_argument("--dry-run", action="store_true")

    leitura = comandos.add_parser(
        "leitura-portais", help="leitura automática dos portais para a base (spec 043)"
    )
    leitura.add_argument("--tenant", required=True)
    leitura.add_argument(
        "--seguradora", action="append", choices=leitura_portal.SEGURADORAS, dest="seguradoras"
    )
    leitura.add_argument("--dry-run", action="store_true")

    vistoria = comandos.add_parser("vistoria", help="confere cadastros pendentes no portal")
    vistoria.add_argument("seguradora", choices=("youse",))
    vistoria.add_argument("--tenant", required=True)
    vistoria.add_argument("--dry-run", action="store_true")
    vistoria.add_argument("--limite", type=int)
    vistoria.add_argument("--pausa", type=float, default=2)
    cadastros = comandos.add_parser("cadastros")
    acoes_cadastro = cadastros.add_subparsers(dest="acao", required=True)
    historico = acoes_cadastro.add_parser("importar-historico")
    historico.add_argument("--tenant", required=True)
    historico.add_argument("--forms", required=True, type=Path)
    historico.add_argument("--mapa", required=True, type=Path)
    historico.add_argument("--relatorio", required=True, type=Path)
    historico.add_argument("--dry-run", action="store_true")
    conciliar = acoes_cadastro.add_parser(
        "conciliar-base", help="fecha os pares abertos que a base de corretores já resolve"
    )
    conciliar.add_argument("--tenant", required=True)
    conciliar.add_argument("--dry-run", action="store_true")
    vincular_corretor = comandos.add_parser(
        "cadastros-vincular-corretor",
        help="preenche corretor_id em pedidos importados sem vínculo pelo CNPJ (operador)",
    )
    vincular_corretor.add_argument("--tenant", required=True)
    vincular_corretor.add_argument("--dry-run", action="store_true")
    revinculo = comandos.add_parser(
        "producao-revincular", help="reaplica o casamento do Bradesco às importações ativas"
    )
    revinculo.add_argument("--tenant", required=True, type=UUID)
    revinculo.add_argument("--arquivo", type=Path)
    revinculo.add_argument("--dry-run", action="store_true")
    cobertura = comandos.add_parser("regioes-cobertura")
    cobertura.add_argument("--tenant", required=True, type=UUID)
    localizacao = comandos.add_parser(
        "localizar-corretoras", help="posição das corretoras pelo CNEFE do IBGE (spec 049)"
    )
    localizacao.add_argument("--arquivo", required=True, type=Path)
    localizacao.add_argument("--tenant", type=UUID)
    localizacao.add_argument("--gravar", action="store_true")
    args = parser.parse_args(argv)
    if args.comando == "localizar-corretoras":
        return localizar_corretoras(args.arquivo, args.tenant, args.gravar)
    if args.comando == "regioes-cobertura":
        return regioes_cobertura(args.tenant)
    if args.comando == "resumo-diario":
        from app.robos.resumo_diario import enviar_resumo

        config = get_settings()
        if not (config.database_url and config.migration_database_url):
            print("Defina DATABASE_URL e MIGRATION_DATABASE_URL.", file=sys.stderr)
            return 2
        aplicacao = make_app_engine(config.database_url, pool_size=1, max_overflow=0)
        operador = create_engine(
            sqlalchemy_url(config.migration_database_url), hide_parameters=True
        )
        try:
            tenant = args.tenant
            if tenant is None:
                with operador.connect() as conn:
                    tenants = (
                        conn.execute(text("SELECT id FROM inquilinos LIMIT 2")).scalars().all()
                    )
                if len(tenants) != 1:
                    print("Informe --tenant: o banco não tem um único inquilino.", file=sys.stderr)
                    return 2
                tenant = tenants[0]
            return enviar_resumo(aplicacao, operador, tenant, dry_run=args.dry_run)
        finally:
            aplicacao.dispose()
            operador.dispose()
    if args.comando == "telegram-teste":
        from app.robos.avisos import testar

        return testar()
    if args.comando == "producao-revincular":
        return revincular(
            get_settings().migration_database_url, args.tenant, args.arquivo, args.dry_run
        )
    if args.comando == "catalogo":
        item = CATALOGO[args.codigo]
        print(item.titulo, item.o_que_aconteceu, item.como_corrigir, sep="\n")
        return 0
    if args.comando == "robo-bater":
        if args.etapa and args.robo != "bradesco":
            batimento.error("--etapa sessao só vale para o bradesco")
        url = get_settings().migration_database_url
        if not url:
            return 2
        engine = create_engine(sqlalchemy_url(url), hide_parameters=True)
        try:
            timer = f"crm-{args.robo}-{args.etapa}" if args.etapa else f"crm-{args.robo}"
            proxima = proxima_do_timer(f"{timer}.timer")
            bater(engine, args.robo, args.resultado, proxima, args.etapa or "ciclo")
        finally:
            engine.dispose()
        return 0
    if args.comando == "robo-rodada":
        from app.robos.historico import registrar_rodada

        try:
            detalhe = {c: int(v) for c, v in (d.split("=", 1) for d in args.detalhe)}
        except ValueError:
            rodada.error("--detalhe espera CHAVE=N")
        url = get_settings().migration_database_url
        if not url:
            return 2
        engine = create_engine(sqlalchemy_url(url), hide_parameters=True)
        try:
            registrar_rodada(
                engine,
                args.robo,
                datetime.fromtimestamp(args.iniciada, UTC),
                args.resultado,
                args.resumo,
                args.motivo,
                detalhe,
                args.prints,
                tenant=args.tenant,
            )
        finally:
            engine.dispose()
        return 0
    if args.comando == "listas":
        return listas.listas_cli(
            get_settings().migration_database_url,
            args.seguradora,
            args.tenant,
            args.dry_run,
            lambda seg, arq, tenant: cruzar_cli(
                seg, arq, tenant, parcial=False, saida=None, coleta_portal=True
            ),
        )
    if args.comando == "leitura-portais":
        from app.cadastros.leitura_portais import leitura_portais_cli

        return leitura_portais_cli(
            get_settings().migration_database_url, args.tenant, args.seguradoras, args.dry_run
        )
    if args.comando == "vistoria":
        if (
            (args.limite is not None and args.limite < 1)
            or not math.isfinite(args.pausa)
            or args.pausa < 0
        ):
            vistoria.error("--limite deve ser positivo e --pausa deve ser finita e não negativa")
        return vistoria_cli(
            get_settings().migration_database_url,
            args.seguradora,
            args.tenant,
            args.dry_run,
            args.limite,
            args.pausa,
        )
    if args.comando == "documentos-legados":
        if args.limite < 1 or not math.isfinite(args.pausa) or args.pausa < 0:
            parser.error("--limite deve ser positivo e --pausa deve ser finita e não negativa")
        return baixar_documentos_legados_cli(args.limite, args.pausa, navegador=args.navegador)
    if args.comando == "cadastros-vincular-corretor":
        return vincular_corretor_cli(
            get_settings().migration_database_url, args.tenant, args.dry_run
        )
    if args.comando == "cadastros" and args.acao == "conciliar-base":
        return conciliar_base(get_settings().migration_database_url, args.tenant, args.dry_run)
    if args.comando == "cadastros":
        return importar_historico(
            get_settings().migration_database_url,
            args.tenant,
            args.forms,
            args.mapa,
            args.relatorio,
            args.dry_run,
        )
    if args.comando == "base-corretores" and args.acao == "aplicar-regras":
        return aplicar_regras_cli(args.tenant)
    if args.comando == "base-corretores" and args.acao == "fechar-ausentes":
        return fechar_ausentes_cli(args.tenant, [s.strip() for s in args.seguradoras.split(",")])
    if args.comando == "base-corretores" and args.acao == "adotar-receita":
        return adotar_receita_cli(args.tenant)
    if args.comando == "base-corretores" and args.acao == "exportar-prototipo":
        return exportar_prototipo_cli(args.tenant, args.saida)
    if args.comando == "base-corretores" and args.acao == "gerar-revisao":
        return gerar_revisao_cli(args.tenant, args.saida)
    if args.comando == "base-corretores" and args.acao == "aplicar-revisao":
        return aplicar_revisao_cli(args.arquivo, args.tenant, args.gestor)
    if args.comando == "base-corretores" and args.acao == "cruzar":
        return cruzar_cli(
            args.seguradora,
            args.arquivo,
            args.tenant,
            args.parcial,
            args.saida,
            not args.sem_resolver,
            args.data_lista,
        )
    if args.comando == "base-corretores" and args.acao == "relatorio":
        return relatorio_cli(args.tipo, args.tenant, args.saida)
    if args.comando == "base-corretores" and args.acao == "enriquecer-receita":
        return enriquecer_receita(args.tenant, args.cache, args.renovar)
    if args.comando == "corrigir-susep-uuid":
        return corrigir_susep_uuid_cli(args.tenant, args.aplicar)
    if args.comando == "base-corretores" and args.acao == "cruzar-susep":
        return cruzar_susep_cli(args.tenant, args.cache, args.renovar)
    if args.comando == "base-corretores":
        return importar_base_corretores(args.arquivo, args.tenant, args.data_carga)
    if args.comando == "importar-producao":
        if args.forcar_motivo is not None and len(args.forcar_motivo) > 1000:
            importar.error("motivo deve ter no máximo 1000 caracteres")
        if args.automatico and args.referencia is None:
            importar.error("--automatico exige --referencia")
        return importar_producao(
            args.arquivo, args.tenant, args.referencia, args.forcar_motivo, args.automatico
        )
    if args.comando == "importar-youse":
        return importar_youse(args.arquivo, args.tenant)
    if args.comando == "youse-arquivo-gravar":
        return youse_arquivo_gravar_cli(
            get_settings().migration_database_url, args.arquivo, args.tenant, args.dry_run
        )
    if args.comando == "bradesco-consulta-gravar":
        return bradesco_consulta_gravar_cli(
            get_settings().migration_database_url,
            args.arquivo,
            args.tenant,
            args.de,
            args.ate,
            args.fora,
            args.dry_run,
            args.mais,
        )
    if args.comando == "suhai-gravar":
        return suhai_gravar_cli(
            get_settings().migration_database_url, args.arquivo, args.tenant, args.dry_run
        )
    if args.comando == "ezze-gravar":
        return ezze_gravar_cli(
            get_settings().migration_database_url,
            args.arquivo,
            args.tenant,
            args.conhecidas,
            args.dry_run,
            args.historico,
        )
    if args.comando == "ezze-cotador-gravar":
        return ezze_cotador_gravar_cli(
            get_settings().migration_database_url,
            args.arquivo,
            args.tenant,
            args.fora,
            args.corretora_do_cotador,
            args.dry_run,
        )
    if args.comando == "youse-coleta":
        return youse_coleta_cli(get_settings().migration_database_url, args.tenant, args.dry_run)
    if args.comando == "alertas-gerar":
        try:
            competencia = date.fromisoformat(f"{args.competencia}-01") if args.competencia else None
        except ValueError:
            alertas.error("--competencia deve ter o formato AAAA-MM")
        return alertas_gerar(args.tenant, competencia)
    if args.comando == "coleta-iniciar":
        return coleta_cli(args.tenant, args.agenda)
    if args.comando == "coleta-manutencao":
        return coleta_manutencao(args.tenant, args.ate)
    if args.comando == "coleta-finalizar":
        return coleta_cli(
            args.tenant,
            finalizar=(args.id, args.situacao, args.resumo),
            codigo_erro=args.codigo,
            pagina=(args.passo, args.pagina) if args.pagina else None,
            tentativas=args.tentativas,
        )
    if args.comando == "resetar-2fa":
        return resetar_2fa(args.email)
    if args.comando == "mfa-exigido":
        return mfa_exigido(args.estado, args.tenant)
    if args.comando == "redefinir-senha":
        return redefinir_senha(args.email)
    if args.comando == "metas-importar-legado":
        return metas_importar_legado(
            args.dump, args.tenant, args.aplicar, args.detalhar, args.referencia
        )
    if args.comando == "metas-sincronizar-bradesco":
        return metas_sincronizar_bradesco(args.tenant)
    if args.comando == "producao-completar-segmentos":
        return producao_completar_segmentos(args.tenant, args.dry_run)
    if args.comando == "metas-vinculo-bradesco":
        return metas_vinculo_bradesco(
            args.tenant, args.email, None if args.automatico is None else args.automatico == "on"
        )
    if args.comando == "metas-conta-historica":
        return metas_conta_historica(args.tenant, args.codigo, args.nome)
    if args.comando == "metas-vincular-usuario":
        if args.codigo is None and args.comercial is None and args.editor is None:
            metas.error("informe --codigo, --comercial ou --editor")
        return metas_vincular_usuario(
            args.email,
            args.codigo,
            None if args.comercial is None else args.comercial == "on",
            None if args.editor is None else args.editor == "on",
        )
    if args.comando in ROTINAS:
        funcao, rotulo, _ = ROTINAS[args.comando]
        return rotina_do_dono(funcao, rotulo)
    return criar_gestor(args.email, args.nome)


def executar(argv: list[str] | None = None) -> int:
    """Mesma política de log da API; falha inesperada sai só como classe/SQLSTATE/frames no
    stderr (JSON), sem a mensagem do driver nem o SQL."""
    configurar_logs(get_settings().app_env)
    try:
        return main(argv)
    except Exception:
        logging.getLogger("app.cli").exception("Falha no comando")
        return 1


if __name__ == "__main__":
    sys.exit(executar())
