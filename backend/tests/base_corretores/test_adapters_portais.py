import hashlib
from pathlib import Path

import pytest

from app.base_corretores.adapters import (
    ADAPTERS,
    FONTES,
    PARCIAIS,
    bradesco_csv,
    consolidada_xlsx,
    ezze_csv,
    justos_csv,
    suhai_csv,
    youse_csv,
    zurich_csv,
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
    assert mapear_status_portal("Inativo") == "sem_cadastro"  # Q36 (Ezze)
    assert mapear_status_portal("Cancelado") == "sem_cadastro"
    assert mapear_status_portal("Viabilidade em análise") == "em_processo"
    assert mapear_status_portal("Suspenso") is None  # sem equivalente: vai à revisão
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
    for chave in ("youse", "suhai", "justos", "ezze", "bradesco"):
        assert chave in ADAPTERS and chave not in PARCIAIS and chave not in FONTES


def test_zurich_e_parcial_sem_cnpj() -> None:
    assert "zurich" in ADAPTERS and "zurich" in PARCIAIS and "zurich" not in FONTES


CPF_FICTICIO = "12345678909"
BRADESCO = "codigo;nome;cnpj;status_no_portal;data_coleta;documento\n"


def test_bradesco_cnpj_e_cpf(tmp_path: Path) -> None:
    f = tmp_path / "b.csv"
    f.write_text(
        BRADESCO
        + f"700;ALFA FICTICIA LTDA;{C1};Vinculado;2026-12-01;{C1}\n"
        + f"{CPF_FICTICIO};FULANO FICTICIO;;Vinculado;2026-12-01;{CPF_FICTICIO}\n",
        encoding="utf-8-sig",
    )
    pj, pf = bradesco_csv.ler(f)
    assert pj == RegistroFonte("700", "ALFA FICTICIA LTDA", C1, "Vinculado", None)
    codigo = "pf-" + hashlib.sha256(CPF_FICTICIO.encode()).hexdigest()[:12]
    assert pf == RegistroFonte(codigo, "FULANO FICTICIO", None, "Vinculado", None, cpf=CPF_FICTICIO)
    assert mapear_status_portal("Vinculado") == "cadastrado"


def test_bradesco_cabecalho_sem_documento(tmp_path: Path) -> None:
    f = tmp_path / "b.csv"
    f.write_text("codigo;nome;cnpj;status_no_portal;data_coleta\n1;OK;;Vinculado;x\n")
    with pytest.raises(ValueError, match="linha 1"):
        bradesco_csv.ler(f)


@pytest.mark.parametrize("doc", ["", "123", "segredo"])
def test_bradesco_documento_invalido_so_cita_linha(doc: str, tmp_path: Path) -> None:
    f = tmp_path / "b.csv"
    f.write_text(BRADESCO + f"700;SEGREDO;;Vinculado;x;{doc}\n", encoding="utf-8-sig")
    with pytest.raises(ValueError, match="linha 2") as exc:
        bradesco_csv.ler(f)
    assert "SEGREDO" not in str(exc.value) and "segredo" not in str(exc.value)


def test_zurich_sem_status_vira_presenca(tmp_path: Path) -> None:
    f = tmp_path / "z.csv"
    f.write_text(
        "codigo;nome;cnpj;status_no_portal;data_coleta\n900;ZETA FICTICIA;;;2026-12-01\n",
        encoding="utf-8-sig",
    )
    assert zurich_csv.ler(f) == [RegistroFonte("900", "ZETA FICTICIA", None, None, None)]


@pytest.mark.parametrize("cnpj", [C2, "12345678909"])
def test_bradesco_cnpj_diferente_do_documento(cnpj: str, tmp_path: Path) -> None:
    f = tmp_path / "b.csv"
    f.write_text(BRADESCO + f"700;SEGREDO;{cnpj};Vinculado;x;{C1}\n", encoding="utf-8-sig")
    with pytest.raises(ValueError, match="^Registro malformado na linha 2$"):
        bradesco_csv.ler(f)


def test_bradesco_cnpj_formatado_igual_ao_documento(tmp_path: Path) -> None:
    f = tmp_path / "b.csv"
    f.write_text(BRADESCO + f"700;OK;11.222.333/0001-81;Vinculado;x;{C1}\n", encoding="utf-8-sig")
    assert bradesco_csv.ler(f)[0].cnpj == C1


def test_zurich_status_preenchido_e_recusado(tmp_path: Path) -> None:
    f = tmp_path / "z.csv"
    f.write_text(
        "codigo;nome;cnpj;status_no_portal;data_coleta\n900;OK;;;x\n901;SEGREDO;;Ativo;x\n",
        encoding="utf-8-sig",
    )
    with pytest.raises(ValueError, match="^Registro malformado na linha 3$"):
        zurich_csv.ler(f)


@pytest.mark.parametrize("ler", [bradesco_csv.ler, zurich_csv.ler])
def test_portal_novo_linha_malformada(ler, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    f = tmp_path / "x.csv"
    f.write_text(BRADESCO + "1;SEGREDO\n", encoding="utf-8-sig")
    with pytest.raises(ValueError, match="^Registro malformado na linha 2$"):
        ler(f)


def _hash12(t: str) -> str:
    return hashlib.sha256(t.encode()).hexdigest()[:12]


def test_consolidada_contagem_e_normalizacao() -> None:
    from tests.fixtures.base_corretores.gerar_planilha import ALFA, CPF, FICT_B, FICT_C, GAMA

    f = FIX / "consolidada_ficticia.xlsx"
    ler = consolidada_xlsx.ler
    axa, exc, pot = ler(f, "axa"), ler(f, "excelsior"), ler(f, "pottencial")
    assert (len(axa), len(exc), len(pot)) == (2, 3, 3)  # cabeçalho repetido e linha vazia fora
    assert axa[0] == RegistroFonte(ALFA, "ALFA CORRETORA DE SEGUROS LTDA", ALFA, None, None)
    assert axa[1].cnpj == FICT_C  # máscara removida
    assert pot[0].codigo == FICT_B  # "Potencial" (um t) vira pottencial
    assert pot[1].cnpj is None and pot[1].codigo.startswith("sem-doc-")  # sem documento
    assert pot[2].cnpj is None and pot[2].codigo == "pf-" + _hash12(CPF)
    # observação e "Não confirmado": cnpj None, CNPJ só como sugestão
    assert (exc[1].cnpj, exc[1].cnpj_sugerido) == (None, GAMA)
    assert exc[1].observacao and exc[1].codigo.startswith("sem-doc-")
    assert exc[2].cnpj is None and exc[2].cnpj_sugerido is not None


def test_consolidada_dv_invalido_cita_linha(tmp_path: Path) -> None:
    from openpyxl import load_workbook

    f = tmp_path / "c.xlsx"
    wb = load_workbook(FIX / "consolidada_ficticia.xlsx")
    wb.active["C2"] = "11.222.333/0001-99"  # type: ignore[index]
    wb.save(f)
    with pytest.raises(ValueError, match="linha 2") as exc:
        consolidada_xlsx.ler(f, "axa")
    assert "11222333" not in str(exc.value)


def test_consolidada_registrada_e_completa() -> None:
    for chave in ("axa", "excelsior", "pottencial"):
        assert chave in ADAPTERS and chave not in PARCIAIS and chave not in FONTES


def _consolidada(tmp_path: Path, linhas: list[list[object]], cab: list[str] | None = None) -> Path:
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.append(cab or ["Corretora", "CPF/CNPJ", "Seguradora", "Observação"])
    for lin in linhas:
        ws.append(lin)
    f = tmp_path / "c.xlsx"
    wb.save(f)
    return f


def test_consolidada_duplicata_mesmo_codigo_fica_uma(tmp_path: Path) -> None:
    f = _consolidada(
        tmp_path,
        [
            ["A", "11.222.333/0001-81", "AXA", None],
            ["A REPETIDA", "11222333000181", "AXA", None],
            ["SEM DOC", None, "AXA", None],
            ["Sem  doc", None, "AXA", None],
        ],
    )
    regs = consolidada_xlsx.ler(f, "axa")
    assert [r.nome for r in regs] == ["A", "SEM DOC"]


def test_consolidada_observacao_tambem_sem_doc_e_pf(tmp_path: Path) -> None:
    from tests.fixtures.base_corretores.gerar_planilha import CPF

    f = _consolidada(tmp_path, [["X", None, "AXA", "dúvida 1"], ["Y", CPF, "AXA", "dúvida 2"]])
    assert [r.observacao for r in consolidada_xlsx.ler(f, "axa")] == ["dúvida 1", "dúvida 2"]


def test_consolidada_seguradora_desconhecida_e_vazia(tmp_path: Path) -> None:
    f = _consolidada(tmp_path, [["A", None, None, None], ["B", None, "Sompo", None]])
    with pytest.raises(ValueError, match="'Sompo' na linha 3"):
        consolidada_xlsx.ler(f, "axa")
    f = _consolidada(tmp_path, [["A", None, None, None]])
    assert consolidada_xlsx.ler(f, "axa") == []  # Seguradora em branco: pulada


def test_consolidada_cabecalho_sem_coluna_obrigatoria(tmp_path: Path) -> None:
    f = _consolidada(tmp_path, [], cab=["Corretora", "CPF/CNPJ", "Outra"])
    with pytest.raises(ValueError, match="sem coluna Seguradora"):
        consolidada_xlsx.ler(f, "axa")
    f = _consolidada(tmp_path, [], cab=["Corretora", "CPF/CNPJ", "Seguradora"])  # opcionais
    assert consolidada_xlsx.ler(f, "axa") == []


def test_consolidada_duplicata_funde_observacao_e_nao_confirmado(tmp_path: Path) -> None:
    f = _consolidada(
        tmp_path,
        [["SEM DOC", None, "AXA", None], ["Sem  doc", None, "AXA", "dúvida"]],
    )
    (reg,) = consolidada_xlsx.ler(f, "axa")
    assert reg.nome == "SEM DOC" and reg.observacao == "dúvida"
    f = _consolidada(
        tmp_path,
        [["X", "11.222.333/0001-81", "AXA", None]],
        cab=["Corretora", "CPF/CNPJ", "Seguradora", "Observação", "Tipo"],
    )
    from openpyxl import load_workbook

    wb = load_workbook(f)
    assert wb.active is not None
    wb.active["E2"] = "Não confirmado"
    wb.save(f)
    (reg,) = consolidada_xlsx.ler(f, "axa")  # sem Observação: o motivo vira a observação
    assert reg.cnpj is None and reg.observacao == "Não confirmado"
    assert reg.cnpj_sugerido == "11222333000181"


_CAB_EXPORT = ["Produtor", "RAMOS", "Assessoria", "Corretora", "Corretora"]


def test_pottencial_export(tmp_path: Path) -> None:
    lin = ["P", "R", "SCHMID FICTICIA"]
    f = _consolidada(
        tmp_path,
        [
            [*lin, "ALFA FICTICIA", "11.222.333/0001-81"],
            [*lin, "ALFA FICTICIA", "11.222.333/0001-81"],  # outro ramo: funde
            [*lin, None, "44.555.666/0001-81"],  # sem nome: pulada
        ],
        cab=_CAB_EXPORT,
    )
    assert ADAPTERS["pottencial"](f) == [RegistroFonte(C1, "ALFA FICTICIA", C1, None, None)]
    with pytest.raises(ValueError, match="sem coluna"):  # formato é só da Pottencial
        ADAPTERS["axa"](f)


def test_pottencial_export_documento_invalido_cita_linha(tmp_path: Path) -> None:
    f = _consolidada(tmp_path, [["P", "R", "S", "ALFA", "11.222.333/0001-99"]], cab=_CAB_EXPORT)
    with pytest.raises(ValueError, match="linha 2") as exc:
        ADAPTERS["pottencial"](f)
    assert "11222333" not in str(exc.value) and "11.222" not in str(exc.value)


def test_pottencial_cabecalho_desconhecido(tmp_path: Path) -> None:
    f = _consolidada(tmp_path, [], cab=["Produtor", "Assessoria", "Corretora", "CNPJ"])
    with pytest.raises(ValueError, match="sem coluna"):
        ADAPTERS["pottencial"](f)
