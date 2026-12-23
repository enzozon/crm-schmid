import { useCallback, useRef, useState } from 'react';
import { ApiError } from '../../api/client';
import {
  dispararRobo,
  SEGURADORAS,
  type Cartao,
  type Catalogo,
  type Fonte,
  type ItemFila,
  type LeituraRobo,
  type NomeRobo,
  type Recusado,
  type RespostaDisparo,
} from './api';
import { contar, ehEtapasValidas, falhaPreparo, motivoRecusado, orientacaoDoCodigo } from './robosUtils';

export interface Envio {
  fase: 'enviando' | 'aceito' | 'falhou';
  /** Quando a API respondeu; só vale a leitura que começou depois. */
  em: number;
  parIds: string[];
  conhecidas: string[] | null;
  disparados: number;
  ignorados: Recusado[];
  recusados: Recusado[];
  mensagem: string | null;
}

export type Envios = Partial<Record<NomeRobo, Envio>>;

export type Situacao =
  | 'na_fila' | 'rodando' | 'rodou' | 'pausado' | 'pronto' | 'precisa' | 'ressalva' | 'em_dia' | 'desligado' | 'sem_dados';

export const emAndamento = (s: Situacao) => s === 'na_fila' || s === 'rodando';

export function mensagemFalhaDisparo(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 403) return 'Seu perfil não pode disparar este robô.';
    if (error.status === 404) return 'Robô não encontrado.';
    if (error.status === 409) {
      if (error.detail === 'robo_pausado') return 'Este robô está com o disparo pausado.';
      if (error.detail === 'robo_parado') return 'O serviço deste robô está desligado. Nada entrou na fila.';
      return 'Já está em andamento ou com o disparo pausado.';
    }
    if (error.status === 422) return 'Marque entre 1 e 100 pedidos prontos para disparar.';
    if (error.status === 423) return 'Este robô está desligado na configuração.';
  }
  return 'Não foi possível disparar. Tente de novo.';
}

/** Dispara um robô (com `parIds` nas seguradoras; sem corpo nas rotinas) sem duplicar clique duplo. */
export function useDisparo(onUnauthorized: () => void, aoResponder: () => void) {
  const [envios, setEnvios] = useState<Envios>({});
  const ocupados = useRef(new Set<NomeRobo>());

  const disparar = useCallback(
    async (
      robo: NomeRobo,
      parIds?: readonly string[],
      leitura?: LeituraRobo,
    ): Promise<RespostaDisparo | null> => {
      if (ocupados.current.has(robo)) return null;
      ocupados.current.add(robo);
      const ids = parIds ? [...parIds] : [];
      const conhecidas = leitura?.rodadas?.map((r) => r.id) ?? null;

      setEnvios((atual) => ({
        ...atual,
        [robo]: {
          fase: 'enviando',
          em: 0,
          parIds: ids,
          conhecidas,
          disparados: 0,
          ignorados: [],
          recusados: [],
          mensagem: null,
        },
      }));

      try {
        const resposta = await dispararRobo(robo, parIds);
        const recusados = resposta.ignorados.filter((i) => i.motivo !== 'ja_na_fila');
        setEnvios((atual) => ({
          ...atual,
          [robo]: {
            fase: 'aceito',
            em: Date.now(),
            parIds: ids,
            conhecidas,
            disparados: resposta.disparados,
            ignorados: resposta.ignorados,
            recusados,
            mensagem: null,
          },
        }));
        aoResponder();
        return resposta;
      } catch (error: unknown) {
        if (error instanceof ApiError && error.status === 401) {
          onUnauthorized();
          return null;
        }
        setEnvios((atual) => ({
          ...atual,
          [robo]: {
            fase: 'falhou',
            em: Date.now(),
            parIds: ids,
            conhecidas,
            disparados: 0,
            ignorados: [],
            recusados: [],
            mensagem: mensagemFalhaDisparo(error),
          },
        }));
        aoResponder();
        return null;
      } finally {
        ocupados.current.delete(robo);
      }
    },
    [onUnauthorized, aoResponder],
  );

  const limparEnvio = useCallback((robo: NomeRobo) => {
    setEnvios((atual) => {
      if (!atual[robo]) return atual;
      const copia = { ...atual };
      delete copia[robo];
      return copia;
    });
  }, []);

  return { envios, disparar, limparEnvio };
}

function falhasDaFila(robo: NomeRobo, leitura: LeituraRobo | undefined, catalogo: Catalogo): string[] {
  return (leitura?.fila ?? []).flatMap((item) => falhaPreparo(item, robo, catalogo) ?? []);
}

function rodadaNovaComProblema(robo: NomeRobo, leitura: LeituraRobo | undefined, envio: Envio): boolean {
  if (SEGURADORAS.includes(robo)) return false;
  const { conhecidas } = envio;
  if (!conhecidas) return false;
  return (leitura?.rodadas ?? []).some((r) => r.resultado !== 'ok' && !conhecidas.includes(r.id));
}

/** `recem`: terminou uma execução desde a consulta anterior (pode ter começado e acabado entre duas). */
export function situacaoDe(cartao: Cartao, leitura?: LeituraRobo, envio?: Envio, recem = false): Situacao {
  if (envio?.fase === 'enviando') return 'na_fila';
  const fila = leitura?.fila ?? [];
  if (cartao.rodando || fila.some((i) => i.situacao === 'rodando')) return 'rodando';
  if (cartao.estado === 'parado' && SEGURADORAS.includes(cartao.robo)) return 'precisa';
  if (cartao.pedido_pendente || fila.some((i) => i.situacao === 'na_fila')) return 'na_fila';
  if (envio?.fase === 'aceito' && envio.disparados > 0 && (leitura?.lidaEm ?? 0) < envio.em) {
    return 'na_fila';
  }
  if (recem) return 'rodou';
  if (cartao.estado === 'parado' || cartao.estado === 'com_erro') return 'precisa';
  if (cartao.pausado_motivo) return 'pausado';
  // Pedido ignorado ou erro de rede aparece como mensagem; o selo só muda por problema do robô.
  if (envio?.fase === 'aceito') {
    return rodadaNovaComProblema(cartao.robo, leitura, envio) ? 'precisa' : 'pronto';
  }
  return cartao.estado === 'sem_dados' ? 'sem_dados' : 'em_dia';
}

export function situacaoFonte(fonte: Fonte, recem = false): Situacao {
  if (fonte.situacao === 'rodando') return 'rodando';
  if (recem) return 'rodou';
  const mapa = {
    ok: 'em_dia',
    ressalva: 'ressalva',
    falha: 'precisa',
    sem_registro: 'sem_dados',
    restrito: 'sem_dados',
    desligado: 'desligado',
  } as const;
  return mapa[fonte.situacao];
}

export function detalheSituacao(
  situacao: Situacao,
  cartao: Cartao,
  catalogo: Catalogo,
  leitura?: LeituraRobo,
  envio?: Envio,
): string | null {
  if (envio?.mensagem) return envio.mensagem;
  const resumir = (motivos: string[], um: string, varios: string) =>
    motivos.length ? [`${contar(motivos.length, um, varios)}: ${[...new Set(motivos)].join('; ')}.`] : [];
  const problemas = [
    ...resumir(
      (envio?.recusados ?? []).map((r) => motivoRecusado(r, cartao.robo, catalogo)),
      'pedido ignorado',
      'pedidos ignorados',
    ),
    ...(envio && situacao === 'precisa' && cartao.estado !== 'parado'
      ? resumir(
          falhasDaFila(cartao.robo, leitura, catalogo),
          'pedido não foi preparado',
          'pedidos não foram preparados',
        )
      : []),
  ];
  if (problemas.length) return problemas.join(' ');
  if (situacao === 'pausado' && cartao.pausado_motivo) {
    return cartao.pausado_motivo;
  }
  if (situacao === 'precisa') {
    if (cartao.estado === 'parado') return 'Parou de dar sinal.';
    if (cartao.estado === 'com_erro') {
      return orientacaoDoCodigo(cartao.ultimo_erro?.codigo, cartao.robo, catalogo).titulo;
    }
    if (envio && rodadaNovaComProblema(cartao.robo, leitura, envio)) {
      return 'A rodada do disparo terminou com problema.';
    }
  }
  return null;
}

/** Por que o botão Disparar está desligado; null quando dá para disparar. */
export function motivoIndisponivel(
  cartao: Cartao,
  situacao: Situacao,
  gestor: boolean,
  fila: ItemFila[] | null = null,
): string | null {
  if (SEGURADORAS.includes(cartao.robo)) {
    if (cartao.pausado_motivo) return `Disparo pausado: ${cartao.pausado_motivo}`;
    if (cartao.bloqueio) return cartao.bloqueio;
    // Sem a fila, a contagem por etapa do cartão serve de segunda opção.
    const temPronto = fila
      ? fila.some((i) => i.etapa === 'pronto' && i.situacao === 'esperando')
      : ehEtapasValidas(cartao.etapas) && cartao.etapas.pronto > 0;
    if (temPronto) return null;
    return fila?.some((i) => i.etapa === 'pronto')
      ? 'Os pedidos prontos já estão na fila do robô.'
      : 'Sem pedido pronto para disparar.';
  }
  if (cartao.robo === 'backup') return 'Só roda de madrugada, fora do expediente.';
  if (!gestor) return 'Só o gestor dispara as rotinas.';
  if (cartao.bloqueio) return cartao.bloqueio;
  if (!cartao.acionavel) return 'Não pode ser disparado agora.';
  if (situacao === 'rodando') return 'Rodando agora.';
  if (situacao === 'na_fila') return 'Já está na fila.';
  return null;
}
