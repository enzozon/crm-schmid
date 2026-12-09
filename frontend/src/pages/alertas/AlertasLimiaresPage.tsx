import { useCallback, useEffect, useId, useState, type FormEvent } from 'react';
import { ApiError } from '../../api/client';
import { useAuth } from '../../auth/AuthContext';
import { AppShell } from '../../components/AppShell';
import { IconAlert } from '../../components/Icons';
import {
  ALERTAS_ATUALIZADOS,
  AlertasSubnav,
  TIPO_LABEL,
  TIPOS_ORDEM,
  TIPOS_SEM_FONTE,
  descreverLimiar,
} from '../../components/alertas/alertas';
import '../../components/cadastros/cadastros.css';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';
import { useRouter } from '../../router';
import { alterarLimiar, listarLimiares, type AlterarLimiar, type Limiar, type TipoAlerta } from './api';

const usaPercentual = (tipo: TipoAlerta) => tipo !== 'parada' && tipo !== 'renovacao_valor_alto';
const usaBase = (tipo: TipoAlerta) =>
  tipo === 'queda_mes_ano_anterior' || tipo === 'queda_acumulado_ano' || tipo === 'sinistralidade_alta';

function numero(texto: string): number | null {
  const n = Number(texto.replace(',', '.'));
  return texto.trim() !== '' && Number.isFinite(n) ? n : null;
}

function LimiarCard({ limiar, editavel, onSalvo }: { limiar: Limiar; editavel: boolean; onSalvo: (l: Limiar) => void }) {
  const { tipo } = limiar;
  const id = useId();
  const semFonte = TIPOS_SEM_FONTE.has(tipo);
  const [ativo, setAtivo] = useState(limiar.ativo);
  const [valor, setValor] = useState(
    limiar.limiar === null ? '' : String(usaPercentual(tipo) ? Math.round(limiar.limiar * 10000) / 100 : limiar.limiar),
  );
  const [base, setBase] = useState(limiar.base_minima === null ? '' : String(limiar.base_minima));
  const [janela, setJanela] = useState(limiar.janela_meses === null ? '' : String(limiar.janela_meses));
  const [erro, setErro] = useState<string | null>(null);
  const [salvo, setSalvo] = useState(false);
  const [salvando, setSalvando] = useState(false);

  const enviar = async (event: FormEvent) => {
    event.preventDefault();
    const corpo: AlterarLimiar = { ativo };
    if (tipo === 'parada') {
      const j = numero(janela);
      if (j === null || !Number.isInteger(j) || j < 1 || j > 24) {
        setErro('Informe a janela em meses, de 1 a 24.');
        return;
      }
      corpo.janela_meses = j;
    } else {
      const v = numero(valor);
      const maximo = usaPercentual(tipo) ? 100 : Infinity;
      if (v === null || v < 0 || v > maximo) {
        setErro(usaPercentual(tipo) ? 'Informe o limiar em %, de 0 a 100.' : 'Informe um valor em reais.');
        return;
      }
      corpo.limiar = usaPercentual(tipo) ? v / 100 : v;
      if (usaBase(tipo)) {
        const b = numero(base);
        if (b === null || b < 0) {
          setErro('Informe a base mínima em reais.');
          return;
        }
        corpo.base_minima = b;
      }
    }
    setSalvando(true);
    setErro(null);
    setSalvo(false);
    try {
      onSalvo(await alterarLimiar(tipo, corpo));
      setSalvo(true);
    } catch (error) {
      setErro(
        error instanceof ApiError && error.status === 409
          ? 'Este tipo ainda não tem fonte de dados e não pode ser ativado.'
          : error instanceof ApiError && error.status === 422
            ? 'Valores fora da faixa permitida.'
            : 'Não foi possível salvar.',
      );
    } finally {
      setSalvando(false);
    }
  };

  return (
    <form className="surface-card" onSubmit={enviar} aria-labelledby={`${id}-t`} noValidate>
      <h2 id={`${id}-t`} className="surface-card-title">
        {TIPO_LABEL[tipo]}
      </h2>
      <p className="surface-card-desc">
        {semFonte && !limiar.ativo ? 'Aguardando relatório do Bradesco' : descreverLimiar(tipo, limiar)}
      </p>

      <label className="cad-filtro-label" htmlFor={`${id}-ativo`}>
        <input
          id={`${id}-ativo`}
          type="checkbox"
          checked={ativo}
          disabled={!editavel || (semFonte && !limiar.ativo)}
          onChange={(e) => setAtivo(e.target.checked)}
        />{' '}
        Ativo
      </label>

      {tipo === 'parada' ? (
        <div className="cad-filtro">
          <label htmlFor={`${id}-janela`} className="cad-filtro-label">
            Janela (meses sem produção)
          </label>
          <input
            id={`${id}-janela`}
            className="input cad-data"
            inputMode="numeric"
            value={janela}
            disabled={!editavel}
            onChange={(e) => setJanela(e.target.value)}
          />
        </div>
      ) : (
        <div className="cad-filtro">
          <label htmlFor={`${id}-limiar`} className="cad-filtro-label">
            {usaPercentual(tipo) ? 'Limiar (%)' : 'Limiar (R$)'}
          </label>
          <input
            id={`${id}-limiar`}
            className="input cad-data"
            inputMode="decimal"
            value={valor}
            disabled={!editavel}
            onChange={(e) => setValor(e.target.value)}
          />
        </div>
      )}

      {usaBase(tipo) ? (
        <div className="cad-filtro">
          <label htmlFor={`${id}-base`} className="cad-filtro-label">
            Base mínima (R$)
          </label>
          <input
            id={`${id}-base`}
            className="input cad-data"
            inputMode="decimal"
            value={base}
            disabled={!editavel}
            onChange={(e) => setBase(e.target.value)}
          />
        </div>
      ) : null}

      {limiar.marcos_dias ? (
        <p className="cad-sub">Marcos: {limiar.marcos_dias.join(', ')} dias antes do vencimento</p>
      ) : null}

      {erro ? (
        <p className="field-error" role="alert">
          {erro}
        </p>
      ) : null}
      {salvo ? (
        <p className="field-hint field-hint-ok" role="status">
          Salvo. Vale a partir do próximo cálculo.
        </p>
      ) : null}

      {editavel ? (
        <button type="submit" className="btn btn-primary btn-sm" disabled={salvando}>
          {salvando ? 'Salvando…' : 'Salvar'}
        </button>
      ) : null}
    </form>
  );
}

export function AlertasLimiaresPage() {
  useDocumentTitle('Limiares de alerta');
  const { user, clearSession } = useAuth();
  const { navigate } = useRouter();
  const editavel = user?.papel === 'gestor';

  const [limiares, setLimiares] = useState<Limiar[] | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);

  const handleUnauthorized = useCallback(() => {
    clearSession();
    navigate('/entrar', { replace: true });
  }, [clearSession, navigate]);

  useEffect(() => {
    let active = true;
    const controller = new AbortController();
    listarLimiares(controller.signal)
      .then((lista) => {
        if (!active) return;
        setLimiares(lista);
        setErro(null);
      })
      .catch((error: unknown) => {
        if (!active || (error instanceof DOMException && error.name === 'AbortError')) return;
        if (error instanceof ApiError && error.status === 401) {
          handleUnauthorized();
          return;
        }
        setErro('Não foi possível carregar os limiares.');
      });
    return () => {
      active = false;
      controller.abort();
    };
  }, [reloadKey, handleUnauthorized]);

  const ordenados = limiares
    ? [...limiares].sort((a, b) => TIPOS_ORDEM.indexOf(a.tipo) - TIPOS_ORDEM.indexOf(b.tipo))
    : null;

  return (
    <AppShell sectionTitle="Alertas" wide>
      <div className="page-header">
        <div>
          <h1 className="page-title">Limiares de alerta</h1>
          <p className="page-desc">
            {editavel
              ? 'Mudanças valem a partir do próximo cálculo; alertas já gerados não mudam.'
              : 'Somente o gestor altera os limiares.'}
          </p>
        </div>
      </div>

      <AlertasSubnav />

      {erro ? (
        <div className="alert alert-error" role="alert">
          {IconAlert}
          <span style={{ flex: 1 }}>{erro}</span>
          <button type="button" className="btn btn-secondary btn-sm" onClick={() => setReloadKey((k) => k + 1)}>
            Tentar novamente
          </button>
        </div>
      ) : null}

      {ordenados === null && !erro ? (
        <div className="empty-state" role="status" aria-live="polite">
          <p className="empty-desc">Carregando limiares…</p>
        </div>
      ) : null}

      <div className="alertas-limiares">
        {ordenados?.map((l) => (
          <LimiarCard
            key={`${l.tipo}-${l.atualizado_em}`}
            limiar={l}
            editavel={editavel}
            onSalvo={(novo) => {
              setLimiares((atual) => atual?.map((x) => (x.tipo === novo.tipo ? novo : x)) ?? null);
              window.dispatchEvent(new Event(ALERTAS_ATUALIZADOS));
            }}
          />
        ))}
      </div>
    </AppShell>
  );
}
