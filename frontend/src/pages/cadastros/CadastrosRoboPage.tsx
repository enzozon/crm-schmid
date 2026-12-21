import { useCallback, useEffect, useState } from 'react';
import { ApiError } from '../../api/client';
import { useAuth } from '../../auth/AuthContext';
import { AppShell } from '../../components/AppShell';
import { CadastrosSubnav } from '../../components/cadastros/status';
import '../../components/cadastros/cadastros.css';
import './acompanhamento.css';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';
import { Link, useRouter } from '../../router';
import { formatarCnpj, formatarDataHora } from '../../utils/documentos';
import { useCatalogo } from '../robos/api';
import { listarEnviosRobo, type EnviosRobo, type FiltrosEnvios } from './api';
import { motivoTexto, SITUACAO_ENVIO } from './RoboExcelsior';

// #109: cadastros que o robô enviou à seguradora depois da confirmação do gestor.
const PAPEIS_ROBO = new Set(['gestor', 'administrativo']);
export const ATUALIZAR_MS = 30_000;
const RECONCILIAR_PADRAO = 'Consulte o cadastro na seguradora e reconcilie o envio na ficha do pedido.';

const CONTADORES: { chave: keyof EnviosRobo['contadores']; label: string; alerta?: boolean }[] = [
  { chave: 'na_fila', label: 'Na fila' },
  { chave: 'enviando', label: 'Enviando' },
  { chave: 'concluidos', label: 'Concluídos com protocolo' },
  { chave: 'indeterminados', label: 'Indeterminados', alerta: true },
  { chave: 'em_revisao', label: 'Em revisão' },
];

type Estado = { chave: string; dados: EnviosRobo | null; erro: boolean };

export function CadastrosRoboPage() {
  useDocumentTitle('Cadastros feitos pelo robô');
  const { user, clearSession } = useAuth();
  const { navigate } = useRouter();
  const permitido = PAPEIS_ROBO.has(user?.papel ?? '');
  const catalogo = useCatalogo();
  const [filtros, setFiltros] = useState<FiltrosEnvios>({});
  const [versao, setVersao] = useState(0);
  const [estado, setEstado] = useState<Estado | null>(null);
  const [carregandoMais, setCarregandoMais] = useState(false);

  const onUnauthorized = useCallback(() => {
    clearSession();
    navigate('/entrar', { replace: true });
  }, [clearSession, navigate]);

  const chaveFiltros = JSON.stringify(filtros);
  const chave = `${chaveFiltros}|${versao}`;
  useEffect(() => {
    if (!permitido) return;
    const controle = new AbortController();
    listarEnviosRobo(filtros, undefined, controle.signal)
      .then((dados) => !controle.signal.aborted && setEstado({ chave, dados, erro: false }))
      .catch((erro: unknown) => {
        if (controle.signal.aborted) return;
        if (erro instanceof ApiError && erro.status === 401) onUnauthorized();
        else setEstado({ chave, dados: null, erro: true });
      });
    return () => controle.abort();
  }, [filtros, chave, permitido, onUnauthorized]);

  const contadores = estado?.dados?.contadores;
  const emAndamento = Boolean(contadores && contadores.na_fila + contadores.enviando > 0);
  // atualiza a primeira página enquanto houver envio na fila ou em andamento
  useEffect(() => {
    if (!emAndamento) return;
    const timer = window.setInterval(() => setVersao((v) => v + 1), ATUALIZAR_MS);
    return () => window.clearInterval(timer);
  }, [emAndamento]);

  const carregarMais = async () => {
    const atual = estado?.dados;
    if (!atual?.proximo) return;
    setCarregandoMais(true);
    try {
      const mais = await listarEnviosRobo(filtros, atual.proximo);
      setEstado((e) => e && e.dados && {
        ...e, dados: { ...mais, itens: [...e.dados.itens, ...mais.itens], contadores: e.dados.contadores },
      });
    } catch (erro) {
      if (erro instanceof ApiError && erro.status === 401) onUnauthorized();
    } finally {
      setCarregandoMais(false);
    }
  };

  const titulo = <h1 className="page-title">Cadastros feitos pelo robô</h1>;
  if (!permitido) {
    return (
      <AppShell sectionTitle="Cadastros" wide>
        <div className="acomp-pagina">
          {titulo}
          <p role="alert">Você não tem acesso a esta área.</p>
        </div>
      </AppShell>
    );
  }

  // a primeira carga (ou troca de filtro) mostra "Carregando"; a atualização automática não pisca a tela
  const carregando = !estado || !estado.chave.startsWith(`${chaveFiltros}|`);
  const itens = estado?.dados?.itens ?? [];
  const filtrar = (mudanca: Partial<FiltrosEnvios>) => setFiltros((atual) => ({ ...atual, ...mudanca }));

  return (
    <AppShell sectionTitle="Cadastros" wide>
      <div className="acomp-pagina">
        <header className="acomp-cabecalho">
          {titulo}
          <p className="page-desc">Envios à seguradora confirmados pelo gestor e feitos pelo robô.</p>
        </header>
        <CadastrosSubnav />
        {contadores && (
          <section className="acomp-kpis" style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(160px, 1fr))' }}
            aria-label="Contadores dos envios">
            {CONTADORES.map(({ chave: c, label, alerta }) => (
              <article className="acomp-kpi" key={c}>
                <div className="acomp-kpi-head">
                  <h2 className="acomp-kpi-label">{label}</h2>
                  {alerta && contadores[c] > 0 && <span className="acomp-kpi-tag acomp-kpi-tag-erro">reconciliar</span>}
                </div>
                <div className="acomp-kpi-main">
                  <span className="acomp-kpi-value">{contadores[c]}</span>
                </div>
              </article>
            ))}
          </section>
        )}
        <section className="acomp-controles" aria-label="Filtros dos envios">
          <div className="acomp-filtros">
            <div className="acomp-campo">
              <label className="acomp-rotulo" htmlFor="robo-situacao">Situação</label>
              <select id="robo-situacao" className="select" value={filtros.situacao ?? ''}
                onChange={(e) => filtrar({ situacao: (e.target.value || undefined) as FiltrosEnvios['situacao'] })}>
                <option value="">Todas</option>
                {Object.entries(SITUACAO_ENVIO).map(([s, { label }]) => <option key={s} value={s}>{label}</option>)}
              </select>
            </div>
            <div className="acomp-campo">
              <label className="acomp-rotulo" htmlFor="robo-de">De</label>
              <input id="robo-de" className="input" type="date" value={filtros.de ?? ''}
                onChange={(e) => filtrar({ de: e.target.value || undefined })} />
            </div>
            <div className="acomp-campo">
              <label className="acomp-rotulo" htmlFor="robo-ate">Até</label>
              <input id="robo-ate" className="input" type="date" value={filtros.ate ?? ''}
                onChange={(e) => filtrar({ ate: e.target.value || undefined })} />
            </div>
            {emAndamento && <div className="acomp-resumo" role="status">Envio em andamento: atualiza a cada 30 s.</div>}
          </div>
        </section>
        {carregando ? <p role="status">Carregando envios…</p> : estado?.erro ? (
          <div role="alert">
            <p>Não foi possível carregar os envios.</p>
            <button type="button" className="btn btn-secondary" onClick={() => setVersao((v) => v + 1)}>Tentar novamente</button>
          </div>
        ) : itens.length === 0 ? (
          <p className="acomp-vazio">Nenhum envio do robô encontrado.</p>
        ) : (
          <div className="table-scroll">
            <table className="data-table cad-tabela">
              <thead>
                <tr>
                  <th scope="col">Corretora</th><th scope="col">Seguradora</th><th scope="col">Situação</th>
                  <th scope="col">Confirmado por</th><th scope="col">Clique</th><th scope="col">Protocolo</th>
                  <th scope="col">Reconciliado</th>
                </tr>
              </thead>
              <tbody>
                {itens.map((item) => {
                  const situacao = SITUACAO_ENVIO[item.situacao];
                  const pendente = !item.reconciliada_em &&
                    (item.situacao === 'envio_indeterminado' || item.situacao === 'faltam_documentos');
                  return (
                    <tr key={item.id} className={pendente ? 'robo-indeterminado' : undefined}>
                      <td>
                        <Link to={`/cadastros/pedidos/${encodeURIComponent(item.pedido_id)}`}>{item.razao_social}</Link>
                        <div>{formatarCnpj(item.cnpj)}</div>
                      </td>
                      <td>{item.seguradora}</td>
                      <td>
                        <span className={situacao.cls}>{situacao.label}</span>
                        {item.motivo && <div>{motivoTexto(catalogo, item.motivo)}</div>}
                        {pendente && (
                          <div role="note"><strong>Precisa reconciliar:</strong>{' '}
                            {(item.motivo && catalogo[item.motivo]?.como_corrigir) || RECONCILIAR_PADRAO}</div>
                        )}
                      </td>
                      <td>{item.aprovada_por_nome ?? '—'}<div>{formatarDataHora(item.aprovada_em)}</div></td>
                      <td>{item.intencao_clique_em ? formatarDataHora(item.intencao_clique_em) : '—'}</td>
                      <td>{item.protocolo_seguradora ?? '—'}</td>
                      <td>{item.reconciliada_em ? formatarDataHora(item.reconciliada_em) : '—'}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
        {!carregando && estado?.dados?.proximo && (
          <nav className="acomp-paginacao" aria-label="Paginação dos envios">
            <button className="btn btn-secondary btn-sm" type="button" disabled={carregandoMais}
              onClick={() => void carregarMais()}>{carregandoMais ? 'Carregando…' : 'Carregar mais'}</button>
          </nav>
        )}
      </div>
    </AppShell>
  );
}
