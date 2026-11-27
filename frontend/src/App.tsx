import { useEffect } from 'react';
import { AuthProvider, useAuth } from './auth/AuthContext';
import { HomePage } from './pages/HomePage';
import { InvitePage } from './pages/InvitePage';
import { LoginPage } from './pages/LoginPage';
import { UsersPage } from './pages/UsersPage';
import { RouterProvider, useRouter } from './router';

function Redirect({ to, from }: { to: string; from?: string }) {
  const { navigate } = useRouter();

  useEffect(() => {
    navigate(to, { replace: true, state: from ? { from } : null });
  }, [navigate, to, from]);

  return null;
}

function AppRoutes() {
  const { location } = useRouter();
  const { status } = useAuth();

  if (location.pathname === '/convite') {
    return <InvitePage />;
  }

  if (status === 'loading') {
    return (
      <main className="session-loading" role="status" aria-live="polite">
        Verificando sessão…
      </main>
    );
  }

  if (location.pathname === '/entrar') {
    if (status === 'authenticated') {
      return <Redirect to="/" />;
    }
    return <LoginPage />;
  }

  if (status !== 'authenticated') {
    return <Redirect to="/entrar" from={location.pathname} />;
  }

  if (location.pathname === '/usuarios') {
    return <UsersPage />;
  }

  return <HomePage />;
}

export function App() {
  return (
    <RouterProvider>
      <AuthProvider>
        <AppRoutes />
      </AuthProvider>
    </RouterProvider>
  );
}

export default App;
