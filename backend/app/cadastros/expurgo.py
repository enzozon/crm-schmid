"""uv run python -m app.cadastros.expurgo  (spec 017g, regra 9; regra 16 da 017, D9)

Operador (crm_owner, MIGRATION_DATABASE_URL). Idempotente:
1. cadastro_expurgar_documentos(6): apaga as linhas com excluir_em vencido e as de pedido
   abandonado há 6 meses; robo_expurgar_execucoes(12): prévias e finalizações do robô de pedido
   cujo último par ficou final há 12 meses (spec 017j); funil_expurgar_leads(90): leads do
   funil sem retomada há 90 dias (spec 020, regra 11: não convertido apagado, convertido
   anonimizado, link "continuar" vigente espera); cadastro_expurgar_socios(6, 12): sócios do
   pedido abandonado ou com os pares finais há 12 meses, com os documentos deles (spec 026);
   commit;
2. apaga os arquivos dessas linhas;
3. reconcilia o disco: arquivo sem linha e resto da quarentena com mais de 1 hora saem.
4. apaga os prints da prévia do robô com mais de 24 h (spec 024), mesmo com o worker parado.
5. apaga o complemento e a pasta privada da MetLife pelo prazo do próprio par (6 meses
   abandonado, 12 encerrado) ou do pedido expurgado (spec 040), mesmo com o worker desligado.
Rodar de novo depois de restaurar um backup (a exclusão é refeita).
"""

import shutil
import sys
import time
from pathlib import Path

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session

from app.db import sqlalchemy_url
from app.publico.documentos import QUARENTENA, caminho_da_chave, raiz_uploads
from app.robos import metlife_retencao
from app.robos.previa import limpar_prints, raiz_estado
from app.settings import get_settings

MESES_ABANDONO = 6  # D9
MESES_RETENCAO = 12  # regra 16
IDADE_ORFAO = 3600.0  # upload em curso: entre o rename e o commit
DIAS_LEADS = 90  # spec 020, regra 11


def expurgar(engine: Engine, agora: float | None = None) -> tuple[int, int]:
    """(linhas apagadas, arquivos órfãos removidos)."""
    return expurgar_tudo(engine, agora)[:2]


def expurgar_tudo(engine: Engine, agora: float | None = None) -> tuple[int, int, int]:
    """(documentos apagados, arquivos órfãos removidos, leads do funil expurgados)."""
    with Session(engine) as session, session.begin():
        chaves = list(
            session.execute(
                text("SELECT cadastro_expurgar_documentos(:m)"), {"m": MESES_ABANDONO}
            ).scalars()
        )
        session.execute(text("SELECT robo_expurgar_execucoes(:m)"), {"m": MESES_RETENCAO})
        leads = int(
            session.execute(text("SELECT funil_expurgar_leads(:d)"), {"d": DIAS_LEADS}).scalar_one()
        )
        chaves += session.execute(
            text("SELECT cadastro_expurgar_socios(:a, :r)"),
            {"a": MESES_ABANDONO, "r": MESES_RETENCAO},
        ).scalars()
    for chave in chaves:
        caminho_da_chave(chave).unlink(missing_ok=True)
    with Session(engine) as session:
        vivas = set(session.execute(text("SELECT storage_chave FROM pedido_documentos")).scalars())
    corte = (time.time() if agora is None else agora) - IDADE_ORFAO
    orfaos = 0
    raiz = raiz_uploads()
    for arquivo in raiz.glob("*/*") if raiz.is_dir() else []:
        if f"{arquivo.parent.name}/{arquivo.name}" not in vivas:
            orfaos += _remover_velho(arquivo, corte)
    for arquivo in raiz.glob(f"*/{QUARENTENA}/*") if raiz.is_dir() else []:
        orfaos += _remover_velho(arquivo, corte)
    limpar_prints(agora)
    metlife_retencao.expurgar(engine, MESES_ABANDONO, MESES_RETENCAO)
    # histórico dos robôs (spec 031): pasta sem linha no banco; a idade protege a rodada que
    # está sendo gravada (copia antes de inserir)
    with Session(engine) as session, session.begin():
        # teto de 30 dias também para robô parado (a poda da função só roda em rodada nova)
        session.execute(
            text("DELETE FROM robo_rodadas WHERE terminada_em < now() - interval '30 days'")
        )
        rodadas = {str(i) for i in session.execute(text("SELECT id FROM robo_rodadas")).scalars()}
    for pasta in raiz_estado().glob("robo-historico/*/*"):
        try:  # a poda de outra rodada pode apagar a pasta entre o glob e o stat
            orfa = pasta.name not in rodadas and pasta.stat().st_mtime < corte
        except FileNotFoundError:
            continue
        if orfa:
            shutil.rmtree(pasta, ignore_errors=True)
    return len(chaves), orfaos, leads


def _remover_velho(arquivo: Path, corte: float) -> int:
    try:
        velho = arquivo.is_file() and arquivo.stat().st_mtime < corte
    except FileNotFoundError:
        return 1
    if velho:
        arquivo.unlink(missing_ok=True)
        return 1
    return 0


def main() -> int:
    url = get_settings().migration_database_url
    if not url:
        print("Defina MIGRATION_DATABASE_URL (papel crm_owner).", file=sys.stderr)
        return 2
    engine = create_engine(sqlalchemy_url(url), hide_parameters=True)
    try:
        linhas, orfaos, leads = expurgar_tudo(engine)
    finally:
        engine.dispose()
    print(
        f"Documentos expurgados: {linhas}; arquivos órfãos removidos: {orfaos};"
        f" leads do funil expurgados: {leads}."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
