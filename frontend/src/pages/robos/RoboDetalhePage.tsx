import { useCallback, useEffect, useId, useMemo, useRef, useState, type FormEvent } from 'react';
import { ApiError } from '../../api/client';
import { naFilaDePrints } from '../../api/filaPrints';
import { isPapelInterno, podeGerirCarteira } from '../../api/types';
import { useAuth } from '../../auth/AuthContext';
import { AppShell } from '../../components/AppShell';
import { IconArrowLeft } from '../../components/Icons';
import { ModalDialog } from '../../components/ModalDialog';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';
import { Link, useRouter } from '../../router';
import {
  lerPrintRodada,
  lerVisao,
  listarRodadas,
  pausarRobo,
  REFETCH_DISPARO_MS,
  REFETCH_ROBOS_MS,
  SEGURADORAS,
  useCatalogo,
  useConsulta,
  useMotivos,
  type Catalogo,
  type Motivos,
  type NomeRobo,
  type Rodada,
  type Visao,
} from './api';
import { CartaoRobo } from './CartaoRobo';
import { AvisoSemAtualizacao, ChipResultado, SeloEstado } from './Chips';
import { emAndamento, situacaoDe, useDisparo } from './disparo';
import { FalhasRobo30Dias, SeletoresPropostos } from './ErrosRobos';
import { PainelDisparo } from './PainelDisparo';
import { AcessoRestrito } from './RobosPage';
import {
  caminhoPipeline,
  contar,
  ehRobo,
  formatarDuracao,
  fraseRodada,
  NOME,
  PASSOS_ROBO,
  quando,
  resolverMotivo,
  useFocoDialogo,
} from './robosUtils';
import './robos.css';

function LightboxPrint({
  indice,
  total,
  url,
  disponiveis,
  onMover,
  onFechar,
}: {
  indice: number;
  total: number;
  url: string;
  disponiveis: number;
  onMover: (delta: -1 | 1) => void;
  onFechar: () => void;
}) {
  const lightboxRef = useRef<HTMLDivElement | null>(null);
  useFocoDialogo(lightboxRef, onFechar);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'ArrowRight') {
        event.preventDefault();
        onMover(1);
      } else if (event.key === 'ArrowLeft') {
        event.preventDefault();
        onMover(-1);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [onMover]);

  return (
    <ModalDialog
      open
      title={`Print ${indice + 1} de ${total}`}
      description={
        total > 1
          ? 'Use as setas do teclado ou os botões abaixo para navegar; Esc fecha.'
          : undefined
      }
      size="wide"
      onClose={onFechar}
      footer={
        total > 1 ? (
          <div className="robo-lightbox-nav">
            <button
              type="button"
              className="btn btn-secondary"
              disabled={disponiveis <= 1}
              onClick={() => onMover(-1)}
            >
              Anterior
            </button>
            <span className="robo-sub">
              {indice + 1} / {total}
            </span>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={disponiveis <= 1}
              onClick={() => onMover(1)}
            >
              Próximo
            </button>
          </div>
        ) : undefined
      }
    >
      <div ref={lightboxRef}>
        <img className="robo-print-grande" src={url} alt={`Print ${indice + 1} ampliado`} />
      </div>
    </ModalDialog>
  );
}

const SITUACAO_PRINT: Record<Rodada['resultado'], string> = {
  ok: 'sucesso',
  parcial: 'bloqueio',
  erro: 'erro',
};

function GaleriaPrints({
  robo,
  rodadaId,
  resultado,
  total,
}: {
  robo: NomeRobo;
  rodadaId: string;
  resultado: Rodada['resultado'];
  total: number;
}) {
  const [urls, setUrls] = useState<(string | null | undefined)[]>([]);
  const [aberto, setAberto] = useState<number | null>(null);
  const fecharLightbox = useCallback(() => setAberto(null), []);

  useEffect(() => {
    if (total <= 0) return;
    const controller = new AbortController();
    const criadas: string[] = [];
    Array.from({ length: total }, (_, i) =>
      naFilaDePrints(
        () => lerPrintRodada(robo, rodadaId, i + 1, controller.signal),
        controller.signal,
      )
        .then((blob) => {
          if (controller.signal.aborted) return null;
          const url = URL.createObjectURL(blob);
          criadas.push(url);
          return url;
        })
        .catch(() => null)
        .then((url) => {
          if (controller.signal.aborted) return;
          setUrls((atual) => {
            const novo = [...atual];
            novo[i] = url;
            return novo;
          });
        }),
    );
    return () => {
      controller.abort();
      criadas.forEach((url) => URL.revokeObjectURL(url));
    };
  }, [robo, rodadaId, total]);

  const mover = useCallback(
    (delta: -1 | 1) => {
      setAberto((atual) => {
        if (atual === null || total <= 1) return atual;
        for (let passo = 1; passo <= total; passo += 1) {
          const candidato = (atual + delta * passo + total) % total;
          if (urls[candidato]) return candidato;
        }
        return atual;
      });
    },
    [total, urls],
  );

  if (total <= 0) return null;

  const urlAberta = aberto === null ? null : urls[aberto];
  const disponiveis = urls.filter((u): u is string => Boolean(u)).length;

  return (
    <div className="robo-galeria">
      <ul className="robo-prints" aria-label="Prints da rodada">
        {Array.from({ length: total }, (_, i) => {
          const url = urls[i];
          return (
            <li key={i}>
              {url ? (
                <button
                  type="button"
                  className="robo-print-card"
                  onClick={() => setAberto(i)}
                  aria-label={`Ampliar print ${i + 1} de ${total}`}
                >
                  <img
                    src={url}
                    alt={`Print ${i + 1} do robô ${NOME[robo]} (${SITUACAO_PRINT[resultado]})`}
                  />
                  <span>Print {i + 1}</span>
                </button>
              ) : (
                <div className="robo-print-estado" role={url === null ? 'alert' : 'status'}>
                  <span>Print {i + 1}: </span>
                  <span>{url === null ? 'indisponível' : 'carregando…'}</span>
                </div>
              )}
            </li>
          );
        })}
      </ul>
      <p className="robo-sub">{contar(total, 'print', 'prints')} da rodada. Clique para ampliar.</p>

      {aberto !== null && urlAberta ? (
        <LightboxPrint
          indice={aberto}
          total={total}
          url={urlAberta}
          disponiveis={disponiveis}
          onMover={mover}
          onFechar={fecharLightbox}
        />
      ) : null}
    </div>
  );
}

const MENSAGEM_SEM_CONFIGURACAO =
  'Esta seguradora ainda não tem configuração no CRM, então não dá para pausar nem ligar o disparo.';

function DialogoPausarRobo({
  robo,
  onConfirmado,
  onUnauthorized,
  onClose,
}: {
  robo: NomeRobo;
  onConfirmado: () => void;
  onUnauthorized: () => void;
  onClose: () => void;
}) {
  const nome = NOME[robo];
  const [motivo, setMotivo] = useState('');
  const [salvando, setSalvando] = useState(false);
  const [erro, setErro] = useState<string | null>(null);
  const campoId = useId();
  const wrapRef = useRef<HTMLFormElement | null>(null);
  useFocoDialogo(wrapRef, onClose, salvando);

  const motivoLimpo = motivo.trim();
  const valido = motivoLimpo.length >= 3 && motivoLimpo.length <= 200;

  async function submeter(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!valido || salvando) return;
    setSalvando(true);
    setErro(null);
    try {
      await pausarRobo(robo, motivoLimpo);
      onConfirmado();
    } catch (error: unknown) {
      if (error instanceof ApiError && error.status === 401) {
        onUnauthorized();
        return;
      }
      if (error instanceof ApiError && error.status === 403) {
        setErro('Apenas o gestor pode pausar o disparo.');
      } else if (error instanceof ApiError && error.status === 422) {
        setErro('Informe um motivo entre 3 e 200 caracteres.');
      } else if (error instanceof ApiError && error.status === 404) {
        setErro(MENSAGEM_SEM_CONFIGURACAO);
      } else {
        setErro('Não foi possível pausar o disparo agora. Tente de novo.');
      }
    } finally {
      setSalvando(false);
    }
  }

  return (
    <ModalDialog
      open
      title={`Pausar disparo de ${nome}`}
      description="Novos disparos ficarão bloqueados com este motivo até você voltar a ligar. Execuções já na fila terminam normalmente."
      onClose={onClose}
      footer={
        <>
          <button
            type="button"
            className="btn btn-secondary"
            disabled={salvando}
            onClick={onClose}
          >
            Cancelar
          </button>
          <button
            type="submit"
            form={`${campoId}-form`}
            className="btn btn-primary"
            disabled={!valido || salvando}
          >
            {salvando ? 'Pausando…' : 'Confirmar pausa'}
          </button>
        </>
      }
    >
      <form id={`${campoId}-form`} ref={wrapRef} className="robo-pausa-form" onSubmit={(e) => void submeter(e)}>
        {erro ? (
          <div className="alert alert-error" role="alert">
            {erro}
          </div>
        ) : null}
        <label htmlFor={campoId} className="robo-pausa-label">
          Motivo da pausa (3 a 200 caracteres)
        </label>
        <textarea
          id={campoId}
          className="input"
          rows={3}
          minLength={3}
          maxLength={200}
          value={motivo}
          placeholder="Ex.: Seguradora suspendeu novos cadastros hoje."
          onChange={(e) => setMotivo(e.target.value)}
        />
      </form>
    </ModalDialog>
  );
}

function ItemRodada({
  rodada,
  indice,
  motivos,
  catalogo,
}: {
  rodada: Rodada;
  indice: number;
  motivos: Motivos;
  catalogo: Catalogo;
}) {
  const tom =
    rodada.resultado === 'ok'
      ? 'run-card-ok'
      : rodada.resultado === 'erro'
        ? 'run-card-erro'
        : 'run-card-warn';
  const motivo = resolverMotivo(rodada, motivos, catalogo);
  const permitePrints = indice < 3;

  return (
    <article className={`run-card ${tom}`}>
      <div className="run-top">
        <div className="run-top-meta">
          {indice === 0 ? <SeloEstado tom="neutral">Mais recente</SeloEstado> : null}
          <ChipResultado resultado={rodada.resultado} />
          <strong>{quando(rodada.terminada_em)}</strong>
          <span className="robo-sub">Duração: {formatarDuracao(rodada.duracao_s)}</span>
        </div>
      </div>

      <p className="robo-sub">{fraseRodada(rodada)}</p>

      {rodada.campos && rodada.campos.length > 0 ? (
        <div className="fail-grid">
          <div className="fail-cell">
            <strong>Por quê:</strong>
            <ul>
              {rodada.campos.map((c) => (
                <li key={`${c.campo}-${c.rotulo}`}>
                  {c.rotulo}: {c.problema}
                </li>
              ))}
            </ul>
          </div>
          <div className="fail-cell">
            <strong>O que fazer:</strong>{' '}
            {Array.from(
              new Set(rodada.campos.map((c) => c.como_corrigir.trim()).filter(Boolean)),
            ).join(' ')}{' '}
            {typeof rodada.detalhe?.pedido_id === 'string' && rodada.detalhe.pedido_id ? (
              <Link to={`/cadastros/pedidos/${rodada.detalhe.pedido_id}`}>Abrir pedido</Link>
            ) : null}
          </div>
        </div>
      ) : motivo ? (
        <div className="fail-grid">
          <div className="fail-cell">
            <strong>Por quê:</strong> {motivo.titulo}. {motivo.explicacao}
          </div>
          <div className="fail-cell">
            <strong>O que fazer:</strong> {motivo.acao}
          </div>
        </div>
      ) : null}

      {permitePrints ? (
        rodada.prints > 0 ? (
          <GaleriaPrints
            key={`${rodada.id}-${rodada.prints}`}
            robo={rodada.robo}
            rodadaId={rodada.id}
            resultado={rodada.resultado}
            total={rodada.prints}
          />
        ) : (
          <span className="print-none">Sem print nesta rodada.</span>
        )
      ) : (
        <span className="print-none">Print guardado somente nas 3 últimas rodadas.</span>
      )}
    </article>
  );
}

function HistoricoRodadas({
  rodadas,
  motivos,
  catalogo,
  onRecarregar,
}: {
  rodadas: Rodada[] | null;
  motivos: Motivos;
  catalogo: Catalogo;
  onRecarregar: () => void;
}) {
  return (
    <section className="robo-secao" aria-labelledby="det-rodadas">
      <div className="robo-secao-topo">
        <h2 id="det-rodadas" className="robo-titulo-secao">
          Histórico das rodadas
        </h2>
        <span className="robo-sub">
          Prints disponíveis apenas nas 3 últimas rodadas (clique para ampliar). Cada abertura fica
          registrada.
        </span>
      </div>

      {rodadas === null ? (
        <div className="alert alert-error" role="alert">
          <span>Não foi possível carregar as rodadas.</span>
          <button type="button" className="btn btn-secondary" onClick={onRecarregar}>
            Tentar de novo
          </button>
        </div>
      ) : rodadas.length === 0 ? (
        <p className="robo-bloco robo-vazio">
          Ainda sem rodadas. Quando este robô rodar, o histórico aparece aqui.
        </p>
      ) : (
        <div className="runs-list">
          {rodadas.map((rod, idx) => (
            <ItemRodada
              key={rod.id}
              rodada={rod}
              indice={idx}
              motivos={motivos}
              catalogo={catalogo}
            />
          ))}
        </div>
      )}
    </section>
  );
}

/** Comercial (#370): só o histórico com os prints, sem estado, fila nem disparo. */
function RoboSoHistorico({ robo }: { robo: NomeRobo }) {
  useDocumentTitle(`${NOME[robo]} · Robôs`);
  const { clearSession } = useAuth();
  const { navigate } = useRouter();
  const motivos = useMotivos();
  const catalogo = useCatalogo();
  const [recarga, setRecarga] = useState(0);
  const onUnauthorized = useCallback(() => {
    clearSession();
    navigate('/entrar', { replace: true });
  }, [clearSession, navigate]);
  const ler = useCallback((signal: AbortSignal) => listarRodadas(robo, signal), [robo]);
  const { dados: rodadas, erro } = useConsulta(ler, { onUnauthorized, recarga });

  return (
    <AppShell sectionTitle={NOME[robo]} wide>
      <div className="robos-tela">
        <div className="robos-conteudo">
          <Link to="/robos" className="back-link robo-voltar">
            {IconArrowLeft}
            <span>Voltar para robôs</span>
          </Link>
          {rodadas === null && !erro ? (
            <div className="skeleton-stack" role="status" aria-label="Carregando o robô">
              <div className="skeleton-block" style={{ height: 160 }} />
            </div>
          ) : (
            <HistoricoRodadas
              rodadas={rodadas}
              motivos={motivos}
              catalogo={catalogo}
              onRecarregar={() => setRecarga((n) => n + 1)}
            />
          )}
        </div>
      </div>
    </AppShell>
  );
}

function RoboDetalheConteudo({ robo }: { robo: NomeRobo }) {
  const nome = NOME[robo];
  const ehSeguradora = SEGURADORAS.includes(robo);
  useDocumentTitle(`${nome} · Robôs`);

  const { user, clearSession } = useAuth();
  const { navigate } = useRouter();
  const gestor = user?.papel === 'gestor';
  const motivos = useMotivos();
  const catalogo = useCatalogo();

  const [recarga, setRecarga] = useState(0);
  const [rapido, setRapido] = useState(false);
  const [painelDisparo, setPainelDisparo] = useState(false);
  const [dialogoPausa, setDialogoPausa] = useState(false);
  const [religando, setReligando] = useState(false);
  const [erroPausa, setErroPausa] = useState<string | null>(null);

  const recarregar = useCallback(() => setRecarga((n) => n + 1), []);
  const onUnauthorized = useCallback(() => {
    clearSession();
    navigate('/entrar', { replace: true });
  }, [clearSession, navigate]);

  const ler = useMemo(
    () => (signal: AbortSignal, anterior: Visao | null) => lerVisao([robo], signal, anterior),
    [robo],
  );
  const { dados: visao, erro: erroLeitura, ciclo } = useConsulta(ler, {
    onUnauthorized,
    recarga,
    intervaloMs: rapido ? REFETCH_DISPARO_MS : REFETCH_ROBOS_MS,
  });
  const { envios, disparar, limparEnvio } = useDisparo(onUnauthorized, recarregar);

  const leitura = visao?.robos[robo];
  const envio = envios[robo];
  const cartao = visao?.cartoes?.find((c) => c.robo === robo) ?? null;
  const situacao = cartao ? situacaoDe(cartao, leitura, envio) : null;
  const correndo = situacao !== null && emAndamento(situacao);
  if (rapido !== correndo) setRapido(correndo);

  const rodadas = leitura?.rodadas ?? null;

  function acionarDisparo() {
    if (ehSeguradora) {
      limparEnvio(robo);
      setPainelDisparo(true);
      return;
    }
    void disparar(robo, undefined, leitura);
  }

  async function voltarALigar() {
    if (religando) return;
    setReligando(true);
    setErroPausa(null);
    try {
      await pausarRobo(robo, null);
      recarregar();
    } catch (error: unknown) {
      if (error instanceof ApiError && error.status === 401) {
        onUnauthorized();
        return;
      }
      setErroPausa(
        error instanceof ApiError && error.status === 404
          ? MENSAGEM_SEM_CONFIGURACAO
          : 'Não foi possível voltar a ligar o disparo agora. Tente de novo.',
      );
    } finally {
      setReligando(false);
    }
  }

  const botaoPausa =
    gestor && ehSeguradora && cartao ? (
      cartao.pausado_motivo ? (
        <button
          type="button"
          className="btn btn-secondary"
          disabled={religando}
          onClick={() => void voltarALigar()}
        >
          {religando ? 'Ligando…' : 'Voltar a ligar'}
        </button>
      ) : (
        <button
          type="button"
          className="btn btn-secondary"
          onClick={() => {
            setErroPausa(null);
            setDialogoPausa(true);
          }}
        >
          Pausar disparo
        </button>
      )
    ) : null;

  return (
    <AppShell sectionTitle={nome} wide>
      <div className="robos-tela">
        <div className="robos-conteudo">
          <Link to="/robos" className="back-link robo-voltar">
            {IconArrowLeft}
            <span>Voltar para robôs</span>
          </Link>

          {visao && (erroLeitura || visao.semAtualizacao) ? (
            <AvisoSemAtualizacao boaEm={visao.boaEm} />
          ) : null}

          {!visao ? (
            <div className="skeleton-stack" role="status" aria-label="Carregando o robô">
              <div className="skeleton-block" style={{ height: 240 }} />
              <div className="skeleton-block" style={{ height: 180 }} />
              <div className="skeleton-block" style={{ height: 160 }} />
            </div>
          ) : (
            <>
              {erroPausa ? (
                <div className="alert alert-error" role="alert">
                  {erroPausa}
                </div>
              ) : null}

              <div className="det-grid">
                {cartao ? (
                  <CartaoRobo
                    cartao={cartao}
                    leitura={leitura}
                    envio={envio}
                    catalogo={catalogo}
                    gestor={gestor}
                    modo="detalhe"
                    acoesExtras={botaoPausa}
                    onDisparar={acionarDisparo}
                  />
                ) : (
                  <div className="alert alert-error" role="alert">
                    <span>Não foi possível carregar o estado deste robô.</span>
                    <button type="button" className="btn btn-secondary" onClick={recarregar}>
                      Tentar de novo
                    </button>
                  </div>
                )}

                <section className="robo-bloco" aria-labelledby="det-passos">
                  <div>
                    <h2 id="det-passos" className="robo-titulo-secao">
                      Passo a passo do robô
                    </h2>
                    <p className="robo-sub">
                      {ehSeguradora
                        ? 'O que acontece quando você dispara os pedidos prontos.'
                        : 'Como esta rotina automática funciona.'}
                    </p>
                  </div>
                  <ol className="steps-list">
                    {PASSOS_ROBO[robo].map((passo, idx) => (
                      <li key={idx} className="step-item">
                        <span className="step-num" aria-hidden="true">
                          {idx + 1}
                        </span>
                        <span>{passo}</span>
                      </li>
                    ))}
                  </ol>
                </section>
              </div>

              <HistoricoRodadas
                rodadas={rodadas}
                motivos={motivos}
                catalogo={catalogo}
                onRecarregar={recarregar}
              />

              <FalhasRobo30Dias
                robo={robo}
                catalogo={catalogo}
                recarga={ciclo}
                onUnauthorized={onUnauthorized}
              />

              {gestor ? <SeletoresPropostos /> : null}
            </>
          )}
        </div>

        {painelDisparo && ehSeguradora && visao ? (
          <PainelDisparo
            key={robo}
            robo={robo}
            fila={leitura?.fila ?? null}
            lidaEm={leitura?.lidaEm ?? 0}
            envio={envio}
            catalogo={catalogo}
            onConfirmar={(parIds) => disparar(robo, parIds, leitura)}
            onRecarregar={recarregar}
            onVerPrevias={() => {
              setPainelDisparo(false);
              navigate(caminhoPipeline(robo, 'previa'), { state: { from: `/robos/${robo}` } });
            }}
            onClose={() => setPainelDisparo(false)}
          />
        ) : null}

        {dialogoPausa ? (
          <DialogoPausarRobo
            robo={robo}
            onConfirmado={() => {
              setDialogoPausa(false);
              recarregar();
            }}
            onUnauthorized={onUnauthorized}
            onClose={() => setDialogoPausa(false)}
          />
        ) : null}
      </div>
    </AppShell>
  );
}

function RoboNaoEncontrado() {
  return (
    <AppShell sectionTitle="Robô não encontrado">
      <section className="surface-card">
        <h1 className="page-title">Robô não encontrado</h1>
        <p className="surface-card-desc">Confira o endereço ou volte para a lista.</p>
        <Link to="/robos" className="btn btn-secondary">
          Ver todos os robôs
        </Link>
      </section>
    </AppShell>
  );
}

export function RoboDetalhePage({ robo }: { robo: string }) {
  useDocumentTitle('Robôs');
  const { user } = useAuth();
  if (!isPapelInterno(user?.papel)) return <AcessoRestrito />;
  if (!ehRobo(robo)) return <RoboNaoEncontrado />;
  return podeGerirCarteira(user?.papel) ? (
    <RoboDetalheConteudo robo={robo} />
  ) : (
    <RoboSoHistorico robo={robo} />
  );
}
