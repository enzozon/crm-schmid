from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel


class PainelResumo(BaseModel):
    acessos: int
    usuarios_ativos: int
    convites_pendentes: int
    convites_criados: int
    eventos_seguranca: int


class PainelAcessosDia(BaseModel):
    dia: date
    acessos: int


class PainelUltimoAcessoItem(BaseModel):
    usuario_id: UUID
    email: str
    nome: str
    papel: str
    ultimo_acesso_em: datetime | None


class AuditoriaItem(BaseModel):
    em: datetime
    evento: str
    ator_usuario_id: UUID | None
    ator_email_mascarado: str | None
    usuario_id: UUID | None
    email_mascarado: str | None
    ip_truncado: str | None


class PaginaAuditoria(BaseModel):
    itens: list[AuditoriaItem]
    pagina: int
    tem_proxima: bool


class AberturaPottencialItem(BaseModel):
    id: int
    em: datetime
    usuario_id: UUID | None
    usuario_nome: str | None
    pedido_id: UUID | None
    razao_social: str | None


class PaginaAberturasPottencial(BaseModel):
    itens: list[AberturaPottencialItem]
    pagina: int
    tem_proxima: bool
