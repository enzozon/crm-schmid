import { useCallback, useRef, useState } from 'react';
import { ApiError } from '../../api/client';
import { dispararRobo, SEGURADORAS, type Cartao, type Catalogo, type LeituraRobo, type NomeRobo, type Recusado } from './api';
import { contar, falhaPreparo, motivoFila } from './robosUtils';

export interface Envio {
  fase: 'esperando' | 'enviando' | 'aceito' | 'falhou';
  /** Quando a API respondeu; só vale a leitura que começou depois. */
  em: number;
  /** Rodadas que já existiam antes do disparo; null se não dava para saber. */
  conhecidas: string[] | null;
  disparados: number;
  recusados: Recusado[];
  mensagem: string | null;
}

export type Envios = Partial<Record<NomeRobo, Envio>>;

export type Situacao = 'na_fila' | 'rodando' | 'pronto' | 'precisa' | 'em_dia' | 'sem_dados';

export const emAndamento = (s: Situacao) => s === 'na_fila' || s === 'rodando';

function mensagemFalha(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 403) return 'Seu perfil não pode disparar este robô.';
    if (error.status === 404) return 'Robô não encontrado.';
    if (error.status === 409) return 'Já está em andamento ou não pode rodar agora.';
    if (error.status === 423) return 'Este robô está desligado na configuração.';
  }
  return 'Não foi possível disparar. Tente de novo.';
}

/** Um POST por robô, em sequência: a falha de um fica na linha dele e não para os outros. */
export function useDisparo(onUnauthorized: () => void, aoResponder: () => void) {
  const [envios, setEnvios] = useState<Envios>({});
  const ocupados = useRef(new Set<NomeRobo>());

  const disparar = useCallback(
    async (pedidos: readonly NomeRobo[], leituras: Partial<Record<NomeRobo, LeituraRobo>>) => {
      const robos = pedidos.filter((r) => !ocupados.current.has(r));
      const anotar = (robo: NomeRobo, mudanca: Partial<Envio>) =>
        setEnvios((atual) => {
          const antes: Envio = atual[robo] ?? {
            fase: 'esperando',
            em: 0,
            conhecidas: null,
            disparados: 0,
            recusados: [],
            mensagem: null,
          };
          return { ...atual, [robo]: { ...antes, ...mudanca } };
        });
      for (const robo of robos) {
        ocupados.current.add(robo);
        anotar(robo, {
          fase: 'esperando',
          conhecidas: leituras[robo]?.rodadas?.map((r) => r.id) ?? null,
          disparados: 0,
          recusados: [],
          mensagem: null,
        });
      }
      try {
        for (const robo of robos) {
          anotar(robo, { fase: 'enviando' });
          try {
            const { disparados, ignorados } = await dispararRobo(robo);
            const recusados = ignorados.filter((i) => i.motivo !== 'ja_na_fila');
            anotar(robo, { fase: 'aceito', em: Date.now(), disparados, recusados });
          } catch (error: unknown) {
            if (error instanceof ApiError && error.status === 401) {
              onUnauthorized();
              return;
            }
            anotar(robo, { fase: 'falhou', em: Date.now(), mensagem: mensagemFalha(error) });
          }
          ocupados.current.delete(robo);
          aoResponder();
        }
      } finally {
        robos.forEach((r) => ocupados.current.delete(r));
      }
    },
    [onUnauthorized, aoResponder],
  );

  return { envios, disparar };
}

/** Motivo de cada pedido cuja última preparação falhou. */
function falhasDaFila(robo: NomeRobo, leitura: LeituraRobo | undefined, catalogo: Catalogo): string[] {
  return (leitura?.fila ?? []).flatMap((item) => falhaPreparo(item, robo, catalogo) ?? []);
}

/** Só para as rotinas, que fazem uma rodada por disparo: um lote passa das 3 rodadas guardadas. */
function rodadaNovaComProblema(robo: NomeRobo, leitura: LeituraRobo | undefined, envio: Envio): boolean {
  if (SEGURADORAS.includes(robo)) return false;
  const { conhecidas } = envio;
  if (!conhecidas) return false;
  return (leitura?.rodadas ?? []).some((r) => r.resultado !== 'ok' && !conhecidas.includes(r.id));
}

export function situacaoDe(cartao: Cartao, leitura?: LeituraRobo, envio?: Envio): Situacao {
  if (envio?.fase === 'esperando' || envio?.fase === 'enviando') return 'na_fila';
  const fila = leitura?.fila ?? [];
  if (fila.some((i) => i.situacao === 'rodando')) return 'rodando';
  // seguradora parada não anda a fila sozinha: alguém precisa olhar
  if (cartao.estado === 'parado' && SEGURADORAS.includes(cartao.robo)) return 'precisa';
  if (cartao.pedido_pendente || fila.some((i) => i.situacao === 'na_fila')) return 'na_fila';
  if (envio?.fase === 'aceito' && (leitura?.lidaEm ?? 0) < envio.em) return 'na_fila';
  if (cartao.estado === 'parado' || cartao.estado === 'com_erro') return 'precisa';
  if (envio) {
    const problema =
      envio.fase === 'falhou' ||
      envio.recusados.length > 0 ||
      falhasDaFila(cartao.robo, leitura, {}).length > 0 ||
      rodadaNovaComProblema(cartao.robo, leitura, envio);
    return problema ? 'precisa' : 'pronto';
  }
  return cartao.estado === 'sem_dados' ? 'sem_dados' : 'em_dia';
}

/** A linha de apoio do estado: o que houve com o disparo ou por que o robô precisa de alguém. */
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
      (envio?.recusados ?? []).map((r) => motivoFila(r.motivo, cartao.robo, catalogo)),
      'pedido ficou de fora',
      'pedidos ficaram de fora',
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
  if (situacao === 'precisa') {
    if (cartao.estado === 'parado') return 'Parou de dar sinal.';
    if (cartao.estado === 'com_erro') {
      const codigo = cartao.ultimo_erro?.codigo;
      const guia = codigo ? (catalogo[`${cartao.robo}.${codigo}`] ?? catalogo[codigo]) : undefined;
      return guia?.titulo ?? 'A última rodada falhou.';
    }
    if (envio && rodadaNovaComProblema(cartao.robo, leitura, envio)) return 'A rodada do disparo terminou com problema.';
  }
  if (situacao === 'pronto' && envio?.disparados === 0) return 'Nenhum pedido esperava disparo.';
  return null;
}

/** Por que o botão Disparar está desligado; null quando dá para disparar. */
export function motivoIndisponivel(cartao: Cartao, situacao: Situacao, gestor: boolean): string | null {
  if (cartao.bloqueio) return cartao.bloqueio;
  if (cartao.robo === 'backup') return 'Só roda de madrugada, fora do expediente';
  if (!cartao.acionavel) {
    return !gestor && !SEGURADORAS.includes(cartao.robo)
      ? 'Só o gestor dispara as rotinas'
      : 'Não pode ser disparado agora';
  }
  if (situacao === 'rodando') return 'Rodando agora';
  if (situacao === 'na_fila') return 'Já está na fila';
  return null;
}
