import { useState } from 'react';
import { ModalDialog } from '../../components/ModalDialog';
import { Link } from '../../router';
import { ROBOS, SEGURADORAS, type Cartao, type Catalogo, type NomeRobo, type Visao } from './api';
import { ChipSituacao, Icone } from './Chips';
import { detalheSituacao, emAndamento, motivoIndisponivel, situacaoDe, type Envios } from './disparo';
import { contar, FUNCAO, NOME, textoEsperando } from './robosUtils';

interface Props {
  cartoes: Cartao[];
  visao: Visao;
  envios: Envios;
  catalogo: Catalogo;
  gestor: boolean;
  /** Robôs do disparo em curso; null enquanto a pessoa ainda escolhe. */
  lote: readonly NomeRobo[] | null;
  onConfirmar: (robos: NomeRobo[]) => void;
  onClose: () => void;
}

export function PainelDisparo({ cartoes, visao, envios, catalogo, gestor, lote, onConfirmar, onClose }: Props) {
  const linhas = ROBOS.flatMap((robo) => {
    const cartao = cartoes.find((c) => c.robo === robo);
    if (!cartao) return [];
    const leitura = visao.robos[robo];
    const envio = envios[robo];
    const situacao = situacaoDe(cartao, leitura, envio);
    return [
      {
        robo,
        cartao,
        situacao,
        rotina: !SEGURADORAS.includes(robo),
        impedimento: motivoIndisponivel(cartao, situacao, gestor),
        detalhe: detalheSituacao(situacao, cartao, catalogo, leitura, envio),
      },
    ];
  });

  const [marcados, setMarcados] = useState<ReadonlySet<NomeRobo>>(
    () => new Set(linhas.filter((l) => !l.impedimento && (l.rotina || l.cartao.esperando > 0)).map((l) => l.robo)),
  );
  const escolhidos = linhas.filter((l) => marcados.has(l.robo) && !l.impedimento);
  const doLote = lote ? linhas.filter((l) => lote.includes(l.robo)) : [];
  const correndo = doLote.filter((l) => emAndamento(l.situacao)).length;
  const precisam = doLote.filter((l) => l.situacao === 'precisa');
  const prontos = doLote.length - correndo - precisam.length;

  const alternar = (robo: NomeRobo) =>
    setMarcados((atual) => {
      const novo = new Set(atual);
      if (!novo.delete(robo)) novo.add(robo);
      return novo;
    });

  const resumo = lote
    ? [
        correndo > 0 ? `${correndo} em andamento` : null,
        contar(prontos, 'pronto', 'prontos'),
        precisam.length > 0 ? contar(precisam.length, 'precisa de você', 'precisam de você') : null,
      ]
        .filter(Boolean)
        .join(' · ')
    : escolhidos.length === 0
      ? 'Marque pelo menos 1 robô'
      : `${contar(escolhidos.length, 'robô marcado', 'robôs marcados')} · ${textoEsperando(
          escolhidos.reduce((soma, l) => soma + l.cartao.esperando, 0),
        )}`;

  return (
    <ModalDialog
      open
      size="wide"
      title="Disparar robôs"
      description={
        !lote
          ? 'Desmarque os robôs que não devem rodar agora.'
          : correndo > 0
            ? 'Acompanhe cada robô na linha dele. Fechar não interrompe o disparo.'
            : 'O disparo terminou. Confira o resultado de cada robô.'
      }
      onClose={onClose}
      footer={
        <>
          <span className="robo-painel-resumo" role="status">
            {resumo}
          </span>
          {lote ? (
            <>
              {correndo === 0 && precisam[0] ? (
                <Link to={`/robos/${precisam[0].robo}`} className="btn btn-secondary">
                  Ver {NOME[precisam[0].robo]}
                </Link>
              ) : null}
              {/* o botão de confirmar sumiu: o foco segue para cá */}
              <button key="fechar" type="button" className="btn btn-primary" autoFocus onClick={onClose}>
                {correndo > 0 ? 'Fechar e acompanhar na lista' : 'Concluir'}
              </button>
            </>
          ) : (
            <>
              <button type="button" className="btn btn-secondary" onClick={onClose}>
                Cancelar
              </button>
              <button
                key="confirmar"
                type="button"
                className="btn btn-primary"
                disabled={escolhidos.length === 0}
                onClick={() => onConfirmar(escolhidos.map((l) => l.robo))}
              >
                Confirmar disparo
              </button>
            </>
          )}
        </>
      }
    >
      <p className="robo-aviso">
        <Icone forma="ok" tamanho={20} />
        <span>
          <strong>O disparo só prepara a prévia.</strong> O envio à seguradora continua pedindo a aprovação do gestor.
        </span>
      </p>
      <ul className="robo-disparos" aria-label="Robôs">
        {linhas.map(({ robo, cartao, situacao, rotina, impedimento, detalhe }) => {
          const noLote = lote?.includes(robo) ?? false;
          const info = (
            <span className="robo-disparo-info">
              <span className="robo-disparo-nome">
                <strong>{NOME[robo]}</strong>{' '}
                <span className={cartao.esperando > 0 ? 'robo-espera' : 'robo-sub'}>
                  {rotina ? 'Rotina' : textoEsperando(cartao.esperando)}
                </span>
              </span>
              <span className="robo-sub">{FUNCAO[robo]}</span>
              {lote ? (
                noLote && detalhe ? (
                  <span className="robo-disparo-nota">{detalhe}</span>
                ) : null
              ) : impedimento ? (
                <span className="robo-disparo-nota">{impedimento}</span>
              ) : null}
            </span>
          );
          return (
            <li key={robo}>
              {lote ? (
                <div className="robo-disparo-linha">
                  {info}
                  {noLote ? <ChipSituacao situacao={situacao} /> : <span className="robo-sub">Não incluído</span>}
                </div>
              ) : (
                <label className={`robo-disparo-linha robo-disparo-escolha${impedimento ? ' robo-disparo-off' : ''}`}>
                  <span className="robo-caixa">
                    <input
                      type="checkbox"
                      checked={!impedimento && marcados.has(robo)}
                      disabled={Boolean(impedimento)}
                      onChange={() => alternar(robo)}
                    />
                  </span>
                  {info}
                </label>
              )}
            </li>
          );
        })}
      </ul>
    </ModalDialog>
  );
}
