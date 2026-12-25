"""Retrato saneado da página para o diagnóstico por IA (spec 022, regra 4).

Entra só a estrutura: tag, id, name, classes, role, type, rótulos (aria-label, placeholder,
title) e o texto de títulos, botões e labels. De tudo isso só passa palavra do VOCABULARIO
(app.robos.vocabulario), como foi escrita na página. Ids exatos dos seletores fixos também ficam.
O resto vira "…". Fica de fora:
- valor de input, textarea e select (o atributo value nunca entra e o texto deles também não);
- o texto, rótulo ou nome inteiro que contenha uma string do snapshot do par ou uma palavra (3+
  letras) de nome ou e-mail do snapshot, sem diferenciar maiúsculas nem acentos;
- script, style, svg, head e todo o resto do texto da página. Sem screenshot.
Com com_texto=False (Bradesco, sem snapshot para filtrar nomes) nenhum texto nem rótulo entra.

`retrato_numerado` (spec 048) põe [n] nos elementos de ação e de preenchimento e devolve o nome e
o tipo de cada um, para o número que a IA responder virar texto daqui, nunca texto dela.
"""

import re
from dataclasses import dataclass, field
from functools import cache
from html.parser import HTMLParser
from typing import Any

from app.robos.diagnostico import ElementoProvavel, TipoElemento
from app.robos.vocabulario import (
    OMITIDO,
    SEM_NOME,
    VOCABULARIO_ID,
    juntar,
    nome_ok,
    normalizar,
    so_vocabulario,
)

LIMITE = 12_000
VALORES = {"textarea", "select"}
IGNORADAS = {"script", "style", "svg", "noscript", "head", "template", *VALORES}
COM_TEXTO = {"h1", "h2", "h3", "h4", "h5", "h6", "button", "label", "legend"}
ESTRUTURA = {
    "form", "input", "button", "a", "label", "legend", "fieldset", "select", "textarea",
    "h1", "h2", "h3", "h4", "h5", "h6", "nav", "main", "section", "dialog", "iframe", "table",
}  # fmt: skip
# Tag fora daqui (componente próprio do site) também passa pelo filtro
TAGS = ESTRUTURA | {
    "html", "body", "header", "footer", "article", "aside", "div", "span", "p", "ul", "ol", "li",
    "dl", "dt", "dd", "thead", "tbody", "tfoot", "tr", "th", "td", "img", "b", "i", "strong", "em",
    "small", "hr", "br", "option", "output", "progress", "details", "summary",
}  # fmt: skip
VAZIAS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source",
          "track", "wbr"}  # fmt: skip
ROTULOS = ("aria-label", "placeholder", "title")
MIN_PROIBIDO = 3
CHAVES_NOME = re.compile(r"nome|mail|titular")  # campos do snapshot cujas palavras também filtram
LIGACOES = {"das", "dos"}  # "Maria dos Santos" não pode apagar "Dados da empresa"
TIPO_DO_INPUT: dict[str, TipoElemento] = {
    "submit": "botao", "button": "botao", "image": "botao", "reset": "botao",
    "checkbox": "marcacao", "radio": "marcacao", "file": "arquivo",
}  # fmt: skip
TIPO_DO_PAPEL: dict[str, TipoElemento] = {
    "button": "botao", "link": "link", "combobox": "lista", "listbox": "lista",
    "textbox": "campo", "checkbox": "marcacao", "radio": "marcacao", "switch": "marcacao",
}  # fmt: skip
TIPO_DA_TAG: dict[str, TipoElemento] = {
    "button": "botao", "a": "link", "input": "campo", "textarea": "campo", "select": "lista",
}  # fmt: skip
ENVIO = re.compile(r"envi|finaliz|confirm|conclu|transmit|submit|salvar|gravar")
# Na Youse, "PRÓXIMO" cria a corretora; sem type=submit, só troca de etapa (Excelsior).
ENVIO_SUBMIT = re.compile(r"proximo")


@cache
def seletores_fixos() -> frozenset[str]:
    # Os executores importam o saneador. Consulte suas tabelas só ao sanear a primeira falha.
    from app.cadastros.listas import CAMPO_SENHA
    from app.robos import bradesco_cadastro as br
    from app.robos import canario, excelsior, suhai, youse

    return frozenset(
        {
            *(campo.seletor for campo in suhai.CAMPOS),
            *(f"#publicForm-Attachment-{campo}" for campo, _ in suhai.ANEXOS),
            *(f"#iti-{i}__item-br" for i in suhai.TELEFONES.values()),
            suhai.ENVIAR,
            suhai.DESAFIO,
            ".iti",
            ".iti__selected-country",
            "[role=listbox]:visible",
            "[data-testid=date-input-wrapper]",
            "[data-testid=month-input]",
            "[data-testid=attachments-input-file]",
            *canario.ETAPA1,
            *canario.ETAPAS_2_3,
            *(s for _, _, s in excelsior.TEXTOS),
            *(s for s in excelsior.CONHECEU.values() if s),
            "#step2",
            "#step2:visible",
            "#razaoSocial:visible",
            "#btnProximo:enabled",
            "#btnProximo:enabled:visible",
            "#seguradorasDropdown",
            "#pis_inss",
            "#dependenteNao",
            ".autocomplete-item",
            ".spinner-border",
            "xpath=..",
            *(s for _, _, s, _ in br.CAMPOS_EMPRESA if s),
            *(s for _, s, _ in br.CAMPOS_SOCIO),
            br.CNPJ,
            br.JURIDICA,
            br.AVANCAR,
            br.CLIQUE_AQUI,
            br.SEGMENTO,
            br.ITEM_SUCURSAL,
            br.CONTINUAR_SUCURSAL,
            br.RECARREGAR_SUSEP,
            br.BOTAO_FORM,
            br.ABRIR_PAINEL,
            br.PAINEL,
            br.LISTA_SOCIOS,
            br.LISTA_SOCIOS + br.LINHAS_SOCIOS,
            br.MODAL_ERRO,
            br.ANEXANDO,
            "#declaracao1",
            "select#cidade",
            f"{br.PAINEL} mat-radio-group#tipoPessoa",
            *(
                f"input#{a.entrada}[type=file], #{a.entrada} input"
                for a in br.ANEXOS_EMPRESA + br.ANEXOS_SOCIO
            ),
            *(", ".join(f'[name="{n}"]' for n in campo.nomes) for campo in youse.CAMPOS),
            *(
                f'input[name="{campo.nomes[0]}"]:checked'
                for campo in youse.CAMPOS
                if campo.tipo == "radio"
            ),
            *(f'[name="{n}"]' for n in youse.TERMOS),
            *(f'input[type="checkbox"][name="{n}"]' for n in youse.TERMOS),
            'input[type="checkbox"], [role="checkbox"]',
            'input[type="file"]',
            CAMPO_SENHA,
        }
    )


@cache
def _ids_fixos() -> frozenset[str]:
    from app.robos import suhai

    ids = {id_ for s in seletores_fixos() for id_ in re.findall(r"#([\w-]+)", s)}
    # No DOM cada alternativa de rádio tem o id do campo seguido do índice (Sim/Não).
    ids.update(
        f"{campo.seletor[1:]}-{i}"
        for campo in suhai.CAMPOS
        if campo.tipo == "Radio"
        for i in range(len(suhai.SIM_NAO))
    )
    return frozenset(ids)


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
            texto = normalizar(str(valor))
            if len(texto) >= MIN_PROIBIDO:
                achados.add(texto)
            if CHAVES_NOME.search(chave.casefold()):
                local = texto.split("@")[
                    0
                ]  # do e-mail, só a parte antes do @ (o domínio é genérico)
                achados.update(set(re.findall(r"[a-z]{3,}", local)) - LIGACOES)

    visitar(snapshot)
    return achados


def seletor_do_erro(erro: BaseException, snapshot: Any = None) -> str | None:
    """Seletor citado na mensagem do Playwright (só o seletor; a mensagem não sai daqui), com o
    filtro de dados do snapshot para seletores que não são constantes dos robôs."""
    texto = f"{erro}\n{erro.__cause__ or erro.__context__ or ''}"  # a Parada nasce do Playwright
    achado = re.search(r"""locator\((["'])(.{1,200}?)\1\)|selector "(.{1,200}?)\"""", texto)
    if not achado:
        return None
    seletor = achado.group(2) or achado.group(3)
    if seletor in seletores_fixos():
        return seletor
    return seletor if nome_ok(seletor, proibidos(snapshot)) else None


def _tipo(tag: str, a: dict[str, str]) -> TipoElemento | None:
    """Tipo do elemento que uma pessoa clica ou preenche; None para o resto."""
    if tag == "input":
        tipo = a.get("type", "").strip().lower()
        if tipo == "hidden":
            return None
        if tipo in TIPO_DO_INPUT:
            return TIPO_DO_INPUT[tipo]
    return TIPO_DO_PAPEL.get(a.get("role", "").strip().lower()) or TIPO_DA_TAG.get(tag)


@dataclass
class _Rotulo:
    solto: bool = False  # sem "for"
    alvos: int = 0  # quantos havia quando abriu
    texto: str = ""
    cru: str = ""  # como o `cru` do alvo: só responde se parece envio


@dataclass
class _Alvo:
    """Elemento numerado. `cru` fica aqui dentro: só responde se parece envio."""

    tag: str
    tipo: TipoElemento
    linha: int
    atributos: dict[str, str]  # já saneados
    cru: list[str]
    id: str
    rotulos: list[str]  # ids do aria-labelledby
    envolve: _Rotulo | None  # <label> em volta
    vizinho: _Rotulo | None  # <label> logo antes, no mesmo pai, sem "for"
    submete: bool = False  # type="submit" declarado
    dentro: int = 0  # tags iguais abertas dentro dele
    texto: list[str] = field(default_factory=list)


class _Retrato(HTMLParser):
    def __init__(self, proibido: set[str], com_texto: bool = True, numerado: bool = False) -> None:
        super().__init__(convert_charrefs=True)
        self.proibido = proibido
        self.com_texto = com_texto
        self.linhas: list[list[str]] = []
        self.profundidade = 0
        self.ignorando = 0  # dentro de script/style/select...
        self.capturas: list[tuple[str, list[str], list[str]]] = []  # (tag, linha, pedaços)
        self.numerado = numerado
        self.alvos: list[_Alvo] = []
        self.abertos: list[_Alvo] = []  # alvos cujo texto ainda está chegando
        self.labels: list[_Rotulo] = []  # <label> abertos
        self.vizinho: tuple[int, _Rotulo] | None = None  # (profundidade, label que fechou)
        self.por_id: dict[str, _Rotulo] = {}  # label pelo próprio id e pelo "for"

    def _atributo(self, chave: str, valor: str) -> str:
        if chave == "id":
            if valor in _ids_fixos() and nome_ok(valor, self.proibido):
                return valor
            return so_vocabulario(valor, self.proibido, VOCABULARIO_ID)
        return so_vocabulario(valor, self.proibido)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        vazia = tag in VAZIAS
        if self.ignorando:
            self.ignorando += 0 if vazia else 1
            return
        if tag in IGNORADAS - VALORES:
            self.ignorando = 0 if vazia else 1
            return
        a = {k: v or "" for k, v in attrs}
        for alvo in self.abertos:
            alvo.dentro += tag == alvo.tag
        tipo = _tipo(tag, a) if self.numerado else None
        atributos = {
            chave: self._atributo(chave, a[chave])
            for chave in ("id", "name", "role", "type", *(ROTULOS if self.com_texto else ()))
            if a.get(chave, "").strip()
        }
        if classes := a.get("class", "").split():
            atributos["class"] = juntar(" ".join(so_vocabulario(c, self.proibido) for c in classes))
        # elemento solto do qual nada se conhece só gastaria o limite
        if tag in ESTRUTURA or tipo or any(v != OMITIDO for v in atributos.values()):
            nome = tag if tag in TAGS else so_vocabulario(tag, self.proibido)
            partes = [nome, *(f'{chave}="{v[:120]}"' for chave, v in atributos.items())]
            recuo = "  " * min(self.profundidade, 20)
            if tipo:
                self._numerar(tag, tipo, a, atributos)
                recuo += f"[{len(self.alvos)}] "
            linha = [recuo + "<" + " ".join(partes) + ">"]
            self.linhas.append(linha)
            if tag in COM_TEXTO and self.com_texto:
                self.capturas.append((tag, linha, []))
            if tag == "label" and self.numerado:
                rotulo = _Rotulo(solto=not a.get("for"), alvos=len(self.alvos))
                self.labels.append(rotulo)
                for chave in ("id", "for"):
                    if a.get(chave):
                        self.por_id.setdefault(a[chave], rotulo)
        if tag in VALORES:
            self.ignorando = 1  # o conteúdo deles é valor: nunca entra
        if not vazia:
            self.profundidade += 1

    def _numerar(
        self, tag: str, tipo: TipoElemento, a: dict[str, str], atributos: dict[str, str]
    ) -> None:
        cru = [a.get(k, "") for k in ("id", "name", *ROTULOS)]
        if tag == "input" and tipo == "botao":
            cru.append(a.get("value", ""))
        alvo = _Alvo(
            tag=tag,
            tipo=tipo,
            linha=len(self.linhas),
            atributos=atributos,
            cru=cru,
            id=a.get("id", ""),
            rotulos=a.get("aria-labelledby", "").split(),
            envolve=self.labels[-1] if self.labels else None,
            vizinho=self.vizinho[1] if self.vizinho and tipo not in ("botao", "link") else None,
            submete=a.get("type", "").lower() == "submit",
        )
        self.vizinho = None  # um rótulo solto vale só para o primeiro campo depois dele
        self.alvos.append(alvo)
        if tipo in ("botao", "link") and tag not in VAZIAS:
            self.abertos.append(alvo)

    def handle_endtag(self, tag: str) -> None:
        if tag in VAZIAS:
            return
        if self.ignorando:
            self.ignorando -= 1
            if self.ignorando or tag not in VALORES:
                return
        self.profundidade = max(0, self.profundidade - 1)
        self._fechar_alvos(tag)
        if self.vizinho and self.profundidade < self.vizinho[0]:
            self.vizinho = None
        if self.capturas and self.capturas[-1][0] == tag:
            _, linha, pedacos = self.capturas.pop()
            texto = " ".join(" ".join(pedacos).split())
            if tag == "label" and self.labels:
                rotulo = self.labels.pop()
                rotulo.cru = texto
                rotulo.texto = so_vocabulario(texto, self.proibido)[:120]
                if rotulo.solto and rotulo.alvos == len(self.alvos):
                    self.vizinho = (self.profundidade, rotulo)
            if texto:
                linha.append(f' "{so_vocabulario(texto, self.proibido)[:120]}"')

    def handle_data(self, data: str) -> None:
        if self.ignorando:
            return
        if self.capturas:
            self.capturas[-1][2].append(data)
        for alvo in self.abertos:
            alvo.texto.append(data)

    def _fechar_alvos(self, tag: str) -> None:
        for alvo in [x for x in self.abertos if x.tag == tag]:
            if alvo.dentro:
                alvo.dentro -= 1
                continue
            self.abertos.remove(alvo)
            texto = " ".join(" ".join(alvo.texto).split())
            alvo.cru.append(texto)
            if texto and self.com_texto:
                alvo.atributos["texto"] = so_vocabulario(texto, self.proibido)[:120]
                if tag not in COM_TEXTO:  # o do <button> já entra na linha pela captura
                    self.linhas[alvo.linha].append(f' "{alvo.atributos["texto"]}"')

    def elementos(self, linhas: int) -> tuple[ElementoProvavel | None, ...]:
        """Os numerados das primeiras `linhas`, na ordem; None para os sem nome conhecido."""
        return tuple(self._elemento(alvo) for alvo in self.alvos if alvo.linha < linhas)

    def _elemento(self, alvo: _Alvo) -> ElementoProvavel | None:
        rotulos = [self.por_id[i] for i in (*alvo.rotulos, alvo.id) if i and i in self.por_id]
        if alvo.envolve:
            rotulos.append(alvo.envolve)
        candidatos = [
            alvo.atributos.get("texto", ""),
            *(r.texto for r in rotulos),
            *(alvo.atributos.get(k, "") for k in ROTULOS),
            alvo.vizinho.texto if alvo.vizinho else "",
            *(alvo.atributos.get(k, "") for k in ("name", "id")),
        ]
        nome = next((c for c in candidatos if _da_nome(c)), None)
        if nome is None:
            return None
        textos = normalizar(" ".join([nome, *alvo.cru, *(r.cru for r in rotulos)]))
        envio = alvo.tipo in ("botao", "link") and (
            ENVIO.search(textos) or (alvo.submete and ENVIO_SUBMIT.search(textos))
        )
        return ElementoProvavel(nome=nome.strip(" *:"), tipo=alvo.tipo, alerta_envio=bool(envio))


def _da_nome(texto: str) -> bool:
    """Tem palavra que diga algo a uma pessoa ("… de …" e "publicForm-ShortText-…" não dizem)."""
    palavras = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", texto)  # razaoSocial
    return bool(set(re.findall("[a-z]+", normalizar(palavras))) - SEM_NOME)


def retrato(html: str, snapshot: Any = None, limite: int = LIMITE, com_texto: bool = True) -> str:
    """Árvore resumida da página, uma linha por elemento, cortada em `limite` caracteres."""
    leitor = _Retrato(proibidos(snapshot), com_texto)
    leitor.feed(html)
    leitor.close()
    saida = "\n".join("".join(linha) for linha in leitor.linhas)
    return saida[:limite]


def retrato_numerado(
    html: str, snapshot: Any = None, com_texto: bool = True
) -> tuple[str, tuple[ElementoProvavel | None, ...]]:
    """O retrato com [n] nos elementos de ação e de preenchimento, e quem é cada número. Linha
    que não cabe inteira no limite sai com o elemento dela."""
    leitor = _Retrato(proibidos(snapshot), com_texto, numerado=True)
    leitor.feed(html)
    leitor.close()
    linhas: list[str] = []
    tamanho = 0
    for linha in map("".join, leitor.linhas):
        tamanho += len(linha) + 1
        if tamanho > LIMITE:
            break
        linhas.append(linha)
    return "\n".join(linhas), leitor.elementos(len(linhas))
