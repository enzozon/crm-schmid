import type { CotacoesJustos, RankingJustos } from '../../../api/justos';
import { dinheiro, mesAno } from './contas';
import { formatarInteiro } from '../../../utils/producaoFormat';
import { listaMeses } from './textos';

export interface ListaLigar {
  codigo: 'cairam' | 'pararam' | 'cotam' | 'sem_producao' | 'sem_cotacao';
  titulo: string;
  itens: { corretor_id: string; nome: string; motivo: string }[];
  /** `sem_dado`: a lista vazia não quer dizer que não há ninguém. */
  estado: 'ok' | 'carregando' | 'sem_dado';
  /** Texto quando não há nomes. */
  vazio: string;
  nota?: string;
}

/** A API também traz quem parou ou só cancelou; no ranking ficam as que venderam. */
export const queVenderam = (ranking: RankingJustos) =>
  ranking.itens.filter((i) => i.premio_centavos > 0 || i.quantidade > 0);

const pct = (bp: number) => `${Math.abs(bp / 100).toLocaleString('pt-BR', { maximumFractionDigits: 1 })}%`;

/** Por que não dá para comparar o último mês fechado com o anterior; nulo quando dá. */
function semComparacao(r: RankingJustos): string | null {
  if (!r.mes_atual || !r.mes_base) return 'Ainda não há dois meses fechados para comparar.';
  const { mes_atual, mes_base } = r;
  const faltam = [...(r.sem_producao_meses_faltantes ?? []), ...r.competencias_sem_detalhe]
    .filter((m, i, todos) => (m === mes_atual || m === mes_base) && todos.indexOf(m) === i);
  if (faltam.length > 0) return `Falta o detalhe de ${listaMeses(faltam)} para comparar.`;
  return r.sem_producao == null ? 'Falta o detalhe dos meses para comparar.' : null;
}

/**
 * @param ranking do período da tela, de onde vem quem não produziu no ano
 * @param fechado do último mês fechado, com a comparação; indefinido enquanto carrega, nulo se falhou
 * @param cotacoes do último mês fechado, com a mesma convenção
 */
export function montarListas(
  ranking: RankingJustos, fechado: RankingJustos | null | undefined, cotacoes: CotacoesJustos | null | undefined,
): ListaLigar[] {
  const atual = ranking.mes_atual ? mesAno(ranking.mes_atual) : '';
  const base = ranking.mes_base ? mesAno(ranking.mes_base) : '';
  const impedimento = semComparacao(ranking) ?? (fechado === null ? 'Não foi possível carregar a comparação.' : null);
  const comparacao = (codigo: 'cairam' | 'pararam', titulo: string, vazio: string, itens: ListaLigar['itens']): ListaLigar =>
    impedimento ? { codigo, titulo, itens: [], estado: 'sem_dado', vazio: impedimento }
      : { codigo, titulo, itens, estado: fechado ? 'ok' : 'carregando', vazio };
  const perda = (i: RankingJustos['itens'][number]) => (i.anterior_premio_centavos ?? 0) - i.premio_centavos;
  const comparadas = fechado?.itens ?? [];

  const deCotacoes = (
    codigo: 'cotam' | 'sem_cotacao', titulo: string, lista: CotacoesJustos['itens'], vazio: string,
    motivo: (i: CotacoesJustos['itens'][number]) => string,
  ): ListaLigar => {
    const incompleta = !ranking.mes_atual || cotacoes === null || (cotacoes !== undefined && !cotacoes.completo);
    return {
      codigo, titulo,
      itens: lista.map((i) => ({ corretor_id: i.corretor_id, nome: i.nome, motivo: motivo(i) })),
      estado: lista.length > 0 ? 'ok' : incompleta ? 'sem_dado' : cotacoes ? 'ok' : 'carregando',
      vazio: !ranking.mes_atual ? 'Ainda não há mês fechado para olhar as cotações.'
        : incompleta ? `Faltam leituras de ${atual}: a lista vazia não quer dizer que não haja ninguém para ligar.` : vazio,
    };
  };

  const faltantes = ranking.sem_producao_meses_faltantes ?? [];
  return [
    comparacao('cairam', 'Caíram', `Nenhuma corretora caiu de ${base} para ${atual}.`,
      comparadas.filter((i) => i.situacao === 'caiu').sort((a, b) => perda(b) - perda(a)).map((i) => ({
        corretor_id: i.corretor_id, nome: i.nome,
        motivo: `Emitiu ${dinheiro(i.premio_centavos)} em ${atual}, ${i.variacao_bp == null ? 'menos' : `${pct(i.variacao_bp)} menos`} que em ${base}.`,
      }))),
    comparacao('pararam', 'Pararam', `Nenhuma corretora parou de ${base} para ${atual}.`,
      comparadas.filter((i) => i.situacao === 'parou').sort((a, b) => perda(b) - perda(a)).map((i) => ({
        corretor_id: i.corretor_id, nome: i.nome,
        motivo: `Emitiu ${dinheiro(i.anterior_premio_centavos ?? 0)} em ${base} e nada em ${atual}.`,
      }))),
    deCotacoes('cotam', 'Cotam e não vendem', cotacoes?.cotam_e_nao_vendem ?? [],
      `Todas as que cotaram em ${atual} emitiram apólice.`,
      (i) => `${formatarInteiro(i.cotacoes)} ${i.cotacoes === 1 ? 'cotação' : 'cotações'} em ${atual} e nenhuma apólice.`),
    {
      codigo: 'sem_producao', titulo: 'Sem produção',
      itens: (ranking.sem_producao ?? []).map((i) => ({ ...i, motivo: 'Nenhuma apólice desde jan/2026.' })),
      estado: ranking.sem_producao == null ? 'sem_dado' : 'ok',
      vazio: ranking.sem_producao == null ? 'Nenhum mês com detalhe por corretora.' : 'Todas emitiram apólice desde jan/2026.',
      nota: faltantes.length > 0 ? `Nos meses com detalhe (faltam ${listaMeses(faltantes)}).` : undefined,
    },
    deCotacoes('sem_cotacao', 'Sem cotação', cotacoes?.sem_cotacao ?? [],
      `Todas cotaram em ${atual}.`, () => `Nenhuma cotação em ${atual}.`),
  ];
}
