"""Retorno idempotente ao CRM: não confundir envio com atualização de status."""
from collections.abc import Callable
from uuid import UUID

from .modelos import Cadastro, Resultado

Retornar = Callable[[UUID, UUID, str, Resultado], None]


def entregar_resultado(c: Cadastro, resultado: Resultado, retornar: Retornar) -> bool:
    """O host faz upsert tenant/par/versão e aplica transição com auditoria.

    Se falhar, reentregar o mesmo resultado; o journal impede novo envio ao portal.
    Não escreve diretamente status reservados do CRM nem simula sessão de gestor.
    """
    try:
        retornar(c.tenant_id, c.par_id, c.versao, resultado)
    except Exception:
        return False
    return True

