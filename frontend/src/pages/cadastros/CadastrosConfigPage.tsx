import { useCallback, useEffect, useId, useMemo, useRef, useState, type FormEvent } from 'react';
import { ApiError } from '../../api/client';
import { useAuth } from '../../auth/AuthContext';
import { AppShell } from '../../components/AppShell';
import { IconAlert, IconCheck } from '../../components/Icons';
import { ModalDialog } from '../../components/ModalDialog';
import { SeguradoraLogoBox } from '../../components/baseCorretores/SeguradoraHeader';
import '../../components/cadastros/cadastros.css';
import { campoInvalido, mensagemErro } from '../../components/cadastros/dialogos';
import { CadastrosSubnav } from '../../components/cadastros/status';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';
import { useRouter } from '../../router';
import { obterMarcaSeguradora } from '../../utils/seguradoras';
import { alterarEnvioReal, listarConfig, salvarConfig, type ConfigSeguradora } from './api';
import { SEGURADORAS_DISPONIVEIS } from './modelosSeguradoras';

// interruptor do envio real na tela: Excelsior (017j) e Suhai (027)
const ROBOS_COM_ENVIO_REAL: ReadonlySet<string> = new Set(['excelsior', 'suhai', 'bradesco', 'mapfre']);

interface Requisitos {
  campos: string[];
  documentos: { tipo: string; max?: number }[];
}

function lerRequisitos(bruto: Record<string, unknown>): Requisitos {
  const campos = Array.isArray(bruto.campos) ? bruto.campos.map(String) : [];
  const documentos = Array.isArray(bruto.documentos)
    ? bruto.documentos.map((d) =>
        typeof d === 'object' && d !== null
          ? { tipo: String((d as { tipo?: unknown }).tipo ?? ''), max: (d as { max?: number }).max }
          : { tipo: String(d) },
      )
    : [];
  return { campos, documentos };
}

function json(valor: unknown): string {
  return JSON.stringify(valor ?? {}, null, 2);
}

function lerObjeto(textoJson: string): Record<string, unknown> | null {
  try {
    const v: unknown = JSON.parse(textoJson);
    return typeof v === 'object' && v !== null && !Array.isArray(v)
      ? (v as Record<string, unknown>)
      : null;
  } catch {
    return null;
  }
}

export function CadastrosConfigPage() {
  useDocumentTitle('Configuração de cadastro');
  const { user, clearSession } = useAuth();
  const { navigate } = useRouter();
  const isGestor = user?.papel === 'gestor';

  const [lista, setLista] = useState<ConfigSeguradora[] | null>(null);
  const [erro, setErro] = useState(false);
  const [reloadKey, setReloadKey] = useState(0);
  const [habilitando, setHabilitando] = useState(false);

  const handleUnauthorized = useCallback(() => {
    clearSession();
    navigate('/entrar', { replace: true });
  }, [clearSession, navigate]);

  useEffect(() => {
    const controller = new AbortController();
    listarConfig(controller.signal)
      .then((l) => {
        setLista(l);
        setErro(false);
      })
      .catch((error: unknown) => {
        if (error instanceof DOMException && error.name === 'AbortError') return;
        if (error instanceof ApiError && error.status === 401) {
          handleUnauthorized();
          return;
        }
        setErro(true);
      });
    return () => controller.abort();
  }, [reloadKey, handleUnauthorized]);

  return (
    <AppShell sectionTitle="Cadastros" wide>
      <div className="page-header">
        <div>
          <h1 className="page-title">Configuração por seguradora</h1>
          <p className="page-desc">
            {isGestor
              ? 'Campos e documentos que o portal pede, e os valores fixos usados no envio. Cada gravação cria uma versão nova.'
              : 'Campos e documentos que o portal pede. Só o gestor altera.'}
          </p>
        </div>
        {isGestor && !erro && lista !== null && lista.length > 0 ? (
          <button
            type="button"
            className="btn btn-primary btn-sm"
            onClick={() => setHabilitando(true)}
          >
            Habilitar seguradora
          </button>
        ) : null}
      </div>

      <CadastrosSubnav />

      {erro ? (
        <div className="alert alert-error" role="alert">
          {IconAlert}
          <span style={{ flex: 1 }}>Não foi possível carregar a configuração.</span>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => {
              setErro(false);
              setLista(null);
              setReloadKey((k) => k + 1);
            }}
          >
            Tentar novamente
          </button>
        </div>
      ) : lista === null ? (
        <div className="empty-state" role="status" aria-live="polite">
          <p className="empty-desc">Carregando configuração…</p>
        </div>
      ) : lista.length === 0 ? (
        <div className="empty-state">
          <h2 className="empty-title">Nenhuma seguradora configurada</h2>
          <p className="empty-desc">As seguradoras habilitadas para cadastro aparecem aqui.</p>
          {isGestor ? (
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => setHabilitando(true)}
            >
              Habilitar seguradora
            </button>
          ) : null}
        </div>
      ) : (
        <div className="cad-config-lista">
          {lista.map((cfg) => (
            <ConfigCard
              key={cfg.seguradora}
              cfg={cfg}
              editavel={isGestor}
              onSalvo={() => setReloadKey((k) => k + 1)}
              onUnauthorized={handleUnauthorized}
            />
          ))}
        </div>
      )}

      {habilitando ? (
        <HabilitarSeguradoraDialog
          configuradas={lista?.map((c) => c.seguradora) ?? []}
          onClose={() => setHabilitando(false)}
          onSalvo={() => {
            setHabilitando(false);
            setReloadKey((k) => k + 1);
          }}
          onUnauthorized={handleUnauthorized}
        />
      ) : null}
    </AppShell>
  );
}

function HabilitarSeguradoraDialog({
  configuradas,
  onClose,
  onSalvo,
  onUnauthorized,
}: {
  configuradas: string[];
  onClose: () => void;
  onSalvo: () => void;
  onUnauthorized: () => void;
}) {
  const configuradasSet = useMemo(() => new Set(configuradas), [configuradas]);
  const modeloInicial =
    SEGURADORAS_DISPONIVEIS.find((item) => !configuradasSet.has(item.codigo)) ??
    SEGURADORAS_DISPONIVEIS[0]!;

  const [codigo, setCodigo] = useState(modeloInicial.codigo);
  const [reqTexto, setReqTexto] = useState(() => json(modeloInicial.requisitos));
  const [fixosTexto, setFixosTexto] = useState(() => json(modeloInicial.valores_fixos));
  const [erroCampo, setErroCampo] = useState<'requisitos' | 'valores_fixos' | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [enviando, setEnviando] = useState(false);

  const formId = useId();
  const segId = useId();
  const reqId = useId();
  const fixosId = useId();
  const erroId = useId();
  const reqRef = useRef<HTMLTextAreaElement | null>(null);
  const fixosRef = useRef<HTMLTextAreaElement | null>(null);

  const jaConfigurada = configuradasSet.has(codigo);

  const selecionarSeguradora = (novoCodigo: string) => {
    setCodigo(novoCodigo);
    const modelo = SEGURADORAS_DISPONIVEIS.find((item) => item.codigo === novoCodigo);
    if (modelo) {
      setReqTexto(json(modelo.requisitos));
      setFixosTexto(json(modelo.valores_fixos));
    }
    setErro(null);
    setErroCampo(null);
  };

  const onSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const requisitos = lerObjeto(reqTexto);
    const valoresFixos = lerObjeto(fixosTexto);
    if (!requisitos || !valoresFixos) {
      setErroCampo(!requisitos ? 'requisitos' : 'valores_fixos');
      setErro('O conteúdo precisa ser um objeto JSON válido, entre chaves { }.');
      (!requisitos ? reqRef : fixosRef).current?.focus();
      return;
    }
    setEnviando(true);
    setErro(null);
    setErroCampo(null);
    try {
      await salvarConfig(codigo, { requisitos, valores_fixos: valoresFixos });
      onSalvo();
    } catch (error: unknown) {
      if (error instanceof ApiError && error.status === 401) {
        onUnauthorized();
        return;
      }
      const campo = campoInvalido(error, ['requisitos', 'valores_fixos'] as const);
      setErroCampo(campo);
      setErro(
        mensagemErro(error, 'habilitar a seguradora', {
          requisitos: 'Requisitos (JSON)',
          valores_fixos: 'Valores fixos (JSON)',
        }),
      );
      if (campo) (campo === 'requisitos' ? reqRef : fixosRef).current?.focus();
    } finally {
      setEnviando(false);
    }
  };

  return (
    <ModalDialog
      open
      size="wide"
      title="Habilitar seguradora"
      description="Escolha a seguradora, revise o modelo de requisitos e valores fixos e salve."
      onClose={onClose}
      footer={
        <>
          <button type="button" className="btn btn-secondary" onClick={onClose} disabled={enviando}>
            Cancelar
          </button>
          <button
            type="submit"
            form={formId}
            className="btn btn-primary"
            disabled={enviando}
            aria-busy={enviando}
          >
            {enviando ? 'Salvando…' : 'Salvar configuração'}
          </button>
        </>
      }
    >
      <form id={formId} className="form-stack" onSubmit={onSubmit} noValidate>
        {erro ? (
          <div className="alert alert-error" role="alert" id={erroId}>
            {IconAlert}
            <span>{erro}</span>
          </div>
        ) : null}

        <div className="field">
          <label htmlFor={segId} className="field-label">
            Seguradora
          </label>
          <select
            id={segId}
            className="select"
            value={codigo}
            disabled={enviando}
            onChange={(e) => selecionarSeguradora(e.target.value)}
          >
            {SEGURADORAS_DISPONIVEIS.map((item) => (
              <option key={item.codigo} value={item.codigo}>
                {item.nome}
                {configuradasSet.has(item.codigo) ? ' (já configurada)' : ''}
              </option>
            ))}
          </select>
        </div>

        {jaConfigurada ? (
          <div className="alert alert-warn" role="note">
            <span>
              Esta seguradora já está configurada. Salvar por aqui cria uma nova versão com o
              conteúdo abaixo.
            </span>
          </div>
        ) : null}

        <div className="cad-config-grid">
          <div className="field">
            <label htmlFor={reqId} className="field-label">
              Requisitos (JSON)
            </label>
            <textarea
              id={reqId}
              ref={reqRef}
              className="textarea cad-json"
              spellCheck={false}
              value={reqTexto}
              aria-invalid={erroCampo === 'requisitos'}
              aria-describedby={erroCampo === 'requisitos' ? erroId : undefined}
              onChange={(e) => setReqTexto(e.target.value)}
            />
            <span className="field-hint">
              {'{"campos": [...], "documentos": [{"tipo": "...", "max": 1}]}'}
            </span>
          </div>
          <div className="field">
            <label htmlFor={fixosId} className="field-label">
              Valores fixos (JSON)
            </label>
            <textarea
              id={fixosId}
              ref={fixosRef}
              className="textarea cad-json"
              spellCheck={false}
              value={fixosTexto}
              aria-invalid={erroCampo === 'valores_fixos'}
              aria-describedby={erroCampo === 'valores_fixos' ? erroId : undefined}
              onChange={(e) => setFixosTexto(e.target.value)}
            />
            <span className="field-hint">Enviados iguais em todo cadastro desta seguradora.</span>
          </div>
        </div>
      </form>
    </ModalDialog>
  );
}

function ConfigCard({
  cfg,
  editavel,
  onSalvo,
  onUnauthorized,
}: {
  cfg: ConfigSeguradora;
  editavel: boolean;
  onSalvo: () => void;
  onUnauthorized: () => void;
}) {
  const marca = obterMarcaSeguradora(cfg.seguradora);
  const req = lerRequisitos(cfg.requisitos);
  const [editando, setEditando] = useState(false);
  const [reqTexto, setReqTexto] = useState(() => json(cfg.requisitos));
  const [fixosTexto, setFixosTexto] = useState(() => json(cfg.valores_fixos));
  const [erroCampo, setErroCampo] = useState<'requisitos' | 'valores_fixos' | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [salvo, setSalvo] = useState(false);
  const [enviando, setEnviando] = useState(false);
  const tituloId = useId();
  const reqId = useId();
  const fixosId = useId();
  const erroId = useId();
  const reqRef = useRef<HTMLTextAreaElement | null>(null);
  const fixosRef = useRef<HTMLTextAreaElement | null>(null);

  const abrir = () => {
    setReqTexto(json(cfg.requisitos));
    setFixosTexto(json(cfg.valores_fixos));
    setErro(null);
    setErroCampo(null);
    setSalvo(false);
    setEditando(true);
  };

  const onSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const requisitos = lerObjeto(reqTexto);
    const valoresFixos = lerObjeto(fixosTexto);
    if (!requisitos || !valoresFixos) {
      setErroCampo(!requisitos ? 'requisitos' : 'valores_fixos');
      setErro('O conteúdo precisa ser um objeto JSON válido, entre chaves { }.');
      (!requisitos ? reqRef : fixosRef).current?.focus();
      return;
    }
    setEnviando(true);
    setErro(null);
    setErroCampo(null);
    try {
      await salvarConfig(cfg.seguradora, { requisitos, valores_fixos: valoresFixos });
      setEditando(false);
      setSalvo(true);
      onSalvo();
    } catch (error: unknown) {
      if (error instanceof ApiError && error.status === 401) {
        onUnauthorized();
        return;
      }
      const campo = campoInvalido(error, ['requisitos', 'valores_fixos'] as const);
      setErroCampo(campo);
      setErro(
        mensagemErro(error, 'salvar a configuração', {
          requisitos: 'Requisitos (JSON)',
          valores_fixos: 'Valores fixos (JSON)',
        }),
      );
      if (campo) (campo === 'requisitos' ? reqRef : fixosRef).current?.focus();
    } finally {
      setEnviando(false);
    }
  };

  return (
    <section className="surface-card" aria-labelledby={tituloId}>
      <div className="cad-par-head">
        <div className="cad-par-titulo">
          <SeguradoraLogoBox nome={marca.nome} logo={marca.logo} sigla={marca.sigla} size="compact" />
          <h2 id={tituloId} className="surface-card-title">
            {marca.nome}
          </h2>
          <div className="cad-config-meta">
            <span className="badge badge-neutral tabular">Versão {cfg.versao}</span>
            <span className={cfg.disparo_automatico ? 'badge badge-success' : 'badge badge-neutral'}>
              Disparo automático {cfg.disparo_automatico ? 'ligado' : 'desligado'}
            </span>
            <span className={cfg.envio_real_ativo ? 'badge badge-warn' : 'badge badge-neutral'}>
              Envio real {cfg.envio_real_ativo ? 'ativo' : 'inativo'}
            </span>
          </div>
        </div>
        {editavel && !editando ? (
          <button type="button" className="btn btn-secondary btn-sm" onClick={abrir}>
            Editar
          </button>
        ) : null}
      </div>

      {salvo ? (
        <div className="alert alert-success" role="status">
          {IconCheck}
          <span>Configuração salva. A versão nova vale para os próximos pedidos.</span>
        </div>
      ) : null}

      {editavel && ROBOS_COM_ENVIO_REAL.has(cfg.seguradora) ? (
        <EnvioReal cfg={cfg} onSalvo={onSalvo} onUnauthorized={onUnauthorized} />
      ) : null}

      {editando ? (
        <form className="form-stack" onSubmit={onSubmit} noValidate>
          {erro ? (
            <div className="alert alert-error" role="alert" id={erroId}>
              {IconAlert}
              <span>{erro}</span>
            </div>
          ) : null}
          <div className="cad-config-grid">
            <div className="field">
              <label htmlFor={reqId} className="field-label">
                Requisitos (JSON)
              </label>
              <textarea
                id={reqId}
                ref={reqRef}
                className="textarea cad-json"
                spellCheck={false}
                value={reqTexto}
                aria-invalid={erroCampo === 'requisitos'}
                aria-describedby={erroCampo === 'requisitos' ? erroId : undefined}
                onChange={(e) => setReqTexto(e.target.value)}
              />
              <span className="field-hint">
                {'{"campos": [...], "documentos": [{"tipo": "...", "max": 1}]}'}
              </span>
            </div>
            <div className="field">
              <label htmlFor={fixosId} className="field-label">
                Valores fixos (JSON)
              </label>
              <textarea
                id={fixosId}
                ref={fixosRef}
                className="textarea cad-json"
                spellCheck={false}
                value={fixosTexto}
                aria-invalid={erroCampo === 'valores_fixos'}
                aria-describedby={erroCampo === 'valores_fixos' ? erroId : undefined}
                onChange={(e) => setFixosTexto(e.target.value)}
              />
              <span className="field-hint">Enviados iguais em todo cadastro desta seguradora.</span>
            </div>
          </div>
          <div className="cad-acoes-form">
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => setEditando(false)}
              disabled={enviando}
            >
              Cancelar
            </button>
            <button type="submit" className="btn btn-primary" disabled={enviando} aria-busy={enviando}>
              {enviando ? 'Salvando…' : 'Salvar nova versão'}
            </button>
          </div>
        </form>
      ) : (
        <div className="cad-config-grid">
          <div>
            <h3 className="field-label">Campos pedidos</h3>
            {req.campos.length ? (
              <ul className="cad-lista-simples">
                {req.campos.map((c) => (
                  <li key={c}>{c}</li>
                ))}
              </ul>
            ) : (
              <p className="surface-card-desc">Nenhum campo além do básico.</p>
            )}
          </div>
          <div>
            <h3 className="field-label">Documentos pedidos</h3>
            {req.documentos.length ? (
              <ul className="cad-lista-simples">
                {req.documentos.map((d) => (
                  <li key={d.tipo}>
                    {d.tipo}
                    {d.max ? ` (até ${d.max})` : ''}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="surface-card-desc">Nenhum documento.</p>
            )}
          </div>
          {editavel && cfg.valores_fixos !== undefined ? (
            <div>
              <h3 className="field-label">Valores fixos</h3>
              <pre className="cad-pre">{json(cfg.valores_fixos)}</pre>
            </div>
          ) : null}
        </div>
      )}
    </section>
  );
}

// Spec 017j: só o gestor liga o envio real; desligar vale na hora e cancela a fila do robô.
function EnvioReal({
  cfg,
  onSalvo,
  onUnauthorized,
}: {
  cfg: ConfigSeguradora;
  onSalvo: () => void;
  onUnauthorized: () => void;
}) {
  const [aberto, setAberto] = useState(false);
  const [enviando, setEnviando] = useState(false);
  const [erro, setErro] = useState<string | null>(null);
  const [feito, setFeito] = useState<string | null>(null);
  const ligar = !cfg.envio_real_ativo;

  async function aplicar() {
    setEnviando(true);
    setErro(null);
    try {
      const r = await alterarEnvioReal(cfg.seguradora, ligar);
      setFeito(
        r.envio_real_ativo
          ? 'Envio real ligado. Prepare de novo as prévias antes de confirmar.'
          : `Envio real desligado. Envios cancelados na fila: ${r.execucoes_canceladas}.`,
      );
      setAberto(false);
      onSalvo();
    } catch (error: unknown) {
      if (error instanceof ApiError && error.status === 401) {
        onUnauthorized();
        return;
      }
      setErro(mensagemErro(error, ligar ? 'ligar o envio real' : 'desligar o envio real'));
    } finally {
      setEnviando(false);
    }
  }

  return (
    <div className="cad-acoes-form">
      {feito ? (
        <div className="alert alert-success" role="status">
          {IconCheck}
          <span>{feito}</span>
        </div>
      ) : null}
      <button
        type="button"
        className={ligar ? 'btn btn-secondary btn-sm' : 'btn btn-danger btn-sm'}
        onClick={() => {
          setErro(null);
          setAberto(true);
        }}
      >
        {ligar ? 'Ligar envio real' : 'Desligar envio real'}
      </button>
      {aberto ? (
        <ModalDialog
          open
          title={ligar ? 'Ligar envio real do robô' : 'Desligar envio real do robô'}
          description={
            ligar
              ? 'O robô passa a poder clicar em Finalizar no site da seguradora depois do "Confirmar envio".'
              : 'Vale na hora: os envios na fila que ainda não clicaram são cancelados.'
          }
          onClose={() => setAberto(false)}
          footer={
            <>
              <button
                type="button"
                className="btn btn-secondary"
                onClick={() => setAberto(false)}
                disabled={enviando}
              >
                Cancelar
              </button>
              <button
                type="button"
                className="btn btn-primary"
                disabled={enviando}
                aria-busy={enviando}
                onClick={() => void aplicar()}
              >
                {ligar ? 'Ligar' : 'Desligar'}
              </button>
            </>
          }
        >
          {erro ? (
            <div className="alert alert-error" role="alert">
              {IconAlert}
              <span>{erro}</span>
            </div>
          ) : null}
          <p>A mudança gera uma versão nova da configuração e fica na auditoria.</p>
        </ModalDialog>
      ) : null}
    </div>
  );
}
