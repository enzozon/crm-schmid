import hashlib
import unittest
from dataclasses import replace
from unittest.mock import Mock
from uuid import UUID

from bot_mapfre import ANEXOS, PAR_DEMONSTRACAO, montar_email, pdf_ficticio
from contrato_crm import DocumentoCRM, ParCRM, SocioMapfre, preparar_pedido


class ContratoCRMTest(unittest.TestCase):
    def setUp(self):
        self.tenant = UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")
        self.par = PAR_DEMONSTRACAO
        self.documentos = tuple(
            DocumentoCRM(
                UUID(int=i + 1),
                nome,
                "application/pdf",
                len(pdf_ficticio(titulo)),
                hashlib.sha256(pdf_ficticio(titulo)).hexdigest(),
                "ok",
            )
            for i, (nome, titulo) in enumerate(ANEXOS.items())
        )
        self.snapshot = ParCRM(
            self.tenant,
            self.par,
            UUID(int=10),
            "mapfre",
            "pronto_para_envio",
            "v1",
            "Corretora Fictícia Ltda.",
            "00000000000000",
            "SUSEP-DEMO",
            SocioMapfre("Sócio Fictício", "00000000000", "socio@example.invalid", "00000000000"),
            self.documentos,
            aceite_mapfre=True,
            duplicado=False,
        )
        self.crm = Mock()
        self.crm.consultar_par.return_value = self.snapshot
        self.crm.baixar_documento.side_effect = lambda tenant, pedido, documento: pdf_ficticio(
            ANEXOS[next(d.nome for d in self.documentos if d.id == documento)]
        )

    def test_prepara_os_sete_campos_e_quatro_pdfs_com_remetente_definido(self):
        preparado = preparar_pedido(self.crm, self.tenant, self.par)
        self.assertIn(b"hevelyn@tschmid.com.br", montar_email(preparado.pedido))
        self.assertEqual(preparado.versao, "v1")
        self.assertEqual(self.crm.baixar_documento.call_count, 4)

    def test_bloqueios_antes_do_download(self):
        casos = (
            replace(self.snapshot, tenant_id=UUID(int=2)),
            replace(self.snapshot, par_id=UUID(int=2)),
            replace(self.snapshot, seguradora="excelsior"),
            replace(self.snapshot, status="solicitado"),
            replace(self.snapshot, aceite_mapfre=False),
            replace(self.snapshot, duplicado=True),
            replace(self.snapshot, socio=None),
            replace(self.snapshot, documentos=self.documentos[:-1]),
            replace(
                self.snapshot,
                documentos=(
                    replace(self.documentos[0], situacao="quarentena"),
                    *self.documentos[1:],
                ),
            ),
        )
        for snapshot in casos:
            with self.subTest(snapshot=snapshot):
                self.crm.consultar_par.return_value = snapshot
                with self.assertRaises(ValueError):
                    preparar_pedido(self.crm, self.tenant, self.par)
                self.crm.baixar_documento.assert_not_called()

    def test_hash_divergente_e_pdf_truncado_bloqueiam_preparacao(self):
        self.crm.baixar_documento.side_effect = None
        self.crm.baixar_documento.return_value = b"%PDF-"
        with self.assertRaises(ValueError):
            preparar_pedido(self.crm, self.tenant, self.par)
        quebrado = replace(
            self.documentos[0],
            tamanho=5,
            sha256=hashlib.sha256(b"%PDF-").hexdigest(),
        )
        self.crm.consultar_par.return_value = replace(
            self.snapshot,
            documentos=(quebrado, *self.documentos[1:]),
        )
        self.crm.baixar_documento.side_effect = lambda tenant, pedido, documento: (
            b"%PDF-"
            if documento == quebrado.id
            else pdf_ficticio(ANEXOS[next(d.nome for d in self.documentos if d.id == documento)])
        )
        with self.assertRaisesRegex(ValueError, "PDF"):
            preparar_pedido(self.crm, self.tenant, self.par)

    def test_versao_do_crm_mudou_durante_os_downloads(self):
        self.crm.consultar_par.side_effect = [
            self.snapshot,
            replace(self.snapshot, versao="v2"),
        ]
        with self.assertRaisesRegex(ValueError, "mudou"):
            preparar_pedido(self.crm, self.tenant, self.par)


if __name__ == "__main__":
    unittest.main()
