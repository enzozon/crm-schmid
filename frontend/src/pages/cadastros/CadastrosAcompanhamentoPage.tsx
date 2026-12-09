import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { ApiError } from '../../api/client';
import { useAuth } from '../../auth/AuthContext';
import { AppShell } from '../../components/AppShell';
import { ModalDialog } from '../../components/ModalDialog';
import { MOTIVOS_RECUSA, MudarStatusDialog } from '../../components/cadastros/dialogos';
import {
  CadastrosSubnav, STATUS_LABEL, STATUS_ORDEM, StatusBadge, TRANSICOES,
} from '../../components/cadastros/status';
import '../../components/cadastros/cadastros.css';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';
import { Link, useRouter } from '../../router';
import { formatarDataHora } from '../../utils/documentos';
import { obterMarcaSeguradora } from '../../utils/seguradoras';
import {
  lerDashboardCadastro, listarAcompanhamento, obterPedido, POR_PAGINA,
  type Acompanhamento, type CelulaAcompanhamento, type DashboardCadastro,
  type FiltrosAcompanhamento, type LinhaAcompanhamento, type ParDetalhado, type StatusPar,
} from './api';
import { RoboExcelsior } from './RoboExcelsior';

const DIAS_PARADO = 30;
const STATUS_CURTO: Record<StatusPar, string> = {
  pendente: 'Pend.', solicitado: 'Solic.', documentacao_incompleta: 'Doc.',
  em_analise: 'Análise', pronto_para_envio: 'Pronto', enviado: 'Envio',
  envio_indeterminado: 'Indet.', concluido: 'Concl.', recusado: 'Rec.', cancelado: 'Canc.',
};
const FINAIS: readonly StatusPar[] = ['concluido', 'recusado', 'cancelado'];
const NUMERO = new Intl.NumberFormat('pt-BR', { maximumFractionDigits: 1 });
const PERCENTUAL = new Intl.NumberFormat('pt-BR', { style: 'percent', maximumFractionDigits: 1 });
const DATA_BRASIL = new Intl.DateTimeFormat('sv-SE', { timeZone: 'America/Sao_Paulo' });

function ultimosDias(dias: number) {
  const ate = DATA_BRASIL.format(new Date());
  const inicio = new Date(`${ate}T00:00:00Z`);
  inicio.setUTCDate(inicio.getUTCDate() - dias + 1);
  return { desde: inicio.toISOString().slice(0, 10), ate };
}

function estaParado(celula: CelulaAcompanhamento, dias: number) {
  return !FINAIS.includes(celula.status) && celula.dias_no_status >= dias;
}

function Indicadores({ dados, filtrarParados }: {
  dados: DashboardCadastro;
  filtrarParados: () => void;
}) {
  const { funil_portal: funil, pedidos, tempo_ate_envio, parados, corretoras_sem_producao, motivos_recusa } = dados;
  const taxa = funil.taxas.envio_sobre_landing;
  const mediana = tempo_ate_envio.geral.mediana_horas;
  const p90 = tempo_ate_envio.geral.p90_horas;
  const motivos = Object.entries(motivos_recusa.reduce<Record<string, number>>((totais, item) => {
    totais[item.motivo] = (totais[item.motivo] ?? 0) + item.total;
    return totais;
  }, {})).sort((a, b) => b[1] - a[1]);

  return (
    <section className="acomp-indicadores" aria-label="Indicadores de cadastro">
      <article className="surface-card">
        <h2>Funil do portal</h2>
        <strong>{taxa == null ? '—' : PERCENTUAL.format(taxa)}</strong>
        <small>{funil.totais.abriu_landing} visitas · {funil.totais.comecou_cadastro} inícios · {funil.totais.enviou_cadastro} envios</small>
      </article>
      <article className="surface-card">
        <h2>Pedidos novos</h2><strong>{pedidos.novos}</strong>
        <small>{pedidos.duplicados} duplicados</small>
      </article>
      <article className="surface-card">
        <h2>Tempo até envio</h2><strong>{mediana == null ? '—' : `${NUMERO.format(mediana)} h`}</strong>
        <small>Mediana · P90 {p90 == null ? '—' : `${NUMERO.format(p90)} h`}</small>
      </article>
      <article className="surface-card">
        <h2>Parados há mais de 30 dias</h2><strong>{parados.total}</strong>
        <button type="button" className="btn btn-ghost btn-sm" onClick={filtrarParados}>Filtrar parados</button>
      </article>
      <article className="surface-card">
        <h2>Sem produção em 30 dias</h2><strong>{corretoras_sem_producao.total}</strong>
        <small>Corretoras</small>
      </article>
      <article className="surface-card">
        <h2>Recusas</h2><strong>{motivos.reduce((total, [, valor]) => total + valor, 0)}</strong>
        {motivos.slice(0, 2).map(([motivo, total]) => (
          <small key={motivo}>{rotuloMotivo(motivo)} · {total}</small>
        ))}
      </article>
    </section>
  );
}

function rotuloMotivo(motivo: string) {
  return MOTIVOS_RECUSA[motivo as keyof typeof MOTIVOS_RECUSA] ?? 'Motivo não informado';
}

type Selecao = { linha: LinhaAcompanhamento; seguradora: string; celula: CelulaAcompanhamento };

function PainelPar({ selecao, podeEditar, fechar, onUnauthorized, atualizar }: {
  selecao: Selecao;
  podeEditar: boolean;
  fechar: () => void;
  onUnauthorized: () => void;
  atualizar: () => void;
}) {
  const { linha, seguradora, celula } = selecao;
  const [par, setPar] = useState<ParDetalhado | null>(null);
  const [falhou, setFalhou] = useState(false);
  const [editar, setEditar] = useState(false);
  const [versao, setVersao] = useState(0);
  const recarregar = () => {
    setVersao((valor) => valor + 1);
    atualizar();
  };

  useEffect(() => {
    const controle = new AbortController();
    obterPedido(linha.pedido_id, controle.signal)
      .then((pedido) => {
        if (controle.signal.aborted) return;
        const detalhe = pedido.pares.find((item) => item.id === celula.par_id);
        setPar(detalhe ?? null);
        setFalhou(!detalhe);
      })
      .catch((erro: unknown) => {
        if (controle.signal.aborted) return;
        if (erro instanceof ApiError && erro.status === 401) onUnauthorized();
        else setFalhou(true);
      });
    return () => controle.abort();
  }, [linha.pedido_id, celula.par_id, onUnauthorized, versao]);

  const marca = obterMarcaSeguradora(seguradora);
  const status = par?.status ?? celula.status;
  return (
    <ModalDialog open size="drawer" title={marca.nome} description={linha.razao_social} onClose={fechar}
      footer={<Link className="btn btn-secondary" to={`/cadastros/pedidos/${linha.pedido_id}`}>Abrir pedido</Link>}
    >
      <div className="acomp-par-status">
        <StatusBadge status={status} />
        {podeEditar && par && TRANSICOES[status].length > 0 && (
          <button className="btn btn-secondary btn-sm" type="button" onClick={() => setEditar(true)}>Mudar status</button>
        )}
      </div>
      {falhou ? <p role="alert">Não foi possível carregar o par.</p> : !par && <p role="status">Carregando histórico…</p>}
      {par && (
        <>
          {par.status === 'recusado' && (
            <div>
              <h3>Motivo da recusa</h3>
              <p>{rotuloMotivo(par.motivo_recusa ?? '')}{par.motivo_recusa_texto && ` · ${par.motivo_recusa_texto}`}</p>
            </div>
          )}
          {podeEditar && seguradora === 'excelsior' && (
            <RoboExcelsior parId={par.id} status={status} onUnauthorized={onUnauthorized} onRecarregar={recarregar} />
          )}
          <h3>Histórico</h3>
          {par.historico.length === 0 ? <p>Nenhum registro no histórico.</p> : (
            <ol className="cad-historico" aria-label="Histórico do par">
              {par.historico.slice().reverse().map((item) => (
                <li key={item.id}>
                  <span>{item.de && `${STATUS_LABEL[item.de]} → `}<strong>{STATUS_LABEL[item.para]}</strong></span>
                  <span className="cad-hist-quando">{formatarDataHora(item.criado_em)}</span>
                  {item.observacao && <span className="cad-hist-obs">{item.observacao}</span>}
                </li>
              ))}
            </ol>
          )}
          {editar && TRANSICOES[status].length > 0 && (
            <MudarStatusDialog par={par} seguradoraNome={marca.nome} onClose={() => setEditar(false)}
              onUnauthorized={onUnauthorized} onRecarregar={recarregar} />
          )}
        </>
      )}
    </ModalDialog>
  );
}

function Matriz({ dados, filtros, selecionar }: {
  dados: Acompanhamento;
  filtros: FiltrosAcompanhamento;
  selecionar: (selecao: Selecao) => void;
}) {
  return (
    <div className="acomp-matriz surface-card">
      <table aria-label="Matriz por corretora e seguradora">
        <thead>
          <tr>
            <th scope="col">Corretora</th>
            <th scope="col">Progresso</th>
            {dados.seguradoras.map((codigo) => {
              const marca = obterMarcaSeguradora(codigo);
              return <th key={codigo} scope="col" title={marca.nome} style={{ borderTopColor: marca.cor }}>{marca.nome}</th>;
            })}
          </tr>
        </thead>
        <tbody>
          {dados.itens.map((linha) => {
            const concluidos = Object.values(linha.pares).filter((par) => par.status === 'concluido').length;
            return (
              <tr key={linha.pedido_id}>
                <th scope="row">
                  <strong>{linha.razao_social}</strong>
                  <small>{linha.cnpj_mascarado}{linha.comercial && ` · ${linha.comercial}`}</small>
                </th>
                <td className="acomp-progresso">
                  <progress max={dados.seguradoras.length} value={concluidos} aria-label={`Cadastros concluídos de ${linha.razao_social}`} />
                  <span>{concluidos}/{dados.seguradoras.length}</span>
                </td>
                {dados.seguradoras.map((seguradora) => {
                  const celula = linha.pares[seguradora];
                  const marca = obterMarcaSeguradora(seguradora);
                  const destaque = celula && (!filtros.seguradora || filtros.seguradora === seguradora)
                    && (!filtros.status || filtros.status === celula.status)
                    && (!filtros.dias_parado || estaParado(celula, filtros.dias_parado));
                  return (
                    <td key={seguradora} className={celula ? 'acomp-celula' : 'acomp-celula acomp-sem-par'}>
                      {celula ? (
                        <button type="button" className={destaque ? 'acomp-par' : 'acomp-par acomp-par-secundario'}
                          aria-label={`${linha.razao_social} · ${marca.nome} · ${STATUS_LABEL[celula.status]}`}
                          title={STATUS_LABEL[celula.status]}
                          onClick={() => selecionar({ linha, seguradora, celula })}
                        >
                          <span className="acomp-chip-nome">{marca.nome}</span>
                          <StatusBadge status={celula.status} label={STATUS_CURTO[celula.status]} />
                          {estaParado(celula, filtros.dias_parado ?? DIAS_PARADO) && (
                            <span className="acomp-parado" title={`${celula.dias_no_status} dias no status`}>{celula.dias_no_status}d</span>
                          )}
                        </button>
                      ) : '—'}
                    </td>
                  );
                })}
              </tr>
            );
          })}
        </tbody>
        <tfoot>
          <tr>
            <th scope="row">Totais por seguradora<small>Concluídos / pares</small></th><td />
            {dados.seguradoras.map((codigo) => {
              const totais = dados.totais_por_seguradora.filter((item) => item.seguradora === codigo);
              const total = totais.reduce((soma, item) => soma + item.total, 0);
              const concluidos = totais.find((item) => item.status === 'concluido')?.total ?? 0;
              return <td key={codigo}><span className="acomp-chip-nome">{obterMarcaSeguradora(codigo).sigla} </span>{concluidos}/{total}</td>;
            })}
          </tr>
        </tfoot>
      </table>
    </div>
  );
}

export function CadastrosAcompanhamentoPage() {
  useDocumentTitle('Acompanhamento de cadastros');
  const { user, clearSession } = useAuth();
  const { navigate } = useRouter();
  const podeEditar = user?.papel === 'gestor' || user?.papel === 'administrativo';
  const [busca, setBusca] = useState('');
  const [filtros, setFiltros] = useState<FiltrosAcompanhamento>({ pagina: 1 });
  const [dados, setDados] = useState<Acompanhamento | null>(null);
  const [dashboard, setDashboard] = useState<DashboardCadastro | null>(null);
  const [erroDashboard, setErroDashboard] = useState(false);
  const [selecao, setSelecao] = useState<Selecao | null>(null);
  const [versao, setVersao] = useState(0);
  const [consulta, setConsulta] = useState<{ chave: string; erro: boolean } | null>(null);
  const chave = JSON.stringify([filtros, versao]);
  const carregando = consulta?.chave !== chave;
  const erro = !carregando && consulta?.erro;

  const onUnauthorized = useCallback(() => {
    clearSession();
    navigate('/entrar', { replace: true });
  }, [clearSession, navigate]);

  const filtrar = (mudanca: Partial<FiltrosAcompanhamento>) => setFiltros((atual) => ({ ...atual, ...mudanca, pagina: 1 }));
  const buscar = (evento: FormEvent<HTMLFormElement>) => {
    evento.preventDefault();
    filtrar({ q: busca.trim() });
  };

  useEffect(() => {
    const controle = new AbortController();
    listarAcompanhamento(filtros, controle.signal)
      .then((resultado) => {
        if (controle.signal.aborted) return;
        setDados(resultado);
        setConsulta({ chave, erro: false });
      })
      .catch((falha: unknown) => {
        if (controle.signal.aborted) return;
        if (falha instanceof ApiError && falha.status === 401) onUnauthorized();
        else setConsulta({ chave, erro: true });
      });
    return () => controle.abort();
  }, [chave, filtros, onUnauthorized]);

  const { desde, ate, seguradora } = filtros;
  useEffect(() => {
    if (!podeEditar) return;
    const controle = new AbortController();
    lerDashboardCadastro({ desde, ate, seguradora }, controle.signal)
      .then((resultado) => {
        if (controle.signal.aborted) return;
        setDashboard(resultado);
        setErroDashboard(false);
      })
      .catch((falha: unknown) => {
        if (controle.signal.aborted) return;
        if (falha instanceof ApiError && falha.status === 401) onUnauthorized();
        else {
          setDashboard(null);
          setErroDashboard(true);
        }
      });
    return () => controle.abort();
  }, [desde, ate, seguradora, versao, podeEditar, onUnauthorized]);

  const paginaFinal = Math.max(1, Math.ceil((dados?.total ?? 0) / POR_PAGINA));

  return (
    <AppShell sectionTitle="Cadastros" wide>
      <div className="acomp-pagina">
        <h1 className="page-title">Acompanhamento de cadastros</h1>
        <CadastrosSubnav />
        {podeEditar && dashboard && <Indicadores dados={dashboard} filtrarParados={() => filtrar({ dias_parado: DIAS_PARADO })} />}
        {podeEditar && erroDashboard && <p role="status">Indicadores indisponíveis para este período.</p>}
        <section className="surface-card acomp-controles" aria-label="Filtros e legenda">
          <div className="acomp-filtros">
            <form onSubmit={buscar} className="acomp-busca">
              <label className="cad-filtro-label" htmlFor="acomp-busca">Corretora ou CNPJ</label>
              <div>
                <input className="input" id="acomp-busca" type="search" value={busca} maxLength={200}
                  onChange={(e) => setBusca(e.target.value)} />
                <button className="btn btn-secondary" type="submit">Buscar</button>
              </div>
            </form>
            <label className="cad-filtro-label">Seguradora
              <select className="select" value={seguradora ?? ''} onChange={(e) => filtrar({ seguradora: e.target.value || undefined })}>
                <option value="">Todas</option>
                {dados?.seguradoras.map((codigo) => <option key={codigo} value={codigo}>{obterMarcaSeguradora(codigo).nome}</option>)}
              </select>
            </label>
            <label className="cad-filtro-label">Status do par
              <select className="select" value={filtros.status ?? ''} onChange={(e) => filtrar({ status: (e.target.value || undefined) as StatusPar | undefined })}>
                <option value="">Todos</option>
                {STATUS_ORDEM.map((status) => <option key={status} value={status}>{STATUS_LABEL[status]}</option>)}
              </select>
            </label>
            {podeEditar && (
              <label className="cad-filtro-label">Comercial
                <select className="select" value={filtros.comercial ?? ''} onChange={(e) => filtrar({ comercial: e.target.value || undefined })}>
                  <option value="">Todos</option>
                  {dados?.comerciais.map((comercial) => <option value={comercial.id} key={comercial.id}>{comercial.nome}</option>)}
                </select>
              </label>
            )}
            <label className="cad-filtro-label">Desde
              <input className="input" type="date" value={desde ?? ''} max={ate} onChange={(e) => filtrar({ desde: e.target.value || undefined })} />
            </label>
            <label className="cad-filtro-label">Até
              <input className="input" type="date" value={ate ?? ''} min={desde} onChange={(e) => filtrar({ ate: e.target.value || undefined })} />
            </label>
            <label className="cad-filtro-label">Dias parado
              <input className="input" type="number" min={1} max={3650} placeholder="Todos" value={filtros.dias_parado ?? ''}
                onChange={(e) => {
                  if (e.target.validity.valid) filtrar({ dias_parado: e.target.valueAsNumber || undefined });
                }} />
            </label>
            {(busca || Object.entries(filtros).some(([campo, valor]) => campo !== 'pagina' && valor)) && (
              <button type="button" className="btn btn-ghost" onClick={() => {
                setBusca('');
                setFiltros({ pagina: 1 });
              }}>Limpar filtros</button>
            )}
          </div>
          <div className="acomp-periodos" role="group" aria-label="Atalhos de período">
            {[30, 90, 180, 365].map((dias) => {
              const periodo = ultimosDias(dias);
              return <button type="button" key={dias} className="btn btn-secondary btn-sm"
                aria-pressed={desde === periodo.desde && ate === periodo.ate}
                onClick={() => filtrar(periodo)}>{dias} dias</button>;
            })}
          </div>
          {dados && (
            <div className="acomp-legenda" aria-label="Legenda de status">
              {STATUS_ORDEM.map((status) => (
                <button key={status} type="button" aria-pressed={filtros.status === status}
                  onClick={() => filtrar({ status: filtros.status === status ? undefined : status })}>
                  <StatusBadge status={status} />
                  <span>{dados.totais_por_seguradora.filter((item) => item.status === status).reduce((soma, item) => soma + item.total, 0)}</span>
                </button>
              ))}
            </div>
          )}
        </section>
        {carregando ? <p role="status">Carregando acompanhamento…</p> : erro ? (
          <div role="alert">
            <p>Não foi possível carregar o acompanhamento.</p>
            <button type="button" className="btn btn-secondary" onClick={() => setVersao(versao + 1)}>Tentar novamente</button>
          </div>
        ) : dados && (
          <>
            {dados.itens.length ? <Matriz dados={dados} filtros={filtros} selecionar={setSelecao} /> : <p>Nenhum cadastro encontrado.</p>}
            {paginaFinal > 1 && (
              <nav className="acomp-paginacao" aria-label="Paginação do acompanhamento">
                <button className="btn btn-secondary btn-sm" disabled={filtros.pagina <= 1} type="button"
                  onClick={() => setFiltros({ ...filtros, pagina: filtros.pagina - 1 })}>Anterior</button>
                <span>Página {filtros.pagina} de {paginaFinal}</span>
                <button className="btn btn-secondary btn-sm" disabled={filtros.pagina >= paginaFinal} type="button"
                  onClick={() => setFiltros({ ...filtros, pagina: filtros.pagina + 1 })}>Próxima</button>
              </nav>
            )}
          </>
        )}
      </div>
      {selecao && (
        <PainelPar key={selecao.celula.par_id} selecao={selecao} podeEditar={podeEditar}
          onUnauthorized={onUnauthorized} fechar={() => setSelecao(null)}
          atualizar={() => setVersao((valor) => valor + 1)} />
      )}
    </AppShell>
  );
}
