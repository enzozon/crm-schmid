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
 * Seguradoras habilitáveis pela tela de configuração, com o modelo inicial revisado pelo gestor.
 * Campos usam apenas nomes de `CAMPOS_EXIGIVEIS` do portal (`portal/src/lib/cadastro.ts`);
 * CNPJ, razão social e dados bancários já são obrigatórios no portal fora dessa lista.
 */
export const SEGURADORAS_DISPONIVEIS: readonly ModeloConfigSeguradora[] = [
  {
    codigo: 'excelsior',
    nome: 'Excelsior Seguros',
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
  },
];
