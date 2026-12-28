import { lazy, Suspense, useEffect, useState, type ReactNode } from 'react';
import type { RegioesProducao } from '../../../api/producao';
import { Link } from '../../../router';
import { semRecarga } from '../../../utils/lazyPage';
import { SemEndereco } from './SemEndereco';
import { temPino } from './locais';
import { comPrazo, MOTIVOS, TENTAR_DE_NOVO, type Motivo } from './google';
import './google.css';

function SemPedaco({ falhou }: { falhou: (motivo: Motivo) => void }) {
  useEffect(() => falhou('sem_rede'), [falhou]);
  return <></>;
}

// Um lazy por tentativa: o React guarda para sempre o resultado do primeiro.
const baixar = () =>
  lazy(() =>
    comPrazo(semRecarga(import('./GoogleMapa')), 'sem_rede')
      .then((m) => ({ default: m.default }))
      .catch(() => ({ default: SemPedaco })),
  );

const MODOS = { calor: 'Calor', pinos: 'Pinos', '3d': '3D' } as const;
type Modo = keyof typeof MODOS;
// A primeira é a que o calor abre (decisão do Enzo, #619).
const VERSOES = { bairros: 'Áreas por bairro', mancha: 'Mancha' } as const;

/** Mostra o Google Maps ou o 3D, nunca os dois (spec 049, regra 13). */
export function MapaCorretoras({
  dados,
  selecionada,
  selecionar,
  mapa3d,
}: {
  dados: RegioesProducao;
  selecionada: { id: string } | null;
  selecionar: (id: string | null) => void;
  mapa3d: ReactNode;
}) {
  const [escolhido, setModo] = useState<Modo>('pinos');
  const [versao, setVersao] = useState<keyof typeof VERSOES>('bairros');
  const [motivo, setMotivo] = useState<Motivo | null>(null);
  const [GoogleMapa, setGoogleMapa] = useState(baixar);
  // O ranking leva ao pino: no calor não há pino para mostrar.
  const [vista, setVista] = useState(selecionada);
  if (vista !== selecionada) {
    setVista(selecionada);
    if (escolhido === 'calor' && dados.ranking.some((c) => c.id === selecionada?.id && temPino(c)))
      setModo('pinos');
  }
  const modo = motivo ? '3d' : escolhido;
  return (
    <div className="mapa-coluna">
      <div className="mapa-escolhas">
        <div className="seg-control" role="group" aria-label="Tipo de mapa">
          {(Object.keys(MODOS) as Modo[]).map((m) => (
            <button
              key={m}
              type="button"
              className="seg-btn"
              aria-pressed={m === modo}
              disabled={!!motivo && m !== '3d'}
              onClick={() => setModo(m)}
            >
              {MODOS[m]}
            </button>
          ))}
        </div>
        {modo === 'calor' && (
          <div className="seg-control" role="group" aria-label="Forma do calor">
            {(Object.keys(VERSOES) as (keyof typeof VERSOES)[]).map((v) => (
              <button
                key={v}
                type="button"
                className="seg-btn"
                aria-pressed={v === versao}
                onClick={() => setVersao(v)}
              >
                {VERSOES[v]}
              </button>
            ))}
          </div>
        )}
      </div>
      {motivo && (
        <div className="google-motivo" role="status">
          <span>
            {motivo === 'sem_placa' ? 'O Google Maps não abriu' : 'Mapa 3D no lugar do Google Maps'}
            : {MOTIVOS[motivo]}.
          </span>
          {TENTAR_DE_NOVO.includes(motivo) && (
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={() => {
                setGoogleMapa(baixar());
                setMotivo(null);
                if (escolhido === '3d') setModo('pinos');
              }}
            >
              Tentar o Google Maps
            </button>
          )}
        </div>
      )}
      {modo === '3d' ? (
        mapa3d
      ) : (
        <section className="chart-card" aria-label="Mapa das corretoras">
          <Suspense
            fallback={
              <div className="google-vista">
                <p className="google-espera" role="status">
                  Carregando mapa…
                </p>
              </div>
            }
          >
            <GoogleMapa
              dados={dados}
              modo={modo === 'calor' ? versao : modo}
              selecionada={selecionada}
              selecionar={selecionar}
              falhou={setMotivo}
            />
          </Suspense>
          <p className="google-termos">
            <Link to="/termos">Termos e privacidade do mapa</Link>
          </p>
        </section>
      )}
      <SemEndereco dados={dados} />
    </div>
  );
}
