"""Retrato saneado da página para o diagnóstico por IA (spec 022, regra 4).

Entra só a estrutura: tag, id, name, classes, role, type, rótulos (aria-label, placeholder,
title) e o texto de títulos, botões e labels. Fica de fora:
- valor de input, textarea e select (o atributo value nunca entra e o texto deles também não);
- todo texto ou rótulo com dígito, "@" ou que contenha uma string do snapshot do par ou uma
  palavra (3+ letras) de nome ou e-mail do snapshot, sem diferenciar maiúsculas nem acentos;
- id, name e classe com 3+ dígitos seguidos, "@", string do snapshot ou palavra de nome/e-mail;
- script, style, svg, head e todo o resto do texto da página. Sem screenshot.
Com com_texto=False (Bradesco, sem snapshot para filtrar nomes) nenhum texto nem rótulo entra, e
id/name/classe com cara de nome de pessoa também não (atributo_generico_ok).
"""

import re
import unicodedata
from collections.abc import Iterable
from html.parser import HTMLParser
from typing import Any

LIMITE = 12_000
VALORES = {"textarea", "select"}
IGNORADAS = {"script", "style", "svg", "noscript", "head", "template", *VALORES}
COM_TEXTO = {"h1", "h2", "h3", "h4", "h5", "h6", "button", "label", "legend"}
ESTRUTURA = {
    "form", "input", "button", "a", "label", "legend", "fieldset", "select", "textarea",
    "h1", "h2", "h3", "h4", "h5", "h6", "nav", "main", "section", "dialog", "iframe", "table",
}  # fmt: skip
VAZIAS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source",
          "track", "wbr"}  # fmt: skip
ROTULOS = ("aria-label", "placeholder", "title")
MIN_PROIBIDO = 3
CHAVES_NOME = re.compile(r"nome|mail|titular")  # campos do snapshot cujas palavras também filtram
LIGACOES = {"das", "dos"}  # "Maria dos Santos" não pode apagar "Dados da empresa"


def proibidos(snapshot: Any) -> set[str]:
    """Toda string do snapshot (recursivo), normalizada, e cada palavra de nome/e-mail com 3+
    letras; as curtas demais não filtram nada."""
    achados: set[str] = set()

    def visitar(valor: Any, chave: str = "") -> None:
        if isinstance(valor, dict):
            for k, v in valor.items():
                visitar(v, str(k))
        elif isinstance(valor, list | tuple):
            for v in valor:
                visitar(v, chave)
        elif valor is not None and not isinstance(valor, bool):
            texto = _normal(str(valor))
            if len(texto) >= MIN_PROIBIDO:
                achados.add(texto)
            if CHAVES_NOME.search(chave.casefold()):
                local = texto.split("@")[
                    0
                ]  # do e-mail, só a parte antes do @ (o domínio é genérico)
                achados.update(set(re.findall(r"[a-z]{3,}", local)) - LIGACOES)

    visitar(snapshot)
    return achados


def _normal(texto: str) -> str:
    """Sem espaços repetidos, sem maiúsculas e sem acentos."""
    return " ".join(_sem_acento(texto).split()).casefold()


def _sem_acento(texto: str) -> str:
    return unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()


def _tem_proibido(normal: str, proibido: Iterable[str]) -> bool:
    return any(p in normal for p in proibido)


def texto_ok(texto: str, proibido: Iterable[str]) -> bool:
    normal = _normal(texto)
    return bool(normal) and not re.search(r"[\d@]", normal) and not _tem_proibido(normal, proibido)


def nome_ok(valor: str, proibido: Iterable[str]) -> bool:
    normal = _normal(valor)
    return (
        bool(normal)
        and "@" not in normal
        and not re.search(r"\d{3}", normal)
        and not _tem_proibido(normal, proibido)
    )


def atributo_generico_ok(valor: str) -> bool:
    """Sem snapshot: 3+ palavras de 4+ letras (nome_maria_silva, nomeMariaSilva) ou 21+ letras
    seguidas têm cara de nome de pessoa; btn-primary, input-search, form-control passam."""
    # shortcut: nome de 1–2 palavras (maria_silva) ainda passa; trocar por allowlist se vazar
    valor = _sem_acento(valor)
    palavras = re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])", valor)
    return sum(len(p) >= 4 for p in palavras) < 3 and not re.search(r"[A-Za-z]{21}", valor)


class _Retrato(HTMLParser):
    def __init__(self, proibido: set[str], com_texto: bool = True) -> None:
        super().__init__(convert_charrefs=True)
        self.proibido = proibido
        self.com_texto = com_texto
        self.linhas: list[list[str]] = []
        self.profundidade = 0
        self.ignorando = 0  # dentro de script/style/select...
        self.capturas: list[tuple[str, list[str], list[str]]] = []  # (tag, linha, pedaços)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        vazia = tag in VAZIAS
        if self.ignorando:
            self.ignorando += 0 if vazia else 1
            return
        if tag in IGNORADAS - VALORES:
            self.ignorando = 0 if vazia else 1
            return
        a = {k: v or "" for k, v in attrs}
        partes = [tag]
        for chave in ("id", "name"):
            if a.get(chave) and self.nome_ok(a[chave]):
                partes.append(f'{chave}="{a[chave]}"')
        classes = [c for c in a.get("class", "").split() if self.nome_ok(c)]
        if classes:
            partes.append(f'class="{" ".join(classes[:6])}"')
        for chave in ("role", "type", *(ROTULOS if self.com_texto else ())):
            if a.get(chave) and texto_ok(a[chave], self.proibido):
                partes.append(f'{chave}="{" ".join(a[chave].split())[:80]}"')
        if tag in ESTRUTURA or len(partes) > 1:
            linha = ["  " * min(self.profundidade, 20) + "<" + " ".join(partes) + ">"]
            self.linhas.append(linha)
            if tag in COM_TEXTO and self.com_texto:
                self.capturas.append((tag, linha, []))
        if tag in VALORES:
            self.ignorando = 1  # o conteúdo deles é valor: nunca entra
        if not vazia:
            self.profundidade += 1

    def nome_ok(self, valor: str) -> bool:
        return nome_ok(valor, self.proibido) and (self.com_texto or atributo_generico_ok(valor))

    def handle_endtag(self, tag: str) -> None:
        if tag in VAZIAS:
            return
        if self.ignorando:
            self.ignorando -= 1
            if self.ignorando or tag not in VALORES:
                return
        self.profundidade = max(0, self.profundidade - 1)
        if self.capturas and self.capturas[-1][0] == tag:
            _, linha, pedacos = self.capturas.pop()
            texto = " ".join(" ".join(pedacos).split())
            if texto_ok(texto, self.proibido):
                linha.append(f' "{texto[:120]}"')

    def handle_data(self, data: str) -> None:
        if not self.ignorando and self.capturas:
            self.capturas[-1][2].append(data)


def retrato(html: str, snapshot: Any = None, limite: int = LIMITE, com_texto: bool = True) -> str:
    """Árvore resumida da página, uma linha por elemento, cortada em `limite` caracteres."""
    leitor = _Retrato(proibidos(snapshot), com_texto)
    leitor.feed(html)
    leitor.close()
    saida = "\n".join("".join(linha) for linha in leitor.linhas)
    return saida[:limite]
