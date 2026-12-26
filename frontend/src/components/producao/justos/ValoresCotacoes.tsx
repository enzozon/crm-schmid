import type { CotacoesJustos } from '../../../api/justos';
import { formatarInteiro, formatarPctPontos } from '../../../utils/producaoFormat';
import { mesAno } from './contas';
import { motivosIncompletos, type LinhaCotacao } from './cotacoes';
import type { Consulta } from './useConsulta';

export const SemDado = ({ texto = 'sem dado' }: { texto?: string }) => <span className="just-sem-dado">{texto}</span>;

export interface CotacoesDoMes {
  consulta: Consulta<CotacoesJustos>;
  /** Mês do calendário ainda correndo: a rota conta, mas não dá taxa. */
  mesCorrente: boolean;
}

const linhaDe = ({ consulta }: CotacoesDoMes, corretorId: string): LinhaCotacao | undefined =>
  consulta.dados?.itens.find((i) => i.corretor_id === corretorId);

const carregando = ({ consulta }: CotacoesDoMes) => !consulta.dados && !consulta.falha;

export function ValorCotacoes({ mes, corretorId }: { mes: CotacoesDoMes; corretorId: string }) {
  if (carregando(mes)) return '…';
  const linha = linhaDe(mes, corretorId);
  if (linha?.cotacoes == null) return <SemDado />;
  const parcial = !mes.mesCorrente && mes.consulta.dados?.sem_dado.some((i) => i.corretor_id === corretorId);
  return <>{formatarInteiro(linha.cotacoes)}{parcial && <SemDado texto=" (parcial)" />}</>;
}

export function ValorConversao({ mes, corretorId }: { mes: CotacoesDoMes; corretorId: string }) {
  if (carregando(mes)) return '…';
  const linha = linhaDe(mes, corretorId);
  if (linha?.conversao_bp != null) return formatarPctPontos(linha.conversao_bp / 100);
  if (mes.consulta.dados && mes.mesCorrente) return <SemDado texto="mês aberto" />;
  return <SemDado texto={linha?.cotacoes === 0 ? 'sem taxa' : 'sem dado'} />;
}

export function AvisoCotacoes({ mes: { consulta, mesCorrente }, corretorId }: { mes: CotacoesDoMes; corretorId?: string }) {
  if (consulta.falha) {
    return (
      <div className="alert alert-warn" role="alert">
        <span className="just-aviso-texto">Não foi possível carregar as cotações.</span>
        <button type="button" className="btn btn-secondary btn-sm" onClick={consulta.repetir}>Tentar novamente</button>
      </div>
    );
  }
  const { dados } = consulta;
  if (!dados) return null;
  const motivos = motivosIncompletos(dados, mesCorrente, corretorId);
  if (motivos.length === 0 && !mesCorrente) return null;
  return (
    <p className="alert alert-warn just-aviso-cotacoes" role="status">
      {mesCorrente
        ? `Cotações de ${mesAno(dados.competencia)} contadas até agora. A conversão sai quando o mês fecha.`
        : `Cotações de ${mesAno(dados.competencia)} com dados incompletos: ${motivos.join('; ')}.`}
      {mesCorrente && motivos.length > 0 && ` Dados incompletos: ${motivos.join('; ')}.`}
    </p>
  );
}
