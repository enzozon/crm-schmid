import json
from uuid import UUID

from test_documentos import confirmar

from metlife_bot.cli import main


def argumentos(pacote, tmp_path):
    s, m, r, leitor, _, diario = pacote
    paths = {}
    for nome, modelo in (("snapshot", s), ("manifesto", m), ("requisitos", r)):
        path = tmp_path / (nome + ".json")
        path.write_text(modelo.model_dump_json(), encoding="utf-8")
        paths[nome] = path
    return paths, [
        "--diario",
        diario.path,
        "--manifesto",
        str(paths["manifesto"]),
        "--pasta-documentos",
        str(leitor.raiz),
    ]


def test_cli_confirma_e_confere_documentos(pacote, tmp_path, capsys):
    paths, args = argumentos(pacote, tmp_path)
    assert (
        main(
            [
                "confirmar-assinaturas",
                str(paths["snapshot"]),
                *args,
                "--confirmar-conferencia",
                "--revisor-id",
                str(UUID(int=9)),
                "--signatarios",
                "1",
            ]
        )
        == 0
    )
    registro = json.loads(capsys.readouterr().out)
    assert registro["situacao"] == "assinatura_confirmada"
    assert (
        main(
            [
                "conferir-documentos",
                str(paths["snapshot"]),
                *args,
                "--requisitos",
                str(paths["requisitos"]),
            ]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["situacao"] == "documentacao_pronta"


def test_cli_assinatura_exige_ateste_explicito(pacote, tmp_path, capsys):
    paths, args = argumentos(pacote, tmp_path)
    assert main(["confirmar-assinaturas", str(paths["snapshot"]), *args]) == 2
    assert json.loads(capsys.readouterr().out)["situacao"] == "erro"


def test_cli_grava_rascunho_privado_sem_sobrescrever(pacote, tmp_path, capsys):
    paths, _ = argumentos(pacote, tmp_path)
    saida = tmp_path / "provisionamento.eml"
    args = [
        "rascunho-provisionamento",
        str(paths["snapshot"]),
        "--diario",
        pacote[-1].path,
        "--remetente",
        "a@example.invalid",
        "--destinatario",
        "provisionamento@exemplo.invalid",
        "--saida-eml",
        str(saida),
    ]
    assert main(args) == 0
    assert json.loads(capsys.readouterr().out)["situacao"] == "rascunho_criado"
    conteudo = saida.read_bytes()
    assert main(args) == 2
    assert saida.read_bytes() == conteudo
    assert "Corretora Ficticia" not in capsys.readouterr().out


def test_cli_revoga_assinatura(pacote, tmp_path, capsys):
    registro = confirmar(pacote)
    paths, args = argumentos(pacote, tmp_path)
    assert (
        main(
            [
                "revogar-assinatura",
                str(paths["snapshot"]),
                *args,
                "--registro-assinatura",
                registro.id,
                "--revisor-id",
                str(UUID(int=10)),
            ]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["situacao"] == "assinatura_revogada"
