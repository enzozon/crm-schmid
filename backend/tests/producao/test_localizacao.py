"""Comando localizar-corretoras (spec 049): arquivo CNEFE inventado e corretoras fictícias."""

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from app import cli
from app.cli import main
from app.producao.regioes import localizacao as loc
from app.producao.regioes.municipios import Municipio
from app.settings import get_settings
from tests.test_carteira_db import gerar_cnpj, inserir_corretor
from tests.test_producao_db import Pessoa
from tests.test_producao_db import equipe as equipe

VITORIA, SERRA = "3205309", "3205002"
CAB = [*loc.COLUNAS, "DSC_ESTABELECIMENTO"]
MIGRACAO = Path(__file__).parents[2] / "alembic/versions/0068_municipios_es.py"
ES = re.findall(r"\((32\d{5}), '", MIGRACAO.read_text(encoding="utf-8"))
MINIMO_REAL = getattr(loc, "MINIMO_LINHAS", 0)


@pytest.fixture(autouse=True)
def arquivo_pequeno(monkeypatch: pytest.MonkeyPatch) -> None:
    """O arquivo fictício tem os 78 municípios, mas não os milhões de linhas do IBGE."""
    monkeypatch.setattr(loc, "MINIMO_LINHAS", 1, raising=False)


def linha(
    mun: str, cep: str, local: str, rua: str, num: object, lat: float, lng: float, nv: int = 1
) -> str:
    tipo, _, nome = rua.partition(" ")
    return ";".join(
        ["32", mun, cep, local, tipo, "", nome, str(num), str(lat), str(lng), str(nv), "SEGREDO"]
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
        # uma linha sem rua por município: o arquivo tem de cobrir o estado todo
        *(linha(m, "29000001", "PREENCHIMENTO", "", 0, -20.0, -40.0) for m in ES),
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
        "da_receita": {
            "municipio_receita": "VITORIA",
            "uf_receita": "ES",
            "logradouro_receita": "AVENIDA NOSSA SENHORA DA PENHA",
            "numero_receita": "30",
            "cep_receita": "29050100",
            "numero": "10",  # sem rua no cadastro, o número dele não entra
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
        "linhas_lidas": 117,
        "linhas_ignoradas": 2,
        "corretoras": 12,
        "exatas": 3,
        "aproximadas": {"mesma_rua": 2, "localidade": 1, "municipio": 4},
        "motivos": {
            "mesma_rua": {"cep_unico": 1, "numero_nao_achado": 1},
            "localidade": {"cpf": 1},
            "municipio": {"cidade_diverge": 1, "cpf": 2, "rua_nao_achada": 1},
        },
        "no_trecho_da_rua": 0,
        "promovidas_no_cep_unico": 0,
        "posicoes_que_mudariam": 10,
        "origem_do_endereco": {
            "cadastro": {"exatas": 2, "aproximadas": 4},
            "receita": {"exatas": 1, "aproximadas": 0},
        },
        "fora_es": 1,
        "sem_localizacao": 1,
        "mudaram_durante_a_leitura": 0,
    }
    assert main(comando) == 0
    saida = capsys.readouterr()
    assert json.loads(saida.out) == esperado and not saida.err
    assert gravadas(owner_engine) == {}

    for mudariam in (10, 0):  # repetir não duplica
        assert main([*comando, "--gravar"]) == 0
        saida = capsys.readouterr()
        gravado = {**esperado, "gravado": True, "posicoes_que_mudariam": mudariam}
        assert json.loads(saida.out) == gravado
        assert not saida.err and not caplog.text
        assert not re.search("fict|penha|segredo|-20|-40|vit|2905", saida.out, re.I)

    achadas = gravadas(owner_engine)
    por_nome = {nome: achadas.get(id) for nome, id in base.items()}
    assert por_nome["cep_exato"] == (1, -20.3, -40.3)
    assert por_nome["rua_numero"] == (2, -20.31, -40.31)
    assert por_nome["da_receita"] == (1, -20.302, -40.302)
    assert por_nome["mesma_rua"] == (3, -20.301, -40.301)
    assert por_nome["cep_unico"] == (3, -20.12, -40.31)  # não conta como exato
    centro_vitoria, centro_serra = (5, -20.278718, -40.297431), (5, -20.12812, -40.301608)
    assert por_nome["homonima"] == centro_vitoria
    assert por_nome["receita_diverge"] == centro_serra
    assert por_nome["fora"] is por_nome["sem"] is None
    # CPF com endereço completo: só o centro da localidade, e nunca o de um endereço isolado
    assert por_nome["cpf_bairro"] == (4, -20.25, -40.25)
    assert por_nome["cpf_isolado"] == por_nome["cpf_sem_bairro"] == centro_vitoria


CENTRO = (-20.0, -40.0, 5)  # do município fictício: o nível mais grosso
BASE: dict[str, Any] = {
    **dict.fromkeys(["bairro_receita", "municipio_receita", "uf_receita"]),
    **dict.fromkeys(["logradouro_receita", "numero_receita", "cep_receita"]),
    "id": UUID(int=1),
    "hash": "",
    "tipo": "pj",
    "cep": "29050100",
    "logradouro": "Rua X",
    "numero": "1",
    "bairro": "Centro",
    "cidade": "Vitória",
    "uf": "ES",
}


def alvo(**campos: Any) -> loc.Alvo:
    m = Municipio(3205309, "Vitória", "a", "b", *CENTRO[:2])
    return loc.alvo({**BASE, **campos}, {"vitoria": m})


def posicao(linhas: list[str], **campos: Any) -> tuple[float, float, int]:
    a = alvo(**campos)
    pontos = loc.Pontos(k for _, k in a.chaves)
    pontos.ler(f"{x}\n".encode() for x in [";".join(CAB), *linhas])
    p = loc.posicionar(a, pontos)
    assert p
    return p.lat, p.lng, p.precisao


def ponto(rua: str, num: object, lat: float, cep: str = "29050100", local: str = "CENTRO") -> str:
    return linha(VITORIA, cep, local, rua, num, lat, -40.3)


def test_cpf_nao_procura_rua() -> None:
    assert [n for n, _ in alvo(tipo="pf").chaves] == [4]
    assert [n for n, _ in alvo().chaves] == [1, 2, 3, 3, 4]


RECEITA = {
    "municipio_receita": "VITORIA",
    "uf_receita": "ES",
    "bairro_receita": "Bairro R",
    "logradouro_receita": "RUA R",
    "numero_receita": "9",
    "cep_receita": "29050200",
}


@pytest.mark.parametrize(
    ("campos", "origem", "falta", "primeira"),
    [
        # cadastro com rua vence, mesmo sem número nem CEP: nada vem da Receita para completar
        ({}, "cadastro", "rua_nao_achada", (1, 3205309, "29050100", "rua x", 1)),
        ({"numero": None, "cep": None}, "cadastro", "numero", (3, 3205309, "rua x")),
        # sem rua no cadastro, os três são da Receita, e o número e o CEP do cadastro não entram
        ({"logradouro": None}, "receita", "rua_nao_achada", (1, 3205309, "29050200", "rua r", 9)),
        ({"logradouro": "Rua", "cep_receita": None}, "receita", "rua_nao_achada",
         (2, 3205309, "rua r", 9)),
        ({"logradouro": "", "numero_receita": "S/N"}, "receita", "numero",
         (3, 3205309, "29050200", "rua r")),
        # a cidade do cadastro é outra: não atrapalha o endereço da Receita
        ({"logradouro": None, "cidade": "Serra"}, "receita", "rua_nao_achada",
         (1, 3205309, "29050200", "rua r", 9)),
        ({"cidade": "Serra"}, "cadastro", "cidade", (4, 3205309, "bairro r")),
        ({"logradouro": None, "logradouro_receita": None}, None, "rua", (4, 3205309, "centro")),
        # CPF nunca passa do bairro nem com dado da Receita
        ({"tipo": "pf", "logradouro": None}, None, "cpf", (4, 3205309, "centro")),
        # Receita com município e sem UF: vale o do cadastro, e a rua dela é de outra cidade
        ({"logradouro": None, "municipio_receita": "Serra", "uf_receita": None}, "receita",
         "cidade", (4, 3205309, "bairro r")),
    ],
)  # fmt: skip
def test_endereco_de_uma_so_origem(
    campos: dict[str, Any], origem: str | None, falta: str, primeira: loc.Chave
) -> None:
    a = alvo(**{**RECEITA, **campos})
    assert (a.origem, a.falta, a.chaves[0][1]) == (origem, falta, primeira)


def test_localidade_conta_enderecos_e_nao_domicilios() -> None:
    # 25 domicílios no mesmo endereço, com coordenadas quase iguais: é a casa de alguém
    predio = [ponto("RUA X", 1, -20.3 - n / 1e6) for n in range(25)]
    sem_numero = [ponto("RUA Y", "0", -20.3 - n / 1e4) for n in range(25)]
    vizinhos = [ponto("RUA X", n, -20.31) for n in range(2, 21)]
    assert posicao(predio, tipo="pf") == CENTRO
    assert posicao(sem_numero, tipo="pf") == CENTRO
    assert posicao([*predio, *vizinhos[:18]], tipo="pf") == CENTRO  # 19 endereços
    # com 20 endereços vale o centro deles: o prédio pesa um, e não 25
    assert posicao([*predio, *vizinhos], tipo="pf") == (-20.31, -40.3, 4)


def test_localidade_homonima_vai_para_o_municipio() -> None:
    aqui = [ponto("RUA X", n, -20.3 - n / 1e5) for n in range(1, 31)]
    assert posicao(aqui, tipo="pf") == (-20.3, -40.3, 4)
    outro_distrito = [ponto("RUA Y", n, -20.45 - n / 1e5) for n in range(1, 31)]
    assert posicao([*aqui, *outro_distrito], tipo="pf") == CENTRO


def test_rua_homonima_de_outro_bairro_nao_vence_o_cep() -> None:
    certa = ponto("RUA X", 50, -20.30)
    longe = ponto("RUA X", 1, -20.41, "29099100", "OUTRO")
    perto = ponto("RUA X", 1, -20.302, "29050200")
    assert posicao([certa, longe]) == (-20.3, -40.3, 3)
    assert posicao([certa, perto]) == (-20.302, -40.3, 2)
    # sem a rua no CEP não há com o que comparar
    assert posicao([longe]) == (-20.41, -40.3, 2)


def test_rua_no_cep_sem_ponto_recusa_homonima_distante() -> None:
    sem_ponto = linha(VITORIA, "29050100", "CENTRO", "RUA X", 50, -20.30, -40.3, nv=5)
    longe = ponto("RUA X", 1, -20.41, "29099100", "OUTRO")
    assert posicao([sem_ponto, longe])[2] >= 3


def test_amplitude_da_localidade_ve_todas_as_linhas() -> None:
    aqui = [ponto("RUA X", n, -20.3 - n / 1e5) for n in range(1, 31)]
    aqui.append(ponto("ESTRADA SEM DENOMINACAO", "0", -20.3))
    homonima = [ponto("ESTRADA SEM DENOMINACAO", "0", -20.45)] * 300
    assert posicao([*aqui, *homonima], tipo="pf") == CENTRO


@pytest.mark.parametrize(
    ("cadastro", "arquivo"),
    [
        ({"logradouro": "Rua"}, ("RUA E", 1)),
        ({"logradouro": "Rua E"}, ("RUA ", 1)),
        ({"logradouro": "Rua"}, ("RUA ", 1)),
        ({"numero": "1234567"}, ("RUA X", 123456)),
        ({"numero": "123456"}, ("RUA X", 1234567)),
        ({"numero": "1.250"}, ("RUA X", 1)),
        ({"numero": "1 250"}, ("RUA X", 1)),
    ],
)
def test_nome_ou_numero_incompleto_nao_sai_exato(
    cadastro: dict[str, str], arquivo: tuple[str, int]
) -> None:
    assert posicao([ponto(*arquivo, -20.3)], **cadastro)[2] >= 3


def test_nome_e_numero_completos_seguem_exatos() -> None:
    assert posicao([ponto("RUA E", 7, -20.3)], logradouro="R. E", numero="0007 A")[2] == 1
    assert posicao([ponto("RUA X", 123456, -20.3)], numero="123456")[2] == 1


def test_numero_entre_vizinhos_vai_para_o_trecho() -> None:
    antes, depois = ponto("RUA X", 100, -20.300), ponto("RUA X", 200, -20.301)
    assert posicao([antes, depois], numero="150") == (-20.3005, -40.3, 3)
    assert posicao([antes, depois], numero="125") == (-20.30025, -40.3, 3)


@pytest.mark.parametrize(
    ("vizinhos", "numero", "lat"),
    [
        ([(100, -20.300), (120, -20.301)], "130", -20.3005),  # os dois do mesmo lado
        ([(100, -20.300), (301, -20.301)], "150", -20.3005),  # números distantes demais
        ([(100, -20.300), (200, -20.303)], "150", -20.3015),  # pontos distantes demais
        # o vizinho está em dois lugares
        ([(100, -20.300), (100, -20.304), (200, -20.301)], "150", -20.301),
    ],
)
def test_sem_sustentacao_fica_no_centro_da_rua(
    vizinhos: list[tuple[int, float]], numero: str, lat: float
) -> None:
    arquivo = [ponto("RUA X", n, y) for n, y in vizinhos]
    assert posicao(arquivo, numero=numero) == (lat, -40.3, 3)


def test_numero_achado_em_dois_lugares_nao_vira_trecho() -> None:
    lats = [(100, -20.300), (150, -20.300), (150, -20.310), (200, -20.301)]
    arquivo = [ponto("RUA X", n, y) for n, y in lats]
    assert posicao(arquivo, numero="150") == (-20.3005, -40.3, 3)


def test_trecho_exige_o_mesmo_cep_e_coordenada_medida() -> None:
    outro_cep = [ponto("RUA X", n, -20.3 - n / 1e5, "29050200") for n in (100, 200)]
    assert posicao(outro_cep, numero="150") == (-20.3015, -40.3, 3)  # centro da rua
    estimados = [
        linha(VITORIA, "29050100", "CENTRO", "RUA X", n, lat, -40.3, nv=3)
        for n, lat in ((100, -20.300), (200, -20.301), (210, -20.3012))
    ]
    assert posicao(estimados, numero="150") == (-20.301, -40.3, 3)


UNICO = {"cep": "29000000", "numero": "7", "bairro": "Centro"}


def test_cep_unico_com_o_bairro_confirmado_vira_exata_no_mesmo_ponto() -> None:
    arquivo = [ponto("RUA X", 7, -20.301, "29000000")]
    assert posicao(arquivo, **{**UNICO, "bairro": None}) == (-20.301, -40.3, 3)
    assert posicao(arquivo, **UNICO) == (-20.301, -40.3, 2)


@pytest.mark.parametrize(
    "campos",
    [
        {"bairro": "Outro"},
        # o bairro da Receita não completa a rua do cadastro
        {"bairro": "Outro", "bairro_receita": "Centro"},
        {"bairro": None, "bairro_receita": "Centro"},
        {"numero": "9"},
        {"logradouro": "Rua Y"},
    ],
)
def test_cep_unico_sem_rua_numero_e_bairro_nao_vira_exata(campos: dict[str, str]) -> None:
    # o número 9 e a Rua Y existem, mas só em outro bairro
    arquivo = [
        ponto("RUA X", 7, -20.301, "29000000"),
        ponto("RUA X", 9, -20.302, "29000000", "OUTRO BAIRRO"),
        ponto("RUA Y", 7, -20.303, "29000000", "OUTRO BAIRRO"),
    ]
    assert posicao(arquivo, **{**UNICO, **campos})[2] == 3


def test_cep_unico_nao_confirma_com_coordenada_estimada_nem_cpf() -> None:
    estimada = linha(VITORIA, "29000000", "CENTRO", "RUA X", 7, -20.301, -40.3, nv=3)
    assert posicao([estimada], **UNICO)[2] == 3
    assert [n for n, _ in alvo(tipo="pf", **UNICO).chaves] == [4]


def test_ensaio_conta_as_promovidas_sem_gravar(
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    base: dict[str, UUID],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    with owner_engine.begin() as c:
        c.execute(
            text("UPDATE corretores SET bairro = 'Centro' WHERE id = :i"), {"i": base["cep_unico"]}
        )
    tenant = str(equipe["gestor"].tenant)
    arquivo = str(cnefe(tmp_path))
    assert main(["localizar-corretoras", "--arquivo", arquivo, "--tenant", tenant]) == 0
    saida = json.loads(capsys.readouterr().out)
    assert (saida["promovidas_no_cep_unico"], saida["exatas"]) == (1, 4)
    assert gravadas(owner_engine) == {}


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


@pytest.mark.parametrize("corte", ["linhas", "municipios"])
def test_arquivo_incompleto_nao_grava(
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    base: dict[str, UUID],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    corte: str,
) -> None:
    arquivo = cnefe(tmp_path)
    comando = ["localizar-corretoras", "--arquivo", str(arquivo), "--gravar"]
    comando += ["--tenant", str(equipe["gestor"].tenant)]
    assert main(comando) == 0
    antes = gravadas(owner_engine)
    capsys.readouterr()
    linhas = arquivo.read_text(encoding="utf-8").splitlines(keepends=True)
    if corte == "municipios":  # falta um dos 78
        linhas = [x for x in linhas if not x.startswith(f"32;{ES[-1]};")]
    else:
        monkeypatch.setattr(loc, "MINIMO_LINHAS", len(linhas))  # uma a menos que o mínimo
    arquivo.write_text("".join(linhas), encoding="utf-8")
    assert main(comando) == 1
    saida = capsys.readouterr()
    assert not saida.out and "incompleto" in saida.err
    assert gravadas(owner_engine) == antes and antes


def test_minimo_de_producao() -> None:
    assert len(ES) == 78 and MINIMO_REAL >= 2_000_000


@pytest.mark.parametrize(
    ("coluna", "quem"),
    [("logradouro_receita", "da_receita"), ("numero_receita", "da_receita"),
     ("cep_receita", "da_receita")],
)  # fmt: skip
def test_receita_mudou_durante_a_leitura(
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    base: dict[str, UUID],
    tmp_path: Path,
    coluna: str,
    quem: str,
) -> None:
    ler = loc.Pontos.ler

    def ler_com_edicao(self: loc.Pontos, entrada: Any) -> None:
        ler(self, entrada)
        with owner_engine.begin() as c:
            c.execute(
                text(f"UPDATE corretores SET {coluna} = '29050999' WHERE id = :c"),
                {"c": base[quem]},
            )

    with pytest.MonkeyPatch.context() as m:
        m.setattr(loc.Pontos, "ler", ler_com_edicao)
        resultado = loc.localizar(owner_engine, equipe["gestor"].tenant, cnefe(tmp_path), True)
    assert resultado["mudaram_durante_a_leitura"] == 1
    assert base[quem] not in gravadas(owner_engine)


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


def test_conferencia_semanal_recalcula_so_se_mudou(
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    base: dict[str, UUID],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(cli, "enriquecer", lambda *a, **k: Counter(consultado=1))
    tenant = equipe["gestor"].tenant

    def rodar(caminho: str | None) -> tuple[int, str, str]:
        monkeypatch.setattr(get_settings(), "cnefe_arquivo", caminho)
        codigo = cli.enriquecer_receita(tenant, tmp_path, renovar=True)
        saida = capsys.readouterr()
        return codigo, saida.out.removeprefix("{'consultado': 1}\n"), saida.err

    for desligado in (None, "", " "):
        assert rodar(desligado) == (0, "", "")
    codigo, saida, erro = rodar(str(tmp_path / "MARCADOR.csv"))
    assert (codigo, saida) == (0, "") and erro.count("\n") == 1 and "MARCADOR" not in erro
    assert gravadas(owner_engine) == {}

    arquivo = str(cnefe(tmp_path))
    codigo, saida, erro = rodar(arquivo)
    assert (codigo, erro) == (0, "") and json.loads(saida)["gravado"]
    assert len(gravadas(owner_engine)) == 10
    # fora do ES e sem município nunca têm posição e não contam como pendentes
    assert rodar(arquivo) == (0, "Posições do mapa em dia.\n", "")
    with owner_engine.begin() as c:
        c.execute(
            text("UPDATE corretores SET numero_receita = '10' WHERE id = :c"),
            {"c": base["da_receita"]},
        )
    assert json.loads(rodar(arquivo)[1])["gravado"]
    assert gravadas(owner_engine)[base["da_receita"]] == (1, -20.3, -40.3)
    with owner_engine.begin() as c:
        c.execute(text("UPDATE corretor_localizacao SET endereco_hash = repeat('a', 64)"))
    assert json.loads(rodar(arquivo)[1])["gravado"]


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


def test_gravacao_marca_so_quem_esta_no_trecho(
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    base: dict[str, UUID],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    tenant = equipe["gestor"].tenant
    with Session(owner_engine) as db:
        alvos = [a for a in loc.carregar(db, tenant) if a.origem]  # CPF: nunca na rua
    with Session(owner_engine) as db, db.begin():
        loc.gravar(
            db, tenant, [loc.Posicao(a, -20.3, -40.3, 3, i == 0) for i, a in enumerate(alvos)]
        )
    marcadas = text("SELECT corretor_id FROM corretor_localizacao WHERE trecho")
    with owner_engine.connect() as c:
        assert list(c.scalars(marcadas)) == [alvos[0].id]
    # gravar de novo sem o trecho desmarca
    with Session(owner_engine) as db, db.begin():
        loc.gravar(db, tenant, [loc.Posicao(a, -20.3, -40.3, 3) for a in alvos])
    with owner_engine.connect() as c:
        assert list(c.scalars(marcadas)) == []
