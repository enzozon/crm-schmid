"""Atualiza os centroides pela malha municipal do IBGE."""

import csv
import json
from pathlib import Path
from typing import Any
from urllib.request import urlopen

URL = "https://servicodados.ibge.gov.br/api/v3/malhas/estados/32?intrarregiao=municipio&formato=application/vnd.geo%2Bjson"
CSV = Path(__file__).resolve().parents[2] / "docs/specs/041-municipios-es.csv"


def centroide(geom: dict[str, Any]) -> tuple[str, str]:
    polygons = geom["coordinates"]
    if geom["type"] == "Polygon":
        polygons = [polygons]
    area = x = y = 0.0
    for polygon in polygons:
        # Vitória inclui Trindade e Martim Vaz, fora da extensão do mapa do ES.
        if all(lng > -39.6 for lng, _ in polygon[0]):
            continue
        for i, ring in enumerate(polygon):
            a = u = v = 0.0
            for (p, q), (r, s) in zip(ring[:-1], ring[1:], strict=True):
                cross = p * s - r * q
                a += cross
                u += (p + r) * cross
                v += (q + s) * cross
            # Anéis internos subtraem área, independentemente da orientação.
            sign = (1 if i == 0 else -1) * (1 if a > 0 else -1)
            area += sign * a
            x += sign * u
            y += sign * v
    return f"{y / (3 * area):.6f}", f"{x / (3 * area):.6f}"


def main() -> None:
    with urlopen(URL, timeout=60) as response:
        points = {
            f["properties"]["codarea"]: centroide(f["geometry"])
            for f in json.load(response)["features"]
        }
    with CSV.open() as source:
        header, *rows = csv.reader(source)
    output = [r[:4] + list(points[r[0]]) for r in rows]
    with CSV.open("w", newline="") as dest:
        csv.writer(dest).writerows([header[:4] + ["lat", "lng"], *output])


if __name__ == "__main__":
    main()
