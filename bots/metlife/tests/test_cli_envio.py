import json

import pytest
from test_cli_documental import argumentos

from metlife_bot.cli import main
from metlife_bot.previa import preparar


def test_cli_prepara_envia_e_acompanha(pronto, portal_docs, tmp_path, capsys):
    paths, args = argumentos(pronto, tmp_path)
    req = ["--requisitos", str(paths["requisitos"])]
    assert main(["preparar-envio-documentos", str(paths["snapshot"]), *args, *req]) == 0
    hash_aprovado = json.loads(capsys.readouterr().out)["hash"]
    assert (
        main(
            [
                "enviar-documentos",
                str(paths["snapshot"]),
                *args,
                *req,
                "--hash-aprovado",
                hash_aprovado,
                "--confirmar-envio-documentos",
                "--url-local",
                portal_docs[0].base,
            ]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["situacao"] == "confirmado"
    relatorio = tmp_path / "status-privado.json"
    assert (
        main(
            [
                "acompanhar",
                str(paths["snapshot"]),
                "--diario",
                pronto[-1].path,
                "--url-local",
                portal_docs[0].base,
                "--saida-acompanhamento",
                str(relatorio),
            ]
        )
        == 0
    )
    saida = capsys.readouterr().out
    assert json.loads(saida)["classificacao"] == "revisao_manual"
    assert "Nota ficticia" not in saida
    assert json.loads(relatorio.read_text())["observacao"] == "Nota ficticia"


def test_cli_nao_envia_sem_confirmacao(pronto, portal_docs, tmp_path, capsys):
    paths, args = argumentos(pronto, tmp_path)
    assert (
        main(
            [
                "enviar-documentos",
                str(paths["snapshot"]),
                *args,
                "--requisitos",
                str(paths["requisitos"]),
                "--url-local",
                portal_docs[0].base,
            ]
        )
        == 2
    )
    assert json.loads(capsys.readouterr().out)["situacao"] == "erro"
    assert portal_docs[1]["pedidos"] == []


@pytest.mark.parametrize("homologado", [False, True])
@pytest.mark.parametrize("acao", ["gerar", "enviar-documentos", "acompanhar"])
def test_cli_recusa_portal_real_ate_homologar(
    acao, homologado, pronto, tmp_path, capsys, monkeypatch
):
    paths, args = argumentos(pronto, tmp_path)
    req = ["--requisitos", str(paths["requisitos"])]
    assert main(["preparar-envio-documentos", str(paths["snapshot"]), *args, *req]) == 0
    lote = json.loads(capsys.readouterr().out)["hash"]
    if acao == "gerar":  # o perfil no JSON também não libera
        pronto[0].config |= {
            "homologacao_metlife": True,
            "payload_cadastro": {
                "Nome": pronto[0].dados_pj["PJ_razao_social"],
                "CNPJ": pronto[0].dados_pj["PJ_cnpj"],
                "TipoPessoa": "2",
            },
        }
        paths["snapshot"].write_text(pronto[0].model_dump_json(), encoding="utf-8")
    extras = {
        "gerar": [
            *("--diario", str(tmp_path / "novo.sqlite"), "--pasta-pdf", str(tmp_path / "pdf")),
            *("--hash-aprovado", preparar(pronto[0]).hash),
            *("--confirmar-geracao", "--envio-real-ativo"),
        ],
        "enviar-documentos": [
            *(*args, *req, "--hash-aprovado", lote),
            *("--confirmar-envio-documentos", "--envio-real-ativo"),
        ],
        "acompanhar": ["--diario", pronto[-1].path, "--consulta-real-ativa"],
    }
    aberturas = []

    def navegador():
        aberturas.append(acao)
        raise ValueError("navegador_proibido_no_teste")

    for modulo in ("geracao", "portal_documental"):
        monkeypatch.setattr(f"metlife_bot.{modulo}.sync_playwright", navegador)
        if homologado:  # controle: sem a constante, estas flags chegariam ao portal real
            monkeypatch.setattr(f"metlife_bot.{modulo}.PORTAL_REAL_HOMOLOGADO", True)
    assert main([acao, str(paths["snapshot"]), *extras[acao]]) == 2
    assert bool(aberturas) is homologado
