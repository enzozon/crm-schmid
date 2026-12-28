import type { components } from '../../api/schema';
import { formatarInteiro, formatarMoeda2 } from '../../utils/producaoFormat';

export type SeguradoraFechamento = components['schemas']['SeguradoraFechamento'];
export type MedidaFechamento = components['schemas']['MedidaFechamento'];
type Situacao = MedidaFechamento['situacao'];

export const SEGURADORA: Record<SeguradoraFechamento['seguradora'], { nome: string; nota: string }> = {
  justos: {
    nome: 'Justos',
    nota: 'O portal não informa prêmio emitido, cancelado nem líquido: a prova deles é o arquivo guardado. No movimento e na comissão, portal e CRM vêm do mesmo resumo: ali quem confere é a soma do arquivo guardado. Nas emissões, o portal conta cada cobrança das apólices mensais, por isso o número dele pode ser maior.',
  },
  bradesco: {
    nome: 'Bradesco',
    nota: 'O valor do portal é o total escrito no arquivo importado. Ele só existe para parte das medidas.',
  },
  youse: {
    nome: 'Youse',
    nota: 'O CRM guarda o próprio indicador do portal, por isso os dois são iguais: quem confere é a soma dos relatórios.',
  },
};

export const SITUACAO: Record<Situacao, { rotulo: string; classe: string }> = {
  confere: { rotulo: 'Confere', classe: 'badge badge-success' },
  diverge: { rotulo: 'Diverge', classe: 'badge badge-error' },
  parcial: { rotulo: 'Parcial', classe: 'badge badge-warn' },
  sem_prova: { rotulo: 'Sem prova', classe: 'badge badge-neutral' },
};

const MEDIDA: Record<string, string> = {
  emitida: 'Prêmio emitido', cancelada: 'Cancelado', liquida: 'Prêmio líquido', emissoes: 'Emissões',
  movimento: 'Movimento do extrato', linhas: 'Linhas do extrato', comissao: 'Comissão',
  producao: 'Produção', premio_aceito: 'Prêmio Aceito', premio_aceito_parcelas: 'Parcelas do Prêmio Aceito',
  cancelamento: 'Cancelamento', vendas_novas: 'Vendas novas', premio_emitido: 'Prêmio emitido',
  premio_liquido: 'Prêmio líquido', apolices_ativas: 'Apólices ativas', vendas_realizadas: 'Vendas realizadas',
  cotacoes_realizadas: 'Cotações realizadas', renovacoes: 'Renovações', cancelamento_valor: 'Valor cancelado',
  cancelamentos_qtd: 'Cancelamentos',
};
const PRODUTO: Record<string, string> = {
  auto: 'Auto', residencial: 'Residencial', demais_re: 'Demais RE', total: 'total',
  re_sem_classificacao: 'RE sem classificação',
};

const MOTIVO: Record<string, string> = {
  // Metas
  metas_diferente: 'O valor nas Metas é diferente do valor do CRM.',
  sem_valor_nas_metas: 'As Metas não têm a coleta deste mês.',
  mes_fora_da_posicao: 'A posição publicada nas Metas não traz este mês.',
  sem_leitura_das_metas: 'Só quem está ativo nas Metas vê o valor delas.',
  metas_de_outro_titular: 'O mês foi publicado nas Metas para outro titular.',
  fora_das_metas: 'As Metas não recebem esta medida.',
  sem_acesso_metas: 'Só quem edita as Metas vê o valor delas.',
  leitura_ausente: 'As Metas ainda não leram este arquivo.',
  leitura_pendente: 'A leitura das Metas está pendente.',
  acumulado_ausente: 'As Metas não têm acumulado deste mês.',
  acumulado_de_dia_anterior: 'O último acumulado das Metas é de um dia anterior ao do CRM.',
  produto_fora_do_acumulado: 'O último acumulado das Metas não traz este produto.',
  metas_em_conferencia: 'As Metas leram o arquivo, mas ainda não publicaram.',
  manual_existente: 'O valor das Metas foi lançado à mão.',
  mais_de_um_comercial: 'As Metas têm Bradesco neste mês em nome de outro comercial, além do que recebe a coleta. Confira no relatório das Metas se o mesmo valor não foi contado duas vezes.',
  metas_diferente_e_mais_de_um_comercial: 'O valor nas Metas do comercial que recebe a coleta é diferente do valor do CRM. As Metas também têm Bradesco neste mês em nome de outro comercial. Confira no relatório das Metas se o mesmo valor não foi contado duas vezes.',
  sem_vinculo: 'A leitura das Metas não tem comercial vinculado.',
  vinculo_desabilitado: 'O vínculo do comercial nas Metas está desligado.',
  competencia_fechada: 'O mês já estava fechado quando as Metas leram o arquivo.',
  referencia_futura: 'O arquivo tem data futura, e as Metas não o leram.',
  segmentos_incompletos: 'Faltam produtos no arquivo, e as Metas não o leram.',
  total_divergente: 'Os produtos não somam o total, e as Metas não leram o arquivo.',
  vendas_individuais: 'As Metas já têm vendas lançadas uma a uma neste mês.',
  revisao_antiga: 'As Metas já têm uma versão mais nova do arquivo.',
  falha: 'A leitura das Metas falhou.',
  // conferência
  sem_conferencia: 'Este mês ainda não foi conferido.',
  conferencia_antiga: 'Houve coleta depois da última conferência.',
  conferencia_falhou: 'A conferência não terminou.',
  sem_arquivo: 'Não há arquivo guardado deste mês.',
  arquivo_alterado: 'O arquivo guardado foi alterado.',
  arquivo_invalido: 'O arquivo guardado não pôde ser lido.',
  sem_resumo: 'O arquivo não tem o resumo do portal.',
  sem_valor_no_banco: 'O CRM não tem este valor.',
  sem_dado: 'Falta valor para comparar.',
  fora_do_arquivo: 'O arquivo importado não traz esta medida.',
  resumo_nao_cobre: 'O arquivo não traz o total desta medida.',
  resumo_ausente: 'O total do arquivo não foi guardado.',
  soma_das_linhas: 'As linhas do arquivo não somam o valor do CRM ou do portal.',
  soma_das_comissoes: 'As comissões do arquivo não somam o valor do CRM ou do portal.',
  calculo: 'O valor do CRM é diferente do refeito pelo arquivo.',
  arquivo_diverge_do_portal: 'O arquivo guardado não bate com o resumo do portal.',
  emissoes_do_portal: 'A contagem de emissões do portal não bate com o arquivo.',
  comissao_provisoria: 'O portal ainda mostra a comissão como provisória.',
  comissao_vazia: 'Há linhas sem comissão no arquivo.',
  so_o_crm_prova: 'Só o CRM tem parte do valor; o arquivo não a confirma.',
  so_o_crm_exclui: 'Há cancelamento que só o CRM deixou de fora.',
  cancelamentos_sem_conferir: 'A coleta não conferiu os cancelamentos.',
  historico_incompleto: 'Falta ler um mês do histórico.',
  estorno_instavel: 'Um estorno sumiu do extrato e voltou, ou trocou de parcela, ou foi reativada uma apólice com cancelamento em mês lançado à mão, e o valor cancelado pode estar errado. O mês não fecha até alguém conferir no portal.',
  parcelas_mudaram: 'O número de parcelas de uma apólice mudou.',
  original_desconhecido: 'Não se sabe o número original de parcelas de uma apólice.',
  lista_nao_lida: 'A lista de apólices do portal não foi lida.',
  falta_situacao_da_apolice: 'O arquivo guardado não traz a situação das apólices.',
  // Bradesco
  guardado_diferente: 'O valor do CRM é diferente do total do arquivo.',
  dentro_da_tolerancia_da_importacao: 'As corretoras não somam o total, por uma diferença que a importação aceitou.',
  arredondamento_possivel: 'As corretoras não somam o total. O arquivo não traz centavos, e a diferença cabe no arredondamento, mas isso não prova a causa.',
  // Youse
  diferente: 'A soma refeita é diferente do valor do CRM.',
  linhas_fora_do_indicador: 'O portal não contou vendas ou cancelamentos que estão no relatório.',
  linhas_fora_sem_explicacao: 'O relatório tem linhas a mais, sem explicação.',
  relatorio_ausente: 'O relatório do mês não foi guardado.',
  relatorio_excluido: 'O relatório foi excluído após o prazo de guarda.',
  relatorio_alterado: 'O relatório guardado foi alterado.',
  relatorio_ilegivel: 'O relatório guardado não pôde ser lido.',
  relatorio_de_outro_periodo: 'O relatório guardado é de outro período.',
  indicador_fora_dos_relatorios: 'Nenhum relatório traz esta medida.',
};

/** Código que a tela ainda não conhece aparece como veio: melhor que esconder. */
export const textoMotivo = (codigo: string) => MOTIVO[codigo] ?? `Motivo: ${codigo.replaceAll('_', ' ')}.`;

export function nomeMedida(m: MedidaFechamento): string {
  const nome = MEDIDA[m.medida] ?? m.medida;
  if (!m.produto) return nome;
  return `${nome} do ${m.periodo === 'ano' ? 'ano' : 'mês'}, ${PRODUTO[m.produto] ?? m.produto}`;
}

export function valorMedida(m: MedidaFechamento, valor: string | null | undefined): string {
  if (valor === null || valor === undefined) return 'sem valor';
  return m.unidade === 'quantidade' ? formatarInteiro(Number(valor)) : formatarMoeda2(Number(valor));
}

/** Onde os números se separam, só na medida que não confere. */
export function diferencas(m: MedidaFechamento): string[] {
  if (m.situacao === 'confere' || m.crm === null || m.crm === undefined) return [];
  const crm = Number(m.crm);
  const contra = (nome: string, valor: string | null | undefined) => {
    if (valor === null || valor === undefined) return [];
    const d = Math.round((Number(valor) - crm) * 100) / 100;
    if (d === 0) return [];
    return [`${nome}: ${valorMedida(m, String(Math.abs(d)))} a ${d > 0 ? 'mais' : 'menos'} que o CRM.`];
  };
  return [
    // Nas emissões da Justos o portal conta por outra regra (spec 053): não é diferença.
    ...(m.medida === 'emissoes' ? [] : contra('Portal', m.portal)),
    ...contra('Metas', m.metas), ...contra('Arquivo', m.segundo_calculo),
  ];
}
