import { useCallback, useState, type ReactNode } from 'react';
import { useAuth } from '../../auth/AuthContext';
import { useRouter } from '../../router';
import {
  lerVisao,
  REFETCH_DISPARO_MS,
  REFETCH_ROBOS_MS,
  ROBOS,
  SEGURADORAS,
  useCatalogo,
  useConsulta,
  type NomeRobo,
  type Visao,
} from './api';
import { emAndamento, situacaoDe, useDisparo } from './disparo';
import { PainelDisparo } from './PainelDisparo';
import { caminhoPipeline } from './robosUtils';

const lerTodos = (signal: AbortSignal, anterior: Visao | null) => lerVisao(ROBOS, signal, anterior);

/** Consulta, disparo e janela de disparo, iguais no Painel, no Estúdio e no pipeline. */
export function useTelaRobos(aoVerPrevias?: (robo: NomeRobo) => void) {
  const { user, clearSession } = useAuth();
  const { location, navigate } = useRouter();
  const catalogo = useCatalogo();
  const [recarga, setRecarga] = useState(0);
  const [rapido, setRapido] = useState(false);
  const [roboDisparo, setRoboDisparo] = useState<NomeRobo | null>(null);

  const recarregar = useCallback(() => setRecarga((n) => n + 1), []);
  const onUnauthorized = useCallback(() => {
    clearSession();
    navigate('/entrar', { replace: true });
  }, [clearSession, navigate]);

  const { dados: visao, erro: erroLeitura } = useConsulta(lerTodos, {
    onUnauthorized,
    recarga,
    intervaloMs: rapido ? REFETCH_DISPARO_MS : REFETCH_ROBOS_MS,
  });
  const { envios, disparar, limparEnvio } = useDisparo(onUnauthorized, recarregar);

  const cartoes = visao?.cartoes ?? null;
  const algumCorrendo = (cartoes ?? []).some((cartao) =>
    emAndamento(situacaoDe(cartao, visao?.robos[cartao.robo], envios[cartao.robo])),
  );
  if (rapido !== algumCorrendo) {
    setRapido(algumCorrendo);
  }

  /** Seguradora abre a janela com os pedidos; rotina não tem pedidos e dispara direto. */
  function abrirDisparo(robo: NomeRobo) {
    if (!SEGURADORAS.includes(robo)) {
      void disparar(robo, undefined, visao?.robos[robo]);
      return;
    }
    limparEnvio(robo);
    setRoboDisparo(robo);
  }

  const janelaDisparo: ReactNode =
    roboDisparo && visao ? (
      <PainelDisparo
        key={roboDisparo}
        robo={roboDisparo}
        fila={visao.robos[roboDisparo]?.fila ?? null}
        lidaEm={visao.robos[roboDisparo]?.lidaEm ?? 0}
        envio={envios[roboDisparo]}
        catalogo={catalogo}
        onConfirmar={(parIds) => disparar(roboDisparo, parIds, visao.robos[roboDisparo])}
        onRecarregar={recarregar}
        onVerPrevias={() => {
          setRoboDisparo(null);
          if (aoVerPrevias) aoVerPrevias(roboDisparo);
          else {
            navigate(caminhoPipeline(roboDisparo, 'previa'), {
              state: { from: location.pathname },
            });
          }
        }}
        onClose={() => setRoboDisparo(null)}
      />
    ) : null;

  return {
    gestor: user?.papel === 'gestor',
    catalogo,
    visao,
    cartoes,
    semAtualizacao: visao !== null && (erroLeitura || visao.semAtualizacao),
    envios,
    recarregar,
    onUnauthorized,
    abrirDisparo,
    janelaDisparo,
  };
}
