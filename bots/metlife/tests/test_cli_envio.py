import json

from test_cli_documental import argumentos

from metlife_bot.cli import main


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
