from . import bi_xlsx, mapa_pdf, premio_aceito_xls
from .modelos import ErroImportacao, Importador, LoteNormalizado

IMPORTADORES: tuple[Importador, ...] = (mapa_pdf, bi_xlsx, premio_aceito_xls)


def ler_arquivo(nome: str, dados: bytes) -> LoteNormalizado:
    for importador in IMPORTADORES:
        if importador.detectar(nome, dados):
            return importador.ler(dados, nome=nome)
    raise ErroImportacao("Fonte de produção não reconhecida.")


__all__ = ["ErroImportacao", "Importador", "LoteNormalizado", "ler_arquivo"]
