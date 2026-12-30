import type { ReactNode } from 'react';
import { apiFetch } from '../../api/client';
import { Link } from '../../router';
import { ROBOS, type NomeRobo, type Rotina, type SituacaoRotina } from './api';
import { Icone } from './Chips';
import { quando } from './robosUtils';

const SITUACOES: Record<SituacaoRotina, string> = {
  com_erro: 'Com erro na última tentativa',
  atrasada: 'Atrasada',
  em_andamento: 'Em andamento',
  manutencao: 'Em manutenção',
  sem_registro: 'Sem registro',
  sem_prazo: 'Sem prazo definido',
  em_dia: 'Em dia',
};

type Grupo = 'atencao' | 'fora' | 'outras' | 'em_dia';

/** Na ordem em que a pessoa precisa olhar. */
const GRUPOS: Record<Grupo, string> = {
  atencao: 'Precisam de atenção',
  fora: 'Fora do ar por aviso',
  outras: 'Outras situações',
  em_dia: 'Em dia',
};

// A Youse entra por pacote à mão (spec 055): sem registro é pacote nunca importado.
const semPacote = (r: Rotina) => r.id === 'coleta_youse' && r.situacao === 'sem_registro';
const peso = (r: Rotina) => (r.situacao === 'com_erro' ? 0 : r.situacao === 'atrasada' ? 1 : 2);

// A API pode ganhar situação nova antes da tela.
const textoSituacao = (r: Rotina) =>
  (SITUACOES as Partial<Record<string, string>>)[r.situacao] ?? 'Situação desconhecida';

function grupo(r: Rotina): Grupo {
  if (peso(r) < 2 || semPacote(r)) return 'atencao';
  if (r.situacao === 'manutencao') return 'fora';
  return r.situacao === 'em_dia' ? 'em_dia' : 'outras';
}

/** Só devolve destino que existe no CRM; sem destino, sem botão. */
function destino(r: Rotina): { para: string; rotulo: string } | null {
  if (semPacote(r)) return { para: '/producao/youse', rotulo: 'Importar pacote' };
  const robo = r.id.startsWith('teste_') ? 'canario' : r.id.replace(/^(coleta|leitura)_/, '');
  return ROBOS.includes(robo as NomeRobo) ? { para: `/robos/${robo}`, rotulo: 'Abrir o robô' } : null;
}

const TRACOS = {
  erro: (
    <>
      <circle cx="12" cy="12" r="9.5" />
      <path d="m9 9 6 6m0-6-6 6" />
    </>
  ),
  manutencao: (
    <path d="M14.7 6.3a4 4 0 0 0-5.3 5.2L3.5 17.4a2.1 2.1 0 0 0 3 3l5.9-5.9a4 4 0 0 0 5.2-5.3l-2.6 2.6-2.8-.7-.7-2.8z" />
  ),
};

function Desenho({ traco }: { traco: ReactNode }) {
  return (
    <svg
      className="robo-icone"
      width={22}
      height={22}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2.1"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {traco}
    </svg>
  );
}

function Cartao({ r }: { r: Rotina }) {
  const tom = r.situacao === 'com_erro' ? 'erro' : r.situacao === 'manutencao' ? 'neutro' : 'aviso';
  const boa = r.ultima_boa ? quando(r.ultima_boa) : null;
  const tentativa = r.ultima_tentativa ? quando(r.ultima_tentativa) : null;
  const botao = r.situacao === 'manutencao' ? null : destino(r);
  return (
    <li className={`saude-cartao saude-cartao-${tom}`}>
      {tom === 'erro' ? (
        <Desenho traco={TRACOS.erro} />
      ) : tom === 'neutro' ? (
        <Desenho traco={TRACOS.manutencao} />
      ) : (
        // O "erro" dos chips é o triângulo de alerta.
        <Icone forma="erro" tamanho={22} />
      )}
      <div className="saude-corpo">
        <p className="saude-nome">{r.nome}</p>
        <p className="saude-situacao">
          {semPacote(r) ? 'Sem pacote' : (r.aviso ?? textoSituacao(r))}
        </p>
        <p className="saude-quando">
          {semPacote(r) ? (
            'Nenhum pacote importado ainda'
          ) : (
            <>
              {tentativa && tentativa !== boa ? `Última tentativa: ${tentativa} · ` : null}
              {`Última boa: ${boa ?? 'sem registro'}`}
            </>
          )}
        </p>
      </div>
      {botao ? (
        <Link
          to={botao.para}
          className="btn btn-secondary btn-sm saude-botao"
          aria-label={`${botao.rotulo}: ${r.nome}`}
        >
          {botao.rotulo}
        </Link>
      ) : null}
    </li>
  );
}

function Linha({ r }: { r: Rotina }) {
  const emDia = r.situacao === 'em_dia';
  const boa = r.ultima_boa ? quando(r.ultima_boa) : 'sem registro';
  const tentativa = r.ultima_tentativa ? quando(r.ultima_tentativa) : null;
  return (
    <li className={emDia ? 'saude-linha' : 'saude-linha saude-linha-outra'}>
      <Icone forma={emDia ? 'ok' : r.situacao === 'em_andamento' ? 'fila' : 'neutro'} tamanho={14} />
      <span className="saude-linha-nome">
        {r.nome}
        {emDia ? null : <span className="saude-situacao">{textoSituacao(r)}</span>}
      </span>
      <span className="saude-quando">
        {!emDia && tentativa && tentativa !== boa ? `Última tentativa: ${tentativa} · ` : null}
        {emDia ? boa : `Última boa: ${boa}`}
      </span>
    </li>
  );
}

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
  const rotinas = [...(dados ?? [])].sort((a, b) => peso(a) - peso(b));
  const grupos = (Object.keys(GRUPOS) as Grupo[]).map((id) => ({
    id,
    itens: rotinas.filter((r) => grupo(r) === id),
  }));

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
      {dados?.length === 0 && !erro ? (
        <p className="surface-card robo-vazio">Nenhuma rotina de saúde disponível.</p>
      ) : null}
      {rotinas.length > 0 && grupos[0]?.itens.length === 0 ? (
        <p className="robo-sub">Nenhuma rotina precisa de atenção.</p>
      ) : null}
      {grupos.map(({ id, itens }) => {
        if (itens.length === 0) return null;
        const cartoes = id === 'atencao' || id === 'fora';
        return (
          <div key={id} className="saude-grupo">
            <h3 id={`saude-${id}`} className="saude-grupo-titulo">
              {GRUPOS[id]} ({itens.length})
            </h3>
            <ul
              className={cartoes ? 'saude-cartoes' : 'surface-card saude-lista'}
              aria-labelledby={`saude-${id}`}
            >
              {itens.map((r) =>
                cartoes ? <Cartao key={r.id} r={r} /> : <Linha key={r.id} r={r} />,
              )}
            </ul>
          </div>
        );
      })}
    </section>
  );
}
