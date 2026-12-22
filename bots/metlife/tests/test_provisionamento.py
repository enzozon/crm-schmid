import socket
from email import policy
from email.parser import BytesParser

import pytest

from metlife_bot.modelos import SnapshotMetlife
from metlife_bot.provisionamento import criar_rascunho, montar_rascunho

DESTINO = "provisionamento@exemplo.invalid"


def test_rascunho_disponivel_antes_das_assinaturas_sem_rede(pacote, monkeypatch):
    def proibido(*args, **kwargs):
        raise AssertionError("rede nao deve ser utilizada")

    monkeypatch.setattr(socket, "create_connection", proibido)
    s, _, _, _, _, diario = pacote
    eml = criar_rascunho(s, diario, "operacao@example.invalid", DESTINO)
    mensagem = BytesParser(policy=policy.default).parsebytes(eml)
    assert str(mensagem["To"]) == DESTINO
    assert mensagem["X-Unsent"] == "1"
    assert mensagem["Bcc"] is None
    assert list(mensagem.iter_attachments()) == []
    corpo = mensagem.get_body(preferencelist=("plain",)).get_content()
    assert "2026.12.16000001" in corpo and "Corretora Ficticia" in corpo
    assert "CPF:" not in corpo and s.controladores[0].nome not in corpo


@pytest.mark.parametrize(
    "remetente",
    [
        "pessoa@example.invalid\r\nBcc: atacante@example.invalid",
        "a@example.invalid,b@example.invalid",
        "Nome <a@example.invalid>",
    ],
)
def test_remetente_e_injecao_de_cabecalho_recusados(dados, remetente):
    with pytest.raises(ValueError):
        montar_rascunho(SnapshotMetlife(**dados), "2026.12.16000001", remetente, DESTINO)


def test_razao_social_nao_injeta_cabecalhos(dados):
    dados["dados_pj"]["PJ_razao_social"] = "Ficticia\r\nBcc: destino@example.invalid"
    with pytest.raises(ValueError):
        montar_rascunho(SnapshotMetlife(**dados), "2026.12.16000001", "a@example.invalid", DESTINO)


def test_rascunho_exige_protocolo_confirmado_no_diario(pacote):
    s, _, _, _, _, diario = pacote
    s.versao = "v2"
    with pytest.raises(ValueError, match="snapshot_divergente"):
        criar_rascunho(s, diario, "a@example.invalid", DESTINO)


@pytest.mark.parametrize(
    "destinatario",
    [
        None,
        "",
        "sem-arroba",
        "a@exemplo.invalid,b@exemplo.invalid",
        "a@exemplo.invalid\r\nBcc: b@exemplo.invalid",
    ],
)
def test_sem_destinatario_configurado_para_com_pendencia(pacote, destinatario):
    s, _, _, _, _, diario = pacote
    with pytest.raises(ValueError, match="^destinatario_provisionamento_pendente$"):
        criar_rascunho(s, diario, "a@example.invalid", destinatario)
