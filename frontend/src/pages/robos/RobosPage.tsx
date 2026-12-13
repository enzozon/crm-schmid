import { useCallback, useEffect, useId, useState } from 'react';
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
  listarRobos,
  listarSeletoresPropostos,
  useCatalogo,
  type Cartao,
  type Catalogo,
  type DetalheErro,
  type ErroRobo,
  type NomeRobo,
  type SeletorProposto,
  type TipoErro,
} from './api';
import './robos.css';

const NOME: Record<NomeRobo, string> = {
  excelsior: 'Excelsior',
  canario: 'Canário da Excelsior',
  bradesco: 'Bradesco',
  backup: 'Backup',
  mapfre: 'MAPFRE',
  suhai: 'Suhai',
  bradesco_cadastro: 'Bradesco (cadastro)',
};

const ESTADO: Record<Cartao['estado'], { label: string; cls: string }> = {
  no_ar: { label: 'No ar', cls: 'badge badge-success' },
  com_erro: { label: 'Com erro', cls: 'badge badge-error' },
  parado: { label: 'Parado', cls: 'badge badge-warn' },
  sem_dados: { label: 'Sem dados', cls: 'badge badge-neutral' },
};

const TIPO: Record<TipoErro, string> = { tecnico: 'Falha técnica', dado: 'Dado do pedido', bloqueio: 'Bloqueio' };

const HORA = new Intl.DateTimeFormat('pt-BR', { hour: '2-digit', minute: '2-digit' });

function abortado(error: unknown): boolean {
  return error instanceof DOMException && error.name === 'AbortError';
}

export function haQuanto(iso: string, agora = Date.now()): string {
  const min = Math.max(0, Math.round((agora - new Date(iso).getTime()) / 60000));
  if (min < 1) return 'há menos de 1 min';
  if (min < 60) return `há ${min} min`;
  if (min < 1440) return `há ${Math.floor(min / 60)} h`;
  return `há ${Math.floor(min / 1440)} d`;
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

function CartaoRobo({
  cartao,
  gestor,
  catalogo,
  onFeito,
  onUnauthorized,
}: {
  cartao: Cartao;
  gestor: boolean;
  catalogo: Catalogo;
  onFeito: () => void;
  onUnauthorized: () => void;
}) {
  const [dialogo, setDialogo] = useState(false);
  const [enviando, setEnviando] = useState(false);
  const [erro, setErro] = useState<string | null>(null);
  const nome = NOME[cartao.robo];
  const estado = ESTADO[cartao.estado];
  const mostraTaxas = cartao.robo !== 'backup';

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
        <h2>{nome}</h2>
        <span className={estado.cls}>{estado.label}</span>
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
      {gestor && cartao.acionavel ? (
        <div className="cad-acoes-form">
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            disabled={cartao.pedido_pendente}
            onClick={() => setDialogo(true)}
          >
            {cartao.pedido_pendente ? 'Pedido na fila' : 'Acionar agora'}
          </button>
        </div>
      ) : null}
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

  const [cartoes, setCartoes] = useState<Cartao[] | null>(null);
  const [erroCartoes, setErroCartoes] = useState(false);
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

  useEffect(() => {
    const controller = new AbortController();
    listarRobos(controller.signal)
      .then((lista) => {
        setCartoes(lista);
        setErroCartoes(false);
      })
      .catch((error: unknown) => {
        if (abortado(error)) return;
        if (error instanceof ApiError && error.status === 401) return onUnauthorized();
        setErroCartoes(true);
      });
    return () => controller.abort();
  }, [recarga, onUnauthorized]);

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
        <div className="skeleton-kpis" role="status" aria-label="Carregando robôs">
          <div className="skeleton-block" style={{ height: 180 }} />
          <div className="skeleton-block" style={{ height: 180 }} />
          <div className="skeleton-block" style={{ height: 180 }} />
        </div>
      ) : (
        <section className="robo-grid" aria-label="Robôs">
          {cartoes.map((c) => (
            <CartaoRobo
              key={c.robo}
              cartao={c}
              gestor={gestor}
              catalogo={catalogo}
              onFeito={() => setRecarga((n) => n + 1)}
              onUnauthorized={onUnauthorized}
            />
          ))}
        </section>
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
