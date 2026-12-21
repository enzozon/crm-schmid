import { CadastrosAcompanhamentoPage } from './pages/cadastros/CadastrosAcompanhamentoPage';
import { CadastrosFunilPage } from './pages/cadastros/CadastrosFunilPage';
import { CadastrosRoboPage } from './pages/cadastros/CadastrosRoboPage';
import { ContaPage } from './pages/ContaPage';
import { useEffect } from 'react';
import { AuthProvider, useAuth } from './auth/AuthContext';
import { AlertasLimiaresPage } from './pages/alertas/AlertasLimiaresPage';
import { AlertasPage } from './pages/alertas/AlertasPage';
import { ApisPage } from './pages/ApisPage';
import { AuditoriaPage } from './pages/AuditoriaPage';
import { BaseCorretorCadastroPage } from './pages/baseCorretores/BaseCorretorCadastroPage';
import { BaseCorretoresPage } from './pages/baseCorretores/BaseCorretoresPage';
import { BaseCorretoresRevisaoPage } from './pages/baseCorretores/BaseCorretoresRevisaoPage';
import { CadastroPedidoPage } from './pages/cadastros/CadastroPedidoPage';
import { CadastrosConfigPage } from './pages/cadastros/CadastrosConfigPage';
import { CadastrosPedidosPage } from './pages/cadastros/CadastrosPedidosPage';
import { CarteiraPage } from './pages/CarteiraPage';
import { CorretorPage } from './pages/CorretorPage';
import { HomePage } from './pages/HomePage';
import { InvitePage } from './pages/InvitePage';
import { LoginPage } from './pages/LoginPage';
import { PainelPage } from './pages/PainelPage';
import { ImportarVendasPage } from './pages/metas/ImportarVendasPage';
import { MetasConfigPage } from './pages/metas/MetasConfigPage';
import { MetasPage } from './pages/metas/MetasPage';
import { PontoPage } from './pages/ponto/PontoPage';
import { PortalApp } from './pages/portal/PortalApp';
import { ProducaoComparativoPage } from './pages/producao/ProducaoComparativoPage';
import { ProducaoCorretorasPage } from './pages/producao/ProducaoCorretorasPage';
import { ProducaoRegioesPage } from './pages/producao/ProducaoRegioesPage';
import { ProducaoFichaPage } from './pages/producao/ProducaoFichaPage';
import { ProducaoHistoricoPage } from './pages/producao/ProducaoHistoricoPage';
import { ProducaoImportarPage } from './pages/producao/ProducaoImportarPage';
import { ProducaoNaoVinculadosPage } from './pages/producao/ProducaoNaoVinculadosPage';
import { ProducaoRamosInternosPage } from './pages/producao/ProducaoRamosInternosPage';
import { ProducaoVisaoGeralPage } from './pages/producao/ProducaoVisaoGeralPage';
import { UsersPage } from './pages/UsersPage';
import { EstudioPage } from './pages/robos/EstudioPage';
import { PipelinePage } from './pages/robos/PipelinePage';
import { RoboDetalhePage } from './pages/robos/RoboDetalhePage';
import { RobosPage } from './pages/robos/RobosPage';
import { RouterProvider, useRouter } from './router';

const CORRETOR_DETALHE_RE = /^\/corretores\/([^/]+)\/?$/;
const BASE_CORRETOR_EDITAR_RE = /^\/base-corretores\/([^/]+)\/editar\/?$/;
const CADASTRO_PEDIDO_RE = /^\/cadastros\/pedidos\/([^/]+)\/?$/;
const PRODUCAO_FICHA_RE = /^\/producao\/corretoras\/([^/]+)\/?$/;
const ROBO_DETALHE_RE = /^\/robos\/([^/]+)\/?$/;

function Redirect({ to, from }: { to: string; from?: string }) {
  const { navigate } = useRouter();

  useEffect(() => {
    navigate(to, { replace: true, state: from ? { from } : null });
  }, [navigate, to, from]);

  return null;
}

function AppRoutes() {
  const { location } = useRouter();
  const { status, user } = useAuth();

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
    if (status === 'authenticated' && !((user?.mfa_pendente || user?.mfa_dispensado) && location.search === '?configurar-2fa')) {
      return <Redirect to={user?.papel === 'corretor' ? '/portal' : '/'} />;
    }
    return <LoginPage />;
  }

  if (status !== 'authenticated' || !user) {
    return <Redirect to="/entrar" from={location.pathname} />;
  }

  if (location.pathname === '/minha-conta') return <ContaPage />;

  const isPortalRoute =
    location.pathname === '/portal' || location.pathname.startsWith('/portal/');

  // Usuário com papel corretor só alcança /portal/*; qualquer outra URL redireciona.
  if (user.papel === 'corretor') {
    if (!isPortalRoute) {
      return <Redirect to="/portal" />;
    }
    return <PortalApp key={user.id} />;
  }

  // Usuários internos não montam o portal externo.
  if (isPortalRoute) {
    return <Redirect to="/" />;
  }

  if (location.pathname === '/painel' || location.pathname === '/painel/') {
    return <PainelPage />;
  }

  if (location.pathname === '/auditoria' || location.pathname === '/auditoria/') {
    return <AuditoriaPage />;
  }

  const alertasPath = location.pathname.replace(/\/+$/, '');
  if (alertasPath === '/alertas') return <AlertasPage />;
  if (alertasPath === '/alertas/limiares') return <AlertasLimiaresPage />;

  if (alertasPath === '/robos') return <RobosPage />;
  if (alertasPath === '/robos/estudio') return <EstudioPage />;
  if (alertasPath === '/robos/pedidos') return <PipelinePage />;
  const roboDetalheMatch = ROBO_DETALHE_RE.exec(location.pathname);
  if (roboDetalheMatch?.[1]) {
    let decodedRobo = roboDetalheMatch[1];
    try {
      decodedRobo = decodeURIComponent(roboDetalheMatch[1]);
    } catch {
      // mantém o segmento bruto caso tenha escape inválido
    }
    return <RoboDetalhePage key={decodedRobo} robo={decodedRobo} />;
  }
  if (alertasPath === '/ponto') return <PontoPage />;
  if (alertasPath === '/metas/configuracao') return <MetasConfigPage />;
  if (alertasPath === '/metas') return <MetasPage key="minhas" visao="minhas" />;
  if (alertasPath === '/metas/equipe') return <MetasPage key="equipe" visao="equipe" />;
  if (alertasPath === '/metas/historico') return <MetasPage key="historico" visao="historico" />;
  if (alertasPath === '/metas/relatorio') return <MetasPage key="relatorio" visao="relatorio" />;
  if (alertasPath === '/metas/importar') return <ImportarVendasPage />;

  if (location.pathname === '/apis' || location.pathname.startsWith('/apis/')) {
    return <ApisPage />;
  }

  if (location.pathname === '/usuarios') {
    return <UsersPage />;
  }

  if (location.pathname === '/corretores' || location.pathname === '/corretores/') {
    return <CarteiraPage />;
  }

  if (
    location.pathname === '/base-corretores' ||
    location.pathname === '/base-corretores/'
  ) {
    return <BaseCorretoresPage />;
  }

  if (
    location.pathname === '/base-corretores/revisao' ||
    location.pathname === '/base-corretores/revisao/'
  ) {
    return <BaseCorretoresRevisaoPage />;
  }

  if (
    location.pathname === '/base-corretores/nova' ||
    location.pathname === '/base-corretores/nova/'
  ) {
    return <BaseCorretorCadastroPage mode="create" />;
  }

  const baseEditarMatch = BASE_CORRETOR_EDITAR_RE.exec(location.pathname);
  if (baseEditarMatch?.[1]) {
    let decodedId = baseEditarMatch[1];
    try {
      decodedId = decodeURIComponent(baseEditarMatch[1]);
    } catch {
      // mantém o segmento bruto caso tenha escape inválido
    }
    return <BaseCorretorCadastroPage key={decodedId} mode="edit" corretorId={decodedId} />;
  }

  const corretorMatch = CORRETOR_DETALHE_RE.exec(location.pathname);
  if (corretorMatch?.[1]) {
    let decodedId = corretorMatch[1];
    try {
      decodedId = decodeURIComponent(corretorMatch[1]);
    } catch {
      // mantém o segmento bruto caso tenha escape inválido
    }
    return <CorretorPage key={decodedId} corretorId={decodedId} />;
  }

  const cadastroPath = location.pathname.replace(/\/+$/, '');
  if (cadastroPath === '/cadastros' || cadastroPath === '/cadastros/acompanhamento') {
    return <CadastrosAcompanhamentoPage />;
  }

  if (cadastroPath === '/cadastros/funil') {
    return <CadastrosFunilPage />;
  }

  if (cadastroPath === '/cadastros/robo') {
    return <CadastrosRoboPage />;
  }

  if (cadastroPath === '/cadastros/pedidos') {
    return <CadastrosPedidosPage />;
  }

  if (
    location.pathname === '/cadastros/configuracao' ||
    location.pathname === '/cadastros/configuracao/'
  ) {
    return <CadastrosConfigPage />;
  }

  const cadastroPedidoMatch = CADASTRO_PEDIDO_RE.exec(location.pathname);
  if (cadastroPedidoMatch?.[1]) {
    let decodedId = cadastroPedidoMatch[1];
    try {
      decodedId = decodeURIComponent(cadastroPedidoMatch[1]);
    } catch {
      // mantém o segmento bruto caso tenha escape inválido
    }
    return <CadastroPedidoPage key={decodedId} pedidoId={decodedId} />;
  }

  if (location.pathname === '/producao' || location.pathname === '/producao/') {
    return <ProducaoVisaoGeralPage />;
  }

  if (
    location.pathname === '/producao/corretoras' ||
    location.pathname === '/producao/corretoras/'
  ) {
    return <ProducaoCorretorasPage />;
  }

  if (location.pathname === '/producao/regioes' || location.pathname === '/producao/regioes/') {
    return <ProducaoRegioesPage />;
  }

  const producaoFichaMatch = PRODUCAO_FICHA_RE.exec(location.pathname);
  if (producaoFichaMatch?.[1]) {
    let decodedId = producaoFichaMatch[1];
    try {
      decodedId = decodeURIComponent(producaoFichaMatch[1]);
    } catch {
      // mantém o segmento bruto caso tenha escape inválido
    }
    return <ProducaoFichaPage key={decodedId} corretorId={decodedId} />;
  }

  if (
    location.pathname === '/producao/comparativo' ||
    location.pathname === '/producao/comparativo/'
  ) {
    return <ProducaoComparativoPage />;
  }

  if (location.pathname === '/producao/importar' || location.pathname === '/producao/importar/') {
    return <ProducaoImportarPage />;
  }

  if (
    location.pathname === '/producao/historico' ||
    location.pathname === '/producao/historico/'
  ) {
    return <ProducaoHistoricoPage />;
  }

  if (
    location.pathname === '/producao/nao-vinculados' ||
    location.pathname === '/producao/nao-vinculados/'
  ) {
    return <ProducaoNaoVinculadosPage />;
  }

  if (location.pathname === '/nao-vinculados' || location.pathname === '/nao-vinculados/') {
    return <Redirect to="/producao/nao-vinculados" />;
  }

  if (
    location.pathname === '/producao/ramos-internos' ||
    location.pathname === '/producao/ramos-internos/'
  ) {
    return <ProducaoRamosInternosPage />;
  }

  if (location.pathname === '/ramos-internos' || location.pathname === '/ramos-internos/') {
    return <Redirect to="/producao/ramos-internos" />;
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
