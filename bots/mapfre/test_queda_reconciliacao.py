"""Regressão P2. Os processos filhos usam somente HTTP local e bancos temporários."""

import json
import os
import sqlite3
import subprocess
import sys
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.request import urlopen

import bot_mapfre as bot
from webhook_mapfre import api_webhook, entregar_evento, evento_pronto


def simular_processo(pasta: Path, fase: str):
    caixa = pasta / "caixa.sqlite3"
    par = bot.PAR_EM_ANALISE
    evento_salvo = pasta / "evento.json"
    with bot.api_crm_ficticia(pasta / "crm.sqlite3") as url:

        def status():
            with urlopen(f"{url}/cadastros/pares/{par}", timeout=5) as resposta:
                return json.load(resposta)["status"]

        if fase != "reiniciar":
            with api_webhook(caixa, url, simular_timeout_sem_aceite=True) as webhook:
                evento = evento_pronto(url, par)
                evento_salvo.write_text(json.dumps(evento), encoding="utf-8")
                assert entregar_evento(webhook, evento)[1]["status_crm"] == bot.INDETERMINADO

            def cair(conexao, caminho, par_id, dados):
                assert par_id == par and dados == {"para": bot.PRONTO, "reconciliar": True}
                if fase == "antes_da_resposta":
                    conexao.request(
                        "POST",
                        f"{caminho}/status",
                        body=json.dumps(dados),
                        headers={"Content-Type": "application/json"},
                    )
                    # O GET confirma a gravação pelo servidor antes de abandonar a resposta do POST.
                    assert status() == bot.PRONTO
                os._exit(73)

            with patch.object(bot, "_alterar_status", side_effect=cair):
                bot.reconciliar_envio(caixa, url, par)
            raise AssertionError("O ponto de queda não foi atingido.")

        inicial = status()
        evento = json.loads(evento_salvo.read_text(encoding="utf-8"))
        with (
            api_webhook(caixa, url) as webhook,
            patch.object(bot, "caixa_simulada", wraps=bot.caixa_simulada) as provedor,
        ):
            if inicial == bot.INDETERMINADO:
                with patch.object(bot, "_alterar_status", side_effect=OSError):
                    assert entregar_evento(webhook, evento)[0] == 503
                provedor.assert_not_called()
                assert status() == bot.INDETERMINADO
            entregas = [entregar_evento(webhook, evento) for _ in range(2)]
        print(json.dumps([inicial, entregas, provedor.call_count, status()]))


class QuedaReconciliacaoTest(unittest.TestCase):
    def test_queda_e_reentrega_em_processos_novos(self):
        for fase, inicial in (
            ("antes_do_post", bot.INDETERMINADO),
            ("antes_da_resposta", bot.PRONTO),
        ):
            with self.subTest(fase=fase), TemporaryDirectory() as pasta:
                comando = [sys.executable, "-B", str(Path(__file__).resolve()), pasta]
                queda = subprocess.run([*comando, fase], capture_output=True, text=True, timeout=30)
                self.assertEqual(queda.returncode, 73, queda.stderr)
                caixa = Path(pasta) / "caixa.sqlite3"
                with closing(sqlite3.connect(caixa)) as db:
                    for tabela, total in (
                        ("envios", 0),
                        ("confirmacoes_perdidas", 0),
                        ("timeouts_sem_aceite", 1),
                    ):
                        self.assertEqual(
                            db.execute(f"SELECT count(*) FROM {tabela}").fetchone()[0], total
                        )
                volta = subprocess.run(
                    [*comando, "reiniciar"], capture_output=True, text=True, timeout=30
                )
                self.assertEqual(volta.returncode, 0, volta.stderr)
                antes, entregas, chamadas, fim = json.loads(volta.stdout)
                self.assertEqual(antes, inicial)
                self.assertEqual(
                    entregas,
                    [
                        [200, {"resultado": "envio_simulado", "status_crm": bot.ENVIADO}],
                        [200, {"resultado": "duplicado", "status_crm": bot.ENVIADO}],
                    ],
                )
                self.assertEqual((chamadas, fim), (1, bot.ENVIADO))
                with closing(sqlite3.connect(caixa)) as db:
                    self.assertEqual(db.execute("SELECT count(*) FROM envios").fetchone()[0], 1)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[2] in {"antes_do_post", "antes_da_resposta", "reiniciar"}:
        simular_processo(Path(sys.argv[1]), sys.argv[2])
    else:
        unittest.main()
