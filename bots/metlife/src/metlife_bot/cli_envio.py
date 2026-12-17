"""Comandos explícitos de envio e consulta; saída bruta apenas em arquivo privado."""

import json
from dataclasses import asdict

from metlife_bot.acompanhamento import acompanhar
from metlife_bot.assinaturas import ControleAssinaturas
from metlife_bot.diario import Diario
from metlife_bot.documentos import LeitorLocal, ManifestoDocumentos, RequisitosDocumentais
from metlife_bot.envio import enviar_documentos, preparar_lote
from metlife_bot.portal_documental import URL_REAL, PortalDocumental
from metlife_bot.provisionamento import salvar_rascunho

ACOES_ENVIO = ("preparar-envio-documentos", "enviar-documentos", "acompanhar")


def executar_envio(args, snapshot):
    if not args.diario or not args.diario.is_file():
        raise ValueError("diario_ausente")
    diario = Diario(args.diario)
    if args.acao == "acompanhar":
        if args.url_local and args.consulta_real_ativa:
            raise ValueError("modo_ambiguo")
        if not (args.url_local or args.consulta_real_ativa):
            raise ValueError("consulta_desligada")
        portal = PortalDocumental(
            args.url_local or URL_REAL, consulta_real_ativa=args.consulta_real_ativa
        )
        result = acompanhar(snapshot, diario, portal)
        if args.saida_acompanhamento:
            # Mesma gravação exclusiva de bytes privados usada para o rascunho local.
            salvar_rascunho(
                args.saida_acompanhamento,
                json.dumps(asdict(result), ensure_ascii=False).encode("utf-8"),
            )
        return {
            "situacao": "consulta_registrada",
            "consulta_id": result.id,
            "classificacao": result.classificacao,
            "consultado_em": result.consultado_em,
        }, 0
    if not (args.manifesto and args.requisitos and args.pasta_documentos):
        raise ValueError("configuracao_incompleta")
    manifesto = ManifestoDocumentos.model_validate_json(args.manifesto.read_text(encoding="utf-8"))
    requisitos = RequisitosDocumentais.model_validate_json(
        args.requisitos.read_text(encoding="utf-8")
    )
    leitor, controle = LeitorLocal(args.pasta_documentos), ControleAssinaturas(diario)
    if args.acao == "preparar-envio-documentos":
        lote = preparar_lote(snapshot, manifesto, requisitos, leitor, controle)
        return {
            "situacao": "lote_pronto",
            "hash": lote.hash,
            "quantidade_arquivos": len(lote.arquivos),
        }, 0
    if not (
        args.confirmar_envio_documentos
        and args.hash_aprovado
        and (args.url_local or args.envio_real_ativo)
    ):
        raise ValueError("envio_desligado")
    if args.url_local and args.envio_real_ativo:
        raise ValueError("modo_ambiguo")
    portal = PortalDocumental(args.url_local or URL_REAL, envio_real_ativo=args.envio_real_ativo)
    result = enviar_documentos(
        snapshot, manifesto, requisitos, leitor, controle, portal, args.hash_aprovado
    )
    return asdict(result), 0 if result.situacao == "confirmado" else 2
