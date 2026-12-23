"""Metadados de validação compartilhados pelos robôs. Só recebem chaves e códigos internos."""

import json
import re
from collections.abc import Sequence

from pydantic import BaseModel, ValidationError

from app.robos.catalogo import CATALOGO


class CampoComErro(BaseModel):
    campo: str
    rotulo: str
    problema: str
    como_corrigir: str


ROTULOS = {
    "aceite": "Aceite",
    "agencia": "Agência",
    "agencia_digito": "Dígito da agência",
    "aliquota_iss": "Alíquota de ISS",
    "bairro": "Bairro",
    "banco": "Banco",
    "banco_codigo": "Código do banco",
    "capital_social": "Capital social",
    "celular": "Celular",
    "cep": "CEP",
    "cidade": "Cidade",
    "cnpj": "CNPJ",
    "complemento": "Complemento",
    "cartao_cnpj": "Cartão CNPJ",
    "comprovante_susep": "Comprovante SUSEP",
    "comprovante_bancario": "Comprovante bancário",
    "conta": "Conta",
    "contato_tipo": "Tipo de contato",
    "contrato_social": "Contrato social",
    "cpf": "CPF",
    "data_fundacao": "Data de fundação",
    "digito": "Dígito da conta",
    "dispensa_judicial": "Dispensa judicial",
    "domicilio_fiscal": "Domicílio fiscal",
    "email": "E-mail",
    "especialidades": "Especialidades",
    "foco": "Foco",
    "im_emitida_em": "Data de emissão da inscrição municipal",
    "inscricao_municipal": "Inscrição municipal",
    "logradouro": "Logradouro",
    "multicalculo": "Multicálculo",
    "nascimento": "Data de nascimento",
    "nome": "Nome",
    "numero": "Número",
    "outra_corretora": "Outra corretora",
    "outras_corretoras_cnpj": "CNPJs de outras corretoras",
    "patrimonio_liquido": "Patrimônio líquido",
    "producao_mercado": "Produção no mercado",
    "producao_zurich": "Produção na Zurich",
    "produto": "Produto",
    "quota": "Quota",
    "ranking": "Ranking de seguradoras",
    "razao_social": "Razão social",
    "sem_rede_social": "Sem rede social",
    "retem_inss": "Retenção de INSS",
    "retem_inss_seguradora": "Seguradora da retenção de INSS",
    "retem_inss_cnpj": "CNPJ da seguradora da retenção de INSS",
    "rg": "RG",
    "rg_emissao": "Data de emissão do RG",
    "rg_orgao": "Órgão emissor do RG",
    "rg_uf": "UF do RG",
    "seguradoras_site": "Seguradoras",
    "outras_seguradoras": "Outras seguradoras",
    "simples": "Simples Nacional",
    "socio_responsavel": "Sócio responsável",
    "socios": "Sócios",
    "solicitante_nome": "Nome do solicitante",
    "solicitante_telefone": "Telefone do solicitante",
    "susep": "SUSEP",
    "telefone": "Telefone",
    "tipo": "Tipo de sócio",
    "tributacao": "Tributação",
    "uf": "UF",
    "utiliza_multicalculo": "Utiliza multicálculo",
    "whatsapp": "WhatsApp",
    "conheceu": "Como conheceu a seguradora",
    "conheceu_detalhe": "Detalhe de como conheceu a seguradora",
    "assessoria_nome": "Nome da assessoria",
}

CAMPOS_POR_MOTIVO = {
    "assessoria_nao_listada": ("assessoria_nome",),
    "assessoria_nome_vazio": ("assessoria_nome",),
    "banco_ambiguo": ("banco_codigo",),
    "banco_nao_encontrado": ("banco_codigo",),
    "banco_nao_listado": ("banco_codigo",),
    "celular_ausente": ("whatsapp", "telefone"),
    "cep_divergente": ("cep", "cidade", "uf"),
    "cep_invalido": ("cep",),
    "conheceu_ausente": ("conheceu",),
    "conheceu_detalhe_ausente": ("conheceu_detalhe",),
    "contato_tipo_ausente": ("contato_tipo",),
    "digito_conta_x": ("digito",),
    "especialidades_ausente": ("especialidades",),
    "filial_nao_suportada": ("cnpj",),
    "numero_nao_numerico": ("numero",),
    "outras_corretoras_demais": ("outras_corretoras_cnpj",),
    "outras_seguradoras_ausente": ("outras_seguradoras",),
    "rede_social_ausente": ("sem_rede_social",),
    "seguradora_site": ("seguradoras_site",),
    "seguradoras_site_ausente": ("seguradoras_site",),
    "simples_ausente": ("simples",),
    "susep_divergente": ("susep",),
    "telefone_ausente": ("telefone", "whatsapp"),
}

REGRAS_FORMATO = {
    "agencia": "Informe de 1 a 5 dígitos.",
    "banco_codigo": "Informe de 1 a 3 dígitos.",
    "celular": "Informe o DDD e o celular, com 11 dígitos.",
    "cep": "Informe um CEP com 8 dígitos.",
    "cnpj": "Informe um CNPJ com 14 dígitos.",
    "conta": "Informe de 1 a 13 dígitos.",
    "cpf": "Informe um CPF com 11 dígitos.",
    "digito": "Informe 1 ou 2 caracteres. Use somente números ou X.",
    "email": "Informe um e-mail válido com até 120 caracteres.",
    "inscricao_municipal": (
        "Use só letras e números. Não inclua outras palavras, símbolos ou nome de arquivo."
    ),
    "rg": "Informe de 1 a 16 letras ou números.",
    "rg_uf": "Informe a sigla da UF com duas letras maiúsculas.",
    "susep": "Informe 9 dígitos.",
}

REGRAS = {
    "campo_ausente": "O campo é obrigatório.",
    "seguradoras_site_ausente": "Informe as seguradoras na configuração da Excelsior.",
    "faltam_dados_socios": "O campo é obrigatório.",
    "ficha_campo_ausente": "A ficha exige uma informação preenchida em uma única linha.",
    "financeiro_invalido": "Informe um valor monetário válido.",
    "opcao_invalida": "Selecione Sim ou Não.",
    "ranking_invalido": "Informe seguradoras distintas e percentuais positivos que somem 100%.",
    "sem_aceite": "O pedido precisa de aceite.",
    "anexo_grande": "O anexo excede o limite de tamanho do site.",
    "documento_ausente": "Anexe o documento obrigatório.",
    "documento_pendente_leitura": "Confira o PDF na seção de divergências do pedido.",
    "documento_duplicado": "Mantenha somente um documento desse tipo.",
    "integridade": "O arquivo armazenado não corresponde ao original.",
    "arquivo_invalido": "Anexe um arquivo legível no formato esperado.",
    "evidencia_ausente": "A informação deve constar no documento.",
    "evidencia_incerta": "A informação deve estar legível no documento.",
    "documento_divergente": "A informação do documento deve coincidir com a do pedido.",
    "data_municipal_invalida": "A inscrição municipal deve ter sido emitida há até 180 dias.",
    "socio_responsavel_incompleto": "Informe um dado válido do sócio responsável em uma linha.",
}

DOCUMENTOS = {"contrato_social", "comprovante_bancario", "inscricao_municipal"}
MOTIVOS_DOCUMENTAIS = {
    "documento_ausente",
    "documento_duplicado",
    "documento_pendente_leitura",
    "integridade",
    "arquivo_invalido",
    "evidencia_ausente",
    "evidencia_incerta",
    "data_municipal_invalida",
    "anexo_grande",
    "anexo_ausente",
}


def descrever(
    robo: str, motivo: str, campos: Sequence[str] = (), regra: str | None = None
) -> list[CampoComErro]:
    guia = CATALOGO.get(f"{robo}.{motivo}") or CATALOGO.get(motivo)
    itens = []
    for campo in campos or CAMPOS_POR_MOTIVO.get(motivo, ()):
        chave = "inscricao_municipal" if campo == "inscricao" else campo
        prefixo, ponto, nome = chave.partition(".")
        socio = re.fullmatch(r"socio_([1-9][0-9]*)", prefixo)
        if ponto and socio:
            rotulo = f"{ROTULOS.get(nome, nome.replace('_', ' ').capitalize())} (sócio {socio[1]})"
        elif ponto and prefixo in DOCUMENTOS and nome in ROTULOS:
            rotulo = f"{ROTULOS[nome]} ({ROTULOS[prefixo]})"
        elif chave.startswith(("socio_", "responsavel_")) and chave.rsplit("_", 1)[-1] in ROTULOS:
            nome = chave.rsplit("_", 1)[-1]
            rotulo = f"{ROTULOS[nome]} (sócio responsável)"
        else:
            nome = chave
            rotulo = ROTULOS.get(chave, chave.replace("_", " ").capitalize())
        problema = regra or REGRAS.get(motivo)
        if motivo == "formato_invalido":
            problema = regra or REGRAS_FORMATO.get(nome)
        acao = "Abra Editar dados do pedido e corrija o campo."
        if motivo in MOTIVOS_DOCUMENTAIS:
            acao = "Abra os documentos do pedido e confira o anexo."
        elif robo == "zurich" and motivo == "campo_ausente" and chave == "banco":
            acao = "Confira ou troque o comprovante bancário."
        elif robo == "zurich" and motivo == "campo_ausente" and chave == "domicilio_fiscal":
            acao = "Confira ou troque a inscrição municipal."
        elif robo == "excelsior" and motivo in {
            "assessoria_nome_vazio",
            "contato_tipo_ausente",
            "conheceu_ausente",
            "conheceu_detalhe_ausente",
            "rede_social_ausente",
            "seguradora_site",
            "seguradoras_site_ausente",
            "outras_seguradoras_ausente",
            "especialidades_ausente",
        }:
            acao = "Peça ao gestor para corrigir os valores fixos da Excelsior nas configurações."
        elif motivo == "documento_divergente":
            acao = "Confira o anexo e, se necessário, corrija o campo em Editar dados do pedido."
        itens.append(
            CampoComErro(
                campo=chave,
                rotulo=rotulo,
                problema=problema or (guia.o_que_aconteceu if guia else "Confira o preenchimento."),
                como_corrigir=acao,
            )
        )
    return itens


def citar_campos(texto: str, campos: Sequence[CampoComErro]) -> str:
    if not campos:
        return texto
    rotulos = ", ".join(dict.fromkeys(campo.rotulo for campo in campos))
    return f"{texto} Campos: {rotulos}."


def diagnostico_campos(robo: str, motivo: str | None, campos: Sequence[CampoComErro]) -> str | None:
    if not campos:
        return None
    guia = CATALOGO.get(f"{robo}.{motivo}") or CATALOGO.get(str(motivo))
    texto = guia.o_que_aconteceu if guia else "O robô encontrou campos para revisar."
    return json.dumps(
        {
            "causa": "dado_invalido",
            "explicacao_pt": citar_campos(texto, campos)[:300],
            "seletor_sugerido": None,
            "confianca": 1,
            "campos": [campo.model_dump() for campo in campos],
        }
    )


def ler_campos(diagnostico: object) -> list[CampoComErro]:
    if not isinstance(diagnostico, dict) or not isinstance(
        campos := diagnostico.get("campos"), list
    ):
        return []
    itens = []
    for campo in campos:
        try:
            itens.append(CampoComErro.model_validate(campo))
        except ValidationError:
            continue
    return itens
