"""Retrato saneado da página para o diagnóstico por IA (spec 022, regra 4) e a lista fixa de
palavras que ele divide com a recuperação (spec 048, regra 3).

Entra só a estrutura: tag, id, name, classes, role, type, rótulos (aria-label, placeholder,
title) e o texto de títulos, botões e labels. De tudo isso só passa palavra do VOCABULARIO, como
foi escrita na página. Ids exatos dos seletores fixos também ficam. O resto vira "…". Fica de fora:
- valor de input, textarea e select (o atributo value nunca entra e o texto deles também não);
- o texto, rótulo ou nome inteiro que contenha uma string do snapshot do par ou uma palavra (3+
  letras) de nome ou e-mail do snapshot, sem diferenciar maiúsculas nem acentos;
- script, style, svg, head e todo o resto do texto da página. Sem screenshot.
Com com_texto=False (Bradesco, sem snapshot para filtrar nomes) nenhum texto nem rótulo entra.
"""

import re
import unicodedata
from collections.abc import Iterable
from functools import cache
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

# --- lista fixa de palavras ---

AVANCO = {"avancar", "continuar", "proximo", "proxima", "prosseguir", "seguinte", "next"}
LIGACAO = {"para", "a", "o", "ir", "etapa", "passo", "pagina", "tela", "step"}
# Vocabulário da recuperação. Palavras que também são nomes ou sobrenomes ficam de fora.
# As recusas de envio e consentimento leem a página crua.
VOCABULARIO_BASE = frozenset(
    AVANCO
    | LIGACAO
    | set(
        # botões; os de envio seguem recusados
        "enviar envio finalizar confirmar concluir salvar gravar voltar anterior cancelar limpar"
        " fechar sair adicionar remover incluir buscar pesquisar consultar cadastro proposta dados"
        # ligação
        " e de do da dos das no na em ou por pelo pela com sem os as um uma que se nao sim"
        # empresa
        " razao social nome fantasia empresa corretora corretor cnpj cpf rg susep inscricao inscr"
        " municipal estadual registro data fundacao abertura capital ramo atividade cnae juridica"
        " fisica documento numero codigo tipo optante simples nacional regime tributario aliquota"
        " iss inss pis dependente dependentes imposto valor matriz filial sucursal assessoria"
        " seguradora seguradoras outra outras outro outros especialidade especialidades conheceu"
        " indicacao evento comercial site rede redes sociais observacao observacoes descricao"
        # contato e endereço
        " contato email mail telefone fone celular whatsapp ddd ramal cep endereco logradouro rua"
        " avenida complemento bairro cidade municipio estado uf mesmo correspondencia"
        # banco
        " banco bancario bancaria agencia conta corrente poupanca digito pix chave titular"
        # sócios
        " socio socia socios responsavel tecnico administrador cargo funcao emissor orgao"
        " expedicao emissao validade estado civil sexo quota participacao percentual"
        # passos dos robôs e nomes de campo
        " fiscal previa formulario anexo anexos arquivo validar campo input txt btn select"
        " receber novidades comunicacao".split()
    )
)
# Os termos de estrutura do diagnóstico não distinguem candidatos na recuperação.
VOCABULARIO = VOCABULARIO_BASE | frozenset(
    "documentos"
    # estrutura de página e de formulário (HTML, ARIA, classes e seletores comuns)
    " form button text checkbox radio option label field fieldset password submit reset search"
    " file upload date month number tel url hidden visible enabled disabled selected checked"
    " active required invalid error alert modal dialog menu header footer container wrapper"
    " content body row col list listbox combobox textbox switch autocomplete dropdown table"
    " panel tab tabpanel item group control primary secondary icon spinner loading status name"
    " value type title id class role placeholder has not first nth css xpath app mat bs media"
    " expansion expanded flag segmento attachment attachments testid"
    # estado da tela, para reconhecer login, captcha, erro e site fora
    " captcha recaptcha hcaptcha login senha usuario entrar acesso sessao expirada erro alerta"
    " invalido invalida obrigatorio obrigatoria tente novamente indisponivel manutencao".split()
)
VOCABULARIO_ID = VOCABULARIO | {"public", "short", "numeric", "document"}
PASSO = re.compile(r"[a-z]+(?:_[a-z]+)*\d?")
OMITIDO = "…"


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


def nome_ok(valor: str, proibido: Iterable[str]) -> bool:
    normal = _normal(valor)
    return (
        bool(normal)
        and "@" not in normal
        and not re.search(r"\d{3}", normal)
        and not _tem_proibido(normal, proibido)
    )


def passo_ok(passo: str, vocabulario: frozenset[str] = VOCABULARIO_BASE) -> str:
    """O passo, se for um identificador fixo de palavras conhecidas (vai para a IA e o banco)."""
    conhecido = PASSO.fullmatch(passo) and set(re.findall("[a-z]+", passo)) <= vocabulario
    return passo if conhecido else "desconhecido"


def _conhecida(palavra: str, proibido: Iterable[str], vocabulario: frozenset[str]) -> bool:
    # sem descartar letra de outro alfabeto: "Иe" não pode virar "e"
    letras = unicodedata.normalize("NFKD", palavra)
    plano = "".join(c for c in letras if not unicodedata.combining(c)).casefold()
    return plano in vocabulario and not _tem_proibido(plano, proibido)


def so_vocabulario(
    texto: str, proibido: Iterable[str] = (), vocabulario: frozenset[str] = VOCABULARIO
) -> str:
    """O texto como veio, com cada sequência de palavras fora do VOCABULARIO trocada por um "…".
    Pontuação e maiúsculas ficam: "#btnProximo" continua servindo de seletor."""
    if _tem_proibido(_normal(texto), proibido):
        return OMITIDO
    # e-mail inteiro sai, mesmo que as partes sejam conhecidas
    texto = unicodedata.normalize("NFC", texto)
    if "@" in texto:
        texto = re.sub(r"\S+", lambda m: OMITIDO if "@" in m[0] else m[0], texto)
    texto = re.sub(r"[^\w\x20-\x7e]", OMITIDO, texto)
    texto = re.sub(" +", " ", texto.strip(" "))
    marcado = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "\0", texto)
    filtrado = re.sub(
        r"[^\W_]+", lambda m: m[0] if _conhecida(m[0], proibido, vocabulario) else OMITIDO, marcado
    )
    return _juntar(filtrado).replace("\0", "")


def _juntar(texto: str) -> str:
    return re.sub(r"…(?:(?:[^\w…]|_)*…)+", OMITIDO, texto)


class _Retrato(HTMLParser):
    def __init__(self, proibido: set[str], com_texto: bool = True) -> None:
        super().__init__(convert_charrefs=True)
        self.proibido = proibido
        self.com_texto = com_texto
        self.linhas: list[list[str]] = []
        self.profundidade = 0
        self.ignorando = 0  # dentro de script/style/select...
        self.capturas: list[tuple[str, list[str], list[str]]] = []  # (tag, linha, pedaços)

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
        atributos = {
            chave: self._atributo(chave, a[chave])
            for chave in ("id", "name", "role", "type", *(ROTULOS if self.com_texto else ()))
            if a.get(chave, "").strip()
        }
        if classes := a.get("class", "").split():
            atributos["class"] = _juntar(
                " ".join(so_vocabulario(c, self.proibido) for c in classes)
            )
        # elemento solto do qual nada se conhece só gastaria o limite
        if tag in ESTRUTURA or any(v != OMITIDO for v in atributos.values()):
            nome = tag if tag in TAGS else so_vocabulario(tag, self.proibido)
            partes = [nome, *(f'{chave}="{v[:120]}"' for chave, v in atributos.items())]
            linha = ["  " * min(self.profundidade, 20) + "<" + " ".join(partes) + ">"]
            self.linhas.append(linha)
            if tag in COM_TEXTO and self.com_texto:
                self.capturas.append((tag, linha, []))
        if tag in VALORES:
            self.ignorando = 1  # o conteúdo deles é valor: nunca entra
        if not vazia:
            self.profundidade += 1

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
            if texto:
                linha.append(f' "{so_vocabulario(texto, self.proibido)[:120]}"')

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
