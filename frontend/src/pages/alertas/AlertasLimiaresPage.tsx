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
import '../../components/alertas/alertas.css';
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

interface LimiarCardProps {
  limiar: Limiar;
  editavel: boolean;
  salvoInicial: boolean;
  onEditar: (tipo: TipoAlerta) => void;
  onSalvo: (l: Limiar) => void;
}

function LimiarCard({ limiar, editavel, salvoInicial, onEditar, onSalvo }: LimiarCardProps) {
  const { tipo } = limiar;
  const id = useId();
  const semFonte = TIPOS_SEM_FONTE.has(tipo);
  const bloqueadoSemFonte = semFonte && !limiar.ativo;
  const [ativo, setAtivo] = useState(limiar.ativo);
  const [valor, setValor] = useState(
    limiar.limiar === null ? '' : String(usaPercentual(tipo) ? Math.round(limiar.limiar * 10000) / 100 : limiar.limiar),
  );
  const [base, setBase] = useState(limiar.base_minima === null ? '' : String(limiar.base_minima));
  const [janela, setJanela] = useState(limiar.janela_meses === null ? '' : String(limiar.janela_meses));
  const [erro, setErro] = useState<string | null>(null);
  const [salvando, setSalvando] = useState(false);

  const marcarEdicao = () => {
    setErro(null);
    if (salvoInicial) onEditar(tipo);
  };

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
    onEditar(tipo);
    try {
      onSalvo(await alterarLimiar(tipo, corpo));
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

  const badgeClasse = limiar.ativo ? 'badge badge-success' : 'badge badge-neutral';
  const badgeTexto = limiar.ativo ? 'Ativa' : bloqueadoSemFonte ? 'Sem fonte' : 'Desligada';

  const inativoVisual = !limiar.ativo;

  return (
    <form
      className={inativoVisual ? 'surface-card alertas-limiar-card alertas-limiar-card-inativo' : 'surface-card alertas-limiar-card'}
      onSubmit={enviar}
      aria-labelledby={`${id}-t`}
      noValidate
    >
      <div>
        <div className="alertas-limiar-head">
          <h2 id={`${id}-t`} className="surface-card-title">
            {TIPO_LABEL[tipo]}
          </h2>
          <span className={badgeClasse}>
            <span className="badge-dot" aria-hidden="true" />
            <span>{badgeTexto}</span>
          </span>
        </div>
        <p className="surface-card-desc">
          {bloqueadoSemFonte ? 'Aguardando relatório do Bradesco' : descreverLimiar(tipo, limiar)}
        </p>
      </div>

      <label className="alertas-check" htmlFor={`${id}-ativo`}>
        <input
          id={`${id}-ativo`}
          type="checkbox"
          checked={ativo}
          disabled={!editavel || bloqueadoSemFonte}
          onChange={(e) => {
            setAtivo(e.target.checked);
            marcarEdicao();
          }}
        />
        <span>Ativo</span>
      </label>

      <div className="alertas-limiar-campos">
        {tipo === 'parada' ? (
          <div className="alertas-filtro">
            <label htmlFor={`${id}-janela`} className="alertas-filtro-label">
              Janela (meses sem produção)
            </label>
            <input
              id={`${id}-janela`}
              className="input tabular"
              inputMode="numeric"
              value={janela}
              disabled={!editavel}
              onChange={(e) => {
                setJanela(e.target.value);
                marcarEdicao();
              }}
            />
          </div>
        ) : (
          <div className="alertas-filtro">
            <label htmlFor={`${id}-limiar`} className="alertas-filtro-label">
              {usaPercentual(tipo) ? 'Limiar (%)' : 'Limiar (R$)'}
            </label>
            <input
              id={`${id}-limiar`}
              className="input tabular"
              inputMode="decimal"
              value={valor}
              disabled={!editavel}
              onChange={(e) => {
                setValor(e.target.value);
                marcarEdicao();
              }}
            />
          </div>
        )}

        {usaBase(tipo) ? (
          <div className="alertas-filtro">
            <label htmlFor={`${id}-base`} className="alertas-filtro-label">
              Base mínima (R$)
            </label>
            <input
              id={`${id}-base`}
              className="input tabular"
              inputMode="decimal"
              value={base}
              disabled={!editavel}
              onChange={(e) => {
                setBase(e.target.value);
                marcarEdicao();
              }}
            />
          </div>
        ) : null}
      </div>

      {limiar.marcos_dias ? (
        <p className="alertas-sub">Marcos: {limiar.marcos_dias.join(', ')} dias antes do vencimento</p>
      ) : null}

      {erro ? (
        <p className="field-error" role="alert">
          {erro}
        </p>
      ) : null}
      {salvoInicial ? (
        <p className="field-hint field-hint-ok" role="status">
          Salvo. Vale a partir do próximo cálculo.
        </p>
      ) : null}

      {editavel ? (
        <div className="alertas-limiar-rodape">
          <button
            type="submit"
            className={inativoVisual ? 'btn btn-secondary' : 'btn btn-primary'}
            disabled={salvando}
          >
            {salvando ? 'Salvando…' : 'Salvar'}
          </button>
        </div>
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
  const [salvos, setSalvos] = useState<ReadonlySet<TipoAlerta>>(() => new Set());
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

  const secoes = [
    {
      id: 'limiares-ativas-h',
      titulo: 'Regras ativas na rotina',
      desc: 'Regras já ligadas aos dados de produção do Bradesco.',
      itens: ordenados?.filter((l) => l.ativo) ?? [],
    },
    {
      id: 'limiares-desligadas-h',
      titulo: 'Regras desligadas',
      desc: 'Regras ligadas à produção do Bradesco que estão desativadas no momento.',
      itens: ordenados?.filter((l) => !TIPOS_SEM_FONTE.has(l.tipo) && !l.ativo) ?? [],
    },
    {
      id: 'limiares-aguardando-h',
      titulo: 'Em breve · dependem de novos relatórios',
      desc: 'Ficam desligadas até a entrada dos relatórios de renovação e sinistralidade.',
      itens: ordenados?.filter((l) => TIPOS_SEM_FONTE.has(l.tipo) && !l.ativo) ?? [],
    },
  ];

  const aoEditar = (tipo: TipoAlerta) => {
    setSalvos((atual) => {
      if (!atual.has(tipo)) return atual;
      const prox = new Set(atual);
      prox.delete(tipo);
      return prox;
    });
  };

  const aoSalvar = (novo: Limiar) => {
    setLimiares((atual) => atual?.map((x) => (x.tipo === novo.tipo ? novo : x)) ?? null);
    setSalvos((atual) => new Set(atual).add(novo.tipo));
    window.dispatchEvent(new Event(ALERTAS_ATUALIZADOS));
  };

  return (
    <AppShell sectionTitle="Alertas" wide>
      <div className="alertas-pagina">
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
          <div className="alert alert-error alertas-aviso" role="alert">
            {IconAlert}
            <span style={{ flex: 1 }}>{erro}</span>
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => setReloadKey((k) => k + 1)}>
              Tentar novamente
            </button>
          </div>
        ) : null}

        {ordenados === null && !erro ? (
          <div className="alertas-skeleton" role="status" aria-live="polite">
            <p className="sr-only">Carregando limiares…</p>
            <div className="alertas-skeleton-linha" aria-hidden="true" />
            <div className="alertas-skeleton-linha" aria-hidden="true" />
          </div>
        ) : null}

        {secoes.map((secao) =>
          secao.itens.length > 0 ? (
            <section key={secao.id} className="alertas-limiares-secao" aria-labelledby={secao.id}>
              <h2 id={secao.id} className="alertas-secao-titulo">
                {secao.titulo}
              </h2>
              <p className="alertas-secao-desc">{secao.desc}</p>
              <div className="alertas-limiares">
                {secao.itens.map((l) => (
                  <LimiarCard
                    key={`${l.tipo}-${l.atualizado_em}`}
                    limiar={l}
                    editavel={editavel}
                    salvoInicial={salvos.has(l.tipo)}
                    onEditar={aoEditar}
                    onSalvo={aoSalvar}
                  />
                ))}
              </div>
            </section>
          ) : null,
        )}
      </div>
    </AppShell>
  );
}
