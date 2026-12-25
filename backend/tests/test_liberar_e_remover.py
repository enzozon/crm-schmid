"""Remoção de documento no meio da liberação do pedido (#520). Só dados fictícios."""

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from app.cadastros import equipe as modulo
from app.publico.documentos import caminho_da_chave
from tests.test_documento_repetido import ids
from tests.test_documento_repetido import pedido_id as pedido_id
from tests.test_documento_repetido import remover as remover_na_equipe
from tests.test_pedido_equipe import aceitar, anexar, cartao, ler, link, pares, preparar
from tests.test_pedido_equipe import adm as adm
from tests.test_pedido_equipe import corretor as corretor
from tests.test_producao_db import Pessoa
from tests.test_producao_db import equipe as equipe
from tests.test_publico_documentos import arquivos, enviar, interno
from tests.test_publico_documentos import raiz as raiz
from tests.test_publico_documentos import remover as remover_no_link
from tests.test_publico_pedido import portal as portal
from tests.test_publico_pedido import siteverify as siteverify
from tests.test_publico_pedido import tenant as tenant
from tests.test_publico_pedido import zera_limites as zera_limites


@pytest.fixture
def remove_no_meio(
    equipe: dict[str, Pessoa], pedido_id: str, monkeypatch: pytest.MonkeyPatch
) -> Callable[[str], list[tuple[int, Any]]]:
    """Outra pessoa, em outra conexão, remove logo depois de a leitura achar o arquivo."""

    def armar(documento: str) -> list[tuple[int, Any]]:
        respostas: list[tuple[int, Any]] = []
        outra = interno(equipe["administrativo"])

        class Arquivo(type(Path())):  # type: ignore[misc]
            def is_file(self, **_: Any) -> bool:
                existe = Path(self).is_file()
                if not respostas:
                    with ThreadPoolExecutor(1) as grupo:
                        respostas.append(
                            grupo.submit(remover_na_equipe, outra, pedido_id, documento).result(20)
                        )
                return existe

        monkeypatch.setattr(
            modulo, "caminho_da_chave", lambda chave: Arquivo(caminho_da_chave(chave))
        )
        return respostas

    return armar


def test_liberar_enquanto_outra_pessoa_remove(
    adm: TestClient,
    portal: TestClient,
    pedido_id: str,
    owner_engine: Engine,
    raiz: Path,
    remove_no_meio: Callable[[str], list[tuple[int, Any]]],
) -> None:
    documento = anexar(adm, owner_engine, pedido_id, cartao())
    aceitar(portal, link(adm, pedido_id), ["excelsior", "mapfre"])
    par = str(pares(adm, pedido_id)["excelsior"]["id"])
    remocao = remove_no_meio(documento)
    r = preparar(adm, par)
    assert (r.status_code, r.json()) == (409, {"detail": "documento_removido"})
    assert remocao == [(204, None)]
    # a remoção valeu inteira e a liberação não deixou nada
    assert ids(owner_engine) == set() and arquivos(raiz) == []
    atual = pares(adm, pedido_id)["excelsior"]
    assert atual["status"] == "em_analise"
    assert "pronto_para_envio" not in {h["para"] for h in atual["historico"]}
    # quem vê o pedido atualizado e insiste segue o caminho normal
    rota = f"/cadastros/pares/{par}/status"
    assert adm.post(rota, json={"para": "pronto_para_envio"}).status_code == 200


def test_ler_e_comparar_enquanto_outra_pessoa_remove(
    adm: TestClient,
    pedido_id: str,
    owner_engine: Engine,
    remove_no_meio: Callable[[str], list[tuple[int, Any]]],
) -> None:
    um = anexar(adm, owner_engine, pedido_id, cartao())
    remocao = remove_no_meio(um)
    assert ler(adm, pedido_id, um).status_code == 404
    assert remocao == [(204, None)]
    dois = anexar(adm, owner_engine, pedido_id, cartao())
    remocao = remove_no_meio(dois)
    assert adm.get(f"/cadastros/pedidos/{pedido_id}/divergencias").status_code == 200
    assert remocao == [(204, None)]


@pytest.mark.parametrize("por", ["equipe", "link"])
def test_remocao_entre_a_leitura_e_a_liberacao(
    adm: TestClient,
    portal: TestClient,
    equipe: dict[str, Pessoa],
    pedido_id: str,
    owner_engine: Engine,
    raiz: Path,
    monkeypatch: pytest.MonkeyPatch,
    por: str,
) -> None:
    token = link(adm, pedido_id)
    if por == "equipe":
        documento = anexar(adm, owner_engine, pedido_id, cartao())
        outra = interno(equipe["administrativo"])
    else:
        documento = str(enviar(portal, token, cartao()).json()["id"])
    aceitar(portal, token, ["excelsior", "mapfre"])
    par = str(pares(adm, pedido_id)["excelsior"]["id"])
    remocao: list[int] = []
    ler_pendentes = modulo.ler_pendentes

    def remove_depois_de_ler(*args: Any) -> Any:
        lidos = ler_pendentes(*args)
        with ThreadPoolExecutor(1) as grupo:
            if por == "equipe":
                feita = grupo.submit(remover_na_equipe, outra, pedido_id, documento).result(20)[0]
            else:
                feita = grupo.submit(remover_no_link, portal, token, documento).result(20)
                feita = feita.status_code
        remocao.append(feita)
        return lidos

    monkeypatch.setattr(modulo, "ler_pendentes", remove_depois_de_ler)
    r = preparar(adm, par)
    assert remocao == [204]
    assert (r.status_code, r.json()) == (409, {"detail": "documento_removido"})
    assert ids(owner_engine) == set() and arquivos(raiz) == []
    assert pares(adm, pedido_id)["excelsior"]["status"] == "em_analise"
