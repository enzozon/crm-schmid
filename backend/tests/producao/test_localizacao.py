"""Comando localizar-corretoras (spec 049): arquivo CNEFE inventado e corretoras fictícias."""

import json
import re
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import Engine, text

from app.cli import main
from app.producao.regioes import localizacao as loc
from app.producao.regioes.municipios import Municipio
from tests.test_carteira_db import gerar_cnpj, inserir_corretor
from tests.test_producao_db import Pessoa
from tests.test_producao_db import equipe as equipe

VITORIA, SERRA = "3205309", "3205002"
CAB = [*loc.COLUNAS, "DSC_ESTABELECIMENTO"]


def linha(mun: str, cep: str, local: str, rua: str, num: object, lat: float, lng: float) -> str:
    tipo, _, nome = rua.partition(" ")
    return ";".join(
        ["32", mun, cep, local, tipo, "", nome, str(num), str(lat), str(lng), "1", "SEGREDO"]
    )


def cnefe(tmp_path: Path, *extras: str) -> Path:
    linhas = [
        linha(
            VITORIA,
            "29050100",
            "PRAIA FICTICIA",
            "AVENIDA NOSSA SENHORA DA PENHA",
            10,
            -20.3,
            -40.3,
        ),
        linha(
            VITORIA,
            "29050100",
            "PRAIA FICTICIA",
            "AVENIDA NOSSA SENHORA DA PENHA",
            30,
            -20.302,
            -40.302,
        ),
        # número igual em CEP diferente, perto: vale o nível 2
        linha(VITORIA, "29050200", "PRAIA FICTICIA", "RUA DOUTOR TESTE", 5, -20.31, -40.31),
        # duas "Rua A" distantes no mesmo município
        linha(VITORIA, "29051000", "LONGE", "RUA A", 1, -20.2, -40.2),
        linha(VITORIA, "29052001", "PERTO", "RUA A", 1, -20.35, -40.35),
        # localidade com um endereço só
        linha(VITORIA, "29053001", "SITIO ISOLADO", "RUA UNICA", 7, -20.271234, -40.281234),
        linha(SERRA, "29160000", "CENTRO", "RUA CENTRAL", 3, -20.12, -40.31),
        *(
            linha(VITORIA, "29054001", "BAIRRO FICTICIO", "RUA CHEIA", n, -20.25 - n / 1e5, -40.25)
            for n in range(1, 31)
        ),
        *extras,
    ]
    arquivo = tmp_path / "cnefe.csv"
    arquivo.write_text("\n".join([";".join(CAB), *linhas]) + "\n", encoding="utf-8")
    return arquivo


@pytest.fixture
def base(owner_engine: Engine, equipe: dict[str, Pessoa]) -> dict[str, UUID]:
    g, dono = equipe["gestor"], equipe["comercial"].id
    vitoria: dict[str, Any] = {"cidade": "Vitória/ES", "uf": "ES"}
    penha = {**vitoria, "logradouro": "Av. N. Sra. da Penha", "cep": "29050-100"}
    cheia = {**vitoria, "logradouro": "Rua Cheia", "numero": "4", "cep": "29054001"}
    casos: dict[str, dict[str, Any]] = {
        "cep_exato": {**penha, "numero": "10"},
        "rua_numero": {**vitoria, "logradouro": "R Dr. Teste", "numero": "05", "cep": "29059999"},
        "mesma_rua": {**penha, "numero": "9999"},
        "homonima": {**vitoria, "logradouro": "Rua A", "numero": "1", "cep": "29059999"},
        "cep_unico": {
            "cidade": "Serra",
            "uf": "ES",
            "logradouro": "Rua Central",
            "numero": "3",
            "cep": "29160000",
        },
        "receita_diverge": {
            **penha,
            "numero": "10",
            "municipio_receita": "Serra",
            "uf_receita": "ES",
        },
        "fora": {"cidade": "Rio", "uf": "RJ"},
        "sem": {"cidade": "Inexistente", "uf": "ES"},
        "cpf_bairro": {**cheia, "tipo": "pf", "bairro": "Bairro Fictício"},
        "cpf_isolado": {
            **vitoria,
            "tipo": "pf",
            "logradouro": "Rua Única",
            "numero": "7",
            "cep": "29053001",
            "bairro": "Sítio Isolado",
        },
        "cpf_sem_bairro": {**cheia, "tipo": "pf"},
    }
    with owner_engine.begin() as c:
        return {
            nome: inserir_corretor(
                c,
                g.tenant,
                dono,
                f"{n:02}0000001",
                **{
                    "tipo": "pj",
                    "nome": f"Fictícia {nome}",
                    **({} if "tipo" in campos else {"documento": gerar_cnpj(f"{n:02}0000000001")}),
                    **campos,
                },
            )
            for n, (nome, campos) in enumerate(casos.items(), 11)
        }


def gravadas(engine: Engine) -> dict[UUID, tuple[int, float, float]]:
    with engine.connect() as c:
        return {
            r.corretor_id: (r.precisao, float(r.latitude), float(r.longitude))
            for r in c.execute(text("SELECT * FROM corretor_localizacao"))
        }


def test_niveis_e_saida_so_com_contagens(
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    base: dict[str, UUID],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    arquivo = cnefe(tmp_path, "linha;quebrada", "32;x;y")
    comando = ["localizar-corretoras", "--arquivo", str(arquivo)]
    assert main(comando) == 2  # dois inquilinos: exige --tenant
    capsys.readouterr()
    comando += ["--tenant", str(equipe["gestor"].tenant)]
    esperado = {
        "gravado": False,
        "linhas_lidas": 39,
        "linhas_ignoradas": 2,
        "corretoras": 11,
        "exatas": 2,
        "aproximadas": {"mesma_rua": 2, "localidade": 1, "municipio": 4},
        "fora_es": 1,
        "sem_localizacao": 1,
        "mudaram_durante_a_leitura": 0,
    }
    assert main(comando) == 0
    saida = capsys.readouterr()
    assert json.loads(saida.out) == esperado and not saida.err
    assert gravadas(owner_engine) == {}

    for _ in range(2):  # repetir não duplica
        assert main([*comando, "--gravar"]) == 0
        saida = capsys.readouterr()
        assert json.loads(saida.out) == {**esperado, "gravado": True}
        assert not saida.err and not caplog.text
        assert not re.search("fict|penha|segredo|-20|-40|vit", saida.out, re.I)

    achadas = gravadas(owner_engine)
    por_nome = {nome: achadas.get(id) for nome, id in base.items()}
    assert por_nome["cep_exato"] == (1, -20.3, -40.3)
    assert por_nome["rua_numero"] == (2, -20.31, -40.31)
    assert por_nome["mesma_rua"] == (3, -20.301, -40.301)
    assert por_nome["cep_unico"] == (3, -20.12, -40.31)  # não conta como exato
    centro_vitoria, centro_serra = (5, -20.278718, -40.297431), (5, -20.12812, -40.301608)
    assert por_nome["homonima"] == centro_vitoria
    assert por_nome["receita_diverge"] == centro_serra
    assert por_nome["fora"] is por_nome["sem"] is None
    # CPF com endereço completo: só o centro da localidade, e nunca o de um endereço isolado
    assert por_nome["cpf_bairro"] == (4, -20.25, -40.25)
    assert por_nome["cpf_isolado"] == por_nome["cpf_sem_bairro"] == centro_vitoria


def test_cpf_nao_procura_rua() -> None:
    municipios = {"vitoria": Municipio(3205309, "Vitória", "a", "b", -20.0, -40.0)}
    c = dict.fromkeys(["bairro_receita", "municipio_receita", "uf_receita"])
    dados = {
        **c,
        "id": UUID(int=1),
        "hash": "",
        "tipo": "pf",
        "cep": "29050100",
        "logradouro": "Rua X",
        "numero": "1",
        "bairro": "Centro",
        "cidade": "Vitória",
        "uf": "ES",
    }
    assert [n for n, _ in loc.alvo(dados, municipios).chaves] == [4]
    assert [n for n, _ in loc.alvo({**dados, "tipo": "pj"}, municipios).chaves] == [1, 2, 3, 3, 4]


def test_arquivo_ruim_nao_grava_nem_mostra_conteudo(
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    base: dict[str, UUID],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    tenant = str(equipe["gestor"].tenant)

    def rodar(arquivo: Path) -> int:
        return main(
            ["localizar-corretoras", "--arquivo", str(arquivo), "--tenant", tenant, "--gravar"]
        )

    assert rodar(cnefe(tmp_path)) == 0
    antes = gravadas(owner_engine)
    capsys.readouterr()
    ruim = tmp_path / "MARCADOR.csv"
    assert rodar(ruim) == 1
    for conteudo in (
        "",
        "MARCADOR;x\n1;2\n",
        ";".join(CAB) + "\n" + "MARCADOR;" * 11 + "x\n",
        ";".join(CAB) + "\n" + "MARCADOR" * 20_000 + "\n",
    ):
        ruim.write_text(conteudo)
        assert rodar(ruim) == 1
    saida = capsys.readouterr()
    assert not saida.out and "MARCADOR" not in saida.err
    assert gravadas(owner_engine) == antes and antes


def test_endereco_mudou_durante_a_leitura(
    owner_engine: Engine, equipe: dict[str, Pessoa], base: dict[str, UUID], tmp_path: Path
) -> None:
    tenant, arquivo = equipe["gestor"].tenant, cnefe(tmp_path)
    ler = loc.Pontos.ler

    def ler_com_edicao(self: loc.Pontos, entrada: Any) -> None:
        ler(self, entrada)
        with owner_engine.begin() as c:
            c.execute(
                text("UPDATE corretores SET numero = '30' WHERE id = :c"), {"c": base["cep_exato"]}
            )

    with pytest.MonkeyPatch.context() as m:
        m.setattr(loc.Pontos, "ler", ler_com_edicao)
        resultado = loc.localizar(owner_engine, tenant, arquivo, True)
    assert resultado["mudaram_durante_a_leitura"] == 1
    assert base["cep_exato"] not in gravadas(owner_engine)
    # recalcula na próxima rodada; quem perdeu o município sai
    with owner_engine.begin() as c:
        c.execute(
            text("UPDATE corretores SET cidade = 'Inexistente' WHERE id = :c"),
            {"c": base["mesma_rua"]},
        )
    loc.localizar(owner_engine, tenant, arquivo, True)
    achadas = gravadas(owner_engine)
    assert achadas[base["cep_exato"]] == (1, -20.302, -40.302)
    assert base["mesma_rua"] not in achadas


def test_erro_de_banco_nao_mostra_dado(
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    base: dict[str, UUID],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(loc, "posicionar", lambda a, p: loc.Posicao(a, -99.123456, -40.0, 1))
    comando = ["localizar-corretoras", "--arquivo", str(cnefe(tmp_path)), "--gravar"]
    assert main([*comando, "--tenant", str(equipe["gestor"].tenant)]) == 1
    saida = capsys.readouterr()
    assert (saida.out, saida.err) == ("", "Falha de banco na localização.\n")


def test_leitura_em_fluxo_guarda_so_o_procurado(tmp_path: Path) -> None:
    chave = (3, 3205309, "rua doutor teste")
    pontos = loc.Pontos([chave])

    def arquivo() -> Any:
        yield (";".join(CAB) + "\r\n").encode("utf-8-sig")
        for n in range(20_000):
            nome = "RUA DOUTOR TESTÉ" if n % 2 else "RUA OUTRA"
            yield (linha(VITORIA, "29050200", "L", nome, n, -20.3, -40.3) + "\r\n").encode(
                "latin-1" if n % 4 == 1 else "utf-8"
            )

    pontos.ler(arquivo())
    assert (pontos.lidas, pontos.ignoradas) == (20_000, 0)
    assert list(pontos.achados) == [chave] and len(pontos.achados[chave][0]) == 10_000
