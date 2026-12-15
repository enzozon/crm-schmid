import type { ReactNode } from 'react';
import type { ResultadoRodada, Rodada, SituacaoFila } from './api';
import type { Situacao } from './disparo';
import { contar, quando, RESULTADO_RODADA, SITUACAO_FILA } from './robosUtils';

type Forma = 'ok' | 'erro' | 'aviso' | 'fila' | 'rodando' | 'neutro' | 'disparar' | 'seta';

const TRACOS: Record<Forma, ReactNode> = {
  ok: (
    <>
      <circle cx="12" cy="12" r="9.5" />
      <path d="m8.2 12.3 2.5 2.6 5.2-5.4" />
    </>
  ),
  erro: (
    <>
      <path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z" />
      <path d="M12 9v4" />
      <path d="M12 17h.01" />
    </>
  ),
  aviso: (
    <>
      <rect x="3" y="3" width="18" height="18" rx="3" />
      <path d="M12 8v4.5" />
      <path d="M12 16h.01" />
    </>
  ),
  fila: (
    <>
      <circle cx="12" cy="12" r="9.5" />
      <path d="M12 7v5l3.2 2" />
    </>
  ),
  rodando: <path d="M21 12a9 9 0 1 1-6.2-8.56" />,
  neutro: (
    <>
      <circle cx="12" cy="12" r="9.5" />
      <path d="M8 12h8" />
    </>
  ),
  disparar: <polygon points="6 4 20 12 6 20 6 4" />,
  seta: <path d="m6 9 6 6 6-6" />,
};

export function Icone({ forma, tamanho = 17 }: { forma: Forma; tamanho?: number }) {
  return (
    <svg
      className={`robo-icone robo-icone-${forma}`}
      width={tamanho}
      height={tamanho}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2.1"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {TRACOS[forma]}
    </svg>
  );
}

type Tom = 'ok' | 'erro' | 'aviso' | 'andamento' | 'neutro';

function Chip({ forma, tom, children }: { forma: Forma; tom: Tom; children: ReactNode }) {
  return (
    <span className={`robo-chip robo-tom-${tom}`}>
      <Icone forma={forma} />
      <span>{children}</span>
    </span>
  );
}

const SITUACAO: Record<Situacao, { forma: Forma; tom: Tom; label: string }> = {
  na_fila: { forma: 'fila', tom: 'aviso', label: 'Na fila' },
  rodando: { forma: 'rodando', tom: 'andamento', label: 'Rodando' },
  pronto: { forma: 'ok', tom: 'ok', label: 'Pronto' },
  precisa: { forma: 'erro', tom: 'erro', label: 'Precisa de você' },
  em_dia: { forma: 'ok', tom: 'ok', label: 'Em dia' },
  sem_dados: { forma: 'neutro', tom: 'neutro', label: 'Sem dados' },
};

export const rotuloSituacao = (s: Situacao) => SITUACAO[s].label;

export function ChipSituacao({ situacao }: { situacao: Situacao }) {
  const { forma, tom, label } = SITUACAO[situacao];
  return (
    <Chip forma={forma} tom={tom}>
      {label}
    </Chip>
  );
}

const RESULTADO: Record<ResultadoRodada, { forma: Forma; tom: Tom }> = {
  ok: { forma: 'ok', tom: 'ok' },
  parcial: { forma: 'aviso', tom: 'aviso' },
  erro: { forma: 'erro', tom: 'erro' },
};

export function ChipResultado({ resultado }: { resultado: ResultadoRodada }) {
  return <Chip {...RESULTADO[resultado]}>{RESULTADO_RODADA[resultado]}</Chip>;
}

const FILA: Record<SituacaoFila, { forma: Forma; tom: Tom }> = {
  esperando: { forma: 'neutro', tom: 'neutro' },
  na_fila: { forma: 'fila', tom: 'aviso' },
  rodando: { forma: 'rodando', tom: 'andamento' },
  previa_pronta: { forma: 'ok', tom: 'ok' },
  bloqueado: { forma: 'erro', tom: 'erro' },
};

export function ChipFila({ situacao }: { situacao: SituacaoFila }) {
  return <Chip {...FILA[situacao]}>{SITUACAO_FILA[situacao]}</Chip>;
}

/** Da mais antiga para a mais nova, uma forma por resultado, com o resumo em palavras. */
export function UltimasRodadas({ rodadas }: { rodadas: Rodada[] | null }) {
  if (rodadas === null) return <span className="robo-sub">Não foi possível carregar</span>;
  const ultima = rodadas[0];
  if (!ultima) return <span className="robo-sub">Sem histórico</span>;
  const texto =
    ultima.resultado === 'erro'
      ? 'A última falhou'
      : ultima.resultado === 'parcial'
        ? 'A última teve ressalva'
        : rodadas.every((r) => r.resultado === 'ok')
          ? contar(rodadas.length, 'sem falha', 'sem falha')
          : 'A última deu certo';
  return (
    <div className="robo-rodadas">
      <ul className="robo-formas" aria-label="Últimas rodadas, da mais antiga para a mais nova">
        {rodadas
          .slice(0, 3)
          .reverse()
          .map((r) => {
            const rotulo = `${RESULTADO_RODADA[r.resultado]}: ${quando(r.terminada_em)}`;
            return (
              <li key={r.id} className={`robo-forma-${RESULTADO[r.resultado].tom}`} title={rotulo}>
                <Icone forma={RESULTADO[r.resultado].forma} />
                <span className="sr-only">{rotulo}</span>
              </li>
            );
          })}
      </ul>
      <span className="robo-sub">{texto}</span>
    </div>
  );
}
