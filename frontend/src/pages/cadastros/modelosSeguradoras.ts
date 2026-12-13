import { SEGURADORA_MARCA } from '../../utils/seguradoras';

export interface ModeloConfigSeguradora {
  codigo: string;
  nome: string;
  requisitos: {
    campos: string[];
    documentos: { tipo: string; max: number }[];
  };
  valores_fixos: Record<string, unknown>;
}

/**
 * Modelo inicial (o da Excelsior) que o gestor revisa ao habilitar uma seguradora.
 * Campos usam apenas nomes de `CAMPOS_EXIGIVEIS` do portal (`portal/src/lib/cadastro.ts`);
 * CNPJ, razão social e dados bancários já são obrigatórios no portal fora dessa lista.
 */
const MODELO_PADRAO: Omit<ModeloConfigSeguradora, 'codigo' | 'nome'> = {
  requisitos: {
    campos: [
      'susep',
      'cep',
      'logradouro',
      'numero',
      'bairro',
      'cidade',
      'uf',
      'contato_nome',
      'email',
      'telefone',
      'whatsapp',
      'inscricao_municipal',
      'simples',
      'aliquota_iss',
    ],
    documentos: [
      { tipo: 'cartao_cnpj', max: 1 },
      { tipo: 'comprovante_susep', max: 1 },
      { tipo: 'comprovante_bancario', max: 1 },
      { tipo: 'contrato_social', max: 2 },
      { tipo: 'comprovante_endereco', max: 1 },
      { tipo: 'inscricao_municipal', max: 1 },
      { tipo: 'documento_socios', max: 4 },
    ],
  },
  valores_fixos: {
    assessoria_documento: '44.922.658/0001-26',
    assessoria_nome: '',
    contato_tipo: '',
    seguradoras_trabalha: '',
    origem: '',
    especialidade: '',
  },
};

/**
 * Valores fixos próprios de cada robô (spec 027: Suhai). O gestor preenche o nome da assessoria
 * exatamente como aparece na lista do site e o e-mail dela; o modelo não traz dado real. Os
 * requisitos são os mesmos para todas as seguradoras (decisão de 12/12/2026).
 */
const VALORES_FIXOS: Record<string, Record<string, unknown>> = {
  suhai: { como_conheceu: 'Assessoria', assessoria_nome: '', assessoria_email: '' },
  // spec 028: sucursal 617 para todas as corretoras; proposta de atuação pelo foco do pedido
  bradesco: {
    sucursal_codigo: '617',
    sucursal_nome: 'VITORIA MERCADO',
    sucursal_segmento: 'CORPORATE_MERCADO',
    sucursal_uf: 'ES',
    sucursal_cidade: 'VITORIA',
    proposta_por_foco: {
      'Automóvel Individual': ['produtoAuto'],
      'Automóvel Frota': ['produtoAuto'],
      Residencial: ['produtoRE'],
      'Empresarial (abaixo de R$30MM de IS)': ['produtoRE'],
      'Empresarial (acima de R$30MM de IS)': ['produtoRE'],
      'RD Máquinas e Equipamentos': ['produtoRE'],
      'Saúde e benefícios': ['produtoSaude', 'produtoDental', 'produtoVida'],
      Garantia: [],
      Consórcio: [],
    },
    bancos_duplicados: { '237': 'Banco Bradesco' },
    sondagem_hora: '10:00',
    sondagem_max_dia: 30,
    sondagem_conclui_sozinha: false,
  },
};

/**
 * Todas as seguradoras da tabela `seguradoras` (#232), na ordem dela. Excelsior, MAPFRE, Suhai e
 * Bradesco têm robô; as outras ficam com disparo automático e envio real desligados e a equipe cadastra à mão.
 */
export const SEGURADORAS_DISPONIVEIS: readonly ModeloConfigSeguradora[] =
  Object.entries(SEGURADORA_MARCA).map(([codigo, { nome }]) => ({
    codigo,
    nome,
    ...MODELO_PADRAO,
    valores_fixos: VALORES_FIXOS[codigo] ?? MODELO_PADRAO.valores_fixos,
  }));
