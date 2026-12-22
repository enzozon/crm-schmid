"""Gera os GeoJSON públicos. Executar com python3 scripts/malha-es.py em frontend.
IBGE, API de Malhas v3, consulta em 22/12/2026. Divisões do anexo da spec 041.
"""
import csv
import json
import subprocess
import tempfile
import unicodedata
from pathlib import Path
from urllib.request import urlopen

BASE = "https://servicodados.ibge.gov.br/api/v3/malhas/estados/"
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "src/assets/mapa"


def baixar(uf, subdivisao=""):
    url = f"{BASE}{uf}?{subdivisao}formato=application/vnd.geo%2Bjson"
    with urlopen(url, timeout=90) as resposta:
        return json.load(resposta)["features"]


def gerar(pasta, nome, feicoes, percentual, *operacoes):
    fonte = Path(pasta) / "fonte.geojson"
    fonte.write_text(json.dumps(dict(type="FeatureCollection", features=feicoes)))
    subprocess.run([
        "pnpm", "dlx", "mapshaper@0.8.25", str(fonte),
        "-simplify", percentual, "keep-shapes", "-clean", *operacoes,
        "-o", "force", str(OUT / f"{nome}.geojson"),
    ], check=True)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    with (ROOT.parent / "docs/specs/041-municipios-es.csv").open() as csvfile:
        cidades = {r["codigo_ibge"]: r for r in csv.DictReader(csvfile)}
    es = baixar(32, "intrarregiao=municipio&")
    assert len(es) == len(cidades) == 78
    for f in es:
        g = f["geometry"]
        # Desconsiderar Trindade e Martim Vaz como no cálculo dos centroides.
        if g["type"] == "MultiPolygon":
            g["coordinates"] = [p for p in g["coordinates"] if min(x for x, _ in p[0]) < -39]
        f["properties"] = cidades.pop(f["properties"]["codarea"])

    with tempfile.TemporaryDirectory() as pasta:
        for coluna, divisao in [("microrregiao", "micro"), ("intermediaria", "intermediaria")]:
            for f in es:
                p = f["properties"]
                p["nome"] = p[coluna]
                ascii_nome = unicodedata.normalize("NFD", p["nome"]).encode("ascii", "ignore")
                p["codigo"] = ascii_nome.decode().lower().replace(" ", "-")
                p["municipios"] = 1
            gerar(pasta, divisao, es, "35%", "-dissolve", "codigo", "copy-fields=nome",
                  "sum-fields=municipios")
        vizinhos = []
        for uf, nome in [(31, "MG"), (29, "BA"), (33, "RJ")]:
            estado, = baixar(uf)
            estado["properties"] = {"nome": nome}
            vizinhos.append(estado)
        gerar(pasta, "vizinhos", vizinhos, "8%")


if __name__ == "__main__":
    main()
