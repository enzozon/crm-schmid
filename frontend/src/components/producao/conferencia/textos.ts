import type { components } from '../../../api/schema';
import { ApiError } from '../../../api/client';
import { formatarInteiro, formatarMoeda, formatarMoeda2 } from '../../../utils/producaoFormat';
import { textoMotivo } from '../fechamentoTextos';

export type Conferencia = components['schemas']['ConferenciaValores'];
export type Seguradora = components['schemas']['SeguradoraConferencia'];
export type DetalheConferencia = components['schemas']['DetalheConferencia'];
export type DiferencaSegundaFonte = components['schemas']['Diferenca'];
export type ResumoSegundaFonte = components['schemas']['ResumoSegundaFonte'];
export type PreviaMetas = components['schemas']['PreviaMetas'];
type Valor = string | null | undefined;

const QUANTIDADES = new Set([
  'emissoes',
  'linhas',
  'premio_aceito_parcelas',
  'apolices_ativas',
  'vendas_realizadas',
  'cotacoes_realizadas',
  'renovacoes',
  'cancelamentos_qtd',
  'itens',
  'quantidade',
]);

export const isMedidaQuantidade = (medida: string) => QUANTIDADES.has(medida);

/** Arredonda centavos para reais inteiros com meio para cima (ROUND_HALF_UP do backend). */
export const centavosParaReaisInteiros = (c: number) => {
  const magnitude = Math.round(Math.abs(c) / 100);
  return magnitude === 0 ? 0 : Math.sign(c) * magnitude;
};

/** Centavos inteiros: as contas da tela fecham exatas. */
export const centavos = (v: Valor) => (v === null || v === undefined ? null : Math.round(Number(v) * 100));
export const reais = (c: number) => formatarMoeda2(c / 100);
export const semCifrao = (c: number) =>
  (c / 100).toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
export const semCifraoReais = (c: number) =>
  centavosParaReaisInteiros(c).toLocaleString('pt-BR', { maximumFractionDigits: 0 });

export const textoErro = (e: unknown) =>
  e instanceof ApiError ? e.detail ?? e.message : 'Não foi possível falar com o servidor.';

export const maiuscula = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

export function nomeDoMes(iso: string, sempreAno = false): string {
  const [ano, mes] = iso.split('-').map(Number);
  const nome = new Date(ano!, mes! - 1, 1).toLocaleDateString('pt-BR', { month: 'long' });
  return sempreAno || ano !== new Date().getFullYear() ? `${nome} de ${ano}` : nome;
}
export const rotuloDoMes = (iso: string) => maiuscula(nomeDoMes(iso));

/** O mês corrente e os doze anteriores, do mais novo ao mais antigo. */
export function mesesDaLista(): string[] {
  const hoje = new Date();
  return Array.from({ length: 13 }, (_, i) => {
    const d = new Date(hoje.getFullYear(), hoje.getMonth() - i, 1);
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-01`;
  });
}

const diaMes = (iso: string) => iso.slice(0, 10).split('-').reverse().slice(0, 2).join('/');
const diaMesAno = (iso: string) => iso.slice(0, 10).split('-').reverse().join('/');

function formatarHorario(iso: Valor, vazio: string, hoje: string, outroDia: string): string {
  if (!iso) return vazio;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return vazio;
  const hora = `${d.getHours()}h${String(d.getMinutes()).padStart(2, '0')}`;
  return d.toDateString() === new Date().toDateString()
    ? `${hoje} ${hora}`
    : `${outroDia} ${d.toLocaleDateString('pt-BR')} às ${hora}`;
}

export const textoConferido = (iso: string | null) =>
  formatarHorario(iso, 'Sem horário de conferência neste mês', 'Conferido hoje às', 'Conferido em');

export const textoLeituraSegundaFonte = (iso: Valor) =>
  formatarHorario(iso, 'Ainda não lida neste mês', 'Lida hoje às', 'Lida em');

// Códigos que só esta API devolve, ou que aqui pedem outra frase.
const MOTIVO: Record<string, string> = {
  sem_dado: 'O CRM não tem valor deste mês.',
  mes_incompleto: 'A leitura não cobre o mês inteiro.',
  sem_valor_nas_metas: 'Não enviado às Metas.',
  origem_sem_corretora: 'A origem dos dados não separa este valor por corretora.',
  soma_nao_fecha: 'A soma das corretoras não fecha com a diferença, por isso a lista não aparece.',
  // Segunda fonte (spec 066)
  segunda_fonte_ausente: 'A segunda fonte ainda não foi lida neste mês; importe ou aguarde a coleta.',
  sem_segunda_fonte: 'Não tem segunda fonte.',
  corte_diferente: 'A segunda fonte é de outra data de corte; leia o mesmo corte para comparar.',
  periodo_incompleto: 'A segunda fonte ainda não cobre todo o período.',
  nome_ambiguo: 'Mais de uma corretora ficou com o mesmo nome curto, sem poder comparar.',
  primeira_fonte_ausente: 'Falta a leitura principal deste corte para comparar com a segunda fonte.',
  csv_dia_alterado: 'O relatório do dia mudou na última coleta e aguarda releitura.',
  previa_nao_confere: 'A coleta mais recente ficou em prévia porque os relatórios do portal não bateram.',
  itens_se_compensam: 'As diferenças nos itens se anulam no total do mês.',
  fora_do_historico: 'Apólice anterior ao início do histórico do extrato.',
  diferente: 'O valor do CRM está diferente do da segunda fonte.',
  sem_total: 'A segunda fonte não traz um total deste mês para comparar.',
};

export const MOTIVO_DESCONHECIDO = 'Motivo ainda não detalhado pelo sistema.';

export const motivo = (codigo: Valor): string => {
  if (!codigo) return 'O servidor não informou o motivo.';
  if (MOTIVO[codigo]) return MOTIVO[codigo];
  const deFechamento = textoMotivo(codigo);
  // `textoMotivo` expõe o código cru ("Motivo: ...") quando não conhece: nunca mostrar cru aqui.
  return deFechamento.startsWith('Motivo: ') ? MOTIVO_DESCONHECIDO : deFechamento;
};

const FONTE_SEGUNDA: Record<string, string> = {
  mapa_pdf: 'Mapa de Produção (PDF)',
  relatorios: 'Relatórios do portal',
  lista_apolices: 'Lista de apólices',
  'consulting/policies': 'Lista de apólices',
  apolices: 'Lista de apólices',
};

export const nomeSegundaFonte = (codigo: Valor): string =>
  codigo ? (FONTE_SEGUNDA[codigo] ?? 'Segunda fonte') : 'Sem segunda fonte';

const MEDIDA_SEGUNDA: Record<string, string> = {
  emitida: 'Prêmio emitido',
  cancelada: 'Cancelado',
  liquida: 'Prêmio líquido',
  emissoes: 'Emissões',
  movimento: 'Movimento do extrato',
  linhas: 'Linhas do extrato',
  comissao: 'Comissão',
  producao: 'Produção',
  premio_aceito: 'Prêmio Aceito',
  premio_aceito_parcelas: 'Parcelas do Prêmio Aceito',
  cancelamento: 'Cancelamento',
  vendas_novas: 'Vendas novas',
  premio_emitido: 'Prêmio emitido',
  premio_liquido: 'Prêmio líquido',
  apolices_ativas: 'Apólices ativas',
  vendas_realizadas: 'Vendas realizadas',
  cotacoes_realizadas: 'Cotações realizadas',
  renovacoes: 'Renovações',
  cancelamento_valor: 'Valor cancelado',
  cancelamentos_qtd: 'Cancelamentos',
  itens: 'Itens',
  valor_pago: 'Valor pago',
  quantidade: 'Quantidade',
  valor: 'Valor',
};

export const nomeMedidaDiferenca = (medida: string): string => MEDIDA_SEGUNDA[medida] ?? 'Outra medida';

const PRODUTO_SEGUNDA: Record<string, string> = {
  auto: 'Auto',
  residencial: 'Residencial',
  demais_re: 'Demais RE',
  total: 'Total',
  re_sem_classificacao: 'RE sem classificação',
};

export function formatarLocalDiferenca(d: DiferencaSegundaFonte): string {
  if (d.tipo === 'dia' && d.dia) return `Dia ${diaMesAno(d.dia)}`;
  if (d.tipo === 'corretora' && d.corretora) {
    const pos = d.corretora.lastIndexOf(' · ');
    if (pos >= 0) {
      const nome = d.corretora.slice(0, pos);
      const prod = d.corretora.slice(pos + 3);
      return `${nome} · ${PRODUTO_SEGUNDA[prod] ?? prod}`;
    }
    return d.corretora;
  }
  if (d.tipo === 'apolice') return d.dia ? `Apólices de ${diaMesAno(d.dia)}` : 'Apólices do mês';
  return 'Total do mês';
}

export function formatarValorDiferenca(
  medida: string,
  valor: number | null | undefined,
  precisaoReais = false,
): string {
  if (valor === null || valor === undefined) return 'não existe';
  if (isMedidaQuantidade(medida)) return formatarInteiro(valor);
  if (precisaoReais) return formatarMoeda(centavosParaReaisInteiros(valor));
  return formatarMoeda2(valor / 100);
}

export function formatarDeltaDiferenca(
  medida: string,
  diferenca: number | null | undefined,
  crm: number | null | undefined,
  fonte: number | null | undefined,
  precisaoReais = false,
): string {
  if (diferenca === null || diferenca === undefined) return 'sem par';
  if (isMedidaQuantidade(medida)) {
    if (diferenca === 0) return '0';
    return `${diferenca > 0 ? '+' : '−'} ${formatarInteiro(Math.abs(diferenca))}`;
  }
  if (precisaoReais) {
    const deltaReais = crm !== null && crm !== undefined && fonte !== null && fonte !== undefined
      ? centavosParaReaisInteiros(fonte) - centavosParaReaisInteiros(crm)
      : centavosParaReaisInteiros(diferenca);
    if (deltaReais === 0) return formatarMoeda(0);
    return `${deltaReais > 0 ? '+' : '−'} ${formatarMoeda(Math.abs(deltaReais))}`;
  }
  if (diferenca === 0) return formatarMoeda2(0);
  return `${diferenca > 0 ? '+' : '−'} ${formatarMoeda2(Math.abs(diferenca) / 100)}`;
}

/** A diferença do `onde: crm` veio da comparação com a segunda fonte, e não da primeira: quando a
 * primeira diverge, a API para ali, e o motivo e a falta não são os da segunda. */
export function daSegundaFonte(s: Seguradora): boolean {
  const sf = s.segunda_fonte;
  if (s.onde !== 'crm' || !sf?.nome || sf.situacao !== 'sem_explicacao') return false;
  if (s.motivo === 'itens_se_compensam') return true;
  if (s.motivo !== sf.motivo) return false;
  const total = centavos(sf.total);
  const falta = centavos(s.falta);
  return falta ? total !== null && total - centavos(s.crm)! === falta : total === null || total === centavos(s.crm);
}

/** O motivo do estado da seguradora. "diferente" é dito pelas duas comparações com o CRM. */
export const motivoDe = (s: Seguradora): string =>
  s.motivo === 'diferente' && !daSegundaFonte(s)
    ? 'O CRM está diferente do portal.'
    : motivo(s.motivo);

// O que fazer quando falta prova; os motivos fora daqui só pedem uma nova leitura.
const O_QUE_FAZER: Record<string, string> = {
  segunda_fonte_ausente: '',
  corte_diferente: '',
  sem_segunda_fonte: 'Nada a fazer aqui: o valor segue sem essa conferência.',
  periodo_incompleto: 'Aguarde a próxima leitura completar o período.',
  csv_dia_alterado: '',
};

/** "faltam R$ 1,00 nas Metas". Valor escondido ou desconhecido não vira número. */
export function frase(s: Seguradora): string {
  if (s.estado === 'bate') return 'está batendo';
  if (s.estado === 'falta_conferir') return 'falta conferir';
  if (s.estado === 'fora') return 'está fora da conta';
  if (s.motivo === 'itens_se_compensam') {
    const n = s.segunda_fonte?.sem_explicacao ?? 0;
    if (n > 0) return `o total bate, mas há diferença em ${n === 1 ? '1 item' : `${n} itens`}`;
    return 'o total bate, mas há diferença entre os itens';
  }
  const segunda = daSegundaFonte(s);
  let falta = centavos(s.falta);
  // Comparada em reais inteiros, a diferença é contada como os valores aparecem.
  const inteiros = segunda && Boolean(s.segunda_fonte?.precisao_reais) && Boolean(falta);
  if (inteiros) {
    falta = 100 * (centavosParaReaisInteiros(centavos(s.segunda_fonte?.total)!) - centavosParaReaisInteiros(centavos(s.crm)!));
  }
  const lugar = s.onde === 'crm' ? 'no CRM' : 'nas Metas';
  if (falta) return `${falta > 0 ? 'faltam' : 'sobram'} ${inteiros ? formatarMoeda(Math.abs(falta) / 100) : reais(Math.abs(falta))} ${lugar}`;
  if (s.onde !== 'crm') return 'as Metas estão diferentes do CRM';
  return `o CRM está diferente ${segunda ? 'da segunda fonte' : 'do portal'}`;
}
export const fraseMaiuscula = (s: Seguradora) => maiuscula(frase(s));

export function notaDaLinha(s: Seguradora): string | undefined {
  if (s.estado === 'bate') {
    const sf = s.segunda_fonte;
    const notas = [
      sf?.nome ? `${nomeSegundaFonte(sf.nome)}: ${textoLeituraSegundaFonte(sf.lida_em).toLowerCase()}` : '',
      s.nao_enviado_metas ? 'Não enviado às Metas' : '',
    ].filter(Boolean);
    return notas.join(' · ') || undefined;
  }
  if (s.motivo === 'mes_incompleto' && s.dados_ate) return `Incompleto, dados até ${diaMes(s.dados_ate)}`;
  if (s.estado !== 'falta_conferir') return motivoDe(s);
  const fazer = O_QUE_FAZER[s.motivo ?? ''] ?? 'Confira de novo depois da próxima leitura.';
  return `${motivoDe(s)} ${fazer}`.trim();
}

export const comPonto = (t: string) => (/[.!?]$/.test(t) ? t : `${t}.`);
