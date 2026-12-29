import csv
import os
import subprocess
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock, call
from uuid import UUID

import pytest
from playwright.sync_api import Browser, Page
from playwright.sync_api import Error as PlaywrightError

from app import cli
from app.cadastros import drive_legados, listas

_TENANT = UUID(int=1)


@pytest.fixture
def pagina() -> MagicMock:
    pg = MagicMock(spec=Page)
    pg.url = "https://portal.exemplo.test/lista"
    pg.locator.return_value.count.return_value = 0
    return pg


def test_zurich_percorre_paginas(pagina: MagicMock) -> None:
    pagina.locator.return_value.inner_text.side_effect = ["1 de 2", "1 de 2", "2 de 2"]
    pagina.locator.return_value.evaluate_all.side_effect = [
        [[str(n), "Corretora Fictícia"] for n in range(50)],
        [["50", "Última Fictícia"]],
    ]
    linhas, total = listas.ler_zurich(pagina)
    assert len(linhas) == total == 51
    assert linhas[-1] == ("50", "Última Fictícia", "", "")
    pagina.locator.return_value.click.assert_called_once()


def test_zurich_rejeita_pagina_intermediaria_curta(pagina: MagicMock) -> None:
    pagina.locator.return_value.inner_text.return_value = "1 de 2"
    pagina.locator.return_value.evaluate_all.return_value = [["1", "Corretora Fictícia"]]
    with pytest.raises(listas.FalhaLista, match="paginacao_incompleta"):
        listas.ler_zurich(pagina)


def test_ezze_le_resposta_inteira(pagina: MagicMock) -> None:
    evento = pagina.expect_response.return_value.__enter__.return_value
    evento.value.status = 200
    evento.value.ok = True
    evento.value.json.return_value = {
        "objetoRetorno": {
            "ConsultaCorretoresAssessoria": [
                {
                    "CodigoPessoa": "A1",
                    "NomePessoa": "Corretora A",
                    "NumeroCpfCnpj": "",
                    "Ativo": True,
                },
                {
                    "CodigoPessoa": "A2",
                    "NomePessoa": "Corretora B",
                    "NumeroCpfCnpj": "",
                    "Ativo": False,
                },
            ]
        }
    }
    linhas, total = listas.ler_ezze(pagina)
    assert total == 2
    assert [linha[3] for linha in linhas] == ["Ativo", "Inativo"]


def test_suhai_confere_total_e_projeta_campos(pagina: MagicMock) -> None:
    pagina.evaluate.return_value = {
        "linhas": [["1", "Corretora A", "", 1], ["2", "Pessoa Exemplo", "", 1]],
        "total": 2,
    }
    linhas, total = listas.ler_suhai(pagina)
    assert [linha[3] for linha in linhas] == ["Ativo", "Ativo"]
    assert total == 2
    js = pagina.evaluate.call_args.args[0]
    assert "cd_TipoPessoa" in js
    assert "ClientSecret" not in js and "Banco" not in js


def test_suhai_rejeita_total_diferente(pagina: MagicMock) -> None:
    pagina.evaluate.return_value = {"linhas": [["1", "Corretora A", "", 1]], "total": 3}
    with pytest.raises(listas.FalhaLista, match="total_incompleto"):
        listas.ler_suhai(pagina)


@pytest.mark.parametrize("rotulo", ["Total de corretoras: 2", "2 corretoras", "1–1 de 2"])
def test_justos_le_colunas_projetadas_sem_exportar(pagina: MagicMock, rotulo: str) -> None:
    pagina.get_by_text.return_value.first.inner_text.return_value = rotulo
    pagina.evaluate.side_effect = [
        [["Corretora A", "", "1"]],
        [["Corretora B", "", "2"]],
    ]
    linhas, total = listas.ler_justos(pagina)
    assert linhas == [("1", "Corretora A", "", ""), ("2", "Corretora B", "", "")]
    assert total == 2
    pagina.get_by_role.return_value.click.assert_called_once()
    assert "Email" not in pagina.evaluate.call_args.args[0]
    assert "Telefone" not in pagina.evaluate.call_args.args[0]


@pytest.mark.parametrize("ler", listas.LEITORES.values())
@pytest.mark.parametrize(
    ("bloqueio", "mensagem"), [("login", "navegador_sem_login"), ("captcha", "captcha_no_portal")]
)
def test_leitores_param_antes_da_coleta(
    pagina: MagicMock, ler: Callable[[Page], listas.Coleta], bloqueio: str, mensagem: str
) -> None:
    if bloqueio == "login":
        pagina.url = "https://portal.exemplo.test/#/login"
    else:
        pagina.locator.return_value.count.return_value = 1
    with pytest.raises(listas.FalhaLista, match=mensagem):
        ler(pagina)
    pagina.evaluate.assert_not_called()
    pagina.expect_response.assert_not_called()


@pytest.mark.parametrize("falha", [listas.FalhaLista("navegador_sem_login"), PlaywrightError("x")])
def test_sessao_vencida_no_meio_da_leitura_entra_uma_vez_e_le(
    pagina: MagicMock, monkeypatch: pytest.MonkeyPatch, falha: Exception
) -> None:
    def vencer(_: Page) -> listas.Coleta:
        if entrar.called:
            return [], 7
        pagina.url = "https://portal.exemplo.test/login"
        raise falha

    entrar = MagicMock(
        side_effect=lambda pg: setattr(pg, "url", "https://portal.exemplo.test/lista")
    )
    monkeypatch.setattr(listas, "entrar", entrar)
    reservar = MagicMock()
    assert listas._ler(pagina, vencer, reservar) == ([], 7)
    reservar.assert_called_once_with()
    entrar.assert_called_once_with(pagina)


def test_sessao_vencida_com_a_tela_de_dentro_vai_ao_login(
    pagina: MagicMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    tela_login = "https://portal.exemplo.test/login"
    pagina.goto.side_effect = lambda url, **_: setattr(pagina, "url", url)
    entrar = MagicMock(
        side_effect=lambda pg: setattr(pg, "url", "https://portal.exemplo.test/lista")
    )
    monkeypatch.setattr(listas, "entrar", entrar)
    leitor = MagicMock(side_effect=[listas.FalhaLista("navegador_sem_login"), ([], 7)])
    reservar = MagicMock()
    assert listas._ler(pagina, leitor, reservar, tela_login) == ([], 7)
    pagina.goto.assert_called_once_with(tela_login, wait_until="domcontentloaded")
    reservar.assert_called_once_with()
    entrar.assert_called_once_with(pagina)


def test_portal_que_renova_a_sessao_sozinho_le_de_novo_sem_login(
    pagina: MagicMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    entrar = MagicMock()
    monkeypatch.setattr(listas, "entrar", entrar)
    monkeypatch.setattr(listas, "_sessao", lambda _: None)
    pagina.locator.return_value.first.wait_for.side_effect = PlaywrightError("tempo")
    leitor = MagicMock(side_effect=[listas.FalhaLista("navegador_sem_login"), ([], 7)])
    reservar = MagicMock()
    assert listas._ler(pagina, leitor, reservar, listas._TELA_LOGIN["justos"]) == ([], 7)
    reservar.assert_not_called()  # o login do dia continua disponível
    entrar.assert_not_called()


def test_tela_de_login_que_nao_abre_vira_sem_login(
    pagina: MagicMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    entrar = MagicMock()
    monkeypatch.setattr(listas, "entrar", entrar)
    monkeypatch.setattr(listas, "_sessao", lambda _: None)
    pagina.locator.return_value.first.wait_for.side_effect = PlaywrightError("tempo")
    leitor = MagicMock(side_effect=listas.FalhaLista("navegador_sem_login"))
    reservar = MagicMock()
    with pytest.raises(listas.FalhaLista, match="navegador_sem_login"):
        listas._ler(pagina, leitor, reservar, listas._TELA_LOGIN["justos"])
    reservar.assert_not_called()  # o login do dia continua disponível
    entrar.assert_not_called()


def test_sessao_que_nao_volta_para_sem_insistir(
    pagina: MagicMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    entrar = MagicMock()
    monkeypatch.setattr(listas, "entrar", entrar)
    leitor = MagicMock(side_effect=listas.FalhaLista("navegador_sem_login"))
    pagina.url = "https://portal.exemplo.test/login"
    # a reserva do dia recusa a segunda tentativa de login
    reservar = MagicMock(side_effect=[None, listas.FalhaLista("login_bloqueado")])
    with pytest.raises(listas.FalhaLista, match="login_bloqueado"):
        listas._ler(pagina, leitor, reservar)
    entrar.assert_called_once_with(pagina)
    leitor.assert_called_once_with(pagina)


def test_sem_reserva_nao_tenta_login(pagina: MagicMock, monkeypatch: pytest.MonkeyPatch) -> None:
    entrar = MagicMock()
    monkeypatch.setattr(listas, "entrar", entrar)
    leitor = MagicMock(side_effect=listas.FalhaLista("navegador_sem_login"))
    with pytest.raises(listas.FalhaLista, match="navegador_sem_login"):
        listas._ler(pagina, leitor, None)
    entrar.assert_not_called()
    leitor.assert_called_once_with(pagina)


@pytest.fixture
def coletar(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    fake = MagicMock()
    monkeypatch.setattr(listas, "coletar", fake)
    return fake


def _linhas(n: int) -> list[listas.Linha]:
    return [(str(i), f"Exemplo {i}", "", "") for i in range(n)]


def test_grava_csv_privado_e_cruza(tmp_path: Path, coletar: MagicMock) -> None:
    pasta = tmp_path / "listas"
    coletar.return_value = (_linhas(2), 2)
    cruzar = MagicMock(return_value=0)
    assert listas.processar("justos", _TENANT, False, cruzar, pasta=pasta) == 0
    (arquivo,) = pasta.glob("*.csv")
    assert pasta.stat().st_mode & 0o777 == 0o700
    assert arquivo.stat().st_mode & 0o777 == 0o600
    assert arquivo.read_text().splitlines()[0] == "codigo;nome;cnpj;status_no_portal"
    cruzar.assert_called_once_with("justos", arquivo, _TENANT)


@pytest.mark.parametrize(
    ("atual", "total", "mensagem"),
    [(10, 11, "total_incompleto"), (79, 79, "total_abaixo_de_80_por_cento")],
)
def test_rejeita_antes_de_gravar(
    tmp_path: Path, coletar: MagicMock, atual: int, total: int, mensagem: str
) -> None:
    anterior = tmp_path / f"suhai_{_TENANT}_antes.csv"
    with anterior.open("w", newline="") as f:
        writer = csv.writer(f, delimiter=";")
        writer.writerow(listas._CAB)
        writer.writerows(_linhas(100))
    coletar.return_value = (_linhas(atual), total)
    cruzar = MagicMock()
    with pytest.raises(listas.FalhaLista, match=mensagem):
        listas.processar("suhai", _TENANT, False, cruzar, pasta=tmp_path)
    assert list(tmp_path.iterdir()) == [anterior]
    cruzar.assert_not_called()
    coletar.return_value = (_linhas(80), 80)
    assert listas.processar("suhai", _TENANT, True, cruzar, pasta=tmp_path) == 0
    assert list(tmp_path.iterdir()) == [anterior]
    cruzar.assert_not_called()


def test_expira_so_csvs_antigos(tmp_path: Path, coletar: MagicMock) -> None:
    vencido = tmp_path / "justos_2026-01-01.csv"
    recente = tmp_path / "suhai_2026-01-01.csv"
    outro = tmp_path / "outro.csv"
    for arq, dias in [(vencido, 31), (recente, 29), (outro, 31)]:
        arq.touch()
        mtime = (datetime.now(UTC) - timedelta(days=dias)).timestamp()
        os.utime(arq, (mtime, mtime))
    coletar.return_value = (_linhas(1), 1)
    assert listas.processar("ezze", _TENANT, False, MagicMock(return_value=0), pasta=tmp_path) == 0
    assert not vencido.exists()
    assert recente.exists() and outro.exists()


def test_cli_listas_encaminha_csv_ao_cruzamento(monkeypatch: pytest.MonkeyPatch) -> None:
    arq = Path("/ficticio.csv")

    def executar(
        url: str | None,
        seguradora: str,
        tenant: str,
        dry_run: bool,
        cruzar: Callable[[str, Path, UUID], int],
    ) -> int:
        assert (seguradora, tenant, dry_run) == ("justos", "Fictício", True)
        return cruzar(seguradora, arq, _TENANT)

    cruzar = MagicMock(return_value=0)
    monkeypatch.setattr(cli, "cruzar_cli", cruzar)
    monkeypatch.setattr(listas, "listas_cli", executar)
    assert cli.main(["listas", "justos", "--tenant", "Fictício", "--dry-run"]) == 0
    cruzar.assert_called_once_with(
        "justos", arq, _TENANT, parcial=False, saida=None, coleta_portal=True
    )


def test_compara_total_mesmo_depois_do_expurgo(tmp_path: Path, coletar: MagicMock) -> None:
    cruzar = MagicMock(return_value=0)
    coletar.return_value = (_linhas(100), 100)
    assert listas.processar("ezze", _TENANT, False, cruzar, pasta=tmp_path) == 0
    (arquivo,) = tmp_path.glob("*.csv")
    mtime = (datetime.now(UTC) - timedelta(days=31)).timestamp()
    os.utime(arquivo, (mtime, mtime))
    cruzar.reset_mock()
    coletar.return_value = (_linhas(79), 79)
    with pytest.raises(listas.FalhaLista, match="total_abaixo_de_80_por_cento"):
        listas.processar("ezze", _TENANT, False, cruzar, pasta=tmp_path)
    assert not list(tmp_path.glob("*.csv"))
    cruzar.assert_not_called()


@pytest.mark.parametrize("dry_run", [True, False])
def test_rejeita_lista_vazia_na_primeira_coleta(
    tmp_path: Path, coletar: MagicMock, dry_run: bool
) -> None:
    pasta = tmp_path / "listas"
    coletar.return_value = ([], 0)
    cruzar = MagicMock()
    with pytest.raises(listas.FalhaLista, match="lista_vazia"):
        listas.processar("ezze", _TENANT, dry_run, cruzar, pasta=pasta)
    cruzar.assert_not_called()
    assert pasta.exists() is not dry_run
    assert not list(tmp_path.rglob("*.csv")) and not list(tmp_path.rglob("*total"))


@pytest.mark.parametrize("falha", [{"return_value": 1}, {"side_effect": RuntimeError}])
def test_lista_nao_cruzada_nao_vira_base_da_proxima(
    tmp_path: Path, coletar: MagicMock, falha: dict[str, object]
) -> None:
    marcador = tmp_path / f"ezze_{_TENANT}_total"
    marcador.write_text("100\n")
    coletar.return_value = (_linhas(85), 85)
    cruzar = MagicMock(**falha)
    try:
        assert listas.processar("ezze", _TENANT, False, cruzar, pasta=tmp_path) == 1
    except RuntimeError:
        pass
    cruzar.assert_called_once()
    assert list(tmp_path.iterdir()) == [marcador]
    assert marcador.read_text() == "100\n"


# --- páginas locais fictícias (Chromium real, sem rede) ---


@pytest.fixture(scope="module")
def navegador():  # type: ignore[no-untyped-def]
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        try:
            nav = pw.chromium.launch(headless=True)
        except Exception:
            pytest.skip("chromium indisponível")
        yield nav
        nav.close()


_ZURICH = """<select name="perpage"><option>15</option><option>30</option><option>50</option></select>
<div class="results-nav-pages"><a class="results-nav-pages__btn--prev" href="#">&lt;</a>
<span id="pos"></span><a class="results-nav-pages__btn--next" href="#">&gt;</a></div>
<table class="results-table table-sorter"><tbody id="tb"></tbody></table>
<script>
let pg = 2; const N = 51;
function draw() {
  document.getElementById('pos').textContent = pg + ' de 2';
  const ini = (pg - 1) * 50, fim = Math.min(N, ini + 50), h = [];
  for (let i = ini; i < fim; i++) h.push(`<tr><td></td><td>${i}</td><td>Corretora ${i}</td></tr>`);
  document.getElementById('tb').innerHTML = h.join('');
}
// como no site: o número troca na hora e as linhas chegam depois
function ir(n) {
  pg = n;
  document.getElementById('pos').textContent = pg + ' de 2';
  document.getElementById('tb').innerHTML = '';
  setTimeout(draw, 200);
}
document.querySelector('.results-nav-pages__btn--prev').onclick = e => { e.preventDefault(); ir(pg - 1); };
document.querySelector('.results-nav-pages__btn--next').onclick = e => { e.preventDefault(); ir(pg + 1); };
draw();
</script>"""  # noqa: E501


def test_zurich_volta_a_pagina_1_antes_de_ler(navegador) -> None:  # type: ignore[no-untyped-def]
    pg = navegador.new_page()
    pg.set_default_timeout(3000)
    pg.set_content(_ZURICH)
    linhas, total = listas.ler_zurich(pg)
    assert len(linhas) == total == 51
    assert linhas[0][:2] == ("0", "Corretora 0")


# depois do login a tela só tem a escolha do usuário; a lista entra quando ele é escolhido
_ZURICH_USUARIO = """<select id="u"><option value="">Selecione...</option>%s</select>
<div id="lista"></div><template id="t">%s</template><script>
document.getElementById('u').onchange = () => {
  const lista = document.getElementById('lista');
  lista.innerHTML = document.getElementById('t').innerHTML;
  const s = document.createElement('script');
  s.textContent = lista.querySelector('script').textContent;
  lista.append(s);
};
</script>"""


def test_zurich_escolhe_o_unico_usuario_depois_do_login(navegador) -> None:  # type: ignore[no-untyped-def]
    pg = navegador.new_page()
    pg.set_default_timeout(3000)
    pg.set_content(_ZURICH_USUARIO % ("<option value=''>Usuária Fictícia</option>", _ZURICH))
    assert listas.ler_zurich(pg)[1] == 51


def test_zurich_com_mais_de_um_usuario_nao_escolhe(navegador) -> None:  # type: ignore[no-untyped-def]
    pg = navegador.new_page()
    pg.set_default_timeout(3000)
    pg.set_content(_ZURICH_USUARIO % ("<option>Fictícia A</option><option>Fictícia B</option>", ""))
    with pytest.raises(listas.FalhaLista, match="escolha_de_usuario"):
        listas.ler_zurich(pg)


_JUSTOS = """<p aria-live="polite">Ver 3 itens</p>
<table><thead><tr><th>Nome</th><th>CNPJ/CPF</th><th>Cotações</th></tr></thead><tbody id="tb"></tbody></table>
<nav aria-label="Paginação"><button id="p1" aria-label="Página 1">1</button>
<button id="p2" aria-label="Página 2">2</button>
<button id="nx" aria-label="Próxima página">&gt;</button></nav>
<script>
const D = [['Corretora A','11.222.333/0001-81','4'],['Corretora B','11.444.777/0001-61','0'],['Pessoa Fictícia','529.982.247-25','1']];
let pg = 2;
function draw() {
  document.querySelectorAll('nav button').forEach(b => b.removeAttribute('aria-current'));
  document.getElementById('p' + pg).setAttribute('aria-current', 'page');
  document.getElementById('tb').innerHTML = D.slice((pg-1)*2, pg*2)
    .map(d => `<tr><th scope="row">${d[0]}</th><td>${d[1]}</td><td>${d[2]}</td></tr>`).join('');
}
// como no site: linhas vazias enquanto a página seguinte carrega
function ir(n) {
  pg = n;
  document.getElementById('tb').innerHTML = '<tr><th scope="row"></th><td></td><td></td></tr>';
  setTimeout(draw, 200);
}
document.getElementById('p1').onclick = () => ir(1);
document.getElementById('nx').onclick = () => ir(Math.min(2, pg + 1));
setTimeout(draw, 200);
</script>"""  # noqa: E501


def test_justos_sai_de_outra_tela_le_o_total_e_volta_a_pagina_1(navegador) -> None:  # type: ignore[no-untyped-def]
    pg = navegador.new_page()
    pg.set_default_timeout(3000)
    # a tela das apólices também tem tabela e "Ver N itens"
    apolices = "<p>Ver 670 itens</p><table><thead><tr><th>Corretora</th></tr></thead></table>"
    pg.route(
        "https://assessorias.justos.com.br/**",
        lambda rota: rota.fulfill(
            content_type="text/html; charset=utf-8",
            body=_JUSTOS if rota.request.url.endswith("/relatorios") else apolices,
        ),
    )
    pg.goto("https://assessorias.justos.com.br/apolices")
    linhas, total = listas.ler_justos(pg)
    assert total == 3
    assert [linha[1] for linha in linhas] == ["Corretora A", "Corretora B", "Pessoa Fictícia"]
    assert [linha[0] for linha in linhas[:2]] == ["11222333000181", "11444777000161"]
    # spec 043, regra 10: o CPF fica no CSV (casa por documento); o código continua pf-<hash>
    assert linhas[2][0].startswith("pf-") and len(linhas[2][2]) == 11


@pytest.mark.parametrize(("status", "erro"), [(401, listas.FalhaLista), (500, PlaywrightError)])
def test_justos_com_401_na_consulta_vale_como_sessao_vencida(navegador, status, erro) -> None:  # type: ignore[no-untyped-def]
    pg = navegador.new_page()
    pg.set_default_timeout(1000)
    cors = {"access-control-allow-origin": "*"}
    pg.route("https://api.justos.com.br/**", lambda r: r.fulfill(status=status, headers=cors))
    pg.route(
        "https://assessorias.justos.com.br/**",
        lambda r: r.fulfill(
            content_type="text/html",
            body="<table></table><script>fetch('https://api.justos.com.br/x')</script>",
        ),
    )
    pg.goto("https://assessorias.justos.com.br/relatorios")
    with pytest.raises(erro) as falha:
        listas.ler_justos(pg)
    if status == 401:
        assert str(falha.value) == "navegador_sem_login"


def test_host_ok_so_https_do_host() -> None:
    assert listas._host_ok("https://a.zurich.com.br/x", "zurich.com.br")
    assert not listas._host_ok("http://zurich.com.br/", "zurich.com.br")
    assert not listas._host_ok("https://zurich.com.br.evil.test/", "zurich.com.br")


def test_ativar_aba_ativa_so_aba_do_host(monkeypatch: pytest.MonkeyPatch) -> None:
    import io
    import json

    chamadas: list[str] = []

    def falso(url: str, timeout: int):  # type: ignore[no-untyped-def]
        chamadas.append(url)
        corpo = [
            {"id": "x1", "type": "page", "url": "https://outro.test/"},
            {"id": "k2", "type": "service_worker", "url": "https://zurich.com.br/"},
            {"id": "z3", "type": "page", "url": "https://zurich.com.br/lista"},
        ]
        return io.BytesIO(json.dumps(corpo).encode())

    monkeypatch.setattr(listas, "urlopen", falso)
    listas._ativar_aba("zurich.com.br")
    assert chamadas == [
        "http://127.0.0.1:9224/json/list",
        "http://127.0.0.1:9224/json/activate/z3",
    ]


def test_suhai_soma_o_total_do_servidor(navegador) -> None:  # type: ignore[no-untyped-def]
    """O total vem da resposta, por tipo de pessoa; a tela aberta não importa."""
    pg = navegador.new_page()
    pg.set_content("""<p>Total de Registros: 9</p><script>
const L = {J: [...Array(101).keys()].map(i => ({id_Corretor: i + 1, ds_NomeRazaoSocial: 'Corretora ' + i,
    cd_Status: 1, count: 101})), F: [{id_Corretor: 900, ds_NomeRazaoSocial: 'Pessoa Fictícia', count: 1}]};
const http = {post: async (u, c) => ({data: L[c.cd_TipoPessoa].slice((c.PageNumber - 1) * 100, c.PageNumber * 100)})};
window.angular = {element: () => ({injector: () => ({get: () => http})})};
</script>""")  # noqa: E501
    linhas, total = listas.ler_suhai(pg)
    assert len(linhas) == total == 102


# --- spec 043: login só por clique e trava do Chrome ---


def test_motivo_login_pelos_textos() -> None:
    assert listas.motivo_login("Digite o código de verificação") == "login_codigo"
    assert listas.motivo_login("Marque: não sou um robô") == "login_captcha"
    assert listas.motivo_login("Sua senha expirou") == "login_senha"
    assert listas.motivo_login("Bem-vindo") is None


def test_entrar_para_sem_preenchimento_e_com_captcha(navegador) -> None:  # type: ignore[no-untyped-def]
    pg = navegador.new_page()
    pg.set_default_timeout(3000)
    pg.set_content('<form>Usuário <input name="u"> Senha <input type="password"></form>')
    with pytest.raises(listas.FalhaLista, match="login_campo_vazio"):
        listas.entrar(pg)
    pg.set_content('<p>Confirme que não sou um robô</p><input type="password">')
    with pytest.raises(listas.FalhaLista, match="login_captcha"):
        listas.entrar(pg)


def test_trava_chrome_um_por_vez(tmp_path: Path) -> None:
    arquivo = tmp_path / "trava"
    with listas.trava_chrome(arquivo=arquivo):
        with pytest.raises(listas.FalhaLista, match="chrome_ocupado"):
            with listas.trava_chrome(espera=0, arquivo=arquivo):
                pass
    with listas.trava_chrome(espera=0, arquivo=arquivo):
        pass


def test_piso_nao_cai_com_duas_leituras(tmp_path: Path, coletar: MagicMock) -> None:
    for n in (100, 85):
        coletar.return_value = (_linhas(n), n)
        listas.processar("ezze", _TENANT, False, MagicMock(return_value=0), pasta=tmp_path)
    coletar.return_value = (_linhas(70), 70)
    with pytest.raises(listas.FalhaLista, match="total_abaixo"):
        listas.processar("ezze", _TENANT, True, MagicMock(), pasta=tmp_path)


def test_entrar_confere_autofill_dos_dois_campos_sem_ler_valor() -> None:
    pg = MagicMock(spec=Page)
    pg.url = "https://portal.exemplo.test/login"
    form, usuario, senha, submit, vazio, corpo = (MagicMock() for _ in range(6))
    vazio.count.return_value = 0
    corpo.inner_text.return_value = "Entrar"
    form.count.return_value = 1
    usuario.count.return_value = 1
    senha.count.return_value = 1
    # senha com autofill, mas usuário vazio: deve parar antes do Enter sem ler input_value
    usuario.evaluate.return_value = False
    senha.evaluate.return_value = True

    def pg_loc(sel: str) -> MagicMock:
        if "body" in sel:
            return corpo
        if "form:visible" in sel:
            return form
        return vazio

    def form_loc(sel: str) -> MagicMock:
        if sel.startswith(":scope:has"):
            return submit
        return senha if 'type="password"' in sel else usuario

    pg.locator.side_effect = pg_loc
    form.locator.side_effect = form_loc
    with pytest.raises(listas.FalhaLista, match="login_campo_vazio"):
        listas.entrar(pg)
    submit.press.assert_not_called()
    senha.press.assert_not_called()
    usuario.input_value.assert_not_called()
    senha.input_value.assert_not_called()


_LANDING = """<meta charset="utf-8"><a>SOU CLIENTE E NÃO TENHO ACESSO</a> <a id="a">ACESSAR</a>
<script>
window.cliques = 0;
document.getElementById('a').onclick = () => {
  window.cliques++;
  setTimeout(() => document.body.insertAdjacentHTML('beforeend',
    '<form><input name="u"><input type="password"></form>'), 200);
};
</script>"""


def _landing(navegador, corpo: str) -> Page:  # type: ignore[no-untyped-def]
    pg: Page = navegador.new_page()
    pg.set_default_timeout(3000)
    pg.route("**/*", lambda rota: rota.fulfill(body=corpo, content_type="text/html"))
    pg.goto("https://portal.exemplo.test/Portal/Landing/")
    return pg


def test_landing_deslogada_e_sem_login(navegador) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(listas.FalhaLista, match="navegador_sem_login"):
        listas._sessao(_landing(navegador, _LANDING))
    listas._sessao(_landing(navegador, "<a>Sair</a>"))


def test_entrar_clica_em_acessar_uma_vez_e_espera_a_senha(navegador) -> None:  # type: ignore[no-untyped-def]
    pg = _landing(navegador, _LANDING)
    # sem preenchimento do Chrome, para nas validações de sempre, já no formulário
    with pytest.raises(listas.FalhaLista, match="login_campo_vazio"):
        listas.entrar(pg)
    assert pg.evaluate("window.cliques") == 1
    assert pg.locator('input[type="password"]').count() == 1


def test_entrar_clica_com_o_rotulo_por_cima_do_campo(navegador) -> None:  # type: ignore[no-untyped-def]
    campo = (
        '<div style="position:relative"><input id="{0}" name="{0}" type="{1}">'
        '<label for="{0}" style="position:absolute;inset:0">{0}</label></div>'
    )
    corpo = f"<form>{campo.format('u', 'text')}{campo.format('s', 'password')}</form>"
    pg = _landing(navegador, corpo)
    # chega à checagem do preenchimento em vez de travar no clique
    with pytest.raises(listas.FalhaLista, match="login_campo_vazio"):
        listas.entrar(pg)
    assert pg.evaluate("document.activeElement.id") == "s"


def _seletor_mapfre(*nomes: str, extra: str = "") -> str:
    itens = "".join(f"<ion-item>{n}</ion-item>" for n in nomes)
    return (
        f"{extra}<lib-rounded-select-filter-popover><ion-list class='select-filter__list'>"
        f"{itens}</ion-list></lib-rounded-select-filter-popover>"
    )


def test_mapfre_le_o_seletor_sem_todos(navegador) -> None:  # type: ignore[no-untyped-def]
    pg = navegador.new_page()
    pg.set_content(_seletor_mapfre("TODOS", "ALFA FICTICIA CORRETORA DE SEG", "Beta Ficticia"))
    linhas, total = listas.ler_mapfre(pg)
    assert total == 2
    assert [linha[1] for linha in linhas] == ["ALFA FICTICIA CORRETORA DE SEG", "Beta Ficticia"]
    assert all(linha[0].startswith("nome-") and linha[2:] == ("", "") for linha in linhas)
    assert listas.ler_mapfre(pg) == (linhas, total)
    pg.close()


def _portal_mapfre(navegador, tela: str, *, destino: str = ""):  # type: ignore[no-untyped-def]
    """Portal falso: a aba parada tem a janela vazia e, ao recarregar, entrega `tela`."""
    pg = navegador.new_page()
    pg.set_default_timeout(1500)
    vigia = (
        "<script>window.proibidos=[];window.cliquesCodigo=[];"
        "document.addEventListener('click',e=>{"
        "const alvo=e.target.closest('ion-item, ion-button, button');"
        "if(alvo?.closest('.broker-internal-code-modal')) cliquesCodigo.push(alvo.id);"
        "else if(!alvo?.matches('#abrir')) proibidos.push(1)},true)</script>"
    )
    recargas: list[str] = []

    def responder(rota) -> None:  # type: ignore[no-untyped-def]
        url = rota.request.url
        if url.endswith("/parada"):
            corpo = "<ion-modal class='broker-internal-code-modal'></ion-modal>"
        else:
            recargas.append(url)
            corpo = tela
            if destino and url.endswith("/tela-principal"):
                corpo = f"<script>location.replace('{destino}')</script>"
        rota.fulfill(content_type="text/html; charset=utf-8", body=vigia + corpo)

    pg.route("https://negocios.mapfre.com.br/**", responder)
    pg.goto("https://negocios.mapfre.com.br/parada")
    return pg, recargas


def _abridor(lista: str) -> str:
    return (
        "<rounded-select-whith-filter class='broker-select-with-icon'><ion-item id='abrir'>"
        "Corretora</ion-item></rounded-select-whith-filter><script>"
        "abrir.onclick=()=>{window.cliques=(window.cliques||0)+1;"
        f'document.body.insertAdjacentHTML("beforeend", "{lista}")}};'
        "document.addEventListener('keydown',e=>{if(e.key==='Escape')window.fechou=true})</script>"
    ).replace("class='select-filter__list'", "class=select-filter__list")


def test_mapfre_abre_o_seletor_com_um_clique_e_fecha(navegador) -> None:  # type: ignore[no-untyped-def]
    lista = _seletor_mapfre("TODOS", "Alfa Ficticia").replace("'", "")
    pg, recargas = _portal_mapfre(navegador, _abridor(lista))
    assert listas.ler_mapfre(pg)[1] == 1
    assert len(recargas) == 1
    assert pg.evaluate("[window.cliques, window.fechou, window.proibidos.length]") == [1, True, 0]
    assert pg.evaluate("window.cliquesCodigo") == []
    pg.close()


def test_mapfre_le_na_janela_do_codigo_sem_salvar(navegador) -> None:  # type: ignore[no-untyped-def]
    lista = _seletor_mapfre("TODOS", "Alfa Ficticia").replace("'", "")
    janela = (
        "<ion-modal class='broker-internal-code-modal' "
        "style='position:fixed;inset:0;display:block;background:white'>"
        "<select-whith-filter><ion-input id='campo'>Corretora</ion-input></select-whith-filter>"
        "<ion-button id='salvar'>Salvar</ion-button></ion-modal><script>campo.onclick=()=>"
        f'document.body.insertAdjacentHTML("beforeend", "{lista}")</script>'
    )
    pg, _ = _portal_mapfre(navegador, _abridor(lista) + janela)
    assert listas.ler_mapfre(pg)[1] == 1
    assert pg.evaluate("[window.cliques || 0, window.fechou]") == [0, True]
    assert pg.evaluate("window.cliquesCodigo") == []  # nem item nem Salvar
    pg.close()


def test_mapfre_janela_que_nao_carrega_e_sessao_vencida(navegador) -> None:  # type: ignore[no-untyped-def]
    janela = (
        "<ion-modal class='broker-internal-code-modal' "
        "style='position:fixed;inset:0;display:block;background:white'>carregando</ion-modal>"
    )
    pg, _ = _portal_mapfre(navegador, _abridor("") + janela)
    with pytest.raises(listas.FalhaLista, match="navegador_sem_login"):
        listas.ler_mapfre(pg)
    assert pg.evaluate("window.cliques || 0") == 0
    pg.close()


def test_mapfre_sai_da_sessao_morta_antes_do_login(
    navegador: Browser, monkeypatch: pytest.MonkeyPatch
) -> None:
    pg, _ = _portal_mapfre(
        navegador,
        "<ion-modal class='confirm-modal'><ion-button id='sair'>Sair</ion-button></ion-modal>"
        "<script>sair.onclick=()=>setTimeout(()=>{document.body.innerHTML="
        "'<form><input type=password></form>'},200)</script>",
    )
    entrar = MagicMock(side_effect=lambda p: p.goto("about:blank"))
    monkeypatch.setattr(listas, "entrar", entrar)
    leitor = MagicMock(side_effect=[listas.FalhaLista("navegador_sem_login"), ([], 7)])
    reservar = MagicMock()
    assert listas._ler(pg, leitor, reservar, listas._TELA_LOGIN["mapfre"]) == ([], 7)
    reservar.assert_called_once_with()
    entrar.assert_called_once_with(pg)
    pg.close()


@pytest.mark.parametrize("avisos", [1, 2])
def test_mapfre_fecha_o_ultimo_aviso_visivel_antes_do_login(
    navegador: Browser, monkeypatch: pytest.MonkeyPatch, avisos: int
) -> None:
    aviso = (
        "<ion-modal class='session-expired-modal' style='position:fixed;inset:0;background:white'>"
        "A sua sessão expirou! Por gentileza acesse novamente o portal."
        "<ion-button>Entendido</ion-button></ion-modal>"
    )
    pg, _ = _portal_mapfre(
        navegador,
        aviso * avisos
        + "<button>Entendido</button>"
        + aviso.replace("position:fixed", "display:none;position:fixed")
        + "<script>document.querySelectorAll('ion-modal ion-button')["
        + str(avisos - 1)
        + "].onclick=()=>setTimeout(()=>{document.body.innerHTML="
        "'<form><input type=password></form>'},200)</script>",
    )
    entrar = MagicMock(side_effect=lambda p: p.goto("about:blank"))
    monkeypatch.setattr(listas, "entrar", entrar)
    leitor = MagicMock(side_effect=[listas.FalhaLista("navegador_sem_login"), ([], 7)])
    reservar = MagicMock()
    assert listas._ler(pg, leitor, reservar, listas._TELA_LOGIN["mapfre"]) == ([], 7)
    reservar.assert_called_once_with()
    entrar.assert_called_once_with(pg)
    pg.close()


def _aviso_mapfre(classe: str, botao: str) -> str:
    return (
        f"<ion-modal class='{classe}' style='position:fixed;inset:0;display:block;"
        f"background:white'><ion-button>{botao}</ion-button></ion-modal>"
    )


# cada clique fica registrado; "Entendido" fecha só o próprio aviso e "Sair" leva ao login
_PILHA = """<script>window.cliques=[];
function aoClicar(e){const b=e.target.closest('ion-button'); if(!b) return;
cliques.push(b.textContent);
if(b.textContent==='Sair') document.body.innerHTML='<form><input type=password></form>';
else b.parentElement.remove();}
document.addEventListener('click',aoClicar)</script>"""


@pytest.mark.parametrize(
    ("tela", "cliques"),
    [
        # empilhados, e o "Sair" chega depois
        (
            _aviso_mapfre("session-expired-modal", "Entendido") * 2
            + "<script>setTimeout(()=>document.body.insertAdjacentHTML('beforeend',"
            + f'"{_aviso_mapfre("confirm-modal", "Sair")}"),2500)</script>',
            ["Entendido", "Entendido", "Sair"],
        ),
        # "Sair" já na tela tem preferência
        (
            _aviso_mapfre("session-expired-modal", "Entendido")
            + _aviso_mapfre("confirm-modal", "Sair"),
            ["Sair"],
        ),
        # "Sair" coberto por outro aviso: o clique barrado não derruba o laço
        (
            _aviso_mapfre("confirm-modal", "Sair")
            + _aviso_mapfre("session-expired-modal", "Entendido"),
            ["Entendido", "Sair"],
        ),
    ],
)
def test_mapfre_fecha_todos_os_avisos_antes_do_login(
    navegador: Browser, monkeypatch: pytest.MonkeyPatch, tela: str, cliques: list[str]
) -> None:
    pg, _ = _portal_mapfre(navegador, _PILHA + tela)
    vistos: list[list[str]] = []

    def entrar(p: Page) -> None:
        vistos.append(p.evaluate("window.cliques"))
        p.goto("about:blank")

    monkeypatch.setattr(listas, "entrar", entrar)
    leitor = MagicMock(side_effect=[listas.FalhaLista("navegador_sem_login"), ([], 7)])
    reservar = MagicMock()
    assert listas._ler(pg, leitor, reservar, listas._TELA_LOGIN["mapfre"]) == ([], 7)
    reservar.assert_called_once_with()
    assert vistos == [cliques]
    pg.close()


@pytest.mark.parametrize(("limite", "valor"), [("_MAPFRE_AVISOS", 3), ("_MAPFRE_PRAZO", 2.0)])
def test_mapfre_aviso_que_nao_fecha_para_no_limite(
    navegador: Browser, monkeypatch: pytest.MonkeyPatch, limite: str, valor: float
) -> None:
    pg, _ = _portal_mapfre(
        navegador,
        "<script>window.cliques=0;document.addEventListener('click',()=>cliques++)</script>"
        + _aviso_mapfre("session-expired-modal", "Entendido"),
    )
    monkeypatch.setattr(listas, limite, valor)
    leitor = MagicMock(side_effect=listas.FalhaLista("navegador_sem_login"))
    reservar = MagicMock()
    with pytest.raises(listas.FalhaLista, match="navegador_sem_login"):
        listas._ler(pg, leitor, reservar, listas._TELA_LOGIN["mapfre"])
    assert leitor.call_count == 2
    reservar.assert_not_called()
    assert 1 <= pg.evaluate("window.cliques") <= 8
    pg.close()


@pytest.mark.parametrize(("usuario_ok", "senha_ok"), [(True, True), (False, True), (True, False)])
def test_mapfre_entra_com_o_cpf_mascarado_so_se_o_chrome_pos_a_senha(
    usuario_ok: bool, senha_ok: bool
) -> None:
    pg = MagicMock(spec=Page)
    pg.url = "https://negocios.mapfre.com.br/acesso"
    form, usuario, senha, submit = (MagicMock() for _ in range(4))
    pg.locator.return_value.count.return_value = 0
    pg.locator.return_value.inner_text.return_value = "Entrar"
    vazio = pg.locator.return_value
    pg.locator.side_effect = lambda sel: form if sel == listas._FORMULARIO else vazio
    for campo in (form, usuario, senha):
        campo.count.return_value = 1
    usuario.evaluate.side_effect = lambda js: usuario_ok and js != listas._AUTOFILL
    senha.evaluate.return_value = senha_ok
    form.locator.side_effect = lambda sel: (
        submit if sel.startswith(":scope") else senha if sel == listas.CAMPO_SENHA else usuario
    )
    if usuario_ok and senha_ok:
        listas.entrar(pg)
        submit.press.assert_called_once_with("Enter")
    else:
        with pytest.raises(listas.FalhaLista, match="login_campo_vazio"):
            listas.entrar(pg)
        submit.press.assert_not_called()


@pytest.mark.parametrize(
    "tela",
    [
        "<p>Selecione o código interno</p>",
        # janela por cima do seletor: falha em vez de clicar nela
        _abridor("")
        + "<ion-modal style='position:fixed;inset:0;display:block'>"
        + "<ion-item>111</ion-item><ion-button>Continuar</ion-button></ion-modal>",
    ],
)
def test_mapfre_sem_seletor_falha_sem_clicar_em_nada(navegador, tela: str) -> None:  # type: ignore[no-untyped-def]
    pg, _ = _portal_mapfre(navegador, tela)
    with pytest.raises(listas.FalhaLista, match="tela_inesperada_ou_incompleta"):
        listas.ler_mapfre(pg)
    assert pg.evaluate("window.proibidos.length") == 0
    pg.close()


@pytest.mark.parametrize(
    ("tela", "destino"),
    [
        ("<input type='password'>", ""),
        ("<p>entre</p>", "/acesso"),
        # o portal fica na mesma tela, só com a janela de sessão expirada
        (
            "<ion-modal class='session-expired-modal'><ion-button>Entrar</ion-button></ion-modal>",
            "",
        ),
    ],
)
def test_mapfre_sessao_caida(navegador, tela: str, destino: str) -> None:  # type: ignore[no-untyped-def]
    pg, _ = _portal_mapfre(navegador, tela, destino=destino)
    with pytest.raises(listas.FalhaLista, match="navegador_sem_login"):
        listas.ler_mapfre(pg)
    assert pg.evaluate("window.proibidos.length") == 0
    pg.close()


def test_mapfre_recusa_lista_sem_todos(navegador) -> None:  # type: ignore[no-untyped-def]
    pg = navegador.new_page()
    pg.set_content(_seletor_mapfre("Alfa Ficticia"))
    with pytest.raises(listas.FalhaLista, match="tela_inesperada_ou_incompleta"):
        listas.ler_mapfre(pg)
    pg.close()


def test_mapfre_lista_muito_menor_e_recusada(tmp_path: Path, coletar: MagicMock) -> None:
    cruzar = MagicMock(return_value=0)
    coletar.return_value = (_linhas(100), 100)
    assert listas.processar("mapfre", _TENANT, False, cruzar, pasta=tmp_path) == 0
    coletar.return_value = (_linhas(79), 79)
    with pytest.raises(listas.FalhaLista, match="total_abaixo_de_80_por_cento"):
        listas.processar("mapfre", _TENANT, False, cruzar, pasta=tmp_path)
    cruzar.assert_called_once()


# --- abertura automática da aba do portal ---


def _cdp_falso(
    monkeypatch: pytest.MonkeyPatch, paginas: list[MagicMock]
) -> tuple[MagicMock, MagicMock, MagicMock]:
    monkeypatch.setattr(drive_legados, "_cdp_no_ar", lambda: True)
    ctx = MagicMock()
    ctx.pages = paginas
    browser = MagicMock(spec=Browser)
    browser.contexts = [ctx]
    cdp = MagicMock()
    browser.new_browser_cdp_session.return_value = cdp
    pw = MagicMock()
    pw.chromium.connect_over_cdp.return_value = browser
    cm = MagicMock()
    cm.__enter__.return_value = pw
    cm.__exit__.return_value = False
    monkeypatch.setattr(listas, "sync_playwright", lambda: cm)
    monkeypatch.setattr(listas, "_ativar_aba", lambda _host: False)
    return browser, ctx, cdp


def _nova_pagina(url: str) -> MagicMock:
    pg = MagicMock(spec=Page)
    pg.url = url
    pg.locator.return_value.count.return_value = 0
    return pg


@pytest.mark.parametrize("chrome_aberto", [False, True])
def test_garante_chrome_antes_de_conectar(
    monkeypatch: pytest.MonkeyPatch, chrome_aberto: bool
) -> None:
    aberta = _nova_pagina("https://portal.ezzeseguros.com.br/portal/#/home")
    _cdp_falso(monkeypatch, [aberta])
    ativar = MagicMock(return_value=False)
    monkeypatch.setattr(listas, "_ativar_aba", ativar)
    leitor = MagicMock(return_value=([], 4))
    ordem = MagicMock()
    sondar = MagicMock(side_effect=[True] if chrome_aberto else [False, True])
    powershell = MagicMock()
    ordem.attach_mock(sondar, "sondar")
    ordem.attach_mock(powershell, "powershell")
    ordem.attach_mock(ativar, "ativar")
    monkeypatch.setattr(drive_legados, "_cdp_no_ar", sondar)
    monkeypatch.setattr(subprocess, "run", powershell)
    monkeypatch.setattr(time, "sleep", lambda _s: None)

    assert listas.ler_na_aba("ezze", leitor) == ([], 4)

    etapas = ["sondar"] if chrome_aberto else ["sondar", "powershell", "sondar"]
    assert [evento[0] for evento in ordem.mock_calls] == [*etapas, "ativar"]
    if not chrome_aberto:
        assert powershell.call_args.args[0][0] == "powershell.exe"
    leitor.assert_called_once_with(aberta)


@pytest.mark.parametrize("erro", [drive_legados.FalhaDrive, OSError, subprocess.SubprocessError])
def test_falha_ao_garantir_chrome_impede_conexao(
    monkeypatch: pytest.MonkeyPatch, erro: type[Exception]
) -> None:
    garantir = MagicMock(side_effect=erro("falha simulada"))
    monkeypatch.setattr(drive_legados, "_garantir_chrome", garantir)
    ativar = MagicMock()
    monkeypatch.setattr(listas, "_ativar_aba", ativar)
    playwright = MagicMock()
    monkeypatch.setattr(listas, "sync_playwright", playwright)
    leitor = MagicMock()

    with pytest.raises(listas.FalhaLista, match="^navegador_indisponivel$"):
        listas.ler_na_aba("ezze", leitor)

    garantir.assert_called_once_with()
    ativar.assert_not_called()
    playwright.assert_not_called()
    leitor.assert_not_called()


@pytest.mark.parametrize("unit", ["crm-leitura-portais.service", "crm-ezze-coleta.service"])
def test_unit_de_leitura_tem_powershell_no_path(unit: str) -> None:
    deploy = Path(__file__).resolve().parents[2] / "deploy" / "local"
    prefixo = "Environment=PATH="
    linhas = (deploy / unit).read_text().splitlines()
    (path,) = [linha.removeprefix(prefixo) for linha in linhas if linha.startswith(prefixo)]
    assert "/mnt/c/Windows/System32/WindowsPowerShell/v1.0" in path.split(":")


def test_aba_aberta_nao_abre_outra(monkeypatch: pytest.MonkeyPatch) -> None:
    aberta = _nova_pagina("https://portal.ezzeseguros.com.br/portal/#/home")
    browser, _, cdp = _cdp_falso(monkeypatch, [aberta])
    leitor = MagicMock(return_value=([], 4))

    assert listas.ler_na_aba("ezze", leitor) == ([], 4)

    leitor.assert_called_once_with(aberta)
    aberta.wait_for_load_state.assert_not_called()
    browser.new_browser_cdp_session.assert_not_called()
    cdp.send.assert_not_called()
    aberta.close.assert_not_called()
    browser.close.assert_not_called()


@pytest.mark.parametrize(
    ("seguradora", "url"),
    [
        ("zurich", "https://espacoparceiros.zurich.com.br/"),
        ("ezze", "https://portal.ezzeseguros.com.br/portal/"),
        ("suhai", "https://suhaiseguradoracotacao.com.br/login"),
        ("justos", "https://assessorias.justos.com.br/"),
        ("mapfre", "https://negocios.mapfre.com.br/acesso"),
    ],
)
def test_sem_aba_abre_uma_em_segundo_plano_e_le(
    monkeypatch: pytest.MonkeyPatch, seguradora: str, url: str
) -> None:
    em_branco = _nova_pagina("about:blank")
    criada = _nova_pagina(url)
    browser, ctx, cdp = _cdp_falso(monkeypatch, [em_branco])
    ativar = MagicMock(return_value=False)
    monkeypatch.setattr(listas, "_ativar_aba", ativar)
    monkeypatch.setattr(time, "sleep", lambda _s: None)

    def abrir(metodo: str, params: dict[str, object]) -> dict[str, str]:
        assert metodo == "Target.createTarget"
        assert params == {"url": url, "background": True}
        return {"targetId": "novo"}

    cdp.send.side_effect = abrir
    # simula a página aparecendo no contexto só depois do primeiro wait_for_event
    ctx.wait_for_event.side_effect = lambda *_a, **_kw: ctx.pages.append(criada)
    leitor = MagicMock(return_value=([], 9))

    assert listas.ler_na_aba(seguradora, leitor) == ([], 9)

    cdp.send.assert_called_once_with("Target.createTarget", {"url": url, "background": True})
    assert ativar.call_args_list == [call(listas._HOSTS[seguradora])] * 2
    criada.wait_for_load_state.assert_called_once_with("networkidle", timeout=15000)
    leitor.assert_called_once_with(criada)
    em_branco.close.assert_not_called()
    criada.close.assert_not_called()
    browser.close.assert_not_called()


def test_aba_que_nao_abre_falha_com_aba_nao_abriu(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(listas, "_ESPERA_ABA", 0.01)
    monkeypatch.setattr(time, "sleep", lambda _s: None)
    em_branco = _nova_pagina("about:blank")
    browser, _, cdp = _cdp_falso(monkeypatch, [em_branco])
    cdp.send.return_value = {"targetId": "novo"}
    leitor = MagicMock()

    with pytest.raises(listas.FalhaLista, match="aba_nao_abriu"):
        listas.ler_na_aba("zurich", leitor)

    assert cdp.send.call_args_list == [
        call(
            "Target.createTarget",
            {"url": "https://espacoparceiros.zurich.com.br/", "background": True},
        ),
        call("Target.closeTarget", {"targetId": "novo"}),
    ]
    leitor.assert_not_called()
    em_branco.close.assert_not_called()
    browser.close.assert_not_called()


def test_erro_cdp_ao_abrir_aba_falha_com_aba_nao_abriu(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(time, "sleep", lambda _s: None)
    browser, _, cdp = _cdp_falso(monkeypatch, [])
    cdp.send.side_effect = PlaywrightError("alvo recusado")
    leitor = MagicMock()

    with pytest.raises(listas.FalhaLista, match="aba_nao_abriu"):
        listas.ler_na_aba("mapfre", leitor)

    leitor.assert_not_called()
    browser.close.assert_not_called()


@pytest.mark.parametrize("precisa_login", [False, True])
def test_aba_nova_chama_reserva_de_login_no_maximo_uma_vez(
    monkeypatch: pytest.MonkeyPatch, precisa_login: bool
) -> None:
    monkeypatch.setattr(time, "sleep", lambda _s: None)
    url = (
        listas._URLS_INICIAIS["suhai"]
        if precisa_login
        else "https://suhaiseguradoracotacao.com.br/home"
    )
    criada = _nova_pagina(url)
    _, ctx, cdp = _cdp_falso(monkeypatch, [])
    cdp.send.side_effect = lambda *_a, **_kw: ctx.pages.append(criada) or {"targetId": "novo"}
    entrar = MagicMock(
        side_effect=lambda pg: setattr(pg, "url", "https://suhaiseguradoracotacao.com.br/home")
    )
    monkeypatch.setattr(listas, "entrar", entrar)
    reservar = MagicMock()
    leitor = MagicMock(return_value=([], 3))

    assert listas.ler_na_aba("suhai", leitor, reservar_login=reservar) == ([], 3)

    assert reservar.call_count == (1 if precisa_login else 0)
    assert entrar.call_count == (1 if precisa_login else 0)
    leitor.assert_called_once_with(criada)


def test_aba_em_erro_recarrega_sem_abrir_outra(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(time, "sleep", lambda _s: None)
    em_branco = _nova_pagina("about:blank")
    erro_outro = _nova_pagina("chrome-error://chromewebdata/")
    erro_ezze = _nova_pagina("chrome-error://chromewebdata/")
    browser, ctx, cdp = _cdp_falso(monkeypatch, [em_branco, erro_outro, erro_ezze])
    monkeypatch.setattr(listas, "_ativar_aba", lambda _host: True)

    def cdp_pagina(pg: MagicMock) -> MagicMock:
        sessao = MagicMock()
        url_real = (
            "https://portal.ezzeseguros.com.br/portal/#/home"
            if pg is erro_ezze
            else "https://outro.test/"
        )
        sessao.send.return_value = {"targetInfo": {"targetId": "t", "url": url_real}}
        return sessao

    for pg in (erro_outro, erro_ezze):
        pg.context = ctx
    ctx.new_cdp_session.side_effect = cdp_pagina
    erro_ezze.goto.side_effect = lambda url, **_: setattr(erro_ezze, "url", url)
    leitor = MagicMock(return_value=([], 5))

    assert listas.ler_na_aba("ezze", leitor) == ([], 5)

    erro_ezze.goto.assert_called_once_with(
        "https://portal.ezzeseguros.com.br/portal/", wait_until="domcontentloaded"
    )
    erro_ezze.wait_for_load_state.assert_called_once_with("networkidle", timeout=15000)
    leitor.assert_called_once_with(erro_ezze)
    browser.new_browser_cdp_session.assert_not_called()
    cdp.send.assert_not_called()
    for pg in (em_branco, erro_outro, erro_ezze):
        pg.close.assert_not_called()


@pytest.mark.parametrize("com_aba_em_erro", [False, True])
def test_aba_em_erro_que_nao_carrega_nao_abre_outra(
    monkeypatch: pytest.MonkeyPatch, com_aba_em_erro: bool
) -> None:
    monkeypatch.setattr(time, "sleep", lambda _s: None)
    erro = _nova_pagina("chrome-error://chromewebdata/")
    paginas = [erro] if com_aba_em_erro else [_nova_pagina("about:blank")]
    browser, ctx, cdp = _cdp_falso(monkeypatch, paginas)
    monkeypatch.setattr(listas, "_ativar_aba", lambda _host: True)
    erro.context = ctx
    sessao = MagicMock()
    sessao.send.return_value = {
        "targetInfo": {"targetId": "t", "url": "https://portal.ezzeseguros.com.br/portal/"}
    }
    ctx.new_cdp_session.return_value = sessao
    erro.goto.side_effect = PlaywrightError("net::ERR_CONNECTION_REFUSED")
    leitor = MagicMock()

    with pytest.raises(listas.FalhaLista, match="aba_nao_abriu"):
        listas.ler_na_aba("ezze", leitor)

    leitor.assert_not_called()
    browser.new_browser_cdp_session.assert_not_called()
    cdp.send.assert_not_called()
    erro.close.assert_not_called()
    browser.close.assert_not_called()


@pytest.mark.parametrize("ativou", [True, False])
def test_aba_que_aparece_na_segunda_tentativa_nao_duplica(
    monkeypatch: pytest.MonkeyPatch, ativou: bool
) -> None:
    aberta = _nova_pagina("https://portal.ezzeseguros.com.br/portal/#/home")
    browser, ctx, cdp = _cdp_falso(monkeypatch, [])
    monkeypatch.setattr(listas, "_ativar_aba", lambda _host: ativou)
    esperas: list[float] = []

    def dormir(seg: float) -> None:
        esperas.append(seg)
        if len(esperas) == 2:
            ctx.pages.append(aberta)

    monkeypatch.setattr(time, "sleep", dormir)
    leitor = MagicMock(return_value=([], 8))

    assert listas.ler_na_aba("ezze", leitor) == ([], 8)

    assert esperas == [0.5, 0.5]
    leitor.assert_called_once_with(aberta)
    aberta.wait_for_load_state.assert_not_called()
    browser.new_browser_cdp_session.assert_not_called()
    cdp.send.assert_not_called()


@pytest.mark.parametrize(("sessao_valida", "estoura_espera"), [(True, False), (False, True)])
def test_formulario_que_demora_na_aba_nova_espera_assentar(
    monkeypatch: pytest.MonkeyPatch, sessao_valida: bool, estoura_espera: bool
) -> None:
    monkeypatch.setattr(time, "sleep", lambda _s: None)
    criada = _nova_pagina(listas._URLS_INICIAIS["suhai"])
    _, ctx, cdp = _cdp_falso(monkeypatch, [])
    cdp.send.side_effect = lambda *_a, **_kw: ctx.pages.append(criada) or {"targetId": "novo"}

    def assentar(_estado: str, **_kw: object) -> None:
        if estoura_espera:
            raise PlaywrightError("timeout")
        if sessao_valida:
            criada.url = "https://suhaiseguradoracotacao.com.br/home"

    criada.wait_for_load_state.side_effect = assentar
    entrar = MagicMock(
        side_effect=lambda pg: setattr(pg, "url", "https://suhaiseguradoracotacao.com.br/home")
    )
    monkeypatch.setattr(listas, "entrar", entrar)
    reservar = MagicMock()
    leitor = MagicMock(return_value=([], 6))

    assert listas.ler_na_aba("suhai", leitor, reservar_login=reservar) == ([], 6)

    criada.wait_for_load_state.assert_called_once_with("networkidle", timeout=15000)
    assert reservar.call_count == (0 if sessao_valida else 1)
    assert entrar.call_count == (0 if sessao_valida else 1)
    leitor.assert_called_once_with(criada)


@pytest.mark.parametrize("durante_carga", [False, True])
def test_redirecionamento_para_outro_host_em_duas_rodadas_nao_acumula(
    monkeypatch: pytest.MonkeyPatch, durante_carga: bool
) -> None:
    monkeypatch.setattr(listas, "_ESPERA_ABA", 0.01)
    monkeypatch.setattr(time, "sleep", lambda _s: None)
    em_branco = _nova_pagina("about:blank")
    browser, ctx, cdp = _cdp_falso(monkeypatch, [em_branco])
    por_id: dict[str, MagicMock] = {}
    fechados: list[str] = []
    contador = 0

    def enviar(metodo: str, params: dict[str, object]) -> dict[str, object]:
        nonlocal contador
        if metodo == "Target.createTarget":
            contador += 1
            tid = f"alvo-{contador}"
            url = (
                "https://espacoparceiros.zurich.com.br/" if durante_carga else "https://outro.test/"
            )
            pg = _nova_pagina(url)
            if durante_carga:
                pg.wait_for_load_state.side_effect = lambda *_a, **_kw: setattr(
                    pg, "url", "https://outro.test/"
                )
            por_id[tid] = pg
            ctx.pages.append(pg)
            return {"targetId": tid}
        if metodo == "Target.closeTarget":
            tid = str(params["targetId"])
            fechados.append(tid)
            pg_removida = por_id.pop(tid)
            ctx.pages[:] = [p for p in ctx.pages if p is not pg_removida]
            return {"success": True}
        raise AssertionError(metodo)

    cdp.send.side_effect = enviar
    leitor = MagicMock()

    for _ in range(2):
        with pytest.raises(listas.FalhaLista, match="aba_nao_abriu"):
            listas.ler_na_aba("zurich", leitor)

    assert fechados == ["alvo-1", "alvo-2"]
    assert ctx.pages == [em_branco]
    leitor.assert_not_called()
    em_branco.close.assert_not_called()
    browser.close.assert_not_called()


@pytest.mark.parametrize(
    ("etapa", "motivo", "fecha"),
    [
        ("carga", "aba_nao_abriu", True),
        ("leitor_playwright", "aba_nao_abriu", True),
        ("leitor_falha", "lista_vazia", True),
        ("leitor_falha_no_portal", "lista_vazia", False),
    ],
)
def test_aba_nova_que_falha_na_leitura_so_fica_aberta_no_portal(
    monkeypatch: pytest.MonkeyPatch, etapa: str, motivo: str, fecha: bool
) -> None:
    monkeypatch.setattr(time, "sleep", lambda _s: None)
    criada = _nova_pagina("https://espacoparceiros.zurich.com.br/")
    browser, ctx, cdp = _cdp_falso(monkeypatch, [])

    def enviar(metodo: str, _params: dict[str, object]) -> dict[str, object]:
        if metodo == "Target.createTarget":
            ctx.pages.append(criada)
        return {"targetId": "novo"}

    cdp.send.side_effect = enviar
    if etapa == "carga":
        criada.wait_for_function.side_effect = PlaywrightError("timeout")

    def ler(pagina: MagicMock) -> None:
        if etapa != "leitor_falha_no_portal":
            pagina.url = "https://outro.test/"
        if etapa == "leitor_playwright":
            raise PlaywrightError("seletor sumiu")
        raise listas.FalhaLista("lista_vazia")

    with pytest.raises(listas.FalhaLista, match=f"^{motivo}$"):
        listas.ler_na_aba("zurich", MagicMock(side_effect=ler))

    fechamentos = [c for c in cdp.send.call_args_list if c.args[0] == "Target.closeTarget"]
    assert fechamentos == ([call("Target.closeTarget", {"targetId": "novo"})] if fecha else [])
    browser.close.assert_not_called()


def test_aba_que_ja_existia_nunca_e_fechada(monkeypatch: pytest.MonkeyPatch) -> None:
    aberta = _nova_pagina("https://espacoparceiros.zurich.com.br/lista")
    browser, ctx, cdp = _cdp_falso(monkeypatch, [aberta])
    leitor = MagicMock(side_effect=PlaywrightError("seletor sumiu"))

    with pytest.raises(listas.FalhaLista, match="tela_inesperada_ou_incompleta"):
        listas.ler_na_aba("zurich", leitor)

    assert ctx.pages == [aberta]
    aberta.close.assert_not_called()
    cdp.send.assert_not_called()
    browser.close.assert_not_called()


def test_aba_nao_abriu_e_erro_nas_listas_fechadas() -> None:
    from app.cadastros import leitura_arquivo, leitura_gravador
    from app.ezze import gravar as ezze_gravar
    from app.justos import configuracao as justos_config
    from app.robos import fontes

    assert leitura_gravador.situacao_da_falha("aba_nao_abriu") == "falha"
    assert "aba_nao_abriu" in leitura_arquivo.MOTIVOS_NAVEGADOR
    assert "aba_nao_abriu" in ezze_gravar.FALHAS_DO_LEITOR
    esperado = "A aba do portal não abriu no Chrome dos robôs."
    assert fontes._MOTIVOS_LEITURA["aba_nao_abriu"] == esperado
    assert justos_config.texto_falha("aba_nao_abriu") == esperado
