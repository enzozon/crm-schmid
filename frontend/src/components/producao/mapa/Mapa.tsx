import { Apresentacao } from './Apresentacao';
import { ExportarPng } from './ExportarPng';
import { useEffect, useEffectEvent, useRef, useState, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { Map as MapaGL, Marker, setWorkerUrl } from 'maplibre-gl';
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url';
import type { RegioesProducao } from '../../../api/producao';
import {
  formatarCurto,
  formatarMoeda2,
  formatarPctPontos as pct,
} from '../../../utils/producaoFormat';
import { aplicarTema, atualizarAlturas, centros, estilo, reduzirMovimento } from './cartografia';
import { divisaoPorZoom, pontos, raio, type Divisao, type Interacao, type Regiao } from './modelo';

setWorkerUrl(workerUrl);

interface Props {
  dados: RegioesProducao;
  interacao: Interacao;
  busca: string;
  fixa: boolean;
  fixar: (fixa: boolean) => void;
  dividir: (divisao: Divisao) => void;
}

type Coordenadas = [number, number];
const detalhe = 11;

function estado(elemento: HTMLElement) {
  const escala = Math.min(elemento.clientWidth / 650, elemento.clientHeight / 555);
  return {
    center: [-40.78, -19.88] as Coordenadas,
    zoom: 7 + Math.log2(escala),
    pitch: 42,
    bearing: -9,
  };
}

function ir(map: MapaGL, zoom: number, center?: Coordenadas) {
  const camera = { zoom, center: center ?? map.getCenter() };
  if (reduzirMovimento()) map.jumpTo(camera);
  else map.flyTo({ ...camera, duration: 680 });
}

function Marcador({
  map,
  centro: [lng, lat],
  children,
}: {
  map: MapaGL;
  centro: Coordenadas;
  children: ReactNode;
}) {
  const [elemento] = useState(() => document.createElement('div'));
  useEffect(() => {
    const marker = new Marker({ element: elemento }).setLngLat([lng, lat]).addTo(map);
    return () => {
      marker.remove();
    };
  }, [elemento, map, lng, lat]);
  return createPortal(children, elemento);
}

function Pontos({
  map,
  dados,
  busca,
  interacao,
  detalhar,
}: Pick<Props, 'dados' | 'busca' | 'interacao'> & {
  map: MapaGL;
  detalhar: boolean;
}) {
  const grupos = pontos(dados.corretores, detalhar, busca);
  const max = Math.max(0, ...dados.corretores.map((c) => c.realizado));
  return grupos.map(({ centro, itens, destaque }, i) => {
    const c = itens[0]!;
    const grupo = itens.length > 1;
    const nome = dados.divisao === 'micro' ? c.microrregiao : c.intermediaria;
    const codigo = dados.regioes.find((r) => r.nome === nome)?.codigo ?? null;
    const texto = grupo
      ? `${c.municipio} · ${itens.length} corretores. Aproximar`
      : [c.nome, c.municipio, c.responsavel_nome, formatarMoeda2(c.realizado)]
          .filter(Boolean)
          .join(' · ');
    const ativo =
      destaque || (interacao.ponto && itens.some((item) => item.id === interacao.ponto));
    const realcar = () => interacao.destacar(codigo, grupo ? null : c.id);
    const limpar = () => interacao.destacar(null);
    return (
      <Marcador key={grupo ? 'grupo-' + c.codigo_ibge : (c.id ?? i)} map={map} centro={centro}>
        <button
          type="button"
          className={grupo ? 'mapa-grupo' : 'mapa-ponto'}
          aria-label={texto}
          title={texto}
          data-ativo={!!ativo}
          style={
            grupo
              ? undefined
              : { backgroundColor: c.cor ?? 'var(--s-base)', width: raio(c.realizado, max) * 2 }
          }
          onFocus={realcar}
          onBlur={limpar}
          onMouseEnter={realcar}
          onMouseLeave={limpar}
          onClick={() => {
            if (grupo) {
              limpar();
              ir(map, detalhe + 1, centro);
            } else interacao.selecionar(codigo);
          }}
        >
          {grupo && itens.length}
        </button>
      </Marcador>
    );
  });
}

function Dica({ regiao: r }: { regiao: Regiao }) {
  const { com_base, total } = r.cobertura_cresc;
  return (
    <div className="mapa-dica">
      <strong>{r.nome}</strong>
      <span>
        {formatarMoeda2(r.realizado)} · {r.n_corretores}{' '}
        {r.n_corretores === 1 ? 'corretor' : 'corretores'}
      </span>
      <span>
        Realizado / objetivo · {pct(r.pct_real_obj)}
        {r.pct_real_obj !== null && r.objetivo_cobertura < 1 && ' (parcial)'}
      </span>
      <span>
        Crescimento · {pct(r.cresc, 1, true)} ({com_base} de {total})
      </span>
    </div>
  );
}

function useMapa(
  { divisao, regioes }: RegioesProducao,
  ativa: string | null,
  falhou: () => void,
  clicarRegiao: (codigo: string) => void,
  diario?: Pick<Props, 'fixa' | 'dividir'> & { destacar: Interacao['destacar'] },
) {
  const apresentando = !diario;
  const container = useRef<HTMLDivElement>(null);
  const [map, setMap] = useState<MapaGL>();
  const [zoom, setZoom] = useState(0);
  const aoMudarZoom = useEffectEvent((m: MapaGL) => {
    const z = m.getZoom();
    setZoom(z);
    if (diario && !diario.fixa)
      diario.dividir(divisaoPorZoom(z - estado(m.getContainer()).zoom, divisao));
  });
  const sobre = useEffectEvent((codigo: string | null) => diario?.destacar(codigo));
  const clicar = useEffectEvent((codigo: string) => clicarRegiao(codigo));
  const erro = useEffectEvent(falhou);

  useEffect(() => {
    const elemento = container.current!;
    let m: MapaGL;
    try {
      m = new MapaGL({
        container: elemento,
        canvasContextAttributes: { antialias: true },
        style: estilo(),
        ...estado(elemento),
        minZoom: 5,
        maxZoom: 15,
        maxPitch: 55,
        keyboard: !apresentando,
        cooperativeGestures: true,
        attributionControl: false,
        renderWorldCopies: false,
        boxZoom: false,
        locale: {
          'Map.Title': 'Produção Bradesco por região do Espírito Santo',
          'CooperativeGesturesHandler.WindowsHelpText':
            'Use Ctrl e a roda do mouse para ajustar o zoom',
          'CooperativeGesturesHandler.MacHelpText': 'Use ⌘ e a roda do mouse para ajustar o zoom',
          'CooperativeGesturesHandler.MobileHelpText': 'Use dois dedos para mover o mapa',
        },
      });
    } catch {
      erro();
      return;
    }
    const canvas = m.getCanvas();
    canvas.setAttribute('aria-label', 'Mapa 3D da produção por região do Espírito Santo');
    if (apresentando) canvas.tabIndex = -1;
    else canvas.setAttribute('aria-describedby', 'mapa-descricao');
    m.on('error', () => erro());
    m.on('webglcontextlost', () => erro());
    const tema = new MutationObserver(() => aplicarTema(m));
    m.on('load', () => {
      aplicarTema(m, apresentando);
      if (!apresentando)
        tema.observe(document.documentElement, {
          attributes: true,
          attributeFilter: ['data-theme'],
        });
      setZoom(m.getZoom());
      setMap(m);
    });
    let base = estado(elemento).zoom;
    const resize = new ResizeObserver(() => {
      const inteiro = Math.abs(m.getZoom() - base) < 0.01;
      m.resize();
      const inicio = estado(elemento);
      if (inteiro && base !== inicio.zoom) m.jumpTo(inicio);
      base = inicio.zoom;
    });
    resize.observe(elemento);
    m.on('zoomend', () => aoMudarZoom(m));
    const layers = ['intermediaria', 'micro'];
    if (!apresentando)
      m.on('mousemove', (e) => {
        if (e.originalEvent.target !== canvas) return;
        const codigo = m.queryRenderedFeatures(e.point, { layers })[0]?.properties.codigo;
        canvas.style.cursor = codigo ? 'pointer' : '';
        sobre(codigo ?? null);
      });
    m.on('mouseout', () => sobre(null));
    m.on('click', (e) => {
      if (e.originalEvent.target !== canvas) return;
      const codigo = m.queryRenderedFeatures(e.point, { layers })[0]?.properties.codigo;
      if (codigo) {
        sobre(null);
        clicar(codigo);
      }
    });
    return () => {
      resize.disconnect();
      tema.disconnect();
      m.remove();
    };
  }, [apresentando]);

  useEffect(() => {
    if (map) return atualizarAlturas(map, divisao, regioes);
  }, [map, divisao, regioes]);

  useEffect(() => {
    if (!map) return;
    for (const { codigo } of regioes) {
      map.setFeatureState({ source: divisao, id: codigo }, { ativa: codigo === ativa });
    }
  }, [map, divisao, regioes, ativa]);

  return { container, map, zoom };
}

function MapaTour({
  dados,
  codigo,
  escolher,
}: {
  dados: RegioesProducao;
  codigo: string | null;
  escolher: (codigo: string) => void;
}) {
  const [erro, setErro] = useState(false);
  const { map, container } = useMapa(dados, codigo, () => setErro(true), escolher);
  const { divisao, regioes } = dados;
  useEffect(() => {
    if (!map) return;
    const inicio = estado(map.getContainer());
    const camera = codigo
      ? { ...inicio, center: centros[codigo], zoom: inicio.zoom + (divisao === 'micro' ? 1.65 : 1) }
      : inicio;
    if (reduzirMovimento()) map.jumpTo(camera);
    else map.flyTo({ ...camera, duration: 1100 });
    return () => {
      map.stop();
    };
  }, [map, codigo, divisao]);

  return (
    <>
      <div ref={container} className="mapa-canvas" />
      {erro && <p role="status">Mapa indisponível. Consulte o ranking.</p>}
      {map &&
        regioes.map(
          (r, i) =>
            centros[r.codigo] && (
              <Marcador key={r.codigo} map={map} centro={centros[r.codigo]!}>
                <span className="tour-indice" data-ativo={r.codigo === codigo} aria-hidden="true">
                  {i + 1}
                </span>
              </Marcador>
            ),
        )}
      <div className="tour-legenda">
        Realizado · R$ 0 <i /> {formatarCurto(Math.max(0, ...regioes.map((r) => r.realizado)))}
      </div>
    </>
  );
}

function MapaRegioes({
  dados,
  interacao,
  busca,
  fixa,
  fixar,
  dividir,
  falhou,
}: Props & { falhou: () => void }) {
  const [mostrarPontos, setMostrarPontos] = useState(true);
  const { divisao, regioes } = dados;
  const { aberta, selecionar, destaque, destacar } = interacao;
  const ativa = destaque ?? aberta;
  const regiao = regioes.find((r) => r.codigo === ativa) ?? regioes[0];
  const focada = regioes.find((r) => r.codigo === aberta);
  const { container, map, zoom } = useMapa(dados, ativa, falhou, selecionar, {
    fixa,
    dividir,
    destacar,
  });
  useEffect(() => {
    if (!map || !aberta) return;
    const base = estado(map.getContainer()).zoom;
    // Ficar na faixa de histerese ao abrir uma intermediária para preservar seu ranking.
    ir(map, base + (divisao === 'micro' ? 1.6 : 0.7), centros[aberta]);
  }, [map, aberta, divisao]);

  function voltar() {
    if (!map) return;
    selecionar(null);
    destacar(null);
    const inicio = estado(map.getContainer());
    if (reduzirMovimento()) map.jumpTo(inicio);
    else map.flyTo({ ...inicio, duration: 700 });
    if (!fixa) dividir('intermediaria');
  }

  return (
    <section className="chart-card col-12 mapa" aria-label="Mapa da produção">
      <div className="mapa-barra">
        <h2 className="chart-card-title">
          {divisao === 'micro' ? '10 microrregiões' : '4 regiões intermediárias'}
        </h2>
        <button
          className="btn btn-secondary btn-sm"
          type="button"
          aria-pressed={mostrarPontos}
          onClick={() => {
            destacar(null);
            setMostrarPontos(!mostrarPontos);
          }}
        >
          {mostrarPontos ? 'Ocultar pontos' : 'Mostrar pontos'}
        </button>
        <button
          className="btn btn-secondary btn-sm"
          type="button"
          aria-pressed={fixa}
          onClick={() => {
            fixar(!fixa);
            if (fixa && map)
              dividir(divisaoPorZoom(zoom - estado(map.getContainer()).zoom, divisao));
          }}
        >
          {fixa ? 'Divisão fixa' : 'Fixar divisão'}
        </button>
        <button className="btn btn-secondary btn-sm" type="button" onClick={voltar}>
          Estado inteiro
        </button>
        <ExportarPng map={map} dados={dados} pontos={mostrarPontos} />
        <Apresentacao
          dados={dados}
          mapa={(codigo, escolher) => (
            <MapaTour dados={dados} codigo={codigo} escolher={escolher} />
          )}
        />
      </div>
      <div className="mapa-painel">
        <div className="mapa-vista">
          <div ref={container} className="mapa-canvas" />
          <div className="mapa-zoom">
            {([1, -1] as const).map((d) => (
              <button
                className="btn btn-secondary"
                type="button"
                key={d}
                aria-label={d === 1 ? 'Aproximar' : 'Afastar'}
                onClick={() => map && ir(map, map.getZoom() + d)}
              >
                {d === 1 ? '+' : '−'}
              </button>
            ))}
          </div>
          {map && (
            <>
              <Marcador map={map} centro={[-42.33, -19.1]}>
                <span className="mapa-vizinho">MG</span>
              </Marcador>
              <Marcador map={map} centro={[-40.32, -17.54]}>
                <span className="mapa-vizinho">BA</span>
              </Marcador>
              <Marcador map={map} centro={[-41.78, -21.37]}>
                <span className="mapa-vizinho">RJ</span>
              </Marcador>
              {zoom < detalhe &&
                regioes.map(
                  (r, i) =>
                    centros[r.codigo] && (
                      <Marcador map={map} key={r.codigo} centro={centros[r.codigo]!}>
                        <span className="mapa-indice" aria-hidden="true">
                          {i + 1}
                        </span>
                      </Marcador>
                    ),
                )}
              {mostrarPontos && (
                <Pontos
                  map={map}
                  dados={dados}
                  busca={busca}
                  interacao={interacao}
                  detalhar={zoom >= detalhe}
                />
              )}
            </>
          )}
        </div>
        <div className="mapa-lista">
          <strong>Realizado por região</strong>
          {regioes.map((r, i) => (
            <button
              key={r.codigo}
              type="button"
              aria-pressed={aberta === r.codigo}
              className="mapa-regiao"
              data-ativo={ativa === r.codigo}
              onMouseEnter={() => destacar(r.codigo)}
              onMouseLeave={() => destacar(null)}
              onFocus={() => destacar(r.codigo)}
              onBlur={() => destacar(null)}
              onClick={() => selecionar(r.codigo)}
            >
              <b>{i + 1}</b> {r.nome} <span>{formatarCurto(r.realizado)}</span>
            </button>
          ))}
          {regiao && <Dica regiao={regiao} />}
          {focada &&
            regiao === focada &&
            focada.top.map((c, i) => (
              <div key={c.id ?? i} className="mapa-corretor">
                {c.nome} <span>{formatarCurto(c.realizado)}</span>
              </div>
            ))}
        </div>
      </div>
      <div className="mapa-legenda" id="mapa-descricao">
        <span>Altura e cor pelo realizado</span>
        <span>
          R$ 0 <i className="mapa-escala" />{' '}
          {formatarCurto(Math.max(0, ...regioes.map((r) => r.realizado)))}
        </span>
        <span>
          <i className="mapa-neutro" /> Zero ou negativo · altura mínima
        </span>
        <span>Quadrados · posição no ranking</span>
        <span>Círculos · produção e responsável</span>
        <span>Círculos numerados · corretores por município</span>
        {dados.responsaveis.map((r) => (
          <span key={r.id}>
            <i className="mapa-amostra" style={{ backgroundColor: r.cor }} />
            {r.nome}
          </span>
        ))}
        <span className="sr-only">Consulte os valores na tabela de regiões abaixo.</span>
      </div>
    </section>
  );
}

export default function Mapa(props: Props) {
  const [erro, setErro] = useState(false);
  if (erro)
    return (
      <p className="col-12" role="status">
        Mapa indisponível. Consulte a tabela de regiões.
      </p>
    );
  return <MapaRegioes {...props} falhou={() => setErro(true)} />;
}
