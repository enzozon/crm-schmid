import { useCallback, useEffect, useRef, useState, type CSSProperties, type ReactNode } from 'react';
import { podeGerirCarteira } from '../../api/types';
import { useAuth } from '../../auth/AuthContext';
import { AppShell } from '../../components/AppShell';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';
import {
  ETAPAS_PEDIDO,
  ROBOS,
  SEGURADORAS,
  type Cartao,
  type Catalogo,
  type Fonte,
  type LeituraRobo,
  type NomeRobo,
} from './api';
import type { CenaRobos, Pose } from './cena3d';
import { AvisoSemAtualizacao, ChipSituacao } from './Chips';
import { frasefonte } from './CartaoFonte';
import { detalheSituacao, situacaoDe, situacaoFonte, type Envio, type Situacao } from './disparo';
import { FichaFonte, FichaRobo } from './FichaRobo';
import { AlternadorVisao, AvisoFalhaParcial, LinkPipeline } from './NavegacaoRobos';
import { AcessoRestrito } from './RobosPage';
import { contar, disposicaoEstudio, ehEtapasValidas, fraseRodada, NOME, NOME_FONTE, proximaVez, RESULTADO_RODADA, ROTULO_CURTO, ROTULO_ETAPA, useMidia } from './robosUtils';
import { useTelaRobos } from './useTelaRobos';
import './robos.css';

/** O que o robô está fazendo agora, em uma frase. */
function agoraDe(
  situacao: Situacao,
  cartao: Cartao,
  catalogo: Catalogo,
  leitura?: LeituraRobo,
  envio?: Envio,
): string {
  const fila = leitura?.fila ?? [];
  if (situacao === 'rodando') {
    const item = fila.find((i) => i.situacao === 'rodando');
    if (!item) return 'Rodando agora.';
    return item.etapa === 'pronto'
      ? `${cartao.robo === 'zurich' ? 'Conferindo os documentos' : 'Preenchendo a prévia'} de ${item.corretora}.`
      : `Trabalhando no pedido de ${item.corretora}.`;
  }
  if (situacao === 'na_fila') {
    const naFila = fila.filter((i) => i.situacao === 'na_fila').length;
    return naFila > 0 ? `${contar(naFila, 'pedido', 'pedidos')} na fila para começar.` : 'Esperando a vez de começar.';
  }
  if (situacao === 'rodou') {
    const rodada = leitura?.rodadas?.[0];
    return rodada
      ? `Acabou de rodar: ${RESULTADO_RODADA[rodada.resultado]}. ${fraseRodada(rodada)}`
      : 'Acabou de rodar.';
  }
  const detalhe = detalheSituacao(situacao, cartao, catalogo, leitura, envio);
  if (detalhe) return /[.!?]$/.test(detalhe) ? detalhe : `${detalhe}.`;
  if (situacao === 'sem_dados') return 'Ainda não deu sinal.';
  if (!SEGURADORAS.includes(cartao.robo)) return `Próxima vez: ${proximaVez(cartao)}.`;
  const prontos = ehEtapasValidas(cartao.etapas) ? cartao.etapas.pronto : 0;
  return prontos > 0
    ? `Livre, com ${contar(prontos, 'pedido pronto', 'pedidos prontos')} para disparar.`
    : 'Livre, sem pedido pronto.';
}

/** Só a execução `rodando` trabalha; parado e pausado ficam imóveis mesmo com pedido na fila. */
function poseDe(situacao: Situacao, cartao: Cartao | undefined): Pose {
  if (!cartao) return 'sem_dados';
  if (situacao === 'rodando') return 'trabalhando';
  if (situacao === 'na_fila') return 'na_fila';
  if (cartao.estado === 'parado') return 'parado';
  if (cartao.estado === 'com_erro' || situacao === 'precisa') return 'erro';
  if (cartao.pausado_motivo) return 'pausado';
  if (situacao === 'rodou') return 'concluiu';
  return cartao.estado === 'sem_dados' ? 'sem_dados' : 'ativo';
}

const POSE_FONTE: Record<Situacao, Pose> = {
  rodando: 'trabalhando',
  rodou: 'concluiu',
  na_fila: 'na_fila',
  precisa: 'erro',
  ressalva: 'ativo',
  em_dia: 'ativo',
  pronto: 'ativo',
  desligado: 'pausado',
  pausado: 'pausado',
  sem_dados: 'sem_dados',
};

/** O desenho é complemento: a lista por cima dele traz a mesma informação e as mesmas ações. */
function Cena({
  frente,
  fundo,
  poses,
  foco,
  onAbrir,
  onPosicionar,
  onFalhar,
}: {
  frente: readonly string[];
  fundo: readonly string[];
  poses: Record<string, Pose>;
  foco: string | null;
  onAbrir: (robo: string | null) => void;
  onPosicionar: (robo: string, x: number, y: number) => void;
  onFalhar: () => void;
}) {
  const alvo = useRef<HTMLDivElement>(null);
  const [cena, setCena] = useState<CenaRobos | null>(null);
  const calmo = useMidia('(prefers-reduced-motion: reduce)');
  // Em texto para a cena só ser refeita quando a lista de robôs muda.
  const chaveFrente = frente.join(',');
  const chaveFundo = fundo.join(',');

  useEffect(() => {
    let saiu = false;
    let criada: CenaRobos | null = null;
    import('./cena3d')
      .then(({ criarCena }) => {
        if (saiu || !alvo.current) return;
        criada = criarCena(alvo.current, {
          seguradoras: chaveFrente.split(',').filter(Boolean),
          rotinas: chaveFundo.split(',').filter(Boolean),
          calmo,
          aoClicar: onAbrir,
          aoPosicionar: onPosicionar,
          aoFalhar: onFalhar,
        });
        setCena(criada);
      })
      .catch(() => {
        if (!saiu) onFalhar();
      });
    return () => {
      saiu = true;
      criada?.descartar();
      setCena(null);
    };
  }, [chaveFrente, chaveFundo, calmo, onAbrir, onPosicionar, onFalhar]);

  const chaveDasPoses = [...frente, ...fundo].map((id) => `${id}:${poses[id] ?? 'sem_dados'}`).join(',');
  // Cada consulta traz objetos novos; só uma pose diferente redesenha a cena.
  useEffect(() => {
    cena?.atualizar(
      Object.fromEntries(chaveDasPoses.split(',').map((par) => par.split(':'))) as Record<string, Pose>,
    );
  }, [cena, chaveDasPoses]);
  useEffect(() => cena?.focar(foco), [cena, foco]);

  return <div ref={alvo} className={`est-cena${cena ? ' est-cena-pronta' : ''}`} aria-hidden="true" />;
}

function EstudioConteudo() {
  const {
    gestor,
    catalogo,
    visao,
    cartoes,
    recentes,
    semAtualizacao,
    envios,
    recarregar,
    abrirDisparo,
    janelaDisparo,
  } = useTelaRobos();
  // O three exige WebGL 2; sem ele, nem baixa o desenho.
  const [sem3d, setSem3d] = useState(() => typeof WebGL2RenderingContext === 'undefined');
  const [aberto, setAberto] = useState<string | null>(null);
  const itens = useRef(new Map<string, HTMLLIElement>());
  const abertoAntes = useRef<string | null>(null);

  const posicionar = useCallback((robo: string, x: number, y: number) => {
    const estilo = itens.current.get(robo)?.style;
    estilo?.setProperty('--x', `${x}px`);
    estilo?.setProperty('--y', `${y}px`);
  }, []);
  const falhar = useCallback(() => setSem3d(true), []);
  // Só Esc e o botão Fechar devolvem o foco ao robô; o clique no vazio com o mouse, não.
  const devolverFoco = useRef(false);
  const fechar = useCallback(() => {
    devolverFoco.current = true;
    setAberto(null);
  }, []);

  useEffect(() => {
    if (aberto === null && abertoAntes.current && devolverFoco.current) {
      itens.current.get(abertoAntes.current)?.querySelector('button')?.focus({ preventScroll: true });
    }
    if (aberto === null) devolverFoco.current = false;
    abertoAntes.current = aberto;
  }, [aberto]);

  const cartaoDe = (robo: NomeRobo) => cartoes?.find((c) => c.robo === robo);
  const situacaoDoRobo = (cartao: Cartao) =>
    situacaoDe(cartao, visao?.robos[cartao.robo], envios[cartao.robo], recentes.has(cartao.robo));
  const fontes: Fonte[] = visao?.fontes ?? [];
  const fonteDe = (id: string) => fontes.find((f) => f.id === id);
  const poses: Record<string, Pose> = {};
  for (const robo of ROBOS) {
    const cartao = cartaoDe(robo);
    poses[robo] = poseDe(cartao ? situacaoDoRobo(cartao) : 'sem_dados', cartao);
  }
  for (const f of fontes) poses[f.id] = POSE_FONTE[situacaoFonte(f, recentes.has(f.id))];

  const etapasDe = (robo: NomeRobo) => {
    const etapas = cartaoDe(robo)?.etapas;
    return ehEtapasValidas(etapas) ? etapas : null;
  };
  const comFalha = ROBOS.filter((robo) => {
    const leitura = visao?.robos[robo];
    const ehSeguradora = SEGURADORAS.includes(robo);
    return (
      leitura?.rodadas === null ||
      (ehSeguradora && (leitura?.fila === null || (cartaoDe(robo) && !etapasDe(robo))))
    );
  });

  function etiqueta(id: string, indice: number, total: number, nome: string, chip: ReactNode, resto: ReactNode) {
    return (
      <li
        key={id}
        ref={(li) => {
          if (li) itens.current.set(id, li);
          else itens.current.delete(id);
        }}
        className={`est-robo robo-cor-${id}`}
        // Posição de reserva enquanto o desenho carrega: cada etiqueta no seu lugar, sem empilhar.
        style={{ '--est-x-inicial': `${((indice + 0.5) / total) * 100}%` } as CSSProperties}
      >
        <div className="est-robo-topo">
          <button
            type="button"
            className="est-robo-nome"
            aria-label={`Abrir ficha de ${nome}`}
            onClick={() => setAberto(id)}
          >
            {nome}
          </button>
          {chip}
        </div>
        {resto}
      </li>
    );
  }

  function itemDaFonte(id: string, indice: number, total: number) {
    const f = fonteDe(id);
    if (!f) return null;
    const recem = recentes.has(id);
    return etiqueta(
      id,
      indice,
      total,
      NOME_FONTE[id] ?? id,
      <ChipSituacao situacao={situacaoFonte(f, recem)} />,
      <p className="est-agora">{frasefonte(f, recem)}</p>,
    );
  }

  function itemDoRobo(robo: NomeRobo, indice: number, total: number) {
    const cartao = cartaoDe(robo);
    if (!cartao) return null;
    const nome = NOME[robo];
    const situacao = situacaoDoRobo(cartao);
    const etapas = etapasDe(robo);
    return etiqueta(
      robo,
      indice,
      total,
      nome,
      <ChipSituacao situacao={situacao} estado={cartao.estado} />,
      <>
        <p className="est-agora">{agoraDe(situacao, cartao, catalogo, visao?.robos[robo], envios[robo])}</p>
        {!SEGURADORAS.includes(robo) ? null : etapas ? (
          <div className="est-etapas" role="group" aria-label={`Pedidos por etapa em ${nome}`}>
            {ETAPAS_PEDIDO.map((etapa) => (
              <LinkPipeline key={etapa} robo={robo} etapa={etapa} className={`pipe-${etapa}`}>
                <strong>{etapas[etapa]}</strong> <span>{ROTULO_CURTO[etapa]}</span>
              </LinkPipeline>
            ))}
          </div>
        ) : (
          <p className="est-agora">Etapas indisponíveis agora.</p>
        )}
      </>,
    );
  }

  function palco(frente: readonly string[], fundo: readonly string[], conteudo: ReactNode) {
    const disposicao = disposicaoEstudio(frente.length);
    const daqui = aberto !== null && (frente.includes(aberto) || fundo.includes(aberto));
    return (
      <div
        className={`est-palco${sem3d ? '' : disposicao.sobreCena ? ' est-com-3d est-com-etiquetas' : ' est-com-3d est-com-cartoes'}${daqui ? ' est-com-ficha' : ''}`}
        data-seguradoras={frente.length}
        style={{ '--est-etiqueta': `${disposicao.largura * 100}%` } as CSSProperties}
      >
        {sem3d ? null : (
          <Cena
            frente={frente}
            fundo={fundo}
            poses={poses}
            foco={daqui ? aberto : null}
            onAbrir={setAberto}
            onPosicionar={posicionar}
            onFalhar={falhar}
          />
        )}
        {conteudo}
      </div>
    );
  }

  const apoio = ['canario', 'backup'] as const;
  const coleta = ['bradesco', ...fontes.filter((f) => f.grupo === 'coleta').map((f) => f.id)];
  const leitura = fontes.filter((f) => f.grupo === 'leitura').map((f) => f.id);
  const cartaoAberto = aberto ? cartoes?.find((c) => c.robo === aberto) : undefined;
  const fonteAberta = aberto ? fonteDe(aberto) : undefined;

  return (
    <AppShell sectionTitle="Robôs" wide>
      <div className="robos-tela">
        <div className="robos-conteudo est">
          <div className="robo-cabecalho">
            <div>
              <h1 className="page-title">Estúdio dos robôs</h1>
              <p className="robo-sub">Clique em um robô para ver o que ele fez e dar trabalho a ele.</p>
            </div>
            <AlternadorVisao />
          </div>

          {visao && semAtualizacao ? <AvisoSemAtualizacao boaEm={visao.boaEm} /> : null}

          {!visao ? (
            <div className="skeleton-stack" role="status" aria-label="Carregando robôs">
              <div className="skeleton-block est-esqueleto" />
            </div>
          ) : !cartoes ? (
            <div className="alert alert-error" role="alert">
              <span>Não foi possível carregar os robôs.</span>
              <button type="button" className="btn btn-secondary" onClick={recarregar}>
                Tentar de novo
              </button>
            </div>
          ) : (
            <>
              <AvisoFalhaParcial
                oQue="tudo"
                nomes={comFalha.map((robo) => NOME[robo])}
                onRecarregar={recarregar}
              />
              {sem3d ? (
                <p className="robo-sub" role="status">
                  Este navegador não abriu o 3D. A lista abaixo tem as mesmas informações e ações.
                </p>
              ) : null}
              <h2 className="est-secao">Cadastro</h2>
              {palco(
                SEGURADORAS,
                apoio,
                <>
                  <h3 className="est-grupo">Robôs por seguradora</h3>
                  <ul className="est-lista">
                    {SEGURADORAS.map((r, i) => itemDoRobo(r, i, SEGURADORAS.length))}
                  </ul>
                  <h3 className="est-grupo">Rotinas</h3>
                  <ul className="est-lista est-rotinas">{apoio.map((r, i) => itemDoRobo(r, i, apoio.length))}</ul>
                </>,
              )}
              <h2 className="est-secao">Coleta de produção</h2>
              {palco(
                coleta,
                [],
                <ul className="est-lista">
                  {coleta.map((id, i) =>
                    id === 'bradesco' ? itemDoRobo('bradesco', i, coleta.length) : itemDaFonte(id, i, coleta.length),
                  )}
                </ul>,
              )}
              <h2 className="est-secao">Leitura das corretoras</h2>
              {visao.fontes ? (
                palco(
                  leitura,
                  [],
                  <ul className="est-lista">{leitura.map((id, i) => itemDaFonte(id, i, leitura.length))}</ul>,
                )
              ) : (
                <p className="alert alert-error" role="alert">
                  Não foi possível carregar estas leituras.
                </p>
              )}
              <nav className="est-totais" aria-label="Total de pedidos por etapa">
                {ETAPAS_PEDIDO.map((etapa) => (
                  <LinkPipeline key={etapa} robo="todos" etapa={etapa} className={`pipe-${etapa}`}>
                    <strong>{SEGURADORAS.reduce((soma, r) => soma + (etapasDe(r)?.[etapa] ?? 0), 0)}</strong>{' '}
                    <span>{ROTULO_ETAPA[etapa]}</span>
                  </LinkPipeline>
                ))}
              </nav>
            </>
          )}
        </div>

        {cartaoAberto ? (
          <FichaRobo
            cartao={cartaoAberto}
            leitura={visao?.robos[cartaoAberto.robo]}
            envio={envios[cartaoAberto.robo]}
            catalogo={catalogo}
            gestor={gestor}
            recem={recentes.has(cartaoAberto.robo)}
            onDisparar={abrirDisparo}
            onRecarregar={recarregar}
            onFechar={fechar}
          />
        ) : null}
        {fonteAberta ? (
          <FichaFonte fonte={fonteAberta} recem={recentes.has(fonteAberta.id)} onFechar={fechar} />
        ) : null}
        {janelaDisparo}
      </div>
    </AppShell>
  );
}

export function EstudioPage() {
  useDocumentTitle('Estúdio dos robôs');
  const { user } = useAuth();
  if (!podeGerirCarteira(user?.papel)) return <AcessoRestrito />;
  return <EstudioConteudo />;
}
