"""Spec 017g, regra 11: cópia externa dos documentos cifrados, com o backup.sh inteiro.

O PowerShell é trocado por um executável falso que atende as mesmas operações numa pasta
temporária (o script PowerShell em si não é exercitado). Postgres, HOME e documentos também são
fictícios. Pula sem age/mise, como o test_backup_uploads.
"""

import shutil
import subprocess
from pathlib import Path

import pytest

from tests.test_backup_uploads import DEPLOY, PATH_AGE, _ambiente, _rodar

pytestmark = pytest.mark.skipif(PATH_AGE is None, reason="sem age/mise/tar")

DOCUMENTO = b"%PDF-1.4\n% documento ficticio"
DESTINO = r"G:\Pasta Ficticia"

# Só enxerga o que o WSLENV declara, como o Windows. Sem OPERACAO, é a cópia do dump.
POWERSHELL_FALSO = r"""#!/usr/bin/env bash
set -euo pipefail
for v in DESTINO ORIGEM OPERACAO ARQUIVO NOVO; do
  [[ ":$WSLENV:" == *":$v:"* ]] || unset "$v"
done
op=${OPERACAO:-dump}
echo "$op" >> "$TESTE/operacoes"
[[ "$DESTINO" == 'G:\Pasta Ficticia' ]] || exit 3
cd "$TESTE/drive"
[[ $op == dump ]] || cat > /dev/null  # o powershell.exe também engole o stdin
if [[ "${FALHAR:-}" == "$op" ]]; then
  [[ $op != copiar ]] || head -c 10 "$ORIGEM" > "$ARQUIVO"
  echo "erro em $DESTINO" >&2
  exit 1
fi
case $op in
  dump) cp "$ORIGEM" . ;;
  copiar) cp "$ORIGEM" "$ARQUIVO"; [[ -z "${CORROMPER:-}" ]] || printf x >> "$ARQUIVO" ;;
  conferir)
    printf '%s\r\n' "$(stat -c %s "$ARQUIVO")" "$(sha256sum < "$ARQUIVO" | cut -d' ' -f1)" ;;
  renomear) mv -f "$ARQUIVO" "$NOVO" ;;
  listar) find . -maxdepth 1 -type f -printf '%f\r\n' ;;
  apagar) rm "$ARQUIVO" ;;
esac
"""


def _executavel(caminho: Path, texto: str) -> None:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_text(texto, encoding="utf-8")
    caminho.chmod(0o700)


class Cenario:
    def __init__(self, tmp: Path) -> None:
        self.tmp = tmp
        self.raiz = tmp / "raiz"
        self.drive = tmp / "drive"
        self.drive.mkdir()
        self.config = tmp / "home" / ".config" / "crm"
        self.config.mkdir(parents=True)
        pasta = self.raiz / "uploads" / "inquilino"
        pasta.mkdir(parents=True)
        (pasta / "documento-ficticio").write_bytes(DOCUMENTO)
        env, self.chave = _ambiente(tmp, self.raiz)

        bin_falso = tmp / "bin"
        _executavel(bin_falso / "powershell", POWERSHELL_FALSO)
        _executavel(bin_falso / "wslpath", '#!/bin/sh\necho "$2"\n')
        _executavel(bin_falso / "mise", f'#!/bin/sh\necho "{bin_falso}"\n')
        _executavel(bin_falso / "pg_isready", "#!/bin/sh\n")
        _executavel(bin_falso / "psql", "#!/bin/sh\necho 1\n")
        _executavel(bin_falso / "pg_dump", "#!/bin/sh\necho dump ficticio\n")
        _executavel(self.raiz / "current/backend/.venv/bin/python", "#!/bin/sh\n")
        self.deploy = tmp / "deploy"
        self.deploy.mkdir()
        shutil.copy(DEPLOY / "backup.sh", self.deploy)
        comum = (DEPLOY / "comum.sh").read_text(encoding="utf-8").splitlines()
        trocas = {"PGBIN": str(bin_falso), "POWERSHELL": str(bin_falso / "powershell")}
        for nome, valor in trocas.items():
            [i] = [i for i, x in enumerate(comum) if x.startswith(f"readonly {nome}=")]
            comum[i] = f"readonly {nome}={valor}"
        (self.deploy / "comum.sh").write_text("\n".join(comum) + "\n", encoding="utf-8")

        self.env = dict(
            env,
            HOME=str(tmp / "home"),
            TESTE=str(tmp),
            MISE=str(bin_falso / "mise"),
            CRM_BANCO="crm_ficticio",
            CRM_ENV_MIGRACAO=str(tmp / "ausente"),
            MIGRATION_DATABASE_URL="postgresql:///crm_ficticio",
        )
        self.env.pop("CRM_BACKUP_DESTINO_WIN", None)

    def ligar(self, *nomes: str) -> None:
        for nome in nomes:
            (self.config / nome).write_text(DESTINO + "\r\n", encoding="utf-8")

    def backup(self, **extra: str) -> subprocess.CompletedProcess[str]:
        feito = _rodar("bash", str(self.deploy / "backup.sh"), env=dict(self.env, **extra))
        saida = feito.stdout + feito.stderr
        assert "Pasta Ficticia" not in saida and "documento-ficticio" not in saida
        # o backup local sai inteiro em qualquer cenário
        assert len(list((self.raiz / "backup").glob("*.age"))) == 3, saida
        return feito

    def fora(self) -> set[str]:
        return {p.name for p in self.drive.iterdir()}

    def antigas(self, quantas: int) -> set[str]:
        nomes = {f"2020-01-{dia:02}.uploads.tar.age" for dia in range(1, quantas + 1)}
        for nome in nomes:
            (self.drive / nome).write_bytes(b"antiga")
        return nomes


DUMP = "backup-destino-windows"
DOCUMENTOS = "backup-documentos-destino-windows"


@pytest.fixture
def cenario(tmp_path: Path) -> Cenario:
    return Cenario(tmp_path)


def test_sem_configuracao_nada_sai(cenario: Cenario) -> None:
    feito = cenario.backup()
    assert feito.returncode == 0, feito.stderr
    assert not (cenario.tmp / "operacoes").exists()


def test_configuracao_do_dump_nao_envia_documentos(cenario: Cenario) -> None:
    cenario.ligar(DUMP)
    feito = cenario.backup()
    assert feito.returncode == 0, feito.stderr
    assert (cenario.tmp / "operacoes").read_text() == "dump\n"
    [unico] = cenario.fora()
    assert unico.endswith(".dump.age")


def test_ida_e_volta_a_partir_da_copia_externa(cenario: Cenario) -> None:
    cenario.ligar(DOCUMENTOS)
    feito = cenario.backup()
    assert feito.returncode == 0, feito.stderr
    [nome] = cenario.fora()  # nem dump nem provas
    assert nome.endswith(".uploads.tar.age")
    copia = cenario.drive / nome
    assert copia.read_bytes() == (cenario.raiz / "backup" / nome).read_bytes()
    assert DOCUMENTO not in copia.read_bytes()

    novo = cenario.tmp / "restaurado"
    script = str(DEPLOY / "restaurar.sh")
    volta = _rodar(script, "--uploads", str(copia), str(cenario.chave), str(novo), env=cenario.env)
    assert volta.returncode == 0, volta.stderr
    assert (novo / "uploads/inquilino/documento-ficticio").read_bytes() == DOCUMENTO

    # rodar de novo no mesmo dia troca a cópia, sem acumular
    assert cenario.backup().returncode == 0
    assert cenario.fora() == {nome}
    assert copia.read_bytes() == (cenario.raiz / "backup" / nome).read_bytes()


def test_retencao_externa_so_apaga_o_padrao_exato(cenario: Cenario) -> None:
    cenario.ligar(DOCUMENTOS)
    cenario.antigas(9)
    alheios = {
        "2020-01-01.dump.age",
        "2020-01-01.provas.tar.age",
        "2020-01-01.uploads.tar.age.bak",
        "x2020-01-01.uploads.tar.age",
        "2020-1-01.uploads.tar.age",
        "2020-01-01.uploads-tar.age",
        "2020-01-01.uploads.tar.age (1)",
        "contrato.pdf",
    }
    for nome in alheios:
        (cenario.drive / nome).write_bytes(b"alheio")
    # nome alheio em cp850, como o PowerShell devolve: não pode desligar a retenção
    alheio_cp850 = Path(bytes(cenario.drive).decode() + "/f\udc82rias.txt")
    alheio_cp850.write_bytes(b"alheio")
    (cenario.drive / "2020-01-03.uploads.tar.age.parcial").write_bytes(b"resto de queda")

    feito = cenario.backup()
    assert feito.returncode == 0, feito.stderr
    [nova] = [p.name for p in (cenario.raiz / "backup").glob("*.uploads.tar.age")]
    ficam = {f"2020-01-{dia:02}.uploads.tar.age" for dia in range(4, 10)}
    assert cenario.fora() == alheios | {alheio_cp850.name, nova} | ficam


@pytest.mark.parametrize(
    "defeito",
    [
        {"FALHAR": "copiar"},
        {"FALHAR": "conferir"},
        {"CORROMPER": "1"},
    ],
    ids=["copiar", "conferir", "corromper"],
)
def test_falha_no_meio_nao_deixa_parcial_nem_apaga_antigas(
    cenario: Cenario, defeito: dict[str, str]
) -> None:
    cenario.ligar(DUMP, DOCUMENTOS)
    antigas = cenario.antigas(9)
    feito = cenario.backup(**defeito)
    assert feito.returncode == 1
    assert "backup local ok, mas a cópia dos documentos para fora falhou" in feito.stderr
    [dump] = cenario.fora() - antigas  # a cópia do dump saiu mesmo assim
    assert dump.endswith(".dump.age")
    assert antigas <= cenario.fora()


def test_falha_ao_renomear_guarda_a_copia_conferida(cenario: Cenario) -> None:
    cenario.ligar(DOCUMENTOS)
    antigas = cenario.antigas(9)
    feito = cenario.backup(FALHAR="renomear")
    assert feito.returncode == 1 and "ficou como .parcial" in feito.stderr
    [parcial] = cenario.fora() - antigas
    [local] = (cenario.raiz / "backup").glob("*.uploads.tar.age")
    assert parcial == f"{local.name}.parcial"
    assert (cenario.drive / parcial).read_bytes() == local.read_bytes()
    assert antigas <= cenario.fora()
    # a próxima cópia que der certo limpa o .parcial
    assert cenario.backup().returncode == 0
    assert parcial not in cenario.fora() and local.name in cenario.fora()


def test_relogio_errado_nao_apaga_a_copia_de_hoje(cenario: Cenario) -> None:
    cenario.ligar(DOCUMENTOS)
    futuras = {f"2099-01-{dia:02}.uploads.tar.age" for dia in range(1, 8)}
    for nome in futuras:
        (cenario.drive / nome).write_bytes(b"futura")
    feito = cenario.backup()
    assert feito.returncode == 0, feito.stderr
    [nova] = [p.name for p in (cenario.raiz / "backup").glob("*.uploads.tar.age")]
    assert cenario.fora() == {nova} | futuras - {"2099-01-01.uploads.tar.age"}


def test_falha_ao_conferir_tem_mensagem_propria(cenario: Cenario) -> None:
    cenario.ligar(DOCUMENTOS)
    assert "não consegui conferir" in cenario.backup(FALHAR="conferir").stderr
    assert "não confere com o original" in cenario.backup(CORROMPER="1").stderr


def test_falha_ao_listar_nao_apaga_antigas(cenario: Cenario) -> None:
    cenario.ligar(DOCUMENTOS)
    antigas = cenario.antigas(9)
    feito = cenario.backup(FALHAR="listar")
    assert feito.returncode == 1
    assert antigas <= cenario.fora()


def test_falha_do_dump_nao_impede_os_documentos(cenario: Cenario) -> None:
    cenario.ligar(DUMP, DOCUMENTOS)
    feito = cenario.backup(FALHAR="dump")
    assert feito.returncode == 1
    assert "a cópia para o Google Drive falhou" in feito.stderr
    [nome] = cenario.fora()
    assert nome.endswith(".uploads.tar.age")


def test_arquivo_sem_cifra_e_recusado(cenario: Cenario) -> None:
    cenario.ligar(DOCUMENTOS)
    aberto = cenario.tmp / "2026-12-24.uploads.tar.age"
    aberto.write_bytes(b"\0tar aberto com documento")
    cmd = f'. "{cenario.deploy}/comum.sh"; copia_documentos_fora "$1" "$2"'
    args = ("teste", str(aberto), str(cenario.config / DOCUMENTOS))
    feito = _rodar("bash", "-c", cmd, *args, env=cenario.env)
    assert feito.returncode == 1 and "não está cifrado" in feito.stderr
    assert not (cenario.tmp / "operacoes").exists()


@pytest.mark.parametrize("conteudo", ["", "pasta relativa\n"])
def test_configuracao_invalida_falha_sem_enviar(cenario: Cenario, conteudo: str) -> None:
    (cenario.config / DOCUMENTOS).write_text(conteudo, encoding="utf-8")
    feito = cenario.backup()
    assert feito.returncode == 1 and "caminho completo do Windows" in feito.stderr
    assert not (cenario.tmp / "operacoes").exists()
