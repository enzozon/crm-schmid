"""Lista fixa de palavras que podem sair daqui para a IA (#526). Só texto: não conhece a página
nem os robôs, porque o módulo que chama a IA depende dele (spec 048, regra 2)."""

import re
import unicodedata
from collections.abc import Iterable

# Estrutura de página e de formulário (HTML, ARIA, classes e seletores comuns)
ESTRUTURA = (
    "form button text checkbox radio option label field fieldset password submit reset search"
    " file upload date month number tel url hidden visible enabled disabled selected checked"
    " active required invalid error alert modal dialog menu header footer container wrapper"
    " content body row col list listbox combobox textbox switch autocomplete dropdown table"
    " panel tab tabpanel item group control primary secondary icon spinner loading status name"
    " value type title id class role placeholder has not first nth css xpath app mat bs media"
    " expansion expanded flag segmento attachment attachments testid"
)
LIGACAO = "para a o e de do da dos das no na em ou por pelo pela com sem os as um uma que se"
# Sozinhas não dão nome a um campo
SEM_NOME = frozenset(
    f"{LIGACAO} {ESTRUTURA} public short numeric document campo input txt btn select".split()
)
# Palavras que também são nomes ou sobrenomes ficam de fora.
VOCABULARIO = frozenset(
    (
        # botões
        "avancar continuar proximo proxima prosseguir seguinte next enviar envio finalizar"
        " confirmar concluir salvar gravar voltar anterior cancelar limpar"
        " fechar sair adicionar remover incluir buscar pesquisar consultar cadastro proposta dados"
        # ligação
        f" {LIGACAO} ir etapa passo pagina tela step nao sim"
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
        " receber novidades comunicacao documentos"
        f" {ESTRUTURA}"
        # estado da tela, para reconhecer login, captcha, erro e site fora
        " captcha recaptcha hcaptcha login senha usuario entrar acesso sessao expirada erro alerta"
        " invalido invalida obrigatorio obrigatoria tente novamente indisponivel manutencao"
    ).split()
)
VOCABULARIO_ID = VOCABULARIO | {"public", "short", "numeric", "document"}
PASSO = re.compile(r"[a-z]+(?:_[a-z]+)*\d?")
OMITIDO = "…"


def normalizar(texto: str) -> str:
    """Sem espaços repetidos, sem maiúsculas e sem acentos."""
    return " ".join(_sem_acento(texto).split()).casefold()


def _sem_acento(texto: str) -> str:
    return unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()


def tem_proibido(normal: str, proibido: Iterable[str]) -> bool:
    return any(p in normal for p in proibido)


def nome_ok(valor: str, proibido: Iterable[str]) -> bool:
    normal = normalizar(valor)
    return (
        bool(normal)
        and "@" not in normal
        and not re.search(r"\d{3}", normal)
        and not tem_proibido(normal, proibido)
    )


def passo_ok(passo: str) -> str:
    """O passo, se for um identificador fixo de palavras conhecidas (vai para a IA e o banco)."""
    conhecido = PASSO.fullmatch(passo) and set(re.findall("[a-z]+", passo)) <= VOCABULARIO
    return passo if conhecido else "desconhecido"


def _conhecida(palavra: str, proibido: Iterable[str], vocabulario: frozenset[str]) -> bool:
    # sem descartar letra de outro alfabeto: "Иe" não pode virar "e"
    letras = unicodedata.normalize("NFKD", palavra)
    plano = "".join(c for c in letras if not unicodedata.combining(c)).casefold()
    return plano in vocabulario and not tem_proibido(plano, proibido)


def so_vocabulario(
    texto: str, proibido: Iterable[str] = (), vocabulario: frozenset[str] = VOCABULARIO
) -> str:
    """O texto como veio, com cada sequência de palavras fora do VOCABULARIO trocada por um "…".
    Pontuação e maiúsculas ficam: "#btnProximo" continua servindo de seletor."""
    if tem_proibido(normalizar(texto), proibido):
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
    return juntar(filtrado).replace("\0", "")


def juntar(texto: str) -> str:
    return re.sub(r"…(?:(?:[^\w…]|_)*…)+", OMITIDO, texto)
