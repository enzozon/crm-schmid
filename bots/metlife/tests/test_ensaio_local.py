"""Ensaio de operação, não certificação do portal ou de assinatura digital."""

import hashlib
from email import policy
from email.parser import BytesParser
from uuid import UUID

import pytest
from test_documentos import pdf_ficticio

from metlife_bot.acompanhamento import acompanhar
from metlife_bot.assinaturas import ControleAssinaturas
from metlife_bot.diario import Diario
from metlife_bot.documentos import (
    ArquivoDocumento,
    LeitorLocal,
    ManifestoDocumentos,
    RequisitosDocumentais,
    conferir_documentos,
)
from metlife_bot.envio import enviar_documentos, preparar_lote
from metlife_bot.modelos import SnapshotMetlife
from metlife_bot.operacoes import gerar
from metlife_bot.previa import preparar
from metlife_bot.provisionamento import criar_rascunho, salvar_rascunho


@pytest.mark.ensaio_local
def test_ciclo_local_completo_sem_duplicacao(dados, portal_geracao, portal_docs, tmp_path):
    snapshot = SnapshotMetlife(**dados)
    diario = Diario(tmp_path / "diario.sqlite")
    previa = preparar(snapshot)
    portal, geracao = portal_geracao
    assert gerar(snapshot, previa.hash, diario, portal, tmp_path / "pdf").pdf_disponivel
    op = diario.consultar(snapshot.tenant_id, snapshot.par_id)
    eml = criar_rascunho(
        snapshot, diario, "operacao@example.invalid", "provisionamento@exemplo.invalid"
    )
    salvar_rascunho(tmp_path / "provisionamento.eml", eml)
    assert BytesParser(policy=policy.default).parsebytes(eml)["X-Unsent"] == "1"

    pasta = tmp_path / "documentos"
    pasta.mkdir()
    documentos = []
    for tipo in (
        "formulario_assinado",
        "comprovante_endereco",
        "comprovante_bancario",
        "contrato_social",
        "ultima_alteracao",
        "declaracao_sindical",
    ):
        dados_pdf = pdf_ficticio("Ficticio - " + tipo)
        nome = tipo + ".pdf"
        (pasta / nome).write_bytes(dados_pdf)
        documentos.append(
            ArquivoDocumento(
                id=tipo,
                tipo=tipo,
                arquivo=nome,
                mime="application/pdf",
                tamanho=len(dados_pdf),
                sha256=hashlib.sha256(dados_pdf).hexdigest(),
                situacao="ok",
                titular_cnpj="00000000000000" if tipo == "comprovante_bancario" else None,
            )
        )
    manifesto = ManifestoDocumentos(
        tenant_id=snapshot.tenant_id,
        par_id=snapshot.par_id,
        pedido_id=snapshot.pedido_id,
        snapshot_hash=previa.hash,
        protocolo=op.protocolo,
        original_pdf_sha256=op.pdf_sha256,
        documentos=documentos,
        optou_contribuicao_sindical=False,
    )
    requisitos = RequisitosDocumentais(
        versao="ensaio-ficticio", homologado=True, permitir_consolidacao=True
    )
    leitor = LeitorLocal(pasta)
    controle = ControleAssinaturas(diario)
    assert any(
        p.codigo == "assinatura_pendente"
        for p in conferir_documentos(snapshot, manifesto, requisitos, leitor, controle)
    )
    controle.confirmar(snapshot, manifesto, leitor, revisor_id=UUID(int=9), signatarios=[1])
    lote = preparar_lote(snapshot, manifesto, requisitos, leitor, controle)
    upload, estado = portal_docs
    assert (
        enviar_documentos(
            snapshot, manifesto, requisitos, leitor, controle, upload, lote.hash
        ).situacao
        == "confirmado"
    )
    assert gerar(snapshot, previa.hash, diario, portal, tmp_path / "pdf").pdf_disponivel
    assert (
        enviar_documentos(
            snapshot, manifesto, requisitos, leitor, controle, upload, lote.hash
        ).situacao
        == "confirmado"
    )
    assert geracao["posts"] == 1 and estado["uploads"] == 1
    consulta = acompanhar(snapshot, diario, upload)
    outra = acompanhar(snapshot, diario, upload)
    assert consulta.classificacao == "revisao_manual"
    assert consulta.id != outra.id
    assert diario.consultar(snapshot.tenant_id, snapshot.par_id).hash == previa.hash
