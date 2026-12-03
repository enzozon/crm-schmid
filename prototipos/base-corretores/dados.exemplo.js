// Dados FICTÍCIOS de demonstração (Spec 011 — Base de Corretores).
// Nunca coloque dados reais neste arquivo. Um dados.js local sobrescreve window.DADOS.
// CNPJs com dígito verificador INVÁLIDO de propósito: não coincidem com empresa real.
window.DADOS = {
  "_exemplo": true,
  "geradoEm": "2026-12-02T10:00:00",
  "seguradoras": [
    {
      "codigo": "bradesco",
      "nome": "Bradesco",
      "ordem": 1
    },
    {
      "codigo": "suhai",
      "nome": "Suhai",
      "ordem": 2
    },
    {
      "codigo": "ezze",
      "nome": "Ezze",
      "ordem": 3
    },
    {
      "codigo": "excelsior",
      "nome": "Excelsior",
      "ordem": 4
    },
    {
      "codigo": "justos",
      "nome": "Justos",
      "ordem": 5
    },
    {
      "codigo": "mapfre",
      "nome": "Mapfre",
      "ordem": 6
    },
    {
      "codigo": "pottencial",
      "nome": "Pottencial",
      "ordem": 7
    },
    {
      "codigo": "darwin",
      "nome": "Darwin",
      "ordem": 8
    },
    {
      "codigo": "sompo",
      "nome": "Sompo",
      "ordem": 9
    },
    {
      "codigo": "youse",
      "nome": "Youse",
      "ordem": 10
    },
    {
      "codigo": "zurich",
      "nome": "Zurich",
      "ordem": 11
    },
    {
      "codigo": "axa",
      "nome": "Axa",
      "ordem": 12
    },
    {
      "codigo": "metlife",
      "nome": "MetLife",
      "ordem": 13
    }
  ],
  "kpis": {
    "total": 62,
    "ativos": 46,
    "prospectos": 11,
    "verificadosPct": 52,
    "divergencias": 45,
    "inativasReceita": 5,
    "semContato": 5,
    "semCidade": 3,
    "visitasAtrasadas": 13,
    "filaAberta": 26
  },
  "corretores": [
    {
      "id": "c0000000-0000-4000-8000-000000000001",
      "nome": "ALVORADA CORRETORA DE SEGUROS LTDA",
      "nomeFantasia": "Alvorada Seguros",
      "cnpj": "10.101.237/0001-22",
      "susep": "202010000",
      "cidade": "Vitória",
      "bairro": "Jardim da Penha",
      "uf": "ES",
      "etapa": "ativo",
      "responsavel": "A distribuir",
      "situacaoReceita": "ATIVA",
      "susepSituacao": "ATIVO",
      "ultimaVisita": "2026-11-20",
      "proximaVisita": "2026-11-30",
      "contatos": [
        {
          "nome": "Fernanda Lemos",
          "telefone": "(27) 99100-1000",
          "email": "fernanda.lemos@corretora-exemplo.com.br"
        },
        {
          "nome": "Rodrigo Faria",
          "telefone": "(27) 99123-1053",
          "email": "rodrigo.faria@corretora-exemplo.com.br"
        }
      ],
      "interacoes": [
        {
          "em": "2026-11-24",
          "texto": "Contato por telefone para alinhar renovação de carteira Auto e cotação frota."
        }
      ],
      "vinculos": {
        "bradesco": {
          "planilha": "cadastrado",
          "verificado": "cadastrado",
          "fonte": "portal",
          "codigo": "BRA-44102",
          "verificadoEm": "2026-12-02"
        },
        "excelsior": {
          "planilha": "nao_aprovado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "mapfre": {
          "planilha": "cadastrado",
          "verificado": "outra_assessoria",
          "fonte": "csv",
          "codigo": "MAP-008741",
          "verificadoEm": "2026-12-02"
        },
        "darwin": {
          "planilha": "cadastrado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "sompo": {
          "planilha": "cadastrado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "youse": {
          "planilha": "nao_tem_interesse",
          "verificado": "nao_tem_interesse",
          "fonte": "portal",
          "codigo": null,
          "verificadoEm": "2026-12-02"
        },
        "axa": {
          "planilha": "em_processo",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "metlife": {
          "planilha": "nao_verificado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "zurich": {
          "planilha": "em_processo",
          "verificado": "cadastrado",
          "fonte": "portal",
          "codigo": "ZUR-91820",
          "verificadoEm": "2026-12-02"
        },
        "suhai": {
          "planilha": "cadastrado",
          "verificado": "cadastrado",
          "fonte": "portal",
          "codigo": "SUH-3319",
          "verificadoEm": "2026-12-02"
        },
        "ezze": {
          "planilha": "cadastrado",
          "verificado": "sem_cadastro",
          "fonte": "portal",
          "codigo": null,
          "verificadoEm": "2026-12-02"
        },
        "justos": {
          "planilha": "produtor",
          "verificado": "produtor",
          "fonte": "portal",
          "codigo": "JUS-7712",
          "verificadoEm": "2026-12-02"
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000002",
      "nome": "FAROL DO SUL SEGUROS E BENEFICIOS LTDA",
      "nomeFantasia": "Farol do Sul",
      "cnpj": "10.102.274/0001-55",
      "susep": "202017919",
      "cidade": "Vila Velha",
      "bairro": "Itapuã",
      "uf": "ES",
      "etapa": "ativo",
      "responsavel": "A distribuir",
      "situacaoReceita": "ATIVA",
      "susepSituacao": "ATIVO",
      "ultimaVisita": "2026-11-19",
      "proximaVisita": "2026-12-04",
      "contatos": [
        {
          "nome": "Gustavo Viana",
          "telefone": "(27) 99117-1097",
          "email": "gustavo.viana@corretora-exemplo.com.br"
        }
      ],
      "interacoes": [
        {
          "em": "2026-11-23",
          "texto": "Visita presencial no escritório; corretor interessado em ativar cadastro na Ezze e Suhai."
        },
        {
          "em": "2026-10-26",
          "texto": "Reunião rápida sobre produção mensal; pediu suporte para emissão residencial."
        }
      ],
      "vinculos": {
        "bradesco": {
          "planilha": "nao_tem_interesse",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "ezze": {
          "planilha": "filial",
          "verificado": "cadastrado",
          "fonte": "portal",
          "codigo": "EZZ-20851",
          "verificadoEm": "2026-12-02"
        },
        "excelsior": {
          "planilha": "outra_assessoria",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "justos": {
          "planilha": "nao_aprovado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "mapfre": {
          "planilha": "cadastrado",
          "verificado": "cadastrado",
          "fonte": "csv",
          "codigo": "MAP-10466",
          "verificadoEm": "2026-12-02"
        },
        "pottencial": {
          "planilha": "em_processo",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "youse": {
          "planilha": "produtor",
          "verificado": "produtor",
          "fonte": "portal",
          "codigo": "YOU-10494",
          "verificadoEm": "2026-12-02"
        },
        "axa": {
          "planilha": "cadastrado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "metlife": {
          "planilha": "filial",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000003",
      "nome": "PONTA DA PRAIA ADMINISTRADORA E CORRETORA DE SEGUROS LTDA",
      "nomeFantasia": "Ponta da Praia",
      "cnpj": "10.103.311/0001-40",
      "susep": "202025838",
      "cidade": "Serra",
      "bairro": "Parque Residencial Laranjeiras",
      "uf": "ES",
      "etapa": "ativo",
      "responsavel": "A distribuir",
      "situacaoReceita": "ATIVA",
      "susepSituacao": "ATIVO",
      "ultimaVisita": "2026-11-18",
      "proximaVisita": "2026-12-14",
      "contatos": [
        {
          "nome": "Juliana Pacheco",
          "telefone": "(27) 99134-1194",
          "email": "juliana.pacheco@corretora-exemplo.com.br"
        }
      ],
      "interacoes": [
        {
          "em": "2026-11-22",
          "texto": "Enviada tabela de comissionamento 2026 e kit de boas-vindas Bradesco/Zurich."
        },
        {
          "em": "2026-10-25",
          "texto": "Retorno via WhatsApp confirmando interesse em migrar produção de outra assessoria."
        },
        {
          "em": "2026-09-27",
          "texto": "Acompanhamento trimestral realizado; carteira ativa e com boa conversão em Auto."
        }
      ],
      "vinculos": {
        "bradesco": {
          "planilha": "produtor",
          "verificado": "produtor",
          "fonte": "portal",
          "codigo": "BRA-10462",
          "verificadoEm": "2026-12-02"
        },
        "suhai": {
          "planilha": "nao_tem_interesse",
          "verificado": "nao_tem_interesse",
          "fonte": "portal",
          "codigo": "SUH-10469",
          "verificadoEm": "2026-12-02"
        },
        "ezze": {
          "planilha": "cadastrado",
          "verificado": "cadastrado",
          "fonte": "portal",
          "codigo": "EZZ-10476",
          "verificadoEm": "2026-12-02"
        },
        "excelsior": {
          "planilha": "filial",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "pottencial": {
          "planilha": "cadastrado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "darwin": {
          "planilha": "em_processo",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "sompo": {
          "planilha": "sem_cadastro",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "youse": {
          "planilha": "cadastrado",
          "verificado": "cadastrado",
          "fonte": "portal",
          "codigo": "YOU-10525",
          "verificadoEm": "2026-12-02"
        },
        "metlife": {
          "planilha": "cadastrado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000004",
      "nome": "SERRA AZUL CORRETORA DE SEGUROS LTDA",
      "nomeFantasia": "Serra Azul Seguros",
      "cnpj": "10.104.348/0001-92",
      "susep": "202033757",
      "cidade": "Cariacica",
      "bairro": "Jardim América",
      "uf": "ES",
      "etapa": "ativo",
      "responsavel": "Marina Costa",
      "situacaoReceita": "ATIVA",
      "susepSituacao": "ATIVO",
      "ultimaVisita": "2026-11-17",
      "proximaVisita": "2026-12-15",
      "contatos": [
        {
          "nome": "Diego Moreira",
          "telefone": "(27) 99151-1291",
          "email": "diego.moreira@corretora-exemplo.com.br"
        },
        {
          "nome": "Cláudia Ribeiro",
          "telefone": "(27) 99174-1344",
          "email": null
        }
      ],
      "interacoes": [
        {
          "em": "2026-11-21",
          "texto": "Reunião rápida sobre produção mensal; pediu suporte para emissão residencial."
        },
        {
          "em": "2026-10-24",
          "texto": "Pendência de documentação SUSEP sinalizada; corretora vai encaminhar certidão atualizada."
        },
        {
          "em": "2026-09-26",
          "texto": "Tentativa de contato telefônico sem sucesso; recado deixado com recepção."
        },
        {
          "em": "2026-08-29",
          "texto": "Visita presencial no escritório; corretor interessado em ativar cadastro na Ezze e Suhai."
        }
      ],
      "vinculos": {
        "bradesco": {
          "planilha": "cadastrado",
          "verificado": "cadastrado",
          "fonte": "portal",
          "codigo": "BRA-10493",
          "verificadoEm": "2026-12-02"
        },
        "suhai": {
          "planilha": "produtor",
          "verificado": "produtor",
          "fonte": "portal",
          "codigo": "SUH-10500",
          "verificadoEm": "2026-12-02"
        },
        "ezze": {
          "planilha": "nao_tem_interesse",
          "verificado": "nao_tem_interesse",
          "fonte": "portal",
          "codigo": "EZZ-10507",
          "verificadoEm": "2026-12-02"
        },
        "justos": {
          "planilha": "filial",
          "verificado": "filial",
          "fonte": "portal",
          "codigo": "JUS-10521",
          "verificadoEm": "2026-12-02"
        },
        "mapfre": {
          "planilha": "outra_assessoria",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "sompo": {
          "planilha": "em_processo",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "youse": {
          "planilha": "sem_cadastro",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "axa": {
          "planilha": "produtor",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000005",
      "nome": "MAR AZUL CONSULTORIA E CORRETORA DE SEGUROS LTDA",
      "nomeFantasia": null,
      "cnpj": "10.105.385/0001-15",
      "susep": "202041676",
      "cidade": "Cachoeiro de Itapemirim",
      "bairro": "Independência",
      "uf": "ES",
      "etapa": "ativo",
      "responsavel": "Rafael Duarte",
      "situacaoReceita": "ATIVA",
      "susepSituacao": "ATIVO",
      "ultimaVisita": null,
      "proximaVisita": null,
      "contatos": [
        {
          "nome": "Aline Vasconcelos",
          "telefone": "(28) 99168-1388",
          "email": "aline.vasconcelos@corretora-exemplo.com.br"
        }
      ],
      "interacoes": [
        {
          "em": "2026-11-20",
          "texto": "Retorno via WhatsApp confirmando interesse em migrar produção de outra assessoria."
        }
      ],
      "vinculos": {
        "bradesco": {
          "planilha": "sem_cadastro",
          "verificado": "sem_cadastro",
          "fonte": "portal",
          "codigo": "BRA-10524",
          "verificadoEm": "2026-12-02"
        },
        "ezze": {
          "planilha": "produtor",
          "verificado": "produtor",
          "fonte": "portal",
          "codigo": "EZZ-10538",
          "verificadoEm": "2026-12-02"
        },
        "justos": {
          "planilha": "cadastrado",
          "verificado": "cadastrado",
          "fonte": "portal",
          "codigo": "JUS-10552",
          "verificadoEm": "2026-12-02"
        },
        "pottencial": {
          "planilha": "outra_assessoria",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "sompo": {
          "planilha": "cadastrado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "youse": {
          "planilha": "em_processo",
          "verificado": "em_processo",
          "fonte": "portal",
          "codigo": "YOU-10587",
          "verificadoEm": "2026-12-02"
        },
        "zurich": {
          "planilha": "sem_cadastro",
          "verificado": "sem_cadastro",
          "fonte": "portal",
          "codigo": "ZUR-10594",
          "verificadoEm": "2026-12-02"
        },
        "metlife": {
          "planilha": "produtor",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000006",
      "nome": "PEDRA BRANCA CORRETORA DE SEGUROS LTDA",
      "nomeFantasia": "Pedra Branca",
      "cnpj": "10.106.422/0001-18",
      "susep": "202049595",
      "cidade": "Linhares",
      "bairro": "Três Barras",
      "uf": "ES",
      "etapa": "ativo",
      "responsavel": "Camila Rocha",
      "situacaoReceita": "ATIVA",
      "susepSituacao": "ATIVO",
      "ultimaVisita": "2026-11-15",
      "proximaVisita": "2026-11-25",
      "contatos": [
        {
          "nome": "Marcelo Peçanha",
          "telefone": "(27) 99185-1485",
          "email": "marcelo.pecanha@corretora-exemplo.com.br"
        }
      ],
      "interacoes": [],
      "vinculos": {
        "bradesco": {
          "planilha": "em_processo",
          "verificado": "filial",
          "fonte": "portal",
          "codigo": "BRA-20945",
          "verificadoEm": "2026-12-02"
        },
        "suhai": {
          "planilha": "sem_cadastro",
          "verificado": "sem_cadastro",
          "fonte": "portal",
          "codigo": "SUH-10562",
          "verificadoEm": "2026-12-02"
        },
        "excelsior": {
          "planilha": "produtor",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "pottencial": {
          "planilha": "nao_verificado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "sompo": {
          "planilha": "nao_aprovado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "youse": {
          "planilha": "cadastrado",
          "verificado": "cadastrado",
          "fonte": "portal",
          "codigo": "YOU-10618",
          "verificadoEm": "2026-12-02"
        },
        "axa": {
          "planilha": "sem_cadastro",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "metlife": {
          "planilha": "nao_verificado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000007",
      "nome": "VALE VERDE SEGUROS E PREVIDENCIA LTDA",
      "nomeFantasia": "Vale Verde",
      "cnpj": "10.107.459/0001-52",
      "susep": "202057514",
      "cidade": "Colatina",
      "bairro": "Centro",
      "uf": "ES",
      "etapa": "ativo",
      "responsavel": "Lucas Peixoto",
      "situacaoReceita": "ATIVA",
      "susepSituacao": "ATIVO",
      "ultimaVisita": "2026-11-14",
      "proximaVisita": "2026-12-03",
      "contatos": [],
      "interacoes": [
        {
          "em": "2026-11-18",
          "texto": "Acompanhamento trimestral realizado; carteira ativa e com boa conversão em Auto."
        },
        {
          "em": "2026-10-21",
          "texto": "Contato por telefone para alinhar renovação de carteira Auto e cotação frota."
        },
        {
          "em": "2026-09-23",
          "texto": "Enviada tabela de comissionamento 2026 e kit de boas-vindas Bradesco/Zurich."
        }
      ],
      "vinculos": {
        "bradesco": {
          "planilha": "cadastrado",
          "verificado": "cadastrado",
          "fonte": "portal",
          "codigo": "BRA-10586",
          "verificadoEm": "2026-12-02"
        },
        "ezze": {
          "planilha": "sem_cadastro",
          "verificado": "sem_cadastro",
          "fonte": "portal",
          "codigo": "EZZ-10600",
          "verificadoEm": "2026-12-02"
        },
        "excelsior": {
          "planilha": "cadastrado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "justos": {
          "planilha": "produtor",
          "verificado": "produtor",
          "fonte": "portal",
          "codigo": "JUS-10614",
          "verificadoEm": "2026-12-02"
        },
        "darwin": {
          "planilha": "filial",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "sompo": {
          "planilha": "outra_assessoria",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "youse": {
          "planilha": "nao_aprovado",
          "verificado": "nao_aprovado",
          "fonte": "portal",
          "codigo": "YOU-10649",
          "verificadoEm": "2026-12-02"
        },
        "zurich": {
          "planilha": "cadastrado",
          "verificado": "cadastrado",
          "fonte": "portal",
          "codigo": "ZUR-10656",
          "verificadoEm": "2026-12-02"
        },
        "axa": {
          "planilha": "em_processo",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000008",
      "nome": "PORTO SEGURO DO LESTE CORRETORA DE SEGUROS LTDA",
      "nomeFantasia": "Porto Leste",
      "cnpj": "10.108.496/0001-85",
      "susep": "202065433",
      "cidade": "Guarapari",
      "bairro": "Praia do Morro",
      "uf": "ES",
      "etapa": "prospecto",
      "responsavel": "A distribuir",
      "situacaoReceita": "ATIVA",
      "susepSituacao": "ATIVO",
      "ultimaVisita": "2026-11-13",
      "proximaVisita": "2026-12-19",
      "contatos": [
        {
          "nome": "Rodrigo Faria",
          "telefone": "(27) 99219-1679",
          "email": "rodrigo.faria@corretora-exemplo.com.br"
        }
      ],
      "interacoes": [
        {
          "em": "2026-11-17",
          "texto": "Tentativa de contato telefônico sem sucesso; recado deixado com recepção."
        },
        {
          "em": "2026-10-20",
          "texto": "Visita presencial no escritório; corretor interessado em ativar cadastro na Ezze e Suhai."
        },
        {
          "em": "2026-09-22",
          "texto": "Reunião rápida sobre produção mensal; pediu suporte para emissão residencial."
        },
        {
          "em": "2026-08-25",
          "texto": "Pendência de documentação SUSEP sinalizada; corretora vai encaminhar certidão atualizada."
        }
      ],
      "vinculos": {
        "bradesco": {
          "planilha": "nao_aprovado",
          "verificado": "nao_aprovado",
          "fonte": "portal",
          "codigo": "BRA-10617",
          "verificadoEm": "2026-12-02"
        },
        "excelsior": {
          "planilha": "sem_cadastro",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "mapfre": {
          "planilha": "produtor",
          "verificado": "produtor",
          "fonte": "csv",
          "codigo": "MAP-10652",
          "verificadoEm": "2026-12-02"
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000009",
      "nome": "SOLAR CAPIXABA CORRETORA DE SEGUROS LTDA",
      "nomeFantasia": "Solar Capixaba",
      "cnpj": "10.109.533/0001-70",
      "susep": "202073352",
      "cidade": "São Mateus",
      "bairro": "Guriri",
      "uf": "ES",
      "etapa": "ativo",
      "responsavel": "A distribuir",
      "situacaoReceita": "ATIVA",
      "susepSituacao": "ATIVO",
      "ultimaVisita": "2026-11-12",
      "proximaVisita": "2026-12-20",
      "contatos": [
        {
          "nome": "Patrícia Sales",
          "telefone": "(27) 99236-1776",
          "email": "patricia.sales@corretora-exemplo.com.br"
        }
      ],
      "interacoes": [
        {
          "em": "2026-11-16",
          "texto": "Contato por telefone para alinhar renovação de carteira Auto e cotação frota."
        }
      ],
      "vinculos": {
        "bradesco": {
          "planilha": "outra_assessoria",
          "verificado": "outra_assessoria",
          "fonte": "portal",
          "codigo": "BRA-10648",
          "verificadoEm": "2026-12-02"
        },
        "excelsior": {
          "planilha": "nao_verificado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "justos": {
          "planilha": "sem_cadastro",
          "verificado": "sem_cadastro",
          "fonte": "portal",
          "codigo": "JUS-10676",
          "verificadoEm": "2026-12-02"
        },
        "mapfre": {
          "planilha": "cadastrado",
          "verificado": "sem_cadastro",
          "fonte": "csv",
          "codigo": null,
          "verificadoEm": "2026-12-02"
        },
        "darwin": {
          "planilha": "nao_tem_interesse",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "youse": {
          "planilha": "filial",
          "verificado": "filial",
          "fonte": "portal",
          "codigo": "YOU-10711",
          "verificadoEm": "2026-12-02"
        },
        "axa": {
          "planilha": "nao_aprovado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "metlife": {
          "planilha": "cadastrado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000010",
      "nome": "BRISA MAR CORRETORA E ADMINISTRADORA DE SEGUROS LTDA",
      "nomeFantasia": "Brisa Mar",
      "cnpj": "10.110.570/0001-08",
      "susep": "202081271",
      "cidade": "Aracruz",
      "bairro": "Centro",
      "uf": "ES",
      "etapa": "ativo",
      "responsavel": "A distribuir",
      "situacaoReceita": "BAIXADA",
      "susepSituacao": "ATIVO",
      "ultimaVisita": "2026-11-11",
      "proximaVisita": null,
      "contatos": [
        {
          "nome": "Henrique Bastos",
          "telefone": "(27) 99253-1873",
          "email": "henrique.bastos@corretora-exemplo.com.br"
        },
        {
          "nome": "Renata Caldas",
          "telefone": "(27) 99276-1926",
          "email": null
        }
      ],
      "interacoes": [
        {
          "em": "2026-11-15",
          "texto": "Visita presencial no escritório; corretor interessado em ativar cadastro na Ezze e Suhai."
        },
        {
          "em": "2026-10-18",
          "texto": "Reunião rápida sobre produção mensal; pediu suporte para emissão residencial."
        }
      ],
      "vinculos": {
        "ezze": {
          "planilha": "nao_aprovado",
          "verificado": "nao_aprovado",
          "fonte": "portal",
          "codigo": "EZZ-10693",
          "verificadoEm": "2026-12-02"
        },
        "excelsior": {
          "planilha": "cadastrado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "justos": {
          "planilha": "em_processo",
          "verificado": "cadastrado",
          "fonte": "portal",
          "codigo": "JUS-21105",
          "verificadoEm": "2026-12-02"
        },
        "mapfre": {
          "planilha": "sem_cadastro",
          "verificado": "produtor",
          "fonte": "csv",
          "codigo": "MAP-21116",
          "verificadoEm": "2026-12-02"
        },
        "darwin": {
          "planilha": "nao_verificado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "youse": {
          "planilha": "cadastrado",
          "verificado": "cadastrado",
          "fonte": "portal",
          "codigo": "YOU-10742",
          "verificadoEm": "2026-12-02"
        },
        "zurich": {
          "planilha": "filial",
          "verificado": "filial",
          "fonte": "portal",
          "codigo": "ZUR-10749",
          "verificadoEm": "2026-12-02"
        },
        "axa": {
          "planilha": "outra_assessoria",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000011",
      "nome": "CAMPO NOVO CORRETORA DE SEGUROS LTDA",
      "nomeFantasia": null,
      "cnpj": "10.111.607/0001-10",
      "susep": "202089190",
      "cidade": "Domingos Martins",
      "bairro": "Campinho",
      "uf": "ES",
      "etapa": "ativo",
      "responsavel": "Marina Costa",
      "situacaoReceita": "ATIVA",
      "susepSituacao": "ATIVO",
      "ultimaVisita": "2026-11-10",
      "proximaVisita": "2026-11-20",
      "contatos": [
        {
          "nome": "Cláudia Ribeiro",
          "telefone": "(27) 99270-1970",
          "email": "claudia.ribeiro@corretora-exemplo.com.br"
        }
      ],
      "interacoes": [
        {
          "em": "2026-11-14",
          "texto": "Enviada tabela de comissionamento 2026 e kit de boas-vindas Bradesco/Zurich."
        },
        {
          "em": "2026-10-17",
          "texto": "Retorno via WhatsApp confirmando interesse em migrar produção de outra assessoria."
        },
        {
          "em": "2026-09-19",
          "texto": "Acompanhamento trimestral realizado; carteira ativa e com boa conversão em Auto."
        }
      ],
      "vinculos": {
        "suhai": {
          "planilha": "filial",
          "verificado": "filial",
          "fonte": "portal",
          "codigo": "SUH-10717",
          "verificadoEm": "2026-12-02"
        },
        "excelsior": {
          "planilha": "nao_aprovado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "justos": {
          "planilha": "cadastrado",
          "verificado": "cadastrado",
          "fonte": "portal",
          "codigo": "JUS-10738",
          "verificadoEm": "2026-12-02"
        },
        "mapfre": {
          "planilha": "em_processo",
          "verificado": "cadastrado",
          "fonte": "csv",
          "codigo": "MAP-21145",
          "verificadoEm": "2026-12-02"
        },
        "pottencial": {
          "planilha": "sem_cadastro",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "darwin": {
          "planilha": "cadastrado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "sompo": {
          "planilha": "produtor",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "youse": {
          "planilha": "nao_tem_interesse",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "metlife": {
          "planilha": "outra_assessoria",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000012",
      "nome": "HORIZONTE REAL CORRETORA DE SEGUROS LTDA",
      "nomeFantasia": "Horizonte Real",
      "cnpj": "10.112.644/0001-35",
      "susep": null,
      "cidade": "Viana",
      "bairro": "Centro",
      "uf": "ES",
      "etapa": "prospecto",
      "responsavel": "Rafael Duarte",
      "situacaoReceita": "ATIVA",
      "susepSituacao": null,
      "ultimaVisita": "2026-11-09",
      "proximaVisita": "2026-12-08",
      "contatos": [
        {
          "nome": "Fábio Rezende",
          "telefone": "(27) 99287-2067",
          "email": "fabio.rezende@corretora-exemplo.com.br"
        }
      ],
      "interacoes": [],
      "vinculos": {
        "mapfre": {
          "planilha": "cadastrado",
          "verificado": "em_processo",
          "fonte": "csv",
          "codigo": "MAP-21174",
          "verificadoEm": "2026-12-02"
        },
        "darwin": {
          "planilha": "sem_cadastro",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "youse": {
          "planilha": "produtor",
          "verificado": "filial",
          "fonte": "portal",
          "codigo": "YOU-21218",
          "verificadoEm": "2026-12-02"
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000013",
      "nome": "ATLANTICA SUL CORRETORA DE SEGUROS LTDA",
      "nomeFantasia": "Atlântica Sul",
      "cnpj": "10.113.681/0001-68",
      "susep": "202105028",
      "cidade": "Vitória",
      "bairro": "Mata da Praia",
      "uf": "ES",
      "etapa": "ativo",
      "responsavel": "Camila Rocha",
      "situacaoReceita": "ATIVA",
      "susepSituacao": "ATIVO",
      "ultimaVisita": "2026-11-08",
      "proximaVisita": "2026-12-24",
      "contatos": [
        {
          "nome": "Beatriz Alencar",
          "telefone": "(27) 99304-2164",
          "email": "beatriz.alencar@corretora-exemplo.com.br"
        },
        {
          "nome": "Bruno Teles",
          "telefone": "(27) 99327-2217",
          "email": "bruno.teles@corretora-exemplo.com.br"
        }
      ],
      "interacoes": [
        {
          "em": "2026-11-12",
          "texto": "Retorno via WhatsApp confirmando interesse em migrar produção de outra assessoria."
        }
      ],
      "vinculos": {
        "bradesco": {
          "planilha": "produtor",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "ezze": {
          "planilha": "cadastrado",
          "verificado": "cadastrado",
          "fonte": "portal",
          "codigo": "EZZ-10786",
          "verificadoEm": "2026-12-02"
        },
        "excelsior": {
          "planilha": "nao_verificado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "justos": {
          "planilha": "outra_assessoria",
          "verificado": "outra_assessoria",
          "fonte": "portal",
          "codigo": "JUS-10800",
          "verificadoEm": "2026-12-02"
        },
        "mapfre": {
          "planilha": "nao_aprovado",
          "verificado": "filial",
          "fonte": "csv",
          "codigo": "MAP-21203",
          "verificadoEm": "2026-12-02"
        },
        "pottencial": {
          "planilha": "cadastrado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "sompo": {
          "planilha": "sem_cadastro",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "zurich": {
          "planilha": "produtor",
          "verificado": "produtor",
          "fonte": "portal",
          "codigo": "ZUR-10842",
          "verificadoEm": "2026-12-02"
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000014",
      "nome": "MONTE CLARO SEGUROS E GESTAO DE RISCOS LTDA",
      "nomeFantasia": "Monte Claro",
      "cnpj": "10.114.718/0001-72",
      "susep": "202112947",
      "cidade": "Vila Velha",
      "bairro": "Centro",
      "uf": "ES",
      "etapa": "ativo",
      "responsavel": "Lucas Peixoto",
      "situacaoReceita": "ATIVA",
      "susepSituacao": "ATIVO",
      "ultimaVisita": "2026-11-07",
      "proximaVisita": "2026-12-25",
      "contatos": [
        {
          "nome": "Leonardo Prado",
          "telefone": "(27) 99321-2261",
          "email": "leonardo.prado@corretora-exemplo.com.br"
        }
      ],
      "interacoes": [
        {
          "em": "2026-11-11",
          "texto": "Pendência de documentação SUSEP sinalizada; corretora vai encaminhar certidão atualizada."
        },
        {
          "em": "2026-10-14",
          "texto": "Tentativa de contato telefônico sem sucesso; recado deixado com recepção."
        }
      ],
      "vinculos": {
        "bradesco": {
          "planilha": "cadastrado",
          "verificado": "cadastrado",
          "fonte": "portal",
          "codigo": "BRA-10803",
          "verificadoEm": "2026-12-02"
        },
        "excelsior": {
          "planilha": "cadastrado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "justos": {
          "planilha": "filial",
          "verificado": "produtor",
          "fonte": "portal",
          "codigo": "JUS-21221",
          "verificadoEm": "2026-12-02"
        },
        "darwin": {
          "planilha": "nao_verificado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "sompo": {
          "planilha": "nao_verificado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "zurich": {
          "planilha": "cadastrado",
          "verificado": "cadastrado",
          "fonte": "portal",
          "codigo": "ZUR-10873",
          "verificadoEm": "2026-12-02"
        },
        "axa": {
          "planilha": "produtor",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000015",
      "nome": "COSTA DOURADA CORRETORA DE SEGUROS LTDA",
      "nomeFantasia": "Costa Dourada",
      "cnpj": "10.115.755/0001-05",
      "susep": "202120866",
      "cidade": null,
      "bairro": null,
      "uf": "ES",
      "etapa": "prospecto",
      "responsavel": "A distribuir",
      "situacaoReceita": "ATIVA",
      "susepSituacao": "ATIVO",
      "ultimaVisita": null,
      "proximaVisita": null,
      "contatos": [
        {
          "nome": "Tatiana Moura",
          "telefone": "(27) 99338-2358",
          "email": "tatiana.moura@corretora-exemplo.com.br"
        }
      ],
      "interacoes": [
        {
          "em": "2026-11-10",
          "texto": "Acompanhamento trimestral realizado; carteira ativa e com boa conversão em Auto."
        },
        {
          "em": "2026-10-13",
          "texto": "Contato por telefone para alinhar renovação de carteira Auto e cotação frota."
        },
        {
          "em": "2026-09-15",
          "texto": "Enviada tabela de comissionamento 2026 e kit de boas-vindas Bradesco/Zurich."
        }
      ],
      "vinculos": {
        "bradesco": {
          "planilha": "sem_cadastro",
          "verificado": "sem_cadastro",
          "fonte": "portal",
          "codigo": "BRA-10834",
          "verificadoEm": "2026-12-02"
        },
        "justos": {
          "planilha": "cadastrado",
          "verificado": "cadastrado",
          "fonte": "portal",
          "codigo": "JUS-10862",
          "verificadoEm": "2026-12-02"
        },
        "metlife": {
          "planilha": "produtor",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000016",
      "nome": "LITORAL NORTE CORRETORA DE SEGUROS LTDA",
      "nomeFantasia": "Litoral Norte",
      "cnpj": "10.116.792/0001-28",
      "susep": "202128785",
      "cidade": "Cariacica",
      "bairro": "Itacibá",
      "uf": "ES",
      "etapa": "ativo",
      "responsavel": "A distribuir",
      "situacaoReceita": "ATIVA",
      "susepSituacao": "ATIVO",
      "ultimaVisita": "2026-11-05",
      "proximaVisita": "2026-11-15",
      "contatos": [
        {
          "nome": "Eduardo Rangel",
          "telefone": "(27) 99355-2455",
          "email": "eduardo.rangel@corretora-exemplo.com.br"
        },
        {
          "nome": "Juliana Pacheco",
          "telefone": "(27) 99378-2508",
          "email": null
        }
      ],
      "interacoes": [
        {
          "em": "2026-11-24",
          "texto": "Tentativa de contato telefônico sem sucesso; recado deixado com recepção."
        },
        {
          "em": "2026-10-27",
          "texto": "Visita presencial no escritório; corretor interessado em ativar cadastro na Ezze e Suhai."
        },
        {
          "em": "2026-09-29",
          "texto": "Reunião rápida sobre produção mensal; pediu suporte para emissão residencial."
        },
        {
          "em": "2026-09-01",
          "texto": "Pendência de documentação SUSEP sinalizada; corretora vai encaminhar certidão atualizada."
        }
      ],
      "vinculos": {
        "suhai": {
          "planilha": "sem_cadastro",
          "verificado": "filial",
          "fonte": "portal",
          "codigo": "SUH-21246",
          "verificadoEm": "2026-12-02"
        },
        "justos": {
          "planilha": "nao_tem_interesse",
          "verificado": "nao_tem_interesse",
          "fonte": "portal",
          "codigo": "JUS-10893",
          "verificadoEm": "2026-12-02"
        },
        "mapfre": {
          "planilha": "cadastrado",
          "verificado": "cadastrado",
          "fonte": "csv",
          "codigo": "MAP-10900",
          "verificadoEm": "2026-12-02"
        },
        "youse": {
          "planilha": "cadastrado",
          "verificado": "cadastrado",
          "fonte": "portal",
          "codigo": "YOU-10928",
          "verificadoEm": "2026-12-02"
        },
        "zurich": {
          "planilha": "em_processo",
          "verificado": "em_processo",
          "fonte": "portal",
          "codigo": "ZUR-10935",
          "verificadoEm": "2026-12-02"
        },
        "axa": {
          "planilha": "sem_cadastro",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "metlife": {
          "planilha": "cadastrado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000017",
      "nome": "CRISTAL CORRETORA E CONSULTORIA DE SEGUROS LTDA",
      "nomeFantasia": "Cristal Seguros",
      "cnpj": "10.117.829/0001-32",
      "susep": "202136704",
      "cidade": "Cachoeiro de Itapemirim",
      "bairro": "Independência",
      "uf": "ES",
      "etapa": "em_contato",
      "responsavel": "A distribuir",
      "situacaoReceita": "ATIVA",
      "susepSituacao": "ATIVO",
      "ultimaVisita": "2026-11-04",
      "proximaVisita": "2026-12-07",
      "contatos": [
        {
          "nome": "Renata Caldas",
          "telefone": "(28) 99372-2552",
          "email": "renata.caldas@corretora-exemplo.com.br"
        }
      ],
      "interacoes": [
        {
          "em": "2026-11-23",
          "texto": "Contato por telefone para alinhar renovação de carteira Auto e cotação frota."
        }
      ],
      "vinculos": {
        "youse": {
          "planilha": "nao_aprovado",
          "verificado": "nao_aprovado",
          "fonte": "portal",
          "codigo": "YOU-10959",
          "verificadoEm": "2026-12-02"
        },
        "metlife": {
          "planilha": "sem_cadastro",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000018",
      "nome": "VENTO SUL CORRETORA DE SEGUROS LTDA",
      "nomeFantasia": null,
      "cnpj": "10.118.866/0001-65",
      "susep": "202144623",
      "cidade": "Linhares",
      "bairro": "Colina",
      "uf": "ES",
      "etapa": "ativo",
      "responsavel": "Marina Costa",
      "situacaoReceita": "ATIVA",
      "susepSituacao": "ATIVO",
      "ultimaVisita": "2026-11-03",
      "proximaVisita": "2026-12-29",
      "contatos": [
        {
          "nome": "Thiago Nogueira",
          "telefone": "(27) 99389-2649",
          "email": "thiago.nogueira@corretora-exemplo.com.br"
        }
      ],
      "interacoes": [],
      "vinculos": {
        "bradesco": {
          "planilha": "nao_aprovado",
          "verificado": "nao_aprovado",
          "fonte": "portal",
          "codigo": "BRA-10927",
          "verificadoEm": "2026-12-02"
        },
        "justos": {
          "planilha": "cadastrado",
          "verificado": "nao_aprovado",
          "fonte": "portal",
          "codigo": "JUS-21337",
          "verificadoEm": "2026-12-02"
        },
        "mapfre": {
          "planilha": "produtor",
          "verificado": "produtor",
          "fonte": "csv",
          "codigo": "MAP-10962",
          "verificadoEm": "2026-12-02"
        },
        "pottencial": {
          "planilha": "nao_tem_interesse",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "sompo": {
          "planilha": "filial",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "zurich": {
          "planilha": "nao_aprovado",
          "verificado": "cadastrado",
          "fonte": "portal",
          "codigo": "ZUR-21403",
          "verificadoEm": "2026-12-02"
        },
        "axa": {
          "planilha": "nao_verificado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "metlife": {
          "planilha": "nao_verificado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000019",
      "nome": "ROTA CERTA CORRETORA DE SEGUROS LTDA",
      "nomeFantasia": "Rota Certa",
      "cnpj": "10.119.203/0001-65",
      "susep": "202152542",
      "cidade": "Colatina",
      "bairro": "São Silvano",
      "uf": "ES",
      "etapa": "ativo",
      "responsavel": "Rafael Duarte",
      "situacaoReceita": "ATIVA",
      "susepSituacao": "ATIVO",
      "ultimaVisita": "2026-11-02",
      "proximaVisita": "2026-12-30",
      "contatos": [],
      "interacoes": [
        {
          "em": "2026-11-21",
          "texto": "Enviada tabela de comissionamento 2026 e kit de boas-vindas Bradesco/Zurich."
        },
        {
          "em": "2026-10-24",
          "texto": "Retorno via WhatsApp confirmando interesse em migrar produção de outra assessoria."
        },
        {
          "em": "2026-09-26",
          "texto": "Acompanhamento trimestral realizado; carteira ativa e com boa conversão em Auto."
        }
      ],
      "vinculos": {
        "bradesco": {
          "planilha": "outra_assessoria",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "suhai": {
          "planilha": "nao_aprovado",
          "verificado": "nao_aprovado",
          "fonte": "portal",
          "codigo": "SUH-10965",
          "verificadoEm": "2026-12-02"
        },
        "ezze": {
          "planilha": "cadastrado",
          "verificado": "cadastrado",
          "fonte": "portal",
          "codigo": "EZZ-10972",
          "verificadoEm": "2026-12-02"
        },
        "excelsior": {
          "planilha": "nao_verificado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "justos": {
          "planilha": "sem_cadastro",
          "verificado": "sem_cadastro",
          "fonte": "portal",
          "codigo": "JUS-10986",
          "verificadoEm": "2026-12-02"
        },
        "pottencial": {
          "planilha": "produtor",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "darwin": {
          "planilha": "nao_tem_interesse",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "youse": {
          "planilha": "filial",
          "verificado": "filial",
          "fonte": "portal",
          "codigo": "YOU-11021",
          "verificadoEm": "2026-12-02"
        },
        "axa": {
          "planilha": "nao_verificado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "metlife": {
          "planilha": "cadastrado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000020",
      "nome": "VILA NOVA ADMINISTRADORA E CORRETORA DE SEGUROS LTDA",
      "nomeFantasia": "Vila Nova Seguros",
      "cnpj": "10.120.240/0001-93",
      "susep": "202160461",
      "cidade": "Guarapari",
      "bairro": "Centro",
      "uf": "ES",
      "etapa": "ativo",
      "responsavel": "Camila Rocha",
      "situacaoReceita": "INAPTA",
      "susepSituacao": "SUSPENSO",
      "ultimaVisita": "2026-11-01",
      "proximaVisita": null,
      "contatos": [
        {
          "nome": "Bruno Teles",
          "telefone": "(27) 99423-2843",
          "email": "bruno.teles@corretora-exemplo.com.br"
        }
      ],
      "interacoes": [
        {
          "em": "2026-11-20",
          "texto": "Reunião rápida sobre produção mensal; pediu suporte para emissão residencial."
        },
        {
          "em": "2026-10-23",
          "texto": "Pendência de documentação SUSEP sinalizada; corretora vai encaminhar certidão atualizada."
        },
        {
          "em": "2026-09-25",
          "texto": "Tentativa de contato telefônico sem sucesso; recado deixado com recepção."
        },
        {
          "em": "2026-08-28",
          "texto": "Visita presencial no escritório; corretor interessado em ativar cadastro na Ezze e Suhai."
        }
      ],
      "vinculos": {
        "suhai": {
          "planilha": "outra_assessoria",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "ezze": {
          "planilha": "nao_aprovado",
          "verificado": "produtor",
          "fonte": "portal",
          "codigo": "EZZ-21373",
          "verificadoEm": "2026-12-02"
        },
        "excelsior": {
          "planilha": "nao_verificado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "mapfre": {
          "planilha": "sem_cadastro",
          "verificado": "sem_cadastro",
          "fonte": "csv",
          "codigo": "MAP-11024",
          "verificadoEm": "2026-12-02"
        },
        "darwin": {
          "planilha": "produtor",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "sompo": {
          "planilha": "nao_verificado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "youse": {
          "planilha": "cadastrado",
          "verificado": "cadastrado",
          "fonte": "portal",
          "codigo": "YOU-11052",
          "verificadoEm": "2026-12-02"
        },
        "zurich": {
          "planilha": "filial",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "axa": {
          "planilha": "outra_assessoria",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "metlife": {
          "planilha": "nao_aprovado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000021",
      "nome": "RIO DOCE CORRETORA DE SEGUROS LTDA",
      "nomeFantasia": "Rio Doce Seguros",
      "cnpj": "10.121.277/0001-36",
      "susep": "202168380",
      "cidade": "São Mateus",
      "bairro": "Guriri",
      "uf": "ES",
      "etapa": "ativo",
      "responsavel": "Lucas Peixoto",
      "situacaoReceita": "ATIVA",
      "susepSituacao": "ATIVO",
      "ultimaVisita": "2026-10-31",
      "proximaVisita": "2026-11-28",
      "contatos": [
        {
          "nome": "Fernanda Lemos",
          "telefone": "(27) 99440-2940",
          "email": "fernanda.lemos@corretora-exemplo.com.br"
        }
      ],
      "interacoes": [
        {
          "em": "2026-11-19",
          "texto": "Retorno via WhatsApp confirmando interesse em migrar produção de outra assessoria."
        }
      ],
      "vinculos": {
        "ezze": {
          "planilha": "outra_assessoria",
          "verificado": "cadastrado",
          "fonte": "portal",
          "codigo": "EZZ-21402",
          "verificadoEm": "2026-12-02"
        },
        "justos": {
          "planilha": "cadastrado",
          "verificado": "cadastrado",
          "fonte": "portal",
          "codigo": "JUS-11048",
          "verificadoEm": "2026-12-02"
        },
        "darwin": {
          "planilha": "cadastrado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "sompo": {
          "planilha": "produtor",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "youse": {
          "planilha": "nao_tem_interesse",
          "verificado": "nao_tem_interesse",
          "fonte": "portal",
          "codigo": "YOU-11083",
          "verificadoEm": "2026-12-02"
        },
        "axa": {
          "planilha": "filial",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000022",
      "nome": "MIRANTE DA SERRA CORRETORA DE SEGUROS LTDA",
      "nomeFantasia": "Mirante Seguros",
      "cnpj": "10.122.314/0001-20",
      "susep": "202176299",
      "cidade": "Aracruz",
      "bairro": "Bela Vista",
      "uf": "ES",
      "etapa": "prospecto",
      "responsavel": "A distribuir",
      "situacaoReceita": "ATIVA",
      "susepSituacao": "ATIVO",
      "ultimaVisita": "2026-10-30",
      "proximaVisita": "2026-12-06",
      "contatos": [
        {
          "nome": "Gustavo Viana",
          "telefone": "(27) 99457-3037",
          "email": "gustavo.viana@corretora-exemplo.com.br"
        },
        {
          "nome": "Patrícia Sales",
          "telefone": "(27) 99480-3090",
          "email": null
        }
      ],
      "interacoes": [
        {
          "em": "2026-11-18",
          "texto": "Pendência de documentação SUSEP sinalizada; corretora vai encaminhar certidão atualizada."
        },
        {
          "em": "2026-10-21",
          "texto": "Tentativa de contato telefônico sem sucesso; recado deixado com recepção."
        }
      ],
      "vinculos": {
        "ezze": {
          "planilha": "filial",
          "verificado": "produtor",
          "fonte": "portal",
          "codigo": "EZZ-21431",
          "verificadoEm": "2026-12-02"
        },
        "mapfre": {
          "planilha": "cadastrado",
          "verificado": "cadastrado",
          "fonte": "csv",
          "codigo": "MAP-11086",
          "verificadoEm": "2026-12-02"
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000023",
      "nome": "ILHA BELA CORRETORA E BENEFICIOS LTDA",
      "nomeFantasia": "Ilha Bela",
      "cnpj": "10.123.351/0001-53",
      "susep": "202184218",
      "cidade": "Domingos Martins",
      "bairro": "Centro",
      "uf": "ES",
      "etapa": "ativo",
      "responsavel": "A distribuir",
      "situacaoReceita": "ATIVA",
      "susepSituacao": "ATIVO",
      "ultimaVisita": "2026-10-29",
      "proximaVisita": "2027-01-03",
      "contatos": [
        {
          "nome": "Juliana Pacheco",
          "telefone": "(27) 99474-3134",
          "email": "juliana.pacheco@corretora-exemplo.com.br"
        }
      ],
      "interacoes": [
        {
          "em": "2026-11-17",
          "texto": "Acompanhamento trimestral realizado; carteira ativa e com boa conversão em Auto."
        },
        {
          "em": "2026-10-20",
          "texto": "Contato por telefone para alinhar renovação de carteira Auto e cotação frota."
        },
        {
          "em": "2026-09-22",
          "texto": "Enviada tabela de comissionamento 2026 e kit de boas-vindas Bradesco/Zurich."
        }
      ],
      "vinculos": {
        "suhai": {
          "planilha": "nao_tem_interesse",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "excelsior": {
          "planilha": "filial",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "justos": {
          "planilha": "outra_assessoria",
          "verificado": "outra_assessoria",
          "fonte": "portal",
          "codigo": "JUS-11110",
          "verificadoEm": "2026-12-02"
        },
        "pottencial": {
          "planilha": "nao_verificado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "darwin": {
          "planilha": "nao_verificado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "youse": {
          "planilha": "cadastrado",
          "verificado": "cadastrado",
          "fonte": "portal",
          "codigo": "YOU-11145",
          "verificadoEm": "2026-12-02"
        },
        "zurich": {
          "planilha": "produtor",
          "verificado": "produtor",
          "fonte": "portal",
          "codigo": "ZUR-11152",
          "verificadoEm": "2026-12-02"
        },
        "axa": {
          "planilha": "nao_tem_interesse",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "metlife": {
          "planilha": "nao_verificado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000024",
      "nome": "ESTRELA GUIA CORRETORA DE SEGUROS LTDA",
      "nomeFantasia": null,
      "cnpj": "10.124.388/0001-06",
      "susep": "202192137",
      "cidade": "Viana",
      "bairro": "Centro",
      "uf": "ES",
      "etapa": "negociando",
      "responsavel": "A distribuir",
      "situacaoReceita": "ATIVA",
      "susepSituacao": "ATIVO",
      "ultimaVisita": "2026-10-28",
      "proximaVisita": "2027-01-04",
      "contatos": [
        {
          "nome": "Diego Moreira",
          "telefone": "(27) 99491-3231",
          "email": "diego.moreira@corretora-exemplo.com.br"
        }
      ],
      "interacoes": [],
      "vinculos": {
        "suhai": {
          "planilha": "produtor",
          "verificado": "filial",
          "fonte": "portal",
          "codigo": "SUH-21478",
          "verificadoEm": "2026-12-02"
        },
        "sompo": {
          "planilha": "nao_verificado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "zurich": {
          "planilha": "cadastrado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "axa": {
          "planilha": "nao_verificado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000025",
      "nome": "PONTO FIRME SEGUROS E CONSORCIOS LTDA",
      "nomeFantasia": "Ponto Firme",
      "cnpj": "10.125.425/0001-90",
      "susep": "202200056",
      "cidade": "Vitória",
      "bairro": "Centro",
      "uf": "ES",
      "etapa": "ativo",
      "responsavel": "Marina Costa",
      "situacaoReceita": "ATIVA",
      "susepSituacao": "ATIVO",
      "ultimaVisita": null,
      "proximaVisita": null,
      "contatos": [
        {
          "nome": "Aline Vasconcelos",
          "telefone": "(27) 99508-3328",
          "email": "aline.vasconcelos@corretora-exemplo.com.br"
        },
        {
          "nome": "Fábio Rezende",
          "telefone": "(27) 99531-3381",
          "email": "fabio.rezende@corretora-exemplo.com.br"
        }
      ],
      "interacoes": [
        {
          "em": "2026-11-15",
          "texto": "Contato por telefone para alinhar renovação de carteira Auto e cotação frota."
        }
      ],
      "vinculos": {
        "bradesco": {
          "planilha": "sem_cadastro",
          "verificado": "sem_cadastro",
          "fonte": "portal",
          "codigo": "BRA-11144",
          "verificadoEm": "2026-12-02"
        },
        "excelsior": {
          "planilha": "nao_tem_interesse",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "mapfre": {
          "planilha": "filial",
          "verificado": "filial",
          "fonte": "csv",
          "codigo": "MAP-11179",
          "verificadoEm": "2026-12-02"
        },
        "sompo": {
          "planilha": "cadastrado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "youse": {
          "planilha": "em_processo",
          "verificado": "em_processo",
          "fonte": "portal",
          "codigo": "YOU-11207",
          "verificadoEm": "2026-12-02"
        },
        "axa": {
          "planilha": "cadastrado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000026",
      "nome": "NOVA ERA CORRETORA DE SEGUROS LTDA",
      "nomeFantasia": "Nova Era",
      "cnpj": "10.126.462/0001-13",
      "susep": "202207975",
      "cidade": "Vila Velha",
      "bairro": "Praia da Costa",
      "uf": "ES",
      "etapa": "ativo",
      "responsavel": "Rafael Duarte",
      "situacaoReceita": "ATIVA",
      "susepSituacao": "ATIVO",
      "ultimaVisita": "2026-10-26",
      "proximaVisita": "2026-11-23",
      "contatos": [
        {
          "nome": "Marcelo Peçanha",
          "telefone": "(27) 99525-3425",
          "email": "marcelo.pecanha@corretora-exemplo.com.br"
        }
      ],
      "interacoes": [
        {
          "em": "2026-11-14",
          "texto": "Visita presencial no escritório; corretor interessado em ativar cadastro na Ezze e Suhai."
        },
        {
          "em": "2026-10-17",
          "texto": "Reunião rápida sobre produção mensal; pediu suporte para emissão residencial."
        }
      ],
      "vinculos": {
        "bradesco": {
          "planilha": "em_processo",
          "verificado": "em_processo",
          "fonte": "portal",
          "codigo": "BRA-11175",
          "verificadoEm": "2026-12-02"
        },
        "suhai": {
          "planilha": "sem_cadastro",
          "verificado": "sem_cadastro",
          "fonte": "portal",
          "codigo": "SUH-11182",
          "verificadoEm": "2026-12-02"
        },
        "ezze": {
          "planilha": "cadastrado",
          "verificado": "cadastrado",
          "fonte": "portal",
          "codigo": "EZZ-11189",
          "verificadoEm": "2026-12-02"
        },
        "excelsior": {
          "planilha": "produtor",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "pottencial": {
          "planilha": "filial",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "darwin": {
          "planilha": "outra_assessoria",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "sompo": {
          "planilha": "nao_aprovado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "youse": {
          "planilha": "cadastrado",
          "verificado": "cadastrado",
          "fonte": "portal",
          "codigo": "YOU-11238",
          "verificadoEm": "2026-12-02"
        },
        "zurich": {
          "planilha": "em_processo",
          "verificado": "produtor",
          "fonte": "portal",
          "codigo": "ZUR-21635",
          "verificadoEm": "2026-12-02"
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000027",
      "nome": "SETE COLINAS CORRETORA DE SEGUROS LTDA",
      "nomeFantasia": "Sete Colinas",
      "cnpj": "10.127.499/0001-66",
      "susep": "202215894",
      "cidade": "Serra",
      "bairro": "Parque Residencial Laranjeiras",
      "uf": "ES",
      "etapa": "ativo",
      "responsavel": "Camila Rocha",
      "situacaoReceita": "ATIVA",
      "susepSituacao": "ATIVO",
      "ultimaVisita": "2026-10-25",
      "proximaVisita": "2026-12-05",
      "contatos": [
        {
          "nome": "Vanessa Couto",
          "telefone": "(27) 99542-3522",
          "email": "vanessa.couto@corretora-exemplo.com.br"
        }
      ],
      "interacoes": [
        {
          "em": "2026-11-13",
          "texto": "Enviada tabela de comissionamento 2026 e kit de boas-vindas Bradesco/Zurich."
        },
        {
          "em": "2026-10-16",
          "texto": "Retorno via WhatsApp confirmando interesse em migrar produção de outra assessoria."
        },
        {
          "em": "2026-09-18",
          "texto": "Acompanhamento trimestral realizado; carteira ativa e com boa conversão em Auto."
        }
      ],
      "vinculos": {
        "suhai": {
          "planilha": "em_processo",
          "verificado": "em_processo",
          "fonte": "portal",
          "codigo": "SUH-11213",
          "verificadoEm": "2026-12-02"
        },
        "excelsior": {
          "planilha": "cadastrado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "darwin": {
          "planilha": "filial",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "sompo": {
          "planilha": "outra_assessoria",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "axa": {
          "planilha": "em_processo",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "metlife": {
          "planilha": "nao_verificado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000028",
      "nome": "PRIMAVERA CORRETORA DE SEGUROS LTDA",
      "nomeFantasia": null,
      "cnpj": "10.128.536/0001-50",
      "susep": "202223813",
      "cidade": "Cariacica",
      "bairro": "Campo Grande",
      "uf": "ES",
      "etapa": "ativo",
      "responsavel": "Lucas Peixoto",
      "situacaoReceita": "BAIXADA",
      "susepSituacao": "ATIVO",
      "ultimaVisita": "2026-10-24",
      "proximaVisita": "2026-12-14",
      "contatos": [
        {
          "nome": "Rodrigo Faria",
          "telefone": "(27) 99559-3619",
          "email": "rodrigo.faria@corretora-exemplo.com.br"
        },
        {
          "nome": "Tatiana Moura",
          "telefone": "(27) 99582-3672",
          "email": null
        }
      ],
      "interacoes": [
        {
          "em": "2026-11-12",
          "texto": "Reunião rápida sobre produção mensal; pediu suporte para emissão residencial."
        },
        {
          "em": "2026-10-15",
          "texto": "Pendência de documentação SUSEP sinalizada; corretora vai encaminhar certidão atualizada."
        },
        {
          "em": "2026-09-17",
          "texto": "Tentativa de contato telefônico sem sucesso; recado deixado com recepção."
        },
        {
          "em": "2026-08-20",
          "texto": "Visita presencial no escritório; corretor interessado em ativar cadastro na Ezze e Suhai."
        }
      ],
      "vinculos": {
        "bradesco": {
          "planilha": "nao_aprovado",
          "verificado": "nao_aprovado",
          "fonte": "portal",
          "codigo": "BRA-11237",
          "verificadoEm": "2026-12-02"
        },
        "ezze": {
          "planilha": "em_processo",
          "verificado": "em_processo",
          "fonte": "portal",
          "codigo": "EZZ-11251",
          "verificadoEm": "2026-12-02"
        },
        "justos": {
          "planilha": "cadastrado",
          "verificado": "sem_cadastro",
          "fonte": "portal",
          "codigo": null,
          "verificadoEm": "2026-12-02"
        },
        "mapfre": {
          "planilha": "produtor",
          "verificado": "produtor",
          "fonte": "csv",
          "codigo": "MAP-11272",
          "verificadoEm": "2026-12-02"
        },
        "pottencial": {
          "planilha": "nao_tem_interesse",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "darwin": {
          "planilha": "cadastrado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "sompo": {
          "planilha": "filial",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "youse": {
          "planilha": "outra_assessoria",
          "verificado": "outra_assessoria",
          "fonte": "portal",
          "codigo": "YOU-11300",
          "verificadoEm": "2026-12-02"
        },
        "zurich": {
          "planilha": "nao_aprovado",
          "verificado": "nao_aprovado",
          "fonte": "portal",
          "codigo": "ZUR-11307",
          "verificadoEm": "2026-12-02"
        },
        "metlife": {
          "planilha": "em_processo",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000029",
      "nome": "OURO FINO CONSULTORIA EM SEGUROS LTDA",
      "nomeFantasia": "Ouro Fino",
      "cnpj": "10.129.573/0001-83",
      "susep": "202231732",
      "cidade": "Cachoeiro de Itapemirim",
      "bairro": "Independência",
      "uf": "ES",
      "etapa": "prospecto",
      "responsavel": "A distribuir",
      "situacaoReceita": "ATIVA",
      "susepSituacao": "ATIVO",
      "ultimaVisita": "2026-10-23",
      "proximaVisita": "2026-12-15",
      "contatos": [
        {
          "nome": "Patrícia Sales",
          "telefone": "(28) 99576-3716",
          "email": "patricia.sales@corretora-exemplo.com.br"
        }
      ],
      "interacoes": [
        {
          "em": "2026-11-11",
          "texto": "Retorno via WhatsApp confirmando interesse em migrar produção de outra assessoria."
        }
      ],
      "vinculos": {
        "ezze": {
          "planilha": "cadastrado",
          "verificado": "cadastrado",
          "fonte": "portal",
          "codigo": "EZZ-11282",
          "verificadoEm": "2026-12-02"
        },
        "excelsior": {
          "planilha": "em_processo",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "darwin": {
          "planilha": "nao_tem_interesse",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "youse": {
          "planilha": "filial",
          "verificado": "filial",
          "fonte": "portal",
          "codigo": "YOU-11331",
          "verificadoEm": "2026-12-02"
        },
        "zurich": {
          "planilha": "outra_assessoria",
          "verificado": "outra_assessoria",
          "fonte": "portal",
          "codigo": "ZUR-11338",
          "verificadoEm": "2026-12-02"
        },
        "axa": {
          "planilha": "nao_aprovado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "metlife": {
          "planilha": "cadastrado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000030",
      "nome": "PALMEIRA REAL CORRETORA DE SEGUROS LTDA",
      "nomeFantasia": "Palmeira Real",
      "cnpj": "10.130.610/0001-73",
      "susep": null,
      "cidade": "Linhares",
      "bairro": "Três Barras",
      "uf": "ES",
      "etapa": "prospecto",
      "responsavel": "A distribuir",
      "situacaoReceita": "ATIVA",
      "susepSituacao": null,
      "ultimaVisita": "2026-10-22",
      "proximaVisita": null,
      "contatos": [
        {
          "nome": "Henrique Bastos",
          "telefone": "(27) 99593-3813",
          "email": "henrique.bastos@corretora-exemplo.com.br"
        }
      ],
      "interacoes": [],
      "vinculos": {
        "excelsior": {
          "planilha": "cadastrado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "mapfre": {
          "planilha": "sem_cadastro",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "darwin": {
          "planilha": "produtor",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "sompo": {
          "planilha": "nao_tem_interesse",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "zurich": {
          "planilha": "filial",
          "verificado": "filial",
          "fonte": "portal",
          "codigo": "ZUR-11369",
          "verificadoEm": "2026-12-02"
        },
        "metlife": {
          "planilha": "nao_aprovado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000031",
      "nome": "VEREDA CORRETORA DE SEGUROS E SAUDE LTDA",
      "nomeFantasia": "Vereda Saúde",
      "cnpj": "10.131.647/0001-16",
      "susep": "202247570",
      "cidade": "Colatina",
      "bairro": "Centro",
      "uf": "ES",
      "etapa": "ativo",
      "responsavel": "A distribuir",
      "situacaoReceita": "ATIVA",
      "susepSituacao": "ATIVO",
      "ultimaVisita": "2026-10-21",
      "proximaVisita": "2026-11-18",
      "contatos": [
        {
          "nome": "Cláudia Ribeiro",
          "telefone": "(27) 99610-3910",
          "email": "claudia.ribeiro@corretora-exemplo.com.br"
        },
        {
          "nome": "Thiago Nogueira",
          "telefone": "(27) 99633-3963",
          "email": "thiago.nogueira@corretora-exemplo.com.br"
        }
      ],
      "interacoes": [
        {
          "em": "2026-11-24",
          "texto": "Acompanhamento trimestral realizado; carteira ativa e com boa conversão em Auto."
        },
        {
          "em": "2026-10-27",
          "texto": "Contato por telefone para alinhar renovação de carteira Auto e cotação frota."
        },
        {
          "em": "2026-09-29",
          "texto": "Enviada tabela de comissionamento 2026 e kit de boas-vindas Bradesco/Zurich."
        }
      ],
      "vinculos": {
        "ezze": {
          "planilha": "outra_assessoria",
          "verificado": "outra_assessoria",
          "fonte": "portal",
          "codigo": "EZZ-11344",
          "verificadoEm": "2026-12-02"
        },
        "excelsior": {
          "planilha": "nao_aprovado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "mapfre": {
          "planilha": "em_processo",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "pottencial": {
          "planilha": "sem_cadastro",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "darwin": {
          "planilha": "cadastrado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "youse": {
          "planilha": "nao_tem_interesse",
          "verificado": "cadastrado",
          "fonte": "portal",
          "codigo": "YOU-21769",
          "verificadoEm": "2026-12-02"
        },
        "zurich": {
          "planilha": "cadastrado",
          "verificado": "cadastrado",
          "fonte": "portal",
          "codigo": "ZUR-11400",
          "verificadoEm": "2026-12-02"
        },
        "metlife": {
          "planilha": "outra_assessoria",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000032",
      "nome": "ALTO DA GLORIA CORRETORA DE SEGUROS LTDA",
      "nomeFantasia": null,
      "cnpj": "10.132.684/0001-49",
      "susep": "202255489",
      "cidade": "Guarapari",
      "bairro": "Centro",
      "uf": "ES",
      "etapa": "ativo",
      "responsavel": "Marina Costa",
      "situacaoReceita": "ATIVA",
      "susepSituacao": "ATIVO",
      "ultimaVisita": "2026-10-20",
      "proximaVisita": "2026-12-04",
      "contatos": [],
      "interacoes": [
        {
          "em": "2026-11-23",
          "texto": "Tentativa de contato telefônico sem sucesso; recado deixado com recepção."
        },
        {
          "em": "2026-10-26",
          "texto": "Visita presencial no escritório; corretor interessado em ativar cadastro na Ezze e Suhai."
        },
        {
          "em": "2026-09-28",
          "texto": "Reunião rápida sobre produção mensal; pediu suporte para emissão residencial."
        },
        {
          "em": "2026-08-31",
          "texto": "Pendência de documentação SUSEP sinalizada; corretora vai encaminhar certidão atualizada."
        }
      ],
      "vinculos": {
        "bradesco": {
          "planilha": "nao_tem_interesse",
          "verificado": "nao_tem_interesse",
          "fonte": "portal",
          "codigo": "BRA-11361",
          "verificadoEm": "2026-12-02"
        },
        "ezze": {
          "planilha": "filial",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "excelsior": {
          "planilha": "outra_assessoria",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "justos": {
          "planilha": "nao_aprovado",
          "verificado": "nao_aprovado",
          "fonte": "portal",
          "codigo": "JUS-11389",
          "verificadoEm": "2026-12-02"
        },
        "pottencial": {
          "planilha": "em_processo",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "youse": {
          "planilha": "produtor",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "zurich": {
          "planilha": "nao_tem_interesse",
          "verificado": "nao_tem_interesse",
          "fonte": "portal",
          "codigo": "ZUR-11431",
          "verificadoEm": "2026-12-02"
        },
        "axa": {
          "planilha": "nao_verificado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000033",
      "nome": "BAHIA SUL CAPIXABA CORRETORA DE SEGUROS LTDA",
      "nomeFantasia": "BS Capixaba",
      "cnpj": "10.133.721/0001-33",
      "susep": "202263408",
      "cidade": "São Mateus",
      "bairro": "Centro",
      "uf": "ES",
      "etapa": "ativo",
      "responsavel": "Rafael Duarte",
      "situacaoReceita": "ATIVA",
      "susepSituacao": "ATIVO",
      "ultimaVisita": "2026-10-19",
      "proximaVisita": "2026-12-19",
      "contatos": [
        {
          "nome": "Beatriz Alencar",
          "telefone": "(27) 99644-4104",
          "email": "beatriz.alencar@corretora-exemplo.com.br"
        }
      ],
      "interacoes": [
        {
          "em": "2026-11-22",
          "texto": "Contato por telefone para alinhar renovação de carteira Auto e cotação frota."
        }
      ],
      "vinculos": {
        "bradesco": {
          "planilha": "produtor",
          "verificado": "produtor",
          "fonte": "portal",
          "codigo": "BRA-11392",
          "verificadoEm": "2026-12-02"
        },
        "suhai": {
          "planilha": "nao_tem_interesse",
          "verificado": "nao_tem_interesse",
          "fonte": "portal",
          "codigo": "SUH-11399",
          "verificadoEm": "2026-12-02"
        },
        "ezze": {
          "planilha": "cadastrado",
          "verificado": "cadastrado",
          "fonte": "portal",
          "codigo": "EZZ-11406",
          "verificadoEm": "2026-12-02"
        },
        "excelsior": {
          "planilha": "nao_verificado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "justos": {
          "planilha": "outra_assessoria",
          "verificado": "outra_assessoria",
          "fonte": "portal",
          "codigo": "JUS-11420",
          "verificadoEm": "2026-12-02"
        },
        "mapfre": {
          "planilha": "nao_aprovado",
          "verificado": "nao_aprovado",
          "fonte": "csv",
          "codigo": "MAP-11427",
          "verificadoEm": "2026-12-02"
        },
        "pottencial": {
          "planilha": "cadastrado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "darwin": {
          "planilha": "em_processo",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "sompo": {
          "planilha": "sem_cadastro",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "youse": {
          "planilha": "cadastrado",
          "verificado": "cadastrado",
          "fonte": "portal",
          "codigo": "YOU-11455",
          "verificadoEm": "2026-12-02"
        },
        "zurich": {
          "planilha": "produtor",
          "verificado": "produtor",
          "fonte": "portal",
          "codigo": "ZUR-11462",
          "verificadoEm": "2026-12-02"
        },
        "axa": {
          "planilha": "nao_tem_interesse",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "metlife": {
          "planilha": "cadastrado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000034",
      "nome": "CERRADO VERDE CORRETORA DE SEGUROS LTDA",
      "nomeFantasia": "Cerrado Verde",
      "cnpj": "10.134.758/0001-86",
      "susep": "202271327",
      "cidade": null,
      "bairro": null,
      "uf": "ES",
      "etapa": "ativo",
      "responsavel": "Camila Rocha",
      "situacaoReceita": "ATIVA",
      "susepSituacao": "ATIVO",
      "ultimaVisita": "2026-10-18",
      "proximaVisita": "2026-12-20",
      "contatos": [
        {
          "nome": "Leonardo Prado",
          "telefone": "(27) 99661-4201",
          "email": "leonardo.prado@corretora-exemplo.com.br"
        },
        {
          "nome": "Fernanda Lemos",
          "telefone": "(27) 99684-4254",
          "email": null
        }
      ],
      "interacoes": [
        {
          "em": "2026-11-21",
          "texto": "Visita presencial no escritório; corretor interessado em ativar cadastro na Ezze e Suhai."
        },
        {
          "em": "2026-10-24",
          "texto": "Reunião rápida sobre produção mensal; pediu suporte para emissão residencial."
        }
      ],
      "vinculos": {
        "bradesco": {
          "planilha": "cadastrado",
          "verificado": "cadastrado",
          "fonte": "portal",
          "codigo": "BRA-11423",
          "verificadoEm": "2026-12-02"
        },
        "suhai": {
          "planilha": "produtor",
          "verificado": "produtor",
          "fonte": "portal",
          "codigo": "SUH-11430",
          "verificadoEm": "2026-12-02"
        },
        "excelsior": {
          "planilha": "cadastrado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "justos": {
          "planilha": "filial",
          "verificado": "filial",
          "fonte": "portal",
          "codigo": "JUS-11451",
          "verificadoEm": "2026-12-02"
        },
        "mapfre": {
          "planilha": "outra_assessoria",
          "verificado": "cadastrado",
          "fonte": "csv",
          "codigo": "MAP-21812",
          "verificadoEm": "2026-12-02"
        },
        "pottencial": {
          "planilha": "nao_verificado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "darwin": {
          "planilha": "cadastrado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "sompo": {
          "planilha": "em_processo",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "zurich": {
          "planilha": "cadastrado",
          "verificado": "sem_cadastro",
          "fonte": "portal",
          "codigo": null,
          "verificadoEm": "2026-12-02"
        },
        "axa": {
          "planilha": "produtor",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000035",
      "nome": "LAGO AZUL CORRETORA DE SEGUROS LTDA",
      "nomeFantasia": "Lago Azul",
      "cnpj": "10.135.795/0001-17",
      "susep": "202279246",
      "cidade": "Domingos Martins",
      "bairro": "Campinho",
      "uf": "ES",
      "etapa": "ativo",
      "responsavel": "Lucas Peixoto",
      "situacaoReceita": "ATIVA",
      "susepSituacao": "ATIVO",
      "ultimaVisita": null,
      "proximaVisita": null,
      "contatos": [
        {
          "nome": "Tatiana Moura",
          "telefone": "(27) 99678-4298",
          "email": "tatiana.moura@corretora-exemplo.com.br"
        }
      ],
      "interacoes": [
        {
          "em": "2026-11-20",
          "texto": "Enviada tabela de comissionamento 2026 e kit de boas-vindas Bradesco/Zurich."
        },
        {
          "em": "2026-10-23",
          "texto": "Retorno via WhatsApp confirmando interesse em migrar produção de outra assessoria."
        },
        {
          "em": "2026-09-25",
          "texto": "Acompanhamento trimestral realizado; carteira ativa e com boa conversão em Auto."
        }
      ],
      "vinculos": {
        "suhai": {
          "planilha": "cadastrado",
          "verificado": "cadastrado",
          "fonte": "portal",
          "codigo": "SUH-11461",
          "verificadoEm": "2026-12-02"
        },
        "ezze": {
          "planilha": "produtor",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "excelsior": {
          "planilha": "nao_tem_interesse",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "mapfre": {
          "planilha": "filial",
          "verificado": "filial",
          "fonte": "csv",
          "codigo": "MAP-11489",
          "verificadoEm": "2026-12-02"
        },
        "pottencial": {
          "planilha": "outra_assessoria",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "darwin": {
          "planilha": "nao_aprovado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "sompo": {
          "planilha": "cadastrado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "youse": {
          "planilha": "em_processo",
          "verificado": "em_processo",
          "fonte": "portal",
          "codigo": "YOU-11517",
          "verificadoEm": "2026-12-02"
        },
        "zurich": {
          "planilha": "sem_cadastro",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "axa": {
          "planilha": "cadastrado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "metlife": {
          "planilha": "produtor",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000036",
      "nome": "CONEXAO SEGURA CORRETORA DE SEGUROS LTDA",
      "nomeFantasia": "Conexão Segura",
      "cnpj": "10.136.832/0001-03",
      "susep": "202287165",
      "cidade": "Viana",
      "bairro": "Centro",
      "uf": "ES",
      "etapa": "prospecto",
      "responsavel": "A distribuir",
      "situacaoReceita": "ATIVA",
      "susepSituacao": "ATIVO",
      "ultimaVisita": "2026-10-16",
      "proximaVisita": "2026-11-13",
      "contatos": [
        {
          "nome": "Eduardo Rangel",
          "telefone": "(27) 99695-4395",
          "email": "eduardo.rangel@corretora-exemplo.com.br"
        }
      ],
      "interacoes": [],
      "vinculos": {
        "bradesco": {
          "planilha": "em_processo",
          "verificado": "em_processo",
          "fonte": "portal",
          "codigo": "BRA-11485",
          "verificadoEm": "2026-12-02"
        },
        "excelsior": {
          "planilha": "produtor",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "justos": {
          "planilha": "nao_tem_interesse",
          "verificado": "nao_tem_interesse",
          "fonte": "portal",
          "codigo": "JUS-11513",
          "verificadoEm": "2026-12-02"
        },
        "youse": {
          "planilha": "cadastrado",
          "verificado": "outra_assessoria",
          "fonte": "portal",
          "codigo": "YOU-21914",
          "verificadoEm": "2026-12-02"
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000037",
      "nome": "FORTALEZA DO SUL CORRETORA DE SEGUROS LTDA",
      "nomeFantasia": null,
      "cnpj": "10.137.869/0001-46",
      "susep": "202295084",
      "cidade": "Vitória",
      "bairro": "Praia do Canto",
      "uf": "ES",
      "etapa": "ativo",
      "responsavel": "A distribuir",
      "situacaoReceita": "ATIVA",
      "susepSituacao": "ATIVO",
      "ultimaVisita": "2026-10-15",
      "proximaVisita": "2026-12-03",
      "contatos": [
        {
          "nome": "Renata Caldas",
          "telefone": "(27) 99712-4492",
          "email": "renata.caldas@corretora-exemplo.com.br"
        },
        {
          "nome": "Diego Moreira",
          "telefone": "(27) 99735-4545",
          "email": "diego.moreira@corretora-exemplo.com.br"
        }
      ],
      "interacoes": [
        {
          "em": "2026-11-18",
          "texto": "Retorno via WhatsApp confirmando interesse em migrar produção de outra assessoria."
        }
      ],
      "vinculos": {
        "suhai": {
          "planilha": "em_processo",
          "verificado": "produtor",
          "fonte": "portal",
          "codigo": "SUH-21855",
          "verificadoEm": "2026-12-02"
        },
        "ezze": {
          "planilha": "sem_cadastro",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "justos": {
          "planilha": "produtor",
          "verificado": "filial",
          "fonte": "portal",
          "codigo": "JUS-21888",
          "verificadoEm": "2026-12-02"
        },
        "sompo": {
          "planilha": "outra_assessoria",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "axa": {
          "planilha": "em_processo",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "metlife": {
          "planilha": "sem_cadastro",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000038",
      "nome": "RAIO DE SOL CORRETORA DE SEGUROS LTDA",
      "nomeFantasia": "Raio de Sol",
      "cnpj": "10.138.206/0001-46",
      "susep": "202303003",
      "cidade": "Vila Velha",
      "bairro": "Coqueiral de Itaparica",
      "uf": "ES",
      "etapa": "ativo",
      "responsavel": "A distribuir",
      "situacaoReceita": "ATIVA",
      "susepSituacao": "ATIVO",
      "ultimaVisita": "2026-10-14",
      "proximaVisita": "2026-12-24",
      "contatos": [
        {
          "nome": "Thiago Nogueira",
          "telefone": "(27) 99729-4589",
          "email": "thiago.nogueira@corretora-exemplo.com.br"
        }
      ],
      "interacoes": [
        {
          "em": "2026-11-17",
          "texto": "Pendência de documentação SUSEP sinalizada; corretora vai encaminhar certidão atualizada."
        },
        {
          "em": "2026-10-20",
          "texto": "Tentativa de contato telefônico sem sucesso; recado deixado com recepção."
        }
      ],
      "vinculos": {
        "suhai": {
          "planilha": "cadastrado",
          "verificado": "cadastrado",
          "fonte": "portal",
          "codigo": "SUH-11554",
          "verificadoEm": "2026-12-02"
        },
        "ezze": {
          "planilha": "em_processo",
          "verificado": "em_processo",
          "fonte": "portal",
          "codigo": "EZZ-11561",
          "verificadoEm": "2026-12-02"
        },
        "pottencial": {
          "planilha": "nao_tem_interesse",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "darwin": {
          "planilha": "nao_verificado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "zurich": {
          "planilha": "nao_aprovado",
          "verificado": "nao_aprovado",
          "fonte": "portal",
          "codigo": "ZUR-11617",
          "verificadoEm": "2026-12-02"
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000039",
      "nome": "GUARDIAO CAPIXABA CORRETORA DE SEGUROS LTDA",
      "nomeFantasia": "Guardião",
      "cnpj": "10.139.243/0001-79",
      "susep": "202310922",
      "cidade": "Serra",
      "bairro": "Colina de Laranjeiras",
      "uf": "ES",
      "etapa": "ativo",
      "responsavel": "Marina Costa",
      "situacaoReceita": "SUSPENSA",
      "susepSituacao": "SUSPENSO",
      "ultimaVisita": "2026-10-13",
      "proximaVisita": "2026-12-25",
      "contatos": [
        {
          "nome": "Carla Siqueira",
          "telefone": "(27) 99746-4686",
          "email": "carla.siqueira@corretora-exemplo.com.br"
        }
      ],
      "interacoes": [
        {
          "em": "2026-11-16",
          "texto": "Acompanhamento trimestral realizado; carteira ativa e com boa conversão em Auto."
        },
        {
          "em": "2026-10-19",
          "texto": "Contato por telefone para alinhar renovação de carteira Auto e cotação frota."
        },
        {
          "em": "2026-09-21",
          "texto": "Enviada tabela de comissionamento 2026 e kit de boas-vindas Bradesco/Zurich."
        }
      ],
      "vinculos": {
        "bradesco": {
          "planilha": "outra_assessoria",
          "verificado": "outra_assessoria",
          "fonte": "portal",
          "codigo": "BRA-11578",
          "verificadoEm": "2026-12-02"
        },
        "suhai": {
          "planilha": "nao_aprovado",
          "verificado": "nao_aprovado",
          "fonte": "portal",
          "codigo": "SUH-11585",
          "verificadoEm": "2026-12-02"
        },
        "ezze": {
          "planilha": "cadastrado",
          "verificado": "cadastrado",
          "fonte": "portal",
          "codigo": "EZZ-11592",
          "verificadoEm": "2026-12-02"
        },
        "excelsior": {
          "planilha": "em_processo",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "justos": {
          "planilha": "sem_cadastro",
          "verificado": "sem_cadastro",
          "fonte": "portal",
          "codigo": "JUS-11606",
          "verificadoEm": "2026-12-02"
        },
        "mapfre": {
          "planilha": "cadastrado",
          "verificado": "cadastrado",
          "fonte": "csv",
          "codigo": "MAP-11613",
          "verificadoEm": "2026-12-02"
        },
        "pottencial": {
          "planilha": "produtor",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "sompo": {
          "planilha": "cadastrado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000040",
      "nome": "TRILHA SEGURA CORRETORA DE SEGUROS LTDA",
      "nomeFantasia": "Trilha Segura",
      "cnpj": "10.140.280/0001-07",
      "susep": "202318841",
      "cidade": "Cariacica",
      "bairro": "Itacibá",
      "uf": "ES",
      "etapa": "ativo",
      "responsavel": "Rafael Duarte",
      "situacaoReceita": "ATIVA",
      "susepSituacao": "ATIVO",
      "ultimaVisita": "2026-10-12",
      "proximaVisita": null,
      "contatos": [
        {
          "nome": "Bruno Teles",
          "telefone": "(27) 99763-4783",
          "email": "bruno.teles@corretora-exemplo.com.br"
        },
        {
          "nome": "Vanessa Couto",
          "telefone": "(27) 99786-4836",
          "email": null
        }
      ],
      "interacoes": [
        {
          "em": "2026-11-15",
          "texto": "Tentativa de contato telefônico sem sucesso; recado deixado com recepção."
        },
        {
          "em": "2026-10-18",
          "texto": "Visita presencial no escritório; corretor interessado em ativar cadastro na Ezze e Suhai."
        },
        {
          "em": "2026-09-20",
          "texto": "Reunião rápida sobre produção mensal; pediu suporte para emissão residencial."
        },
        {
          "em": "2026-08-23",
          "texto": "Pendência de documentação SUSEP sinalizada; corretora vai encaminhar certidão atualizada."
        }
      ],
      "vinculos": {
        "bradesco": {
          "planilha": "filial",
          "verificado": "filial",
          "fonte": "portal",
          "codigo": "BRA-11609",
          "verificadoEm": "2026-12-02"
        },
        "excelsior": {
          "planilha": "cadastrado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "justos": {
          "planilha": "em_processo",
          "verificado": "produtor",
          "fonte": "portal",
          "codigo": "JUS-21975",
          "verificadoEm": "2026-12-02"
        },
        "mapfre": {
          "planilha": "sem_cadastro",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "pottencial": {
          "planilha": "cadastrado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "darwin": {
          "planilha": "produtor",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "sompo": {
          "planilha": "nao_tem_interesse",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "zurich": {
          "planilha": "filial",
          "verificado": "filial",
          "fonte": "portal",
          "codigo": "ZUR-11679",
          "verificadoEm": "2026-12-02"
        },
        "axa": {
          "planilha": "outra_assessoria",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000041",
      "nome": "SANTA CLARA CORRETORA E ADMINISTRADORA DE SEGUROS LTDA",
      "nomeFantasia": "Santa Clara",
      "cnpj": "10.141.317/0001-10",
      "susep": "202326760",
      "cidade": "Cachoeiro de Itapemirim",
      "bairro": "Gilberto Machado",
      "uf": "ES",
      "etapa": "ativo",
      "responsavel": "Camila Rocha",
      "situacaoReceita": "ATIVA",
      "susepSituacao": "ATIVO",
      "ultimaVisita": "2026-10-11",
      "proximaVisita": "2026-11-26",
      "contatos": [
        {
          "nome": "Fernanda Lemos",
          "telefone": "(28) 99780-4880",
          "email": "fernanda.lemos@corretora-exemplo.com.br"
        }
      ],
      "interacoes": [
        {
          "em": "2026-11-14",
          "texto": "Contato por telefone para alinhar renovação de carteira Auto e cotação frota."
        }
      ],
      "vinculos": {
        "bradesco": {
          "planilha": "cadastrado",
          "verificado": "cadastrado",
          "fonte": "portal",
          "codigo": "BRA-11640",
          "verificadoEm": "2026-12-02"
        },
        "suhai": {
          "planilha": "filial",
          "verificado": "filial",
          "fonte": "portal",
          "codigo": "SUH-11647",
          "verificadoEm": "2026-12-02"
        },
        "excelsior": {
          "planilha": "nao_aprovado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "mapfre": {
          "planilha": "em_processo",
          "verificado": "filial",
          "fonte": "csv",
          "codigo": "MAP-22015",
          "verificadoEm": "2026-12-02"
        },
        "darwin": {
          "planilha": "cadastrado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "sompo": {
          "planilha": "produtor",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "youse": {
          "planilha": "nao_tem_interesse",
          "verificado": "nao_tem_interesse",
          "fonte": "portal",
          "codigo": "YOU-11703",
          "verificadoEm": "2026-12-02"
        },
        "zurich": {
          "planilha": "cadastrado",
          "verificado": "cadastrado",
          "fonte": "portal",
          "codigo": "ZUR-11710",
          "verificadoEm": "2026-12-02"
        },
        "axa": {
          "planilha": "nao_verificado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "metlife": {
          "planilha": "outra_assessoria",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000042",
      "nome": "BOM PORTO CORRETORA DE SEGUROS LTDA",
      "nomeFantasia": "Bom Porto",
      "cnpj": "10.142.354/0001-34",
      "susep": "202334679",
      "cidade": "Linhares",
      "bairro": "Três Barras",
      "uf": "ES",
      "etapa": "em_contato",
      "responsavel": "Lucas Peixoto",
      "situacaoReceita": "ATIVA",
      "susepSituacao": "ATIVO",
      "ultimaVisita": "2026-10-10",
      "proximaVisita": "2026-12-08",
      "contatos": [
        {
          "nome": "Gustavo Viana",
          "telefone": "(27) 99797-4977",
          "email": "gustavo.viana@corretora-exemplo.com.br"
        }
      ],
      "interacoes": [],
      "vinculos": {
        "suhai": {
          "planilha": "cadastrado",
          "verificado": "cadastrado",
          "fonte": "portal",
          "codigo": "SUH-11678",
          "verificadoEm": "2026-12-02"
        },
        "ezze": {
          "planilha": "filial",
          "verificado": "filial",
          "fonte": "portal",
          "codigo": "EZZ-11685",
          "verificadoEm": "2026-12-02"
        },
        "excelsior": {
          "planilha": "outra_assessoria",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "mapfre": {
          "planilha": "cadastrado",
          "verificado": "sem_cadastro",
          "fonte": "csv",
          "codigo": null,
          "verificadoEm": "2026-12-02"
        },
        "sompo": {
          "planilha": "cadastrado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "metlife": {
          "planilha": "filial",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000043",
      "nome": "ESCUDO REAL CORRETORA DE SEGUROS LTDA",
      "nomeFantasia": "Escudo Real",
      "cnpj": "10.143.391/0001-67",
      "susep": "202342598",
      "cidade": "Colatina",
      "bairro": "São Silvano",
      "uf": "ES",
      "etapa": "prospecto",
      "responsavel": "A distribuir",
      "situacaoReceita": "ATIVA",
      "susepSituacao": "ATIVO",
      "ultimaVisita": "2026-10-09",
      "proximaVisita": "2026-12-29",
      "contatos": [],
      "interacoes": [
        {
          "em": "2026-11-12",
          "texto": "Enviada tabela de comissionamento 2026 e kit de boas-vindas Bradesco/Zurich."
        },
        {
          "em": "2026-10-15",
          "texto": "Retorno via WhatsApp confirmando interesse em migrar produção de outra assessoria."
        },
        {
          "em": "2026-09-17",
          "texto": "Acompanhamento trimestral realizado; carteira ativa e com boa conversão em Auto."
        }
      ],
      "vinculos": {
        "pottencial": {
          "planilha": "cadastrado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "sompo": {
          "planilha": "sem_cadastro",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "zurich": {
          "planilha": "produtor",
          "verificado": "produtor",
          "fonte": "portal",
          "codigo": "ZUR-11772",
          "verificadoEm": "2026-12-02"
        },
        "metlife": {
          "planilha": "nao_verificado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000044",
      "nome": "MATA ATLANTICA CORRETORA DE SEGUROS LTDA",
      "nomeFantasia": "Mata Atlântica",
      "cnpj": "10.144.428/0001-71",
      "susep": "202350517",
      "cidade": "Guarapari",
      "bairro": "Muquiçaba",
      "uf": "ES",
      "etapa": "ativo",
      "responsavel": "A distribuir",
      "situacaoReceita": "ATIVA",
      "susepSituacao": "ATIVO",
      "ultimaVisita": "2026-10-08",
      "proximaVisita": "2026-12-30",
      "contatos": [
        {
          "nome": "Diego Moreira",
          "telefone": "(27) 99831-5171",
          "email": "diego.moreira@corretora-exemplo.com.br"
        }
      ],
      "interacoes": [
        {
          "em": "2026-11-11",
          "texto": "Reunião rápida sobre produção mensal; pediu suporte para emissão residencial."
        },
        {
          "em": "2026-10-14",
          "texto": "Pendência de documentação SUSEP sinalizada; corretora vai encaminhar certidão atualizada."
        },
        {
          "em": "2026-09-16",
          "texto": "Tentativa de contato telefônico sem sucesso; recado deixado com recepção."
        },
        {
          "em": "2026-08-19",
          "texto": "Visita presencial no escritório; corretor interessado em ativar cadastro na Ezze e Suhai."
        }
      ],
      "vinculos": {
        "bradesco": {
          "planilha": "cadastrado",
          "verificado": "sem_cadastro",
          "fonte": "portal",
          "codigo": null,
          "verificadoEm": "2026-12-02"
        },
        "excelsior": {
          "planilha": "cadastrado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "mapfre": {
          "planilha": "outra_assessoria",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "pottencial": {
          "planilha": "nao_aprovado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "axa": {
          "planilha": "produtor",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "metlife": {
          "planilha": "nao_tem_interesse",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000045",
      "nome": "PEDRA AZUL CONSULTORIA E SEGUROS LTDA",
      "nomeFantasia": "Pedra Azul",
      "cnpj": "10.145.465/0001-04",
      "susep": null,
      "cidade": "São Mateus",
      "bairro": "Guriri",
      "uf": "ES",
      "etapa": "prospecto",
      "responsavel": "A distribuir",
      "situacaoReceita": "ATIVA",
      "susepSituacao": null,
      "ultimaVisita": null,
      "proximaVisita": null,
      "contatos": [
        {
          "nome": "Aline Vasconcelos",
          "telefone": "(27) 99848-5268",
          "email": "aline.vasconcelos@corretora-exemplo.com.br"
        }
      ],
      "interacoes": [
        {
          "em": "2026-11-10",
          "texto": "Retorno via WhatsApp confirmando interesse em migrar produção de outra assessoria."
        }
      ],
      "vinculos": {
        "bradesco": {
          "planilha": "sem_cadastro",
          "verificado": "filial",
          "fonte": "portal",
          "codigo": "BRA-22076",
          "verificadoEm": "2026-12-02"
        },
        "darwin": {
          "planilha": "nao_verificado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "youse": {
          "planilha": "em_processo",
          "verificado": "em_processo",
          "fonte": "portal",
          "codigo": "YOU-11827",
          "verificadoEm": "2026-12-02"
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000046",
      "nome": "CONQUISTA CAPIXABA CORRETORA DE SEGUROS LTDA",
      "nomeFantasia": null,
      "cnpj": "10.146.502/0001-99",
      "susep": "202366355",
      "cidade": "Aracruz",
      "bairro": "Centro",
      "uf": "ES",
      "etapa": "ativo",
      "responsavel": "Marina Costa",
      "situacaoReceita": "ATIVA",
      "susepSituacao": "ATIVO",
      "ultimaVisita": "2026-10-06",
      "proximaVisita": "2026-11-21",
      "contatos": [
        {
          "nome": "Marcelo Peçanha",
          "telefone": "(27) 99865-5365",
          "email": "marcelo.pecanha@corretora-exemplo.com.br"
        },
        {
          "nome": "Beatriz Alencar",
          "telefone": "(27) 99888-5418",
          "email": null
        }
      ],
      "interacoes": [
        {
          "em": "2026-11-24",
          "texto": "Pendência de documentação SUSEP sinalizada; corretora vai encaminhar certidão atualizada."
        },
        {
          "em": "2026-10-27",
          "texto": "Tentativa de contato telefônico sem sucesso; recado deixado com recepção."
        }
      ],
      "vinculos": {
        "bradesco": {
          "planilha": "em_processo",
          "verificado": "em_processo",
          "fonte": "portal",
          "codigo": "BRA-11795",
          "verificadoEm": "2026-12-02"
        },
        "suhai": {
          "planilha": "sem_cadastro",
          "verificado": "sem_cadastro",
          "fonte": "portal",
          "codigo": "SUH-11802",
          "verificadoEm": "2026-12-02"
        },
        "justos": {
          "planilha": "nao_tem_interesse",
          "verificado": "nao_tem_interesse",
          "fonte": "portal",
          "codigo": "JUS-11823",
          "verificadoEm": "2026-12-02"
        },
        "mapfre": {
          "planilha": "cadastrado",
          "verificado": "sem_cadastro",
          "fonte": "csv",
          "codigo": null,
          "verificadoEm": "2026-12-02"
        },
        "pottencial": {
          "planilha": "filial",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "darwin": {
          "planilha": "nao_verificado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "youse": {
          "planilha": "cadastrado",
          "verificado": "cadastrado",
          "fonte": "portal",
          "codigo": "YOU-11858",
          "verificadoEm": "2026-12-02"
        },
        "zurich": {
          "planilha": "em_processo",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "axa": {
          "planilha": "sem_cadastro",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "metlife": {
          "planilha": "cadastrado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000047",
      "nome": "CAMINHO SEGURO CORRETORA DE SEGUROS LTDA",
      "nomeFantasia": "Caminho Seguro",
      "cnpj": "10.147.539/0001-31",
      "susep": "202374274",
      "cidade": "Domingos Martins",
      "bairro": "Campinho",
      "uf": "ES",
      "etapa": "ativo",
      "responsavel": "Rafael Duarte",
      "situacaoReceita": "INAPTA",
      "susepSituacao": "ATIVO",
      "ultimaVisita": "2026-10-05",
      "proximaVisita": "2026-12-07",
      "contatos": [
        {
          "nome": "Vanessa Couto",
          "telefone": "(27) 99882-5462",
          "email": "vanessa.couto@corretora-exemplo.com.br"
        }
      ],
      "interacoes": [
        {
          "em": "2026-11-23",
          "texto": "Acompanhamento trimestral realizado; carteira ativa e com boa conversão em Auto."
        },
        {
          "em": "2026-10-26",
          "texto": "Contato por telefone para alinhar renovação de carteira Auto e cotação frota."
        },
        {
          "em": "2026-09-28",
          "texto": "Enviada tabela de comissionamento 2026 e kit de boas-vindas Bradesco/Zurich."
        }
      ],
      "vinculos": {
        "bradesco": {
          "planilha": "cadastrado",
          "verificado": "cadastrado",
          "fonte": "portal",
          "codigo": "BRA-11826",
          "verificadoEm": "2026-12-02"
        },
        "suhai": {
          "planilha": "em_processo",
          "verificado": "em_processo",
          "fonte": "portal",
          "codigo": "SUH-11833",
          "verificadoEm": "2026-12-02"
        },
        "ezze": {
          "planilha": "sem_cadastro",
          "verificado": "sem_cadastro",
          "fonte": "portal",
          "codigo": "EZZ-11840",
          "verificadoEm": "2026-12-02"
        },
        "mapfre": {
          "planilha": "nao_tem_interesse",
          "verificado": "nao_tem_interesse",
          "fonte": "csv",
          "codigo": "MAP-11861",
          "verificadoEm": "2026-12-02"
        },
        "darwin": {
          "planilha": "filial",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "sompo": {
          "planilha": "outra_assessoria",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "youse": {
          "planilha": "nao_aprovado",
          "verificado": "nao_aprovado",
          "fonte": "portal",
          "codigo": "YOU-11889",
          "verificadoEm": "2026-12-02"
        },
        "zurich": {
          "planilha": "cadastrado",
          "verificado": "cadastrado",
          "fonte": "portal",
          "codigo": "ZUR-11896",
          "verificadoEm": "2026-12-02"
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000048",
      "nome": "VENTANIA CORRETORA DE SEGUROS LTDA",
      "nomeFantasia": null,
      "cnpj": "10.148.576/0001-64",
      "susep": "202382193",
      "cidade": "Viana",
      "bairro": "Marcílio de Noronha",
      "uf": "ES",
      "etapa": "ativo",
      "responsavel": "Camila Rocha",
      "situacaoReceita": "ATIVA",
      "susepSituacao": "ATIVO",
      "ultimaVisita": "2026-10-04",
      "proximaVisita": "2027-01-03",
      "contatos": [
        {
          "nome": "Rodrigo Faria",
          "telefone": "(27) 99899-5559",
          "email": "rodrigo.faria@corretora-exemplo.com.br"
        }
      ],
      "interacoes": [],
      "vinculos": {
        "excelsior": {
          "planilha": "sem_cadastro",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "justos": {
          "planilha": "cadastrado",
          "verificado": "cadastrado",
          "fonte": "portal",
          "codigo": "JUS-11885",
          "verificadoEm": "2026-12-02"
        },
        "pottencial": {
          "planilha": "nao_tem_interesse",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "darwin": {
          "planilha": "cadastrado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "youse": {
          "planilha": "outra_assessoria",
          "verificado": "outra_assessoria",
          "fonte": "portal",
          "codigo": "YOU-11920",
          "verificadoEm": "2026-12-02"
        },
        "metlife": {
          "planilha": "em_processo",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000049",
      "nome": "PARQUE DAS PALMEIRAS CORRETORA DE SEGUROS LTDA",
      "nomeFantasia": "Parque Palmeiras",
      "cnpj": "10.149.613/0001-59",
      "susep": "202390112",
      "cidade": "Vitória",
      "bairro": "Centro",
      "uf": "ES",
      "etapa": "ativo",
      "responsavel": "Lucas Peixoto",
      "situacaoReceita": "ATIVA",
      "susepSituacao": "ATIVO",
      "ultimaVisita": "2026-10-03",
      "proximaVisita": "2027-01-04",
      "contatos": [
        {
          "nome": "Patrícia Sales",
          "telefone": "(27) 99916-5656",
          "email": "patricia.sales@corretora-exemplo.com.br"
        },
        {
          "nome": "Eduardo Rangel",
          "telefone": "(27) 99939-5709",
          "email": "eduardo.rangel@corretora-exemplo.com.br"
        }
      ],
      "interacoes": [
        {
          "em": "2026-11-21",
          "texto": "Contato por telefone para alinhar renovação de carteira Auto e cotação frota."
        }
      ],
      "vinculos": {
        "ezze": {
          "planilha": "cadastrado",
          "verificado": "cadastrado",
          "fonte": "portal",
          "codigo": "EZZ-11902",
          "verificadoEm": "2026-12-02"
        },
        "justos": {
          "planilha": "sem_cadastro",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "mapfre": {
          "planilha": "cadastrado",
          "verificado": "em_processo",
          "fonte": "csv",
          "codigo": "MAP-22247",
          "verificadoEm": "2026-12-02"
        },
        "darwin": {
          "planilha": "nao_tem_interesse",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "sompo": {
          "planilha": "cadastrado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "youse": {
          "planilha": "filial",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "metlife": {
          "planilha": "cadastrado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000050",
      "nome": "MARESIA CORRETORA DE SEGUROS LTDA",
      "nomeFantasia": "Maresia",
      "cnpj": "10.150.650/0001-87",
      "susep": "202398031",
      "cidade": "Vila Velha",
      "bairro": "Coqueiral de Itaparica",
      "uf": "ES",
      "etapa": "prospecto",
      "responsavel": "A distribuir",
      "situacaoReceita": "ATIVA",
      "susepSituacao": "ATIVO",
      "ultimaVisita": "2026-10-02",
      "proximaVisita": null,
      "contatos": [
        {
          "nome": "Henrique Bastos",
          "telefone": "(27) 99933-5753",
          "email": "henrique.bastos@corretora-exemplo.com.br"
        }
      ],
      "interacoes": [
        {
          "em": "2026-11-20",
          "texto": "Visita presencial no escritório; corretor interessado em ativar cadastro na Ezze e Suhai."
        },
        {
          "em": "2026-10-23",
          "texto": "Reunião rápida sobre produção mensal; pediu suporte para emissão residencial."
        }
      ],
      "vinculos": {
        "suhai": {
          "planilha": "outra_assessoria",
          "verificado": "outra_assessoria",
          "fonte": "portal",
          "codigo": "SUH-11926",
          "verificadoEm": "2026-12-02"
        },
        "justos": {
          "planilha": "em_processo",
          "verificado": "em_processo",
          "fonte": "portal",
          "codigo": "JUS-11947",
          "verificadoEm": "2026-12-02"
        },
        "pottencial": {
          "planilha": "nao_verificado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "darwin": {
          "planilha": "produtor",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "youse": {
          "planilha": "cadastrado",
          "verificado": "cadastrado",
          "fonte": "portal",
          "codigo": "YOU-11982",
          "verificadoEm": "2026-12-02"
        },
        "axa": {
          "planilha": "outra_assessoria",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000051",
      "nome": "SOL NASCENTE CORRETORA DE SEGUROS LTDA",
      "nomeFantasia": "Sol Nascente",
      "cnpj": "10.151.687/0001-20",
      "susep": "202405950",
      "cidade": "Serra",
      "bairro": "Colina de Laranjeiras",
      "uf": "ES",
      "etapa": "ativo",
      "responsavel": "A distribuir",
      "situacaoReceita": "ATIVA",
      "susepSituacao": "ATIVO",
      "ultimaVisita": "2026-10-01",
      "proximaVisita": "2026-11-16",
      "contatos": [
        {
          "nome": "Cláudia Ribeiro",
          "telefone": "(27) 99950-5850",
          "email": "claudia.ribeiro@corretora-exemplo.com.br"
        }
      ],
      "interacoes": [
        {
          "em": "2026-11-19",
          "texto": "Enviada tabela de comissionamento 2026 e kit de boas-vindas Bradesco/Zurich."
        },
        {
          "em": "2026-10-22",
          "texto": "Retorno via WhatsApp confirmando interesse em migrar produção de outra assessoria."
        },
        {
          "em": "2026-09-24",
          "texto": "Acompanhamento trimestral realizado; carteira ativa e com boa conversão em Auto."
        }
      ],
      "vinculos": {
        "bradesco": {
          "planilha": "cadastrado",
          "verificado": "nao_aprovado",
          "fonte": "portal",
          "codigo": "BRA-22250",
          "verificadoEm": "2026-12-02"
        },
        "suhai": {
          "planilha": "filial",
          "verificado": "filial",
          "fonte": "portal",
          "codigo": "SUH-11957",
          "verificadoEm": "2026-12-02"
        },
        "excelsior": {
          "planilha": "nao_verificado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "mapfre": {
          "planilha": "em_processo",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "sompo": {
          "planilha": "nao_verificado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "zurich": {
          "planilha": "cadastrado",
          "verificado": "em_processo",
          "fonte": "portal",
          "codigo": "ZUR-22360",
          "verificadoEm": "2026-12-02"
        },
        "metlife": {
          "planilha": "nao_verificado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000052",
      "nome": "ALTO MAR CORRETORA E BENEFICIOS LTDA",
      "nomeFantasia": "Alto Mar",
      "cnpj": "10.152.724/0001-14",
      "susep": "202413869",
      "cidade": null,
      "bairro": null,
      "uf": "ES",
      "etapa": "ativo",
      "responsavel": "A distribuir",
      "situacaoReceita": "ATIVA",
      "susepSituacao": "ATIVO",
      "ultimaVisita": "2026-09-30",
      "proximaVisita": "2026-12-06",
      "contatos": [
        {
          "nome": "Fábio Rezende",
          "telefone": "(27) 99967-5947",
          "email": "fabio.rezende@corretora-exemplo.com.br"
        },
        {
          "nome": "Carla Siqueira",
          "telefone": "(27) 99990-6000",
          "email": null
        }
      ],
      "interacoes": [
        {
          "em": "2026-11-18",
          "texto": "Reunião rápida sobre produção mensal; pediu suporte para emissão residencial."
        },
        {
          "em": "2026-10-21",
          "texto": "Pendência de documentação SUSEP sinalizada; corretora vai encaminhar certidão atualizada."
        },
        {
          "em": "2026-09-23",
          "texto": "Tentativa de contato telefônico sem sucesso; recado deixado com recepção."
        },
        {
          "em": "2026-08-26",
          "texto": "Visita presencial no escritório; corretor interessado em ativar cadastro na Ezze e Suhai."
        }
      ],
      "vinculos": {
        "suhai": {
          "planilha": "cadastrado",
          "verificado": "cadastrado",
          "fonte": "portal",
          "codigo": "SUH-11988",
          "verificadoEm": "2026-12-02"
        },
        "ezze": {
          "planilha": "filial",
          "verificado": "filial",
          "fonte": "portal",
          "codigo": "EZZ-11995",
          "verificadoEm": "2026-12-02"
        },
        "excelsior": {
          "planilha": "outra_assessoria",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "justos": {
          "planilha": "nao_aprovado",
          "verificado": "filial",
          "fonte": "portal",
          "codigo": "JUS-22323",
          "verificadoEm": "2026-12-02"
        },
        "darwin": {
          "planilha": "sem_cadastro",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "youse": {
          "planilha": "produtor",
          "verificado": "produtor",
          "fonte": "portal",
          "codigo": "YOU-12044",
          "verificadoEm": "2026-12-02"
        },
        "zurich": {
          "planilha": "nao_tem_interesse",
          "verificado": "nao_tem_interesse",
          "fonte": "portal",
          "codigo": "ZUR-12051",
          "verificadoEm": "2026-12-02"
        },
        "metlife": {
          "planilha": "filial",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000053",
      "nome": "VITORIA REGIA CORRETORA DE SEGUROS LTDA",
      "nomeFantasia": "Vitória Régia",
      "cnpj": "10.153.761/0001-47",
      "susep": "202421788",
      "cidade": "Cachoeiro de Itapemirim",
      "bairro": "Centro",
      "uf": "ES",
      "etapa": "ativo",
      "responsavel": "Marina Costa",
      "situacaoReceita": "ATIVA",
      "susepSituacao": null,
      "ultimaVisita": "2026-09-29",
      "proximaVisita": "2026-12-14",
      "contatos": [
        {
          "nome": "Beatriz Alencar",
          "telefone": "(28) 99984-6044",
          "email": "beatriz.alencar@corretora-exemplo.com.br"
        }
      ],
      "interacoes": [
        {
          "em": "2026-11-17",
          "texto": "Retorno via WhatsApp confirmando interesse em migrar produção de outra assessoria."
        }
      ],
      "vinculos": {
        "ezze": {
          "planilha": "cadastrado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "excelsior": {
          "planilha": "filial",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "justos": {
          "planilha": "outra_assessoria",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "pottencial": {
          "planilha": "cadastrado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "sompo": {
          "planilha": "sem_cadastro",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "youse": {
          "planilha": "cadastrado",
          "verificado": "sem_cadastro",
          "fonte": "portal",
          "codigo": null,
          "verificadoEm": "2026-12-02"
        },
        "zurich": {
          "planilha": "produtor",
          "verificado": "filial",
          "fonte": "portal",
          "codigo": "ZUR-22418",
          "verificadoEm": "2026-12-02"
        },
        "metlife": {
          "planilha": "cadastrado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000054",
      "nome": "PLANALTO SUL CORRETORA DE SEGUROS LTDA",
      "nomeFantasia": null,
      "cnpj": "10.154.798/0001-90",
      "susep": "202429707",
      "cidade": "Linhares",
      "bairro": "Colina",
      "uf": "ES",
      "etapa": "ativo",
      "responsavel": "Rafael Duarte",
      "situacaoReceita": "ATIVA",
      "susepSituacao": "ATIVO",
      "ultimaVisita": "2026-09-28",
      "proximaVisita": "2026-12-15",
      "contatos": [
        {
          "nome": "Leonardo Prado",
          "telefone": "(27) 99102-6141",
          "email": "leonardo.prado@corretora-exemplo.com.br"
        }
      ],
      "interacoes": [],
      "vinculos": {
        "bradesco": {
          "planilha": "cadastrado",
          "verificado": "cadastrado",
          "fonte": "portal",
          "codigo": "BRA-12043",
          "verificadoEm": "2026-12-02"
        },
        "excelsior": {
          "planilha": "nao_verificado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "mapfre": {
          "planilha": "outra_assessoria",
          "verificado": "outra_assessoria",
          "fonte": "csv",
          "codigo": "MAP-12078",
          "verificadoEm": "2026-12-02"
        },
        "pottencial": {
          "planilha": "nao_aprovado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "darwin": {
          "planilha": "cadastrado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "sompo": {
          "planilha": "em_processo",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "axa": {
          "planilha": "produtor",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000055",
      "nome": "CASCATA CORRETORA DE SEGUROS LTDA",
      "nomeFantasia": "Cascata",
      "cnpj": "10.155.835/0001-84",
      "susep": "202437626",
      "cidade": "Colatina",
      "bairro": "São Silvano",
      "uf": "ES",
      "etapa": "encerrado",
      "responsavel": "Camila Rocha",
      "situacaoReceita": "ATIVA",
      "susepSituacao": "ATIVO",
      "ultimaVisita": null,
      "proximaVisita": null,
      "contatos": [
        {
          "nome": "Tatiana Moura",
          "telefone": "(27) 99119-6238",
          "email": "tatiana.moura@corretora-exemplo.com.br"
        },
        {
          "nome": "Gustavo Viana",
          "telefone": "(27) 99142-6291",
          "email": "gustavo.viana@corretora-exemplo.com.br"
        }
      ],
      "interacoes": [
        {
          "em": "2026-11-15",
          "texto": "Acompanhamento trimestral realizado; carteira ativa e com boa conversão em Auto."
        },
        {
          "em": "2026-10-18",
          "texto": "Contato por telefone para alinhar renovação de carteira Auto e cotação frota."
        },
        {
          "em": "2026-09-20",
          "texto": "Enviada tabela de comissionamento 2026 e kit de boas-vindas Bradesco/Zurich."
        }
      ],
      "vinculos": {
        "suhai": {
          "planilha": "cadastrado",
          "verificado": "cadastrado",
          "fonte": "portal",
          "codigo": "SUH-12081",
          "verificadoEm": "2026-12-02"
        },
        "justos": {
          "planilha": "cadastrado",
          "verificado": "cadastrado",
          "fonte": "portal",
          "codigo": "JUS-12102",
          "verificadoEm": "2026-12-02"
        },
        "mapfre": {
          "planilha": "filial",
          "verificado": "filial",
          "fonte": "csv",
          "codigo": "MAP-12109",
          "verificadoEm": "2026-12-02"
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000056",
      "nome": "BELA VISTA CAPIXABA CORRETORA DE SEGUROS LTDA",
      "nomeFantasia": "Bela Vista",
      "cnpj": "10.156.872/0001-15",
      "susep": "202445545",
      "cidade": "Guarapari",
      "bairro": "Muquiçaba",
      "uf": "ES",
      "etapa": "ativo",
      "responsavel": "Lucas Peixoto",
      "situacaoReceita": "ATIVA",
      "susepSituacao": "ATIVO",
      "ultimaVisita": "2026-09-26",
      "proximaVisita": "2026-11-29",
      "contatos": [],
      "interacoes": [
        {
          "em": "2026-11-14",
          "texto": "Tentativa de contato telefônico sem sucesso; recado deixado com recepção."
        },
        {
          "em": "2026-10-17",
          "texto": "Visita presencial no escritório; corretor interessado em ativar cadastro na Ezze e Suhai."
        },
        {
          "em": "2026-09-19",
          "texto": "Reunião rápida sobre produção mensal; pediu suporte para emissão residencial."
        },
        {
          "em": "2026-08-22",
          "texto": "Pendência de documentação SUSEP sinalizada; corretora vai encaminhar certidão atualizada."
        }
      ],
      "vinculos": {
        "bradesco": {
          "planilha": "em_processo",
          "verificado": "em_processo",
          "fonte": "portal",
          "codigo": "BRA-12105",
          "verificadoEm": "2026-12-02"
        },
        "suhai": {
          "planilha": "sem_cadastro",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "ezze": {
          "planilha": "cadastrado",
          "verificado": "cadastrado",
          "fonte": "portal",
          "codigo": "EZZ-12119",
          "verificadoEm": "2026-12-02"
        },
        "mapfre": {
          "planilha": "cadastrado",
          "verificado": "cadastrado",
          "fonte": "csv",
          "codigo": "MAP-12140",
          "verificadoEm": "2026-12-02"
        },
        "darwin": {
          "planilha": "outra_assessoria",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "sompo": {
          "planilha": "nao_aprovado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "youse": {
          "planilha": "cadastrado",
          "verificado": "nao_aprovado",
          "fonte": "portal",
          "codigo": "YOU-22494",
          "verificadoEm": "2026-12-02"
        },
        "zurich": {
          "planilha": "em_processo",
          "verificado": "em_processo",
          "fonte": "portal",
          "codigo": "ZUR-12175",
          "verificadoEm": "2026-12-02"
        },
        "axa": {
          "planilha": "sem_cadastro",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000057",
      "nome": "PASSO FIRME CORRETORA DE SEGUROS LTDA",
      "nomeFantasia": "Passo Firme",
      "cnpj": "10.157.209/0001-27",
      "susep": "202453464",
      "cidade": "São Mateus",
      "bairro": "Guriri",
      "uf": "ES",
      "etapa": "prospecto",
      "responsavel": "A distribuir",
      "situacaoReceita": "ATIVA",
      "susepSituacao": "ATIVO",
      "ultimaVisita": "2026-09-25",
      "proximaVisita": "2026-12-05",
      "contatos": [
        {
          "nome": "Renata Caldas",
          "telefone": "(27) 99153-6432",
          "email": "renata.caldas@corretora-exemplo.com.br"
        }
      ],
      "interacoes": [
        {
          "em": "2026-11-13",
          "texto": "Contato por telefone para alinhar renovação de carteira Auto e cotação frota."
        }
      ],
      "vinculos": {
        "justos": {
          "planilha": "produtor",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "youse": {
          "planilha": "nao_aprovado",
          "verificado": "cadastrado",
          "fonte": "portal",
          "codigo": "YOU-22523",
          "verificadoEm": "2026-12-02"
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000058",
      "nome": "ANCORA DO LESTE CORRETORA DE SEGUROS LTDA",
      "nomeFantasia": "Âncora Leste",
      "cnpj": "10.158.246/0001-50",
      "susep": "202461383",
      "cidade": "Aracruz",
      "bairro": "Bela Vista",
      "uf": "ES",
      "etapa": "ativo",
      "responsavel": "A distribuir",
      "situacaoReceita": null,
      "susepSituacao": "ATIVO",
      "ultimaVisita": "2026-09-24",
      "proximaVisita": "2026-12-19",
      "contatos": [
        {
          "nome": "Thiago Nogueira",
          "telefone": "(27) 99170-6529",
          "email": "thiago.nogueira@corretora-exemplo.com.br"
        },
        {
          "nome": "Aline Vasconcelos",
          "telefone": "(27) 99193-6582",
          "email": null
        }
      ],
      "interacoes": [
        {
          "em": "2026-11-12",
          "texto": "Visita presencial no escritório; corretor interessado em ativar cadastro na Ezze e Suhai."
        },
        {
          "em": "2026-10-15",
          "texto": "Reunião rápida sobre produção mensal; pediu suporte para emissão residencial."
        }
      ],
      "vinculos": {
        "bradesco": {
          "planilha": "nao_aprovado",
          "verificado": "filial",
          "fonte": "portal",
          "codigo": "BRA-22453",
          "verificadoEm": "2026-12-02"
        },
        "suhai": {
          "planilha": "cadastrado",
          "verificado": "cadastrado",
          "fonte": "portal",
          "codigo": "SUH-12174",
          "verificadoEm": "2026-12-02"
        },
        "ezze": {
          "planilha": "em_processo",
          "verificado": "em_processo",
          "fonte": "portal",
          "codigo": "EZZ-12181",
          "verificadoEm": "2026-12-02"
        },
        "justos": {
          "planilha": "cadastrado",
          "verificado": "cadastrado",
          "fonte": "portal",
          "codigo": "JUS-12195",
          "verificadoEm": "2026-12-02"
        },
        "sompo": {
          "planilha": "filial",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "youse": {
          "planilha": "outra_assessoria",
          "verificado": "outra_assessoria",
          "fonte": "portal",
          "codigo": "YOU-12230",
          "verificadoEm": "2026-12-02"
        },
        "zurich": {
          "planilha": "nao_aprovado",
          "verificado": "nao_aprovado",
          "fonte": "portal",
          "codigo": "ZUR-12237",
          "verificadoEm": "2026-12-02"
        },
        "axa": {
          "planilha": "cadastrado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000059",
      "nome": "ROCHEDO CORRETORA DE SEGUROS LTDA",
      "nomeFantasia": null,
      "cnpj": "10.159.283/0001-82",
      "susep": "202469302",
      "cidade": "Domingos Martins",
      "bairro": "Centro",
      "uf": "ES",
      "etapa": "ativo",
      "responsavel": "A distribuir",
      "situacaoReceita": "ATIVA",
      "susepSituacao": null,
      "ultimaVisita": "2026-09-23",
      "proximaVisita": "2026-12-20",
      "contatos": [
        {
          "nome": "Carla Siqueira",
          "telefone": "(27) 99187-6626",
          "email": "carla.siqueira@corretora-exemplo.com.br"
        }
      ],
      "interacoes": [
        {
          "em": "2026-11-11",
          "texto": "Enviada tabela de comissionamento 2026 e kit de boas-vindas Bradesco/Zurich."
        },
        {
          "em": "2026-10-14",
          "texto": "Retorno via WhatsApp confirmando interesse em migrar produção de outra assessoria."
        },
        {
          "em": "2026-09-16",
          "texto": "Acompanhamento trimestral realizado; carteira ativa e com boa conversão em Auto."
        }
      ],
      "vinculos": {
        "suhai": {
          "planilha": "nao_aprovado",
          "verificado": "nao_aprovado",
          "fonte": "portal",
          "codigo": "SUH-12205",
          "verificadoEm": "2026-12-02"
        },
        "excelsior": {
          "planilha": "em_processo",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "justos": {
          "planilha": "sem_cadastro",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "pottencial": {
          "planilha": "nao_verificado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "metlife": {
          "planilha": "cadastrado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000060",
      "nome": "CORAL CORRETORA DE SEGUROS E PREVIDENCIA LTDA",
      "nomeFantasia": "Coral Seguros",
      "cnpj": "10.160.320/0001-72",
      "susep": "202477221",
      "cidade": "Viana",
      "bairro": "Centro",
      "uf": "ES",
      "etapa": "perdido",
      "responsavel": "Marina Costa",
      "situacaoReceita": "ATIVA",
      "susepSituacao": "ATIVO",
      "ultimaVisita": "2026-09-22",
      "proximaVisita": null,
      "contatos": [
        {
          "nome": "Bruno Teles",
          "telefone": "(27) 99204-6723",
          "email": "bruno.teles@corretora-exemplo.com.br"
        }
      ],
      "interacoes": [],
      "vinculos": {
        "suhai": {
          "planilha": "outra_assessoria",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "ezze": {
          "planilha": "nao_aprovado",
          "verificado": "nao_aprovado",
          "fonte": "portal",
          "codigo": "EZZ-12243",
          "verificadoEm": "2026-12-02"
        },
        "pottencial": {
          "planilha": "cadastrado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "sompo": {
          "planilha": "nao_tem_interesse",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "metlife": {
          "planilha": "nao_aprovado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000061",
      "nome": "MARCO ZERO CORRETORA DE SEGUROS LTDA",
      "nomeFantasia": "Marco Zero",
      "cnpj": "10.161.357/0001-15",
      "susep": "202485140",
      "cidade": "Vitória",
      "bairro": "Centro",
      "uf": "ES",
      "etapa": "ativo",
      "responsavel": "Rafael Duarte",
      "situacaoReceita": "ATIVA",
      "susepSituacao": "ATIVO",
      "ultimaVisita": "2026-09-21",
      "proximaVisita": "2026-11-24",
      "contatos": [
        {
          "nome": "Fernanda Lemos",
          "telefone": "(27) 99221-6820",
          "email": "fernanda.lemos@corretora-exemplo.com.br"
        },
        {
          "nome": "Rodrigo Faria",
          "telefone": "(27) 99244-6873",
          "email": "rodrigo.faria@corretora-exemplo.com.br"
        }
      ],
      "interacoes": [
        {
          "em": "2026-11-24",
          "texto": "Retorno via WhatsApp confirmando interesse em migrar produção de outra assessoria."
        }
      ],
      "vinculos": {
        "bradesco": {
          "planilha": "cadastrado",
          "verificado": "sem_cadastro",
          "fonte": "portal",
          "codigo": null,
          "verificadoEm": "2026-12-02"
        },
        "excelsior": {
          "planilha": "nao_aprovado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "justos": {
          "planilha": "cadastrado",
          "verificado": "cadastrado",
          "fonte": "portal",
          "codigo": "JUS-12288",
          "verificadoEm": "2026-12-02"
        },
        "pottencial": {
          "planilha": "sem_cadastro",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "sompo": {
          "planilha": "produtor",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "youse": {
          "planilha": "nao_tem_interesse",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "zurich": {
          "planilha": "cadastrado",
          "verificado": "cadastrado",
          "fonte": "portal",
          "codigo": "ZUR-12330",
          "verificadoEm": "2026-12-02"
        },
        "axa": {
          "planilha": "filial",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "metlife": {
          "planilha": "nao_verificado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        }
      }
    },
    {
      "id": "c0000000-0000-4000-8000-000000000062",
      "nome": "ARCO IRIS CORRETORA DE SEGUROS LTDA",
      "nomeFantasia": "Arco Íris",
      "cnpj": "10.162.394/0001-48",
      "susep": "202493059",
      "cidade": "Vila Velha",
      "bairro": "Centro",
      "uf": "ES",
      "etapa": "ativo",
      "responsavel": "Camila Rocha",
      "situacaoReceita": "ATIVA",
      "susepSituacao": "ATIVO",
      "ultimaVisita": "2026-09-20",
      "proximaVisita": "2026-12-04",
      "contatos": [
        {
          "nome": "Gustavo Viana",
          "telefone": "(27) 99238-6917",
          "email": "gustavo.viana@corretora-exemplo.com.br"
        }
      ],
      "interacoes": [
        {
          "em": "2026-11-23",
          "texto": "Pendência de documentação SUSEP sinalizada; corretora vai encaminhar certidão atualizada."
        },
        {
          "em": "2026-10-26",
          "texto": "Tentativa de contato telefônico sem sucesso; recado deixado com recepção."
        }
      ],
      "vinculos": {
        "suhai": {
          "planilha": "cadastrado",
          "verificado": "sem_cadastro",
          "fonte": "portal",
          "codigo": null,
          "verificadoEm": "2026-12-02"
        },
        "ezze": {
          "planilha": "filial",
          "verificado": "filial",
          "fonte": "portal",
          "codigo": "EZZ-12305",
          "verificadoEm": "2026-12-02"
        },
        "mapfre": {
          "planilha": "cadastrado",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "darwin": {
          "planilha": "sem_cadastro",
          "verificado": null,
          "fonte": "planilha",
          "codigo": null,
          "verificadoEm": null
        },
        "youse": {
          "planilha": "produtor",
          "verificado": "produtor",
          "fonte": "portal",
          "codigo": "YOU-22668",
          "verificadoEm": "2026-12-02"
        },
        "zurich": {
          "planilha": "nao_tem_interesse",
          "verificado": "nao_tem_interesse",
          "fonte": "portal",
          "codigo": "ZUR-12361",
          "verificadoEm": "2026-12-02"
        }
      }
    }
  ],
  "fila": [
    {
      "id": 1,
      "tipo": "match_nome",
      "motivo": "Nome truncado em 30 caracteres no CSV Mapfre (score ≥ 92, candidato único)",
      "seguradora": "Mapfre",
      "resumo": "Código 008741 — ALVORADA CORR DE SEGS LTDA (CSV Mapfre)",
      "corretorId": "c0000000-0000-4000-8000-000000000001",
      "preAprovar": true,
      "candidatos": [
        {
          "corretorId": "c0000000-0000-4000-8000-000000000001",
          "nome": "ALVORADA CORRETORA DE SEGUROS LTDA",
          "cnpj": "10.101.237/0001-22",
          "score": 97.4
        },
        {
          "corretorId": "c0000000-0000-4000-8000-000000000004",
          "nome": "SERRA AZUL CORRETORA DE SEGUROS LTDA",
          "cnpj": "10.104.348/0001-92",
          "score": 61.2
        }
      ]
    },
    {
      "id": 2,
      "tipo": "match_nome",
      "motivo": "Match por nome expandido no portal Zurich (score ≥ 92, candidato único)",
      "seguradora": "Zurich",
      "resumo": "Código ZUR-55190 — FAROL DO SUL SEGS E BENEF LT",
      "corretorId": "c0000000-0000-4000-8000-000000000002",
      "preAprovar": true,
      "candidatos": [
        {
          "corretorId": "c0000000-0000-4000-8000-000000000002",
          "nome": "FAROL DO SUL SEGUROS E BENEFICIOS LTDA",
          "cnpj": "10.102.274/0001-55",
          "score": 95.8
        }
      ]
    },
    {
      "id": 3,
      "tipo": "match_nome",
      "motivo": "Match por nome com abreviação no CSV Mapfre (score ≥ 92)",
      "seguradora": "Mapfre",
      "resumo": "Código 009112 — PONTA DA PRAIA ADMR CORR SEG",
      "corretorId": "c0000000-0000-4000-8000-000000000003",
      "preAprovar": true,
      "candidatos": [
        {
          "corretorId": "c0000000-0000-4000-8000-000000000003",
          "nome": "PONTA DA PRAIA ADMINISTRADORA E CORRETORA DE SEGUROS LTDA",
          "cnpj": "10.103.311/0001-40",
          "score": 94.6
        },
        {
          "corretorId": "c0000000-0000-4000-8000-000000000020",
          "nome": "VILA NOVA ADMINISTRADORA E CORRETORA DE SEGUROS LTDA",
          "cnpj": "10.120.240/0001-93",
          "score": 58
        }
      ]
    },
    {
      "id": 4,
      "tipo": "match_nome",
      "motivo": "Nome semelhante em dois registros da base — requer confirmação manual",
      "seguradora": "Suhai",
      "resumo": "Código SUH-8821 — PEDRA BRANCA CORR SEGUROS",
      "corretorId": "c0000000-0000-4000-8000-000000000006",
      "preAprovar": false,
      "candidatos": [
        {
          "corretorId": "c0000000-0000-4000-8000-000000000006",
          "nome": "PEDRA BRANCA CORRETORA DE SEGUROS LTDA",
          "cnpj": "10.106.422/0001-18",
          "score": 88.9
        },
        {
          "corretorId": "c0000000-0000-4000-8000-000000000045",
          "nome": "PEDRA AZUL CONSULTORIA E SEGUROS LTDA",
          "cnpj": "10.145.465/0001-04",
          "score": 82.4
        },
        {
          "corretorId": "c0000000-0000-4000-8000-000000000004",
          "nome": "SERRA AZUL CORRETORA DE SEGUROS LTDA",
          "cnpj": "10.104.348/0001-92",
          "score": 71
        }
      ]
    },
    {
      "id": 5,
      "tipo": "match_nome",
      "motivo": "Match de alta confiança no portal Bradesco (score ≥ 92)",
      "seguradora": "Bradesco",
      "resumo": "Código BRA-77210 — SOLAR CAPIXABA CORR DE SEGS",
      "corretorId": "c0000000-0000-4000-8000-000000000009",
      "preAprovar": true,
      "candidatos": [
        {
          "corretorId": "c0000000-0000-4000-8000-000000000009",
          "nome": "SOLAR CAPIXABA CORRETORA DE SEGUROS LTDA",
          "cnpj": "10.109.533/0001-70",
          "score": 96.2
        }
      ]
    },
    {
      "id": 6,
      "tipo": "match_nome",
      "motivo": "Score abaixo de 75 — possível corretora nova na seguradora (sem cadastro na base)",
      "seguradora": "Mapfre",
      "resumo": "Código 011402 — ESTRELA DO MAR SEGUROS EIRELI (só na seguradora)",
      "corretorId": null,
      "preAprovar": false,
      "candidatos": [
        {
          "corretorId": "c0000000-0000-4000-8000-000000000024",
          "nome": "ESTRELA GUIA CORRETORA DE SEGUROS LTDA",
          "cnpj": "10.124.388/0001-06",
          "score": 66.5
        },
        {
          "corretorId": "c0000000-0000-4000-8000-000000000005",
          "nome": "MAR AZUL CONSULTORIA E CORRETORA DE SEGUROS LTDA",
          "cnpj": "10.105.385/0001-15",
          "score": 61.8
        }
      ]
    },
    {
      "id": 7,
      "tipo": "divergencia_status",
      "motivo": "Planilha indica Cadastrado, mas portal/CSV indica Outra assessoria",
      "seguradora": "Mapfre",
      "resumo": "ALVORADA CORRETORA DE SEGUROS LTDA: planilha = Cadastrado × verificado = Outra assessoria",
      "corretorId": "c0000000-0000-4000-8000-000000000001",
      "preAprovar": true,
      "candidatos": [
        {
          "corretorId": "c0000000-0000-4000-8000-000000000001",
          "nome": "ALVORADA CORRETORA DE SEGUROS LTDA",
          "cnpj": "10.101.237/0001-22",
          "score": 100
        }
      ]
    },
    {
      "id": 8,
      "tipo": "divergencia_status",
      "motivo": "Planilha indica Em processo, mas portal Zurich já confirma Cadastrado (ZUR-91820)",
      "seguradora": "Zurich",
      "resumo": "ALVORADA CORRETORA DE SEGUROS LTDA: planilha = Em processo × verificado = Cadastrado",
      "corretorId": "c0000000-0000-4000-8000-000000000001",
      "preAprovar": true,
      "candidatos": [
        {
          "corretorId": "c0000000-0000-4000-8000-000000000001",
          "nome": "ALVORADA CORRETORA DE SEGUROS LTDA",
          "cnpj": "10.101.237/0001-22",
          "score": 100
        }
      ]
    },
    {
      "id": 9,
      "tipo": "divergencia_status",
      "motivo": "Planilha indica Cadastrado, mas portal Ezze retornou Sem cadastro",
      "seguradora": "Ezze",
      "resumo": "ALVORADA CORRETORA DE SEGUROS LTDA: planilha = Cadastrado × verificado = Sem cadastro",
      "corretorId": "c0000000-0000-4000-8000-000000000001",
      "preAprovar": false,
      "candidatos": [
        {
          "corretorId": "c0000000-0000-4000-8000-000000000001",
          "nome": "ALVORADA CORRETORA DE SEGUROS LTDA",
          "cnpj": "10.101.237/0001-22",
          "score": 100
        }
      ]
    },
    {
      "id": 10,
      "tipo": "inativar_receita",
      "motivo": "Situação cadastral BAIXADA na Receita Federal — sugerida abertura de solicitação de inativação",
      "seguradora": null,
      "resumo": "BRISA MAR CORRETORA E ADMINISTRADORA DE SEGUROS LTDA (10.110.570/0001-08) consta como BAIXADA na Receita",
      "corretorId": "c0000000-0000-4000-8000-000000000010",
      "preAprovar": false,
      "candidatos": [
        {
          "corretorId": "c0000000-0000-4000-8000-000000000010",
          "nome": "BRISA MAR CORRETORA E ADMINISTRADORA DE SEGUROS LTDA",
          "cnpj": "10.110.570/0001-08",
          "score": 100
        }
      ]
    },
    {
      "id": 11,
      "tipo": "inativar_receita",
      "motivo": "Situação cadastral INAPTA na Receita Federal — verificar vínculos ativos antes de inativar",
      "seguradora": null,
      "resumo": "VILA NOVA ADMINISTRADORA E CORRETORA DE SEGUROS LTDA (10.120.240/0001-93) consta como INAPTA na Receita",
      "corretorId": "c0000000-0000-4000-8000-000000000020",
      "preAprovar": false,
      "candidatos": [
        {
          "corretorId": "c0000000-0000-4000-8000-000000000020",
          "nome": "VILA NOVA ADMINISTRADORA E CORRETORA DE SEGUROS LTDA",
          "cnpj": "10.120.240/0001-93",
          "score": 100
        }
      ]
    },
    {
      "id": 12,
      "tipo": "inativar_receita",
      "motivo": "Situação cadastral BAIXADA na Receita Federal",
      "seguradora": null,
      "resumo": "PRIMAVERA CORRETORA DE SEGUROS LTDA (10.128.536/0001-50) consta como BAIXADA na Receita",
      "corretorId": "c0000000-0000-4000-8000-000000000028",
      "preAprovar": false,
      "candidatos": [
        {
          "corretorId": "c0000000-0000-4000-8000-000000000028",
          "nome": "PRIMAVERA CORRETORA DE SEGUROS LTDA",
          "cnpj": "10.128.536/0001-50",
          "score": 100
        }
      ]
    },
    {
      "id": 13,
      "tipo": "divergencia_susep",
      "motivo": "Número SUSEP da planilha difere do registro oficial no ZIP SUSEP",
      "seguradora": null,
      "resumo": "ATLANTICA SUL CORRETORA DE SEGUROS LTDA: planilha SUSEP 202105028 × oficial 202099418 (ATIVO)",
      "corretorId": "c0000000-0000-4000-8000-000000000013",
      "preAprovar": true,
      "candidatos": [
        {
          "corretorId": "c0000000-0000-4000-8000-000000000013",
          "nome": "ATLANTICA SUL CORRETORA DE SEGUROS LTDA",
          "cnpj": "10.113.681/0001-68",
          "score": 100
        }
      ]
    },
    {
      "id": 14,
      "tipo": "divergencia_susep",
      "motivo": "Registro SUSEP consta como SUSPENSO na base oficial",
      "seguradora": null,
      "resumo": "GUARDIAO CAPIXABA CORRETORA DE SEGUROS LTDA: SUSEP 202310922 com situação SUSPENSO",
      "corretorId": "c0000000-0000-4000-8000-000000000039",
      "preAprovar": false,
      "candidatos": [
        {
          "corretorId": "c0000000-0000-4000-8000-000000000039",
          "nome": "GUARDIAO CAPIXABA CORRETORA DE SEGUROS LTDA",
          "cnpj": "10.139.243/0001-79",
          "score": 100
        }
      ]
    },
    {
      "id": 15,
      "tipo": "susep_faltando",
      "motivo": "Possui vínculo em seguradora na planilha, mas está sem número SUSEP (etapa mantida em prospecto)",
      "seguradora": null,
      "resumo": "HORIZONTE REAL CORRETORA DE SEGUROS LTDA sem número SUSEP — encontrado candidato na base SUSEP: 202087312",
      "corretorId": "c0000000-0000-4000-8000-000000000012",
      "preAprovar": true,
      "candidatos": [
        {
          "corretorId": "c0000000-0000-4000-8000-000000000012",
          "nome": "HORIZONTE REAL CORRETORA DE SEGUROS LTDA",
          "cnpj": "10.112.644/0001-35",
          "score": 94
        }
      ]
    },
    {
      "id": 16,
      "tipo": "susep_faltando",
      "motivo": "Sem SUSEP preenchida na planilha e não localizada por CNPJ na base SUSEP",
      "seguradora": null,
      "resumo": "PALMEIRA REAL CORRETORA DE SEGUROS LTDA (10.130.610/0001-73) sem registro SUSEP localizado",
      "corretorId": "c0000000-0000-4000-8000-000000000030",
      "preAprovar": false,
      "candidatos": [
        {
          "corretorId": "c0000000-0000-4000-8000-000000000030",
          "nome": "PALMEIRA REAL CORRETORA DE SEGUROS LTDA",
          "cnpj": "10.130.610/0001-73",
          "score": 100
        }
      ]
    },
    {
      "id": 17,
      "tipo": "duplicado",
      "motivo": "Mesmo CNPJ apareceu nas linhas 142 e 418 da aba OFICIAL com contatos diferentes",
      "seguradora": null,
      "resumo": "CNPJ 10.107.459/0001-52 duplicado: \"VALE VERDE SEGUROS E PREVIDENCIA LTDA\" × \"VALE VERDE SEGURADORA E PREV\"",
      "corretorId": "c0000000-0000-4000-8000-000000000007",
      "preAprovar": false,
      "candidatos": [
        {
          "corretorId": "c0000000-0000-4000-8000-000000000007",
          "nome": "VALE VERDE SEGUROS E PREVIDENCIA LTDA",
          "cnpj": "10.107.459/0001-52",
          "score": 100
        }
      ]
    },
    {
      "id": 18,
      "tipo": "sem_cnpj",
      "motivo": "Linha 509 da planilha sem CNPJ preenchido — não importada automaticamente",
      "seguradora": null,
      "resumo": "NOVA ONDA CORRETORA DE SEGUROS (Vila Velha) — coluna CNPJ vazia",
      "corretorId": null,
      "preAprovar": false,
      "candidatos": [
        {
          "corretorId": "c0000000-0000-4000-8000-000000000026",
          "nome": "NOVA ERA CORRETORA DE SEGUROS LTDA",
          "cnpj": "10.126.462/0001-13",
          "score": 74.2
        }
      ]
    },
    {
      "id": 19,
      "tipo": "cnpj_invalido",
      "motivo": "Dígito verificador inválido após normalização para 14 dígitos",
      "seguradora": null,
      "resumo": "PORTO NOVO SEGUROS LTDA — CNPJ informado na planilha: 10.999.888/0001-89 (DV inválido)",
      "corretorId": null,
      "preAprovar": false,
      "candidatos": [
        {
          "corretorId": "c0000000-0000-4000-8000-000000000008",
          "nome": "PORTO SEGURO DO LESTE CORRETORA DE SEGUROS LTDA",
          "cnpj": "10.108.496/0001-85",
          "score": 78.5
        }
      ]
    },
    {
      "id": 20,
      "tipo": "contato_sem_corretor",
      "motivo": "Linha da aba CONTATOS não casou exatamente por nome com a aba OFICIAL",
      "seguradora": null,
      "resumo": "Contato: Renata Caldas (27) 99811-4420 — empresa \"Costa Dourada Seg.\"",
      "corretorId": "c0000000-0000-4000-8000-000000000015",
      "preAprovar": true,
      "candidatos": [
        {
          "corretorId": "c0000000-0000-4000-8000-000000000015",
          "nome": "COSTA DOURADA CORRETORA DE SEGUROS LTDA",
          "cnpj": "10.115.755/0001-05",
          "score": 93.5
        }
      ]
    },
    {
      "id": 21,
      "tipo": "divergencia_receita",
      "motivo": "Razão social e bairro na planilha diferem da Receita Federal (situação ATIVA — elegível Q26)",
      "seguradora": null,
      "resumo": "COSTA DOURADA CORRETORA DE SEGUROS LTDA: planilha sem cidade × Receita = Vitória / Enseada do Suá",
      "corretorId": "c0000000-0000-4000-8000-000000000015",
      "preAprovar": true,
      "candidatos": [
        {
          "corretorId": "c0000000-0000-4000-8000-000000000015",
          "nome": "COSTA DOURADA CORRETORA DE SEGUROS LTDA",
          "cnpj": "10.115.755/0001-05",
          "score": 100
        }
      ]
    },
    {
      "id": 22,
      "tipo": "divergencia_planilha",
      "motivo": "Campo editado no CRM depois da carga difere da nova reimportação da planilha",
      "seguradora": null,
      "resumo": "MAR AZUL CONSULTORIA E CORRETORA DE SEGUROS LTDA: bairro no CRM = \"Praia do Canto\" × planilha = \"Centro\"",
      "corretorId": "c0000000-0000-4000-8000-000000000005",
      "preAprovar": false,
      "candidatos": [
        {
          "corretorId": "c0000000-0000-4000-8000-000000000005",
          "nome": "MAR AZUL CONSULTORIA E CORRETORA DE SEGUROS LTDA",
          "cnpj": "10.105.385/0001-15",
          "score": 100
        }
      ]
    },
    {
      "id": 23,
      "tipo": "match_nome",
      "motivo": "Match por nome de alta confiança no portal Justos (score ≥ 92)",
      "seguradora": "Justos",
      "resumo": "Código JUS-4091 — ATLANTICA SUL CORR DE SEGUROS",
      "corretorId": "c0000000-0000-4000-8000-000000000013",
      "preAprovar": true,
      "candidatos": [
        {
          "corretorId": "c0000000-0000-4000-8000-000000000013",
          "nome": "ATLANTICA SUL CORRETORA DE SEGUROS LTDA",
          "cnpj": "10.113.681/0001-68",
          "score": 96.7
        }
      ]
    },
    {
      "id": 24,
      "tipo": "match_nome",
      "motivo": "Possível nova corretora identificada no portal Youse sem correspondente na base",
      "seguradora": "Youse",
      "resumo": "Código YOU-18304 — HORIZONTE CAPIXABA SEGUROS LTDA (só no portal)",
      "corretorId": null,
      "preAprovar": false,
      "candidatos": [
        {
          "corretorId": "c0000000-0000-4000-8000-000000000012",
          "nome": "HORIZONTE REAL CORRETORA DE SEGUROS LTDA",
          "cnpj": "10.112.644/0001-35",
          "score": 71.3
        }
      ]
    },
    {
      "id": 25,
      "tipo": "match_nome",
      "motivo": "Match por nome com abreviação no portal Ezze (score ≥ 92)",
      "seguradora": "Ezze",
      "resumo": "Código EZZ-5541 — LITORAL NORTE CORR SEGS LTDA",
      "corretorId": "c0000000-0000-4000-8000-000000000016",
      "preAprovar": true,
      "candidatos": [
        {
          "corretorId": "c0000000-0000-4000-8000-000000000016",
          "nome": "LITORAL NORTE CORRETORA DE SEGUROS LTDA",
          "cnpj": "10.116.792/0001-28",
          "score": 95.1
        }
      ]
    },
    {
      "id": 26,
      "tipo": "divergencia_status",
      "motivo": "Portal Bradesco confirma Cadastrado, mas planilha registrava Sem cadastro",
      "seguradora": "Bradesco",
      "resumo": "CRISTAL CORRETORA E CONSULTORIA DE SEGUROS LTDA: planilha = Sem cadastro × verificado = Cadastrado",
      "corretorId": "c0000000-0000-4000-8000-000000000017",
      "preAprovar": true,
      "candidatos": [
        {
          "corretorId": "c0000000-0000-4000-8000-000000000017",
          "nome": "CRISTAL CORRETORA E CONSULTORIA DE SEGUROS LTDA",
          "cnpj": "10.117.829/0001-32",
          "score": 100
        }
      ]
    }
  ]
};
