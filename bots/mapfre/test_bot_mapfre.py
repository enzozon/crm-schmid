import json
import sqlite3
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from email import policy
from email.parser import BytesParser
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.request import urlopen
from uuid import UUID

import bot_mapfre
from bot_mapfre import caixa_simulada, pedido_ficticio

PAR_ID = UUID("11111111-1111-4111-8111-111111111111")
OUTRO_PAR = UUID("22222222-2222-4222-8222-222222222222")


class BotMapfreTest(unittest.TestCase):
    def setUp(self):
        pasta = TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        self.caixa = Path(pasta.name) / "caixa.sqlite3"
        self.crm = Path(pasta.name) / "crm.sqlite3"

    def total(self):
        with closing(sqlite3.connect(self.caixa)) as conexao:
            return conexao.execute("SELECT count(*) FROM envios").fetchone()[0]

    def test_mensagem_tem_os_sete_campos_e_os_quatro_anexos(self):
        pedido = pedido_ficticio(PAR_ID)
        resultado = caixa_simulada(self.caixa, pedido)
        mensagem = BytesParser(policy=policy.default).parsebytes(resultado.eml)
        corpo = mensagem.get_body(preferencelist=("plain",)).get_content()
        for campo, valor in {
            "RAZÃO SOCIAL": pedido.razao_social,
            "CNPJ": pedido.cnpj,
            "SUSEP": pedido.susep,
            "NOME": pedido.socio_nome,
            "CPF": pedido.socio_cpf,
            "E-MAIL": pedido.socio_email,
            "TELEFONE": pedido.socio_telefone,
        }.items():
            self.assertIn(f"{campo}: {valor}", corpo.splitlines())
        self.assertEqual(mensagem["X-Par-Id"], str(PAR_ID))
        self.assertEqual(mensagem["From"].addresses[0].addr_spec, "hevelyn@tschmid.com.br")
        self.assertEqual(mensagem["To"].addresses[0].domain, "example.invalid")
        anexos = list(mensagem.iter_attachments())
        self.assertEqual(
            [anexo.get_filename() for anexo in anexos],
            ["formulario_mapfre.pdf", "contrato_social.pdf", "cartao_cnpj.pdf", "cartao_susep.pdf"],
        )
        for anexo in anexos:
            self.assertEqual(anexo.get_content_type(), "application/pdf")
            self.assertTrue(anexo.get_payload(decode=True).startswith(b"%PDF-"))

    def test_reexecucao_preserva_a_mensagem_original(self):
        pedido = pedido_ficticio(PAR_ID)
        primeiro = caixa_simulada(self.caixa, pedido)
        segundo = caixa_simulada(self.caixa, replace(pedido, socio_nome="Outro nome fictício"))
        self.assertTrue(primeiro.registrado)
        self.assertFalse(segundo.registrado)
        self.assertEqual(primeiro.eml, segundo.eml)
        self.assertEqual(self.total(), 1)

    def test_pares_distintos_geram_mensagens_distintas(self):
        for par_id in (PAR_ID, OUTRO_PAR):
            self.assertTrue(caixa_simulada(self.caixa, pedido_ficticio(par_id)).registrado)
        self.assertEqual(self.total(), 2)

    def test_execucoes_concorrentes_registram_um_envio(self):
        pedido = pedido_ficticio(PAR_ID)
        with ThreadPoolExecutor(max_workers=2) as executor:
            tentativas = [executor.submit(caixa_simulada, self.caixa, pedido) for _ in range(2)]
            resultados = [tentativa.result() for tentativa in tentativas]
        self.assertEqual(sum(resultado.registrado for resultado in resultados), 1)
        self.assertEqual(resultados[0].eml, resultados[1].eml)
        self.assertEqual(self.total(), 1)

    def test_dados_incompletos_impedem_o_envio(self):
        pedido = pedido_ficticio(PAR_ID)
        for incompleto in (
            replace(pedido, socio_cpf=""),
            replace(pedido, anexos=pedido.anexos[:-1]),
        ):
            with self.assertRaises(ValueError):
                caixa_simulada(self.caixa, incompleto)
        self.assertFalse(self.caixa.exists())

    def test_crm_busca_por_par_id_e_registra_um_envio(self):
        with bot_mapfre.api_crm_ficticia(self.crm) as url:
            primeiro = bot_mapfre.processar_par(self.caixa, url, PAR_ID)
            self.assertEqual(self._status_crm(url), "enviado")
        with (
            bot_mapfre.api_crm_ficticia(self.crm) as url,
            patch.object(bot_mapfre, "montar_email") as montar_email,
        ):
            self.assertEqual(self._status_crm(url), "enviado")
            segundo = bot_mapfre.processar_par(self.caixa, url, PAR_ID)
            montar_email.assert_not_called()
        self.assertTrue(primeiro.registrado)
        self.assertFalse(segundo.registrado)
        self.assertEqual(self.total(), 1)
        mensagem = BytesParser(policy=policy.default).parsebytes(primeiro.eml)
        self.assertEqual(mensagem["X-Par-Id"], str(PAR_ID))
        self.assertEqual(len(list(mensagem.iter_attachments())), 4)

    def test_reenvia_apenas_status_quando_retorno_ao_crm_falha(self):
        with bot_mapfre.api_crm_ficticia(self.crm) as url:
            with patch.object(bot_mapfre, "_marcar_enviado", side_effect=OSError):
                with self.assertRaises(bot_mapfre.RetornoPendente):
                    bot_mapfre.processar_par(self.caixa, url, PAR_ID)
            self.assertEqual(self._status_crm(url), "pronto_para_envio")
            self.assertEqual(self.total(), 1)
            with patch.object(bot_mapfre, "montar_email") as montar_email:
                resultado = bot_mapfre.processar_par(self.caixa, url, PAR_ID)
                montar_email.assert_not_called()
            self.assertFalse(resultado.registrado)
            self.assertEqual(self._status_crm(url), "enviado")
            self.assertEqual(self.total(), 1)

    def _status_crm(self, url, par_id=PAR_ID):
        with urlopen(f"{url}/cadastros/pares/{par_id}", timeout=5) as resposta:
            return json.load(resposta)["status"]

    def test_crm_bloqueia_par_em_analise_sem_montar_email(self):
        self._verificar_bloqueio(
            bot_mapfre.PAR_EM_ANALISE,
            "em_analise",
        )

    def test_crm_bloqueia_par_pronto_com_anexo_faltante(self):
        self._verificar_bloqueio(
            bot_mapfre.PAR_SEM_ANEXO,
            "cartao_susep.pdf",
        )

    def test_crm_bloqueia_par_desconhecido(self):
        self._verificar_bloqueio(UUID(int=999), "não encontrado")

    def test_crm_bloqueia_quando_pdf_listado_nao_baixa(self):
        recursos = bot_mapfre._recursos_crm()
        del recursos[f"/cadastros/pares/{PAR_ID}/anexos/cartao_susep.pdf"]
        with patch.object(bot_mapfre, "_recursos_crm", return_value=recursos):
            self._verificar_bloqueio(PAR_ID, r"cartao_susep\.pdf não encontrado")

    def _verificar_bloqueio(self, par_id, motivo):
        with (
            bot_mapfre.api_crm_ficticia(self.crm) as url,
            patch.object(bot_mapfre, "montar_email") as montar_email,
        ):
            with self.assertRaisesRegex(ValueError, motivo):
                bot_mapfre.processar_par(self.caixa, url, par_id)
        montar_email.assert_not_called()
        self.assertFalse(self.caixa.exists())


if __name__ == "__main__":
    unittest.main()
