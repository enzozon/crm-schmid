import { useEffect } from 'react';
import { useAuth } from '../../auth/AuthContext';
import { useRouter } from '../../router';
import { PortalComparativoPage } from './PortalComparativoPage';
import { PortalProvider, usePortal } from './PortalContext';
import { PortalEvolucaoPage } from './PortalEvolucaoPage';
import { PortalParcelasPage } from './PortalParcelasPage';
import { PortalProducaoPage } from './PortalProducaoPage';
import { PortalShell } from './PortalShell';
import { PortalTermoPage } from './PortalTermoPage';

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
    return <PortalTermoPage />;
  }

  return (
    <PortalProvider>
      <PortalShell>
        <PortalRoutes />
      </PortalShell>
    </PortalProvider>
  );
}
