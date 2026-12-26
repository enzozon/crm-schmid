"""Orientação operacional exibida no CRM e nas issues de coleta."""

from typing import Literal

from pydantic import BaseModel

Tipo = Literal["tecnico", "dado", "bloqueio"]
Robo = Literal[
    "excelsior",
    "canario",
    "bradesco",
    "backup",
    "mapfre",
    "suhai",
    "bradesco_cadastro",
    "zurich",
    "metlife",
    "youse",
]


class Orientacao(BaseModel):
    robo: Robo
    tipo: Tipo
    titulo: str
    o_que_aconteceu: str
    como_corrigir: str


def _item(robo: Robo, tipo: Tipo, titulo: str, descricao: str, correcao: str) -> Orientacao:
    return Orientacao(
        robo=robo, tipo=tipo, titulo=titulo, o_que_aconteceu=descricao, como_corrigir=correcao
    )


CATALOGO = {
    "excelsior.formato_invalido": _item(
        "excelsior",
        "dado",
        "CNPJ fora do formato",
        "O CNPJ do pedido não tem 14 dígitos.",
        "Confira o CNPJ no pedido antes de tentar a consulta de novo.",
    ),
    "suhai.formato_invalido": _item(
        "suhai",
        "dado",
        "Data de fundação inválida",
        "A data de fundação do pedido não pôde ser interpretada.",
        "Informe uma data de fundação válida no pedido.",
    ),
    "ja_cadastrado": _item(
        "excelsior",
        "dado",
        "Já cadastrado",
        "A Excelsior diz que o CNPJ já tem cadastro; o robô parou sem alterar nada.",
        "Confira o cadastro existente com a seguradora.",
    ),
    "segunda_etapa_nao_abriu": _item(
        "excelsior",
        "dado",
        "Etapa 2 não abriu",
        "Depois do CNPJ o site não foi sozinho para a etapa 2 (a SUSEP pode ter recusado).",
        "Confira o CNPJ e a SUSEP da corretora e gere uma nova prévia; se repetir, rode o canário.",
    ),
    "susep_consulta_lenta": _item(
        "excelsior",
        "tecnico",
        "Consulta SUSEP lenta",
        'A etapa 2 abriu, mas o campo SUSEP ficou em "Aguardando consulta SUSEP" até o fim da'
        " espera (2 min, em 3 tentativas): o site da Excelsior não terminou a consulta.",
        "Gere uma nova prévia em alguns minutos; se repetir, confira a SUSEP da corretora no site.",
    ),
    "susep_vazia": _item(
        "excelsior",
        "dado",
        "SUSEP não encontrada",
        "O site da Excelsior terminou a consulta da SUSEP e deixou o campo SUSEP vazio.",
        "Confira se a SUSEP da corretora está ativa e vinculada ao CNPJ e gere uma nova prévia.",
    ),
    "botao_inesperado": _item(
        "excelsior",
        "tecnico",
        "Botão inesperado",
        'Na etapa 1 o botão de avançar não diz "Próximo"; o robô não clicou por segurança.',
        "Confira a tela da Excelsior e os seletores antes de repetir o preparo.",
    ),
    "proximo_nao_clicou": _item(
        "excelsior",
        "tecnico",
        "Clique em Próximo falhou",
        'O botão "Próximo" apareceu na etapa 1, mas o clique não funcionou a tempo.',
        "Gere uma nova prévia; se repetir, rode o canário.",
    ),
    "segunda_etapa_incompleta": _item(
        "excelsior",
        "dado",
        "Etapa 2 incompleta",
        'O site não liberou "Próximo" na etapa 2: algum campo obrigatório ficou vazio ou inválido.',
        "Confira telefone, e-mail, seguradoras e valores fixos do robô e gere uma nova prévia.",
    ),
    "modo_atualizar": _item(
        "excelsior",
        "bloqueio",
        "Modo atualizar",
        'O site abriu em "Atualize seus dados".',
        "Confira a situação do par e gere uma nova prévia se o cadastro estiver pronto.",
    ),
    "modo_incerto": _item(
        "excelsior",
        "tecnico",
        "Modo incerto",
        "Não deu para confirmar que é um cadastro novo.",
        "Confira a tela da Excelsior e os seletores antes de repetir o preparo.",
    ),
    "assessoria_nome_vazio": _item(
        "excelsior",
        "tecnico",
        "Assessoria nome vazio",
        "O nome da assessoria não apareceu no site em 2 min, em 3 tentativas (consulta lenta).",
        "Gere uma nova prévia em alguns minutos; se repetir, confira o CNPJ da assessoria.",
    ),
    "sem_aceite": _item(
        "excelsior",
        "bloqueio",
        "Sem aceite",
        "O pedido não tem aceite com a Ciência da Excelsior.",
        "Solicite o aceite da Ciência da Excelsior.",
    ),
    "divergencia_bloqueia": _item(
        "excelsior",
        "bloqueio",
        "Divergência de CNPJ ou situação na Receita",
        "O CNPJ de um documento ou a situação na Receita impede o preparo.",
        "Resolva a divergência na página do pedido.",
    ),
    "enviado_por_fora": _item(
        "excelsior",
        "bloqueio",
        "Enviado por fora do CRM",
        "O pedido foi marcado como enviado por fora e não entra na fila do robô.",
        "Confira o envio com a seguradora.",
    ),
    "robo_indisponivel": _item(
        "excelsior",
        "bloqueio",
        "Robô indisponível",
        "Não há robô para esta seguradora.",
        "Faça o cadastro à mão.",
    ),
    "status_invalido": _item(
        "excelsior",
        "bloqueio",
        "Status inválido",
        'O par saiu de "Pronto para envio".',
        "Confira a situação do par e gere uma nova prévia se o cadastro estiver pronto.",
    ),
    "config_incompleta": _item(
        "excelsior",
        "tecnico",
        "Config incompleta",
        "Configuração da Excelsior incompleta.",
        "Complete os valores fixos na configuração da Excelsior e repita o preparo.",
    ),
    "excelsior.seletor": _item(
        "excelsior",
        "tecnico",
        "Campo ou botão ausente",
        "O site mudou um campo ou botão.",
        "Rode o canário. Se ele também falhar, abra uma issue com o passo do log.",
    ),
    "excelsior.timeout": _item(
        "excelsior",
        "tecnico",
        "Tempo esgotado",
        "O site demorou ou um botão não liberou.",
        "Tente de novo em alguns minutos. Se repetir, veja o motivo do passo anterior.",
    ),
    "site_fora": _item(
        "excelsior",
        "tecnico",
        "Site indisponível",
        "O site da Excelsior não respondeu.",
        "Espere e tente de novo. O canário confirma quando voltar.",
    ),
    "tela": _item(
        "excelsior",
        "tecnico",
        "Tela",
        "A tela do site não era a esperada.",
        "Confira a tela da Excelsior e os seletores antes de repetir o preparo.",
    ),
    "tentativas": _item(
        "excelsior",
        "tecnico",
        "Tentativas",
        "O robô parou três vezes no meio.",
        "Verifique se o serviço Excelsior está rodando antes de retomar a fila.",
    ),
    "hash_divergente": _item(
        "excelsior",
        "bloqueio",
        "Hash divergente",
        "Os dados mudaram depois da prévia aprovada.",
        "Confira a situação do par e gere uma nova prévia se o cadastro estiver pronto.",
    ),
    "previa_expirada": _item(
        "excelsior",
        "bloqueio",
        "Previa expirada",
        "A prévia passou de 24 h.",
        "Confira a situação do par e gere uma nova prévia se o cadastro estiver pronto.",
    ),
    "envio_real_desligado": _item(
        "excelsior",
        "bloqueio",
        "Envio real desligado",
        "O envio real foi desligado.",
        "Confira com o gestor se o envio real está autorizado.",
    ),
    "envio_desligado": _item(
        "excelsior",
        "bloqueio",
        "Envio desligado",
        "O envio real foi desligado.",
        "Confira com o gestor se o envio real está autorizado.",
    ),
    "cancelada_pela_equipe": _item(
        "excelsior",
        "bloqueio",
        "Cancelada pela equipe",
        "Alguém da equipe tirou a execução da fila antes de o robô começar.",
        "Prepare de novo ou confirme o envio outra vez quando quiser retomar.",
    ),
    "canario_falhou": _item(
        "excelsior",
        "bloqueio",
        "Canario falhou",
        "O canário viu o site mudar.",
        "Confira o último erro do canário e rode a verificação após a correção.",
    ),
    "transicao_invalida": _item(
        "excelsior",
        "bloqueio",
        "Transicao invalida",
        'O par saiu de "Pronto para envio".',
        "Confira a situação do par e gere uma nova prévia se o cadastro estiver pronto.",
    ),
    "lease_vencida": _item(
        "excelsior",
        "tecnico",
        "Lease vencida",
        "O robô parou no meio.",
        "Verifique se o serviço Excelsior está rodando antes de retomar a fila.",
    ),
    "sem_protocolo": _item(
        "excelsior",
        "tecnico",
        "Sem protocolo",
        'O site não mostrou o protocolo depois de "Finalizar".',
        "Consulte o cadastro na seguradora e reconcilie o envio antes de tentar novamente.",
    ),
    "erro_pos_clique": _item(
        "excelsior",
        "tecnico",
        "Erro pos clique",
        'O robô falhou depois de clicar em "Finalizar".',
        "Consulte o cadastro na seguradora e reconcilie o envio antes de tentar novamente.",
    ),
    "status_mudou": _item(
        "excelsior",
        "bloqueio",
        "Status mudou",
        "O status do par mudou durante o envio.",
        "Confira a situação do par e gere uma nova prévia se o cadastro estiver pronto.",
    ),
    "banco_nao_encontrado": _item(
        "excelsior",
        "dado",
        "Banco nao encontrado",
        "O banco do pedido não existe na lista do site.",
        "Confira o código do banco no pedido e as opções aceitas pela Excelsior.",
    ),
    "seguradora_site": _item(
        "excelsior",
        "dado",
        "Seguradora site",
        "Uma seguradora do pedido não existe na lista do site.",
        "Revise o campo indicado no pedido antes de preparar outra prévia.",
    ),
    "simples_ausente": _item(
        "excelsior",
        "dado",
        "Simples ausente",
        "O pedido não diz se a corretora é do Simples Nacional.",
        "Revise o campo indicado no pedido antes de preparar outra prévia.",
    ),
    "telefone_ausente": _item(
        "excelsior",
        "dado",
        "Telefone ausente",
        "O pedido está sem telefone de contato.",
        "Preencha o telefone de contato no pedido.",
    ),
    "modo_cpf": _item(
        "excelsior",
        "dado",
        "Modo cpf",
        "O site pediu campos de pessoa física (PIS/INSS ou dependentes).",
        "Revise o campo indicado no pedido antes de preparar outra prévia.",
    ),
    "contato_tipo_ausente": _item(
        "excelsior",
        "tecnico",
        "Contato tipo ausente",
        'Falta o valor fixo "tipo do contato" na configuração da Excelsior.',
        "Complete os valores fixos na configuração da Excelsior e repita o preparo.",
    ),
    "conheceu_ausente": _item(
        "excelsior",
        "tecnico",
        "Conheceu ausente",
        'Falta o valor fixo "como conheceu" na configuração da Excelsior.',
        "Complete os valores fixos na configuração da Excelsior e repita o preparo.",
    ),
    "conheceu_detalhe_ausente": _item(
        "excelsior",
        "tecnico",
        "Conheceu detalhe ausente",
        'Falta o detalhe de "como conheceu" na configuração da Excelsior.',
        "Complete os valores fixos na configuração da Excelsior e repita o preparo.",
    ),
    "rede_social_ausente": _item(
        "excelsior",
        "tecnico",
        "Rede social ausente",
        'Falta o valor fixo "sem rede social" na configuração da Excelsior.',
        "Complete os valores fixos na configuração da Excelsior e repita o preparo.",
    ),
    "seguradoras_site_ausente": _item(
        "excelsior",
        "tecnico",
        "Seguradoras site ausente",
        "Falta a lista de seguradoras do site na configuração da Excelsior.",
        "Complete os valores fixos na configuração da Excelsior e repita o preparo.",
    ),
    "outras_seguradoras_ausente": _item(
        "excelsior",
        "tecnico",
        "Outras seguradoras ausente",
        'Falta o texto de "Outras seguradoras" na configuração da Excelsior.',
        "Complete os valores fixos na configuração da Excelsior e repita o preparo.",
    ),
    "especialidades_ausente": _item(
        "excelsior",
        "tecnico",
        "Especialidades ausente",
        "Falta a lista de especialidades na configuração da Excelsior.",
        "Complete os valores fixos na configuração da Excelsior e repita o preparo.",
    ),
    "seguradora_sem_robo": _item(
        "excelsior",
        "bloqueio",
        "Seguradora sem robô",
        "Esta seguradora ainda não tem robô.",
        "Siga pelo cadastro manual da seguradora.",
    ),
    "canario_seletor": _item(
        "canario",
        "tecnico",
        "Seletores de várias etapas mudaram",
        "Seletores de várias etapas mudaram.",
        "Confira o formulário e revise os seletores do canário.",
    ),
    "canario_etapa1": _item(
        "canario",
        "tecnico",
        "A primeira etapa do cadastro mudou",
        "A primeira etapa do cadastro mudou.",
        "Revise os seletores do documento e do botão de avançar.",
    ),
    "canario_fixtures": _item(
        "canario",
        "tecnico",
        "Campos das etapas seguintes mudaram",
        "Campos das etapas seguintes mudaram.",
        "Revise os campos esperados nas etapas dois e três.",
    ),
    "pedido_expirado": _item(
        "canario",
        "tecnico",
        "O worker não iniciou o canário em 15 minutos",
        "O worker não iniciou o canário em 15 minutos.",
        "Confira o serviço Excelsior e faça um novo pedido.",
    ),
    "sessao_login": _item(
        "bradesco",
        "bloqueio",
        "Precisa de login",
        "A sessão da coleta está sem login há mais de 15 minutos.",
        "Abra o Chrome da coleta e entre no portal Bradesco.",
    ),
    "login": _item(
        "bradesco",
        "bloqueio",
        "Login não resolvido há mais de 3 horas",
        "O portal pediu login e o login automático (CPF/CNPJ preenchido → Continuar → "
        "senha salva no Chrome → vínculo) não passou nas novas tentativas.",
        "Abra o Chrome da coleta, entre no portal Bradesco à mão (pode ter pedido "
        "token, captcha ou troca de senha) e salve a senha no Chrome se ele oferecer. A "
        "coleta tenta de novo em até 15 min.",
    ),
    "manutencao": _item(
        "bradesco",
        "bloqueio",
        "Portal em manutenção",
        "O Portal de Negócios avisou que está em manutenção programada.",
        "Não é preciso fazer nada: a coleta volta sozinha quando o portal voltar.",
    ),
    "importar": _item(
        "bradesco",
        "tecnico",
        "Importação falhou",
        "O arquivo baixado do portal não passou na importação do CRM (layout da "
        "planilha mudou, coluna nova/renomeada ou arquivo incompleto).",
        "Em Produção → Importar, envie à mão o arquivo mais recente de Downloads\\crm- "
        "bradesco para ver a mensagem exata. Se o layout mudou, ajuste o importador em "
        "backend/app/producao/importadores/.",
    ),
    "iniciar": _item(
        "bradesco",
        "tecnico",
        "Coleta não iniciou",
        "O CLI do CRM não conseguiu registrar a coleta (banco parado, migração pendente "
        "ou deploy quebrado).",
        "Rode pg-status e ~/.local/state/crm/deploy/atualizar.sh com o commit atual; "
        "depois crm-bradesco-atualizar.",
    ),
    "wrapper": _item(
        "bradesco",
        "tecnico",
        "Falha inesperada no bradesco.sh",
        "O script da coleta parou no meio (comando faltando, permissão ou erro de "
        "shell); a coleta ficou registrada como erro.",
        "Rode crm-bradesco-atualizar no terminal e leia a saída; veja também journalctl "
        "--user -u crm-bradesco -n 50.",
    ),
    "chrome": _item(
        "bradesco",
        "tecnico",
        "Chrome da coleta não abriu",
        "O coletor não conseguiu abrir ou falar com o Chrome de depuração (porta 9223).",
        "Feche todas as janelas do Chrome da coleta e rode crm-bradesco-atualizar; se "
        "repetir, confira o caminho do Chrome e o perfil chrome-bradesco em "
        "bradesco_coletar.py.",
    ),
    "rede": _item(
        "bradesco",
        "tecnico",
        "Portal bradesco fora do ar ou sem internet",
        "O portal não respondeu (sem internet, instabilidade ou manutenção do Bradesco).",
        "Confira a internet do notebook e se o portal abre no Chrome. Se abrir, rode "
        "crm-bradesco-atualizar; senão a próxima coleta agendada tenta sozinha.",
    ),
    "download": _item(
        "bradesco",
        "tecnico",
        "Download do relatório não chegou",
        "O portal começou a exportação, mas o arquivo não apareceu em Downloads\\crm- "
        "bradesco a tempo.",
        "Veja se o Chrome está bloqueando downloads automáticos ou pedindo onde salvar, "
        "e se a pasta Downloads\\crm-bradesco existe. Depois rode crm-bradesco- "
        "atualizar.",
    ),
    "seletor": _item(
        "bradesco",
        "tecnico",
        "Tela do portal diferente do esperado",
        "Um botão, menu ou tabela do portal não apareceu: o portal ficou lento ou o "
        "Bradesco mudou a tela.",
        "Rode crm-bradesco-atualizar de novo. Se repetir, abra a tela no Chrome, "
        "compare com o passo indicado no erro e ajuste o seletor em "
        "deploy/local/bradesco_coletar.py.",
    ),
    "timeout": _item(
        "bradesco",
        "tecnico",
        "Portal bradesco demorou demais",
        "Uma página do portal passou do tempo limite (lentidão do portal ou tela mudou).",
        "Rode crm-bradesco-atualizar de novo; se repetir em horários diferentes, a tela "
        "provavelmente mudou: ajuste o passo indicado em "
        "deploy/local/bradesco_coletar.py.",
    ),
    "sem_saida": _item(
        "bradesco",
        "tecnico",
        "Coletor terminou sem resposta",
        "O coletor Python quebrou antes de responder (dependência, Playwright ou mise).",
        "Rode crm-bradesco-atualizar no terminal para ver o erro completo; confira mise "
        "e uv no PATH do serviço.",
    ),
    "formato_invalido": _item(
        "bradesco",
        "tecnico",
        "Coletor respondeu com formato inválido",
        "O coletor Python imprimiu um JSON fora do contrato esperado pelo bradesco.sh.",
        "Rode crm-bradesco-atualizar no terminal para ver a saída; confira "
        "deploy/local/bradesco_coletar.py.",
    ),
    "coletor": _item(
        "bradesco",
        "tecnico",
        "Erro no coletor",
        "O coletor parou com um erro não classificado.",
        "Rode crm-bradesco-atualizar no terminal e leia a mensagem completa; ajuste "
        "deploy/local/bradesco_coletar.py conforme o passo que falhou.",
    ),
}

# robô MAPFRE (spec 025): chave mapfre.<motivo>; a leitura tenta <robo>.<motivo> e depois
# <motivo>, então os códigos comuns não mostram texto da Excelsior
CATALOGO_MAPFRE = {
    "mapfre.sem_aceite": _item(
        "mapfre",
        "bloqueio",
        "Sem aceite",
        "O pedido não tem aceite com a Ciência da MAPFRE.",
        "Solicite o aceite da Ciência da MAPFRE e prepare de novo.",
    ),
    "mapfre.status_invalido": _item(
        "mapfre",
        "bloqueio",
        "Status inválido",
        'O par saiu de "Pronto para envio".',
        "Confira a situação do par e prepare de novo se o cadastro estiver pronto.",
    ),
    "mapfre.duplicado": _item(
        "mapfre",
        "bloqueio",
        "Pedido duplicado",
        "O pedido está marcado como possível duplicado e ainda não foi revisado.",
        "Revise a duplicidade do pedido antes de preparar o e-mail.",
    ),
    "mapfre.config_incompleta": _item(
        "mapfre",
        "tecnico",
        "Configuração incompleta",
        "Falta destinatário, remetente, saudação, assunto, assessoria, agência de cadastro,"
        " descrição da solicitação ou a resposta sobre e-mail de contato na configuração da"
        " MAPFRE, ou o modelo da ficha não confere.",
        "Complete a configuração da MAPFRE (gestor) e prepare de novo.",
    ),
    "mapfre.socio_responsavel_incompleto": _item(
        "mapfre",
        "dado",
        "Sócio responsável incompleto",
        "O acesso ao MAPFRE Negócios é do sócio responsável do pedido: não há um marcado, ou"
        " falta nome, CPF válido, e-mail ou celular dele.",
        "Marque o sócio responsável no pedido, complete nome, CPF, e-mail e celular e prepare"
        " de novo.",
    ),
    "mapfre.documento_ausente": _item(
        "mapfre",
        "dado",
        "Documento ausente",
        "Falta o cartão CNPJ, o cartão SUSEP ou o contrato social aprovado no pedido.",
        "Peça o documento à corretora, aprove-o e prepare de novo.",
    ),
    "mapfre.documento_alterado": _item(
        "mapfre",
        "dado",
        "Documento alterado",
        "O arquivo de um documento não confere com o tamanho ou o SHA-256 registrados no CRM.",
        "Peça o documento de novo à corretora; não envie um arquivo que não confere.",
    ),
    "mapfre.documento_ilegivel": _item(
        "mapfre",
        "dado",
        "Documento ilegível",
        "Um documento não abriu como PDF ou imagem válida.",
        "Peça um PDF legível à corretora e prepare de novo.",
    ),
    "mapfre.anexos_grandes": _item(
        "mapfre",
        "dado",
        "Anexos grandes demais",
        "A soma dos 4 anexos passou do limite do e-mail: o configurado em anexos_max_mb,"
        " nunca acima de 3 MB por envio.",
        "Peça versões menores dos documentos (PDF comprimido ou digitalização em menor"
        " resolução) e prepare de novo. Acima de 3 MB o envio fica manual até a sessão de"
        " upload da Graph entrar.",
    ),
    "mapfre.ficha_campo_ausente": _item(
        "mapfre",
        "dado",
        "Campo da ficha vazio",
        "Uma coluna obrigatória da ficha MAPFRE ficou sem dado no pedido.",
        "Complete o pedido (endereço, contato, dados bancários) e prepare de novo.",
    ),
    "mapfre.dados_mudaram": _item(
        "mapfre",
        "tecnico",
        "Dados mudaram",
        "O pedido mudou enquanto o robô montava o e-mail.",
        "Prepare de novo.",
    ),
    "mapfre.transporte_desligado": _item(
        "mapfre",
        "bloqueio",
        "Envio por e-mail desligado",
        "O transporte de e-mail real está desligado neste ambiente; nada foi enviado.",
        "Siga pelo envio manual até a homologação do envio pela caixa da Hevelyn.",
    ),
    "mapfre.transporte_auth": _item(
        "mapfre",
        "tecnico",
        "Caixa de e-mail sem autorização",
        "O acesso do robô à caixa de e-mail falhou (credencial expirada, revogada ou sem"
        " permissão).",
        "Peça ao administrador do domínio para conferir o app e o escopo da caixa; o e-mail"
        " não foi enviado.",
    ),
    "mapfre.transporte_senha_nao_ascii": _item(
        "mapfre",
        "tecnico",
        "Senha incompatível com a caixa de e-mail",
        "A senha configurada contém caracteres acentuados e a caixa não os aceita neste login.",
        "Peça ao administrador do domínio para trocar a senha da caixa por uma senha sem acentos.",
    ),
    "mapfre.transporte_fora": _item(
        "mapfre",
        "tecnico",
        "Serviço de e-mail fora",
        "O serviço de e-mail não respondeu antes do envio; nada foi enviado.",
        "Aprove de novo em alguns minutos.",
    ),
    "mapfre.transporte_recusou": _item(
        "mapfre",
        "dado",
        "E-mail recusado",
        "O serviço de e-mail recusou a mensagem (destinatário ou anexo).",
        "Confira o destinatário na configuração e os anexos; depois reconcilie o envio.",
    ),
    "mapfre.envio_sem_confirmacao": _item(
        "mapfre",
        "tecnico",
        "Envio sem confirmação",
        "O robô pediu o envio, mas o serviço de e-mail não confirmou a tempo.",
        "O robô procura o e-mail em Enviados; se não achar, confira a caixa da Hevelyn e"
        " reconcilie.",
    ),
    "mapfre.reconciliado_auto": _item(
        "mapfre",
        "dado",
        "Achado em Enviados",
        "O e-mail sem confirmação foi achado em Enviados: o envio aconteceu.",
        "Nada a fazer.",
    ),
    "mapfre.hash_divergente": _item(
        "mapfre",
        "bloqueio",
        "Hash divergente",
        "Os dados mudaram depois da prévia aprovada.",
        "Prepare de novo e aprove a nova prévia.",
    ),
    "mapfre.previa_expirada": _item(
        "mapfre",
        "bloqueio",
        "Prévia expirada",
        "A prévia passou de 24 h.",
        "Prepare de novo e aprove a nova prévia.",
    ),
    "mapfre.envio_real_desligado": _item(
        "mapfre",
        "bloqueio",
        "Envio real desligado",
        "O envio real da MAPFRE está desligado.",
        "Confira com o gestor se o envio real está autorizado.",
    ),
    "mapfre.envio_desligado": _item(
        "mapfre",
        "bloqueio",
        "Envio desligado",
        "O envio real da MAPFRE foi desligado.",
        "Confira com o gestor se o envio real está autorizado.",
    ),
    "mapfre.canario_falhou": _item(
        "mapfre",
        "bloqueio",
        "Canário falhou",
        "A verificação diária da caixa de e-mail falhou.",
        "Confira o acesso à caixa de e-mail; siga pelo envio manual até o canário voltar.",
    ),
    "mapfre.sem_aceite_seguradora": _item(
        "mapfre",
        "bloqueio",
        "Sem aceite",
        "O pedido não tem aceite com a Ciência da MAPFRE.",
        "Solicite o aceite da Ciência da MAPFRE.",
    ),
    "mapfre.transicao_invalida": _item(
        "mapfre",
        "bloqueio",
        "Transição inválida",
        'O par saiu de "Pronto para envio".',
        "Confira a situação do par.",
    ),
    "mapfre.lease_vencida": _item(
        "mapfre",
        "tecnico",
        "Robô parou no meio",
        "O robô MAPFRE parou no meio da execução.",
        "Verifique se o serviço do robô MAPFRE está rodando.",
    ),
    "mapfre.tentativas": _item(
        "mapfre",
        "tecnico",
        "Tentativas esgotadas",
        "O robô MAPFRE parou três vezes no meio do preparo.",
        "Verifique se o serviço do robô MAPFRE está rodando antes de preparar de novo.",
    ),
    "mapfre.status_mudou": _item(
        "mapfre",
        "tecnico",
        "Status mudou no envio",
        "O par mudou de situação durante o envio.",
        "Confira a caixa de Enviados e reconcilie.",
    ),
}
CATALOGO.update(CATALOGO_MAPFRE)

# robô Suhai (spec 027): chave suhai.<motivo>, como a MAPFRE
CATALOGO_SUHAI = {
    "suhai.sem_aceite": _item(
        "suhai",
        "bloqueio",
        "Sem aceite",
        "O pedido não tem aceite com a Ciência da Suhai.",
        "Solicite o aceite da Ciência da Suhai e prepare de novo.",
    ),
    "suhai.status_invalido": _item(
        "suhai",
        "bloqueio",
        "Status inválido",
        'O par saiu de "Pronto para envio".',
        "Confira a situação do par e prepare de novo se o cadastro estiver pronto.",
    ),
    "suhai.duplicado": _item(
        "suhai",
        "bloqueio",
        "Pedido duplicado",
        "O pedido está marcado como possível duplicado e ainda não foi revisado.",
        "Revise a duplicidade do pedido antes de preparar.",
    ),
    "suhai.config_incompleta": _item(
        "suhai",
        "tecnico",
        "Configuração incompleta",
        'Falta "como_conheceu" (só "Assessoria"), "assessoria_nome" ou "assessoria_email" na '
        "configuração da Suhai.",
        "Complete os valores fixos da Suhai (gestor) e prepare de novo.",
    ),
    "suhai.faltam_dados_socios": _item(
        "suhai",
        "dado",
        "Faltam dados do cadastro",
        "O pedido não tem os dados novos do cadastro (sócio responsável com nome, CPF e e-mail, "
        "data de fundação, retenção de INSS ou outra corretora na Suhai).",
        "Complete o pedido no CRM (editar pedido) e prepare de novo.",
    ),
    "suhai.outras_corretoras_demais": _item(
        "suhai",
        "dado",
        "Outras corretoras demais",
        "O pedido tem mais de 3 CNPJs de outras corretoras; o formulário da Suhai aceita 3.",
        "Deixe só os 3 CNPJs que importam no pedido e prepare de novo.",
    ),
    "suhai.celular_ausente": _item(
        "suhai",
        "dado",
        "Celular ausente",
        "Nem o WhatsApp nem o telefone do pedido têm 11 dígitos (DDD + celular); o formulário "
        "da Suhai exige celular.",
        "Corrija o celular da corretora no pedido e prepare de novo.",
    ),
    "suhai.numero_nao_numerico": _item(
        "suhai",
        "dado",
        "Número do endereço com letras",
        'O número do endereço tem letras (ex.: "S/N"); o formulário da Suhai só aceita números. '
        "O robô nunca inventa um número.",
        "Confira o número com a corretora; se não houver número, envie à mão pela prévia.",
    ),
    "suhai.digito_conta_x": _item(
        "suhai",
        "dado",
        "Dígito da conta não numérico",
        'O dígito da conta não é número (ex.: "X"); o formulário da Suhai só aceita números.',
        "Confira o dígito com a corretora; se for X, envie à mão.",
    ),
    "suhai.documento_ausente": _item(
        "suhai",
        "dado",
        "Documento ausente",
        "Falta o RG e o CPF do sócio responsável, o contrato social, ou a declaração do Simples "
        "(exigida para optante sediada na cidade de São Paulo).",
        "Peça o documento à corretora, aprove-o e prepare de novo.",
    ),
    "suhai.documento_alterado": _item(
        "suhai",
        "dado",
        "Documento alterado",
        "O arquivo de um documento não confere com o tamanho ou o SHA-256 registrados no CRM.",
        "Peça o documento de novo à corretora; não envie um arquivo que não confere.",
    ),
    "suhai.documento_invalido": _item(
        "suhai",
        "dado",
        "CNPJ ou CPF recusado",
        'O formulário da Suhai recusou um CNPJ ou CPF ("Invalid document ID").',
        "Confira o CNPJ da corretora, o CPF do sócio responsável e o CNPJ da seguradora que "
        "retém o INSS.",
    ),
    "suhai.banco_nao_listado": _item(
        "suhai",
        "dado",
        "Banco fora da lista",
        "O banco do pedido não está na lista de bancos do formulário da Suhai.",
        "Confira o banco com a corretora; se estiver certo, envie à mão.",
    ),
    "suhai.assessoria_nao_listada": _item(
        "suhai",
        "tecnico",
        "Assessoria fora da lista",
        "O nome da assessoria da configuração não está na lista do formulário da Suhai.",
        "Confira o nome exato (sem acento, caixa alta) na lista da Suhai e corrija a configuração.",
    ),
    "suhai.formulario_mudou": _item(
        "suhai",
        "tecnico",
        "Formulário mudou",
        "O formulário da Suhai mudou (campo, tipo, obrigatório, opção ou bandeira do telefone "
        "diferente do esperado).",
        "Rode o canário e peça a revisão do robô antes de preparar de novo.",
    ),
    "suhai.campo_nao_apareceu": _item(
        "suhai",
        "tecnico",
        "Campo não apareceu",
        "Um campo condicional do formulário não apareceu a tempo (em 3 tentativas).",
        "Prepare de novo em alguns minutos; se repetir, rode o canário.",
    ),
    "suhai.dados_mudaram": _item(
        "suhai",
        "tecnico",
        "Dados mudaram",
        "O pedido mudou enquanto o robô preenchia o formulário.",
        "Prepare de novo.",
    ),
    "suhai.upload_falhou": _item(
        "suhai",
        "tecnico",
        "Anexo não subiu",
        "Um anexo não apareceu na lista do campo do formulário; nada foi enviado. Os arquivos "
        "que já subiram ficam órfãos no Pipefy.",
        "Aprove de novo em alguns minutos ou envie à mão pela prévia.",
    ),
    "suhai.valor_divergente": _item(
        "suhai",
        "tecnico",
        "Valor divergente",
        "O que o formulário ia enviar não confere com a prévia aprovada; o robô barrou o envio.",
        "Prepare de novo; se repetir, peça a revisão do robô.",
    ),
    "suhai.captcha_desafio": _item(
        "suhai",
        "tecnico",
        "Captcha pediu desafio",
        "O hCaptcha da Suhai abriu um desafio no envio. O robô nunca resolve captcha: nada foi "
        "enviado.",
        "Envie à mão pela prévia (mesma ordem da página) e registre o envio manual com observação.",
    ),
    "suhai.captcha_sem_resposta": _item(
        "suhai",
        "tecnico",
        "Captcha sem resposta",
        "O formulário não enviou nem pediu desafio em 30 s depois do clique. Nada foi enviado.",
        "Envie à mão pela prévia e registre o envio manual com observação.",
    ),
    "suhai.envio_sem_confirmacao": _item(
        "suhai",
        "tecnico",
        "Envio sem confirmação",
        "O envio saiu, mas o formulário da Suhai não confirmou a tempo.",
        "Confira com a Suhai se o cadastro chegou e reconcilie. O robô nunca reenvia.",
    ),
    "suhai.envio_recusado": _item(
        "suhai",
        "dado",
        "Envio recusado",
        "O formulário da Suhai respondeu com erro ao envio.",
        "Confira com a Suhai se o cadastro chegou e reconcilie. O robô nunca reenvia.",
    ),
    "suhai.site_fora": _item(
        "suhai",
        "tecnico",
        "Site fora",
        "O formulário da Suhai não abriu ou não respondeu (em 3 tentativas).",
        "Prepare de novo em alguns minutos.",
    ),
    "suhai.timeout": _item(
        "suhai",
        "tecnico",
        "Site lento",
        "O formulário da Suhai demorou demais para responder.",
        "Prepare de novo em alguns minutos.",
    ),
    "suhai.seletor": _item(
        "suhai",
        "tecnico",
        "Campo não encontrado",
        "Um campo que o robô usa não apareceu no formulário da Suhai.",
        "Rode o canário e peça a revisão do robô.",
    ),
    "suhai.tela": _item(
        "suhai",
        "tecnico",
        "Falha na página",
        "O robô parou numa situação não prevista do formulário.",
        "Prepare de novo; se repetir, envie à mão pela prévia.",
    ),
    "suhai.hash_divergente": _item(
        "suhai",
        "bloqueio",
        "Hash divergente",
        "Os dados mudaram depois da prévia aprovada.",
        "Prepare de novo e aprove a nova prévia.",
    ),
    "suhai.previa_expirada": _item(
        "suhai",
        "bloqueio",
        "Prévia expirada",
        "A prévia passou de 24 h.",
        "Prepare de novo e aprove a nova prévia.",
    ),
    "suhai.envio_real_desligado": _item(
        "suhai",
        "bloqueio",
        "Envio real desligado",
        "O envio real da Suhai está desligado.",
        "Confira com o gestor se o envio real está autorizado.",
    ),
    "suhai.canario_falhou": _item(
        "suhai",
        "bloqueio",
        "Canário falhou",
        "A verificação diária do formulário da Suhai falhou.",
        "Siga pelo envio manual até o canário voltar.",
    ),
    "suhai.sem_aceite_seguradora": _item(
        "suhai",
        "bloqueio",
        "Sem aceite",
        "O pedido não tem aceite com a Ciência da Suhai.",
        "Solicite o aceite da Ciência da Suhai.",
    ),
    "suhai.transicao_invalida": _item(
        "suhai",
        "bloqueio",
        "Transição inválida",
        'O par saiu de "Pronto para envio".',
        "Confira a situação do par.",
    ),
    "suhai.lease_vencida": _item(
        "suhai",
        "tecnico",
        "Robô parou no meio",
        "O robô Suhai parou no meio da execução, antes de enviar.",
        "Verifique se o serviço do robô Suhai está rodando e aprove de novo.",
    ),
    "suhai.lease_perdida": _item(
        "suhai",
        "tecnico",
        "Robô perdeu a vez",
        "Outro processo assumiu a execução antes do envio; nada foi enviado.",
        "Verifique se há dois serviços do robô Suhai rodando.",
    ),
    "suhai.barreira_falhou": _item(
        "suhai",
        "tecnico",
        "Barreira falhou",
        "O banco não registrou a intenção de envio, ou a conferência do envio falhou; o robô"
        " barrou o envio.",
        "Aprove de novo em alguns minutos; se repetir, peça a revisão do robô.",
    ),
    "suhai.requisicao_inesperada": _item(
        "suhai",
        "tecnico",
        "Envio por caminho inesperado",
        "A página tentou gravar dados por um endereço ou operação que o robô não conhece; o robô"
        " barrou e nada foi enviado.",
        "Siga pelo envio manual e peça a revisão do robô (o formulário pode ter mudado).",
    ),
    "suhai.tentativas": _item(
        "suhai",
        "tecnico",
        "Tentativas esgotadas",
        "O robô Suhai parou três vezes no meio do preparo.",
        "Verifique se o serviço do robô Suhai está rodando antes de preparar de novo.",
    ),
    "suhai.erro_pos_clique": _item(
        "suhai",
        "tecnico",
        "Erro depois do envio",
        "O robô falhou depois de liberar o envio.",
        "Confira com a Suhai se o cadastro chegou e reconcilie. O robô nunca reenvia.",
    ),
}
CATALOGO.update(CATALOGO_SUHAI)

# robô Bradesco de cadastro (spec 028): chave bradesco_cadastro.<motivo>, sem IA
CATALOGO_BRADESCO_CADASTRO = {
    "bradesco_cadastro.ja_cadastrado": _item(
        "bradesco_cadastro",
        "bloqueio",
        "Já cadastrado no Bradesco",
        "O site do Bradesco diz que o CNPJ já possui cadastro; o robô parou no passo 2 sem "
        "preencher nada.",
        "Confira o cadastro existente com o Bradesco antes de qualquer novo envio.",
    ),
    "bradesco_cadastro.cadastro_em_andamento": _item(
        "bradesco_cadastro",
        "bloqueio",
        "Cadastro em andamento no Bradesco",
        "O site do Bradesco diz que o CNPJ tem um cadastro em andamento; o robô parou no passo 2.",
        "Acompanhe o processo existente (acompanhamento do Bradesco, pela equipe) antes de "
        "enviar outro.",
    ),
    "bradesco_cadastro.consulta_doc_inconclusiva": _item(
        "bradesco_cadastro",
        "tecnico",
        "Consulta do CNPJ inconclusiva",
        "O site do Bradesco respondeu que não localizou cadastro, mas não abriu a lista de "
        "sucursais; o robô não conclui se o CNPJ está livre.",
        "Confira o CNPJ no site do Bradesco à mão e prepare de novo.",
    ),
    "bradesco_cadastro.filial_nao_suportada": _item(
        "bradesco_cadastro",
        "dado",
        "CNPJ de filial",
        "O CNPJ do pedido não é de matriz (0001); o robô só cadastra matriz.",
        "Confira o CNPJ com a corretora; filial vai à mão.",
    ),
    "bradesco_cadastro.receita_nao_localizada": _item(
        "bradesco_cadastro",
        "dado",
        "Receita não localizou o CNPJ",
        "O site do Bradesco não achou o CNPJ ativo na Receita (falha na autenticação de dados), "
        "em 2 tentativas.",
        "Confira o CNPJ e a situação na Receita e prepare de novo.",
    ),
    "bradesco_cadastro.socio_cpf_nao_localizado": _item(
        "bradesco_cadastro",
        "dado",
        "Receita não localizou o CPF do sócio",
        'O site do Bradesco consultou o CPF do sócio na Receita e recebeu "CPF/CNPJ não '
        'localizado na SRF"; sem isso o site não libera o resto do sócio.',
        "Confira o CPF do sócio no pedido (dígito trocado é o mais comum) e prepare de novo.",
    ),
    "bradesco_cadastro.susep_invalida": _item(
        "bradesco_cadastro",
        "dado",
        "SUSEP inválida",
        "O site do Bradesco diz que a SUSEP da corretora não está ativa.",
        "Confira a SUSEP da corretora antes de preparar de novo.",
    ),
    "bradesco_cadastro.susep_socio_invalida": _item(
        "bradesco_cadastro",
        "dado",
        "SUSEP do sócio inválida",
        "O site do Bradesco recusou a SUSEP ligada ao CPF do sócio (não é a SUSEP da corretora).",
        "Confira o CPF e a SUSEP do sócio no pedido e prepare de novo.",
    ),
    "bradesco_cadastro.susep_indisponivel": _item(
        "bradesco_cadastro",
        "tecnico",
        "Consulta SUSEP fora",
        "A consulta SUSEP do site do Bradesco estava indisponível (em 3 tentativas).",
        "Prepare de novo mais tarde.",
    ),
    "bradesco_cadastro.susep_consulta_lenta": _item(
        "bradesco_cadastro",
        "tecnico",
        "Consulta SUSEP lenta",
        "O formulário não trouxe a SUSEP da corretora nem depois de recarregar a consulta (em 3 "
        "tentativas).",
        "Prepare de novo mais tarde; se repetir, confira a SUSEP.",
    ),
    "bradesco_cadastro.susep_divergente": _item(
        "bradesco_cadastro",
        "dado",
        "SUSEP diferente",
        "A SUSEP que o site do Bradesco trouxe é diferente da SUSEP do pedido.",
        "Confira a SUSEP com a corretora e corrija o pedido.",
    ),
    "bradesco_cadastro.ramo_susep_vazio": _item(
        "bradesco_cadastro",
        "dado",
        "Ramo SUSEP vazio",
        "A consulta SUSEP do site não marcou o ramo (V ou T) da corretora.",
        "Confira a SUSEP da corretora; se estiver certa, envie à mão.",
    ),
    "bradesco_cadastro.limite_consultas": _item(
        "bradesco_cadastro",
        "tecnico",
        "Limite de consultas",
        "O site do Bradesco recusou por excesso de consultas (HTTP 429).",
        "Espere e prepare de novo mais tarde.",
    ),
    "bradesco_cadastro.servico_indisponivel": _item(
        "bradesco_cadastro",
        "tecnico",
        "Serviço indisponível",
        "O site do Bradesco respondeu que o serviço está indisponível (HTTP 504), em 3 tentativas.",
        "Prepare de novo mais tarde.",
    ),
    "bradesco_cadastro.sucursal_nao_encontrada": _item(
        "bradesco_cadastro",
        "tecnico",
        "Sucursal não encontrada",
        "A sucursal da configuração não apareceu (ou apareceu mais de uma vez) na lista do site.",
        "Confira os valores fixos da sucursal e rode o canário.",
    ),
    "bradesco_cadastro.razao_social_longa": _item(
        "bradesco_cadastro",
        "dado",
        "Razão social longa",
        "A razão social, sem acentos e caracteres especiais, passa de 40 caracteres mesmo "
        "abreviada (limite do site).",
        "Abrevie a razão social com a corretora e envie à mão, ou corrija o pedido.",
    ),
    "bradesco_cadastro.formato_invalido": _item(
        "bradesco_cadastro",
        "dado",
        "Campo fora do formato",
        "O Bradesco exige um formato específico para o campo.",
        "Corrija o campo no pedido e prepare de novo.",
    ),
    "bradesco_cadastro.celular_ausente": _item(
        "bradesco_cadastro",
        "dado",
        "Celular ausente",
        "Nem o WhatsApp nem o telefone do pedido têm 11 dígitos; o site exige celular.",
        "Corrija o celular da corretora e prepare de novo.",
    ),
    "bradesco_cadastro.cep_invalido": _item(
        "bradesco_cadastro",
        "dado",
        "CEP inválido",
        "O site do Bradesco recusou o CEP (da empresa ou de um sócio).",
        "Confira o CEP e prepare de novo.",
    ),
    "bradesco_cadastro.cep_divergente": _item(
        "bradesco_cadastro",
        "dado",
        "CEP de outra cidade",
        "A cidade ou a UF que o site trouxe pelo CEP é diferente da do pedido.",
        "Confira o CEP, a cidade e a UF e prepare de novo.",
    ),
    "bradesco_cadastro.endereco_divergente": _item(
        "bradesco_cadastro",
        "dado",
        "Endereço divergente",
        "O logradouro ou o bairro preenchido pelo CEP no site difere do endereço do pedido.",
        "Confira o CEP, o logradouro e o bairro da empresa ou do sócio e prepare de novo.",
    ),
    "bradesco_cadastro.capital_ausente": _item(
        "bradesco_cadastro",
        "dado",
        "Capital social ausente",
        "O pedido não tem capital social (dado da Receita, spec 026).",
        "Preencha o capital social no pedido e prepare de novo.",
    ),
    "bradesco_cadastro.capital_diferente_das_quotas": _item(
        "bradesco_cadastro",
        "dado",
        "Quotas diferentes do capital",
        "A soma das quotas dos sócios não bate com o capital social.",
        "Corrija as quotas ou o capital no pedido e prepare de novo.",
    ),
    "bradesco_cadastro.faltam_dados_socios": _item(
        "bradesco_cadastro",
        "dado",
        "Faltam dados",
        "Faltam sócios ou dados obrigatórios do pedido ou de um sócio.",
        "Complete o pedido no CRM e prepare de novo.",
    ),
    "bradesco_cadastro.composicao_societaria_invalida": _item(
        "bradesco_cadastro",
        "dado",
        "Composição não aceita",
        "A composição de sócios não é aceita pelo site: 1 com SUSEP (e outros sem), ou 1 "
        "responsável técnico e 1 ou mais sem SUSEP.",
        "Corrija os tipos dos sócios no pedido e prepare de novo.",
    ),
    "bradesco_cadastro.socio_susep_ausente": _item(
        "bradesco_cadastro",
        "dado",
        "SUSEP do sócio ausente",
        "Um sócio com SUSEP ou responsável técnico não tem SUSEP de 9 dígitos.",
        "Preencha a SUSEP do sócio e prepare de novo.",
    ),
    "bradesco_cadastro.socio_susep_divergente": _item(
        "bradesco_cadastro",
        "dado",
        "SUSEP do sócio diferente",
        "A SUSEP que o site trouxe pelo CPF do sócio é diferente da do pedido.",
        "Confira a SUSEP do sócio e corrija o pedido.",
    ),
    "bradesco_cadastro.socios_demais": _item(
        "bradesco_cadastro",
        "dado",
        "Sócios demais",
        "O pedido tem mais de 14 sócios; o robô fotografa no máximo 14 (limite de 20 prints).",
        "Envie à mão.",
    ),
    "bradesco_cadastro.proposta_vazia": _item(
        "bradesco_cadastro",
        "dado",
        "Proposta de atuação vazia",
        "Nenhum foco do pedido corresponde a um produto do Bradesco (tabela proposta_por_foco).",
        "Confira o foco do pedido ou a tabela da configuração.",
    ),
    "bradesco_cadastro.banco_ambiguo": _item(
        "bradesco_cadastro",
        "dado",
        "Banco ambíguo",
        "O banco do pedido não existe ou aparece repetido na lista do site sem rótulo em "
        "bancos_duplicados.",
        "Confira o banco; para código repetido, ajuste bancos_duplicados na configuração.",
    ),
    "bradesco_cadastro.agencia_digito_ausente": _item(
        "bradesco_cadastro",
        "dado",
        "Dígito da agência ausente",
        "Para os bancos 001, 237 e 041 o site exige o dígito da agência, e o pedido não tem.",
        "Preencha o dígito da agência no pedido e prepare de novo.",
    ),
    "bradesco_cadastro.aliquota_iss_sem_codigo": _item(
        "bradesco_cadastro",
        "dado",
        "Alíquota de ISS sem código",
        "A alíquota de ISS do pedido não está na lista do site.",
        "Confira a alíquota com a corretora.",
    ),
    "bradesco_cadastro.documento_ausente": _item(
        "bradesco_cadastro",
        "dado",
        "Documento ausente",
        "Falta um documento obrigatório (cartão CNPJ, contrato social, habilitação SUSEP, "
        "inscrição municipal ou RG/SUSEP de um sócio).",
        "Peça o documento à corretora, aprove-o e prepare de novo.",
    ),
    "bradesco_cadastro.documento_alterado": _item(
        "bradesco_cadastro",
        "dado",
        "Documento alterado",
        "O arquivo de um documento não confere com o tamanho ou o SHA-256 registrados no CRM.",
        "Peça o documento de novo à corretora.",
    ),
    "bradesco_cadastro.documento_ilegivel": _item(
        "bradesco_cadastro",
        "dado",
        "Documento ilegível",
        "Um documento não é PDF/PNG/JPG legível ou não pôde ser juntado.",
        "Peça o documento de novo à corretora.",
    ),
    "bradesco_cadastro.anexo_grande": _item(
        "bradesco_cadastro",
        "dado",
        "Anexo grande demais",
        "Um anexo passa do limite do site (2 MB; contrato social 10 MB). O robô não comprime.",
        "Peça um arquivo menor à corretora.",
    ),
    "bradesco_cadastro.config_incompleta": _item(
        "bradesco_cadastro",
        "tecnico",
        "Configuração incompleta",
        "Falta uma chave de valores fixos do Bradesco (sucursal ou proposta_por_foco).",
        "Complete a configuração do Bradesco (gestor).",
    ),
    "bradesco_cadastro.trava_rede": _item(
        "bradesco_cadastro",
        "tecnico",
        "Trava de rede",
        "A página tentou uma chamada que o robô não permite nesta etapa (sinal de mudança no "
        "site ou de bug). Nada foi salvo.",
        "Rode o canário e peça a revisão do robô.",
    ),
    "bradesco_cadastro.botao_inesperado": _item(
        "bradesco_cadastro",
        "tecnico",
        "Botão inesperado",
        "Um botão não tinha o texto esperado (Avançar, Validar ou Salvar); o robô não clicou.",
        "Rode o canário e peça a revisão do robô.",
    ),
    "bradesco_cadastro.anexo_recusado": _item(
        "bradesco_cadastro",
        "tecnico",
        "Anexo recusado",
        "Um anexo não subiu (sem resposta 200 do site); os que já subiram ficam órfãos, sem "
        "cadastro.",
        "Aprove de novo em alguns minutos ou envie à mão.",
    ),
    "bradesco_cadastro.validacao_recusada": _item(
        "bradesco_cadastro",
        "dado",
        "Validação recusada",
        "O site recusou o formulário no Validar (modal de erro); nada foi enviado.",
        "Confira os dados do pedido e prepare de novo.",
    ),
    "bradesco_cadastro.envio_sem_confirmacao": _item(
        "bradesco_cadastro",
        "tecnico",
        "Envio sem confirmação",
        "O Salvar saiu, mas o site não confirmou o protocolo a tempo.",
        "Confira com o Bradesco (sondagem e e-mail da corretora) e reconcilie. O robô nunca "
        "reenvia.",
    ),
    "bradesco_cadastro.timeout": _item(
        "bradesco_cadastro",
        "tecnico",
        "Site lento",
        "O site do Bradesco demorou demais para responder (em 3 tentativas).",
        "Prepare de novo em alguns minutos.",
    ),
    "bradesco_cadastro.site_fora": _item(
        "bradesco_cadastro",
        "tecnico",
        "Site fora",
        "O site do Bradesco não abriu ou não respondeu (em 3 tentativas).",
        "Prepare de novo em alguns minutos.",
    ),
    "bradesco_cadastro.dados_mudaram": _item(
        "bradesco_cadastro",
        "tecnico",
        "Dados mudaram",
        "O pedido mudou enquanto o robô preenchia o site.",
        "Prepare de novo.",
    ),
    "bradesco_cadastro.seletor": _item(
        "bradesco_cadastro",
        "tecnico",
        "Campo não encontrado",
        "Um campo que o robô usa não apareceu no site do Bradesco.",
        "Rode o canário e peça a revisão do robô.",
    ),
    "bradesco_cadastro.tela": _item(
        "bradesco_cadastro",
        "tecnico",
        "Falha na página",
        "O robô parou numa situação não prevista do site.",
        "Prepare de novo; se repetir, envie à mão.",
    ),
    "bradesco_cadastro.sem_aceite": _item(
        "bradesco_cadastro",
        "bloqueio",
        "Sem aceite",
        "O pedido não tem aceite com a Ciência do Bradesco.",
        "Solicite o aceite com a Ciência do Bradesco.",
    ),
    "bradesco_cadastro.status_invalido": _item(
        "bradesco_cadastro",
        "bloqueio",
        "Status inválido",
        'O par saiu de "Pronto para envio".',
        "Confira a situação do par.",
    ),
    "bradesco_cadastro.duplicado": _item(
        "bradesco_cadastro",
        "bloqueio",
        "Pedido duplicado",
        "O pedido está marcado como possível duplicado e ainda não foi revisado.",
        "Revise a duplicidade antes de preparar.",
    ),
    "bradesco_cadastro.canario_falhou": _item(
        "bradesco_cadastro",
        "bloqueio",
        "Canário falhou",
        "A verificação diária do site do Bradesco falhou (página, JSONs ou contrato do bundle).",
        "Siga pelo envio manual até o canário voltar.",
    ),
    "bradesco_cadastro.hash_divergente": _item(
        "bradesco_cadastro",
        "bloqueio",
        "Hash divergente",
        "Os dados mudaram depois da prévia aprovada.",
        "Prepare de novo e aprove a nova prévia.",
    ),
    "bradesco_cadastro.previa_expirada": _item(
        "bradesco_cadastro",
        "bloqueio",
        "Prévia expirada",
        "A prévia passou de 24 h.",
        "Prepare de novo e aprove a nova prévia.",
    ),
    "bradesco_cadastro.envio_real_desligado": _item(
        "bradesco_cadastro",
        "bloqueio",
        "Envio real desligado",
        "O envio real do Bradesco está desligado.",
        "Confira com o gestor se o envio real está autorizado.",
    ),
    "bradesco_cadastro.sem_aceite_seguradora": _item(
        "bradesco_cadastro",
        "bloqueio",
        "Sem aceite",
        "O pedido não tem aceite com a Ciência do Bradesco.",
        "Solicite o aceite com a Ciência do Bradesco.",
    ),
    "bradesco_cadastro.transicao_invalida": _item(
        "bradesco_cadastro",
        "bloqueio",
        "Transição inválida",
        'O par saiu de "Pronto para envio".',
        "Confira a situação do par.",
    ),
    "bradesco_cadastro.execucao_em_andamento": _item(
        "bradesco_cadastro",
        "bloqueio",
        "Envio em andamento",
        "Já há um envio em andamento ou sem reconciliar neste par.",
        "Espere o envio terminar ou reconcilie.",
    ),
    "bradesco_cadastro.lease_vencida": _item(
        "bradesco_cadastro",
        "tecnico",
        "Robô parou no meio",
        "O robô Bradesco (cadastro) parou no meio da execução, antes de salvar.",
        "Verifique o serviço crm-robo-bradesco-cadastro e aprove de novo.",
    ),
    "bradesco_cadastro.lease_perdida": _item(
        "bradesco_cadastro",
        "tecnico",
        "Robô perdeu a vez",
        "Outro processo assumiu a execução antes do envio; nada foi enviado.",
        "Verifique se há dois serviços do robô rodando.",
    ),
    "bradesco_cadastro.barreira_falhou": _item(
        "bradesco_cadastro",
        "tecnico",
        "Barreira falhou",
        "O banco não registrou a intenção de envio; o robô não clicou em Salvar.",
        "Aprove de novo em alguns minutos.",
    ),
    "bradesco_cadastro.tentativas": _item(
        "bradesco_cadastro",
        "tecnico",
        "Tentativas esgotadas",
        "O robô parou três vezes no meio do preparo.",
        "Verifique o serviço do robô antes de preparar de novo.",
    ),
    "bradesco_cadastro.erro_pos_clique": _item(
        "bradesco_cadastro",
        "tecnico",
        "Erro depois do envio",
        "O robô falhou depois de gravar a intenção de salvar.",
        "Confira com o Bradesco e reconcilie. O robô nunca reenvia.",
    ),
    "bradesco_cadastro.status_mudou": _item(
        "bradesco_cadastro",
        "tecnico",
        "Par mudou durante o envio",
        "O Salvar saiu, mas o status do par mudou durante o envio; o protocolo lido está no "
        "diagnóstico.",
        "Confira com o Bradesco e reconcilie com o protocolo. O robô nunca reenvia.",
    ),
    "bradesco_cadastro.sondagem_livre": _item(
        "bradesco_cadastro",
        "dado",
        "Cadastro não aparece mais",
        "A sondagem não vê mais o cadastro em andamento: protocolo encerrado, cancelado ou "
        "expirado.",
        "Confira no acompanhamento do Bradesco (a equipe resolve o captcha) e decida o par.",
    ),
}
CATALOGO.update(CATALOGO_BRADESCO_CADASTRO)

# Zurich: a prévia é documental, sem navegação/envio ao portal (spec 036).
ORIENTACOES_ZURICH: tuple[tuple[str, Tipo, str, str, str], ...] = (
    (
        "dados_invalidos",
        "dado",
        "Configuração ou documentos incompletos",
        "O preparo documental não encontrou os dados e anexos exigidos para a Zurich.",
        "Confira pedido, três anexos e valores_fixos.zurich; prepare de novo.",
    ),
    (
        "extracao_indisponivel",
        "tecnico",
        "Leitura documental indisponível",
        "Não foi possível extrair evidências dos anexos. Nenhum cadastro foi enviado.",
        "Confira orçamento, configuração da IA e legibilidade dos documentos.",
    ),
    (
        "validacao_documental",
        "dado",
        "Documentos precisam de revisão",
        "Há campos ausentes, divergentes ou sem evidência suficiente nos documentos.",
        "Confira códigos e campos do diagnóstico; corrija a origem e prepare de novo.",
    ),
    (
        "dados_mudaram",
        "bloqueio",
        "Dados alterados durante o preparo",
        "O pedido ou sua configuração mudou enquanto os documentos eram conferidos.",
        "Prepare uma nova prévia com os dados atuais.",
    ),
    (
        "canario_falhou",
        "bloqueio",
        "Teste diário das regras falhou",
        "A conferência de documentos errou no cadastro fictício do teste diário.",
        "Não prepare de novo até o teste diário passar; avise quem cuida do robô.",
    ),
    (
        "homologacao_zurich_pendente",
        "bloqueio",
        "Envio Zurich em homologação",
        "A prévia é documental. O envio ao portal ainda não foi homologado.",
        "Aguarde homologação com corretora autorizada; não remova a trava do banco.",
    ),
)
CATALOGO.update(
    {
        f"zurich.{codigo}": _item("zurich", tipo, titulo, descricao, correcao)
        for codigo, tipo, titulo, descricao, correcao in ORIENTACOES_ZURICH
    }
)


CATALOGO.update(
    {
        "metlife.dados_pendentes": _item(
            "metlife",
            "dado",
            "Dados MetLife pendentes",
            "O preparo encontrou campos específicos em aberto.",
            "Abra os dados MetLife do pedido e complete as declarações sem presumir respostas.",
        ),
        "metlife.contexto_invalido": _item(
            "metlife",
            "bloqueio",
            "Contexto alterado",
            "O pedido não permite o preparo MetLife.",
            "Confira aceite, duplicidade e status do pedido.",
        ),
        "metlife.falha_tecnica": _item(
            "metlife",
            "tecnico",
            "Ação MetLife interrompida",
            "O worker não concluiu uma ação local.",
            "Confira a fila e os arquivos antes de solicitar novamente.",
        ),
        "homologacao_metlife_pendente": _item(
            "metlife",
            "bloqueio",
            "Homologação pendente",
            "A geração, envio e consulta no portal não foram homologados.",
            "Conclua a homologação autorizada antes de liberar o acesso à seguradora.",
        ),
    }
)

# Youse: um formulário único que cria o cadastro, e os documentos depois (spec 038).
ORIENTACOES_YOUSE: tuple[tuple[str, Tipo, str, str, str], ...] = (
    (
        "sem_relacionamento",
        "dado",
        "Falta a declaração de relacionamento",
        "A corretora não respondeu se tem relacionamento com funcionário da Youse ou da CNP. "
        "O robô nunca supõe a resposta.",
        'Responda em "Perguntas do cadastro", na página do pedido, ou mande o link para a '
        "corretora completar.",
    ),
    (
        "faltam_dados",
        "dado",
        "Faltam dados no pedido",
        "O pedido não tem todos os dados que a Youse exige. O diagnóstico lista os campos.",
        "Complete os campos listados na página do pedido e prepare de novo.",
    ),
    (
        "digito_conta_x",
        "dado",
        "Dígito que a Youse não aceita",
        "O dígito da agência ou da conta não é um número, e a Youse só aceita números.",
        "Confirme o dígito com a corretora. Se for mesmo letra, faça o cadastro à mão.",
    ),
    (
        "conta_fora_do_formato",
        "dado",
        "Agência ou conta fora do formato",
        "A Youse aceita agência de até 4 números e conta de até 20.",
        "Corrija agência e conta nos dados bancários do pedido.",
    ),
    (
        "caixa_operacao",
        "dado",
        "Conta da Caixa",
        "A Youse pede a operação da conta da Caixa (corrente ou poupança) e o pedido não "
        "guarda isso.",
        "Faça este cadastro à mão ou peça uma conta de outro banco.",
    ),
    (
        "banco_nao_listado",
        "dado",
        "Banco fora da lista da Youse",
        "O banco do pedido não aparece na lista do portal da Youse.",
        "Confira o código do banco ou peça outra conta à corretora.",
    ),
    (
        "aliquota_fora_da_faixa",
        "dado",
        "Alíquota do Simples fora da faixa",
        "A Youse só aceita alíquota de 2% a 5% para empresa do Simples.",
        "Confirme a alíquota de ISS com a corretora e corrija o pedido.",
    ),
    (
        "susep_divergente",
        "dado",
        "Código SUSEP diferente",
        "O código SUSEP que a Youse mostra para este CNPJ não é o do pedido.",
        "Confira o registro da corretora na SUSEP e corrija o pedido.",
    ),
    (
        "cep_invalido",
        "dado",
        "CEP não encontrado",
        "A Youse não achou o endereço do CEP do pedido.",
        "Confira o CEP e corrija o endereço do pedido.",
    ),
    (
        "endereco_divergente",
        "dado",
        "Cidade ou UF diferente do CEP",
        "O CEP do pedido leva a outra cidade ou a outro estado na Youse.",
        "Corrija CEP, cidade e UF na página do pedido.",
    ),
    (
        "documento_ausente",
        "dado",
        "Falta documento",
        "A Youse exige cartão CNPJ, certificado SUSEP e contrato social.",
        "Anexe na página do pedido o documento que falta e prepare de novo.",
    ),
    (
        "documento_alterado",
        "dado",
        "Documento diferente do aprovado",
        "Um dos documentos mudou ou não abriu no armazenamento do CRM.",
        "Anexe o documento de novo. Se o cadastro já existe na Youse, envie o arquivo pelo "
        "portal dela.",
    ),
    (
        "ja_cadastrado",
        "dado",
        "CNPJ já cadastrado na Youse",
        "A Youse informou que este CNPJ já tem cadastro.",
        "Confira na vistoria se está com a nossa assessoria e acerte o status do pedido.",
    ),
    (
        "susep_suspensa",
        "dado",
        "Registro suspenso na SUSEP",
        "A Youse informou que o registro da corretora não está ativo na SUSEP.",
        "Peça à corretora que regularize o registro antes de tentar de novo.",
    ),
    (
        "susep_nao_encontrada",
        "dado",
        "CNPJ não encontrado na SUSEP",
        "A Youse não achou este CNPJ na base da SUSEP.",
        "Confira o CNPJ e o registro da corretora na SUSEP.",
    ),
    (
        "cadastro_negado",
        "dado",
        "Cadastro negado pela Youse",
        "A Youse já recusou o cadastro deste CNPJ.",
        "Fale com a Youse para saber o motivo. O robô não insiste.",
    ),
    (
        "susep_fora",
        "tecnico",
        "Consulta da SUSEP fora do ar",
        "A Youse não conseguiu consultar a SUSEP. Nada foi enviado.",
        "Prepare de novo mais tarde.",
    ),
    (
        "site_fora",
        "tecnico",
        "Portal da Youse fora do ar",
        "A página de cadastro da Youse respondeu com erro.",
        "Prepare de novo em alguns minutos.",
    ),
    (
        "navegador_fora",
        "tecnico",
        "Navegador da vistoria fechado",
        "O robô não conseguiu abrir uma aba no navegador da vistoria.",
        "Abra o navegador da vistoria, entre na Youse e prepare de novo.",
    ),
    (
        "timeout",
        "tecnico",
        "Portal da Youse demorou",
        "A página não respondeu no tempo esperado.",
        "Prepare de novo. Se repetir, confira o portal.",
    ),
    (
        "formulario_mudou",
        "tecnico",
        "Formulário da Youse mudou",
        "A página não mostrou os campos esperados ou não guardou o que o robô digitou.",
        "Avise o suporte com o print. O robô precisa de ajuste.",
    ),
    (
        "seletor",
        "tecnico",
        "Formulário da Youse mudou",
        "O robô não achou um campo da página.",
        "Avise o suporte com o print. O robô precisa de ajuste.",
    ),
    (
        "tela",
        "tecnico",
        "Falha na página",
        "O robô parou por um motivo que não reconheceu.",
        "Veja o print e prepare de novo. Se repetir, avise o suporte.",
    ),
    (
        "requisicao_inesperada",
        "tecnico",
        "Página com requisição fora da trava",
        "A página da Youse usa um recurso que escapa da trava de rede do robô. Nada foi "
        "preenchido.",
        "Avise o suporte. Até lá, faça o cadastro à mão.",
    ),
    (
        "tentativas",
        "tecnico",
        "Tentativas esgotadas",
        "O robô parou três vezes no meio do preparo.",
        "Verifique o serviço crm-robo-youse antes de preparar de novo.",
    ),
    (
        "lease_vencida",
        "tecnico",
        "Robô parou no meio",
        "O serviço parou durante a execução.",
        "Verifique o serviço crm-robo-youse e confira a situação do par.",
    ),
    (
        "lease_perdida",
        "tecnico",
        "Robô perdeu a vez",
        "Outro processo assumiu a execução.",
        "Verifique se há dois serviços da Youse rodando.",
    ),
    (
        "barreira_falhou",
        "tecnico",
        "Intenção não registrada",
        "O banco não registrou a intenção de envio. Nada foi enviado.",
        "Aprove de novo em alguns minutos.",
    ),
    (
        "valor_divergente",
        "tecnico",
        "Envio diferente da prévia",
        "A página ia enviar um valor diferente do aprovado. Nada foi enviado.",
        "Avise o suporte; não repita o envio.",
    ),
    (
        "sem_login",
        "bloqueio",
        "Entre no portal da Youse",
        "A sessão da Youse caiu no navegador da vistoria. O robô nunca digita senha.",
        "Entre no portal da Youse no navegador da vistoria e dispare de novo. Esta tentativa "
        "não contou.",
    ),
    (
        "termo_na_tela",
        "bloqueio",
        "Há termo desconhecido para aceitar",
        "O portal da Youse mostrou um termo diferente dos homologados (term e policy).",
        "Confira o print e faça o cadastro à mão, com a ciência da corretora.",
    ),
    (
        "sem_aceite",
        "bloqueio",
        "Sem aceite",
        "O pedido não tem aceite com a Ciência da Youse.",
        "Solicite o aceite com a Ciência da Youse.",
    ),
    (
        "sem_aceite_seguradora",
        "bloqueio",
        "Sem aceite",
        "O pedido não tem aceite com a Ciência da Youse.",
        "Solicite o aceite com a Ciência da Youse.",
    ),
    (
        "status_invalido",
        "bloqueio",
        'Par fora de "Pronto para envio"',
        "O par mudou de situação depois do disparo.",
        "Confira a situação do par.",
    ),
    (
        "transicao_invalida",
        "bloqueio",
        'Par fora de "Pronto para envio"',
        "O par mudou de situação depois da aprovação.",
        "Confira a situação do par.",
    ),
    (
        "duplicado",
        "bloqueio",
        "Pedido duplicado",
        "Este pedido repete outro da mesma corretora.",
        "Use o pedido original.",
    ),
    (
        "dados_mudaram",
        "bloqueio",
        "Dados alterados durante o preparo",
        "O pedido mudou enquanto o robô preenchia.",
        "Prepare uma nova prévia com os dados atuais.",
    ),
    (
        "hash_divergente",
        "bloqueio",
        "Prévia diferente da aprovada",
        "Pedido, documento, configuração ou página mudou depois da prévia. Nada foi enviado.",
        "Prepare e aprove uma nova prévia.",
    ),
    (
        "previa_expirada",
        "bloqueio",
        "Prévia vencida",
        "A prévia vale 24 horas.",
        "Prepare e aprove uma nova prévia.",
    ),
    (
        "envio_real_desligado",
        "bloqueio",
        "Envio real desligado",
        "O envio da Youse está desligado na configuração.",
        "O gestor liga em Cadastros, Configuração, Youse, depois de conferir uma prévia.",
    ),
    (
        "canario_falhou",
        "bloqueio",
        "Canário em falha",
        "O teste diário da página da Youse não passou.",
        "Espere o próximo teste ou avise o suporte.",
    ),
    (
        "robo_pausado",
        "bloqueio",
        "Robô pausado",
        "O robô da Youse está pausado.",
        "Retome o robô na tela de robôs.",
    ),
    (
        "execucao_em_andamento",
        "bloqueio",
        "Envio em andamento",
        "Já há um envio em andamento ou sem conferência neste par.",
        "Espere terminar ou reconcilie.",
    ),
    (
        "envio_sem_confirmacao",
        "tecnico",
        "Envio sem confirmação",
        "O cadastro saiu e a Youse não confirmou. O CNPJ não apareceu na lista dela.",
        "Confira em Corretoras, no portal da Youse, e reconcilie. O robô nunca reenvia.",
    ),
    (
        "envio_recusado",
        "tecnico",
        "Youse não confirmou o cadastro",
        "A Youse respondeu que não criou o cadastro, e o CNPJ não está na lista dela.",
        "Confira no portal da Youse e reconcilie. O robô nunca reenvia.",
    ),
    (
        "erro_pos_clique",
        "tecnico",
        "Erro depois do envio",
        "O robô falhou depois de registrar a intenção de envio.",
        "Confira no portal da Youse e reconcilie. O robô nunca reenvia.",
    ),
    (
        "status_mudou",
        "tecnico",
        "Par mudou durante o envio",
        "O cadastro foi criado, mas o par mudou de situação durante o envio.",
        "Confira no portal da Youse e reconcilie.",
    ),
    (
        "upload_falhou",
        "tecnico",
        "Cadastrada, faltam documentos",
        "O cadastro existe na Youse, mas algum documento não subiu.",
        "Dispare de novo: o robô só anexa o que falta e nunca cria outro cadastro.",
    ),
    (
        "faltam_documentos",
        "tecnico",
        "Cadastrada, faltam documentos",
        "O cadastro existe na Youse, mas algum documento não subiu.",
        "Dispare de novo: o robô só anexa o que falta e nunca cria outro cadastro.",
    ),
    (
        "documento_parcial",
        "tecnico",
        "Confira os documentos na Youse",
        "O cadastro existe e a Youse já tem arquivos que o robô não confirmou.",
        "Confira e complete os documentos no portal da Youse e depois reconcilie.",
    ),
)
CATALOGO.update(
    {
        f"youse.{codigo}": _item("youse", tipo, titulo, descricao, correcao)
        for codigo, tipo, titulo, descricao, correcao in ORIENTACOES_YOUSE
    }
)
