import { GoogleMapsOverlay } from '@deck.gl/google-maps';
import { useEffect, useEffectEvent, useMemo, useRef, useState } from 'react';
import { flushSync } from 'react-dom';
import type { RegioesProducao } from '../../../api/producao';
import { formatarMoeda2 as moeda, formatarPctPontos as pct } from '../../../utils/producaoFormat';
import { Bairros, LegendaCalor, ListaArea } from './Bairros';
import { camadasCalor, camadasPinos, ENCOSTA_AREA, raioArea, type Pino } from './camadas';
import { Cartao } from './Cartao';
import { aoRecusar, descartarMapa, ESPERA, FalhaMapa, obterMapa, type Motivo } from './google';
import {
  agrupar,
  APROXIMADO,
  doTrecho,
  pico,
  porBairro,
  separar,
  temPino,
  tocado,
  zoomDeRua,
  type Area,
  type Corretora,
  type Grupo,
} from './locais';

const ESCURO: google.maps.MapTypeStyle[] = [
  { elementType: 'geometry', stylers: [{ color: '#232b36' }] },
  { elementType: 'labels.text.fill', stylers: [{ color: '#b9c3d0' }] },
  { elementType: 'labels.text.stroke', stylers: [{ color: '#1a212b' }] },
  { featureType: 'road', elementType: 'geometry', stylers: [{ color: '#3a4553' }] },
  { featureType: 'water', elementType: 'geometry', stylers: [{ color: '#131a24' }] },
  { featureType: 'poi', stylers: [{ visibility: 'off' }] },
];

// Sem lojas e pontos turísticos: os nomes que ficam são os de ruas, bairros e cidades.
const CLARO: google.maps.MapTypeStyle[] = [
  { featureType: 'poi', stylers: [{ visibility: 'off' }] },
];

// No calor, o nome de bairro do Google ficaria atrás do nosso rótulo. No Brasil o Google põe os bairros
// em `locality`, junto com as cidades: só de perto, para a visão do estado manter o nome das cidades.
const ZOOM_NOME_BAIRRO = 12;
const SEM_BAIRRO: google.maps.MapTypeStyle = {
  featureType: 'administrative.locality',
  elementType: 'labels',
  stylers: [{ visibility: 'off' }],
};

const ZOOM_BAIRRO = 15;

const temaEscuro = () => document.documentElement.dataset.theme === 'dark';

function Escolhida({ corretora: c }: { corretora: Corretora }) {
  return (
    <>
      <p className="google-endereco">{c.endereco ?? c.municipio}</p>
      {doTrecho(c) && <p className="google-aproximado">Pino vazado: {APROXIMADO}</p>}
      <dl>
        {[
          ['Produção', moeda(c.realizado)],
          ['Meta', `${moeda(c.objetivo)} · ${pct(c.pct_real_obj)}`],
          ['Crescimento', pct(c.cresc, 1, true)],
          ['Responsável', c.responsavel_nome],
        ].map(([rotulo, valor]) => (
          <div key={rotulo}>
            <dt>{rotulo}</dt>
            <dd>{valor}</dd>
          </div>
        ))}
      </dl>
    </>
  );
}

export type ModoGoogle = 'pinos' | 'mancha' | 'bairros';

export default function GoogleMapa({
  dados,
  modo,
  selecionada,
  selecionar,
  falhou,
}: {
  dados: RegioesProducao;
  modo: ModoGoogle;
  selecionada: { id: string } | null;
  selecionar: (id: string | null) => void;
  falhou: (motivo: Motivo) => void;
}) {
  const caixa = useRef<HTMLDivElement>(null);
  const [pronto, setPronto] = useState<{
    mapa: google.maps.Map;
    camada: GoogleMapsOverlay;
  } | null>(null);
  const idSelecionada = selecionada?.id ?? null;
  const [zoom, setZoom] = useState(7);
  const [escuro, setEscuro] = useState(temaEscuro);
  const [centro, setCentro] = useState<[number, number]>([-40.6, -19.6]);
  const [predio, setPredio] = useState<string[] | null>(null);
  const [chaveArea, setChaveArea] = useState<string | null>(null);
  // Escolhida numa lista do mapa: o botão focado some, e o foco passa ao cartão dela.
  const daLista = useRef(false);
  const painel = useRef<HTMLElement>(null);
  // A corretora escolhida aqui já está à vista: o mapa não precisa se mover.
  const doMapa = useRef<string | null>(null);
  const { responsaveis } = dados;
  const ranking: Corretora[] = dados.ranking;
  const comPino = useMemo(() => ranking.filter(temPino), [ranking]);
  const pinos = useMemo(() => agrupar(comPino, zoom), [comPino, zoom]);
  const calor = useMemo(() => porBairro(ranking), [ranking]);
  const limite = ENCOSTA_AREA[modo === 'bairros' ? 'bairros' : 'mancha'];
  const areas = useMemo(() => agrupar(calor.areas, zoom, limite), [calor, zoom, limite]);
  const semBairro = modo !== 'pinos' && zoom >= ZOOM_NOME_BAIRRO;
  const falhar = useEffectEvent(falhou);
  const estilizar = useEffectEvent((mapa: google.maps.Map) => {
    const base = temaEscuro() ? ESCURO : CLARO;
    mapa.setOptions({ styles: semBairro ? [...base, SEM_BAIRRO] : base });
  });

  useEffect(() => {
    let ativo = true;
    let desfazer: (() => void) | undefined;
    const avisar = (motivo: Motivo) => {
      if (ativo) falhar(motivo);
    };
    const parar = aoRecusar(() => avisar('chave_recusada'));
    obterMapa().then(
      ({ elemento, mapa, desenhado }) => {
        if (!ativo) return;
        const perdeu = () => avisar('contexto');
        // O evento não sobe pela árvore: só a fase de captura alcança o canvas da deck.gl.
        elemento.addEventListener('webglcontextlost', perdeu, true);
        caixa.current!.append(elemento);
        const pintar = () => {
          estilizar(mapa);
          setEscuro(temaEscuro());
        };
        pintar();
        const tema = new MutationObserver(pintar);
        tema.observe(document.documentElement, {
          attributes: true,
          attributeFilter: ['data-theme'],
        });
        const ampliou = mapa.addListener('zoom_changed', () => setZoom(mapa.getZoom()!));
        setZoom(mapa.getZoom()!);
        const centrar = () => {
          const c = mapa.getCenter();
          if (c) setCentro([c.lng(), c.lat()]);
        };
        // O mapa é reaproveitado: ao voltar, ele pode não avisar que parou.
        centrar();
        const parou = mapa.addListener('idle', centrar);
        // Só conta o tempo com o mapa à vista: fora dela o Google não desenha.
        let visivel = false;
        const vista = new IntersectionObserver((entradas) => {
          visivel = entradas.at(-1)!.isIntersecting;
        });
        vista.observe(caixa.current!);
        let camada: GoogleMapsOverlay | undefined;
        let esperado = 0;
        const relogio = setInterval(() => {
          if (!visivel || document.hidden) return;
          esperado += 1000;
          if (esperado < ESPERA) return;
          descartarMapa();
          avisar('sem_rede');
        }, 1000);
        const pararRelogio = () => {
          clearInterval(relogio);
          vista.disconnect();
        };
        void desenhado.then(() => {
          pararRelogio();
          if (!ativo) return;
          // Só agora: sem os módulos do Google, desfazer a camada lança erro e derruba a página.
          camada = new GoogleMapsOverlay({ interleaved: false, pickingRadius: 8, onError: perdeu });
          camada.setMap(mapa);
          setPronto({ mapa, camada });
        });
        desfazer = () => {
          pararRelogio();
          tema.disconnect();
          ampliou.remove();
          parou.remove();
          elemento.removeEventListener('webglcontextlost', perdeu, true);
          camada?.finalize();
          elemento.remove();
        };
      },
      (e: unknown) => avisar(e instanceof FalhaMapa ? e.motivo : 'sem_rede'),
    );
    return () => {
      ativo = false;
      parar();
      desfazer?.();
    };
  }, []);

  useEffect(() => {
    if (pronto) estilizar(pronto.mapa);
  }, [pronto, semBairro]);

  /** Leva o ponto ao meio da área que o cartão deixa livre; no CSS estreito ele não cobre nada. */
  function centrarNoLivre(mapa: google.maps.Map, lat: number, lng: number) {
    const cartao = caixa.current?.parentElement?.querySelector('.google-cartao');
    const coberto =
      cartao && getComputedStyle(cartao).position !== 'static'
        ? cartao.getBoundingClientRect().right - caixa.current!.getBoundingClientRect().left
        : 0;
    // Em Mercator a longitude é linear: 256 · 2^zoom pixels dão a volta de 360°.
    mapa.panTo({ lat, lng: lng - ((coberto / 2) * 360) / (256 * 2 ** mapa.getZoom()!) });
  }

  function escolher(id: string) {
    setPredio(null);
    doMapa.current = id;
    selecionar(id);
  }

  /** Aproxima até o grupo se separar; falso quando nem o maior zoom separa. */
  function abrirGrupo(itens: Parameters<typeof separar>[0]) {
    const { clientWidth, clientHeight } = caixa.current!;
    const destino = separar(itens, zoom, clientWidth, clientHeight);
    if (!destino) return false;
    pronto!.mapa.setZoom(destino.zoom);
    pronto!.mapa.panTo({ lat: destino.lat, lng: destino.lng });
    return true;
  }

  const clicar = useEffectEvent((pino: Pino) => {
    if (pino.itens.length === 1) return escolher(pino.itens[0]!.id);
    if (!abrirGrupo(pino.itens)) setPredio(pino.itens.map((c) => c.id));
  });

  const tocar = useEffectEvent((lat: number, lng: number) => {
    if (modo === 'pinos') return;
    const maximo = Math.max(0, ...areas.map((g) => g.realizado));
    const raioDe = (g: Grupo<Area>) => (modo === 'bairros' ? raioArea(g.realizado, maximo) : 0);
    const area = tocado(areas, lng, lat, zoom, raioDe);
    if (!area) return setChaveArea(null);
    if (area.itens.length === 1 || !abrirGrupo(area.itens)) setChaveArea(area.itens[0]!.chave);
  });
  useEffect(() => {
    if (!pronto) return;
    const ouvinte = pronto.mapa.addListener('click', (e: google.maps.MapMouseEvent) => {
      if (e.latLng) tocar(e.latLng.lat(), e.latLng.lng());
    });
    return () => ouvinte.remove();
  }, [pronto]);

  function irAoBairro(area: Area) {
    // O cartão precisa estar na tela para ser medido.
    flushSync(() => setChaveArea(area.chave));
    if (!pronto) return;
    pronto.mapa.setZoom(Math.max(ZOOM_BAIRRO, zoom));
    centrarNoLivre(pronto.mapa, area.lat, area.lng);
  }

  function fecharArea() {
    [...(painel.current?.querySelectorAll('button') ?? [])]
      .find((b) => b.dataset.chave === chaveArea)
      ?.focus();
    setChaveArea(null);
  }

  useEffect(() => {
    if (!pronto) return;
    const cores = new Map(responsaveis.map((r) => [r.id, r.cor]));
    const { clientWidth: largura, clientHeight: altura } = caixa.current!;
    const tela = { centro, largura, altura };
    pronto.camada.setProps({
      layers:
        modo !== 'pinos'
          ? camadasCalor({
              versao: modo,
              pontos: calor.pontos,
              areas,
              zoom,
              tela,
              aberta: chaveArea,
              escuro,
            })
          : camadasPinos({
              pinos,
              zoom,
              tela,
              cores,
              selecionada: idSelecionada,
              escuro,
              clicar: (pino) => clicar(pino),
            }),
    });
  }, [
    pronto,
    modo,
    calor,
    areas,
    chaveArea,
    pinos,
    zoom,
    centro,
    escuro,
    responsaveis,
    idSelecionada,
  ]);

  const mover = useEffectEvent((mapa: google.maps.Map | undefined, id: string) => {
    const daqui = doMapa.current === id;
    doMapa.current = null;
    if (daLista.current)
      caixa.current?.parentElement?.querySelector<HTMLElement>('.google-cartao h3')?.focus();
    daLista.current = false;
    const c = comPino.find((item) => item.id === id);
    if (daqui) return;
    setPredio(null);
    if (!c) return;
    if (mapa) {
      mapa.setZoom(zoomDeRua(id, comPino, zoom));
      centrarNoLivre(mapa, c.lat, c.lng);
    }
    // No celular o mapa fica acima do ranking. Rola mesmo antes de pronto: fora da tela o Google não desenha.
    caixa.current?.scrollIntoView?.({ block: 'nearest' });
  });
  // Cada clique cria outro objeto: repetir a corretora também leva o mapa até ela.
  useEffect(() => {
    if (selecionada) mover(pronto?.mapa, selecionada.id);
  }, [pronto, selecionada]);

  // Trocar o filtro troca as corretoras: a lista do prédio só vale para quem continua no mapa.
  const vizinhas = modo === 'pinos' && predio ? comPino.filter((c) => predio.includes(c.id)) : [];
  const area = modo !== 'pinos' ? calor.areas.find((a) => a.chave === chaveArea) : undefined;
  const vazio = modo === 'pinos' ? !comPino.length : !calor.pontos.length;
  const escolhida = modo === 'pinos' ? comPino.find((c) => c.id === idSelecionada) : undefined;

  return (
    <>
      <div className="google-palco">
        <div
          className="google-vista"
          ref={caixa}
          role="group"
          aria-label="Google Maps com a produção por corretora. Os mesmos dados estão no ranking."
        >
          {!pronto && (
            <p className="google-espera" role="status">
              Abrindo o Google Maps…
            </p>
          )}
        </div>
        {area && (
          <Cartao titulo={area.bairro} sub={area.municipio} focar fechar={fecharArea}>
            <ListaArea
              area={area}
              selecionar={(id) => {
                daLista.current = true;
                selecionar(id);
              }}
            />
          </Cartao>
        )}
        {vizinhas.length > 0 ? (
          <Cartao
            titulo={`${vizinhas.length} ${vizinhas.length === 1 ? 'corretora' : 'corretoras'} neste ${vizinhas.some(doTrecho) ? 'ponto' : 'endereço'}`}
            sub={vizinhas[0]!.endereco ?? undefined}
            focar
            fechar={() => setPredio(null)}
          >
            <ul className="google-lista">
              {vizinhas.map((c) => (
                <li key={c.id}>
                  <button
                    type="button"
                    onClick={() => {
                      daLista.current = true;
                      escolher(c.id);
                    }}
                  >
                    <span>
                      {c.nome}
                      {doTrecho(c) && <small>{APROXIMADO}</small>}
                    </span>{' '}
                    <strong>{moeda(c.realizado)}</strong>
                  </button>
                </li>
              ))}
            </ul>
          </Cartao>
        ) : (
          escolhida && (
            <Cartao
              titulo={escolhida.nome}
              nome={doTrecho(escolhida) ? `${escolhida.nome}, ${APROXIMADO}` : undefined}
              focar={false}
              fechar={() => selecionar(null)}
            >
              <Escolhida corretora={escolhida} />
            </Cartao>
          )
        )}
      </div>
      {vazio && (
        <p className="google-vazio" role="status">
          {modo === 'pinos'
            ? 'Nenhuma corretora com endereço exato. Veja o que falta na lista abaixo.'
            : 'Nenhuma corretora com rua ou bairro localizado. Veja o que falta na lista abaixo.'}
        </p>
      )}
      {modo === 'pinos' ? (
        <div className="mapa-legenda">
          <span>Tamanho pela produção</span>
          {comPino.some(doTrecho) && (
            <span>
              <i className="google-vazado" /> Pino vazado: {APROXIMADO} (trecho da rua)
            </span>
          )}
          <span>
            <i className="google-numero">3</i> Corretoras próximas: clique para abrir
          </span>
          {responsaveis.map((r) => (
            <span key={r.id}>
              <i className="mapa-amostra" style={{ backgroundColor: r.cor }} />
              {r.nome}
            </span>
          ))}
        </div>
      ) : (
        <>
          <LegendaCalor
            versao={modo}
            pico={modo === 'mancha' ? pico(calor.pontos, centro, zoom) : 0}
            maximo={Math.max(0, ...areas.map((g) => g.realizado))}
          />
          <Bairros calor={calor} aberta={chaveArea} ir={irAoBairro} ref={painel} />
        </>
      )}
    </>
  );
}
