import { GoogleMapsOverlay } from '@deck.gl/google-maps';
import { useEffect, useEffectEvent, useMemo, useRef, useState } from 'react';
import type { RegioesProducao } from '../../../api/producao';
import { agrupar, camadas, type Pino } from './camadas';
import { aoRecusar, descartarMapa, ESPERA, FalhaMapa, obterMapa, type Motivo } from './google';

const ESCURO: google.maps.MapTypeStyle[] = [
  { elementType: 'geometry', stylers: [{ color: '#232b36' }] },
  { elementType: 'labels.text.fill', stylers: [{ color: '#b9c3d0' }] },
  { elementType: 'labels.text.stroke', stylers: [{ color: '#1a212b' }] },
  { featureType: 'road', elementType: 'geometry', stylers: [{ color: '#3a4553' }] },
  { featureType: 'water', elementType: 'geometry', stylers: [{ color: '#131a24' }] },
  { featureType: 'poi', stylers: [{ visibility: 'off' }] },
];

function zoomPara(precisao: number | null) {
  if (precisao !== null && precisao <= 2) return 16;
  return precisao === 3 ? 15 : 12;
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
  selecionar: (id: string) => void;
  falhou: (motivo: Motivo) => void;
}) {
  const caixa = useRef<HTMLDivElement>(null);
  const [pronto, setPronto] = useState<{
    mapa: google.maps.Map;
    camada: GoogleMapsOverlay;
  } | null>(null);
  const idSelecionada = selecionada?.id ?? null;
  const [grupo, setGrupo] = useState<Pino | null>(null);
  const { ranking, responsaveis } = dados;
  const pinos = useMemo(() => agrupar(ranking), [ranking]);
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
        const pintar = () =>
          mapa.setOptions({
            styles: document.documentElement.dataset.theme === 'dark' ? ESCURO : null,
          });
        pintar();
        const tema = new MutationObserver(pintar);
        tema.observe(document.documentElement, {
          attributes: true,
          attributeFilter: ['data-theme'],
        });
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
          camada = new GoogleMapsOverlay({ interleaved: false, onError: perdeu });
          camada.setMap(mapa);
          setPronto({ mapa, camada });
        });
        desfazer = () => {
          pararRelogio();
          tema.disconnect();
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

  const clicar = useEffectEvent((pino: Pino) => {
    if (pino.itens.length > 1) setGrupo(pino);
    else {
      setGrupo(null);
      selecionar(pino.itens[0]!.id);
    }
  });

  useEffect(() => {
    if (!pronto) return;
    const cores = new Map(responsaveis.map((r) => [r.id, r.cor]));
    pronto.camada.setProps({
      layers: camadas(modo, pinos, cores, idSelecionada, (pino) => clicar(pino)),
    });
  }, [pronto, modo, pinos, responsaveis, idSelecionada]);

  const mover = useEffectEvent((mapa: google.maps.Map, id: string) => {
    const c = ranking.find((item) => item.id === id);
    if (c?.lat == null || c.lng == null) return;
    mapa.setZoom(zoomPara(c.precisao));
    mapa.panTo({ lat: c.lat, lng: c.lng });
  });
  // Cada clique cria outro objeto: repetir a corretora também leva o mapa até ela.
  useEffect(() => {
    if (pronto && selecionada) mover(pronto.mapa, selecionada.id);
  }, [pronto, selecionada]);

  // Trocar o filtro troca os pinos: o grupo aberto só vale se ainda existir.
  const aberto = grupo && modo === 'pinos' && pinos.includes(grupo) ? grupo : null;

  return (
    <>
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
      {aberto && (
        <div className="google-grupo" role="status">
          <strong>{aberto.itens.length} corretoras neste ponto</strong>
          <div>
            {aberto.itens.map((c) => (
              <button
                key={c.id}
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => selecionar(c.id)}
              >
                {c.nome}
              </button>
            ))}
          </div>
        </div>
      )}
      {modo === 'pinos' ? (
        <div className="mapa-legenda">
          <span>Tamanho pela produção</span>
          <span>
            <i className="google-exato" /> Endereço exato
          </span>
          <span>
            <i className="google-aproximado" /> Local aproximado
          </span>
          <span>Número · corretoras no mesmo ponto</span>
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
