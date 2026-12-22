import hashlib
from io import BytesIO
from uuid import UUID

import pytest
from pypdf import PdfWriter

from metlife_bot.assinaturas import ControleAssinaturas
from metlife_bot.diario import Diario
from metlife_bot.documentos import (
    ArquivoDocumento,
    LeitorLocal,
    ManifestoDocumentos,
    RequisitosDocumentais,
    conferir_documentos,
)
from metlife_bot.modelos import SnapshotMetlife
from metlife_bot.previa import preparar


def pdf_ficticio(titulo):
    pdf = PdfWriter()
    pdf.add_blank_page(width=100, height=100)
    pdf.add_metadata({"/Title": titulo})
    out = BytesIO()
    pdf.write(out)
    return out.getvalue()


@pytest.fixture
def pacote(dados, tmp_path):
    snapshot = SnapshotMetlife(**dados)
    diario = Diario(tmp_path / "diario.sqlite")
    original = hashlib.sha256(pdf_ficticio("Original ficticio")).hexdigest()
    op = diario.reservar(
        snapshot.tenant_id, snapshot.par_id, "cadastro", snapshot.versao, preparar(snapshot).hash
    )
    diario.registrar_intencao(op.id)
    diario.confirmar(op.id, "2026.12.16000001")
    diario.registrar_pdf(op.id, original)
    pasta = tmp_path / "arquivos"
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
        conteudo = pdf_ficticio(tipo)
        nome = tipo + ".pdf"
        (pasta / nome).write_bytes(conteudo)
        documentos.append(
            ArquivoDocumento(
                id=tipo,
                tipo=tipo,
                arquivo=nome,
                mime="application/pdf",
                tamanho=len(conteudo),
                sha256=hashlib.sha256(conteudo).hexdigest(),
                situacao="ok",
                titular_cnpj="00000000000000" if tipo == "comprovante_bancario" else None,
            )
        )
    manifesto = ManifestoDocumentos(
        tenant_id=snapshot.tenant_id,
        par_id=snapshot.par_id,
        pedido_id=snapshot.pedido_id,
        snapshot_hash=preparar(snapshot).hash,
        protocolo="2026.12.16000001",
        original_pdf_sha256=original,
        documentos=documentos,
        optou_contribuicao_sindical=False,
    )
    controle = ControleAssinaturas(diario)
    return (
        snapshot,
        manifesto,
        RequisitosDocumentais(versao="teste-v1", homologado=True),
        (LeitorLocal(pasta)),
        controle,
        diario,
    )


def confirmar(pacote):
    s, m, _, leitor, controle, _ = pacote
    return controle.confirmar(s, m, leitor, revisor_id=UUID(int=9), signatarios=[1])


def codigos(pacote):
    s, m, requisitos, leitor, controle, _ = pacote
    return {p.codigo for p in conferir_documentos(s, m, requisitos, leitor, controle)}


def test_pacote_exige_assinatura_e_fica_pronto_apos_confirmacao(pacote):
    assert "assinatura_pendente" in codigos(pacote)
    confirmar(pacote)
    assert codigos(pacote) == set()


def test_assinatura_persiste_e_revogacao_requer_nova_conferencia(pacote):
    registro = confirmar(pacote)
    *_, _controle, diario = pacote
    novo = ControleAssinaturas(Diario(diario.path))
    novo.revogar(
        registro.id, revisor_id=UUID(int=10), tenant_id=pacote[0].tenant_id, par_id=pacote[0].par_id
    )
    assert "assinatura_pendente" in codigos(pacote)


def test_troca_pdf_assinado_invalida_assinatura(pacote):
    confirmar(pacote)
    doc = pacote[1].documentos[0]
    dados = pdf_ficticio("Nova versao assinada ficticia")
    (pacote[3].raiz / doc.arquivo).write_bytes(dados)
    doc.sha256 = hashlib.sha256(dados).hexdigest()
    doc.tamanho = len(dados)
    assert "assinatura_pendente" in codigos(pacote)


def test_snapshot_alterado_e_outro_tenant_bloqueiam(pacote):
    confirmar(pacote)
    pacote[0].versao = "v2"
    assert "snapshot_divergente" in codigos(pacote)
    pacote[0].versao = "v1"
    pacote[1].tenant_id = UUID(int=99)
    assert "identidade_divergente" in codigos(pacote)


def test_signatarios_incompletos_nao_confirmam(pacote):
    s, m, _, leitor, controle, _ = pacote
    with pytest.raises(ValueError, match="signatarios"):
        controle.confirmar(s, m, leitor, revisor_id=UUID(int=9), signatarios=[])


@pytest.mark.parametrize(
    "mudanca,codigo",
    [
        ({"situacao": "quarentena"}, "documento_nao_aprovado"),
        ({"sha256": "f" * 64}, "integridade_divergente"),
        ({"mime": "image/png"}, "mime_recusado"),
        ({"tamanho": 1}, "integridade_divergente"),
    ],
)
def test_metadados_e_aprovacao_conferidos(pacote, mudanca, codigo):
    confirmar(pacote)
    pacote[1].documentos[1] = pacote[1].documentos[1].model_copy(update=mudanca)
    assert codigo in codigos(pacote)


def test_documentos_sindicais_condicionais(pacote):
    confirmar(pacote)
    pacote[1].optou_contribuicao_sindical = True
    assert "documento_ausente" in codigos(pacote)
    pacote[1].optou_contribuicao_sindical = None
    assert "opcao_sindical_ausente" in codigos(pacote)


def test_titular_bancario_deve_ser_empresa(pacote):
    confirmar(pacote)
    pacote[1].documentos[2].titular_cnpj = "11111111111111"
    assert "titular_divergente" in codigos(pacote)


def test_teto_e_requisitos_nao_homologados(pacote):
    confirmar(pacote)
    pacote[2].max_total_bytes = 1
    assert "tamanho_excedido" in codigos(pacote)
    pacote[2].homologado = False
    assert "requisitos_nao_homologados" in codigos(pacote)


def test_arquivo_nao_pdf_e_caminho_externo_recusados(pacote):
    doc = pacote[1].documentos[1]
    lixo = b"arquivo ficticio que nao e PDF"
    (pacote[3].raiz / doc.arquivo).write_bytes(lixo)
    doc.sha256 = hashlib.sha256(lixo).hexdigest()
    doc.tamanho = len(lixo)
    assert "pdf_invalido" in codigos(pacote)
    with pytest.raises(ValueError):
        ArquivoDocumento(**{**doc.model_dump(), "arquivo": "../fora.pdf"})


def test_duplicidade_de_tipo_bloqueia(pacote):
    pacote[1].documentos.append(pacote[1].documentos[1].model_copy())
    assert "documento_duplicado" in codigos(pacote)


def test_revogar_confirmacao_mais_recente_nao_reabilita_antiga(pacote):
    confirmar(pacote)
    segunda = confirmar(pacote)
    s, _, _, _, controle, _ = pacote
    controle.revogar(segunda.id, revisor_id=UUID(int=10), tenant_id=s.tenant_id, par_id=s.par_id)
    assert "assinatura_pendente" in codigos(pacote)


def test_pdf_original_alterado_durante_consulta_nao_libera_assinatura(pacote, monkeypatch):
    import metlife_bot.assinaturas as modulo

    confirmar(pacote)
    s, m, _, _, controle, diario = pacote
    original = modulo.vinculo

    def alterar(*args):
        op = original(*args)
        diario.registrar_pdf(op.id, "f" * 64)
        return op

    monkeypatch.setattr(modulo, "vinculo", alterar)
    assert not controle.valida(s, m)


def test_pdf_original_trocado_e_restaurado_exige_nova_conferencia(pacote):
    confirmar(pacote)
    s, m, _, _, controle, diario = pacote
    op = diario.consultar(s.tenant_id, s.par_id)
    diario.registrar_pdf(op.id, "f" * 64)
    diario.registrar_pdf(op.id, m.original_pdf_sha256)
    assert not controle.valida(s, m)


def test_publicacao_pdf_tambem_invalida_conferencia(pacote, tmp_path):
    confirmar(pacote)
    s, m, _, _, controle, diario = pacote
    op = diario.consultar(s.tenant_id, s.par_id)
    destino = tmp_path / "gerado.pdf"
    temporario = tmp_path / "novo.tmp"
    temporario.write_bytes(pdf_ficticio("Outra impressao"))
    diario.publicar_pdf(op.id, temporario, destino)
    temporario.write_bytes(pdf_ficticio("Original ficticio"))
    diario.publicar_pdf(op.id, temporario, destino)
    assert not controle.valida(s, m)


def test_pdf_cifrado_recusado(pacote):
    doc = pacote[1].documentos[1]
    pdf = PdfWriter()
    pdf.add_blank_page(width=100, height=100)
    pdf.encrypt("senha-ficticia")
    out = BytesIO()
    pdf.write(out)
    conteudo = out.getvalue()
    (pacote[3].raiz / doc.arquivo).write_bytes(conteudo)
    doc.tamanho = len(conteudo)
    doc.sha256 = hashlib.sha256(conteudo).hexdigest()
    assert "pdf_invalido" in codigos(pacote)
