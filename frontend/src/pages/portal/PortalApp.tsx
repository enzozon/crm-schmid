import { Suspense, useEffect } from 'react';
import { useAuth } from '../../auth/AuthContext';
import { useRouter } from '../../router';
import { lazyPage } from '../../utils/lazyPage';
import { PortalProvider, usePortal } from './PortalContext';
import { PortalShell } from './PortalShell';

const PortalComparativoPage = lazyPage(() =>
  import('./PortalComparativoPage').then((m) => m.PortalComparativoPage),
);
const PortalEvolucaoPage = lazyPage(() =>
  import('./PortalEvolucaoPage').then((m) => m.PortalEvolucaoPage),
);
const PortalParcelasPage = lazyPage(() =>
  import('./PortalParcelasPage').then((m) => m.PortalParcelasPage),
);
const PortalProducaoPage = lazyPage(() =>
  import('./PortalProducaoPage').then((m) => m.PortalProducaoPage),
);
const PortalTermoPage = lazyPage(() =>
  import('./PortalTermoPage').then((m) => m.PortalTermoPage),
);

function PortalRedirect({ to }: { to: string }) {
  const { navigate } = useRouter();
  useEffect(() => {
    navigate(to, { replace: true });
  }, [navigate, to]);
  return null;
}

function PortalRoutes() {
  const { location } = useRouter();
  const { seguradora } = usePortal();
  const cleanPath = location.pathname.replace(/\/+$/, '') || '/';

  if (cleanPath === '/portal') {
    return <PortalProducaoPage />;
  }
  if (cleanPath === '/portal/evolucao') {
    return <PortalEvolucaoPage />;
  }
  if (cleanPath === '/portal/comparativo') {
    return <PortalComparativoPage />;
  }
  if (cleanPath === '/portal/parcelas') {
    return <PortalParcelasPage key={seguradora} />;
  }

  return <PortalRedirect to="/portal" />;
}

export function PortalApp() {
  const { user } = useAuth();

  if (!user) {
    return null;
  }

  if (user.termo_pendente) {
    return (
      <Suspense fallback={<main className="session-loading" role="status" aria-live="polite">Carregando…</main>}>
        <PortalTermoPage />
      </Suspense>
    );
  }

  return (
    <PortalProvider>
      <PortalShell>
        <Suspense fallback={<div className="session-loading" role="status" aria-live="polite">Carregando…</div>}>
          <PortalRoutes />
        </Suspense>
      </PortalShell>
    </PortalProvider>
  );
}
