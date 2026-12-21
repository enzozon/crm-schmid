import hashlib
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from metlife_bot.modelos import SnapshotMetlife
from pydantic import ValidationError
from pypdf import PdfWriter

from app.cadastros.schemas import Documento
from app.robos.metlife_executor import Executor
from app.robos.metlife_fluxo import Complemento, PedidoAcao


def test_complemento_nao_sobrescreve_identidade_nem_ativa_portal() -> None:
    for campo in ("PJ_cnpj", "PJ_razao_social", "homologacao_metlife", "url"):
        with pytest.raises(ValidationError):
            Complemento(dados_pj={campo: "valor"})
    with pytest.raises(ValidationError):
        Complemento(dados_pj={"PJ_banco": "banco\nprivado"})


def test_acao_exige_fonte_e_atestacao_explicita() -> None:
    with pytest.raises(ValidationError):
        PedidoAcao(acao="confirmar_assinaturas", versao_fonte="0" * 64)
    a = PedidoAcao(
        acao="validar_documentos",
        versao_fonte="0" * 64,
        documentos={uuid4(): "contrato_social"},
    )
    assert a.acao == "validar_documentos"


def pdf(largura: int = 100) -> bytes:
    writer = PdfWriter()
    writer.add_blank_page(largura, 100)
    saida = BytesIO()
    writer.write(saida)
    return saida.getvalue()


class PortalFalso:
    def __init__(self) -> None:
        self.cadastros = 0

    def cadastrar(self, snapshot: Any, hash_: str, intencao: Any, confirmar: Any) -> None:
        intencao()
        self.cadastros += 1
        confirmar("2026.12.12345678")

    def recuperar_pdf(self, protocolo: str, snapshot: Any) -> bytes:
        return pdf()


def test_executor_pdf_assinatura_rascunho_revogacao_sem_rede(tmp_path: Path) -> None:
    anterior_bytes = pdf()
    anterior = Documento(
        id=uuid4(),
        tipo="contrato_social",
        mime="application/pdf",
        tamanho=len(anterior_bytes),
        sha256=hashlib.sha256(anterior_bytes).hexdigest(),
        situacao="ok",
        excluir_em=None,
        criado_em=datetime.now(UTC),
    )
    snap = SnapshotMetlife(
        schema_version=1,
        tenant_id=uuid4(),
        par_id=uuid4(),
        pedido_id=uuid4(),
        versao="a" * 64,
        aceite_metlife=True,
        dados_pj={"PJ_cnpj": "11222333000181", "PJ_razao_social": "Corretora Ficticia"},
        controladores=[
            {
                "nome": "Pessoa Ficticia",
                "cpf": "11144477735",
                "qualificacao": "Controlador",
                "pep": False,
            }
        ],
        documentos=[{"id": str(anterior.id), "sha256": anterior.sha256, "situacao": "ok"}],
    )
    leitor = type("Leitor", (), {"ler": lambda self, doc, limite: pdf(200)})()
    portal = PortalFalso()
    executor = Executor(tmp_path, leitor, portais_locais={"gerar": portal})
    ident = uuid4()
    r = executor.executar(
        PedidoAcao(acao="gerar", versao_fonte=snap.versao),
        snap,
        Complemento(),
        [],
        uuid4(),
        "ficticio@exemplo.invalid",
        ident,
    )
    assert r["arquivo_tipo"] == "pdf" and portal.cadastros == 1
    signed = pdf(200)
    doc = Documento(
        id=uuid4(),
        tipo="metlife_formulario_assinado",
        mime="application/pdf",
        tamanho=len(signed),
        sha256=hashlib.sha256(signed).hexdigest(),
        situacao="ok",
        excluir_em=None,
        criado_em=datetime.now(UTC),
    )
    revisor = uuid4()
    a = PedidoAcao(
        acao="confirmar_assinaturas",
        versao_fonte=snap.versao,
        documentos={doc.id: "formulario_assinado"},
        signatarios=[1],
        confirmar_conferencia=True,
    )
    registro = executor.executar(
        a, snap, Complemento(), [anterior, doc], revisor, "ficticio@exemplo.invalid", uuid4()
    )
    assert registro["situacao"] == "assinatura_confirmada"
    draft = uuid4()
    r = executor.executar(
        PedidoAcao(acao="rascunho_provisionamento", versao_fonte=snap.versao),
        snap,
        Complemento(),
        [anterior, doc],
        revisor,
        "ficticio@exemplo.invalid",
        draft,
        "provisionamento@exemplo.invalid",
    )
    assert r["situacao"] == "rascunho_criado"
    assert b"X-Unsent: 1" in (tmp_path / (str(draft) + ".eml")).read_bytes()
    assert b"To: provisionamento@exemplo.invalid" in (tmp_path / (str(draft) + ".eml")).read_bytes()
    with pytest.raises(ValueError, match="destinatario_provisionamento_pendente"):
        executor.executar(
            PedidoAcao(acao="rascunho_provisionamento", versao_fonte=snap.versao),
            snap,
            Complemento(),
            [anterior, doc],
            revisor,
            "ficticio@exemplo.invalid",
            uuid4(),
        )
    rev = PedidoAcao(
        acao="revogar_assinatura",
        versao_fonte=snap.versao,
        registro_assinatura=registro["registro_assinatura"],
    )
    assert (
        executor.executar(
            rev, snap, Complemento(), [anterior, doc], revisor, "ficticio@exemplo.invalid", uuid4()
        )["situacao"]
        == "assinatura_revogada"
    )
    assert portal.cadastros == 1


@pytest.mark.parametrize("acao", ["gerar", "enviar_documentos", "acompanhar"])
def test_executor_instalado_nao_acessa_portal(tmp_path: Path, acao: Any) -> None:
    with pytest.raises(ValueError, match="homologacao_metlife_pendente"):
        Executor(tmp_path, None).executar(
            PedidoAcao(acao=acao, versao_fonte="0" * 64),
            None,
            Complemento(),
            [],
            uuid4(),
            "ficticio@exemplo.invalid",
            uuid4(),
        )


def test_retencao_remove_so_a_pasta_uuid_do_par(tmp_path: Path) -> None:
    from app.robos.metlife_retencao import remover_pasta

    tenant, par, outro = uuid4(), uuid4(), uuid4()
    alvo = tmp_path / str(tenant) / str(par)
    preservado = tmp_path / str(tenant) / str(outro)
    alvo.mkdir(parents=True)
    preservado.mkdir()
    (alvo / "artefato.eml").write_bytes(b"ficticio")
    (preservado / "outro.eml").write_bytes(b"ficticio")
    remover_pasta(tmp_path, tenant, par)
    assert not alvo.exists() and preservado.exists()


def test_sql_da_migracao_nao_cria_bindparams_por_json() -> None:
    from sqlalchemy import text

    from alembic import util

    modulo = util.load_python_file(
        str(Path(__file__).resolve().parents[1] / "alembic/versions"), "0064_robo_metlife.py"
    )
    assert text(modulo.DDL).compile().params == {}
    assert text(modulo.ADICIONAIS).compile().params == {}


def test_downgrade_remove_o_termo_metlife_sem_deixar_veto_para_upgrade() -> None:
    from alembic import util

    modulo = util.load_python_file(
        str(Path(__file__).resolve().parents[1] / "alembic/versions"), "0064_robo_metlife.py"
    )
    expressao = (
        "((robo = ANY (ARRAY['excelsior'::text, 'backup'::text])) "
        "OR (robo = 'zurich'::text)) OR (robo = 'metlife'::text)"
    )
    anterior = modulo.retirar_metlife(expressao)
    assert "metlife" not in anterior
    assert "zurich" in anterior and "backup" in anterior
    with pytest.raises(RuntimeError):
        modulo.retirar_metlife("robo <> 'metlife'::text")


def test_aviso_metlife_usa_nome_e_catalogo_corretos() -> None:
    from app.robos.avisos import montar

    texto = montar("metlife", "falha_final", "dados_pendentes")
    assert texto.startswith("Robô MetLife: falhou.\nDados MetLife pendentes")
    assert "crm.tschmid.com.br/robos" in texto
