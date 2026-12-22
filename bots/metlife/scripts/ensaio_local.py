"""Executar via uv run python scripts/ensaio_local.py. Apenas dados fictícios."""

import subprocess
import sys
from pathlib import Path


def main() -> int:
    raiz = Path(__file__).resolve().parent.parent
    return subprocess.run(
        [sys.executable, "-m", "pytest", "tests/test_ensaio_local.py", "-q"],
        cwd=raiz,
        check=False,
    ).returncode


if __name__ == "__main__":
    raise SystemExit(main())
