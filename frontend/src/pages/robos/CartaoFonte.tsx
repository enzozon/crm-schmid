import type { Fonte } from './api';
import { ChipSituacao } from './Chips';
import { situacaoFonte } from './disparo';
import { funcaoFonte, NOME_FONTE, quando } from './robosUtils';

const SEM_ACESSO = 'Seu perfil não vê o registro desta coleta (só quem edita as Metas).';

/** Frase curta do que a fonte faz agora ou fez por último. */
export function frasefonte(fonte: Fonte, recem = false): string {
  if (fonte.situacao === 'restrito') return SEM_ACESSO;
  if (fonte.situacao === 'rodando') return 'Lendo o portal agora.';
  if (fonte.situacao === 'desligado') return 'Coleta automática desligada.';
  if (fonte.situacao === 'sem_registro') return 'Ainda não há registro de rodada.';
  const texto = fonte.motivo ?? fonte.resultado ?? '';
  return recem ? `Acabou de rodar. ${texto}` : texto;
}

export function CartaoFonte({
  fonte,
  recem = false,
  idTitulo,
  ficha = false,
}: {
  fonte: Fonte;
  recem?: boolean;
  idTitulo?: string;
  ficha?: boolean;
}) {
  const Titulo = ficha ? 'h2' : 'h3';
  const situacao = situacaoFonte(fonte, recem);
  const restrito = fonte.situacao === 'restrito';
  return (
    <article className={ficha ? 'routine-card robot-card' : 'routine-card'}>
      <div className="routine-top">
        <Titulo id={idTitulo} className={ficha ? 'robot-name' : 'routine-name'}>
          {NOME_FONTE[fonte.id] ?? fonte.id}
        </Titulo>
        <ChipSituacao situacao={situacao} />
      </div>
      <p className="routine-text">{funcaoFonte(fonte)}</p>
      {restrito ? (
        <p className="routine-text">{SEM_ACESSO}</p>
      ) : (
        <>
          <p className="routine-text">
            <strong>Última:</strong>{' '}
            {fonte.ultima_em ? quando(fonte.ultima_em) : 'sem registro'}
          </p>
          <p className="routine-text">
            <strong>Resultado:</strong>{' '}
            {fonte.situacao === 'rodando' ? 'Lendo o portal agora.' : (fonte.resultado ?? 'sem registro')}
          </p>
          <p className="routine-text">
            <strong>Próxima:</strong>{' '}
            {fonte.situacao === 'desligado'
              ? 'Desligada'
              : fonte.proxima_execucao
                ? `${quando(fonte.proxima_execucao)} (horário do serviço de leitura)`
                : 'sem horário registrado'}
          </p>
          {fonte.motivo ? (
            <div className={`robot-fail-box${fonte.situacao === 'falha' ? ' fail-active' : ''}`}>
              <div className="robot-info-row">
                <strong>Por quê:</strong> {fonte.motivo}
              </div>
              <div className="robot-info-row">
                <strong>O que fazer:</strong> {fonte.orientacao}
              </div>
            </div>
          ) : null}
        </>
      )}
    </article>
  );
}
