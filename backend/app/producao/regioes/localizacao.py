"""Posição das corretoras a partir do CNEFE do IBGE (spec 049). Só o operador roda.

Nenhum nome, documento, endereço ou coordenada sai daqui: o resultado são contagens. O arquivo
(2,2 milhões de linhas) é lido em fluxo; só ficam na memória os pontos dos endereços procurados.
"""

import csv
import re
from array import array
from collections import Counter
from collections.abc import Iterable, Iterator
from pathlib import Path
from statistics import median
from typing import Any, Literal, NamedTuple
from uuid import UUID

from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from app.producao.consultas import Row, linhas
from app.producao.importadores.normalizacao import normalizar

from .municipios import Municipio, carregar_municipios, normalizar_cidade

COLUNAS = (
    "COD_UF",
    "COD_MUNICIPIO",
    "CEP",
    "DSC_LOCALIDADE",
    "NOM_TIPO_SEGLOGR",
    "NOM_TITULO_SEGLOGR",
    "NOM_SEGLOGR",
    "NUM_ENDERECO",
    "LATITUDE",
    "LONGITUDE",
    "NV_GEO_COORD",
)
# Homônimos no mesmo município (duas "Rua A") dariam um ponto no meio do nada: graus de amplitude.
AMPLITUDE_NUMERO = 0.005
AMPLITUDE_RUA = 0.02
# O mesmo nome de localidade em dois distritos daria o meio dos dois.
AMPLITUDE_LOCALIDADE = 0.05
# Localidade com poucos endereços: o centro seria quase o endereço de alguém. Vai para o município.
MINIMO_LOCALIDADE = 20
# O CNEFE 2022 do ES tem cerca de 2,2 milhões de linhas: abaixo de 2 milhões o arquivo veio cortado.
MINIMO_LINHAS = 2_000_000
# Trecho da rua: vizinhos com no máximo esta diferença de número e esta distância (cerca de 200 m).
TRECHO_NUMEROS = 200
TRECHO_GRAUS = 0.002
TIPOS = {
    "av": "avenida",
    "r": "rua",
    "rod": "rodovia",
    "al": "alameda",
    "tv": "travessa",
    "trav": "travessa",
    "pc": "praca",
    "pca": "praca",
    "est": "estrada",
    "estr": "estrada",
    "lg": "largo",
}
TITULOS = {
    "dr": "doutor",
    "dra": "doutora",
    "prof": "professor",
    "profa": "professora",
    "cel": "coronel",
    "cap": "capitao",
    "gov": "governador",
    "pres": "presidente",
    "sen": "senador",
    "dep": "deputado",
    "eng": "engenheiro",
    "des": "desembargador",
    "gal": "general",
    "gen": "general",
    "mal": "marechal",
    "ver": "vereador",
    "pe": "padre",
    "sta": "santa",
    "sto": "santo",
    "nsa": "nossa",
    "sra": "senhora",
}
LIGACOES = {"de", "da", "do", "das", "dos"}  # sem "e": existe "Rua E"
# Muda se mudar qualquer campo usado no cálculo; confere, ao gravar, que nada mudou na leitura.
HASH = """encode(sha256(convert_to(jsonb_build_array(c.tipo, c.cep, c.logradouro, c.numero,
 c.bairro, c.cidade, c.uf, c.bairro_receita, c.municipio_receita, c.uf_receita,
 c.logradouro_receita, c.numero_receita, c.cep_receita)::text,
 'UTF8')), 'hex')"""

Chave = tuple[Any, ...]
Origem = Literal["cadastro", "receita"]
Falta = Literal["cidade", "rua", "numero", "rua_nao_achada", "cpf"]


class ArquivoInvalido(Exception):
    """Mensagem fixa, sem conteúdo do arquivo."""


class Alvo(NamedTuple):
    id: UUID
    hash: str
    municipio: Municipio | None
    fora_es: bool
    cep_unico: bool
    # chaves por nível: 1 CEP+rua+número, 2 rua+número, 3 CEP+rua e rua, 4 localidade;
    # 6 rua+número+bairro não posiciona: só confirma o nível 2 em CEP único
    chaves: tuple[tuple[int, Chave], ...]
    origem: Origem | None  # do endereço de CNPJ
    falta: Falta


class Local(NamedTuple):
    """Rua, número e CEP sempre da mesma origem: cadastro se tiver rua, senão Receita."""

    origem: Origem | None
    logradouro: str | None
    numero: str | None
    cep: str | None
    do_municipio: bool  # a origem é da cidade usada no mapa
    bairros: tuple[str, ...]  # os que valem para a cidade, o da origem primeiro


class Posicao(NamedTuple):
    alvo: Alvo
    lat: float
    lng: float
    precisao: int
    trecho: bool = False  # estimada entre os dois números vizinhos; nunca é exata
    promovida: bool = False  # exata apesar do CEP único: o bairro confirmou


def rua(nome: str | None) -> str:
    """'Av. N. Sra. da Penha, 10' e 'AVENIDA NOSSA SENHORA DA PENHA' viram a mesma chave."""
    palavras = normalizar((nome or "").split(",")[0]).split()
    if palavras:
        palavras[0] = TIPOS.get(palavras[0], palavras[0])
    if palavras[1:3] in (["n", "sra"], ["n", "senhora"]):
        palavras[1] = "nossa"
    palavras = [TITULOS.get(p, p) for p in palavras if p not in LIGACOES]
    # só o tipo ("Rua") não identifica nenhuma
    return " ".join(palavras) if len(palavras) > 1 else ""


def numero(valor: str | None) -> int | None:
    # "1234567", "1.250" e "1 250" cortados virariam o número de outra casa
    achado = re.match(r"\s*0*(\d{1,6})(?![\d.,]*\d|\s\d{3}(?!\d))", valor or "")
    return (int(achado[1]) or None) if achado else None


def digitos(valor: str | None) -> str:
    return re.sub(r"\D", "", valor or "")


def endereco(c: Row) -> tuple[str, str]:
    cidade, uf = (c["municipio_receita"] or "").strip(), (c["uf_receita"] or "").strip()
    if not cidade or not uf:
        cidade, uf = (c["cidade"] or "").strip(), (c["uf"] or "").strip()
    return cidade, uf.upper()


def local(c: Row) -> Local:
    nome, uf = endereco(c)
    cidade = normalizar_cidade(nome)
    # o município vem da Receita; a rua e o bairro do cadastro só valem se forem dele
    cadastro = not c["cidade"] or (
        normalizar_cidade(c["cidade"]) == cidade and (c["uf"] or uf).strip().upper() == uf
    )
    bairros = [c["bairro"] if cadastro else None, c["bairro_receita"]]
    if rua(c["logradouro"]) or c["tipo"] != "pj" or not rua(c["logradouro_receita"]):
        origem: Origem | None = "cadastro" if rua(c["logradouro"]) else None
        campos = c["logradouro"], c["numero"], c["cep"]
        do_municipio = cadastro
    else:
        origem = "receita"
        campos = c["logradouro_receita"], c["numero_receita"], c["cep_receita"]
        do_municipio = normalizar_cidade(c["municipio_receita"]) == cidade
        bairros.reverse()
    return Local(origem, *campos, do_municipio, tuple(b for b in bairros if normalizar(b)))


def falta(c: Row, onde: Local, no_es: bool) -> Falta:
    """O que impede a posição exata; com rua e número, só o arquivo do IBGE responde."""
    if not no_es:
        return "cidade"
    if c["tipo"] != "pj":
        return "cpf"
    if not onde.origem:
        return "rua"
    if not onde.do_municipio:
        return "cidade"
    return "rua_nao_achada" if numero(onde.numero) else "numero"


def alvo(c: Row, municipios: dict[str, Municipio]) -> Alvo:
    cidade, uf = endereco(c)
    m = municipios.get(normalizar_cidade(cidade)) if uf == "ES" else None
    chaves: list[tuple[int, Chave]] = []
    onde = local(c)
    cep = digitos(onde.cep)
    # CEP terminado em 000 é o único da cidade ou do distrito: não prova a rua
    cep_unico = cep.endswith("000")
    # o bairro da mesma origem da rua e do número, sem completar com a outra
    bairro = normalizar(c["bairro"] if onde.origem == "cadastro" else c["bairro_receita"])
    if m:
        cod = m.codigo_ibge
        nome, n = rua(onde.logradouro), numero(onde.numero)
        if c["tipo"] == "pj" and onde.do_municipio and nome:
            com_cep = len(cep) == 8 and not cep_unico
            if n and com_cep:
                chaves.append((1, (1, cod, cep, nome, n)))
            if n:
                chaves.append((2, (2, cod, nome, n)))
                if cep_unico and bairro:
                    chaves.append((6, (6, cod, nome, n, bairro)))
            if com_cep:
                chaves.append((3, (3, cod, cep, nome)))
            chaves.append((3, (3, cod, nome)))
        chaves += [(4, (4, cod, normalizar(bairro))) for bairro in onde.bairros]
    return Alvo(
        c["id"],
        c["hash"],
        m,
        bool(uf and uf != "ES"),
        cep_unico,
        tuple(chaves),
        onde.origem if c["tipo"] == "pj" else None,
        falta(c, onde, m is not None),
    )


def texto_do_arquivo(arquivo: Iterable[bytes]) -> Iterator[str]:
    for n, linha in enumerate(arquivo):
        try:
            yield linha.decode("utf-8-sig" if n == 0 else "utf-8")
        except UnicodeDecodeError:
            yield linha.decode("latin-1")


class Pontos:
    """Pontos do CNEFE só para as chaves procuradas."""

    def __init__(self, procuradas: Iterable[Chave]) -> None:
        self.achados: dict[Chave, tuple[array[float], array[float]]] = {
            k: (array("d"), array("d")) for k in procuradas
        }
        # pontos por número (só NV 1 e 2) das ruas em que se procura um número no CEP
        self.vizinhos: dict[Chave, dict[int, tuple[list[float], list[float]]]] = {
            k[1:4]: {} for k in self.achados if k[0] == 1
        }
        # (rua, número) já contados por localidade; só o hash, para caber na memória
        self.enderecos: dict[Chave, set[int]] = {k: set() for k in self.achados if k[0] == 4}
        # por localidade: menor e maior lat e lng de todas as linhas, não só as contadas
        self.extremos: dict[Chave, tuple[float, float, float, float]] = {}
        # (CEP, rua) procurados que aparecem em qualquer NV_GEO_COORD, com ou sem ponto
        self.vistas: set[Chave] = set()
        self.municipios: set[int] = set()  # cobertos por alguma linha válida
        self.lidas = self.ignoradas = 0

    def ler(self, arquivo: Iterable[bytes]) -> None:
        leitor = csv.reader(texto_do_arquivo(arquivo), delimiter=";", quoting=csv.QUOTE_NONE)
        cabecalho = [c.strip().strip('"').upper() for c in next(leitor, [])]
        if not set(COLUNAS) <= set(cabecalho):
            raise ArquivoInvalido("O arquivo não tem as colunas esperadas do CNEFE.")
        indices = [cabecalho.index(c) for c in COLUNAS]
        # poucas ruas se repetem em milhões de linhas: normaliza cada nome uma vez
        ruas: dict[Chave, str] = {}
        locais: dict[str, str] = {}
        for campos in leitor:
            self.lidas += 1
            if len(campos) != len(cabecalho):
                self.ignoradas += 1
                continue
            uf, mun, cep, local, tipo, titulo, nome, num, lat, lng, nivel = (
                campos[i].strip().strip('"') for i in indices
            )
            try:
                cod = int(mun if len(mun) == 7 else uf + mun.zfill(5))
                y, x = float(lat.replace(",", ".")), float(lng.replace(",", "."))
                nv = int(nivel)
            except ValueError:
                self.ignoradas += 1
                continue
            if uf != "32" or not (-21.5 < y < -17.5 and -42.5 < x < -28):
                self.ignoradas += 1
                continue
            self.municipios.add(cod)
            if local not in locais:
                locais[local] = normalizar(local)
            partes = (tipo, titulo, nome)
            if partes not in ruas:
                ruas[partes] = rua(" ".join(partes))
            r, n = ruas[partes], numero(num)
            chaves: list[Chave] = []
            # um ponto por endereço: os domicílios de um prédio não puxam o centro para ele
            localidade = (4, cod, locais[local])
            vistos = self.enderecos.get(localidade)
            if vistos is not None:
                y0, y1, x0, x1 = self.extremos.get(localidade, (y, y, x, x))
                self.extremos[localidade] = min(y0, y), max(y1, y), min(x0, x), max(x1, x)
                if (endereco_hash := hash((r, n))) not in vistos:
                    vistos.add(endereco_hash)
                    chaves.append(localidade)
            cep = cep.zfill(8)
            na_rua_do_cep = (3, cod, cep, r)
            if na_rua_do_cep in self.achados:
                self.vistas.add(na_rua_do_cep)
            if nv <= 4:  # 5 e 6: o ponto é da localidade ou do setor, não da rua
                chaves += [na_rua_do_cep, (3, cod, r)]
                if nv <= 2 and n:  # 3 e 4: estimado, não é o endereço
                    chaves += [(1, cod, cep, r, n), (2, cod, r, n), (6, cod, r, n, locais[local])]
                    if (numeros := self.vizinhos.get((cod, cep, r))) is not None:
                        ys, xs = numeros.setdefault(n, ([], []))
                        ys.append(y)
                        xs.append(x)
            for k in chaves:
                if (pontos := self.achados.get(k)) is not None:
                    pontos[0].append(y)
                    pontos[1].append(x)
        if self.lidas == self.ignoradas:
            raise ArquivoInvalido("O arquivo não tem endereços do Espírito Santo.")

    def centro(self, chave: Chave) -> tuple[float, float] | None:
        ys, xs = self.achados[chave]
        if not ys:
            return None
        nivel = chave[0]
        if nivel == 4 and len(ys) < MINIMO_LOCALIDADE:
            return None
        limite = {3: AMPLITUDE_RUA, 4: AMPLITUDE_LOCALIDADE}.get(nivel, AMPLITUDE_NUMERO)
        y0, y1, x0, x1 = self.extremos.get(chave) or (min(ys), max(ys), min(xs), max(xs))
        if max(y1 - y0, x1 - x0) > limite:
            return None
        casas = 3 if nivel == 4 else 6
        return round(median(ys), casas), round(median(xs), casas)

    def trecho(self, chave: Chave) -> tuple[float, float] | None:
        """Número que o arquivo não tem, entre um menor e um maior do mesmo CEP e rua."""
        numeros, n = self.vizinhos[chave[1:4]], chave[4]
        antes = max((m for m in numeros if m < n), default=None)
        depois = min((m for m in numeros if m > n), default=None)
        if n in numeros or antes is None or depois is None or depois - antes > TRECHO_NUMEROS:
            return None
        (ya, xa), (yd, xd) = numeros[antes], numeros[depois]
        if max(max(v) - min(v) for v in (ya + yd, xa + xd)) > TRECHO_GRAUS:
            return None
        parte = (n - antes) / (depois - antes)
        lat, lng = (
            round(median(a) + parte * (median(d) - median(a)), 6) for a, d in ((ya, yd), (xa, xd))
        )
        return lat, lng

    def perto(self, centro: tuple[float, float], chave: Chave) -> bool:
        """Há ponto da chave ao lado do centro?

        Sem ponto: se a rua aparece no CEP, não dá para confirmar; se não aparece, não há
        o que comparar.
        """
        ys, xs = self.achados[chave]
        if not ys:
            return chave not in self.vistas
        return any(
            max(abs(y - centro[0]), abs(x - centro[1])) <= AMPLITUDE_NUMERO
            for y, x in zip(ys, xs, strict=True)
        )


def posicionar(a: Alvo, pontos: Pontos) -> Posicao | None:
    if a.municipio is None:
        return None
    na_rua_do_cep = next((k for nivel, k in a.chaves if nivel == 3 and len(k) == 4), None)
    com_numero = next((k for nivel, k in a.chaves if nivel == 1), None)
    confirmado = any(pontos.achados[k][0] for nivel, k in a.chaves if nivel == 6)
    for nivel, chave in a.chaves:
        if nivel == 6:
            continue
        # antes do centro da rua no CEP: o trecho entre os vizinhos é mais perto
        if chave == na_rua_do_cep and com_numero and (ponto := pontos.trecho(com_numero)):
            return Posicao(a, *ponto, 3, True)
        if centro := pontos.centro(chave):
            # rua homônima de outro bairro: o CEP diz qual é a certa
            if nivel == 2 and na_rua_do_cep and not pontos.perto(centro, na_rua_do_cep):
                continue
            if nivel == 2 and confirmado:
                return Posicao(a, *centro, 2, promovida=True)
            return Posicao(a, *centro, max(nivel, 3) if a.cep_unico else nivel)
    return Posicao(a, a.municipio.lat, a.municipio.lng, 5)


def motivo(p: Posicao) -> str:
    """Por que a posição não é exata, para a contagem do ensaio."""
    if p.alvo.falta == "rua_nao_achada" and p.precisao == 3:
        return "cep_unico" if p.alvo.cep_unico else "numero_nao_achado"
    nomes = {"cidade": "cidade_diverge", "rua": "sem_rua", "numero": "sem_numero"}
    return nomes.get(p.alvo.falta, p.alvo.falta)


def carregar(db: Session, tenant: UUID) -> list[Alvo]:
    municipios = carregar_municipios(db)
    rows = linhas(
        db,
        f"""SELECT c.id, c.tipo::text AS tipo, c.cep, c.logradouro, c.numero, c.bairro, c.cidade,
 c.uf, c.bairro_receita, c.municipio_receita, c.uf_receita, c.logradouro_receita,
 c.numero_receita, c.cep_receita, {HASH} AS hash
 FROM corretores c WHERE c.tenant_id = :t AND c.anonimizado_em IS NULL ORDER BY c.id""",
        t=tenant,
    )
    return [alvo(c, municipios) for c in rows]


def gravar(db: Session, tenant: UUID, posicoes: list[Posicao]) -> int:
    """Grava e devolve quantas corretoras mudaram durante a leitura do arquivo e ficaram fora."""
    db.execute(
        text(
            "DELETE FROM corretor_localizacao"
            " WHERE tenant_id = :t AND corretor_id <> ALL(CAST(:ids AS uuid[]))"
        ),
        {"t": tenant, "ids": [p.alvo.id for p in posicoes]},
    )
    mudaram = 0
    for p in posicoes:
        gravada = db.execute(
            text(f"""
 INSERT INTO corretor_localizacao
 (corretor_id, tenant_id, latitude, longitude, precisao, trecho, endereco_hash)
 SELECT c.id, c.tenant_id, :lat, :lng, :precisao, :trecho, :hash FROM corretores c
 WHERE c.tenant_id = :t AND c.id = :id AND c.anonimizado_em IS NULL AND {HASH} = :hash
 FOR SHARE
 ON CONFLICT (corretor_id) DO UPDATE SET latitude = excluded.latitude,
 longitude = excluded.longitude, precisao = excluded.precisao, trecho = excluded.trecho,
 endereco_hash = excluded.endereco_hash, calculado_em = now()
 RETURNING 1"""),
            {
                "t": tenant,
                "id": p.alvo.id,
                "lat": p.lat,
                "lng": p.lng,
                "precisao": p.precisao,
                "trecho": p.trecho,
                "hash": p.alvo.hash,
            },
        ).first()
        mudaram += gravada is None
    return mudaram


def pendentes(dono: Engine, tenant: UUID) -> int:
    """Corretoras do ES sem posição ou com o endereço mudado depois do cálculo."""
    with Session(dono) as db:
        gravadas = {
            r["corretor_id"]: r["endereco_hash"]
            for r in linhas(
                db,
                "SELECT corretor_id, endereco_hash FROM corretor_localizacao WHERE tenant_id = :t",
                t=tenant,
            )
        }
        return sum(
            a.municipio is not None and gravadas.get(a.id) != a.hash for a in carregar(db, tenant)
        )


def localizar(dono: Engine, tenant: UUID, arquivo: Path, salvar: bool) -> dict[str, Any]:
    with Session(dono) as db:
        alvos = carregar(db, tenant)
        estado = {m.codigo_ibge for m in carregar_municipios(db).values()}  # os 78 do ES
    pontos = Pontos(k for a in alvos for _, k in a.chaves)
    # sem transação aberta durante a leitura, que leva minutos
    with arquivo.open("rb") as entrada:
        pontos.ler(entrada)
    if pontos.lidas - pontos.ignoradas < MINIMO_LINHAS or not estado <= pontos.municipios:
        raise ArquivoInvalido("Arquivo do IBGE incompleto; nada foi gravado.")
    posicoes = [p for a in alvos if (p := posicionar(a, pontos))]
    with Session(dono) as db:
        antes = {
            r["corretor_id"]: (r["precisao"], r["lat"], r["lng"], r["trecho"])
            for r in linhas(
                db,
                "SELECT corretor_id, precisao, trecho, latitude::float AS lat,"
                " longitude::float AS lng"
                " FROM corretor_localizacao WHERE tenant_id = :t",
                t=tenant,
            )
        }
    depois = {p.alvo.id: (p.precisao, round(p.lat, 6), round(p.lng, 6), p.trecho) for p in posicoes}
    mudariam = sum(antes.get(i) != depois.get(i) for i in antes.keys() | depois.keys())
    mudaram = 0
    if salvar:
        with Session(dono) as db, db.begin():
            mudaram = gravar(db, tenant, posicoes)
    niveis = Counter(p.precisao for p in posicoes)
    grupos = {3: "mesma_rua", 4: "localidade", 5: "municipio"}
    motivos = {
        nome: dict(Counter(sorted(motivo(p) for p in posicoes if p.precisao == nivel)))
        for nivel, nome in grupos.items()
    }
    origens = {
        origem: {
            "exatas": sum(p.precisao <= 2 for p in posicoes if p.alvo.origem == origem),
            "aproximadas": sum(p.precisao > 2 for p in posicoes if p.alvo.origem == origem),
        }
        for origem in ("cadastro", "receita")
    }
    return {
        "gravado": salvar,
        "linhas_lidas": pontos.lidas,
        "linhas_ignoradas": pontos.ignoradas,
        "corretoras": len(alvos),
        "exatas": niveis[1] + niveis[2],
        "aproximadas": {nome: niveis[nivel] for nivel, nome in grupos.items()},
        "motivos": motivos,
        "no_trecho_da_rua": sum(p.trecho for p in posicoes),
        "promovidas_no_cep_unico": sum(p.promovida for p in posicoes),
        "posicoes_que_mudariam": mudariam,
        "origem_do_endereco": origens,
        "fora_es": sum(a.fora_es for a in alvos),
        "sem_localizacao": sum(a.municipio is None and not a.fora_es for a in alvos),
        "mudaram_durante_a_leitura": mudaram,
    }
