import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type AnchorHTMLAttributes,
  type MouseEvent,
  type ReactNode,
} from 'react';

export interface RouteState {
  from?: string;
  aviso?: string;
}

export interface RouterLocation {
  pathname: string;
  search: string;
  hash: string;
  state: RouteState | null;
}

export interface NavigateOptions {
  replace?: boolean;
  state?: RouteState | null;
}

interface RouterContextValue {
  location: RouterLocation;
  navigate: (to: string, options?: NavigateOptions) => void;
}

const RouterContext = createContext<RouterContextValue | null>(null);

function readWindowLocation(): RouterLocation {
  const rawState = window.history.state as unknown;
  const state =
    typeof rawState === 'object' && rawState !== null && 'from' in rawState
      ? {
          from: typeof rawState.from === 'string' ? rawState.from : undefined,
          aviso: 'aviso' in rawState && typeof rawState.aviso === 'string' ? rawState.aviso : undefined,
        }
      : null;

  return {
    pathname: window.location.pathname || '/',
    search: window.location.search,
    hash: window.location.hash,
    state,
  };
}

export function extractInviteTokenFromHash(hash: string): string | null {
  const clean = hash.startsWith('#') ? hash.slice(1) : hash;
  if (!clean) {
    return null;
  }

  const params = new URLSearchParams(clean);
  const token = params.get('t')?.trim();
  return token && token.length > 0 ? token : null;
}

export function RouterProvider({ children }: { children: ReactNode }) {
  const [location, setLocation] = useState<RouterLocation>(readWindowLocation);

  useEffect(() => {
    const onPopState = () => {
      setLocation(readWindowLocation());
    };
    window.addEventListener('popstate', onPopState);
    return () => {
      window.removeEventListener('popstate', onPopState);
    };
  }, []);

  const navigate = useCallback((to: string, options?: NavigateOptions) => {
    const nextState = options?.state ?? null;
    if (options?.replace) {
      window.history.replaceState(nextState, '', to);
    } else {
      window.history.pushState(nextState, '', to);
    }
    setLocation(readWindowLocation());
  }, []);

  const value = useMemo<RouterContextValue>(
    () => ({ location, navigate }),
    [location, navigate],
  );

  return <RouterContext.Provider value={value}>{children}</RouterContext.Provider>;
}

export function useRouter(): RouterContextValue {
  const ctx = useContext(RouterContext);
  if (!ctx) {
    throw new Error('useRouter deve ser usado dentro de RouterProvider');
  }
  return ctx;
}

interface LinkProps extends Omit<AnchorHTMLAttributes<HTMLAnchorElement>, 'href'> {
  to: string;
  replace?: boolean;
  state?: RouteState | null;
}

export function Link({ to, replace, state, onClick, target, ...rest }: LinkProps) {
  const { navigate } = useRouter();

  const handleClick = (event: MouseEvent<HTMLAnchorElement>) => {
    onClick?.(event);
    if (
      event.defaultPrevented ||
      event.button !== 0 ||
      event.metaKey ||
      event.altKey ||
      event.ctrlKey ||
      event.shiftKey ||
      (target && target !== '_self')
    ) {
      return;
    }

    event.preventDefault();
    navigate(to, { replace, state });
  };

  return <a href={to} target={target} onClick={handleClick} {...rest} />;
}
