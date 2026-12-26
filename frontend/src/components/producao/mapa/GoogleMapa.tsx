import { GoogleMapsOverlay } from '@deck.gl/google-maps';
import { useEffect, useEffectEvent, useMemo, useRef, useState } from 'react';
import type { RegioesProducao } from '../../../api/producao';
import { formatarMoeda2 as moeda, formatarPctPontos as pct } from '../../../utils/producaoFormat';
import { camadasCalor, camadasPinos, type Pino } from './camadas';
import { Cartao } from './Cartao';
import { aoRecusar, descartarMapa, ESPERA, FalhaMapa, obterMapa, type Motivo } from './google';
import { agrupar, exata, separar, zoomDeRua, type Corretora } from './locais';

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

const temaEscuro = () => document.documentElement.dataset.theme === 'dark';

function Escolhida({ corretora: c }: { corretora: Corretora }) {
  return (
    <>
      <p className="google-endereco">{c.endereco ?? c.municipio}</p>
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

export default function GoogleMapa({
  dados,
  modo,
  selecionada,
  selecionar,
  falhou,
}: {
  dados: RegioesProducao;
  modo: 'calor' | 'pinos';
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
  const [predio, setPredio] = useState<string[] | null>(null);
  // A corretora escolhida aqui já está à vista: o mapa não precisa se mover.
  const doMapa = useRef<string | null>(null);
  const { responsaveis } = dados;
  const ranking: Corretora[] = dados.ranking;
  const exatas = useMemo(() => ranking.filter(exata), [ranking]);
  const pinos = useMemo(() => agrupar(exatas, zoom), [exatas, zoom]);
  const falhar = useEffectEvent(falhou);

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
          mapa.setOptions({ styles: temaEscuro() ? ESCURO : CLARO });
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

  function escolher(id: string) {
    setPredio(null);
    doMapa.current = id;
    selecionar(id);
  }

  const clicar = useEffectEvent((pino: Pino) => {
    if (pino.itens.length === 1) return escolher(pino.itens[0]!.id);
    const { mapa } = pronto!;
    const { clientWidth, clientHeight } = caixa.current!;
    const destino = separar(pino.itens, zoom, clientWidth, clientHeight);
    if (!destino) return setPredio(pino.itens.map((c) => c.id));
    mapa.setZoom(destino.zoom);
    mapa.panTo({ lat: destino.lat, lng: destino.lng });
  });

  useEffect(() => {
    if (!pronto) return;
    const cores = new Map(responsaveis.map((r) => [r.id, r.cor]));
    pronto.camada.setProps({
      layers:
        modo === 'calor'
          ? camadasCalor(exatas)
          : camadasPinos({
              pinos,
              zoom,
              cores,
              selecionada: idSelecionada,
              escuro,
              clicar: (pino) => clicar(pino),
            }),
    });
  }, [pronto, modo, exatas, pinos, zoom, escuro, responsaveis, idSelecionada]);

  const mover = useEffectEvent((mapa: google.maps.Map, id: string) => {
    const daqui = doMapa.current === id;
    doMapa.current = null;
    const c = exatas.find((item) => item.id === id);
    if (daqui || !c) return;
    setPredio(null);
    mapa.setZoom(zoomDeRua(id, exatas, zoom));
    mapa.panTo({ lat: c.lat, lng: c.lng });
    // No celular o mapa fica acima do ranking, fora da vista de quem clicou.
    caixa.current?.scrollIntoView?.({ block: 'nearest' });
  });
  // Cada clique cria outro objeto: repetir a corretora também leva o mapa até ela.
  useEffect(() => {
    if (pronto && selecionada) mover(pronto.mapa, selecionada.id);
  }, [pronto, selecionada]);

  // Trocar o filtro troca as corretoras: a lista do prédio só vale para quem continua no mapa.
  const vizinhas = modo === 'pinos' && predio ? exatas.filter((c) => predio.includes(c.id)) : [];
  const escolhida = modo === 'pinos' ? exatas.find((c) => c.id === idSelecionada) : undefined;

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
        {vizinhas.length > 0 ? (
          <Cartao
            titulo={`${vizinhas.length} ${vizinhas.length === 1 ? 'corretora' : 'corretoras'} neste endereço`}
            sub={vizinhas[0]!.endereco ?? undefined}
            focar
            fechar={() => setPredio(null)}
          >
            <ul className="google-lista">
              {vizinhas.map((c) => (
                <li key={c.id}>
                  <button type="button" onClick={() => escolher(c.id)}>
                    <span>{c.nome}</span>{' '}
                    <strong>{moeda(c.realizado)}</strong>
                  </button>
                </li>
              ))}
            </ul>
          </Cartao>
        ) : (
          escolhida && (
            <Cartao titulo={escolhida.nome} focar={false} fechar={() => selecionar(null)}>
              <Escolhida corretora={escolhida} />
            </Cartao>
          )
        )}
      </div>
      {modo === 'pinos' ? (
        <div className="mapa-legenda">
          <span>Tamanho pela produção</span>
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
        <div className="mapa-legenda">
          <span>
            Menos <i className="google-escala" /> Mais produção
          </span>
        </div>
      )}
    </>
  );
}
