import { apiFetch } from '../../api/client';
import { type Rotina, type SituacaoRotina } from './api';
import { SeloEstado } from './Chips';
import { quando } from './robosUtils';

/** Na ordem em que a pessoa precisa olhar. */
const SITUACOES: Record<
  SituacaoRotina,
  { texto: string; tom: 'error' | 'warn' | 'neutral' | 'success'; forma: 'erro' | 'aviso' | 'neutro' | 'ok' }
> = {
  com_erro: { texto: 'Com erro', tom: 'error', forma: 'erro' },
  atrasada: { texto: 'Atrasada', tom: 'warn', forma: 'aviso' },
  em_andamento: { texto: 'Em andamento', tom: 'neutral', forma: 'neutro' },
  manutencao: { texto: 'Em manutenção', tom: 'neutral', forma: 'neutro' },
  sem_registro: { texto: 'Sem registro', tom: 'neutral', forma: 'neutro' },
  sem_prazo: { texto: 'Sem prazo definido', tom: 'neutral', forma: 'neutro' },
  em_dia: { texto: 'Em dia', tom: 'success', forma: 'ok' },
};
const ORDEM = Object.keys(SITUACOES);

export async function lerRotinas(signal: AbortSignal): Promise<Rotina[]> {
  const dados = (await (await apiFetch('/robos/rotinas', { signal })).json()) as unknown;
  if (!Array.isArray(dados)) throw new Error('Resposta inválida em /robos/rotinas');
  return dados as Rotina[];
}

export interface LeituraRotinas {
  dados: Rotina[] | null;
  erro: boolean;
}

export function SaudeRotinas({ dados, erro }: LeituraRotinas) {
  const rotinas = [...(dados ?? [])].sort(
    (a, b) => ORDEM.indexOf(a.situacao) - ORDEM.indexOf(b.situacao),
  );

  return (
    <section className="robo-secao" aria-labelledby="sec-saude">
      <div className="robo-secao-topo">
        <h2 id="sec-saude" className="robo-titulo-secao">
          Saúde das rotinas
        </h2>
        <span className="robo-sub">Quando cada uma deu certo pela última vez</span>
      </div>
      {erro ? (
        <p className="alert alert-warn" role="status">
          {dados ? 'Sem atualização da saúde das rotinas.' : 'Não foi possível carregar a saúde das rotinas.'}
        </p>
      ) : null}
      {!dados && !erro ? (
        <p className="surface-card robo-vazio" role="status">
          Carregando…
        </p>
      ) : null}
      {rotinas.length > 0 ? (
        <ul className="surface-card saude-lista">
          {rotinas.map((r) => {
            const { tom, forma, ...situacao } = SITUACOES[r.situacao];
            // A Youse entra por pacote à mão (spec 055): sem registro é pacote nunca importado.
            const semPacote = r.id === 'coleta_youse' && r.situacao === 'sem_registro';
            const texto = semPacote ? 'Sem pacote' : situacao.texto;
            const boa = r.ultima_boa ? quando(r.ultima_boa) : null;
            const tentativa = r.ultima_tentativa ? quando(r.ultima_tentativa) : null;
            return (
              <li key={r.id} className="saude-linha">
                <span className="saude-nome">{r.nome}</span>
                <span className="saude-chip">
                  <SeloEstado tom={tom} forma={forma}>
                    {r.aviso ?? texto}
                  </SeloEstado>
                </span>
                <span className="saude-quando">
                  {semPacote ? 'Nenhum pacote importado ainda' : `Última boa: ${boa ?? 'sem registro'}`}
                  {tentativa && tentativa !== boa ? ` · tentativa: ${tentativa}` : null}
                </span>
              </li>
            );
          })}
        </ul>
      ) : null}
    </section>
  );
}
