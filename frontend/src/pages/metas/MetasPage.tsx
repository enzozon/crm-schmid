import { useCallback, useEffect, useState, type CSSProperties, type FormEvent } from 'react';
import { MotionConfig } from 'motion/react';
import { ApiError } from '../../api/client';
import type { components } from '../../api/schema';
import { getIniciais } from '../../api/types';
import { useAuth } from '../../auth/AuthContext';
import { AppShell } from '../../components/AppShell';
import { IconAlert, IconPlus, IconShield, IconTarget } from '../../components/Icons';
import { Decisoes } from '../../components/comum/Decisoes';
import { Numero } from '../../components/comum/Numero';
import { ModalDialog } from '../../components/ModalDialog';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';
import { useRouter } from '../../router';
import { hojeSP } from '../ponto/api';
import {
  apagarAtividade,
  cancelarDesafio,
  centavos,
  criarDesafio,
  criarMeta,
  editarDesafio,
  editarMeta,
  inativarMeta,
  lerConfiguracao,
  lerRelatorio,
  mesBR,
  reais,
  registrarAtividade,
  type Atividade,
  type Configuracao,
  type Desafio,
  type FiltroRelatorio,
  type Linha,
  type Periodo,
  type Progresso,
  type Relatorio,
  type Visao,
} from './api';
import { Barra, Carregando, EstadoVazio } from './ui';
import './metas.css';

type Segmento = components['schemas']['ResultadoSeguradora'];

const TITULOS: Record<Visao, string> = {
  minhas: 'Minhas metas',
  equipe: 'Equipe',
  historico: 'Histórico',
  relatorio: 'Relatório mensal',
};

const PERIODO_LABEL: Record<Periodo, string> = { mes: 'Mês', semana: 'Semana', dia: 'Dia' };
const DESAFIO_LABEL: Record<Desafio['tipo'], string> = { sale: 'Venda', contact: 'Contato', check: 'Check' };
const ATIVIDADE_LABEL: Record<Atividade['tipo'], string> = { contact: 'Contato', visit: 'Visita', check: 'Check' };
const COR_BADGE: Record<string, string> = {
  verde: 'badge-success',
  amarelo: 'badge-warn',
  laranja: 'badge-warn',
  vermelho: 'badge-error',
};
const ESTADO_BADGE: Record<string, string> = {
  Aberto: 'badge-success',
  'Em fechamento': 'badge-warn',
  Fechado: 'badge-neutral',
};

function dataBR(iso: string): string {
  const [a, m, d] = iso.slice(0, 10).split('-');
  return `${d}/${m}/${a}`;
}

function mensagem(e: unknown): string {
  if (e instanceof ApiError) return e.detail ?? e.message;
  return 'Não foi possível salvar. Tente de novo.';
}

const alvoDesafio = (d: Pick<Progresso, 'tipo'>, v: number) => (d.tipo === 'sale' ? reais(v) : String(v));

type Edicao =
  | { tipo: 'meta'; linha: Linha; segmento?: Segmento }
  | { tipo: 'desafio'; linha: Linha; desafio?: Progresso }
  | { tipo: 'inativar'; linha: Linha; segmento: Segmento }
  | { tipo: 'cancelar'; linha: Linha; desafio: Progresso };

export function MetasPage({ visao }: { visao: Visao }) {
  const titulo = TITULOS[visao];
  useDocumentTitle(titulo);
  const { clearSession, user } = useAuth();
  const { navigate } = useRouter();
  const [cfg, setCfg] = useState<Configuracao | null>(null);
  const [rel, setRel] = useState<Relatorio | null>(null);
  const [estado, setEstado] = useState<'carregando' | 'ok' | 'sem-acesso' | 'erro'>('carregando');
  const [filtro, setFiltro] = useState<FiltroRelatorio>({ periodo: 'mes' });
  const [reload, setReload] = useState(0);
  const [aviso, setAviso] = useState<{ tipo: 'ok' | 'erro'; texto: string } | null>(null);
  const [edicao, setEdicao] = useState<Edicao | null>(null);

  const sair = useCallback(() => {
    clearSession();
    navigate('/entrar', { replace: true });
  }, [clearSession, navigate]);

  useEffect(() => {
    const c = new AbortController();
    Promise.all([lerConfiguracao(c.signal), lerRelatorio(visao, filtro, c.signal)])
      .then(([conf, r]) => {
        setCfg(conf);
        setRel(r);
        setEstado('ok');
      })
      .catch((e: unknown) => {
        if (e instanceof DOMException && e.name === 'AbortError') return;
        if (e instanceof ApiError && e.status === 401) return sair();
        setEstado(e instanceof ApiError && (e.status === 403 || e.status === 404) ? 'sem-acesso' : 'erro');
      });
    return () => c.abort();
  }, [visao, filtro, reload, sair]);

  const mudar = (f: Partial<FiltroRelatorio>) => {
    setEstado('carregando');
    setFiltro((atual) => ({ ...atual, ...f }));
  };

  /** Executa a escrita, avisa e recarrega o relatório; devolve false se falhou. */
  const executar = async (
    acao: () => Promise<unknown>,
    texto: string,
    onErro?: (msg: string) => void,
  ): Promise<boolean> => {
    setAviso(null);
    try {
      await acao();
      setAviso({ tipo: 'ok', texto });
      setReload((k) => k + 1);
      return true;
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) sair();
      else if (onErro) onErro(mensagem(e));
      else setAviso({ tipo: 'erro', texto: mensagem(e) });
      return false;
    }
  };

  const aberto = rel?.estado === 'Aberto';
  const editor = cfg?.editor === true && visao === 'equipe' && aberto;
  // O titular ajusta a própria meta no mês aberto (PATCH); criar e inativar são do editor.
  const titularEdita = visao === 'minhas' && aberto;
  const nomeSeg = (codigo: string) => cfg?.seguradoras.find((s) => s.codigo === codigo)?.nome ?? codigo;

  const linhas = rel?.linhas ?? [];
  const propriaLinha = linhas.find((linha) => linha.usuario_id === user?.id);
  const equipe = visao !== 'minhas';
  const totalEquipe = cfg?.editor && equipe;
  const realizado = totalEquipe && linhas.length > 0
    ? linhas.reduce((soma, linha) => soma + linha.realizado, 0)
    : propriaLinha?.realizado;
  const total = realizado === undefined ? null : reais(realizado);
  const registrar = visao === 'minhas' && Boolean(cfg?.codigo_comercial) && aberto;
  const pendencias = (cfg?.editor ? linhas : propriaLinha ? [propriaLinha] : []).flatMap((linha) => {
    const pendencia = linha.justos_conferencia;
    if (!pendencia) return [];
    const { valor_centavos, bloqueios, corte } = pendencia;
    return [{
      id: linha.usuario_id,
      titulo: totalEquipe ? `Justos em conferência · ${linha.nome}` : 'Justos em conferência',
      texto: `${reais(valor_centavos)} fora do realizado oficial. ${bloqueios} ${bloqueios === 1 ? 'pendência' : 'pendências'}. Leitura de ${dataBR(corte)}.`,
      acoes: <a className="btn btn-primary" href="/producao/justos" aria-label={`Conferir Justos de ${linha.nome}`}>Conferir Justos</a>,
    }];
  });

  return (
    <AppShell sectionTitle="Metas e ponto" wide>
      <div className="metas-pagina">
        <div className="page-header">
          <div>
            <h1 className="page-title">{titulo}</h1>
          </div>
          {rel ? (
            <span className={`badge ${ESTADO_BADGE[rel.estado] ?? 'badge-neutral'}`}>
              <span className="badge-dot" aria-hidden="true" />
              {mesBR(rel.competencia)} · {rel.estado}
            </span>
          ) : null}
        </div>

        {aviso ? (
          <div
            className={aviso.tipo === 'ok' ? 'alert alert-success' : 'alert alert-error'}
            role="alert"
            style={{ marginBottom: 16 }}
          >
            {aviso.tipo === 'erro' ? IconAlert : null}
            <span>{aviso.texto}</span>
          </div>
        ) : null}

        {estado === 'ok' && rel && (total !== null || pendencias.length > 0) ? (
          <div className="metas-resumo">
            {total !== null ? <section className="surface-card metas-realizado" aria-label="Resumo do período">
              <h2>{totalEquipe ? 'Realizado da equipe no período' : cfg?.editor ? 'Realizado no período' : 'Seu realizado no período'}</h2>
              <div className="metas-valor" style={{ '--metas-caracteres': total.length } as CSSProperties}>
                <MotionConfig reducedMotion="always"><Numero texto={total} /></MotionConfig>
              </div>
              <p>Consulta até {dataBR(rel.data)}.</p>
              {registrar ? <a className="btn btn-secondary" href="#atividade-metas">Registrar atividade</a> : null}
            </section> : null}
            {pendencias.length ? (
              <Decisoes rotulo="Pendências de conferência" titulo="Para conferir" vazio="Nenhuma pendência de conferência neste relatório." itens={pendencias} />
            ) : null}
          </div>
        ) : null}
        {estado === 'ok' && rel && !aberto ? <p className="metas-leitura">Só para consulta. A edição fica disponível no mês aberto.</p> : null}

        <div className="mp-toolbar" role="group" aria-label="Filtros do relatório">
          <label className="field">
            <span className="field-label">Mês</span>
            <input
              className="input"
              type="month"
              value={(filtro.competencia ?? rel?.competencia ?? '').slice(0, 7)}
              onChange={(e) => mudar({ competencia: e.target.value ? `${e.target.value}-01` : null, data: null })}
            />
          </label>
          <label className="field">
            <span className="field-label">Período</span>
            <select
              className="select"
              value={filtro.periodo}
              onChange={(e) => mudar({ periodo: e.target.value as Periodo })}
            >
              {(Object.keys(PERIODO_LABEL) as Periodo[]).map((p) => (
                <option key={p} value={p}>
                  {PERIODO_LABEL[p]}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span className="field-label">Consultar até</span>
            <input
              className="input"
              type="date"
              value={filtro.data ?? rel?.data ?? ''}
              onChange={(e) => mudar({ data: e.target.value || null })}
            />
          </label>
        </div>

        {estado === 'sem-acesso' ? (
          <EstadoVazio
            icone={IconShield}
            titulo="Sem acesso às metas"
            desc="Estas telas são do editor de metas e de quem tem código comercial ativo."
          />
        ) : estado === 'erro' ? (
          <div className="alert alert-error" role="alert">
            {IconAlert}
            <span style={{ flex: 1 }}>Não foi possível carregar as metas.</span>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={() => {
                setEstado('carregando');
                setReload((k) => k + 1);
              }}
            >
              Tentar novamente
            </button>
          </div>
        ) : estado === 'carregando' || !rel || !cfg ? (
          <Carregando rotulo="Carregando metas…" alturas={[260, 260]} />
        ) : (
          <div className="mp-stack">
            {linhas.length === 0 ? (
              <EstadoVazio
                icone={IconTarget}
                titulo="Nenhum resultado"
                desc="Ainda não há resultados para este mês. Você pode consultar outro mês nos filtros acima."
              />
            ) : (
              linhas.map((l) => (
                <section className="surface-card mp-card" key={l.usuario_id} aria-label={l.nome}>
                  <div className="mp-card-head">
                    <span className="user-avatar" aria-hidden="true">{getIniciais(l.nome)}</span>
                    <h2 className="mp-card-title">{l.nome}</h2>
                  </div>

                  {!cfg.editor && l.usuario_id !== user?.id && l.justos_conferencia ? (
                    <p className="metas-nota" role="status">
                      Justos em conferência: {reais(l.justos_conferencia.valor_centavos)} no período.{' '}
                      {l.justos_conferencia.bloqueios} {l.justos_conferencia.bloqueios === 1 ? 'pendência' : 'pendências'}; valor fora do realizado oficial.{' '}
                      <a href="/producao/justos">Conferir Justos</a>
                    </p>
                  ) : null}

                  <Segmentos
                    linha={l}
                    periodo={filtro.periodo ?? 'mes'}
                    nomeSeg={nomeSeg}
                    seguradoras={cfg.seguradoras}
                    editor={editor}
                    titularEdita={titularEdita}
                    onEditar={setEdicao}
                  />

                  <Desafios linha={l} editor={editor} onEditar={setEdicao} />

                  <dl className="mp-metricas">
                    {equipe ? <Item rotulo="Realizado no período" valor={reais(l.realizado)} destaque /> : null}
                    {l.comissao != null ? <Item rotulo="Comissão de metas (mês)" valor={reais(l.comissao)} /> : null}
                    {l.recorrencias.map((r) => (
                      <Item
                        key={r.tipo}
                        rotulo={r.tipo === 'contact' ? 'Contatos do dia' : 'Visitas da semana'}
                        valor={`${r.realizado} de ${r.alvo}`}
                        pct={r.alvo > 0 ? (r.realizado / r.alvo) * 100 : undefined}
                      />
                    ))}
                    <Item
                      rotulo="Atividades no período"
                      valor={(Object.keys(ATIVIDADE_LABEL) as Atividade['tipo'][])
                        .map((t) => `${ATIVIDADE_LABEL[t]}: ${l.atividades_periodo[t] ?? 0}`)
                        .join(' · ')}
                    />
                  </dl>

                  {editor ? (
                    <div className="mp-card-foot">
                      <button type="button" className="btn btn-secondary btn-sm" onClick={() => setEdicao({ tipo: 'meta', linha: l })}>
                        {IconPlus}
                        Nova meta para {l.nome}
                      </button>
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        onClick={() => setEdicao({ tipo: 'desafio', linha: l })}
                      >
                        {IconPlus}
                        Novo desafio para {l.nome}
                      </button>
                    </div>
                  ) : null}
                </section>
              ))
            )}
            {registrar ? <NovaAtividade desafios={linhas[0]?.desafios ?? []} executar={executar} /> : null}
          </div>
        )}

        {edicao && rel && cfg ? (
          <EdicaoModal
            key={`${edicao.tipo}-${edicao.linha.usuario_id}`}
            edicao={edicao}
            competencia={rel.competencia}
            seguradoras={cfg.seguradoras}
            onFechar={() => setEdicao(null)}
            executar={executar}
          />
        ) : null}
      </div>
    </AppShell>
  );
}

function Item({ rotulo, valor, destaque, pct }: { rotulo: string; valor: string; destaque?: boolean; pct?: number }) {
  return (
    <div className={destaque ? 'mp-metrica mp-metrica-destaque' : 'mp-metrica'}>
      <dt>{rotulo}</dt>
      <dd>{valor}</dd>
      {pct !== undefined ? <Barra pct={pct} /> : null}
    </div>
  );
}

function Segmentos({
  linha, periodo, nomeSeg, seguradoras, editor, titularEdita, onEditar,
}: {
  linha: Linha;
  periodo: Periodo;
  nomeSeg: (codigo: string) => string;
  seguradoras: Configuracao['seguradoras'];
  editor: boolean;
  titularEdita: boolean;
  onEditar: (e: Edicao) => void;
}) {
  const fora = seguradoras.filter(({ codigo }) =>
    !linha.seguradoras.some((s) => s.seguradora_codigo === codigo),
  );
  return (
    <div>
      <h3 className="metas-subtitulo">Resultado por seguradora</h3>
      {linha.seguradoras.length === 0 ? <p className="metas-nota">Sem metas nem vendas neste mês.</p> : null}
      <ul className="metas-linhas">
        {linha.seguradoras.map((s) => {
          const semValorConfirmado = s.realizado === 0 && Object.values(s.produtos).every((valor) => valor === 0);
          return (
            <li key={s.seguradora_codigo} className="metas-linha">
              <div>
                <h4>{nomeSeg(s.seguradora_codigo)}</h4>
                {semValorConfirmado ? (
                  <p className="metas-nota">Sem resultado neste relatório, fora da conta.</p>
                ) : Object.entries(s.produtos).map(([produto, valor]) => (
                  <span className="metas-produto" key={produto}>{produto} · {reais(valor)}</span>
                ))}
              </div>
              <dl className="metas-medidas">
                <Item rotulo="Meta mensal" valor={s.meta_id ? reais(s.mensal) : '—'} />
                <Item rotulo={`Alvo do período (${PERIODO_LABEL[periodo].toLowerCase()})`} valor={s.meta_id ? reais(s.alvo) : '—'} />
                {!semValorConfirmado ? (
                  <>
                    <Item rotulo="Realizado" valor={reais(s.realizado)} />
                    <div className="mp-metrica">
                      <dt>Atingido</dt>
                      <dd className={`badge ${COR_BADGE[s.cor] ?? 'badge-neutral'}`}>
                        {s.percentual != null ? `${s.percentual.replace('.', ',')}%` : 'Sem alvo'}
                      </dd>
                      {s.percentual != null ? <Barra pct={Number(s.percentual_barra)} cor={s.cor} /> : null}
                    </div>
                  </>
                ) : null}
              </dl>
              {s.meta_id && (editor || titularEdita) ? (
                <div className="metas-acoes">
                  <button type="button" className="btn btn-secondary" aria-label={`Editar meta ${nomeSeg(s.seguradora_codigo)} de ${linha.nome}`}
                    onClick={() => onEditar({ tipo: 'meta', linha, segmento: s })}>Editar meta</button>
                  {editor ? <button type="button" className="btn btn-ghost" aria-label={`Inativar meta ${nomeSeg(s.seguradora_codigo)} de ${linha.nome}`}
                    onClick={() => onEditar({ tipo: 'inativar', linha, segmento: s })}>Inativar</button> : null}
                </div>
              ) : null}
            </li>
          );
        })}
      </ul>
      {fora.length > 0 ? (
        <p className="metas-nota">{fora.map((s) => s.nome).join(', ')} · sem resultado neste relatório, <strong>fora da conta</strong>.</p>
      ) : null}
    </div>
  );
}

function Desafios({ linha, editor, onEditar }: { linha: Linha; editor: boolean; onEditar: (e: Edicao) => void }) {
  if (linha.desafios.length === 0) return null;
  return (
    <div>
      <h3 className="metas-subtitulo">Desafios</h3>
      <ul className="metas-linhas">
        {linha.desafios.map((d) => (
          <li key={d.id} className="metas-linha">
            <div>
              <h4>{DESAFIO_LABEL[d.tipo as Desafio['tipo']] ?? d.tipo}</h4>
              <span className="metas-produto">{dataBR(d.starts_on)} a {dataBR(d.ends_on)}</span>
            </div>
            <dl className="metas-medidas metas-medidas-desafio">
              <Item rotulo="Alvo" valor={alvoDesafio(d, d.alvo)} />
              <Item rotulo="Realizado" valor={alvoDesafio(d, d.realizado)} />
              <div className="mp-metrica">
                <dt>Progresso</dt>
                <dd><Barra pct={d.alvo > 0 ? (d.realizado / d.alvo) * 100 : 0} /></dd>
              </div>
            </dl>
            {editor ? (
              <div className="metas-acoes">
                <button type="button" className="btn btn-secondary" aria-label={`Editar desafio de ${linha.nome} de ${dataBR(d.starts_on)}`}
                  onClick={() => onEditar({ tipo: 'desafio', linha, desafio: d })}>Editar desafio</button>
                <button type="button" className="btn btn-ghost" aria-label={`Cancelar desafio de ${linha.nome} de ${dataBR(d.starts_on)}`}
                  onClick={() => onEditar({ tipo: 'cancelar', linha, desafio: d })}>Cancelar</button>
              </div>
            ) : null}
          </li>
        ))}
      </ul>
    </div>
  );
}

type Executar = (acao: () => Promise<unknown>, texto: string, onErro?: (msg: string) => void) => Promise<boolean>;

function EdicaoModal({
  edicao,
  competencia,
  seguradoras,
  onFechar,
  executar,
}: {
  edicao: Edicao;
  competencia: string;
  seguradoras: Configuracao['seguradoras'];
  onFechar: () => void;
  executar: Executar;
}) {
  const { linha } = edicao;
  const desafio = edicao.tipo === 'desafio' ? edicao.desafio : undefined;
  const segmento = edicao.tipo === 'meta' ? edicao.segmento : undefined;
  const [f, setF] = useState({
    seguradora: '',
    mensal: segmento ? (segmento.mensal / 100).toFixed(2).replace('.', ',') : '',
    divisor: '',
    tipo: (desafio?.tipo ?? 'sale') as Desafio['tipo'],
    starts_on: desafio?.starts_on ?? '',
    ends_on: desafio?.ends_on ?? '',
    alvo: desafio ? (desafio.tipo === 'sale' ? (desafio.alvo / 100).toFixed(2).replace('.', ',') : String(desafio.alvo)) : '',
  });
  const [erro, setErro] = useState<string | null>(null);
  const [enviando, setEnviando] = useState(false);
  const campo = (k: keyof typeof f) => (e: { target: { value: string } }) => setF((v) => ({ ...v, [k]: e.target.value }));

  const enviar = async (e?: FormEvent) => {
    e?.preventDefault();
    setErro(null);
    let acao: () => Promise<unknown>;
    let texto: string;
    if (edicao.tipo === 'inativar') {
      acao = () => inativarMeta(edicao.segmento.meta_id ?? '', competencia);
      texto = 'Meta inativada.';
    } else if (edicao.tipo === 'cancelar') {
      acao = () => cancelarDesafio(edicao.desafio.id);
      texto = 'Desafio cancelado.';
    } else if (edicao.tipo === 'meta') {
      const mensal = centavos(f.mensal);
      const divisor = f.divisor ? Number(f.divisor) : null;
      if (mensal === null) return setErro('Informe a meta mensal em reais (ex.: 150.000,00).');
      if (divisor !== null && !(Number.isInteger(divisor) && divisor > 0 && divisor <= 366))
        return setErro('O divisor é um número de dias entre 1 e 366.');
      if (segmento?.meta_id) {
        const id = segmento.meta_id;
        // Meta herdada de mês anterior recebe revisão na competência consultada.
        acao = () => editarMeta(id, { competencia, mensal, ...(divisor ? { divisor } : {}) });
        texto = 'Meta atualizada.';
      } else {
        if (!f.seguradora) return setErro('Escolha a seguradora.');
        if (!divisor) return setErro('Informe o divisor (dias da meta diária).');
        acao = () =>
          criarMeta({ usuario_id: linha.usuario_id, competencia, seguradora_codigo: f.seguradora, mensal, divisor });
        texto = 'Meta criada.';
      }
    } else {
      const alvo = f.tipo === 'sale' ? centavos(f.alvo) : /^\d+$/.test(f.alvo) ? Number(f.alvo) : null;
      if (!alvo) return setErro(f.tipo === 'sale' ? 'Informe o alvo em reais.' : 'Informe o alvo (quantidade).');
      if (!f.starts_on || !f.ends_on || f.ends_on < f.starts_on) return setErro('Informe um período válido.');
      if (desafio) {
        acao = () => editarDesafio(desafio.id, { starts_on: f.starts_on, ends_on: f.ends_on, alvo });
        texto = 'Desafio atualizado.';
      } else {
        acao = () =>
          criarDesafio({ usuario_id: linha.usuario_id, tipo: f.tipo, starts_on: f.starts_on, ends_on: f.ends_on, alvo });
        texto = 'Desafio criado.';
      }
    }
    setEnviando(true);
    // Erro da API fica dentro do modal; o aviso da página estaria atrás dele.
    const ok = await executar(acao, texto, setErro);
    setEnviando(false);
    if (ok) onFechar();
  };

  const confirmacao = edicao.tipo === 'inativar' || edicao.tipo === 'cancelar';
  const titulo = {
    meta: segmento ? `Editar meta de ${linha.nome}` : `Nova meta para ${linha.nome}`,
    desafio: desafio ? `Editar desafio de ${linha.nome}` : `Novo desafio para ${linha.nome}`,
    inativar: `Inativar meta de ${linha.nome}`,
    cancelar: `Cancelar desafio de ${linha.nome}`,
  }[edicao.tipo];

  return (
    <ModalDialog
      open
      title={titulo}
      description={`Competência ${mesBR(competencia)}.`}
      onClose={onFechar}
      footer={
        <>
          <button type="button" className="btn btn-secondary" onClick={onFechar}>
            Voltar
          </button>
          <button type="button" className="btn btn-primary" disabled={enviando} onClick={() => void enviar()}>
            {enviando ? 'Salvando…' : confirmacao ? 'Confirmar' : 'Salvar'}
          </button>
        </>
      }
    >
      {edicao.tipo === 'inativar' ? (
        <p>A meta deixa de valer a partir desta competência; os meses anteriores ficam no histórico.</p>
      ) : edicao.tipo === 'cancelar' ? (
        <p>O desafio é cancelado e não aceita novos lançamentos; as atividades já lançadas são preservadas.</p>
      ) : (
        <form className="form-stack" onSubmit={(e) => void enviar(e)} noValidate>
          {edicao.tipo === 'meta' ? (
            <>
              {segmento ? null : (
                <label className="field">
                  <span className="field-label">Seguradora</span>
                  <select className="select" value={f.seguradora} onChange={campo('seguradora')}>
                    <option value="">Escolha…</option>
                    {seguradoras.map((s) => (
                      <option key={s.codigo} value={s.codigo}>
                        {s.nome}
                      </option>
                    ))}
                  </select>
                </label>
              )}
              <label className="field">
                <span className="field-label">Meta mensal (R$)</span>
                <input className="input" inputMode="decimal" value={f.mensal} onChange={campo('mensal')} />
              </label>
              <label className="field">
                <span className="field-label">{segmento ? 'Divisor (vazio mantém o atual)' : 'Divisor (dias)'}</span>
                <input className="input" inputMode="numeric" value={f.divisor} onChange={campo('divisor')} />
              </label>
            </>
          ) : (
            <>
              {desafio ? null : (
                <label className="field">
                  <span className="field-label">Tipo do desafio</span>
                  <select className="select" value={f.tipo} onChange={campo('tipo')}>
                    {(Object.keys(DESAFIO_LABEL) as Desafio['tipo'][]).map((t) => (
                      <option key={t} value={t}>
                        {DESAFIO_LABEL[t]}
                      </option>
                    ))}
                  </select>
                </label>
              )}
              <label className="field">
                <span className="field-label">Início</span>
                <input className="input" type="date" value={f.starts_on} onChange={campo('starts_on')} />
              </label>
              <label className="field">
                <span className="field-label">Fim</span>
                <input className="input" type="date" value={f.ends_on} onChange={campo('ends_on')} />
              </label>
              <label className="field">
                <span className="field-label">{f.tipo === 'sale' ? 'Alvo (R$)' : 'Alvo (quantidade)'}</span>
                <input className="input" inputMode="decimal" value={f.alvo} onChange={campo('alvo')} />
              </label>
            </>
          )}
        </form>
      )}
      {erro ? (
        <p className="field-error" role="alert">
          {erro}
        </p>
      ) : null}
    </ModalDialog>
  );
}

function NovaAtividade({ desafios, executar }: { desafios: Progresso[]; executar: Executar }) {
  const vazia = { tipo: 'contact' as Atividade['tipo'], data: hojeSP(), corretora: '', desafio_id: '', observacao: '' };
  const [a, setA] = useState(vazia);
  const [feitas, setFeitas] = useState<{ id: string; texto: string }[]>([]);
  const [erro, setErro] = useState<string | null>(null);
  const [enviando, setEnviando] = useState(false);
  // Contato e check podem contar para desafio do mesmo tipo; visita não tem desafio.
  const elegiveis = desafios.filter((d) => d.tipo === a.tipo);

  const enviar = async (e: FormEvent) => {
    e.preventDefault();
    setErro(null);
    if (a.tipo !== 'check' && !a.corretora.trim()) return setErro('Informe a corretora.');
    if (a.tipo === 'check' && !a.desafio_id) return setErro('Escolha o desafio do check.');
    const corpo: Atividade = {
      tipo: a.tipo,
      data: a.data,
      corretora: a.tipo === 'check' ? '' : a.corretora.trim(),
      desafio_id: a.desafio_id || null,
      observacao: a.observacao.trim() || null,
    };
    setEnviando(true);
    let id = '';
    const ok = await executar(async () => {
      id = await registrarAtividade(corpo);
    }, 'Atividade registrada.');
    setEnviando(false);
    if (ok) {
      const texto = `${ATIVIDADE_LABEL[corpo.tipo]} em ${dataBR(corpo.data)}${corpo.corretora ? ` · ${corpo.corretora}` : ''}`;
      setFeitas((l) => [{ id, texto }, ...l]);
      setA({ ...vazia, tipo: a.tipo, data: a.data });
    }
  };

  const desfazer = async (id: string) => {
    if (await executar(() => apagarAtividade(id), 'Atividade apagada.')) setFeitas((l) => l.filter((x) => x.id !== id));
  };

  return (
    <section id="atividade-metas" tabIndex={-1} className="surface-card mp-card" aria-labelledby="metas-atividade">
      <h2 className="surface-card-title" id="metas-atividade">
        Registrar atividade
      </h2>
      <p className="surface-card-desc">Contatos, visitas e checks do mês aberto, até hoje.</p>
      <form className="form-stack" onSubmit={(e) => void enviar(e)} noValidate>
        <div className="mp-form-row">
          <label className="field">
            <span className="field-label">Atividade</span>
            <select
              className="select"
              value={a.tipo}
              onChange={(e) => setA((v) => ({ ...v, tipo: e.target.value as Atividade['tipo'], desafio_id: '' }))}
            >
              {(Object.keys(ATIVIDADE_LABEL) as Atividade['tipo'][]).map((t) => (
                <option key={t} value={t}>
                  {ATIVIDADE_LABEL[t]}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span className="field-label">Data</span>
            <input
              className="input"
              type="date"
              max={hojeSP()}
              value={a.data}
              onChange={(e) => setA((v) => ({ ...v, data: e.target.value }))}
            />
          </label>
          {a.tipo !== 'check' ? (
            <label className="field">
              <span className="field-label">Corretora</span>
              <input
                className="input"
                maxLength={200}
                value={a.corretora}
                onChange={(e) => setA((v) => ({ ...v, corretora: e.target.value }))}
              />
            </label>
          ) : null}
          {elegiveis.length > 0 ? (
            <label className="field">
              <span className="field-label">Desafio</span>
              <select
                className="select"
                value={a.desafio_id}
                onChange={(e) => setA((v) => ({ ...v, desafio_id: e.target.value }))}
              >
                <option value="">{a.tipo === 'check' ? 'Escolha…' : 'Nenhum (rotina)'}</option>
                {elegiveis.map((d) => (
                  <option key={d.id} value={d.id}>
                    {dataBR(d.starts_on)} a {dataBR(d.ends_on)}
                  </option>
                ))}
              </select>
            </label>
          ) : null}
          <label className="field mp-largo">
            <span className="field-label">Observação</span>
            <input
              className="input"
              maxLength={500}
              value={a.observacao}
              onChange={(e) => setA((v) => ({ ...v, observacao: e.target.value }))}
            />
          </label>
        </div>
        <div className="mp-form-acoes">
          <button type="submit" className="btn btn-primary" disabled={enviando} aria-busy={enviando}>
            Registrar
          </button>
        </div>
        {erro ? (
          <p className="field-error" role="alert">
            {erro}
          </p>
        ) : null}
      </form>
      {feitas.length > 0 ? (
        <ul className="mp-feitas" aria-label="Registradas agora">
          {feitas.map((x) => (
            <li key={x.id}>
              <span>{x.texto}</span>
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                aria-label={`Desfazer ${x.texto}`}
                onClick={() => void desfazer(x.id)}
              >
                Desfazer
              </button>
            </li>
          ))}
        </ul>
      ) : null}
    </section>
  );
}
