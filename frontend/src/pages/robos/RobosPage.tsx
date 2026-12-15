import { useCallback, useEffect, useId, useState, type CSSProperties } from 'react';
import { ApiError } from '../../api/client';
import { podeGerirCarteira } from '../../api/types';
import { useAuth } from '../../auth/AuthContext';
import { AppShell } from '../../components/AppShell';
import '../../components/cadastros/cadastros.css';
import { ModalDialog } from '../../components/ModalDialog';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';
import { Link, useRouter } from '../../router';
import { formatarDataHora } from '../../utils/documentos';
import {
  acionarRobo,
  lerDetalheErro,
  listarErros,
  listarSeletoresPropostos,
  useCatalogo,
  useRobos,
  useRodadas,
  type Cartao,
  type Catalogo,
  type DetalheErro,
  type ErroRobo,
  type NomeRobo,
  type ResultadoRodada,
  type SeletorProposto,
  type TipoErro,
} from './api';
import {
  abortado,
  animar,
  calcularSaudeFrota,
  ESTADO,
  haQuanto,
  HORA,
  NOME,
  RESULTADO_RODADA,
  textoDiasSemFalha,
} from './robosUtils';
import './robos.css';

export { haQuanto } from './robosUtils';

const TIPO: Record<TipoErro, string> = { tecnico: 'Falha técnica', dado: 'Dado do pedido', bloqueio: 'Bloqueio' };

const DURACAO_MS = 900;
const FESTA_MS = 1800;
const CONFETES = Array.from({ length: 14 }, (_, i) => i);
const RAIO_ANEL = 50;
const CIRC_ANEL = 2 * Math.PI * RAIO_ANEL;

function Contador({ valor }: { valor: number }) {
  const [t, setT] = useState(() => (animar() ? 0 : 1));
  useEffect(() => {
    if (!animar()) return;
    let raf = 0;
    let t0: number | null = null;
    const passo = (agora: number) => {
      t0 ??= agora;
      const x = Math.min(1, (agora - t0) / DURACAO_MS);
      setT(1 - (1 - x) ** 4);
      if (x < 1) raf = requestAnimationFrame(passo);
    };
    raf = requestAnimationFrame(passo);
    return () => cancelAnimationFrame(raf);
  }, [valor]);
  return (
    <>
      <span aria-hidden="true">{Math.round(valor * t)}%</span>
      <span className="sr-only">{Math.round(valor)}%</span>
    </>
  );
}

function useFesta(ativa: boolean): boolean {
  const [festa, setFesta] = useState(false);
  useEffect(() => {
    if (!ativa || !animar()) return;
    const chave = 'robos-festa:100';
    try {
      if (sessionStorage.getItem(chave)) return;
      sessionStorage.setItem(chave, '1');
    } catch {
      return;
    }
    const mostra = setTimeout(() => setFesta(true), DURACAO_MS);
    const some = setTimeout(() => setFesta(false), DURACAO_MS + FESTA_MS);
    return () => {
      clearTimeout(mostra);
      clearTimeout(some);
      setFesta(false);
    };
  }, [ativa]);
  return festa;
}

function SaudeFrotaHero({ cartoes }: { cartoes: Cartao[] }) {
  const saude = calcularSaudeFrota(cartoes);
  const festa = useFesta(saude.todosPerfeitos);
  const pct = saude.pontuacao ?? 0;
  const offset = CIRC_ANEL * (1 - pct / 100);
  const tom =
    saude.pontuacao === null ? 'neutro' : pct >= 90 ? 'bom' : pct >= 60 ? 'medio' : 'critico';

  const resumoStatus = saude.todosPerfeitos
    ? '100% operacional · 7+ dias sem falha'
    : saude.comErro > 0
      ? `${saude.comErro} ${saude.comErro === 1 ? 'robô com erro' : 'robôs com erro'}`
      : saude.parado > 0
        ? `${saude.parado} ${saude.parado === 1 ? 'robô parado' : 'robôs parados'}`
        : saude.pontuacao !== null
          ? 'Frota operacional'
          : 'Sem execuções recentes';

  const statusBadgeCls = saude.todosPerfeitos
    ? 'badge badge-success'
    : saude.comErro > 0
      ? 'badge badge-error'
      : saude.parado > 0
        ? 'badge badge-warn'
        : 'badge badge-neutral';

  return (
    <section
      className={`surface-card robo-hero${saude.todosPerfeitos ? ' robo-hero-perfeita' : ''}`}
      aria-labelledby="saude-frota-titulo"
    >
      {festa ? (
        <div className="robo-confete" aria-hidden="true">
          {CONFETES.map((i) => (
            <i key={i} style={{ '--i': i } as CSSProperties} />
          ))}
        </div>
      ) : null}

      <div
        className={`robo-anel-wrap robo-anel-${tom}`}
        role="progressbar"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={pct}
        aria-label="Pontuação de saúde da frota"
      >
        <svg className="robo-anel-svg" viewBox="0 0 120 120" width="120" height="120" aria-hidden="true">
          <circle className="robo-anel-trilho" cx="60" cy="60" r={RAIO_ANEL} />
          <circle
            className="robo-anel-progresso"
            cx="60"
            cy="60"
            r={RAIO_ANEL}
            strokeDasharray={CIRC_ANEL}
            strokeDashoffset={offset}
            style={{ '--robo-circ': CIRC_ANEL } as CSSProperties}
          />
        </svg>
        <div className="robo-anel-valor">
          {saude.pontuacao === null ? <span>—</span> : <Contador valor={pct} />}
          <small>saúde</small>
        </div>
      </div>

      <div className="robo-hero-corpo">
        <div className="robo-hero-topo">
          <div>
            <h2 id="saude-frota-titulo" className="robo-hero-titulo">
              Saúde da frota
            </h2>
            <p className="cad-sub">
              Média da taxa em 7 dias dos robôs no ar; parado ou com erro zera a nota.
            </p>
          </div>
          <span className={statusBadgeCls}>{resumoStatus}</span>
        </div>

        <dl className="robo-hero-metricas">
          <div className="robo-hero-metrica">
            <dt>No ar</dt>
            <dd>
              {saude.noAr}/{saude.total}
            </dd>
          </div>
          <div className={`robo-hero-metrica${saude.comErro > 0 ? ' robo-hero-metrica-erro' : ''}`}>
            <dt>Com erro</dt>
            <dd>{saude.comErro}</dd>
          </div>
          <div className={`robo-hero-metrica${saude.parado > 0 ? ' robo-hero-metrica-warn' : ''}`}>
            <dt>Parados</dt>
            <dd>{saude.parado}</dd>
          </div>
          {saude.semDados > 0 ? (
            <div className="robo-hero-metrica">
              <dt>Sem dados</dt>
              <dd>{saude.semDados}</dd>
            </div>
          ) : null}
        </dl>
      </div>
    </section>
  );
}

function Taxa({ rotulo, valor }: { rotulo: string; valor: number | null }) {
  return (
    <div>
      <div className="kpi-label">{rotulo}</div>
      <div className="robo-taxa-valor">{valor === null ? '—' : `${Math.round(valor)} %`}</div>
      {valor === null ? (
        <div className="kpi-sub">sem execuções</div>
      ) : (
        <div className="robo-barra" aria-hidden="true">
          <div className="robo-barra-preenchida" style={{ width: `${Math.min(100, Math.max(0, valor))}%` }} />
        </div>
      )}
    </div>
  );
}

function mensagemAcionar(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 409) return 'Já existe um pedido na fila para este robô. Aguarde o resultado.';
    if (error.status === 423) return 'O canário não está configurado na Excelsior.';
    if (error.status === 403) return 'Só o gestor pode acionar os robôs.';
    if (error.status === 404) return 'Este robô não aceita acionamento manual.';
  }
  return 'Não foi possível acionar o robô.';
}

interface BolinhaRodada {
  id: string;
  resultado: ResultadoRodada;
  terminada_em: string;
}

function MiniRodadas({
  nome,
  bolinhas,
  carregando,
}: {
  nome: string;
  bolinhas: BolinhaRodada[];
  carregando: boolean;
}) {
  if (carregando && bolinhas.length === 0) {
    return (
      <div className="robo-rodadas-mini" aria-hidden="true">
        <span className="cad-sub">Últimas rodadas</span>
        <span className="robo-dot robo-dot-vazio" />
        <span className="robo-dot robo-dot-vazio" />
        <span className="robo-dot robo-dot-vazio" />
      </div>
    );
  }
  if (bolinhas.length === 0) {
    return (
      <div className="robo-rodadas-mini">
        <span className="cad-sub">sem histórico</span>
      </div>
    );
  }
  return (
    <div className="robo-rodadas-mini">
      <span className="cad-sub">Últimas rodadas</span>
      <ul className="robo-dots" aria-label={`Últimas rodadas de ${nome}`}>
        {bolinhas.map((b) => {
          const info = RESULTADO_RODADA[b.resultado] ?? RESULTADO_RODADA.erro;
          const rotulo = `${info.label} · ${formatarDataHora(b.terminada_em)}`;
          return (
            <li key={b.id}>
              <span
                className={`robo-dot robo-dot-${b.resultado}`}
                title={rotulo}
                aria-label={rotulo}
                role="img"
              />
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function CartaoRobo({
  cartao,
  gestor,
  catalogo,
  recarga,
  onFeito,
  onUnauthorized,
}: {
  cartao: Cartao;
  gestor: boolean;
  catalogo: Catalogo;
  recarga: number;
  onFeito: () => void;
  onUnauthorized: () => void;
}) {
  const [dialogo, setDialogo] = useState(false);
  const [enviando, setEnviando] = useState(false);
  const [erro, setErro] = useState<string | null>(null);
  const { rodadas, carregando: carregandoRodadas } = useRodadas(cartao.robo, {
    onUnauthorized,
    recarga,
  });

  const nome = NOME[cartao.robo];
  const estado = ESTADO[cartao.estado];
  const mostraTaxas = cartao.robo !== 'backup';

  const bolinhas: BolinhaRodada[] =
    rodadas && rodadas.length > 0
      ? [...rodadas].slice(0, 3).reverse()
      : !carregandoRodadas && cartao.ultima_rodada
        ? [
            {
              id: 'ultima',
              resultado: cartao.ultima_rodada.resultado,
              terminada_em: cartao.ultima_rodada.terminada_em,
            },
          ]
        : [];

  async function acionar() {
    setEnviando(true);
    setErro(null);
    try {
      await acionarRobo(cartao.robo);
      setDialogo(false);
      onFeito();
    } catch (error: unknown) {
      setDialogo(false);
      if (error instanceof ApiError && error.status === 401) {
        onUnauthorized();
        return;
      }
      setErro(mensagemAcionar(error));
      if (error instanceof ApiError && error.status === 409) onFeito();
    } finally {
      setEnviando(false);
    }
  }

  return (
    <article className="robo-card" aria-label={`Robô ${nome}`}>
      <div className="robo-card-topo">
        <h2>
          <Link to={`/robos/${cartao.robo}`} className="robo-nome-link">
            {nome}
          </Link>
        </h2>
        <span className={estado.cls}>
          <span className={`robo-pulso robo-pulso-${cartao.estado}`} aria-hidden="true" />
          {estado.label}
        </span>
      </div>

      <div className="robo-card-faixa">
        {cartao.dias_sem_falha !== undefined && cartao.dias_sem_falha !== null ? (
          <span
            className={`robo-selo-dias${
              cartao.dias_sem_falha >= 7
                ? ' robo-selo-ouro'
                : cartao.dias_sem_falha === 0
                  ? ' robo-selo-zero'
                  : ''
            }`}
          >
            {textoDiasSemFalha(cartao.dias_sem_falha)}
          </span>
        ) : null}
        <MiniRodadas nome={nome} bolinhas={bolinhas} carregando={carregandoRodadas} />
      </div>

      <dl className="robo-dl">
        <dt>Último batimento</dt>
        <dd>{cartao.ultimo_batimento ? `às ${HORA.format(new Date(cartao.ultimo_batimento))}` : '—'}</dd>
        <dt>Última execução</dt>
        <dd>{cartao.ultima_execucao ? haQuanto(cartao.ultima_execucao) : '—'}</dd>
        <dt>Próxima execução</dt>
        <dd>{cartao.proxima_execucao ? `às ${HORA.format(new Date(cartao.proxima_execucao))}` : '—'}</dd>
      </dl>
      {mostraTaxas ? (
        <div className="robo-taxas">
          <Taxa rotulo="Sucesso em 7 dias" valor={cartao.taxa_7d} />
          <Taxa rotulo="Sucesso em 30 dias" valor={cartao.taxa_30d} />
        </div>
      ) : null}
      {cartao.ultimo_erro ? (
        <p className="cad-sub">
          Último erro: {catalogo[cartao.ultimo_erro.codigo]?.titulo ?? cartao.ultimo_erro.codigo} (
          {cartao.ultimo_erro.codigo}) · {formatarDataHora(cartao.ultimo_erro.em)}
        </p>
      ) : null}
      {erro ? (
        <div className="alert alert-error" role="alert">
          {erro}
        </div>
      ) : null}
      <div className="robo-card-acoes">
        <Link to={`/robos/${cartao.robo}`} className="btn btn-secondary btn-sm">
          Ver histórico
        </Link>
        {gestor && cartao.acionavel ? (
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            disabled={cartao.pedido_pendente}
            onClick={() => setDialogo(true)}
          >
            {cartao.pedido_pendente ? 'Pedido na fila' : 'Acionar agora'}
          </button>
        ) : null}
      </div>
      {dialogo ? (
        <ModalDialog
          open
          title={`Acionar ${nome} agora?`}
          description="O robô roda assim que o worker pegar o pedido, em até 1 minuto."
          onClose={() => setDialogo(false)}
          footer={
            <>
              <button type="button" className="btn btn-secondary" onClick={() => setDialogo(false)} disabled={enviando}>
                Cancelar
              </button>
              <button
                type="button"
                className="btn btn-primary"
                disabled={enviando}
                aria-busy={enviando}
                onClick={() => void acionar()}
              >
                {enviando ? 'Enviando…' : 'Acionar agora'}
              </button>
            </>
          }
        >
          <p>O pedido fica auditado em seu nome.</p>
        </ModalDialog>
      ) : null}
    </article>
  );
}

const CAUSA: Record<string, string> = {
  layout_mudou: 'O site mudou de layout',
  lentidao: 'Site lento',
  login: 'Problema de login',
  captcha: 'Captcha',
  site_fora: 'Site fora do ar',
  dado_invalido: 'Dado inválido',
  outro: 'Outra causa',
};

function percentual(valor: number) {
  return `${Math.round(valor * 100)}%`;
}

function SeletoresPropostos() {
  const [itens, setItens] = useState<SeletorProposto[]>([]);

  useEffect(() => {
    const controller = new AbortController();
    listarSeletoresPropostos(controller.signal)
      .then(setItens)
      .catch(() => undefined); // lista opcional: sem ela a tela segue igual
    return () => controller.abort();
  }, []);

  if (!itens.length) return null;
  return (
    <section className="surface-card robo-detalhe-bloco" aria-label="Seletores propostos">
      <h2 className="robo-secao-titulo">Seletores propostos</h2>
      <p className="cad-sub">Sugestões da IA para conferir. O robô nunca aplica sozinho: a correção entra por PR.</p>
      <ul>
        {itens.map((item) => (
          <li key={item.execucao_id}>
            <span className="mono">{item.seletor_sugerido}</span> · {percentual(item.confianca)} de confiança
            {item.passo ? ` · passo ${item.passo}` : ''} · {formatarDataHora(item.em)}
            <br />
            <span className="cad-sub">{item.explicacao_pt}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}

function DetalheDialog({ erro, onClose }: { erro: ErroRobo; onClose: () => void }) {
  const [detalhe, setDetalhe] = useState<DetalheErro | null>(null);
  const [falhou, setFalhou] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    lerDetalheErro(erro, controller.signal)
      .then(setDetalhe)
      .catch((e: unknown) => {
        if (!abortado(e)) setFalhou(true);
      });
    return () => controller.abort();
  }, [erro]);

  return (
    <ModalDialog open title={erro.titulo} description={`${NOME[erro.robo]} · ${formatarDataHora(erro.em)}`} onClose={onClose}>
      {falhou ? (
        <div className="alert alert-error" role="alert">
          Não foi possível carregar o detalhe.
        </div>
      ) : null}
      {!detalhe && !falhou ? (
        <p className="cad-sub" role="status">
          Carregando…
        </p>
      ) : null}
      {detalhe ? (
        <>
          <section className="robo-detalhe-bloco">
            <h3>O que aconteceu</h3>
            <p>{detalhe.o_que_aconteceu}</p>
          </section>
          <section className="robo-detalhe-bloco">
            <h3>Como corrigir</h3>
            <p>{detalhe.como_corrigir}</p>
          </section>
          <p className="cad-sub">
            Código: <span className="mono">{detalhe.codigo}</span>
            {detalhe.tentativas !== null ? ` · ${detalhe.tentativas} tentativas` : ''}
            {detalhe.par_id ? (
              <>
                {' '}
                · Par: <span className="mono">{detalhe.par_id}</span>
              </>
            ) : null}
          </p>
          {detalhe.seletores_falhos?.length ? (
            <p className="cad-sub">
              Seletores: <span className="mono">{detalhe.seletores_falhos.join(', ')}</span>
            </p>
          ) : null}
          {detalhe.diagnostico ? (
            <section className="robo-detalhe-bloco">
              <h3>O que a IA viu</h3>
              <p>
                <strong>{CAUSA[detalhe.diagnostico.causa] ?? detalhe.diagnostico.causa}</strong>
                {detalhe.passo ? ` · parou no passo ${detalhe.passo}` : ''} ·{' '}
                {percentual(detalhe.diagnostico.confianca)} de confiança
              </p>
              <p>{detalhe.diagnostico.explicacao_pt}</p>
              {detalhe.diagnostico.seletor_sugerido ? (
                <p className="cad-sub">
                  Seletor sugerido (não aplicado): <span className="mono">{detalhe.diagnostico.seletor_sugerido}</span>
                </p>
              ) : null}
            </section>
          ) : null}
        </>
      ) : null}
    </ModalDialog>
  );
}

function RobosConteudo() {
  const { user, clearSession } = useAuth();
  const { navigate } = useRouter();
  const gestor = user?.papel === 'gestor';
  const catalogo = useCatalogo();

  const [recarga, setRecarga] = useState(0);

  const [robo, setRobo] = useState<NomeRobo | ''>('');
  const [tipo, setTipo] = useState<TipoErro | ''>('');
  const [dias, setDias] = useState<7 | 30>(7);
  const [itens, setItens] = useState<ErroRobo[]>([]);
  const [proximo, setProximo] = useState<string | null>(null);
  const [resolvida, setResolvida] = useState<string | null>(null);
  const [erroErros, setErroErros] = useState(false);
  const [tentar, setTentar] = useState(0);
  const chaveErros = `${robo}|${tipo}|${dias}|${tentar}`;
  const carregandoErros = resolvida !== chaveErros;
  const [aberto, setAberto] = useState<ErroRobo | null>(null);

  const roboId = useId();
  const tipoId = useId();
  const diasId = useId();

  const onUnauthorized = useCallback(() => {
    clearSession();
    navigate('/entrar', { replace: true });
  }, [clearSession, navigate]);

  const { cartoes, erro: erroCartoes } = useRobos(onUnauthorized, recarga);

  useEffect(() => {
    const controller = new AbortController();
    listarErros({ robo: robo || undefined, tipo: tipo || undefined, dias }, controller.signal)
      .then((pagina) => {
        setItens(pagina.itens);
        setProximo(pagina.proximo);
        setErroErros(false);
        setResolvida(chaveErros);
      })
      .catch((error: unknown) => {
        if (abortado(error)) return;
        if (error instanceof ApiError && error.status === 401) return onUnauthorized();
        setErroErros(true);
        setResolvida(chaveErros);
      });
    return () => controller.abort();
  }, [robo, tipo, dias, tentar, chaveErros, onUnauthorized]);

  async function maisErros() {
    if (!proximo) return;
    try {
      const pagina = await listarErros({ robo: robo || undefined, tipo: tipo || undefined, dias, cursor: proximo });
      setItens((atual) => [...atual, ...pagina.itens]);
      setProximo(pagina.proximo);
    } catch {
      setErroErros(true);
    }
  }

  return (
    <AppShell sectionTitle="Saúde dos robôs" wide>
      <div className="page-header">
        <div>
          <h1 className="page-title">Saúde dos robôs</h1>
          <p className="page-desc">
            Estado, execuções e erros dos robôs.{gestor ? '' : ' Visão somente leitura.'}
          </p>
        </div>
      </div>

      {erroCartoes ? (
        <div className="alert alert-error" role="alert">
          Não foi possível carregar os robôs.{' '}
          <button type="button" className="btn btn-secondary btn-sm" onClick={() => setRecarga((n) => n + 1)}>
            Tentar de novo
          </button>
        </div>
      ) : cartoes === null ? (
        <div className="skeleton-stack" role="status" aria-label="Carregando robôs">
          <div className="skeleton-block" style={{ height: 152 }} />
          <div className="skeleton-kpis">
            <div className="skeleton-block" style={{ height: 180 }} />
            <div className="skeleton-block" style={{ height: 180 }} />
            <div className="skeleton-block" style={{ height: 180 }} />
          </div>
        </div>
      ) : (
        <>
          <SaudeFrotaHero cartoes={cartoes} />
          <section className="robo-grid" aria-label="Robôs">
            {cartoes.map((c) => (
              <CartaoRobo
                key={c.robo}
                cartao={c}
                gestor={gestor}
                catalogo={catalogo}
                recarga={recarga}
                onFeito={() => setRecarga((n) => n + 1)}
                onUnauthorized={onUnauthorized}
              />
            ))}
          </section>
        </>
      )}

      {gestor ? <SeletoresPropostos /> : null}

      <h2 className="robo-secao-titulo">Erros recentes</h2>
      <section className="cad-filtros" aria-label="Filtros de erros">
        <div className="cad-filtro">
          <label htmlFor={roboId} className="cad-filtro-label">
            Robô
          </label>
          <select id={roboId} className="select filter-select" value={robo} onChange={(e) => setRobo(e.target.value as NomeRobo | '')}>
            <option value="">Todos</option>
            {(Object.keys(NOME) as NomeRobo[]).map((r) => (
              <option key={r} value={r}>
                {NOME[r]}
              </option>
            ))}
          </select>
        </div>
        <div className="cad-filtro">
          <label htmlFor={tipoId} className="cad-filtro-label">
            Tipo
          </label>
          <select id={tipoId} className="select filter-select" value={tipo} onChange={(e) => setTipo(e.target.value as TipoErro | '')}>
            <option value="">Todos</option>
            {(Object.keys(TIPO) as TipoErro[]).map((t) => (
              <option key={t} value={t}>
                {TIPO[t]}
              </option>
            ))}
          </select>
        </div>
        <div className="cad-filtro">
          <label htmlFor={diasId} className="cad-filtro-label">
            Período
          </label>
          <select id={diasId} className="select filter-select" value={dias} onChange={(e) => setDias(Number(e.target.value) as 7 | 30)}>
            <option value={7}>Últimos 7 dias</option>
            <option value={30}>Últimos 30 dias</option>
          </select>
        </div>
      </section>

      {erroErros ? (
        <div className="alert alert-error" role="alert">
          Não foi possível carregar os erros.{' '}
          <button type="button" className="btn btn-secondary btn-sm" onClick={() => setTentar((n) => n + 1)}>
            Tentar de novo
          </button>
        </div>
      ) : carregandoErros ? (
        <div className="skeleton-stack" role="status" aria-label="Carregando erros">
          <div className="skeleton-block" style={{ height: 40 }} />
          <div className="skeleton-block" style={{ height: 40 }} />
        </div>
      ) : itens.length === 0 ? (
        <p className="cad-sub" role="status">
          Nenhum erro nos últimos {dias} dias.
        </p>
      ) : (
        <div className="table-scroll">
          <table className="data-table">
            <caption className="sr-only">Erros recentes dos robôs</caption>
            <thead>
              <tr>
                <th scope="col">Quando</th>
                <th scope="col">Robô</th>
                <th scope="col">Tipo</th>
                <th scope="col">Erro</th>
              </tr>
            </thead>
            <tbody>
              {itens.map((e) => (
                <tr key={`${e.origem}-${e.id}`}>
                  <td>{formatarDataHora(e.em)}</td>
                  <td>{NOME[e.robo]}</td>
                  <td>{TIPO[e.tipo]}</td>
                  <td>
                    <button type="button" className="btn btn-link" onClick={() => setAberto(e)}>
                      {e.titulo} <span className="mono">({e.codigo})</span>
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {proximo ? (
            <div className="pagination-bar">
              <button type="button" className="btn btn-secondary btn-sm" onClick={() => void maisErros()}>
                Carregar mais
              </button>
            </div>
          ) : null}
        </div>
      )}

      {aberto ? <DetalheDialog erro={aberto} onClose={() => setAberto(null)} /> : null}
    </AppShell>
  );
}

export function RobosPage() {
  useDocumentTitle('Saúde dos robôs');
  const { user } = useAuth();
  if (!podeGerirCarteira(user?.papel)) {
    return (
      <AppShell sectionTitle="Acesso restrito">
        <section className="surface-card">
          <h1 className="page-title">Acesso restrito</h1>
          <p className="surface-card-desc">403 — Esta área é exclusiva para gestor e administrativo.</p>
          <Link to="/" className="btn btn-secondary">
            Voltar ao início
          </Link>
        </section>
      </AppShell>
    );
  }
  return <RobosConteudo />;
}
