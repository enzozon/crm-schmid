"""Somente rascunho RFC 5322; não há cliente SMTP/IMAP ou envio."""

import hashlib
import os
import re
from datetime import UTC, datetime
from email import policy
from email.message import EmailMessage
from email.utils import format_datetime
from pathlib import Path

from metlife_bot.previa import preparar

EMAIL = re.compile(
    r"^[A-Za-z0-9.!#$%&'*+/=?^_\x60{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?\.[A-Za-z]{2,}$"
)


def texto_seguro(valor: str) -> str:
    if not isinstance(valor, str) or not valor.strip() or len(valor) > 300:
        raise ValueError("campo_email_invalido")
    if any(ord(c) < 32 or ord(c) == 127 for c in valor):
        raise ValueError("controle_em_campo")
    return valor.strip()


def montar_rascunho(snapshot, nro_acesso: str, remetente: str, destinatario: str | None) -> bytes:
    # Vem da configuração da operação; não há contato padrão no código.
    if not isinstance(destinatario, str) or not EMAIL.fullmatch(destinatario.strip()):
        raise ValueError("destinatario_provisionamento_pendente")
    destinatario = destinatario.strip()
    hash_snapshot = preparar(snapshot).hash
    if not re.fullmatch(r"[0-9]{4}\.[0-9]{2}\.[0-9]{8}", nro_acesso):
        raise ValueError("protocolo_invalido")
    remetente = texto_seguro(remetente)
    if not EMAIL.fullmatch(remetente):
        raise ValueError("remetente_invalido")
    razao = texto_seguro(snapshot.dados_pj["PJ_razao_social"])
    cnpj = texto_seguro(snapshot.dados_pj["PJ_cnpj"])
    susep = snapshot.dados_pj.get("PJ_codigo_susep")
    linhas = [
        "Olá,",
        "",
        "Solicitamos o provisionamento da corretora abaixo junto à MetLife.",
        f"Razão social: {razao}",
        f"CNPJ: {cnpj}",
    ]
    if susep:
        linhas.append(f"SUSEP: {texto_seguro(susep)}")
    linhas += [
        f"Número do formulário: {nro_acesso}",
        "",
        "Pedimos a confirmação do provisionamento.",
        "",
    ]
    mensagem = EmailMessage(policy=policy.SMTP)
    mensagem["From"] = remetente
    mensagem["To"] = destinatario
    mensagem["Subject"] = f"Solicitação de provisionamento MetLife — {razao} — {nro_acesso}"
    chave = hashlib.sha256(
        f"{hash_snapshot}:{nro_acesso}:{remetente}:{destinatario}".encode()
    ).hexdigest()
    mensagem["Message-ID"] = f"<metlife-provisionamento-{chave}@crm.tschmid.com.br>"
    mensagem["Date"] = format_datetime(datetime.now(UTC))
    mensagem["X-Unsent"] = "1"
    mensagem.set_content("\n".join(linhas))
    return mensagem.as_bytes()


def criar_rascunho(snapshot, diario, remetente: str, destinatario: str | None) -> bytes:
    snapshot = snapshot.model_copy(deep=True)
    op = diario.consultar(snapshot.tenant_id, snapshot.par_id)
    if op is None or op.situacao != "confirmado" or not op.protocolo:
        raise ValueError("protocolo_pendente")
    if op.hash != preparar(snapshot).hash:
        raise ValueError("snapshot_divergente")
    return montar_rascunho(snapshot, op.protocolo, remetente, destinatario)


def salvar_rascunho(caminho: Path, conteudo: bytes) -> None:
    # Criar sem sobrescrever nem seguir link existente. A pasta deve ser privada.
    fd = os.open(caminho, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as arquivo:
            arquivo.write(conteudo)
            arquivo.flush()
            os.fsync(arquivo.fileno())
    except OSError:
        Path(caminho).unlink(missing_ok=True)
        raise
