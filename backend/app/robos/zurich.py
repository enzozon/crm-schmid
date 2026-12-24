"""Preparação documental Zurich. Não abre nem envia cadastro no portal real.

O pacote é mantido em bots/zurich, com origem no repositório bot-zurich.
A finalização permanece bloqueada pela migração 0062 até a homologação.
"""

from datetime import date

from bot_zurich.preparar_schmid import main
from bot_zurich.preparo_crm import Extrair
from bot_zurich.preparo_crm import preparar_um as preparar_documentos
from bot_zurich.runtime_schmid import RuntimeSchmid
from sqlalchemy import Engine

from app.robos import batimento

SEGURADORA = "zurich"
ENVIO_HOMOLOGADO = False


@batimento.durante("zurich")
def preparar_um(engine: Engine, extrair: Extrair, hoje: date | None = None) -> str | None:
    return preparar_documentos(RuntimeSchmid(engine), extrair, hoje or date.today())


if __name__ == "__main__":
    raise SystemExit(main())
