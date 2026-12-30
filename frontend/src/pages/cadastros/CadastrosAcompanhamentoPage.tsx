import { MotionConfig } from 'motion/react';
import { useCallback, useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react';
import { ApiError } from '../../api/client';
import { useAuth } from '../../auth/AuthContext';
import { AppShell } from '../../components/AppShell';
import { Decisoes } from '../../components/comum/Decisoes';
import { ModalDialog } from '../../components/ModalDialog';
import { IconSearch } from '../../components/Icons';
import { formatarCnpj } from '../../utils/documentos';
import { SeguradoraLogoBox } from '../../components/baseCorretores/SeguradoraHeader';
import { MOTIVOS_RECUSA, MudarStatusDialog } from '../../components/cadastros/dialogos';
import {
  CadastrosSubnav, STATUS_LABEL, StatusBadge, transicoes,
} from '../../components/cadastros/status';
import '../../components/cadastros/cadastros.css';
import './acompanhamento.css';
import './proposta.css';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';
import { Link, useRouter } from '../../router';
import { formatarDataHora } from '../../utils/documentos';
import { obterMarcaSeguradora } from '../../utils/seguradoras';
import {
  lerDashboardCadastro, listarAcompanhamento, obterPedido, POR_PAGINA,
  type Acompanhamento, type CelulaAcompanhamento, type DashboardCadastro,
  type FiltrosAcompanhamento, type GrupoStatus, type ItemJaCadastrado, type LinhaAcompanhamento,
  type ParDetalhado, type StatusPar,
} from './api';
import { RoboExcelsior } from './RoboExcelsior';

const DIAS_PARADO = 30;
const PERIODOS = [30, 90, 180, 365] as const;
const PERIODO_PADRAO = 90;
const FINAIS: readonly StatusPar[] = ['concluido', 'recusado', 'cancelado'];
const NUMERO = new Intl.NumberFormat('pt-BR', { minimumFractionDigits: 1, maximumFractionDigits: 1 });
const PERCENTUAL = new Intl.NumberFormat('pt-BR', { style: 'percent', maximumFractionDigits: 1 });
const DATA_BRASIL = new Intl.DateTimeFormat('sv-SE', { timeZone: 'America/Sao_Paulo' });

/** Os 10 status do par agrupados nas 6 categorias visuais do protótipo (+ vazio). */
type Grupo = GrupoStatus | 'vazio';
const GRUPO_DO_STATUS: Record<StatusPar, Grupo> = {
  pendente: 'pendente', solicitado: 'pendente', documentacao_incompleta: 'pendente',
  em_analise: 'em_analise', pronto_para_envio: 'em_analise',
  enviado: 'enviado', envio_indeterminado: 'enviado',
  concluido: 'concluido', recusado: 'recusado', cancelado: 'cancelado',
};
const GRUPOS: readonly Grupo[] = ['concluido', 'enviado', 'em_analise', 'pendente', 'recusado', 'cancelado', 'vazio'];
const svg = (largura: number, filhos: ReactNode) => (
  <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={largura} aria-hidden="true">{filhos}</svg>
);
const GRUPO_META: Record<Grupo, { label: string; curto: string; icone: ReactNode }> = {
  concluido: { label: 'Concluído', curto: 'OK', icone: svg(2.6, <polyline points="20 6 9 17 4 12" />) },
  enviado: { label: 'Enviado', curto: 'ENV', icone: svg(2.3, <><line x1="22" y1="2" x2="11" y2="13" /><polygon points="22 2 15 22 11 13 2 9 22 2" /></>) },
  em_analise: { label: 'Em análise', curto: 'ANÁ', icone: svg(2.3, <><circle cx="11" cy="11" r="7" /><line x1="21" y1="21" x2="16.65" y2="16.65" /></>) },
  pendente: { label: 'Pendente', curto: 'PEN', icone: svg(2.3, <><circle cx="12" cy="12" r="9" /><polyline points="12 7 12 12 15.5 14" /></>) },
  recusado: { label: 'Recusado', curto: 'REC', icone: svg(2.5, <><line x1="18" y1="6" x2="6" y2="18" /><line x1="6" y1="6" x2="18" y2="18" /></>) },
  cancelado: { label: 'Cancelado', curto: 'CAN', icone: svg(2.2, <><circle cx="12" cy="12" r="9" /><line x1="5.7" y1="5.7" x2="18.3" y2="18.3" /></>) },
  vazio: { label: 'Vazio', curto: '—', icone: svg(2, <line x1="6" y1="12" x2="18" y2="12" />) },
};

function ultimosDias(dias: number) {
  const ate = DATA_BRASIL.format(new Date());
  const inicio = new Date(`${ate}T00:00:00Z`);
  inicio.setUTCDate(inicio.getUTCDate() - dias + 1);
  return { desde: inicio.toISOString().slice(0, 10), ate };
}

function periodoAtivo(filtros: FiltrosAcompanhamento) {
  return PERIODOS.find((dias) => {
    const periodo = ultimosDias(dias);
    return filtros.desde === periodo.desde && filtros.ate === periodo.ate;
  });
}

function estaParado(celula: CelulaAcompanhamento, dias: number) {
  return !FINAIS.includes(celula.status) && celula.dias_no_status >= dias;
}

function horas(valor: number | null) {
  return valor == null ? '—' : `${NUMERO.format(valor)}h`;
}

function contar(linha: LinhaAcompanhamento) {
  let concluidos = 0;
  let ativos = 0;
  let recusados = 0;
  for (const celula of Object.values(linha.pares)) {
    if (celula.status === 'concluido') concluidos += 1;
    else if (celula.status === 'recusado') recusados += 1;
    else if (celula.status !== 'cancelado') ativos += 1;
  }
  return { concluidos, ativos, recusados };
}

function MiniBarra({ largura, cor }: { largura: number; cor?: string }) {
  return (
    <div className="acomp-mini-track">
      <span className="acomp-mini-fill" style={{ width: `${Math.round(largura * 100)}%`, background: cor }} />
    </div>
  );
}

function Indicadores({ dados, periodo, soParados, alternarParados }: {
  dados: DashboardCadastro;
  periodo: number | undefined;
  soParados: boolean;
  alternarParados: () => void;
}) {
  const { funil_portal: funil, pedidos, tempo_ate_envio, parados, corretoras_sem_producao, motivos_recusa } = dados;
  const [agora] = useState(() => Date.now());
  const { taxas, totais } = funil;
  const geral = tempo_ate_envio.geral;
  const pares = dados.por_status_seguradora.reduce((soma, item) => soma + item.total, 0);
  const maisAntigo = parados.itens.reduce<number | null>((menor, item) => {
    const instante = Date.parse(item.mais_antigo_em);
    return menor == null || instante < menor ? instante : menor;
  }, null);
  const diasMaisAntigo = maisAntigo == null ? null : Math.floor((agora - maisAntigo) / 86_400_000);
  const motivos = Object.entries(motivos_recusa.reduce<Record<string, number>>((totaisMotivo, item) => {
    totaisMotivo[item.motivo] = (totaisMotivo[item.motivo] ?? 0) + item.total;
    return totaisMotivo;
  }, {})).sort((a, b) => b[1] - a[1]);
  const totalRecusas = motivos.reduce((total, [, valor]) => total + valor, 0);
  const pct = (taxa: number | null) => (taxa == null ? '—' : PERCENTUAL.format(taxa));

  return (
    <section className="cad-indicadores" aria-label="Indicadores do dashboard de cadastro">
      <button type="button" className={`acomp-kpi acomp-kpi-interativo${soParados ? ' acomp-kpi-ativo' : ''}`}
        aria-pressed={soParados} onClick={alternarParados}>
        <span className="acomp-kpi-head">
          <span className="acomp-kpi-label">Parados</span>
          <span className={`acomp-kpi-tag${parados.total > 0 ? ' acomp-kpi-tag-alerta' : ''}`}>&gt; {parados.dias_limite}d</span>
        </span>
        <span className="acomp-kpi-main">
          <span className="acomp-kpi-value">{parados.total}</span>
          <span className="acomp-kpi-unit">{parados.total === 1 ? 'cadastro parado' : 'cadastros parados'}</span>
        </span>
        <span className="acomp-kpi-sub">
          {diasMaisAntigo == null ? 'Nenhum par acima do limite' : <>Mais antigo há <strong>{diasMaisAntigo} dias</strong></>}
        </span>
        <span className="cad-parados-acao">{soParados ? 'Ver todos' : 'Ver parados'}</span>
      </button>
      <details className="cad-recolhivel">
        <summary>Indicadores do período{periodo ? ` · ${periodo} dias` : ''}</summary>
        <div className="acomp-kpis">
          <article className="acomp-kpi">
            <div className="acomp-kpi-head">
              <h2 className="acomp-kpi-label">Funil portal</h2>
              <span className="acomp-kpi-tag">{periodo ? `${periodo}d` : 'período'}</span>
            </div>
            <div className="acomp-kpi-main">
              <span className="acomp-kpi-value">{pct(taxas.envio_sobre_landing)}</span>
              <span className="acomp-kpi-unit">envio / visita</span>
            </div>
            <div className="acomp-mini-bars">
              <div className="acomp-mini-row">
                <span>Visita → Início ({pct(taxas.inicio_sobre_landing)})</span>
                <strong>{totais.abriu_landing} → {totais.comecou_cadastro}</strong>
              </div>
              <MiniBarra largura={taxas.inicio_sobre_landing ?? 0} />
              <div className="acomp-mini-row">
                <span>Início → Envio ({pct(taxas.envio_sobre_inicio)})</span>
                <strong>{totais.enviou_cadastro} envios</strong>
              </div>
            </div>
          </article>
          <article className="acomp-kpi">
            <div className="acomp-kpi-head">
              <h2 className="acomp-kpi-label">Pedidos</h2>
              <span className="acomp-kpi-tag">{pedidos.total} total</span>
            </div>
            <div className="acomp-kpi-main">
              <span className="acomp-kpi-value">{pedidos.novos}</span>
              <span className="acomp-kpi-unit">novos</span>
            </div>
            <p className="acomp-kpi-sub">
              <strong>{pares}</strong> pares solicitados · <strong>{pedidos.duplicados}</strong> duplicado{pedidos.duplicados === 1 ? '' : 's'}
            </p>
          </article>
          <article className="acomp-kpi">
            <div className="acomp-kpi-head">
              <h2 className="acomp-kpi-label">Tempo até o envio</h2>
              <span className="acomp-kpi-tag">n={geral.amostra}</span>
            </div>
            <div className="acomp-kpi-main">
              <span className="acomp-kpi-value">{horas(geral.mediana_horas)}</span>
              <span className="acomp-kpi-unit">mediana</span>
            </div>
            <p className="acomp-kpi-sub">90% dos envios em até <strong>{horas(geral.p90_horas)}</strong></p>
          </article>
          <article className="acomp-kpi">
            <div className="acomp-kpi-head">
              <h2 className="acomp-kpi-label">Sem produção</h2>
              <span className="acomp-kpi-tag">{corretoras_sem_producao.dias_limite} dias</span>
            </div>
            <div className="acomp-kpi-main">
              <span className="acomp-kpi-value">{corretoras_sem_producao.total}</span>
              <span className="acomp-kpi-unit">corretoras</span>
            </div>
            <p className="acomp-kpi-sub">Cadastro concluído no Bradesco e 0 apólices em {corretoras_sem_producao.dias_limite}d</p>
          </article>
          <article className="acomp-kpi">
            <div className="acomp-kpi-head">
              <h2 className="acomp-kpi-label">Recusas</h2>
              <span className={`acomp-kpi-tag${totalRecusas > 0 ? ' acomp-kpi-tag-erro' : ''}`}>{totalRecusas} rec.</span>
            </div>
            <div className="acomp-mini-bars">
              {motivos.length === 0 ? <p className="acomp-kpi-sub">Nenhuma recusa no recorte atual.</p>
                : motivos.slice(0, 2).map(([motivo, total]) => (
                  <div key={motivo}>
                    <div className="acomp-mini-row">
                      <span className="acomp-mini-label" title={rotuloMotivo(motivo)}>{rotuloMotivo(motivo)}</span>
                      <strong>{total}</strong>
                    </div>
                    <MiniBarra largura={total / totalRecusas} cor="var(--st-recusado-fg)" />
                  </div>
                ))}
            </div>
          </article>
        </div>
      </details>
    </section>
  );
}

function rotuloMotivo(motivo: string) {
  if (motivo === 'outra_assessoria') return 'Outra assessoria';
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
        {podeEditar && par && transicoes({ status, seguradora }).length > 0 && (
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
            <RoboExcelsior
              parId={par.id}
              pedidoId={linha.pedido_id}
              status={status}
              onUnauthorized={onUnauthorized}
              onRecarregar={recarregar}
            />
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
          {editar && transicoes({ status, seguradora }).length > 0 && (
            <MudarStatusDialog par={par} seguradoraNome={marca.nome} onClose={() => setEditar(false)}
              onUnauthorized={onUnauthorized} onRecarregar={recarregar} />
          )}
        </>
      )}
    </ModalDialog>
  );
}

type Visao = {
  dados: Acompanhamento;
  filtros: FiltrosAcompanhamento;
  diasParado: number;
  selecao: Selecao | null;
  selecionar: (selecao: Selecao) => void;
};

type Robo = NonNullable<CelulaAcompanhamento['robo']>;
const PONTO: Record<Robo['situacao'], [string, string]> = {
  pendente: ['Na fila', 'cancelado'],
  rodando: ['Em execução', 'analise'],
  previa_pronta: ['Prévia pronta', 'concluido'],
  revisao_manual: ['Revisão manual', 'pendente'],
  erro: ['Erro', 'recusado'],
  enviado: ['Enviado', 'enviado'],
};

function rotuloRobo(robo: Robo) {
  return `Robô · ${PONTO[robo.situacao][0]}${robo.motivo ? ` · ${robo.motivo}` : ''}`;
}

function PontoRobo({ robo }: { robo: Robo }) {
  return <span className="acomp-ponto-robo" aria-hidden="true" title={rotuloRobo(robo)}
    style={{ backgroundColor: `var(--st-${PONTO[robo.situacao][1]}-fg)` }} />;
}

function rotuloCelula(linha: LinhaAcompanhamento, seguradora: string, celula: CelulaAcompanhamento, parado: boolean) {
  return `${linha.razao_social} · ${obterMarcaSeguradora(seguradora).nome} · ${STATUS_LABEL[celula.status]}`
    + (parado ? ` · parado há ${celula.dias_no_status} dias` : '')
    + (celula.robo ? ` · ${rotuloRobo(celula.robo)}` : '');
}

function Celula({ linha, seguradora, visao }: { linha: LinhaAcompanhamento; seguradora: string; visao: Visao }) {
  const { filtros, diasParado, selecao, selecionar } = visao;
  const celula = linha.pares[seguradora];
  const destacada = filtros.seguradora === seguradora ? ' acomp-col-destaque' : '';
  if (!celula) {
    return (
      <td className={`acomp-status-td${destacada}`}>
        <span className="acomp-celula st-vazio" title="Sem pedido nesta seguradora">
          {GRUPO_META.vazio.icone}<span className="acomp-celula-codigo">—</span>
        </span>
      </td>
    );
  }
  const grupo = GRUPO_DO_STATUS[celula.status];
  const parado = estaParado(celula, diasParado);
  const filtroAtivo = Boolean(filtros.seguradora || filtros.grupo || filtros.dias_parado);
  const combina = (!filtros.seguradora || filtros.seguradora === seguradora)
    && (!filtros.grupo || filtros.grupo === grupo)
    && (!filtros.dias_parado || parado);
  const classes = ['acomp-celula', `st-${grupo}`, parado && 'is-parado',
    selecao?.celula.par_id === celula.par_id && 'is-selecionada', filtroAtivo && !combina && 'is-esmaecida']
    .filter(Boolean).join(' ');
  const rotulo = rotuloCelula(linha, seguradora, celula, parado);
  return (
    <td className={`acomp-status-td${destacada}`}>
      <button type="button" className={classes} aria-label={rotulo} title={rotulo}
        onClick={() => selecionar({ linha, seguradora, celula })}>
        {celula.robo && <PontoRobo robo={celula.robo} />}
        {parado && <span className="acomp-selo-parado" aria-hidden="true">{celula.dias_no_status}d</span>}
        {GRUPO_META[grupo].icone}
        <span className="acomp-celula-codigo" aria-hidden="true">{GRUPO_META[grupo].curto}</span>
      </button>
    </td>
  );
}

function Progresso({ concluidos, total, children }: { concluidos: number; total: number; children?: ReactNode }) {
  const pct = Math.round((concluidos / Math.max(1, total)) * 100);
  return (
    <>
      <div className="acomp-progresso-topo">
        <span className="acomp-progresso-fracao">{concluidos}/{total}</span>
        <span className="acomp-progresso-pct">{pct}%</span>
      </div>
      <div className="acomp-progresso-trilho" role="progressbar" aria-valuemin={0} aria-valuemax={total}
        aria-valuenow={concluidos} aria-label={`${concluidos} de ${total} concluídas`}>
        <div className="acomp-progresso-barra" style={{ width: `${pct}%` }} />
      </div>
      {children}
    </>
  );
}

function Matriz({ visao }: { visao: Visao }) {
  const { dados, filtros } = visao;
  const n = dados.seguradoras.length;
  const totais = dados.seguradoras.map((codigo) => {
    const conta = (status: (s: StatusPar) => boolean) => dados.totais_por_seguradora
      .filter((item) => item.seguradora === codigo && status(item.status))
      .reduce((soma, item) => soma + item.total, 0);
    return {
      codigo,
      solicitados: conta(() => true),
      concluidos: conta((s) => s === 'concluido'),
      recusados: conta((s) => s === 'recusado'),
      ativos: conta((s) => !FINAIS.includes(s)),
    };
  });
  const concluidosGeral = totais.reduce((soma, item) => soma + item.concluidos, 0);
  const solicitadosGeral = totais.reduce((soma, item) => soma + item.solicitados, 0);
  const pctGeral = Math.round((concluidosGeral / Math.max(1, dados.total * n)) * 100);
  const largura = (valor: number) => `${Math.round((valor / Math.max(1, dados.total)) * 100)}%`;

  return (
    <section className="acomp-matriz-card" aria-label="Matriz de acompanhamento por corretora e seguradora">
      <div className="acomp-matriz-scroll">
        <table className="acomp-matriz" aria-label="Matriz por corretora e seguradora">
          <colgroup>
            <col className="acomp-col-corretora" />
            <col className="acomp-col-progresso" />
            {dados.seguradoras.map((codigo) => <col key={codigo} className="acomp-col-seguradora" />)}
          </colgroup>
          <thead>
            <tr>
              <th scope="col" className="acomp-fixa">Corretora ({dados.total})</th>
              <th scope="col" className="acomp-th-progresso">Progresso</th>
              {dados.seguradoras.map((codigo) => {
                const marca = obterMarcaSeguradora(codigo);
                return (
                  <th key={codigo} scope="col" title={marca.nome}
                    className={`acomp-th-seguradora${filtros.seguradora === codigo ? ' acomp-col-destaque' : ''}`}>
                    <span className="acomp-faixa" style={{ background: marca.cor }} />
                    <span className="acomp-th-seguradora-corpo">
                      <SeguradoraLogoBox nome={marca.nome} logo={marca.logo} sigla={marca.sigla} size="compact" />
                      <span className="acomp-th-seguradora-nome" aria-hidden="true">{marca.nome}</span>
                    </span>
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody>
            {dados.itens.map((linha) => {
              const { concluidos, ativos, recusados } = contar(linha);
              return (
                <tr key={linha.pedido_id}>
                  <th scope="row" className="acomp-fixa acomp-corretora">
                    <span className="acomp-corretora-nome" title={linha.razao_social}>{linha.razao_social}</span>
                    <span className="acomp-corretora-meta">
                      <span className="acomp-mono">{formatarCnpj(linha.cnpj)}</span>
                      {linha.comercial && <span>· {linha.comercial}</span>}
                      {linha.sem_producao && (
                        <span className="acomp-selo-sem-producao" title="Sem produção no Bradesco há 30 dias">0 prod.</span>
                      )}
                    </span>
                  </th>
                  <td className="acomp-progresso">
                    <Progresso concluidos={concluidos} total={n}>
                      <div className="acomp-progresso-sub">{ativos} ativ. · {recusados} rec.</div>
                    </Progresso>
                  </td>
                  {dados.seguradoras.map((codigo) => <Celula key={codigo} linha={linha} seguradora={codigo} visao={visao} />)}
                </tr>
              );
            })}
          </tbody>
          <tfoot>
            <tr>
              <th scope="row" className="acomp-fixa">
                <span className="acomp-rodape-titulo">Total por seguradora</span>
                <span className="acomp-rodape-sub">Concluídas / {dados.total} corretoras</span>
              </th>
              <td className="acomp-progresso">
                <span className="acomp-rodape-titulo">{concluidosGeral}/{dados.total * n}</span>
                <span className="acomp-rodape-sub">{pctGeral}% concl. ({solicitadosGeral} ped.)</span>
              </td>
              {totais.map((item) => (
                <td key={item.codigo} className={filtros.seguradora === item.codigo ? 'acomp-col-destaque' : undefined}>
                  <div className="acomp-rodape-seg" title={`${obterMarcaSeguradora(item.codigo).nome}: ${item.concluidos} concluídas, ${item.ativos} em andamento, ${item.recusados} recusadas`}>
                    <span className="acomp-rodape-ok">{item.concluidos}/{dados.total}</span>
                    <span className="acomp-rodape-barra" aria-hidden="true">
                      <span style={{ width: largura(item.concluidos), background: 'var(--sucesso)' }} />
                      <span style={{ width: largura(item.ativos), background: 'var(--schmid-dourado)' }} />
                      <span style={{ width: largura(item.recusados), background: 'var(--st-recusado-fg)' }} />
                    </span>
                    <span className="acomp-rodape-sub">{item.ativos} at · {item.recusados} rc</span>
                  </div>
                </td>
              ))}
            </tr>
          </tfoot>
        </table>
      </div>
    </section>
  );
}

/** Abaixo de 820 px a matriz vira uma lista de cartões por corretora, como no protótipo. */
function ListaMovel({ visao }: { visao: Visao }) {
  const { dados, filtros, diasParado, selecionar } = visao;
  const seguradoras = filtros.seguradora ? [filtros.seguradora] : dados.seguradoras;
  const n = dados.seguradoras.length;
  return (
    <section className="acomp-lista-movel" aria-label="Lista de corretoras e status por seguradora">
      {dados.itens.map((linha) => {
        const { concluidos } = contar(linha);
        return (
          <article key={linha.pedido_id} className="acomp-m-cartao">
            <div>
              <h2 className="acomp-m-nome">{linha.razao_social}</h2>
              <div className="acomp-corretora-meta">
                <span className="acomp-mono">{formatarCnpj(linha.cnpj)}</span>
                {linha.comercial && <span>· {linha.comercial}</span>}
                {linha.sem_producao && (
                  <span className="acomp-selo-sem-producao" title="Sem produção no Bradesco há 30 dias">0 prod.</span>
                )}
              </div>
            </div>
            <div className="acomp-m-progresso">
              <div className="acomp-m-progresso-linha">
                <span>Progresso nas seguradoras</span>
                <span>{concluidos}/{n} concluídas ({Math.round((concluidos / Math.max(1, n)) * 100)}%)</span>
              </div>
              <div className="acomp-progresso-trilho">
                <div className="acomp-progresso-barra" style={{ width: `${(concluidos / Math.max(1, n)) * 100}%` }} />
              </div>
            </div>
            <div className="acomp-m-chips">
              {seguradoras.map((codigo) => {
                const marca = obterMarcaSeguradora(codigo);
                const celula = linha.pares[codigo];
                const grupo = celula ? GRUPO_DO_STATUS[celula.status] : 'vazio';
                const parado = Boolean(celula && estaParado(celula, diasParado));
                const conteudo = (
                  <>
                    <span className="acomp-m-chip-esq">
                      <span className="acomp-m-marca" style={{ background: marca.cor }} />
                      <span className="acomp-m-chip-nome">{marca.nome}</span>
                    </span>
                    <span className="acomp-m-chip-dir">
                      {celula?.robo && <PontoRobo robo={celula.robo} />}
                      {parado && celula && <span>{celula.dias_no_status}d</span>}
                      {celula ? <span>{STATUS_LABEL[celula.status]}</span> : GRUPO_META[grupo].icone}
                    </span>
                  </>
                );
                return celula ? (
                  <button key={codigo} type="button" className={`acomp-m-chip st-${grupo}${parado ? ' is-parado' : ''}`}
                    aria-label={rotuloCelula(linha, codigo, celula, parado)}
                    onClick={() => selecionar({ linha, seguradora: codigo, celula })}>
                    {conteudo}
                  </button>
                ) : <span key={codigo} className="acomp-m-chip st-vazio">{conteudo}</span>;
              })}
            </div>
          </article>
        );
      })}
    </section>
  );
}

function ListaJaCadastrados({
  itens,
  filtrado,
  alternarFiltro,
  decidir,
}: {
  itens: ItemJaCadastrado[];
  filtrado: boolean;
  alternarFiltro: () => void;
  decidir: (item: ItemJaCadastrado) => void;
}) {
  if (itens.length === 0 && !filtrado) return null;
  return (
    <section className="cad-decisoes" aria-label="Pares já cadastrados para decisão">
      <Decisoes
        rotulo="Cadastros sinalizados pelo robô ou pelo portal"
        titulo={`Já cadastrado — decidir (${itens.length})`}
        vazio="Nenhum cadastro sinalizado nesta consulta."
        itens={itens.map((item) => ({
          id: item.par_id,
          titulo: `${item.razao_social} · ${obterMarcaSeguradora(item.seguradora).nome}`,
          texto: `${formatarCnpj(item.cnpj)} · ${item.origem_sinal === 'sondagem' ? 'Consulta no portal' : 'Robô'} · ${formatarDataHora(item.detectado_em)}`,
          acoes: (
            <div className="cad-decidir-acoes">
              <StatusBadge status={item.status} />
              <button type="button" className="btn btn-primary" onClick={() => decidir(item)}>
                Decidir
              </button>
              <Link className="btn btn-secondary" to={`/cadastros/pedidos/${item.pedido_id}`}>
                Abrir pedido
              </Link>
            </div>
          ),
        }))}
      />
      <button type="button" className={`btn ${filtrado ? 'btn-primary' : 'btn-secondary'}`}
        aria-pressed={filtrado} onClick={alternarFiltro}>
        {filtrado ? 'Mostrando só já cadastrados' : 'Filtrar na matriz'}
      </button>
    </section>
  );
}

function filtrosIniciais(): FiltrosAcompanhamento {
  return { pagina: 1, ...ultimosDias(PERIODO_PADRAO) };
}

export function CadastrosAcompanhamentoPage() {
  useDocumentTitle('Acompanhamento de cadastros');
  const { user, clearSession } = useAuth();
  const { navigate } = useRouter();
  const podeEditar = user?.papel === 'gestor' || user?.papel === 'administrativo';
  const [busca, setBusca] = useState('');
  const [filtros, setFiltros] = useState<FiltrosAcompanhamento>(filtrosIniciais);
  const periodoAnterior = useRef<Pick<FiltrosAcompanhamento, 'desde' | 'ate'>>(ultimosDias(PERIODO_PADRAO));
  const [diasParado, setDiasParado] = useState(DIAS_PARADO);
  const [dados, setDados] = useState<Acompanhamento | null>(null);
  const [dashboard, setDashboard] = useState<DashboardCadastro | null>(null);
  const [erroDashboard, setErroDashboard] = useState(false);
  const [selecao, setSelecao] = useState<Selecao | null>(null);
  const [versao, setVersao] = useState(0);
  const [consulta, setConsulta] = useState<{ chave: string; erro: boolean } | null>(null);
  const chave = JSON.stringify([filtros, versao]);
  const carregando = consulta?.chave !== chave;
  const erro = !carregando && consulta?.erro;
  const soParados = filtros.dias_parado !== undefined;
  const periodo = periodoAtivo(filtros);

  const onUnauthorized = useCallback(() => {
    clearSession();
    navigate('/entrar', { replace: true });
  }, [clearSession, navigate]);

  const filtrar = (mudanca: Partial<FiltrosAcompanhamento>) => setFiltros((atual) => ({ ...atual, ...mudanca, pagina: 1 }));
  const buscar = (evento: FormEvent<HTMLFormElement>) => {
    evento.preventDefault();
    filtrar({ q: busca.trim() || undefined });
  };
  const alternarParados = (ligar = !soParados) => filtrar({ dias_parado: ligar ? diasParado : undefined });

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
  const n = dados?.seguradoras.length ?? 0;
  const contagens = Object.fromEntries(GRUPOS.map((grupo) => [grupo, 0])) as Record<Grupo, number>;
  for (const item of dados?.totais_por_seguradora ?? []) contagens[GRUPO_DO_STATUS[item.status]] += item.total;
  if (dados) contagens.vazio = Math.max(0, dados.total * n - GRUPOS.reduce((soma, grupo) => soma + contagens[grupo], 0));
  const temFiltro = Boolean(busca || filtros.q || filtros.seguradora || filtros.grupo || filtros.comercial
    || filtros.ja_cadastrado || soParados || periodo !== PERIODO_PADRAO);
  const jaCadastrados = dados?.ja_cadastrados ?? [];
  const visao = dados && { dados, filtros, diasParado: filtros.dias_parado ?? diasParado, selecao, selecionar: setSelecao };

  return (
    <AppShell sectionTitle="Cadastros" wide>
      <MotionConfig reducedMotion="user">
        <div className="acomp-pagina cad-proposta">
          <header className="acomp-cabecalho">
            <h1 className="page-title">Acompanhamento de cadastros</h1>
            <p className="page-desc">
              Confira o que precisa de atenção e acompanhe cada corretora por seguradora.
            </p>
          </header>
          <CadastrosSubnav />
          {podeEditar && !erro && (
            <ListaJaCadastrados
              itens={jaCadastrados}
              filtrado={Boolean(filtros.ja_cadastrado)}
              alternarFiltro={() => {
                if (filtros.ja_cadastrado) {
                  filtrar({ ja_cadastrado: undefined, ...(filtros.desde ? {} : periodoAnterior.current) });
                  return;
                }
                // par antigo não pode sumir atrás do período
                periodoAnterior.current = { desde: filtros.desde, ate: filtros.ate };
                filtrar({ ja_cadastrado: true, desde: undefined, ate: undefined });
              }}
              decidir={(item) =>
                setSelecao({
                  linha: {
                    pedido_id: item.pedido_id,
                    razao_social: item.razao_social,
                    cnpj: item.cnpj,
                    comercial: null,
                    sem_producao: false,
                    pares: {},
                  },
                  seguradora: item.seguradora,
                  celula: {
                    par_id: item.par_id,
                    status: item.status,
                    dias_no_status: 0,
                    robo: null,
                  },
                })
              }
            />
          )}
          {podeEditar && dashboard && (
            <Indicadores dados={dashboard} periodo={periodo} soParados={soParados} alternarParados={() => alternarParados()} />
          )}
          {podeEditar && erroDashboard && <p className="cad-mensagem" role="status">Indicadores indisponíveis para este período.</p>}
          <section className="acomp-controles" aria-label="Filtros e legenda">
            <h2 className="cad-secao-titulo">Corretoras por seguradora</h2>
            <div className="acomp-filtros">
              <form onSubmit={buscar} className="acomp-campo acomp-campo-busca" role="search">
                <label className="acomp-rotulo" htmlFor="acomp-busca">Corretora ou CNPJ</label>
                <div className="acomp-busca">
                  {IconSearch}
                  <input className="input" id="acomp-busca" type="search" value={busca} maxLength={200}
                    placeholder="Nome ou CNPJ…" onChange={(e) => setBusca(e.target.value)} />
                </div>
              </form>
              <div className="acomp-campo">
                <label className="acomp-rotulo" htmlFor="acomp-seguradora">Seguradora</label>
                <select id="acomp-seguradora" className="select" value={seguradora ?? ''}
                  onChange={(e) => filtrar({ seguradora: e.target.value || undefined })}>
                  <option value="">Todas ({n})</option>
                  {dados?.seguradoras.map((codigo) => <option key={codigo} value={codigo}>{obterMarcaSeguradora(codigo).nome}</option>)}
                </select>
              </div>
              <div className="acomp-campo">
                <label className="acomp-rotulo" htmlFor="acomp-status">Status do par</label>
                <select id="acomp-status" className="select" value={filtros.grupo ?? ''}
                  onChange={(e) => filtrar({ grupo: (e.target.value || undefined) as GrupoStatus | undefined })}>
                  <option value="">Todos os status</option>
                  {GRUPOS.filter((grupo) => grupo !== 'vazio').map((grupo) => <option key={grupo} value={grupo}>{GRUPO_META[grupo].label}</option>)}
                </select>
              </div>
              {podeEditar && (
                <div className="acomp-campo">
                  <label className="acomp-rotulo" htmlFor="acomp-comercial">Comercial</label>
                  <select id="acomp-comercial" className="select" value={filtros.comercial ?? ''}
                    onChange={(e) => filtrar({ comercial: e.target.value || undefined })}>
                    <option value="">Todos</option>
                    {dados?.comerciais.map((comercial) => <option value={comercial.id} key={comercial.id}>{comercial.nome}</option>)}
                  </select>
                </div>
              )}
              <div className="acomp-campo acomp-periodo-campo">
                <span className="acomp-rotulo" id="acomp-periodo">Período</span>
                <div className="acomp-segmentado" role="group" aria-labelledby="acomp-periodo">
                  {PERIODOS.map((dias) => (
                    <button type="button" key={dias} aria-pressed={periodo === dias}
                      onClick={() => filtrar(ultimosDias(dias))}>{dias}d</button>
                  ))}
                </div>
              </div>
              <div className="acomp-campo acomp-campo-largo">
                <span className="acomp-rotulo">Tempo sem mudar de status</span>
                <div className={`acomp-parados${soParados ? ' ativo' : ''}`}>
                  <label>
                    <input type="checkbox" checked={soParados} onChange={(e) => alternarParados(e.target.checked)} />
                    <span>Só parados &gt;</span>
                  </label>
                  <input type="number" className="acomp-dias" min={1} max={3650} value={diasParado} aria-label="Dias parado"
                    onChange={(e) => {
                      if (!e.target.validity.valid || !e.target.valueAsNumber) return;
                      setDiasParado(e.target.valueAsNumber);
                      if (soParados) filtrar({ dias_parado: e.target.valueAsNumber });
                    }} />
                  <span>dias</span>
                </div>
              </div>
              {temFiltro && (
                <button type="button" className="btn btn-ghost" onClick={() => {
                  setBusca('');
                  setDiasParado(DIAS_PARADO);
                  setFiltros(filtrosIniciais());
                }}>Limpar filtros</button>
              )}
            </div>
            {dados && !erro && (
              <div className="acomp-legenda">
                <div className="acomp-legenda-itens" role="group" aria-label="Legenda de status (clique para filtrar)">
                  <span className="acomp-legenda-titulo">Legenda:</span>
                  {GRUPOS.map((grupo) => {
                    const meta = GRUPO_META[grupo];
                    const conteudo = <>{meta.icone}<span>{meta.label}</span><span className="acomp-legenda-qtd">({contagens[grupo]})</span></>;
                    if (grupo === 'vazio') return <span key={grupo} className="acomp-legenda-chip st-vazio">{conteudo}</span>;
                    return (
                      <button key={grupo} type="button" className={`acomp-legenda-chip st-${grupo}`}
                        aria-pressed={filtros.grupo === grupo} title={`Filtrar por ${meta.label}`}
                        onClick={() => filtrar({ grupo: filtros.grupo === grupo ? undefined : grupo })}>
                        {conteudo}
                      </button>
                    );
                  })}
                </div>
                <div className="acomp-resumo">{dados.total} corretora{dados.total === 1 ? '' : 's'} · {dados.total * n} células</div>
              </div>
            )}
          </section>
          {carregando ? <p className="cad-mensagem" role="status">Carregando acompanhamento…</p> : erro ? (
            <div className="cad-mensagem" role="alert">
              <p>Não foi possível carregar o acompanhamento.</p>
              <button type="button" className="btn btn-secondary" onClick={() => setVersao(versao + 1)}>Tentar novamente</button>
            </div>
          ) : visao && (
            <>
              {visao.dados.itens.length ? (
                <>
                  <Matriz visao={visao} />
                  <ListaMovel visao={visao} />
                </>
              ) : <p className="acomp-vazio">Nenhuma corretora encontrada para a combinação atual de filtros.</p>}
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
      </MotionConfig>
      {selecao && (
        <PainelPar key={selecao.celula.par_id} selecao={selecao} podeEditar={podeEditar}
          onUnauthorized={onUnauthorized} fechar={() => setSelecao(null)}
          atualizar={() => setVersao((valor) => valor + 1)} />
      )}
    </AppShell>
  );
}
