import { useCallback, useEffect, useId, useState, type FormEvent } from 'react';
import { ApiError, listResponsaveis } from '../../api/client';
import { podeGerirCarteira, type ResponsavelOut } from '../../api/types';
import { useAuth } from '../../auth/AuthContext';
import { AppShell } from '../../components/AppShell';
import { IconAlert } from '../../components/Icons';
import { ModalDialog } from '../../components/ModalDialog';
import {
  ACAO_LABEL,
  ACOES_ORDEM,
  ALERTAS_ATUALIZADOS,
  AlertasSubnav,
  MOTIVO_LABEL,
  MOTIVOS_ORDEM,
  SITUACAO_LABEL,
  SITUACOES_ORDEM,
  SituacaoBadge,
  TIPO_LABEL,
  TIPOS_ORDEM,
  descreverAlerta,
  descreverLimiar,
  descreverVariacao,
  diasAte,
  formatarValorAlerta,
} from '../../components/alertas/alertas';
import '../../components/cadastros/cadastros.css';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';
import { Link, useRouter } from '../../router';
import { formatarCompetencia } from '../../utils/producaoFormat';
import {
  POR_PAGINA,
  alterarSituacao,
  listarAlertas,
  type AcaoAlerta,
  type Alerta,
  type MotivoDescarte,
  type SituacaoAlerta,
  type TipoAlerta,
  type UrgenciaAlerta,
} from './api';

function abortado(error: unknown): boolean {
  return error instanceof DOMException && error.name === 'AbortError';
}

/** Só gestor e o comercial dono atualizam; o administrativo lê (D-18-13). */
export function podeAtuarEmAlertas(papel: string | undefined): boolean {
  return papel === 'gestor' || papel === 'comercial';
}

type Modo = 'tratado' | 'descartado';

function mensagemDeErro(error: unknown, campo: string): string {
  if (error instanceof ApiError) {
    if (error.status === 409) return 'Este alerta mudou de situação. Atualize a lista e tente de novo.';
    if (error.status === 422) return `Escolha ${campo} válido.`;
    if (error.status === 404) return 'Alerta não encontrado na sua carteira.';
  }
  return 'Não foi possível salvar. Tente novamente.';
}

interface TratarDialogProps {
  alerta: Alerta | null;
  modo: Modo;
  onClose: () => void;
  onSalvo: () => void;
}

function TratarDialog({ alerta, modo, onClose, onSalvo }: TratarDialogProps) {
  const campoId = useId();
  const erroId = useId();
  const [valor, setValor] = useState('');
  const [erro, setErro] = useState<string | null>(null);
  const [salvando, setSalvando] = useState(false);

  const nomeCampo = modo === 'tratado' ? 'acao' : 'motivo';
  const rotulo = modo === 'tratado' ? 'Ação realizada' : 'Motivo do descarte';

  const enviar = async (event: FormEvent) => {
    event.preventDefault();
    if (!alerta) return;
    if (!valor) {
      setErro(modo === 'tratado' ? 'Informe a ação realizada.' : 'Informe o motivo do descarte.');
      return;
    }
    setSalvando(true);
    setErro(null);
    try {
      await alterarSituacao(
        alerta.id,
        modo === 'tratado'
          ? { situacao: 'tratado', acao: valor as AcaoAlerta }
          : { situacao: 'descartado', motivo: valor as MotivoDescarte },
      );
      onSalvo();
    } catch (error) {
      setErro(mensagemDeErro(error, nomeCampo));
      setSalvando(false);
    }
  };

  const opcoes =
    modo === 'tratado'
      ? ACOES_ORDEM.map((a) => [a, ACAO_LABEL[a]] as const)
      : MOTIVOS_ORDEM.map((m) => [m, MOTIVO_LABEL[m]] as const);

  return (
    <ModalDialog
      open={alerta !== null}
      title={modo === 'tratado' ? 'Marcar como tratado' : 'Descartar alerta'}
      description={alerta ? descreverAlerta(alerta) : undefined}
      onClose={onClose}
      footer={
        <>
          <button type="button" className="btn btn-secondary" onClick={onClose}>
            Cancelar
          </button>
          <button type="submit" form={`${campoId}-form`} className="btn btn-primary" disabled={salvando}>
            {salvando ? 'Salvando…' : 'Confirmar'}
          </button>
        </>
      }
    >
      <form id={`${campoId}-form`} onSubmit={enviar} noValidate>
        <label htmlFor={campoId} className="cad-filtro-label">
          {rotulo}
        </label>
        <select
          id={campoId}
          className="select"
          value={valor}
          aria-invalid={erro ? true : undefined}
          aria-describedby={erro ? erroId : undefined}
          onChange={(e) => {
            setValor(e.target.value);
            setErro(null);
          }}
        >
          <option value="">Selecione…</option>
          {opcoes.map(([codigo, texto]) => (
            <option key={codigo} value={codigo}>
              {texto}
            </option>
          ))}
        </select>
        {erro ? (
          <p id={erroId} className="field-error" role="alert">
            {erro}
          </p>
        ) : null}
      </form>
    </ModalDialog>
  );
}

function mesParaCompetencia(mes: string): string {
  return /^\d{4}-\d{2}$/.test(mes) ? `${mes}-01` : '';
}

export function AlertasPage() {
  useDocumentTitle('Alertas');
  const { user, clearSession } = useAuth();
  const { navigate } = useRouter();
  const gestao = podeGerirCarteira(user?.papel);
  const podeAtuar = podeAtuarEmAlertas(user?.papel);

  const [situacao, setSituacao] = useState<SituacaoAlerta | ''>('aberto');
  const [tipo, setTipo] = useState<TipoAlerta | ''>('');
  const [urgencia, setUrgencia] = useState<UrgenciaAlerta | ''>('');
  const [mes, setMes] = useState('');
  const [responsavel, setResponsavel] = useState('');
  const [pagina, setPagina] = useState(1);
  const [reloadKey, setReloadKey] = useState(0);

  const [responsaveis, setResponsaveis] = useState<ResponsavelOut[]>([]);
  const [itens, setItens] = useState<Alerta[]>([]);
  const [total, setTotal] = useState(0);
  const [settledKey, setSettledKey] = useState<string | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [erroAcao, setErroAcao] = useState<string | null>(null);
  const [agindo, setAgindo] = useState<string | null>(null);
  const [dialogo, setDialogo] = useState<{ alerta: Alerta; modo: Modo } | null>(null);

  const situacaoId = useId();
  const tipoId = useId();
  const urgenciaId = useId();
  const mesId = useId();
  const responsavelId = useId();

  const queryKey = JSON.stringify({ situacao, tipo, urgencia, mes, responsavel, pagina, reloadKey });
  const loading = settledKey !== queryKey;

  const handleUnauthorized = useCallback(() => {
    clearSession();
    navigate('/entrar', { replace: true });
  }, [clearSession, navigate]);

  const recarregar = useCallback(() => {
    setReloadKey((k) => k + 1);
    window.dispatchEvent(new Event(ALERTAS_ATUALIZADOS));
  }, []);

  useEffect(() => {
    if (!gestao) return;
    const controller = new AbortController();
    listResponsaveis(controller.signal)
      .then(setResponsaveis)
      .catch(() => undefined);
    return () => controller.abort();
  }, [gestao]);

  useEffect(() => {
    let active = true;
    const controller = new AbortController();
    listarAlertas(
      {
        situacao: situacao || undefined,
        tipo: tipo || undefined,
        urgencia: urgencia || undefined,
        competencia: mesParaCompetencia(mes) || undefined,
        responsavel_id: gestao ? responsavel || undefined : undefined,
        pagina,
      },
      controller.signal,
    )
      .then((resp) => {
        if (!active) return;
        setItens(resp.itens);
        setTotal(resp.total);
        setErro(null);
      })
      .catch((error: unknown) => {
        if (!active || abortado(error)) return;
        if (error instanceof ApiError && error.status === 401) {
          handleUnauthorized();
          return;
        }
        setErro(
          error instanceof ApiError && error.status === 422
            ? 'Algum filtro está inválido.'
            : 'Não foi possível carregar os alertas.',
        );
      })
      .finally(() => {
        if (active) setSettledKey(queryKey);
      });
    return () => {
      active = false;
      controller.abort();
    };
  }, [situacao, tipo, urgencia, mes, responsavel, pagina, gestao, queryKey, handleUnauthorized]);

  const marcarVisto = async (alerta: Alerta) => {
    setAgindo(alerta.id);
    setErroAcao(null);
    try {
      await alterarSituacao(alerta.id, { situacao: 'visto' });
      recarregar();
    } catch (error) {
      setErroAcao(
        error instanceof ApiError && error.status === 409
          ? 'Este alerta mudou de situação. A lista foi atualizada.'
          : 'Não foi possível marcar como visto.',
      );
      if (error instanceof ApiError && error.status === 409) recarregar();
    } finally {
      setAgindo(null);
    }
  };

  // Abrir a ficha marca "visto" em segundo plano (spec 018, Telas).
  const aoAbrirFicha = (alerta: Alerta) => {
    if (podeAtuar && alerta.situacao === 'aberto') {
      void alterarSituacao(alerta.id, { situacao: 'visto' })
        .then(() => window.dispatchEvent(new Event(ALERTAS_ATUALIZADOS)))
        .catch(() => undefined);
    }
  };

  const temFiltro = Boolean(tipo || urgencia || mes || responsavel || situacao !== 'aberto');
  const limpar = () => {
    setSituacao('aberto');
    setTipo('');
    setUrgencia('');
    setMes('');
    setResponsavel('');
    setPagina(1);
  };

  const totalPaginas = Math.max(1, Math.ceil(total / POR_PAGINA));
  const inicio = total === 0 ? 0 : (pagina - 1) * POR_PAGINA + 1;
  const fim = Math.min(total, pagina * POR_PAGINA);

  return (
    <AppShell sectionTitle="Alertas" wide>
      <div className="page-header">
        <div>
          <h1 className="page-title">Alertas comerciais</h1>
          <p className="page-desc">
            Corretoras da carteira que pedem atenção: queda, parada e renovações.
            {podeAtuar ? '' : ' Visão somente leitura.'}
          </p>
        </div>
      </div>

      <AlertasSubnav />

      <section className="cad-filtros" aria-label="Filtros">
        <div className="cad-filtro">
          <label htmlFor={situacaoId} className="cad-filtro-label">
            Situação
          </label>
          <select
            id={situacaoId}
            className="select filter-select"
            value={situacao}
            onChange={(e) => {
              setSituacao(e.target.value as SituacaoAlerta | '');
              setPagina(1);
            }}
          >
            <option value="">Todas</option>
            {SITUACOES_ORDEM.map((s) => (
              <option key={s} value={s}>
                {SITUACAO_LABEL[s]}
              </option>
            ))}
          </select>
        </div>

        <div className="cad-filtro">
          <label htmlFor={tipoId} className="cad-filtro-label">
            Tipo
          </label>
          <select
            id={tipoId}
            className="select filter-select"
            value={tipo}
            onChange={(e) => {
              setTipo(e.target.value as TipoAlerta | '');
              setPagina(1);
            }}
          >
            <option value="">Todos</option>
            {TIPOS_ORDEM.map((t) => (
              <option key={t} value={t}>
                {TIPO_LABEL[t]}
              </option>
            ))}
          </select>
        </div>

        <div className="cad-filtro">
          <label htmlFor={urgenciaId} className="cad-filtro-label">
            Urgência
          </label>
          <select
            id={urgenciaId}
            className="select filter-select"
            value={urgencia}
            onChange={(e) => {
              setUrgencia(e.target.value as UrgenciaAlerta | '');
              setPagina(1);
            }}
          >
            <option value="">Todas</option>
            <option value="alta">Alta</option>
            <option value="normal">Normal</option>
          </select>
        </div>

        <div className="cad-filtro">
          <label htmlFor={mesId} className="cad-filtro-label">
            Competência
          </label>
          <input
            id={mesId}
            type="month"
            className="input cad-data"
            value={mes}
            onChange={(e) => {
              setMes(e.target.value);
              setPagina(1);
            }}
          />
        </div>

        {gestao ? (
          <div className="cad-filtro">
            <label htmlFor={responsavelId} className="cad-filtro-label">
              Responsável
            </label>
            <select
              id={responsavelId}
              className="select filter-select"
              value={responsavel}
              onChange={(e) => {
                setResponsavel(e.target.value);
                setPagina(1);
              }}
            >
              <option value="">Todos</option>
              {responsaveis.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.nome}
                </option>
              ))}
            </select>
          </div>
        ) : null}

        {temFiltro ? (
          <button type="button" className="btn btn-ghost btn-sm cad-limpar" onClick={limpar}>
            Limpar filtros
          </button>
        ) : null}
      </section>

      {erro ? (
        <div className="alert alert-error" role="alert">
          {IconAlert}
          <span style={{ flex: 1 }}>{erro}</span>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => setReloadKey((k) => k + 1)}
            disabled={loading}
          >
            {loading ? 'Tentando…' : 'Tentar novamente'}
          </button>
        </div>
      ) : null}

      {erroAcao ? (
        <div className="alert alert-error" role="alert">
          {IconAlert}
          <span style={{ flex: 1 }}>{erroAcao}</span>
        </div>
      ) : null}

      <div className="table-wrap">
        {loading ? (
          <div className="empty-state" role="status" aria-live="polite">
            <p className="empty-desc">Carregando alertas…</p>
          </div>
        ) : itens.length === 0 ? (
          <div className="empty-state">
            <h2 className="empty-title">
              {temFiltro ? 'Nenhum alerta encontrado' : 'Nenhum alerta na sua carteira'}
            </h2>
            {temFiltro ? (
              <>
                <p className="empty-desc">Ajuste os filtros.</p>
                <button type="button" className="btn btn-secondary" onClick={limpar}>
                  Limpar filtros
                </button>
              </>
            ) : null}
          </div>
        ) : (
          <>
            <div className="table-scroll">
              <table className="data-table cad-tabela">
                <caption className="sr-only">Alertas comerciais por corretora</caption>
                <thead>
                  <tr>
                    <th scope="col">Corretora</th>
                    <th scope="col">Tipo</th>
                    <th scope="col">Atual × referência</th>
                    <th scope="col">Limiar aplicado</th>
                    <th scope="col">Situação</th>
                    {podeAtuar ? <th scope="col" className="col-acoes">Ações</th> : null}
                  </tr>
                </thead>
                <tbody>
                  {itens.map((alerta) => {
                    const dias = diasAte(alerta.vencimento);
                    const variacao = descreverVariacao(alerta.variacao);
                    return (
                      <tr key={alerta.id}>
                        <td>
                          <div className="cad-corretora">
                            <Link
                              to={`/producao/bradesco/corretoras/${alerta.corretor.id}`}
                              className="corretor-link"
                              onClick={() => aoAbrirFicha(alerta)}
                            >
                              {alerta.corretor.nome}
                            </Link>
                            {alerta.urgencia === 'alta' ? (
                              <span className="badge badge-error">Urgente</span>
                            ) : null}
                          </div>
                          <div className="cad-sub">
                            {formatarCompetencia(alerta.competencia)}
                            {alerta.responsavel ? ` · ${alerta.responsavel.nome}` : ' · sem responsável'}
                          </div>
                        </td>
                        <td>
                          {TIPO_LABEL[alerta.tipo]}
                          {alerta.marco_dias !== null ? (
                            <div className="cad-sub">marco de {alerta.marco_dias} dias</div>
                          ) : null}
                          {dias !== null ? (
                            <div className="cad-sub">
                              {dias >= 0 ? `vence em ${dias} dias` : `venceu há ${-dias} dias`}
                            </div>
                          ) : null}
                        </td>
                        <td className="tabular">
                          {formatarValorAlerta(alerta.tipo, alerta.valor_atual)}
                          {' × '}
                          {formatarValorAlerta(alerta.tipo, alerta.valor_referencia)}
                          {variacao ? <div className="cad-sub">variação {variacao}</div> : null}
                        </td>
                        <td>{descreverLimiar(alerta.tipo, alerta.limiar_aplicado)}</td>
                        <td>
                          <SituacaoBadge situacao={alerta.situacao} />
                          {alerta.acao ? <div className="cad-sub">{ACAO_LABEL[alerta.acao]}</div> : null}
                          {alerta.motivo ? <div className="cad-sub">{MOTIVO_LABEL[alerta.motivo]}</div> : null}
                        </td>
                        {podeAtuar ? (
                          <td className="col-acoes">
                            <div className="cad-corretora">
                              {alerta.situacao === 'aberto' ? (
                                <button
                                  type="button"
                                  className="btn btn-secondary btn-sm"
                                  disabled={agindo === alerta.id}
                                  onClick={() => void marcarVisto(alerta)}
                                >
                                  Visto
                                </button>
                              ) : null}
                              {alerta.situacao === 'visto' ? (
                                <>
                                  <button
                                    type="button"
                                    className="btn btn-secondary btn-sm"
                                    onClick={() => setDialogo({ alerta, modo: 'tratado' })}
                                  >
                                    Tratado
                                  </button>
                                  <button
                                    type="button"
                                    className="btn btn-ghost btn-sm"
                                    onClick={() => setDialogo({ alerta, modo: 'descartado' })}
                                  >
                                    Descartar
                                  </button>
                                </>
                              ) : null}
                            </div>
                          </td>
                        ) : null}
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>

            <div className="pagination-bar" aria-label="Paginação dos alertas">
              <span className="tabular" aria-live="polite">
                {inicio}–{fim} de {total}
              </span>
              <div className="pagination-actions">
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  disabled={pagina <= 1}
                  onClick={() => setPagina((p) => Math.max(1, p - 1))}
                >
                  Anterior
                </button>
                <span className="tabular">
                  Página {pagina} de {totalPaginas}
                </span>
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  disabled={pagina >= totalPaginas}
                  onClick={() => setPagina((p) => Math.min(totalPaginas, p + 1))}
                >
                  Próxima
                </button>
              </div>
            </div>
          </>
        )}
      </div>

      {dialogo ? (
        <TratarDialog
          key={`${dialogo.alerta.id}-${dialogo.modo}`}
          alerta={dialogo.alerta}
          modo={dialogo.modo}
          onClose={() => setDialogo(null)}
          onSalvo={() => {
            setDialogo(null);
            recarregar();
          }}
        />
      ) : null}
    </AppShell>
  );
}
