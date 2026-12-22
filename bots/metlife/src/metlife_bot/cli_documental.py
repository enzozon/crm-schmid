"""Comandos locais de conferência humana, documentos e rascunho."""

import hashlib
from dataclasses import asdict
from pathlib import Path
from uuid import UUID

from metlife_bot.assinaturas import ControleAssinaturas
from metlife_bot.diario import Diario
from metlife_bot.documentos import (
    LeitorLocal,
    ManifestoDocumentos,
    RequisitosDocumentais,
    conferir_documentos,
)
from metlife_bot.provisionamento import criar_rascunho, salvar_rascunho

ACOES_DOCUMENTAIS = (
    "confirmar-assinaturas",
    "revogar-assinatura",
    "conferir-documentos",
    "rascunho-provisionamento",
)


def adicionar_argumentos(parser):
    parser.add_argument("--manifesto", type=Path)
    parser.add_argument("--requisitos", type=Path)
    parser.add_argument("--pasta-documentos", type=Path)
    parser.add_argument("--revisor-id")
    parser.add_argument("--signatarios", nargs="+")
    parser.add_argument("--confirmar-conferencia", action="store_true")
    parser.add_argument("--registro-assinatura")
    parser.add_argument("--remetente")
    parser.add_argument("--destinatario")
    parser.add_argument("--saida-eml", type=Path)


def executar_documental(args, snapshot):
    if not args.diario or not args.diario.is_file():
        raise ValueError("diario_ausente")
    diario = Diario(args.diario)
    if args.acao == "rascunho-provisionamento":
        if not args.remetente or not args.destinatario or not args.saida_eml:
            raise ValueError("configuracao_incompleta")
        conteudo = criar_rascunho(snapshot, diario, args.remetente, args.destinatario)
        salvar_rascunho(args.saida_eml, conteudo)
        return {"situacao": "rascunho_criado", "sha256": hashlib.sha256(conteudo).hexdigest()}, 0
    controle = ControleAssinaturas(diario)
    if args.acao == "revogar-assinatura":
        if not args.revisor_id or not args.registro_assinatura:
            raise ValueError("configuracao_incompleta")
        controle.revogar(
            str(UUID(args.registro_assinatura)),
            revisor_id=UUID(args.revisor_id),
            tenant_id=snapshot.tenant_id,
            par_id=snapshot.par_id,
        )
        return {"situacao": "assinatura_revogada"}, 0
    if not args.manifesto or not args.pasta_documentos:
        raise ValueError("configuracao_incompleta")
    manifesto = ManifestoDocumentos.model_validate_json(args.manifesto.read_text(encoding="utf-8"))
    leitor = LeitorLocal(args.pasta_documentos)
    if args.acao == "confirmar-assinaturas":
        if not args.confirmar_conferencia or not args.revisor_id or not args.signatarios:
            raise ValueError("configuracao_incompleta")
        registro = controle.confirmar(
            snapshot,
            manifesto,
            leitor,
            revisor_id=UUID(args.revisor_id),
            signatarios=[int(n) for n in args.signatarios],
        )
        return {"situacao": "assinatura_confirmada", **asdict(registro)}, 0
    if not args.requisitos:
        raise ValueError("requisitos_ausentes")
    requisitos = RequisitosDocumentais.model_validate_json(
        args.requisitos.read_text(encoding="utf-8")
    )
    faltas = conferir_documentos(snapshot, manifesto, requisitos, leitor, controle)
    return {
        "situacao": "documentacao_pendente" if faltas else "documentacao_pronta",
        "pendencias": [p.model_dump() for p in faltas],
        "requisitos_versao": requisitos.versao,
    }, 2 if faltas else 0
