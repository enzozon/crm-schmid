import {
  Component,
  lazy,
  type ComponentType,
  type LazyExoticComponent,
  type ReactNode,
} from 'react';

export const CHUNK_RELOAD_KEY = 'schmid-crm-chunk-reload';
const RELOAD_COOLDOWN_MS = 15_000;

function recarregarPaginaPadrao() {
  if (typeof window !== 'undefined') {
    window.location.reload();
  }
}

/**
 * Recarrega a aba uma única vez quando um chunk antigo deixa de existir após deploy.
 * Retorna true se o reload foi disparado; false se já ocorreu recentemente (evita laço).
 */
export function tentarRecarregarAposDeploy(
  recarregar: () => void = recarregarPaginaPadrao,
): boolean {
  if (typeof window === 'undefined') return false;
  const agora = Date.now();
  try {
    const ultimo = Number(window.sessionStorage.getItem(CHUNK_RELOAD_KEY) ?? '0');
    if (Number.isFinite(ultimo) && ultimo > 0 && agora - ultimo < RELOAD_COOLDOWN_MS) {
      return false;
    }
    window.sessionStorage.setItem(CHUNK_RELOAD_KEY, String(agora));
  } catch {
    return false;
  }
  recarregar();
  return true;
}

const comReserva = new WeakSet<object>();

/** Import de um pedaço que tem reserva na tela: a falha dele nunca recarrega a página. */
export function semRecarga<T>(pedido: Promise<T>): Promise<T> {
  return pedido.catch((erro: unknown) => {
    if (erro instanceof Object) comReserva.add(erro);
    throw erro;
  });
}

/** O Vite avisa a janela antes de rejeitar o import: espera a rejeição para saber se há reserva. */
export function aoFalharPedaco({ payload }: VitePreloadErrorEvent, recarregar?: () => void) {
  setTimeout(() => {
    if (!comReserva.has(payload)) tentarRecarregarAposDeploy(recarregar);
  });
}

export function lazyPage<TProps extends object>(
  loader: () => Promise<ComponentType<TProps>>,
  opcoes?: { recarregar?: () => void },
): LazyExoticComponent<ComponentType<TProps>> {
  return lazy(() =>
    loader()
      .then((Componente) => ({ default: Componente }))
      .catch((erro: unknown) => {
        if (tentarRecarregarAposDeploy(opcoes?.recarregar)) {
          return new Promise<never>(() => {});
        }
        throw erro;
      }),
  );
}

interface ChunkErrorBoundaryProps {
  children: ReactNode;
  resetKey?: string;
  onReload?: () => void;
}

interface ChunkErrorBoundaryState {
  hasError: boolean;
}

export class ChunkErrorBoundary extends Component<
  ChunkErrorBoundaryProps,
  ChunkErrorBoundaryState
> {
  state: ChunkErrorBoundaryState = { hasError: false };

  static getDerivedStateFromError(): ChunkErrorBoundaryState {
    return { hasError: true };
  }

  componentDidUpdate(prevProps: ChunkErrorBoundaryProps) {
    if (this.state.hasError && prevProps.resetKey !== this.props.resetKey) {
      this.setState({ hasError: false });
    }
  }

  render() {
    if (this.state.hasError) {
      const recarregar = this.props.onReload ?? recarregarPaginaPadrao;
      return (
        <main className="session-loading" role="alert">
          <div className="chunk-error-box">
            <p>Não foi possível carregar esta página após a atualização do sistema.</p>
            <button type="button" className="btn btn-primary" onClick={recarregar}>
              Recarregar página
            </button>
          </div>
        </main>
      );
    }
    return this.props.children;
  }
}
