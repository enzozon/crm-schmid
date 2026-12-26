import type { CotacoesJustos } from '../../../api/justos';
import { formatarInteiro } from '../../../utils/producaoFormat';

export type LinhaCotacao = CotacoesJustos['itens'][number];

export const FORMULA_CONVERSAO = 'Conversão sobre o total de cotações = apólices emitidas no mês ÷ total de cotações do mês. O mesmo cliente pode ser cotado várias vezes, e o portal não liga a cotação à apólice.';

const conta = (n: number, um: string, varios: string) => `${formatarInteiro(n)} ${n === 1 ? um : varios}`;

/**
 * Por que as cotações do mês não estão completas. Vazio quando estão.
 * Com `corretorId`, ficam só os motivos que valem para aquela corretora.
 */
export function motivosIncompletos(c: CotacoesJustos, mesCorrente: boolean, corretorId?: string): string[] {
  if (c.completo) return [];
  // Quem não tem cadastro na Justos não tem o que ler, e não deixa o mês incompleto.
  const semDado = c.sem_dado.filter((i) => i.motivo !== 'sem_cadastro_na_justos');
  // No mês corrente a API põe todas em `sem_dado`, até as que já têm a contagem parcial.
  const semLeitura = semDado.filter((i) =>
    (!mesCorrente || i.cotacoes === null) && (!corretorId || i.corretor_id === corretorId)).length;
  const semCadastro = c.sem_cadastro ?? 0;
  const motivos: string[] = [];
  if (semLeitura > 0) motivos.push(corretorId ? 'esta corretora está sem leitura' : conta(semLeitura, 'corretora sem leitura', 'corretoras sem leitura'));
  if (c.producao_parcial) motivos.push('a produção foi lida antes de o mês acabar e as apólices ainda podem crescer');
  if (c.producao_parcial === null) motivos.push('a produção do mês está sem leitura');
  if (c.tem_sem_ligacao) {
    motivos.push(c.sem_ligacao
      ? `${conta(c.sem_ligacao, 'cadastro', 'cadastros')} da Justos sem CNPJ ligado, que pode${c.sem_ligacao === 1 ? '' : 'm'} ter cotado`
      : 'há corretora da Justos sem CNPJ ligado, que pode ter cotado');
  }
  if (semCadastro > 0 && !corretorId) motivos.push(`${conta(semCadastro, 'cadastro', 'cadastros')} da Justos fora da nossa base`);
  const explicado = semDado.length > 0 || c.producao_parcial !== false || c.tem_sem_ligacao || semCadastro > 0;
  return explicado ? motivos : ['alguma leitura falhou'];
}
