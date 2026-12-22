from copy import deepcopy
from uuid import UUID

import pytest

from metlife_bot.modelos import SnapshotMetlife
from metlife_bot.previa import preparar
from metlife_bot.validacao import validar


@pytest.fixture
def dados():
    return {
        "schema_version": 1,
        "tenant_id": "00000000-0000-0000-0000-000000000001",
        "par_id": "00000000-0000-0000-0000-000000000002",
        "pedido_id": "00000000-0000-0000-0000-000000000003",
        "versao": "v1",
        "aceite_metlife": True,
        "dados_pj": {"PJ_razao_social": "Corretora Ficticia", "PJ_cnpj": "00000000000000"},
        "controladores": [
            {
                "nome": "Pessoa Ficticia",
                "cpf": "00000000000",
                "qualificacao": "Controlador",
                "pep": False,
            }
        ],
        "documentos": [],
        "config": {"requisitos": ["PJ_razao_social", "PJ_cnpj"]},
    }


def test_pep_ausente_e_cinco_controladores_bloqueiam(dados):
    dados["controladores"][0].pop("pep")
    dados["controladores"] *= 5
    faltas = validar(SnapshotMetlife(**dados))
    assert "limite_controladores" in {p.codigo for p in faltas}
    assert "pep_ausente" in {p.codigo for p in faltas}


def test_identidade_recusada(dados):
    s = SnapshotMetlife(**dados)
    with pytest.raises(ValueError, match="identidade"):
        preparar(s, tenant_id=UUID(int=99), par_id=s.par_id)


def test_hash_e_mascara(dados):
    s = SnapshotMetlife(**dados)
    previa = preparar(s)
    assert len(previa.hash) == 64
    assert "00000000000" not in str(previa.operacional())
    outro = deepcopy(dados)
    outro["documentos"] = [{"id": "doc1", "sha256": "a" * 64, "situacao": "ok"}]
    assert preparar(SnapshotMetlife(**outro)).hash != previa.hash
    outro = deepcopy(dados)
    outro["config"]["versao"] = 2
    assert preparar(SnapshotMetlife(**outro)).hash != previa.hash


def test_nao_presume_pep_ou_aceite(dados):
    dados["aceite_metlife"] = False
    assert "sem_aceite" in {p.codigo for p in validar(SnapshotMetlife(**dados))}
    dados["aceite_metlife"] = True
    dados["controladores"][0].update(pep=True)
    assert "esclarecimento_ausente" in {p.codigo for p in validar(SnapshotMetlife(**dados))}


def test_requisitos_basicos_nao_podem_ser_removidos(dados):
    dados["config"] = {"requisitos": []}
    dados["dados_pj"] = {}
    faltas = {p.campo for p in validar(SnapshotMetlife(**dados))}
    assert {"PJ_razao_social", "PJ_cnpj"} <= faltas


def test_dados_condicionais_explicitos(dados):
    dados["dados_pj"].update(PJ_subsidiaria_sim=True, PJ_estabelecida_brasil_nao=True)
    faltas = {p.campo for p in validar(SnapshotMetlife(**dados))}
    assert {"PJ_cademp", "PJ_pais_origem"} <= faltas


def test_textos_obrigatorios_nao_aceitam_booleanos(dados):
    dados["dados_pj"].update(PJ_razao_social=False, PJ_cnpj=False)
    assert "tipo_invalido" in {p.codigo for p in validar(SnapshotMetlife(**dados))}


def test_controlador_vazio_recusado(dados):
    dados["controladores"][0]["nome"] = " "
    with pytest.raises(ValueError):
        SnapshotMetlife(**dados)


def test_previa_imutavel(dados):
    previa = preparar(SnapshotMetlife(**dados))
    with pytest.raises(TypeError):
        previa.campos["PJ_cnpj"] = "alterado"
