from pathlib import Path

import pytest

from app.base_corretores.adapters import (
    ADAPTERS,
    FONTES,
    PARCIAIS,
    ezze_csv,
    justos_csv,
    suhai_csv,
    youse_csv,
)
from app.base_corretores.matcher import RegistroFonte
from app.base_corretores.planilha import mapear_status, mapear_status_portal

FIX = Path(__file__).parent.parent / "fixtures" / "base_corretores"
C1, C2 = "11222333000181", "44555666000181"


def test_youse() -> None:
    assert youse_csv.ler(FIX / "youse_ficticio.csv") == [  # BOM e cabeçalho já descartados
        RegistroFonte("100200", "ALFA CORRETORA FICTICIA LTDA", C1, "Ativo", None),
        RegistroFonte("100300", "BETA SEGUROS FICTICIOS LTDA", C2, "Aguardando de acordo", None),
    ]


def test_suhai() -> None:
    assert suhai_csv.ler(FIX / "suhai_ficticio.csv")[1] == RegistroFonte(
        "502", "DELTA SEGUROS FICTICIOS LTDA", C2, "Suspenso", None
    )


def test_ezze() -> None:
    assert [r.status_no_portal for r in ezze_csv.ler(FIX / "ezze_ficticio.csv")] == [
        "Ativo",
        "Inativo",
    ]


def test_justos_cnpj_formatado_susep_e_pf_fora() -> None:
    a, b, c = justos_csv.ler(FIX / "justos_ficticio.csv")
    assert a == RegistroFonte("300100", "ETA CORRETORA FICTICIA LTDA", C1, None, None)
    assert b.codigo == C2 and b.cnpj == C2  # sem SUSEP: codigo = dígitos do documento
    assert c.cnpj is None and c.codigo == "12345678909"  # PF nunca vai para cnpj


@pytest.mark.parametrize("ler", [youse_csv.ler, suhai_csv.ler, ezze_csv.ler])
@pytest.mark.parametrize("linha", ["so;tres;campos", ";SEM CODIGO;;Ativo", "1;N;123;Ativo"])
def test_linha_malformada_so_cita_numero(ler, linha: str, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    f = tmp_path / "x.csv"
    f.write_text(f"codigo;nome;cnpj;status\n1;OK;;Ativo\n{linha}\n", encoding="utf-8-sig")
    with pytest.raises(ValueError, match="linha 3") as exc:
        ler(f)
    assert "SEM CODIGO" not in str(exc.value) and "123" not in str(exc.value)


def test_justos_linha_malformada(tmp_path: Path) -> None:
    f = tmp_path / "j.csv"
    f.write_text("Nome;CNPJ/CPF;SUSEP\nOK;" + C1 + ";\nsegredo;;\n", encoding="utf-8-sig")
    with pytest.raises(ValueError, match="linha 3") as exc:
        justos_csv.ler(f)
    assert "segredo" not in str(exc.value)


def test_status_dos_portais() -> None:
    assert mapear_status_portal("Ativo") == "cadastrado"
    assert mapear_status_portal("Aguardando de acordo") == "em_processo"
    assert mapear_status_portal("Em processo") == "em_processo"  # cai no mapa da planilha
    assert mapear_status_portal("Inativo") is None  # sem equivalente: vai à revisão
    assert mapear_status_portal("") is None  # portal com status em branco: revisão
    assert mapear_status_portal(None) is None


def test_planilha_nao_aceita_status_de_portal() -> None:
    assert mapear_status("Ativo") is None  # célula "Ativo" na planilha segue desconhecida
    assert mapear_status("Aguardando de acordo") is None


def test_status_em_branco_do_portal_e_preservado(tmp_path: Path) -> None:
    f = tmp_path / "x.csv"
    f.write_text("codigo;nome;cnpj;status\n1;OK;;\n", encoding="utf-8-sig")
    assert youse_csv.ler(f)[0].status_no_portal == ""  # não None: None = "presença"


def test_cabecalho_errado_ou_arquivo_vazio(tmp_path: Path) -> None:
    f = tmp_path / "x.csv"
    f.write_text("nome;codigo;cnpj;status\n1;OK;;Ativo\n", encoding="utf-8-sig")
    with pytest.raises(ValueError, match="linha 1"):
        youse_csv.ler(f)
    f.write_text("", encoding="utf-8")
    with pytest.raises(ValueError, match="linha 1"):
        ezze_csv.ler(f)


@pytest.mark.parametrize("doc", ["123", ""])
def test_justos_documento_invalido_sem_susep(doc: str, tmp_path: Path) -> None:
    f = tmp_path / "j.csv"
    f.write_text(f"Nome;CNPJ/CPF;SUSEP\nSEGREDO;{doc};\n", encoding="utf-8-sig")
    with pytest.raises(ValueError, match="linha 2") as exc:
        justos_csv.ler(f)
    assert "SEGREDO" not in str(exc.value)


def test_justos_documento_invalido_com_susep_fica_sem_cnpj(tmp_path: Path) -> None:
    f = tmp_path / "j.csv"
    f.write_text("Nome;CNPJ/CPF;SUSEP\nOK;123;999\n", encoding="utf-8-sig")
    assert justos_csv.ler(f) == [RegistroFonte("999", "OK", None, None, None)]


def test_registro_completo_nao_parcial() -> None:
    for chave in ("youse", "suhai", "justos", "ezze"):
        assert chave in ADAPTERS and chave not in PARCIAIS and chave not in FONTES
