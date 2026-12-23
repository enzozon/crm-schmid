import { useCallback, useEffect, useId, useState, type FormEvent } from 'react';
import { ApiError } from '../../api/client';
import { useAuth } from '../../auth/AuthContext';
import { AppShell } from '../../components/AppShell';
import { IconAlert, IconPlus, IconShield } from '../../components/Icons';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';
import { useRouter } from '../../router';
import {
  alterarConfiguracao,
  lerConfiguracao,
  type ChaveData,
  type Configuracao,
  type ConfiguracaoPatch,
  type Vigencia,
  type VigenciaNova,
} from './api';
import { ColetaBradesco } from './ColetaBradesco';
import { Carregando, EstadoVazio } from './ui';

const CHAVES: { chave: ChaveData; rotulo: string }[] = [
  { chave: 'inicio_programa', rotulo: 'Início do programa' },
  { chave: 'inicio_ponto', rotulo: 'Início do ponto' },
  { chave: 'referencia_recorrencia', rotulo: 'Referência da recorrência' },
];

const TIPO_LABEL: Record<Vigencia['tipo'], string> = {
  ponto: 'Ponto',
  acumulado: 'Acumulado',
  produto: 'Carteira de produto',
};

function dataBR(iso: string | null | undefined): string {
  if (!iso) return '—';
  const [a, m, d] = iso.slice(0, 10).split('-');
  return `${d}/${m}/${a}`;
}

function mensagem(e: unknown): string {
  if (e instanceof ApiError) return e.detail ?? e.message;
  return 'Não foi possível salvar. Tente de novo.';
}

/** Data vigente de cada chave: a mais recente do histórico (a API devolve em ordem de id). */
function datasVigentes(cfg: Configuracao): Partial<Record<ChaveData, string>> {
  const saida: Partial<Record<ChaveData, string>> = {};
  for (const d of cfg.datas) saida[d.chave] = d.valor;
  return saida;
}

export function MetasConfigPage() {
  useDocumentTitle('Configuração de metas e ponto');
  const { clearSession } = useAuth();
  const { navigate } = useRouter();
  const [cfg, setCfg] = useState<Configuracao | null>(null);
  const [estado, setEstado] = useState<'carregando' | 'ok' | 'sem-acesso' | 'erro'>('carregando');
  const [reload, setReload] = useState(0);
  const [aviso, setAviso] = useState<{ tipo: 'ok' | 'erro'; texto: string } | null>(null);

  const sair = useCallback(() => {
    clearSession();
    navigate('/entrar', { replace: true });
  }, [clearSession, navigate]);

  useEffect(() => {
    const c = new AbortController();
    lerConfiguracao(c.signal)
      .then((r) => {
        setCfg(r);
        setEstado(r.editor ? 'ok' : 'sem-acesso');
      })
      .catch((e: unknown) => {
        if (e instanceof DOMException && e.name === 'AbortError') return;
        if (e instanceof ApiError && e.status === 401) return sair();
        setEstado(e instanceof ApiError && (e.status === 403 || e.status === 404) ? 'sem-acesso' : 'erro');
      });
    return () => c.abort();
  }, [reload, sair]);

  const salvar = async (patch: Partial<ConfiguracaoPatch>, texto: string): Promise<ResultadoSalvar> => {
    setAviso(null);
    try {
      setCfg(await alterarConfiguracao(patch));
      setAviso({ tipo: 'ok', texto });
      return { ok: true };
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) {
        sair();
        return { ok: false };
      }
      const erroTexto = mensagem(e);
      setAviso({ tipo: 'erro', texto: erroTexto });
      return { ok: false, erro: erroTexto };
    }
  };

  return (
    <AppShell sectionTitle="Metas e ponto" wide>
      <div className="page-header">
        <div>
          <h1 className="page-title">Configuração de metas e ponto</h1>
          <p className="page-desc">
            Quem participa do ponto, do acumulado e da carteira de produtos, com as vigências e as datas do programa.
          </p>
        </div>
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

      {estado === 'sem-acesso' ? (
        <EstadoVazio
          icone={IconShield}
          titulo="Só o editor de metas e ponto"
          desc="Esta configuração é restrita ao editor de metas e ponto."
        />
      ) : estado === 'erro' ? (
        <div className="alert alert-error" role="alert">
          {IconAlert}
          <span style={{ flex: 1 }}>Não foi possível carregar a configuração.</span>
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
      ) : estado === 'carregando' || !cfg ? (
        <Carregando rotulo="Carregando configuração…" alturas={[150, 320]} />
      ) : (
        <div className="mp-stack">
          <DatasPrograma key={cfg.datas.length} cfg={cfg} onSalvar={salvar} />
          <Vigencias cfg={cfg} onSalvar={salvar} />
          <ColetaBradesco />
        </div>
      )}
    </AppShell>
  );
}

type ResultadoSalvar = { ok: true } | { ok: false; erro?: string };
type Salvar = (patch: Partial<ConfiguracaoPatch>, texto: string) => Promise<ResultadoSalvar>;

function DatasPrograma({ cfg, onSalvar }: { cfg: Configuracao; onSalvar: Salvar }) {
  const vigentes = datasVigentes(cfg);
  const [valores, setValores] = useState(vigentes);
  const [enviando, setEnviando] = useState(false);
  const alteradas = Object.fromEntries(
    CHAVES.filter(({ chave }) => valores[chave] && valores[chave] !== vigentes[chave]).map(({ chave }) => [
      chave,
      valores[chave],
    ]),
  ) as Partial<Record<ChaveData, string>>;

  const enviar = async (e: FormEvent) => {
    e.preventDefault();
    setEnviando(true);
    await onSalvar({ datas: alteradas }, 'Datas do programa salvas.');
    setEnviando(false);
  };

  return (
    <section className="surface-card mp-card" aria-labelledby="metas-datas">
      <div>
        <h2 className="mp-card-title" id="metas-datas">
          Datas do programa
        </h2>
        <p className="surface-card-desc">Cada alteração entra no histórico; vale a mais recente.</p>
      </div>
      <form className="form-stack" onSubmit={(e) => void enviar(e)}>
        <div className="mp-form-row">
          {CHAVES.map(({ chave, rotulo }) => (
            <label className="field" key={chave}>
              <span className="field-label">{rotulo}</span>
              <input
                className="input"
                type="date"
                value={valores[chave] ?? ''}
                onChange={(e) => setValores((v) => ({ ...v, [chave]: e.target.value }))}
              />
            </label>
          ))}
        </div>
        <div className="mp-form-acoes">
          <button
            type="submit"
            className="btn btn-primary"
            disabled={enviando || Object.keys(alteradas).length === 0}
            aria-busy={enviando}
          >
            Salvar datas
          </button>
        </div>
      </form>
    </section>
  );
}

const NOVA_VAZIA = {
  tipo: 'ponto' as Vigencia['tipo'],
  usuario_id: '',
  seguradora_codigo: '',
  produto: '',
  active_from: '',
  active_until: '',
};

function Vigencias({ cfg, onSalvar }: { cfg: Configuracao; onSalvar: Salvar }) {
  const formId = useId();
  const [nova, setNova] = useState(NOVA_VAZIA);
  const [encerrar, setEncerrar] = useState<Record<string, string>>({});
  const [erro, setErro] = useState<string | null>(null);
  const [enviando, setEnviando] = useState(false);
  const nome = (id: string) => cfg.pessoas.find((p) => p.id === id)?.nome ?? '—';
  const seguradora = (codigo: string | null) =>
    codigo ? (cfg.seguradoras.find((s) => s.codigo === codigo)?.nome ?? codigo) : '—';
  const pessoasForm = nova.tipo === 'ponto' ? cfg.pessoas : cfg.pessoas.filter((p) => p.comercial_ativo);

  const adicionar = async (e: FormEvent) => {
    e.preventDefault();
    setErro(null);
    if (!nova.usuario_id || !nova.active_from) return setErro('Escolha a pessoa e o início da vigência.');
    if (nova.tipo !== 'ponto' && !nova.seguradora_codigo) return setErro('Escolha a seguradora.');
    if (nova.tipo === 'produto' && !nova.produto.trim()) return setErro('Informe o produto.');
    const corpo: VigenciaNova = {
      tipo: nova.tipo,
      usuario_id: nova.usuario_id,
      seguradora_codigo: nova.tipo === 'ponto' ? null : nova.seguradora_codigo,
      produto: nova.tipo === 'produto' ? nova.produto.trim() : null,
      active_from: nova.active_from,
      active_until: nova.active_until || null,
    };
    setEnviando(true);
    const res = await onSalvar({ vigencias_novas: [corpo] }, 'Vigência incluída.');
    if (res.ok) setNova(NOVA_VAZIA);
    else if (res.erro) setErro(res.erro);
    setEnviando(false);
  };

  const encerrarVigencia = async (v: Vigencia) => {
    const fim = encerrar[v.id];
    if (!fim) return;
    setEnviando(true);
    await onSalvar({ vigencias_encerrar: [{ id: v.id, active_until: fim }] }, 'Vigência encerrada.');
    setEnviando(false);
  };

  return (
    <section className="surface-card mp-card" aria-labelledby="metas-vigencias">
      <div>
        <h2 className="mp-card-title" id="metas-vigencias">
          Participação e vigências
        </h2>
        <p className="surface-card-desc">
          Editor e código comercial não se alteram aqui (só pela CLI). Encerrar a vigência de ponto mantém a leitura do
          histórico.
        </p>
      </div>

      {cfg.vigencias.length === 0 ? (
        <p className="mp-vazio">Nenhuma vigência cadastrada.</p>
      ) : (
        <div className="table-scroll mp-tabela">
          <table role="table" className="data-table tabela-bloco-movel">
            <thead role="rowgroup">
              <tr role="row">
                <th role="columnheader" scope="col">Pessoa</th>
                <th role="columnheader" scope="col">Tipo</th>
                <th role="columnheader" scope="col">Seguradora</th>
                <th role="columnheader" scope="col">Produto</th>
                <th role="columnheader" scope="col">De</th>
                <th role="columnheader" scope="col">Até</th>
                <th role="columnheader" scope="col" className="mp-acoes">Encerrar em</th>
              </tr>
            </thead>
            <tbody role="rowgroup">
              {cfg.vigencias.map((v) => (
                <tr role="row" key={v.id}>
                  <td role="cell" className="mp-nome" data-rotulo="Pessoa">{nome(v.usuario_id)}</td>
                  <td role="cell" data-rotulo="Tipo">
                    <span className="badge badge-neutral">{TIPO_LABEL[v.tipo]}</span>
                  </td>
                  <td role="cell" data-rotulo="Seguradora">{seguradora(v.seguradora_codigo)}</td>
                  <td role="cell" data-rotulo="Produto">{v.produto ?? '—'}</td>
                  <td role="cell" className="tabular" data-rotulo="De">{dataBR(v.active_from)}</td>
                  <td role="cell" className="tabular" data-rotulo="Até">
                    {v.active_until ? dataBR(v.active_until) : <span className="badge badge-success">em aberto</span>}
                  </td>
                  <td
                    role="cell"
                    className="mp-acoes bloco-acoes"
                    data-rotulo={v.active_until ? undefined : 'Encerrar em'}
                  >
                    {v.active_until ? null : (
                      <span className="row-actions">
                        <input
                          className="input"
                          style={{ width: 150 }}
                          type="date"
                          aria-label={`Fim da vigência de ${nome(v.usuario_id)}`}
                          min={v.active_from}
                          value={encerrar[v.id] ?? ''}
                          onChange={(e) => setEncerrar((m) => ({ ...m, [v.id]: e.target.value }))}
                        />
                        <button
                          type="button"
                          className="btn btn-secondary btn-sm"
                          disabled={enviando || !encerrar[v.id]}
                          onClick={() => void encerrarVigencia(v)}
                        >
                          Encerrar
                        </button>
                      </span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <form id={formId} className="mp-painel" onSubmit={(e) => void adicionar(e)} noValidate>
        <h3 className="mp-subtitulo" style={{ margin: 0 }}>
          Nova vigência
        </h3>
        <div className="mp-form-row">
          <label className="field">
            <span className="field-label">Pessoa</span>
            <select
              className="select"
              value={nova.usuario_id}
              onChange={(e) => setNova((n) => ({ ...n, usuario_id: e.target.value }))}
            >
              <option value="">Escolha…</option>
              {pessoasForm.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.nome}
                  {p.codigo_comercial ? ` (${p.codigo_comercial})` : ''}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span className="field-label">Tipo</span>
            <select
              className="select"
              value={nova.tipo}
              onChange={(e) => {
                const tipo = e.target.value as Vigencia['tipo'];
                setNova((n) => {
                  const mantem =
                    tipo === 'ponto' || cfg.pessoas.some((p) => p.id === n.usuario_id && p.comercial_ativo);
                  return { ...n, tipo, usuario_id: mantem ? n.usuario_id : '' };
                });
              }}
            >
              {(Object.keys(TIPO_LABEL) as Vigencia['tipo'][]).map((t) => (
                <option key={t} value={t}>
                  {TIPO_LABEL[t]}
                </option>
              ))}
            </select>
          </label>
          {nova.tipo !== 'ponto' ? (
            <label className="field">
              <span className="field-label">Seguradora</span>
              <select
                className="select"
                value={nova.seguradora_codigo}
                onChange={(e) => setNova((n) => ({ ...n, seguradora_codigo: e.target.value }))}
              >
                <option value="">Escolha…</option>
                {cfg.seguradoras.map((s) => (
                  <option key={s.codigo} value={s.codigo}>
                    {s.nome}
                  </option>
                ))}
              </select>
            </label>
          ) : null}
          {nova.tipo === 'produto' ? (
            <label className="field">
              <span className="field-label">Produto</span>
              <input
                className="input"
                maxLength={120}
                value={nova.produto}
                onChange={(e) => setNova((n) => ({ ...n, produto: e.target.value }))}
              />
            </label>
          ) : null}
          <label className="field">
            <span className="field-label">De</span>
            <input
              className="input"
              type="date"
              value={nova.active_from}
              onChange={(e) => setNova((n) => ({ ...n, active_from: e.target.value }))}
            />
          </label>
          <label className="field">
            <span className="field-label">Até (opcional)</span>
            <input
              className="input"
              type="date"
              value={nova.active_until}
              onChange={(e) => setNova((n) => ({ ...n, active_until: e.target.value }))}
            />
          </label>
        </div>
        <div className="mp-form-acoes">
          <button type="submit" className="btn btn-primary" disabled={enviando}>
            {IconPlus}
            Incluir
          </button>
        </div>
        {erro ? (
          <p className="field-error" role="alert">
            {erro}
          </p>
        ) : null}
      </form>
    </section>
  );
}
