"""uv run python -m app.cadastros.expurgo  (spec 017g, regra 9; regra 16 da 017, D9)

Operador (crm_owner, MIGRATION_DATABASE_URL). Idempotente:
1. cadastro_expurgar_documentos(6): apaga as linhas com excluir_em vencido e as de pedido
   abandonado há 6 meses; robo_expurgar_execucoes(12): prévias e finalizações do robô de pedido
   cujo último par ficou final há 12 meses (spec 017j); funil_expurgar_leads(90): leads do
   funil sem retomada há 90 dias (spec 020, regra 11: não convertido apagado, convertido
   anonimizado, link "continuar" vigente espera); cadastro_expurgar_socios(6, 12): sócios do
   pedido abandonado ou com os pares finais há 12 meses, com os documentos deles (spec 026);
   trata também a retenção MetLife e o histórico. Com --dry-run, desfaz a transação
   e apenas conta os caminhos. Na execução real faz commit;
2. apaga os arquivos dessas linhas;
3. reconcilia o disco: arquivo sem linha e resto da quarentena com mais de 1 hora saem.
4. apaga os prints da prévia do robô com mais de 24 h (spec 024), mesmo com o worker parado.
5. apaga o complemento e a pasta privada da MetLife pelo prazo do próprio par (6 meses
   abandonado, 12 encerrado) ou do pedido expurgado (spec 040), mesmo com o worker desligado.
6. tira do índice as provas de coleta da Justos com mais de 5 anos e apaga os arquivos que
   nenhuma coleta usa mais (spec 053).
Rodar de novo depois de restaurar um backup (a exclusão é refeita).
"""

import argparse
import shutil
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from sqlalchemy import Engine, create_engine, text

from app.db import sqlalchemy_url
from app.justos import prova
from app.publico.documentos import QUARENTENA, caminho_da_chave, raiz_uploads
from app.robos import metlife_retencao
from app.robos.previa import pastas_vencidas, raiz_estado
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
    r = executar(engine, agora)
    if r.falhas:
        raise OSError(f"Falhas no expurgo: {r.falhas}")
    return r.documentos, r.orfaos, r.leads


@dataclass
class Contagens:
    documentos: int = 0
    arquivos: int = 0
    socios: int = 0
    execucoes: int = 0
    leads: int = 0
    orfaos: int = 0
    pares_metlife: int = 0
    rodadas: int = 0
    pastas_prints: int = 0
    pastas_historico: int = 0
    provas_justos: int = 0
    arquivos_prova: int = 0
    falhas: int = 0


def executar(engine: Engine, agora: float | None = None, *, dry_run: bool = False) -> Contagens:
    r = Contagens()
    agora = time.time() if agora is None else agora
    corte = agora - IDADE_ORFAO
    with engine.connect() as conn:
        chaves = list(
            conn.execute(
                text("SELECT cadastro_expurgar_documentos(:m)"), {"m": MESES_ABANDONO}
            ).scalars()
        )
        r.execucoes = conn.execute(
            text("SELECT robo_expurgar_execucoes(:m)"), {"m": MESES_RETENCAO}
        ).scalar_one()
        r.leads = int(
            conn.execute(text("SELECT funil_expurgar_leads(:d)"), {"d": DIAS_LEADS}).scalar_one()
        )
        chaves += conn.execute(
            text("SELECT cadastro_expurgar_socios(:a, :r)"),
            {"a": MESES_ABANDONO, "r": MESES_RETENCAO},
        ).scalars()
        r.documentos = len(chaves)
        # A função devolve só chaves. As estatísticas desta transação incluem sócios sem anexo.
        r.socios = conn.execute(
            text(
                "SELECT n_tup_del FROM pg_stat_xact_user_tables "
                "WHERE relid='pedido_socios'::regclass"
            )
        ).scalar_one()
        r.pares_metlife, r.falhas = metlife_retencao.expurgar_na_transacao(
            conn, MESES_ABANDONO, MESES_RETENCAO, dry_run=dry_run, tolerar_falhas=True
        )
        r.rodadas = conn.execute(
            text("DELETE FROM robo_rodadas WHERE terminada_em < now() - interval '30 days'")
        ).rowcount
        rodadas = {str(i) for i in conn.execute(text("SELECT id FROM robo_rodadas")).scalars()}
        vivas = set(conn.execute(text("SELECT storage_chave FROM pedido_documentos")).scalars())
        if dry_run:
            conn.rollback()
        else:
            conn.commit()

    for chave in chaves:
        try:
            arquivo = caminho_da_chave(chave)
            if arquivo.exists():
                if not dry_run:
                    arquivo.unlink()
                r.arquivos += 1
        except (OSError, ValueError):
            r.falhas += 1

    # Na simulação e em caso de falha o arquivo ainda existe. Não contar duas vezes.
    vivas.update(chaves)
    raiz = raiz_uploads()
    for padrao in ("*/*", f"*/{QUARENTENA}/*"):
        for arquivo in raiz.glob(padrao):
            if str(arquivo.relative_to(raiz)) not in vivas:
                try:
                    r.orfaos += _remover_velho(arquivo, corte, dry_run)
                except OSError:
                    r.falhas += 1

    historico = raiz_estado() / "robo-historico"
    pastas: set[Path] = set()
    try:
        pastas.update(pastas_vencidas(agora))
    except OSError:
        r.falhas += 1
    for pasta in historico.glob("*/*"):
        try:
            if pasta.name not in rodadas and pasta.stat().st_mtime < corte:
                pastas.add(pasta)
        except FileNotFoundError:
            continue
        except OSError:
            r.falhas += 1
    for pasta in pastas:
        try:
            if not dry_run:
                shutil.rmtree(pasta)
            if pasta.is_relative_to(historico):
                r.pastas_historico += 1
            else:
                r.pastas_prints += 1
        except OSError:
            r.falhas += 1
    provas = prova.expurgar(engine, agora, dry_run=dry_run)
    r.provas_justos, r.arquivos_prova = provas.provas, provas.arquivos
    r.falhas += provas.falhas
    return r


def _remover_velho(arquivo: Path, corte: float, dry_run: bool = False) -> int:
    try:
        velho = arquivo.is_file() and arquivo.stat().st_mtime < corte
    except FileNotFoundError:
        return 1
    if velho:
        if not dry_run:
            arquivo.unlink(missing_ok=True)
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    url = get_settings().migration_database_url
    if not url:
        print("Defina MIGRATION_DATABASE_URL (papel crm_owner).", file=sys.stderr)
        return 2
    engine = create_engine(sqlalchemy_url(url), hide_parameters=True)
    try:
        r = executar(engine, dry_run=args.dry_run)
    finally:
        engine.dispose()
    print(" ".join(f"{k}={v}" for k, v in asdict(r).items()))
    return int(bool(r.falhas))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
