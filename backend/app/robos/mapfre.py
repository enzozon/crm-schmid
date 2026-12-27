"""uv run python -m app.robos.mapfre [--uma-vez] [--intervalo S]  (spec 025)

Worker do robô MAPFRE, no padrão da Excelsior (mesma fila robo_execucoes, lease e prévia com
hash), em processo próprio. Operador (crm_owner, MIGRATION_DATABASE_URL).

1. preparar: lê o snapshot, confere aceite, status, duplicidade e a config `mapfre`; lê os
   documentos do storage conferindo tamanho e SHA-256; monta a ficha XLSX, os 4 anexos e o
   e-mail; guarda os bytes dos anexos em $CRM_RAIZ/robo-anexos/<execução>/ (o envio usa
   exatamente esses bytes); fotografa o e-mail e a ficha; grava a prévia com o hash (24 h).
2. enviar (etapa 'finalizar', criada pela aprovação do gestor): recheca, remonta a prévia com o
   banco atual e os bytes guardados, cria o rascunho, grava a intenção em COMMIT próprio e só
   então envia o rascunho. Message-ID fixo por execução. Uma tentativa só.
3. reconciliar: envio_indeterminado procura o Message-ID em Enviados em 1, 5 e 15 min; achou =
   enviado (robo_reconciliar_automatico). Nunca reenvia: o resto fica com o humano.

Diagnóstico: sem IA (não há página); o worker grava o JSON da spec 022 a partir do catálogo.
O log leva só ids, situação, motivo e tempos: nunca endereço, corpo, CPF ou anexo.
"""

import argparse
import hashlib
import json
import logging
import os
import shutil
import sys
import time
import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from functools import partial
from io import BytesIO
from pathlib import Path
from typing import Any

from pypdf import PdfWriter
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from app.publico.documentos import caminho_da_chave
from app.robos import batimento, configurar_logs, historico
from app.robos import excelsior as base
from app.robos import finalizar as fin
from app.robos import mapfre_email as me
from app.robos.campos import CampoComErro, diagnostico_campos
from app.robos.catalogo import CATALOGO
from app.robos.conexao import abrir_engine
from app.robos.previa import caminho_print, caminhos_prints, previa_sha256, raiz_estado
from app.robos.transporte import Transporte, TransporteErro, transporte_do_ambiente
from app.settings import get_settings

log = logging.getLogger(__name__)

SEGURADORA = "mapfre"
LEASE_PREPARAR_SEGUNDOS = 600
LEASE_ENVIO_SEGUNDOS = 600
VALIDADE_ANEXOS_SEGUNDOS = 24 * 3600
BUSCAS_MINUTOS = (1, 5, 15)
CAUSAS = {
    "transporte_auth": "login",
    "transporte_fora": "site_fora",
    "envio_sem_confirmacao": "site_fora",
}

Fotografar = Callable[[str], bytes]

# --- arquivos da execução ---


def raiz_anexos() -> Path:
    return raiz_estado() / "robo-anexos"


def pasta_anexos(execucao_id: uuid.UUID) -> Path:
    return raiz_anexos() / str(execucao_id)


def _gravar_privado(destino: Path, dados: bytes) -> None:
    """Pasta 700, arquivo 600: dados da corretora e da caixa."""
    destino.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    for nivel in (destino.parent.parent, destino.parent):
        nivel.chmod(0o700)
    destino.touch(mode=0o600)
    destino.write_bytes(dados)


def guardar_anexos(execucao_id: uuid.UUID, pacote: me.Pacote) -> None:
    for nome, _, dados in pacote.anexos:
        _gravar_privado(pasta_anexos(execucao_id) / nome, dados)


def ler_anexos_guardados(execucao_id: uuid.UUID) -> dict[str, bytes] | None:
    pasta = pasta_anexos(execucao_id)
    try:
        return {nome: (pasta / nome).read_bytes() for nome in me.ANEXOS}
    except OSError:
        return None


def limpar_anexos(agora: float | None = None) -> int:
    """Pastas com mais de 24 h (a prévia expirou); devolve quantas saíram."""
    raiz = raiz_anexos()
    if not raiz.is_dir():
        return 0
    limite = (agora if agora is not None else time.time()) - VALIDADE_ANEXOS_SEGUNDOS
    apagadas = 0
    for pasta in raiz.iterdir():
        if pasta.is_dir() and pasta.stat().st_mtime < limite:
            shutil.rmtree(pasta, ignore_errors=True)
            apagadas += 1
    return apagadas


def fotografar_html(conteudo: str) -> bytes:
    """PNG da página local no Chromium headless, com toda requisição de rede abortada."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        navegador = pw.chromium.launch(headless=True)
        try:
            contexto = navegador.new_context(
                viewport={"width": 900, "height": 700}, service_workers="block"
            )
            contexto.route("**/*", lambda route: route.abort())
            pagina = contexto.new_page()
            pagina.set_content(conteudo)
            return pagina.screenshot(full_page=True)
        finally:
            navegador.close()


def imagem_para_pdf(conteudo: bytes, mime: str) -> bytes:
    """JPG ou PNG em PDF de uma página, pelo Chromium do worker (sem dependência nova)."""
    import base64

    from playwright.sync_api import sync_playwright

    pagina_html = (
        "<!doctype html><style>@page{margin:0}body{margin:0}"
        "img{width:100%;height:auto;display:block}</style>"
        f"<img src='data:{mime};base64,{base64.b64encode(conteudo).decode()}'>"
    )
    with sync_playwright() as pw:
        navegador = pw.chromium.launch(headless=True)
        try:
            contexto = navegador.new_context(service_workers="block")
            contexto.route("**/*", lambda route: route.abort())
            pagina = contexto.new_page()
            pagina.set_content(pagina_html)
            return pagina.pdf(format="A4", print_background=True)
        finally:
            navegador.close()


def guardar_prints(execucao_id: uuid.UUID, pacote: me.Pacote, fotografar: Fotografar) -> list[str]:
    nomes: list[str] = []
    for nome, conteudo in (("email", me.html_email(pacote)), ("ficha", me.html_ficha(pacote))):
        png = historico.capturar_png(partial(fotografar, conteudo))
        if png is None:
            continue
        try:
            _gravar_privado(caminho_print(execucao_id, len(nomes) + 1), png)
        except OSError as erro:
            log.warning("robô mapfre: print não salvo (%s)", type(erro).__name__)
            continue
        nomes.append(nome)
    return nomes


def modelo_ficha() -> bytes | None:
    """MAPFRE_FICHA_MODELO: caminho do modelo vazio (fora do repositório; D1)."""
    caminho = os.environ.get("MAPFRE_FICHA_MODELO")
    if not caminho:
        return None
    try:
        return Path(caminho).read_bytes()
    except OSError:
        raise base.Parada("revisao_manual", "config_incompleta") from None


# --- banco ---


def conferir_antes(
    snap: dict[str, Any], status: str, erros: list[base.Parada] | None = None
) -> None:
    if snap["par"]["seguradora"] != SEGURADORA:
        base.registrar_parada(erros, base.Parada("bloqueado", "seguradora_sem_robo"))
    if status != "pronto_para_envio":
        base.registrar_parada(erros, base.Parada("bloqueado", "status_invalido"))
    if not (snap.get("aceite") or {}).get("ciencia"):
        base.registrar_parada(erros, base.Parada("bloqueado", "sem_aceite"))
    if (snap.get("pedido") or {}).get("duplicado_de"):
        base.registrar_parada(erros, base.Parada("bloqueado", "duplicado"))
    try:
        me.conferir_fixos((snap.get("config") or {}).get("valores_fixos") or {})
    except me.Recusa as recusa:
        base.registrar_parada(erros, base.Parada("revisao_manual", recusa.motivo, recusa.campos))


def ler_documentos(engine: Engine, tenant: uuid.UUID, pedido: uuid.UUID) -> list[me.Documento]:
    """Documentos ok dos 3 tipos, do storage, conferidos contra o banco (tamanho e SHA-256)."""
    with Session(engine) as s:
        linhas = s.execute(
            text(
                "SELECT tipo, storage_chave, mime, tamanho, sha256 FROM pedido_documentos"
                " WHERE tenant_id = :t AND pedido_id = :p AND situacao = 'ok'"
                " AND tipo = ANY(:tipos) ORDER BY criado_em, id"
            ),
            {"t": tenant, "p": pedido, "tipos": list(me.DOCUMENTOS)},
        ).all()
    documentos = []
    for linha in linhas:
        try:
            conteudo = caminho_da_chave(linha.storage_chave).read_bytes()
        except (OSError, ValueError):
            raise base.Parada("revisao_manual", "documento_alterado") from None
        if len(conteudo) != linha.tamanho or hashlib.sha256(conteudo).digest() != bytes(
            linha.sha256
        ):
            raise base.Parada("revisao_manual", "documento_alterado")
        documentos.append(me.Documento(linha.tipo, linha.mime, conteudo))
    return documentos


def dados_sha256_atual(engine: Engine, execucao: base.Execucao) -> bytes:
    with Session(engine) as s:
        return bytes(
            s.execute(
                text("SELECT robo_dados_sha256(:t, :p)"),
                {"t": execucao.tenant_id, "p": execucao.par_id},
            ).scalar_one()
        )


def gravar_diagnostico(engine: Engine, execucao_id: uuid.UUID, motivo: str | None) -> None:
    """JSON da spec 022 montado pelo catálogo (sem IA)."""
    guia = CATALOGO.get(f"{SEGURADORA}.{motivo}") if motivo else None
    if guia is None:
        return
    diagnostico = {
        "causa": CAUSAS.get(str(motivo), "dado_invalido" if guia.tipo == "dado" else "outro"),
        "explicacao_pt": guia.o_que_aconteceu[:300],
        "seletor_sugerido": None,
        "confianca": 1,
    }
    with Session(engine) as s, s.begin():
        s.execute(
            text(
                "UPDATE robo_execucoes SET diagnostico = CAST(:d AS jsonb)"
                " WHERE id = :id AND diagnostico IS NULL"
            ),
            {"id": execucao_id, "d": json.dumps(diagnostico)},
        )


# --- preparar ---


def montar(
    snap: dict[str, Any],
    documentos: list[me.Documento],
    converter: Callable[[bytes, str], bytes] = imagem_para_pdf,
) -> me.Pacote:
    try:
        # config e sócio antes da ficha: o motivo certo, não "ficha_campo_ausente"
        me.conferir_fixos((snap.get("config") or {}).get("valores_fixos") or {})
        me._acesso(snap)
        anexos = me.montar_documentos(documentos, converter)
        ficha = me.gerar_ficha(me.linhas_ficha(snap), modelo_ficha())
        return me.montar_pacote(snap, anexos, ficha)
    except me.Recusa as recusa:
        raise base.Parada("revisao_manual", recusa.motivo, recusa.campos) from None


@batimento.durante("mapfre")
def preparar_um(
    engine: Engine,
    fotografar: Fotografar = fotografar_html,
    dono: uuid.UUID | None = None,
    converter: Callable[[bytes, str], bytes] = imagem_para_pdf,
) -> str | None:
    """Situação final, 'lease_perdida' ou None (fila vazia)."""
    dono = dono or uuid.uuid4()
    execucao = base.reivindicar(engine, dono, LEASE_PREPARAR_SEGUNDOS, seguradora=SEGURADORA)
    if execucao is None:
        return None
    inicio = datetime.now(UTC)
    passos = base.Cronometro()
    passos.append("snapshot")
    snap, dados_sha256, status = base.snapshot(engine, execucao)
    previa: list[dict[str, Any]] | None = None
    prints: list[str] = []
    campos_erro: list[CampoComErro] = []
    try:
        if base.canario_falhou(engine, execucao.tenant_id, SEGURADORA, so_fixtures=True):
            raise base.Parada("bloqueado", "canario_falhou")
        conferir_antes(snap, status)
        passos.append("documentos")
        documentos = ler_documentos(engine, execucao.tenant_id, snap["pedido"]["id"])
        passos.append("email")
        pacote = montar(snap, documentos, converter)
        guardar_anexos(execucao.id, pacote)
        passos.append("prints")
        prints = guardar_prints(execucao.id, pacote, fotografar)
        passos.append("recheque")
        if dados_sha256_atual(engine, execucao) != dados_sha256:
            raise base.Parada("revisao_manual", "dados_mudaram")
        previa, situacao, motivo = pacote.previa(), "previa_pronta", None
    except base.Parada as parada:
        situacao, motivo = parada.situacao, parada.motivo
        campos_erro = parada.campos_com_erro(SEGURADORA)
    except Exception as erro:  # noqa: BLE001 — preparar não envia nada; o motivo vai para a tela
        log.warning("robô mapfre %s: falha no preparo (%s)", execucao.id, type(erro).__name__)
        situacao, motivo = "revisao_manual", "tela"
    tempos = [{"tentativa": 1, "motivo": motivo, "passos": passos.tempos_ms(time.monotonic())}]
    ok = base.concluir(
        engine,
        execucao,
        dono,
        situacao,
        motivo,
        previa,
        dados_sha256 if previa else None,
        snap["config"]["versao"] if previa else None,
        prints,
        tempos,
        diagnostico=diagnostico_campos(SEGURADORA, motivo, campos_erro),
    )
    historico.registrar_execucao(
        engine,
        execucao.tenant_id,
        SEGURADORA,
        inicio,
        "prévia",
        situacao if ok else "lease_perdida",
        motivo if ok else None,
        campos_erro if ok else [],
        par_id=execucao.par_id,
        previa=caminhos_prints(execucao.id, prints) if ok else (),
    )
    if not ok:
        log.warning("robô mapfre %s: lease perdida, resultado descartado", execucao.id)
        return "lease_perdida"
    if previa is None:
        # só depois de gravado: com a lease perdida, outra tentativa pode estar usando a pasta
        shutil.rmtree(pasta_anexos(execucao.id), ignore_errors=True)
        gravar_diagnostico(engine, execucao.id, motivo)
    log.info("robô mapfre %s: %s%s", execucao.id, situacao, f" ({motivo})" if motivo else "")
    log.info("robô mapfre %s: tempos %s", execucao.id, json.dumps(tempos))
    return situacao


# --- enviar ---


def _gravar_rascunho(engine: Engine, execucao_id: uuid.UUID, rascunho: str | None) -> None:
    with Session(engine) as s, s.begin():
        s.execute(
            text("UPDATE robo_execucoes SET provedor_rascunho_id = :r WHERE id = :id"),
            {"id": execucao_id, "r": rascunho},
        )


def remontar(engine: Engine, execucao: fin.Finalizacao, snap: dict[str, Any]) -> me.Pacote:
    """A prévia de novo, com o banco atual e os bytes guardados no preparo aprovado."""
    guardados = ler_anexos_guardados(execucao.previa_execucao_id)
    if guardados is None:
        raise base.Parada("abortada", "previa_expirada")
    try:
        return me.montar_pacote(
            snap,
            {n: guardados[n] for n in me.ANEXOS[1:]},
            guardados[me.FICHA],
        )
    except me.Recusa as recusa:
        raise base.Parada("abortada", "hash_divergente", recusa.campos) from None


@batimento.durante("mapfre")
def enviar_um(engine: Engine, transporte: Transporte, dono: uuid.UUID | None = None) -> str | None:
    """Situação final, 'lease_perdida' ou None (nada aprovado na fila)."""
    dono = dono or uuid.uuid4()
    execucao = fin.reivindicar(engine, dono, LEASE_ENVIO_SEGUNDOS, seguradora=SEGURADORA)
    if execucao is None:
        return None
    inicio = datetime.now(UTC)
    situacao = _enviar(engine, transporte, dono, execucao)
    fin.registrar_rodada_envio(engine, execucao, SEGURADORA, inicio, situacao)
    if situacao not in fin.SEM_FALHA:
        motivo = _motivo(engine, execucao.id)
        gravar_diagnostico(engine, execucao.id, motivo)
    return situacao


def _motivo(engine: Engine, execucao_id: uuid.UUID) -> str | None:
    with Session(engine) as s:
        motivo: str | None = s.execute(
            text("SELECT motivo FROM robo_execucoes WHERE id = :id"), {"id": execucao_id}
        ).scalar_one()
    return motivo


def _enviar(
    engine: Engine, transporte: Transporte, dono: uuid.UUID, execucao: fin.Finalizacao
) -> str:
    motivo = fin.motivo_recusa(engine, execucao)
    if motivo is not None:
        return fin._fim_antes(engine, execucao, dono, "abortada", motivo)
    snap, dados_sha256, status = base.snapshot(
        engine, base.Execucao(execucao.id, execucao.tenant_id, execucao.par_id, dono)
    )
    mid = me.message_id(execucao.id)
    rascunho: str | None = None
    try:
        conferir_antes(snap, status)
        pacote = remontar(engine, execucao, snap)
        if previa_sha256(dados_sha256, pacote.previa()) != execucao.aprovada_hash:
            raise base.Parada("abortada", "hash_divergente")
        batimento.passo()
        if transporte.buscar_enviado(mid) is True:
            # já saiu (não deveria: o Message-ID é desta execução); nunca manda de novo
            fin.registrar_intencao(engine, execucao, dono, execucao.aprovada_hash)
            fin.concluir(engine, execucao, dono, mid)
            return "enviado"
        batimento.passo()
        rascunho = transporte.criar_rascunho(me.montar_mensagem(pacote, execucao.id))
        _gravar_rascunho(engine, execucao.id, rascunho)
        fin.registrar_intencao(engine, execucao, dono, execucao.aprovada_hash)
    except base.Parada as parada:
        _apagar(transporte, rascunho)
        situacao = (
            "abortada" if parada.situacao in ("bloqueado", "revisao_manual") else parada.situacao
        )
        return fin._fim_antes(
            engine, execucao, dono, situacao, parada.motivo, robo=SEGURADORA, parada=parada
        )
    except TransporteErro as erro:
        _apagar(transporte, rascunho)
        return fin._fim_antes(engine, execucao, dono, "abortada", erro.motivo)
    except Exception as erro:  # noqa: BLE001 — antes da intenção nada saiu
        log.warning("robô mapfre %s: falha antes do envio (%s)", execucao.id, type(erro).__name__)
        _apagar(transporte, rascunho)
        return fin._fim_antes(engine, execucao, dono, "abortada", "transporte_fora")
    # intenção gravada: daqui em diante, qualquer falha é envio_indeterminado
    try:
        transporte.enviar_rascunho(rascunho)
    except TransporteErro as erro:
        motivo = (
            "transporte_recusou" if erro.motivo == "transporte_recusou" else "envio_sem_confirmacao"
        )
        return fin._indeterminado(engine, execucao, motivo)
    except Exception as erro:  # noqa: BLE001
        log.warning("robô mapfre %s: envio sem confirmação (%s)", execucao.id, type(erro).__name__)
        return fin._indeterminado(engine, execucao, "envio_sem_confirmacao")
    try:
        fin.concluir(engine, execucao, dono, mid)
    except Exception as erro:  # noqa: BLE001 — já enviado: nunca reenviar nem derrubar o worker
        # lease perdida ou banco fora: a lease vence e o recuperador marca envio_indeterminado
        log.warning("robô mapfre %s: envio sem registro (%s)", execucao.id, type(erro).__name__)
        return "lease_perdida"
    shutil.rmtree(pasta_anexos(execucao.previa_execucao_id), ignore_errors=True)
    log.info("robô mapfre %s: enviado", execucao.id)
    return "enviado"


def _apagar(transporte: Transporte, rascunho: str | None) -> None:
    if rascunho is None:
        return
    try:
        transporte.apagar_rascunho(rascunho)
    except Exception as erro:  # noqa: BLE001 — sobra só um rascunho; a limpeza tenta de novo
        log.warning("robô mapfre: rascunho não apagado (%s)", type(erro).__name__)


# --- reconciliação e limpeza ---

_PARA_BUSCAR = """
    SELECT e.id, e.concluido_em, coalesce(jsonb_array_length(e.reconciliacao_busca), 0) AS feitas
      FROM robo_execucoes e
      JOIN pedido_seguradoras s ON (s.tenant_id, s.id) = (e.tenant_id, e.par_id)
     WHERE s.seguradora = 'mapfre' AND e.etapa = 'finalizar'
       AND e.situacao = 'envio_indeterminado' AND e.reconciliada_em IS NULL
       AND coalesce(jsonb_array_length(e.reconciliacao_busca), 0) < :max
"""


def reconciliar(engine: Engine, transporte: Transporte, agora: datetime | None = None) -> int:
    """Busca em Enviados no tempo de cada uma (1, 5 e 15 min); devolve quantas acharam."""
    with Session(engine) as s:
        pendentes = s.execute(text(_PARA_BUSCAR), {"max": len(BUSCAS_MINUTOS)}).all()
        agora = agora or s.execute(text("SELECT now()")).scalar_one()
    achadas = 0
    for linha in pendentes:
        if agora < linha.concluido_em + timedelta(minutes=BUSCAS_MINUTOS[linha.feitas]):
            continue
        mid = me.message_id(linha.id)
        achado = transporte.buscar_enviado(mid)
        with Session(engine) as s, s.begin():
            s.execute(
                text(
                    "UPDATE robo_execucoes SET reconciliacao_busca = coalesce(reconciliacao_busca,"
                    " '[]'::jsonb) || jsonb_build_array(jsonb_build_object('em', now(),"
                    " 'achado', CAST(:a AS boolean))) WHERE id = :id"
                ),
                {"id": linha.id, "a": achado},
            )
            if achado is True:
                s.execute(
                    text("SELECT robo_reconciliar_automatico(:id, :mid)"),
                    {"id": linha.id, "mid": mid},
                )
        if achado is True:
            achadas += 1
            log.info("robô mapfre %s: achado em Enviados, enviado", linha.id)
        else:
            log.warning("robô mapfre %s: busca em Enviados %s", linha.id, achado)
    return achadas


def limpar_rascunhos(engine: Engine, transporte: Transporte) -> int:
    """Rascunhos de envios parados antes da intenção (worker caído ou pausa): nada saiu."""
    with Session(engine) as s:
        sobras = s.execute(
            text(
                "SELECT id, provedor_rascunho_id FROM robo_execucoes"
                " WHERE etapa = 'finalizar' AND provedor_rascunho_id IS NOT NULL"
                " AND intencao_clique_em IS NULL"
                " AND situacao IN ('abortada', 'cancelada', 'pendente')"
            )
        ).all()
    for linha in sobras:
        _apagar(transporte, linha.provedor_rascunho_id)
        _gravar_rascunho(engine, linha.id, None)
    return len(sobras)


# --- canário (regra 10) ---

FICTICIO: dict[str, Any] = {
    "par": {"seguradora": SEGURADORA},
    "pedido": {
        "razao_social": "Corretora Canario Ficticia Ltda",
        "cnpj": "11444777000161",
        "susep": "CANARIO-0001",
        "cep": "01001000",
        "logradouro": "Rua Ficticia",
        "numero": "1",
        "bairro": "Centro",
        "cidade": "Cidade Ficticia",
        "uf": "ES",
        "email": "contato@exemplo.invalid",
        "telefone": "27900000000",
    },
    "bancario": {"banco_codigo": "341", "agencia": "0001", "conta": "12345", "digito": "6"},
    "socios": [
        {
            "responsavel": True,
            "nome": "Pessoa Ficticia",
            "cpf": "52998224725",
            "email": "pessoa@exemplo.invalid",
            "celular": "27900000001",
        }
    ],
    "config": {
        "valores_fixos": {
            "remetente": "remetente@exemplo.invalid",
            "destinatario": "cadastro@exemplo.invalid",
            "saudacao": "Bom dia!",
            "assunto": "Cadastro de corretora",
            "assessoria_nome": "Assessoria Ficticia",
            "assessoria_documento": "11444777000161",
            "agencia_cadastro": "0001",
            "descricao_solicitacao": "Cadastro de corretora",
            "deseja_email_contato": "Sim",
        }
    },
}


def pdf_ficticio() -> bytes:
    escritor = PdfWriter()
    escritor.add_blank_page(width=200, height=200)
    saida = BytesIO()
    escritor.write(saida)
    return saida.getvalue()


def verificar_canario(
    engine: Engine, transporte: Transporte, fotografar: Fotografar = fotografar_html
) -> tuple[int, bool]:
    """Autentica na caixa (sem enviar) e monta o e-mail e a ficha fictícios; grava por tenant."""
    erro: str | None = None
    try:
        transporte.autenticar()
        etapa1 = True
    except TransporteErro as falha:
        if falha.motivo == "transporte_desligado":
            # envio real ainda não homologado: sem canário, a aprovação fica bloqueada (nunca
            # rodou = não saudável), mas o preparo segue para o envio manual usar a prévia
            log.info("robô mapfre: canário pulado (transporte desligado)")
            return 0, True
        etapa1, erro = False, falha.motivo
    try:
        pdf = pdf_ficticio()
        docs = [me.Documento(t, me.PDF, pdf) for t in me.DOCUMENTOS]
        pacote = montar(FICTICIO, docs)
        fotografar(me.html_email(pacote))
        fixtures = True
    except Exception as falha:  # noqa: BLE001
        fixtures, erro = False, erro or type(falha).__name__
    situacao = "ok" if etapa1 and fixtures else "falha"
    with Session(engine) as s, s.begin():
        tenants = (
            s.execute(
                text("SELECT tenant_id FROM seguradora_config WHERE seguradora = :s"),
                {"s": SEGURADORA},
            )
            .scalars()
            .all()
        )
        for tenant in tenants:
            # Falha só da caixa impede aprovar o envio, mas preserva a fila de preparo.
            sql = (
                "INSERT INTO robo_canario_execucoes"
                " (tenant_id, seguradora, situacao, etapa1_ok, fixtures_ok, erro_resumo)"
                " VALUES (:t, :s, :sit, :e1, :fx, left(:erro, 200))"
                if fixtures and not etapa1
                else "SELECT robo_registrar_canario(:t, :s, :sit, :e1, :fx, '{}', :erro)"
            )
            s.execute(
                text(sql),
                {
                    "t": tenant,
                    "s": SEGURADORA,
                    "sit": situacao,
                    "e1": etapa1,
                    "fx": fixtures,
                    "erro": erro,
                },
            )
    log.info("robô mapfre: canário %s%s", situacao, f" ({erro})" if erro else "")
    return len(tenants), not tenants or situacao == "ok"


def main(argv: list[str] | None = None) -> int:
    configurar_logs()
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--uma-vez", action="store_true", help="esvazia a fila e sai")
    parser.add_argument("--intervalo", type=float, default=30.0)
    args = parser.parse_args(argv)
    settings = get_settings()
    engine = abrir_engine(settings.migration_database_url)
    if engine is None:
        print("Defina MIGRATION_DATABASE_URL (papel crm_owner).", file=sys.stderr)
        return 2
    from app.robos.batimento import bater
    from app.robos.canario import dia_util
    from app.robos.suhai import AgendaCanario

    transporte = transporte_do_ambiente(settings.app_env)
    try:
        ultima_batida = float("-inf")
        agenda = AgendaCanario()
        while True:
            try:
                if time.monotonic() - ultima_batida >= 60:
                    bater(engine, SEGURADORA, "ok")
                    limpar_anexos()
                    limpar_rascunhos(engine, transporte)
                    reconciliar(engine, transporte)
                    ultima_batida = time.monotonic()
                if agenda.devido(time.monotonic()) and dia_util(date.today()):
                    _, ok = verificar_canario(engine, transporte)
                    agenda.registrar(ok, time.monotonic(), date.today())
                preparado = preparar_um(engine)
                enviado = enviar_um(engine, transporte)
            except Exception as erro:  # noqa: BLE001 — banco ou rede fora: o worker espera e tenta de novo
                log.warning("robô mapfre: volta do laço falhou (%s)", type(erro).__name__)
                if args.uma_vez:
                    return 1
                time.sleep(args.intervalo)
                continue
            if preparado is not None or enviado is not None:
                continue
            if args.uma_vez:
                return 0
            time.sleep(args.intervalo)
    finally:
        engine.dispose()


if __name__ == "__main__":
    sys.exit(main())
