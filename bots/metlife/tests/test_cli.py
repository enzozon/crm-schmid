import json

from metlife_bot.cli import main


def test_cli_saida_sem_valores_pessoais(dados, tmp_path, capsys):
    arquivo = tmp_path / "snapshot.json"
    arquivo.write_text(json.dumps(dados), encoding="utf-8")
    assert main(["validar", str(arquivo)]) == 0
    saida = capsys.readouterr().out
    assert "Corretora Ficticia" not in saida
    assert json.loads(saida)["situacao"] == "validado"


def test_cli_erro_nao_expoe_entrada(tmp_path, capsys):
    arquivo = tmp_path / "snapshot.json"
    arquivo.write_text('{"cpf":"segredo"}', encoding="utf-8")
    assert main(["validar", str(arquivo)]) == 2
    assert "segredo" not in capsys.readouterr().out


def test_cli_geracao_exige_confirmacao(dados, tmp_path, capsys):
    arquivo = tmp_path / "snapshot.json"
    arquivo.write_text(json.dumps(dados), encoding="utf-8")
    assert main(["gerar", str(arquivo)]) == 2
    assert json.loads(capsys.readouterr().out)["situacao"] == "erro"
