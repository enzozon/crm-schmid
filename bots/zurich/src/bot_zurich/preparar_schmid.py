"""Worker documental a instalar dentro do backend Schmid. Não envia à Zurich."""
import argparse
import json
import time
from datetime import date
from importlib import import_module
from uuid import UUID

from sqlalchemy import create_engine, text

from .extracao import ExtratorAnthropic
from .modelos import Documento, Evidencia
from .orcamento_crm import ExtracaoOrcada, OrcamentoSchmid
from .preparo_crm import preparar_um
from .runtime_schmid import RuntimeSchmid


TIMEOUT_IA_S = 120.0  # por documento; o padrão do SDK é 10 minutos


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--uma-vez", action="store_true")
    parser.add_argument("--intervalo", type=float, default=30)
    parser.add_argument("--habilitar-ia", action="store_true")
    args = parser.parse_args()
    if args.intervalo <= 0:
        parser.error("intervalo deve ser positivo")
    try:
        import_module("app.robos").configurar_logs()
        settings_mod = import_module("app.settings")
        db_mod = import_module("app.db")
        settings = settings_mod.get_settings()
    except ImportError:
        print(json.dumps({"situacao": "crm_nao_disponivel"}))
        return 2
    if not settings.migration_database_url or not args.habilitar_ia:
        print(json.dumps({"situacao": "configuracao_ou_ia_desabilitada"}))
        return 2
    engine = create_engine(
        db_mod.sqlalchemy_url(settings.migration_database_url), hide_parameters=True,
    )
    try:
        with engine.connect() as conn:
            registrado = conn.execute(text("SELECT seguradora_tem_robo('zurich')")).scalar_one()
        if not registrado:
            print(json.dumps({"situacao": "zurich_nao_registrada_no_crm"}))
            return 2
        runtime = RuntimeSchmid(engine)
        batimento = import_module("app.robos.batimento")
        canario = import_module("app.robos.canario_zurich")
        agenda = import_module("app.robos.suhai").AgendaCanario()
        dia_util = import_module("app.robos.canario").dia_util
        # Fora de produção nunca abre o site real.
        pagina = canario.conferir_pagina if settings.app_env == "production" else None
        orcamento = OrcamentoSchmid(engine)
        orcamento.api.silenciar_logs_sdk()
        import anthropic
        with anthropic.Anthropic(max_retries=0, timeout=TIMEOUT_IA_S) as cliente:
            extrator = ExtratorAnthropic(cliente, orcamento.cfg.modelo)
            orcada = ExtracaoOrcada(extrator.extrair, orcamento)

            def extrair(tenant: UUID, documento: Documento) -> dict[str, Evidencia]:
                # Três leituras lentas passariam dos 5 minutos do robo_parado.
                batimento.bater(engine, "zurich", "ok")
                return orcada(tenant, documento)

            ultima_batida = float("-inf")
            while True:
                if time.monotonic() - ultima_batida >= 60:
                    batimento.bater(engine, "zurich", "ok")
                    ultima_batida = time.monotonic()
                # Antes da fila, como nos outros robôs: depois de uma correção, o teste verde
                # libera o preparo que a falha anterior bloquearia.
                if agenda.devido(time.monotonic()) and dia_util(date.today()):
                    ok = canario.verificar_canario(engine, pagina)
                    agenda.registrar(ok, time.monotonic(), date.today())
                situacao = preparar_um(runtime, extrair, date.today())
                if situacao is not None:
                    print(json.dumps({"situacao": situacao}), flush=True)
                    continue
                if args.uma_vez:
                    return 0
                time.sleep(args.intervalo)
    except Exception:
        # Nenhuma mensagem do SDK/banco com dados/credenciais vai para stdout.
        print(json.dumps({"situacao": "worker_indisponivel"}))
        return 2
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())

