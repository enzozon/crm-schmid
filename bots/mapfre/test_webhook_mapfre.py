import json
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.request import urlopen

import bot_mapfre
from webhook_mapfre import api_webhook, entregar_evento, evento_pronto


class WebhookMapfreTest(unittest.TestCase):
    def setUp(self):
        pasta = TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        self.caixa = Path(pasta.name) / "caixa.sqlite3"
        self.crm = Path(pasta.name) / "crm.sqlite3"

    def total(self):
        with closing(sqlite3.connect(self.caixa)) as conexao:
            return conexao.execute("SELECT count(*) FROM envios").fetchone()[0]

    def test_pdf_ilegivel_em_cada_posicao_bloqueia_envio(self):
        par_id = bot_mapfre.PAR_DEMONSTRACAO
        pdf = bot_mapfre.pdf_ficticio("Teste")
        for nome in bot_mapfre.ANEXOS:
            for caso, quebrado in (
                ("cinco bytes", b"%PDF-"),
                ("fim truncado", pdf[:-30]),
                (
                    "catalogo ilegivel",
                    pdf.replace(b"/Type /Catalog", b"/Type /Invalid").replace(
                        b"/Pages 2 0 R", b"/Pages 9 0 R"
                    ),
                ),
            ):
                with self.subTest(anexo=nome, caso=caso), TemporaryDirectory() as pasta:
                    caixa = Path(pasta) / "caixa.sqlite3"
                    recursos = bot_mapfre._recursos_crm()
                    recursos[f"/cadastros/pares/{par_id}/anexos/{nome}"] = (
                        "application/pdf",
                        quebrado,
                    )
                    with (
                        patch.object(bot_mapfre, "_recursos_crm", return_value=recursos),
                        bot_mapfre.api_crm_ficticia(Path(pasta) / "crm.sqlite3") as crm_url,
                        api_webhook(caixa, crm_url) as webhook_url,
                    ):
                        codigo, resposta = entregar_evento(
                            webhook_url, evento_pronto(crm_url, par_id)
                        )
                        self.assertEqual(codigo, 409)
                        self.assertIn(nome, resposta["motivo"])
                        self.assertEqual(self.status(crm_url, par_id), "pronto_para_envio")
                        self.assertFalse(caixa.exists())

    def test_payload_crm_invalido_bloqueia_sem_encerrar_conexao(self):
        for campo, valor in (("dados", None), ("anexos", None), ("par_id", 123)):
            with self.subTest(campo=campo):
                recursos = bot_mapfre._recursos_crm()
                caminho = f"/cadastros/pares/{bot_mapfre.PAR_DEMONSTRACAO}"
                dados = json.loads(recursos[caminho][1])
                dados[campo] = valor
                recursos[caminho] = ("application/json", json.dumps(dados).encode())
                with (
                    patch.object(bot_mapfre, "_recursos_crm", return_value=recursos),
                    bot_mapfre.api_crm_ficticia(self.crm) as crm_url,
                    api_webhook(self.caixa, crm_url) as webhook_url,
                ):
                    evento = {
                        "par_id": str(bot_mapfre.PAR_DEMONSTRACAO),
                        "evento_id": str(bot_mapfre.PAR_DEMONSTRACAO),
                        "tipo": "cadastro.par.pronto_para_envio",
                        "seguradora": "mapfre",
                    }
                    codigo, resposta = entregar_evento(webhook_url, evento)
                    self.assertEqual(codigo, 409)
                    self.assertEqual(resposta["resultado"], "bloqueado")
                    self.assertFalse(self.caixa.exists())

    def test_banco_indisponivel_retorna_503(self):
        with (
            bot_mapfre.api_crm_ficticia(self.crm) as crm_url,
            api_webhook(self.caixa, crm_url) as webhook_url,
        ):
            evento = evento_pronto(crm_url, bot_mapfre.PAR_EM_ANALISE)
            with patch.object(bot_mapfre, "caixa_simulada", side_effect=sqlite3.OperationalError):
                codigo, resposta = entregar_evento(webhook_url, evento)
            self.assertEqual((codigo, resposta["resultado"]), (503, "crm_indisponivel"))
            self.assertFalse(self.caixa.exists())

    def test_crm_fica_pronto_e_entrega_o_mesmo_evento_duas_vezes(self):
        with (
            bot_mapfre.api_crm_ficticia(self.crm) as crm_url,
            api_webhook(self.caixa, crm_url) as webhook_url,
        ):
            evento = evento_pronto(crm_url, bot_mapfre.PAR_EM_ANALISE)
            primeiro = entregar_evento(webhook_url, evento)
            with patch.object(bot_mapfre, "montar_email") as montar_email:
                segundo = entregar_evento(webhook_url, evento)
                montar_email.assert_not_called()
        self.assertEqual(primeiro, (200, {"resultado": "envio_simulado", "status_crm": "enviado"}))
        self.assertEqual(segundo, (200, {"resultado": "duplicado", "status_crm": "enviado"}))
        self.assertEqual(self.total(), 1)

    def test_evento_nao_substitui_a_consulta_do_status(self):
        with (
            bot_mapfre.api_crm_ficticia(self.crm) as crm_url,
            api_webhook(self.caixa, crm_url) as webhook_url,
        ):
            evento = evento_pronto(crm_url, bot_mapfre.PAR_DEMONSTRACAO)
            evento["par_id"] = str(bot_mapfre.PAR_EM_ANALISE)
            codigo, resposta = entregar_evento(webhook_url, evento)
        self.assertEqual(codigo, 409)
        self.assertIn("em_analise", resposta["motivo"])
        self.assertFalse(self.caixa.exists())

    def test_reentrega_recupera_retorno_pendente_sem_reenviar(self):
        with (
            bot_mapfre.api_crm_ficticia(self.crm) as crm_url,
            api_webhook(self.caixa, crm_url) as webhook_url,
        ):
            evento = evento_pronto(crm_url, bot_mapfre.PAR_EM_ANALISE)
            with patch.object(bot_mapfre, "_marcar_enviado", side_effect=OSError):
                codigo, resposta = entregar_evento(webhook_url, evento)
            self.assertEqual(codigo, 503)
            self.assertEqual(resposta["resultado"], "retorno_pendente")
            self.assertEqual(self.total(), 1)
            codigo, resposta = entregar_evento(webhook_url, evento)
        self.assertEqual(codigo, 200)
        self.assertEqual(resposta["status_crm"], "enviado")
        self.assertEqual(self.total(), 1)

    def test_timeout_apos_aceite_bloqueia_reenvio_ate_reconciliar(self):
        par_id = bot_mapfre.PAR_EM_ANALISE
        with (
            bot_mapfre.api_crm_ficticia(self.crm) as crm_url,
            api_webhook(self.caixa, crm_url, simular_timeout=True) as webhook_url,
        ):
            evento = evento_pronto(crm_url, par_id)
            primeira = entregar_evento(webhook_url, evento)
            self.assertEqual(self.status(crm_url, par_id), "envio_indeterminado")
            self.assertEqual(self.total(), 1)

        with (
            bot_mapfre.api_crm_ficticia(self.crm) as crm_url,
            api_webhook(self.caixa, crm_url) as webhook_url,
            patch.object(bot_mapfre, "caixa_simulada") as provedor,
        ):
            segunda = entregar_evento(webhook_url, evento)
            self.assertEqual(self.status(crm_url, par_id), "envio_indeterminado")
            bot_mapfre.reconciliar_envio(self.caixa, crm_url, par_id)
            self.assertEqual(self.status(crm_url, par_id), "enviado")
            terceira = entregar_evento(webhook_url, evento)
            provedor.assert_not_called()
        self.assertEqual(
            primeira,
            (
                200,
                {
                    "resultado": "aguardando_reconciliacao",
                    "status_crm": "envio_indeterminado",
                },
            ),
        )
        self.assertEqual(segunda, primeira)
        self.assertEqual(terceira, (200, {"resultado": "duplicado", "status_crm": "enviado"}))
        self.assertEqual(self.total(), 1)

    def test_timeout_e_falha_no_retorno_preservam_bloqueio_local(self):
        par_id = bot_mapfre.PAR_EM_ANALISE
        with (
            bot_mapfre.api_crm_ficticia(self.crm) as crm_url,
            api_webhook(self.caixa, crm_url, simular_timeout=True) as webhook_url,
        ):
            evento = evento_pronto(crm_url, par_id)
            with patch.object(bot_mapfre, "_marcar_indeterminado", side_effect=OSError):
                codigo, _ = entregar_evento(webhook_url, evento)
            self.assertEqual(codigo, 503)
            self.assertEqual(self.status(crm_url, par_id), "pronto_para_envio")
            codigo, resposta = entregar_evento(webhook_url, evento)
            self.assertEqual(codigo, 200)
            self.assertEqual(resposta["status_crm"], "envio_indeterminado")
        self.assertEqual(self.total(), 1)

    def test_timeout_sem_aceite_espera_reconciliacao_antes_de_tentar_novamente(self):
        par_id = bot_mapfre.PAR_EM_ANALISE
        with (
            bot_mapfre.api_crm_ficticia(self.crm) as crm_url,
            api_webhook(self.caixa, crm_url, simular_timeout_sem_aceite=True) as webhook_url,
        ):
            evento = evento_pronto(crm_url, par_id)
            primeira = entregar_evento(webhook_url, evento)
            self.assertEqual(self.status(crm_url, par_id), "envio_indeterminado")
            self.assertEqual(self.total(), 0)

        with (
            bot_mapfre.api_crm_ficticia(self.crm) as crm_url,
            api_webhook(self.caixa, crm_url, simular_timeout_sem_aceite=True) as webhook_url,
            patch.object(bot_mapfre, "caixa_simulada", wraps=bot_mapfre.caixa_simulada) as provedor,
        ):
            segunda = entregar_evento(webhook_url, evento)
            provedor.assert_not_called()
            self.assertEqual(self.total(), 0)
            self.assertEqual(self.status(crm_url, par_id), "envio_indeterminado")
            self.assertEqual(
                bot_mapfre.reconciliar_envio(self.caixa, crm_url, par_id), "pronto_para_envio"
            )
            self.assertEqual(self.status(crm_url, par_id), "pronto_para_envio")
            self.assertEqual(self.total(), 0)
            provedor.assert_not_called()
            terceira = entregar_evento(webhook_url, evento)
            quarta = entregar_evento(webhook_url, evento)
            provedor.assert_called_once()

        self.assertEqual(
            primeira,
            (
                200,
                {
                    "resultado": "aguardando_reconciliacao",
                    "status_crm": "envio_indeterminado",
                },
            ),
        )
        self.assertEqual(segunda, primeira)
        self.assertEqual(terceira, (200, {"resultado": "envio_simulado", "status_crm": "enviado"}))
        self.assertEqual(quarta, (200, {"resultado": "duplicado", "status_crm": "enviado"}))
        self.assertEqual(self.total(), 1)

    def test_consulta_inconclusiva_do_provedor_nao_libera_nova_tentativa(self):
        par_id = bot_mapfre.PAR_EM_ANALISE
        with (
            bot_mapfre.api_crm_ficticia(self.crm) as crm_url,
            api_webhook(self.caixa, crm_url, simular_timeout_sem_aceite=True) as webhook_url,
        ):
            evento = evento_pronto(crm_url, par_id)
            primeira = entregar_evento(webhook_url, evento)
            with closing(sqlite3.connect(self.caixa)) as conexao, conexao:
                conexao.execute("DELETE FROM timeouts_sem_aceite")
            with self.assertRaisesRegex(ValueError, "ainda não confirmou"):
                bot_mapfre.reconciliar_envio(self.caixa, crm_url, par_id)
            with patch.object(bot_mapfre, "caixa_simulada") as provedor:
                self.assertEqual(entregar_evento(webhook_url, evento), primeira)
                provedor.assert_not_called()
            self.assertEqual(self.status(crm_url, par_id), "envio_indeterminado")
            self.assertEqual(self.total(), 0)

    def status(self, url, par_id):
        with urlopen(f"{url}/cadastros/pares/{par_id}", timeout=5) as resposta:
            return json.load(resposta)["status"]


if __name__ == "__main__":
    unittest.main()
