import hashlib
from uuid import UUID

import pytest

from metlife_bot.crm import ContextoCRM, LeitorCRM, mapear_campos_comuns, preparar_crm
from metlife_bot.modelos import SnapshotMetlife


class FonteFicticia:
    def __init__(self, contexto):
        self.contexto = contexto
        self.downloads = []
        self.conteudos = {}
        self.leituras = 0
        self.depois = None

    def ler_contexto(self, tenant_id, par_id):
        self.leituras += 1
        return self.contexto

    def baixar_documento(self, tenant_id, pedido_id, documento_id):
        self.downloads.append((tenant_id, pedido_id, documento_id))
        conteudo = self.conteudos[documento_id]
        if self.depois:
            self.depois()
        return conteudo


def test_preparacao_crm_confere_tenant_e_par(dados):
    s = SnapshotMetlife(**dados)
    fonte = FonteFicticia(
        ContextoCRM(
            schema_version=1,
            seguradora="metlife",
            status="pronto_para_envio",
            duplicado=False,
            snapshot=s,
        )
    )
    previa = preparar_crm(fonte, s.tenant_id, s.par_id)
    assert len(previa.hash) == 64
    assert fonte.leituras == 2
    with pytest.raises(ValueError, match="identidade"):
        preparar_crm(fonte, UUID(int=99), s.par_id)


def test_preparacao_recusa_duplicado_e_status(dados):
    s = SnapshotMetlife(**dados)
    c = ContextoCRM(
        schema_version=1,
        seguradora="metlife",
        status="pronto_para_envio",
        duplicado=True,
        snapshot=s,
    )
    with pytest.raises(ValueError, match="duplicado"):
        preparar_crm(FonteFicticia(c), s.tenant_id, s.par_id)
    c.duplicado = False
    c.status = "cancelado"
    with pytest.raises(ValueError, match="status"):
        preparar_crm(FonteFicticia(c), s.tenant_id, s.par_id)


def test_fonte_mutavel_nao_invalida_releitura(dados):
    s = SnapshotMetlife(**dados)
    fonte = FonteFicticia(
        ContextoCRM(
            schema_version=1,
            seguradora="metlife",
            status="pronto_para_envio",
            duplicado=False,
            snapshot=s,
        )
    )
    original = fonte.ler_contexto

    def mudar(*args):
        if fonte.leituras:
            fonte.contexto.snapshot.versao = "v2"
        return original(*args)

    fonte.ler_contexto = mudar
    with pytest.raises(ValueError, match="alterado"):
        preparar_crm(fonte, s.tenant_id, s.par_id)


def test_leitor_crm_vincula_documento_e_reconfere_apos_download(pacote):
    s, m, _, local, _, _ = pacote
    doc = m.documentos[0]
    doc.id = str(UUID(int=101))
    fonte = FonteFicticia(
        ContextoCRM(
            schema_version=1,
            seguradora="metlife",
            status="em_analise",
            duplicado=False,
            snapshot=s,
            manifesto=m,
        )
    )
    fonte.conteudos[UUID(doc.id)] = (local.raiz / doc.arquivo).read_bytes()
    leitor = LeitorCRM(fonte, s.tenant_id, s.par_id)
    conteudo = leitor.ler(doc, 40 * 1024 * 1024)
    assert hashlib.sha256(conteudo).hexdigest() == doc.sha256
    assert fonte.downloads == [(s.tenant_id, s.pedido_id, UUID(doc.id))]
    fonte.depois = lambda: setattr(fonte.contexto.snapshot, "versao", "v2")
    with pytest.raises(ValueError, match="alterado"):
        leitor.ler(doc, 40 * 1024 * 1024)


def test_leitor_nao_baixa_documento_fora_do_manifesto(pacote):
    s, m, _, _, _, _ = pacote
    fonte = FonteFicticia(
        ContextoCRM(
            schema_version=1,
            seguradora="metlife",
            status="em_analise",
            duplicado=False,
            snapshot=s,
            manifesto=m,
        )
    )
    leitor = LeitorCRM(fonte, s.tenant_id, s.par_id)
    doc = m.documentos[0].model_copy(update={"id": str(UUID(int=99))})
    with pytest.raises(ValueError, match="documento"):
        leitor.ler(doc, 40 * 1024 * 1024)
    assert fonte.downloads == []


def test_mapeamento_nao_inventa_dados_especificos_metlife():
    campos = mapear_campos_comuns(
        {
            "razao_social": "Corretora Ficticia",
            "cnpj": "00000000000000",
            "capital_social": 100000,
            "producao_ano": 20000,
            "data_fundacao": "2020-01-01",
            "socios": [{"nome": "Pessoa Ficticia", "responsavel": True}],
            "email": "pessoa@example.invalid",
            "telefone": None,
        }
    )
    assert campos["PJ_razao_social"] == "Corretora Ficticia"
    assert campos["PJ_email_confirmacao"] == "pessoa@example.invalid"
    assert "PJ_rendimento" not in campos and "PJ_faturamento" not in campos
    assert "PJ_data_emissao" not in campos and "PJ_controlador_1" not in campos
    assert "PJ_telefone_1" not in campos


def test_download_nao_confia_no_argumento_mutado_pelo_transporte(pacote):
    s, m, _, _, _, _ = pacote
    m.documentos[0].id = str(UUID(int=101))
    fonte = FonteFicticia(
        ContextoCRM(
            schema_version=1,
            seguradora="metlife",
            status="em_analise",
            duplicado=False,
            snapshot=s,
            manifesto=m,
        )
    )
    leitor = LeitorCRM(fonte, s.tenant_id, s.par_id)
    documento = m.documentos[0].model_copy(deep=True)
    dados = b"conteudo diferente do documento aprovado"
    fonte.conteudos[UUID(documento.id)] = dados

    def alterar_argumento():
        documento.sha256 = hashlib.sha256(dados).hexdigest()
        documento.tamanho = len(dados)

    fonte.depois = alterar_argumento
    with pytest.raises(ValueError, match="integridade_crm_divergente"):
        leitor.ler(documento, 40 * 1024 * 1024)


@pytest.mark.parametrize(
    "status",
    [
        "cancelado",
        "recusado",
        "concluido",
        "pendente",
        "enviado",
        "envio_indeterminado",
        "solicitado",
    ],
)
def test_documentos_nao_sao_baixados_em_status_bloqueado(pacote, status):
    s, m, _, _, _, _ = pacote
    fonte = FonteFicticia(
        ContextoCRM(
            schema_version=1,
            seguradora="metlife",
            status=status,
            duplicado=False,
            snapshot=s,
            manifesto=m,
        )
    )
    with pytest.raises(ValueError, match="status_crm_invalido"):
        LeitorCRM(fonte, s.tenant_id, s.par_id)
    assert fonte.downloads == []
