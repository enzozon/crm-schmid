import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties } from 'react';
import { podeGerirCarteira } from '../../api/types';
import { useAuth } from '../../auth/AuthContext';
import { AppShell } from '../../components/AppShell';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';
import {
  ETAPAS_PEDIDO,
  ROBOS,
  ROTINAS,
  SEGURADORAS,
  type Cartao,
  type Catalogo,
  type LeituraRobo,
  type NomeRobo,
} from './api';
import type { CenaRobos, Pose } from './cena3d';
import { AvisoSemAtualizacao, ChipSituacao } from './Chips';
import { detalheSituacao, situacaoDe, type Envio, type Situacao } from './disparo';
import { FichaRobo } from './FichaRobo';
import { AlternadorVisao, AvisoFalhaParcial, LinkPipeline } from './NavegacaoRobos';
import { AcessoRestrito } from './RobosPage';
import { contar, disposicaoEstudio, ehEtapasValidas, NOME, proximaVez, ROTULO_CURTO, ROTULO_ETAPA, useMidia } from './robosUtils';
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
    const item = fila.find((i) => i.situacao === 'rodando')!;
    return item.etapa === 'pronto'
      ? `${cartao.robo === 'zurich' ? 'Conferindo os documentos' : 'Preenchendo a prévia'} de ${item.corretora}.`
      : `Trabalhando no pedido de ${item.corretora}.`;
  }
  if (situacao === 'na_fila') {
    const naFila = fila.filter((i) => i.situacao === 'na_fila').length;
    return naFila > 0 ? `${contar(naFila, 'pedido', 'pedidos')} na fila para começar.` : 'Esperando a vez de começar.';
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
  if (cartao.estado === 'parado') return 'parado';
  if (cartao.estado === 'com_erro' || situacao === 'precisa') return 'erro';
  if (cartao.pausado_motivo) return 'pausado';
  return cartao.estado === 'sem_dados' ? 'sem_dados' : 'ativo';
}

/** O desenho é complemento: a lista por cima dele traz a mesma informação e as mesmas ações. */
function Cena({
  poses,
  foco,
  onAbrir,
  onPosicionar,
  onFalhar,
}: {
  poses: Record<NomeRobo, Pose>;
  foco: NomeRobo | null;
  onAbrir: (robo: NomeRobo | null) => void;
  onPosicionar: (robo: NomeRobo, x: number, y: number) => void;
  onFalhar: () => void;
}) {
  const alvo = useRef<HTMLDivElement>(null);
  const [cena, setCena] = useState<CenaRobos | null>(null);
  const calmo = useMidia('(prefers-reduced-motion: reduce)');

  useEffect(() => {
    let saiu = false;
    let criada: CenaRobos | null = null;
    import('./cena3d')
      .then(({ criarCena }) => {
        if (saiu || !alvo.current) return;
        criada = criarCena(alvo.current, {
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
  }, [calmo, onAbrir, onPosicionar, onFalhar]);

  useEffect(() => cena?.atualizar(poses), [cena, poses]);
  useEffect(() => cena?.focar(foco), [cena, foco]);

  return <div ref={alvo} className={`est-cena${cena ? ' est-cena-pronta' : ''}`} aria-hidden="true" />;
}

function EstudioConteudo() {
  const {
    gestor,
    catalogo,
    visao,
    cartoes,
    semAtualizacao,
    envios,
    recarregar,
    abrirDisparo,
    janelaDisparo,
  } = useTelaRobos();
  // O three exige WebGL 2; sem ele, nem baixa o desenho.
  const [sem3d, setSem3d] = useState(() => typeof WebGL2RenderingContext === 'undefined');
  const [aberto, setAberto] = useState<NomeRobo | null>(null);
  const itens = useRef(new Map<NomeRobo, HTMLLIElement>());
  const abertoAntes = useRef<NomeRobo | null>(null);

  const posicionar = useCallback((robo: NomeRobo, x: number, y: number) => {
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
    situacaoDe(cartao, visao?.robos[cartao.robo], envios[cartao.robo]);
  // Cada consulta traz objetos novos; só uma pose diferente muda a referência e redesenha a cena.
  const chaveDasPoses = ROBOS.map((robo) => {
    const cartao = cartaoDe(robo);
    return poseDe(cartao ? situacaoDoRobo(cartao) : 'sem_dados', cartao);
  }).join(',');
  const poses = useMemo(() => {
    const valores = chaveDasPoses.split(',') as Pose[];
    return Object.fromEntries(ROBOS.map((robo, indice) => [robo, valores[indice]])) as Record<NomeRobo, Pose>;
  }, [chaveDasPoses]);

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

  function itemDoRobo(robo: NomeRobo, indice: number, todos: readonly NomeRobo[]) {
    const cartao = cartaoDe(robo);
    if (!cartao) return null;
    const nome = NOME[robo];
    const situacao = situacaoDoRobo(cartao);
    const etapas = etapasDe(robo);
    return (
      <li
        key={robo}
        ref={(li) => {
          if (li) itens.current.set(robo, li);
          else itens.current.delete(robo);
        }}
        className={`est-robo robo-cor-${robo}`}
        // Posição de reserva enquanto o desenho carrega: cada etiqueta no seu lugar, sem empilhar.
        style={{ '--est-x-inicial': `${((indice + 0.5) / todos.length) * 100}%` } as CSSProperties}
      >
        <div className="est-robo-topo">
          <button
            type="button"
            className="est-robo-nome"
            aria-label={`Abrir ficha de ${nome}`}
            onClick={() => setAberto(robo)}
          >
            {nome}
          </button>
          <ChipSituacao situacao={situacao} estado={cartao.estado} />
        </div>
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
      </li>
    );
  }

  const disposicao = disposicaoEstudio(SEGURADORAS.length);
  const cartaoAberto = aberto ? cartaoDe(aberto) : undefined;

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
              <div
                className={`est-palco${sem3d ? '' : disposicao.sobreCena ? ' est-com-3d est-com-etiquetas' : ' est-com-3d est-com-cartoes'}${cartaoAberto ? ' est-com-ficha' : ''}`}
                data-seguradoras={SEGURADORAS.length}
                style={{ '--est-etiqueta': `${disposicao.largura * 100}%` } as CSSProperties}
              >
                {sem3d ? null : (
                  <Cena
                    poses={poses}
                    foco={cartaoAberto ? aberto : null}
                    onAbrir={setAberto}
                    onPosicionar={posicionar}
                    onFalhar={falhar}
                  />
                )}
                <h2 className="est-grupo">Robôs por seguradora</h2>
                <ul className="est-lista">{SEGURADORAS.map((r, i) => itemDoRobo(r, i, SEGURADORAS))}</ul>
                <h2 className="est-grupo">Rotinas</h2>
                <ul className="est-lista est-rotinas">{ROTINAS.map((r, i) => itemDoRobo(r, i, ROTINAS))}</ul>
              </div>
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
            onDisparar={abrirDisparo}
            onRecarregar={recarregar}
            onFechar={fechar}
          />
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
