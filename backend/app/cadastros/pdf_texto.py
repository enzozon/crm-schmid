"""Processo filho que extrai o texto de um PDF não confiável (spec 044, regra 7).

Roda isolado, com memória e CPU limitadas: um PDF malicioso derruba este processo, não a API.
PDF na entrada padrão, JSON com o texto de cada página na saída. Nada vai para log ou disco.
Não importa nada do app: sobe rápido e não carrega segredo.
"""

import io
import json
import logging
import resource
import sys

MAX_PAGINAS = 40
MAX_TEXTO = 300_000
RECUSADO = 3  # cifrado ou acima do limite


def main() -> int:
    resource.setrlimit(resource.RLIMIT_AS, (512 * 1024 * 1024,) * 2)
    resource.setrlimit(resource.RLIMIT_CPU, (10, 10))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    logging.disable(logging.CRITICAL)  # o pypdf cita trechos do arquivo
    from pypdf import PdfReader

    leitor = PdfReader(io.BytesIO(sys.stdin.buffer.read()))
    if leitor.is_encrypted or len(leitor.pages) > MAX_PAGINAS:
        return RECUSADO
    paginas: list[str] = []
    for pagina in leitor.pages:
        paginas.append(pagina.extract_text() or "")
        if sum(map(len, paginas)) > MAX_TEXTO:
            return RECUSADO
    json.dump(paginas, sys.stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main())
