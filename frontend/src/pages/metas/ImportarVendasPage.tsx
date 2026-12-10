import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { ApiError } from '../../api/client';
import { useAuth } from '../../auth/AuthContext';
import { AppShell } from '../../components/AppShell';
import { IconAlert } from '../../components/Icons';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';
import { useRouter } from '../../router';
import { hojeSP } from '../ponto/api';
import {
  baixarModelo,
  confirmarPrevia,
  lerConfiguracao,
  previaAcumulado,
  previaVendas,
  type Configuracao,
  type Contagens,
  type Corte,
  type Previa,
} from './api';

const CAMPOS = ['data', 'seguradora', 'comercial', 'id_venda', 'valor', 'produto'] as const;

function mensagem(e: unknown): string {
  if (e instanceof ApiError) return e.detail ?? e.message;
  return 'Não foi possível concluir. Tente de novo.';
}

const resumo = (c: Contagens) => `${c.novos} novas, ${c.alterados} alteradas, ${c.iguais} iguais`;

export function ImportarVendasPage() {
  useDocumentTitle('Importar vendas');
  const { clearSession, user } = useAuth();
  const { navigate } = useRouter();
  const [cfg, setCfg] = useState<Configuracao | null>(null);
  const [estado, setEstado] = useState<'carregando' | 'ok' | 'sem-acesso' | 'erro'>('carregando');
  const [reload, setReload] = useState(0);
  const [aviso, setAviso] = useState<{ tipo: 'ok' | 'erro'; texto: string } | null>(null);
  const [previa, setPrevia] = useState<{ previa: Previa; origem: string } | null>(null);
  const [enviando, setEnviando] = useState(false);

  const sair = useCallback(() => {
    clearSession();
    navigate('/entrar', { replace: true });
  }, [clearSession, navigate]);

  useEffect(() => {
    const c = new AbortController();
    lerConfiguracao(c.signal)
      .then((r) => {
        setCfg(r);
        setEstado(r.codigo_comercial ? 'ok' : 'sem-acesso');
      })
      .catch((e: unknown) => {
        if (e instanceof DOMException && e.name === 'AbortError') return;
        if (e instanceof ApiError && e.status === 401) return sair();
        setEstado(e instanceof ApiError && (e.status === 403 || e.status === 404) ? 'sem-acesso' : 'erro');
      });
    return () => c.abort();
  }, [reload, sair]);

  /** Roda a chamada com aviso de erro; 401 encerra a sessão. */
  const tentar = async <T,>(acao: () => Promise<T>): Promise<T | null> => {
    setAviso(null);
    setEnviando(true);
    try {
      return await acao();
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) sair();
      else setAviso({ tipo: 'erro', texto: mensagem(e) });
      return null;
    } finally {
      setEnviando(false);
    }
  };

  const gerarPrevia = async (acao: () => Promise<Previa>, origem: string) => {
    setPrevia(null);
    const p = await tentar(acao);
    if (p) setPrevia({ previa: p, origem });
  };

  const confirmar = async () => {
    if (!previa) return;
    const r = await tentar(() => confirmarPrevia(previa.previa.id));
    if (r) {
      setPrevia(null);
      setAviso({ tipo: 'ok', texto: `Importação confirmada: ${resumo(r)}.` });
    }
  };

  return (
    <AppShell sectionTitle="Metas e ponto" wide>
      <div className="page-header">
        <div>
          <h1 className="page-title">Importar vendas</h1>
          <p className="page-desc">
            Suas vendas por arquivo (CSV ou XLSX) ou o acumulado manual por seguradora. Nada é gravado antes de confirmar
            a prévia.
          </p>
        </div>
        {estado === 'ok' ? (
          <button type="button" className="btn btn-secondary btn-sm" onClick={() => void tentar(baixarModelo)}>
            Baixar modelo CSV
          </button>
        ) : null}
      </div>

      {aviso ? (
        <div className={aviso.tipo === 'ok' ? 'alert alert-success' : 'alert alert-error'} role="alert">
          {aviso.tipo === 'erro' ? IconAlert : null}
          <span>{aviso.texto}</span>
        </div>
      ) : null}

      {estado === 'sem-acesso' ? (
        <div className="empty-state">
          <h2 className="empty-title">Só quem tem código comercial</h2>
          <p className="empty-desc">A importação de vendas é feita pelo próprio comercial titular.</p>
        </div>
      ) : estado === 'erro' ? (
        <div className="alert alert-error" role="alert">
          {IconAlert}
          <span style={{ flex: 1 }}>Não foi possível carregar a importação.</span>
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
        <div className="empty-state" role="status" aria-live="polite">
          <p className="empty-desc">Carregando…</p>
        </div>
      ) : (
        <>
          {previa ? (
            <section className="surface-card" aria-labelledby="metas-previa">
              <h2 className="surface-card-title" id="metas-previa">
                Prévia — {previa.origem}
              </h2>
              <p className="surface-card-desc">{resumo(previa.previa)}. A prévia expira em 1 hora.</p>
              <div style={{ display: 'flex', gap: 8 }}>
                <button type="button" className="btn btn-secondary btn-sm" onClick={() => setPrevia(null)}>
                  Descartar
                </button>
                <button type="button" className="btn btn-primary btn-sm" disabled={enviando} onClick={() => void confirmar()}>
                  Confirmar importação
                </button>
              </div>
            </section>
          ) : null}
          <ArquivoVendas
            codigo={cfg.codigo_comercial ?? ''}
            enviando={enviando}
            onPrevia={(arquivo, o) => void gerarPrevia(() => previaVendas(arquivo, o), arquivo.name)}
          />
          <AcumuladoManual
            seguradoras={cfg.seguradoras}
            vigencias={cfg.vigencias.filter((v) => v.tipo === 'acumulado' && v.usuario_id === user?.id)}
            enviando={enviando}
            onPrevia={(c) => void gerarPrevia(() => previaAcumulado(c), 'acumulado manual')}
          />
        </>
      )}
    </AppShell>
  );
}

function ArquivoVendas({
  codigo,
  enviando,
  onPrevia,
}: {
  codigo: string;
  enviando: boolean;
  onPrevia: (arquivo: File, o: { aba?: string; cabecalho: number; colunas: Record<string, string> }) => void;
}) {
  const [arquivo, setArquivo] = useState<File | null>(null);
  const [aba, setAba] = useState('');
  const [cabecalho, setCabecalho] = useState('1');
  const [colunas, setColunas] = useState<Record<string, string>>({});
  const [erro, setErro] = useState<string | null>(null);

  const enviar = (e: FormEvent) => {
    e.preventDefault();
    setErro(null);
    if (!arquivo) return setErro('Escolha o arquivo CSV ou XLSX.');
    const linha = Number(cabecalho);
    if (!Number.isInteger(linha) || linha < 1 || linha > 5000) return setErro('A linha do cabeçalho vai de 1 a 5000.');
    const mapa = Object.fromEntries(Object.entries(colunas).filter(([, v]) => v.trim()).map(([k, v]) => [k, v.trim()]));
    onPrevia(arquivo, { aba: aba.trim() || undefined, cabecalho: linha, colunas: mapa });
  };

  return (
    <section className="surface-card" aria-labelledby="metas-arquivo">
      <h2 className="surface-card-title" id="metas-arquivo">
        Arquivo de vendas
      </h2>
      <p className="surface-card-desc">
        CSV com ponto e vírgula (até 1 MiB) ou XLSX (até 5 MiB), até 5.000 vendas. A coluna comercial deve trazer o seu
        código ({codigo}); datas em AAAA-MM-DD.
      </p>
      <form className="form-stack" onSubmit={enviar} noValidate>
        <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', alignItems: 'flex-end' }}>
          <label className="field">
            <span className="field-label">Arquivo</span>
            <input
              className="input"
              type="file"
              accept=".csv,.xlsx"
              onChange={(e) => setArquivo(e.target.files?.[0] ?? null)}
            />
          </label>
          <label className="field">
            <span className="field-label">Aba (XLSX, opcional)</span>
            <input className="input" value={aba} onChange={(e) => setAba(e.target.value)} />
          </label>
          <label className="field">
            <span className="field-label">Linha do cabeçalho</span>
            <input className="input" inputMode="numeric" value={cabecalho} onChange={(e) => setCabecalho(e.target.value)} />
          </label>
        </div>
        <details>
          <summary>Colunas com outro título</summary>
          <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', marginTop: 8 }}>
            {CAMPOS.map((c) => (
              <label className="field" key={c}>
                <span className="field-label">Coluna de {c}</span>
                <input
                  className="input"
                  placeholder={c}
                  value={colunas[c] ?? ''}
                  onChange={(e) => setColunas((m) => ({ ...m, [c]: e.target.value }))}
                />
              </label>
            ))}
          </div>
        </details>
        <div>
          <button type="submit" className="btn btn-primary btn-sm" disabled={enviando}>
            Gerar prévia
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

function AcumuladoManual({
  seguradoras,
  vigencias,
  enviando,
  onPrevia,
}: {
  seguradoras: Configuracao['seguradoras'];
  /** vigências de acumulado do próprio comercial */
  vigencias: Configuracao['vigencias'];
  enviando: boolean;
  onPrevia: (c: Corte) => void;
}) {
  const [f, setF] = useState({ seguradora: '', data: hojeSP(), produtos: '', origem: 'manual', total: '' });
  const [erro, setErro] = useState<string | null>(null);
  // Só as seguradoras com acumulado vigente na data do corte; o backend recusa as demais (403).
  const habilitadas = seguradoras.filter((s) =>
    vigencias.some(
      (v) =>
        v.seguradora_codigo === s.codigo && v.active_from <= f.data && (v.active_until == null || v.active_until >= f.data),
    ),
  );

  const enviar = (e: FormEvent) => {
    e.preventDefault();
    setErro(null);
    if (!f.data) return setErro('Informe a data do corte.');
    if (!habilitadas.some((s) => s.codigo === f.seguradora))
      return setErro('Escolha uma seguradora com acumulado habilitado na data do corte.');
    const produtos: Record<string, string> = {};
    for (const linha of f.produtos.split('\n').filter((l) => l.trim())) {
      const i = linha.lastIndexOf(';');
      if (i <= 0 || !linha.slice(i + 1).trim()) return setErro(`Use "produto;valor" em cada linha: ${linha}`);
      produtos[linha.slice(0, i).trim()] = linha.slice(i + 1).trim();
    }
    if (Object.keys(produtos).length === 0) return setErro('Informe ao menos um produto.');
    if (f.origem === 'mapa' && !f.total.trim()) return setErro('Informe o Total do Mapa.');
    onPrevia({
      data: f.data,
      seguradora: f.seguradora,
      produtos,
      origem: f.origem as Corte['origem'],
      total_mapa: f.total.trim() || null,
    });
  };

  return (
    <section className="surface-card" aria-labelledby="metas-acumulado">
      <h2 className="surface-card-title" id="metas-acumulado">
        Acumulado manual
      </h2>
      <p className="surface-card-desc">
        Saldo acumulado do mês por produto, para as seguradoras com acumulado habilitado na sua configuração. Valores
        negativos (estornos) são aceitos.
      </p>
      {habilitadas.length === 0 ? (
        <p className="surface-card-desc" role="status">
          Nenhuma seguradora com acumulado habilitado para você nesta data. Peça ao editor de metas para habilitar.
        </p>
      ) : null}
      <form className="form-stack" onSubmit={enviar} noValidate>
        <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', alignItems: 'flex-end' }}>
          <label className="field">
            <span className="field-label">Seguradora do acumulado</span>
            <select className="select" value={f.seguradora} onChange={(e) => setF((v) => ({ ...v, seguradora: e.target.value }))}>
              <option value="">Escolha…</option>
              {habilitadas.map((s) => (
                <option key={s.codigo} value={s.codigo}>
                  {s.nome}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span className="field-label">Data do corte</span>
            <input
              className="input"
              type="date"
              max={hojeSP()}
              value={f.data}
              onChange={(e) => setF((v) => ({ ...v, data: e.target.value }))}
            />
          </label>
          <label className="field">
            <span className="field-label">Origem</span>
            <select className="select" value={f.origem} onChange={(e) => setF((v) => ({ ...v, origem: e.target.value }))}>
              <option value="manual">Manual</option>
              <option value="mapa">Mapa da seguradora</option>
            </select>
          </label>
          <label className="field">
            <span className="field-label">Total do Mapa{f.origem === 'mapa' ? '' : ' (opcional)'}</span>
            <input
              className="input"
              inputMode="decimal"
              value={f.total}
              onChange={(e) => setF((v) => ({ ...v, total: e.target.value }))}
            />
          </label>
        </div>
        <label className="field">
          <span className="field-label">Produtos (um por linha: produto;valor)</span>
          <textarea
            className="textarea"
            rows={4}
            placeholder={'Auto;1.500,00\nVida;-200,00'}
            value={f.produtos}
            onChange={(e) => setF((v) => ({ ...v, produtos: e.target.value }))}
          />
        </label>
        <div>
          <button type="submit" className="btn btn-primary btn-sm" disabled={enviando}>
            Gerar prévia do acumulado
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
