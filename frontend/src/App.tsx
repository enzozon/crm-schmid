import { Suspense, useEffect } from 'react';
import { AuthProvider, useAuth } from './auth/AuthContext';
import { RouterProvider, useRouter } from './router';
import { ChunkErrorBoundary, lazyPage } from './utils/lazyPage';
import type { AbaJustos } from './pages/producao/JustosPage';

const AlertasLimiaresPage = lazyPage(() =>
  import('./pages/alertas/AlertasLimiaresPage').then((m) => m.AlertasLimiaresPage),
);
const AlertasPage = lazyPage(() =>
  import('./pages/alertas/AlertasPage').then((m) => m.AlertasPage),
);
const ApisPage = lazyPage(() => import('./pages/ApisPage').then((m) => m.ApisPage));
const AuditoriaPage = lazyPage(() =>
  import('./pages/AuditoriaPage').then((m) => m.AuditoriaPage),
);
const BaseCorretorCadastroPage = lazyPage(() =>
  import('./pages/baseCorretores/BaseCorretorCadastroPage').then(
    (m) => m.BaseCorretorCadastroPage,
  ),
);
const BaseCorretoresPage = lazyPage(() =>
  import('./pages/baseCorretores/BaseCorretoresPage').then((m) => m.BaseCorretoresPage),
);
const BaseCorretoresRevisaoPage = lazyPage(() =>
  import('./pages/baseCorretores/BaseCorretoresRevisaoPage').then(
    (m) => m.BaseCorretoresRevisaoPage,
  ),
);
const InativacoesPage = lazyPage(() =>
  import('./pages/baseCorretores/InativacoesPage').then(
    (m) => m.InativacoesPage,
  ),
);
const CadastroPedidoPage = lazyPage(() =>
  import('./pages/cadastros/CadastroPedidoPage').then((m) => m.CadastroPedidoPage),
);
const CadastrosAcompanhamentoPage = lazyPage(() =>
  import('./pages/cadastros/CadastrosAcompanhamentoPage').then(
    (m) => m.CadastrosAcompanhamentoPage,
  ),
);
const CadastrosConfigPage = lazyPage(() =>
  import('./pages/cadastros/CadastrosConfigPage').then((m) => m.CadastrosConfigPage),
);
const CadastrosFunilPage = lazyPage(() =>
  import('./pages/cadastros/CadastrosFunilPage').then((m) => m.CadastrosFunilPage),
);
const CadastrosPedidosPage = lazyPage(() =>
  import('./pages/cadastros/CadastrosPedidosPage').then((m) => m.CadastrosPedidosPage),
);
const CadastrosRoboPage = lazyPage(() =>
  import('./pages/cadastros/CadastrosRoboPage').then((m) => m.CadastrosRoboPage),
);
const CarteiraPage = lazyPage(() => import('./pages/CarteiraPage').then((m) => m.CarteiraPage));
const ContaPage = lazyPage(() => import('./pages/ContaPage').then((m) => m.ContaPage));
const CorretorPage = lazyPage(() => import('./pages/CorretorPage').then((m) => m.CorretorPage));
const EstudioPage = lazyPage(() =>
  import('./pages/robos/EstudioPage').then((m) => m.EstudioPage),
);
const HomePage = lazyPage(() => import('./pages/HomePage').then((m) => m.HomePage));
const ImportarVendasPage = lazyPage(() =>
  import('./pages/metas/ImportarVendasPage').then((m) => m.ImportarVendasPage),
);
const InvitePage = lazyPage(() => import('./pages/InvitePage').then((m) => m.InvitePage));
const JustosCorretorasPage = lazyPage(() =>
  import('./pages/producao/JustosCorretorasPage').then((m) => m.JustosCorretorasPage),
);
const JustosCorretoraFichaPage = lazyPage(() =>
  import('./pages/producao/JustosCorretoraFichaPage').then((m) => m.JustosCorretoraFichaPage),
);
const JustosPage = lazyPage(() =>
  import('./pages/producao/JustosPage').then((m) => m.JustosPage),
);
const YousePage = lazyPage(() =>
  import('./pages/producao/YousePage').then((m) => m.YousePage),
);
const MapfrePage = lazyPage(() =>
  import('./pages/producao/MapfrePage').then((m) => m.MapfrePage),
);
const EzzePage = lazyPage(() =>
  import('./pages/producao/EzzePage').then((m) => m.EzzePage),
);
const SuhaiPage = lazyPage(() =>
  import('./pages/producao/SuhaiPage').then((m) => m.SuhaiPage),
);
const ConferenciaPage = lazyPage(() =>
  import('./pages/producao/ConferenciaPage').then((m) => m.ConferenciaPage),
);
const FechamentoPage = lazyPage(() =>
  import('./pages/producao/FechamentoPage').then((m) => m.FechamentoPage),
);
const LoginPage = lazyPage(() => import('./pages/LoginPage').then((m) => m.LoginPage));
const MetasConfigPage = lazyPage(() =>
  import('./pages/metas/MetasConfigPage').then((m) => m.MetasConfigPage),
);
const MetasPage = lazyPage(() => import('./pages/metas/MetasPage').then((m) => m.MetasPage));
const PainelPage = lazyPage(() => import('./pages/PainelPage').then((m) => m.PainelPage));
const PipelinePage = lazyPage(() =>
  import('./pages/robos/PipelinePage').then((m) => m.PipelinePage),
);
const PontoPage = lazyPage(() => import('./pages/ponto/PontoPage').then((m) => m.PontoPage));
const PortalApp = lazyPage(() =>
  import('./pages/portal/PortalApp').then((m) => m.PortalApp),
);
const ProducaoComparativoPage = lazyPage(() =>
  import('./pages/producao/ProducaoComparativoPage').then((m) => m.ProducaoComparativoPage),
);
const ProducaoCorretorasPage = lazyPage(() =>
  import('./pages/producao/ProducaoCorretorasPage').then((m) => m.ProducaoCorretorasPage),
);
const ProducaoEscolhaPage = lazyPage(() =>
  import('./pages/producao/ProducaoEscolhaPage').then((m) => m.ProducaoEscolhaPage),
);
const ProducaoFichaPage = lazyPage(() =>
  import('./pages/producao/ProducaoFichaPage').then((m) => m.ProducaoFichaPage),
);
const ProducaoHistoricoPage = lazyPage(() =>
  import('./pages/producao/ProducaoHistoricoPage').then((m) => m.ProducaoHistoricoPage),
);
const ProducaoImportarPage = lazyPage(() =>
  import('./pages/producao/ProducaoImportarPage').then((m) => m.ProducaoImportarPage),
);
const ProducaoNaoVinculadosPage = lazyPage(() =>
  import('./pages/producao/ProducaoNaoVinculadosPage').then(
    (m) => m.ProducaoNaoVinculadosPage,
  ),
);
const ProducaoRamosInternosPage = lazyPage(() =>
  import('./pages/producao/ProducaoRamosInternosPage').then(
    (m) => m.ProducaoRamosInternosPage,
  ),
);
const TermosPage = lazyPage(() =>
  import('./pages/TermosPage').then((m) => m.TermosPage),
);
const ProducaoRegioesPage = lazyPage(() =>
  import('./pages/producao/ProducaoRegioesPage').then((m) => m.ProducaoRegioesPage),
);
const ProducaoVisaoGeralPage = lazyPage(() =>
  import('./pages/producao/ProducaoVisaoGeralPage').then((m) => m.ProducaoVisaoGeralPage),
);
const BradescoFontesPage = lazyPage(() =>
  import('./pages/producao/BradescoFontesPage').then((m) => m.BradescoFontesPage),
);
const RoboDetalhePage = lazyPage(() =>
  import('./pages/robos/RoboDetalhePage').then((m) => m.RoboDetalhePage),
);
const RobosPage = lazyPage(() => import('./pages/robos/RobosPage').then((m) => m.RobosPage));
const TrocarSenhaPage = lazyPage(() =>
  import('./pages/TrocarSenhaPage').then((m) => m.TrocarSenhaPage),
);
const UsersPage = lazyPage(() => import('./pages/UsersPage').then((m) => m.UsersPage));

const CORRETOR_DETALHE_RE = /^\/corretores\/([^/]+)\/?$/;
const BASE_CORRETOR_EDITAR_RE = /^\/base-corretores\/([^/]+)\/editar\/?$/;
const CADASTRO_PEDIDO_RE = /^\/cadastros\/pedidos\/([^/]+)\/?$/;
const ABAS_JUSTOS: Partial<Record<string, AbaJustos>> = {
  '/producao/justos': 'visao',
  '/producao/justos/analise': 'analise',
  '/producao/justos/configurar': 'configurar',
};
const PRODUCAO_FICHA_RE = /^\/producao\/bradesco\/corretoras\/([^/]+)\/?$/;
const PRODUCAO_FICHA_ANTIGA_RE = /^\/producao\/corretoras\/([^/]+)\/?$/;
const ROBO_DETALHE_RE = /^\/robos\/([^/]+)\/?$/;

function comBuscaEHash(destino: string, search: string, hash: string): string {
  return `${destino}${search}${hash}`;
}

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

  if (location.pathname === '/termos' || location.pathname === '/termos/') return <TermosPage />;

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
  if (location.pathname === '/trocar-senha') return <TrocarSenhaPage />;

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
  if (alertasPath === '/producao/youse') return <YousePage />;
  if (alertasPath === '/producao/suhai') return <SuhaiPage />;
  if (alertasPath === '/producao/mapfre' || alertasPath === '/producao/mapfre/enviar') return <MapfrePage />;
  if (alertasPath === '/producao/ezze') return <EzzePage />;
  if (alertasPath === '/producao/fechamento') return <FechamentoPage />;
  if (alertasPath === '/producao/conferencia') return <ConferenciaPage />;
  if (alertasPath === '/producao/justos/corretoras') return <JustosCorretorasPage />;
  const fichaJustos = /^\/producao\/justos\/corretoras\/([^/]+)$/.exec(alertasPath);
  if (fichaJustos?.[1]) return <JustosCorretoraFichaPage corretorId={fichaJustos[1]} />;
  const abaJustos = ABAS_JUSTOS[alertasPath];
  if (abaJustos) return <JustosPage aba={abaJustos} />;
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

  if (location.pathname.replace(/\/$/, '') === '/base-corretores/inativacoes') {
    return <InativacoesPage />;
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
    if (new URLSearchParams(location.search).size > 0) {
      return (
        <Redirect to={comBuscaEHash('/producao/bradesco', location.search, location.hash)} />
      );
    }
    return <ProducaoEscolhaPage />;
  }

  if (
    location.pathname === '/producao/bradesco' ||
    location.pathname === '/producao/bradesco/'
  ) {
    return <ProducaoVisaoGeralPage />;
  }

  if (
    location.pathname === '/producao/bradesco/fontes' ||
    location.pathname === '/producao/bradesco/fontes/'
  ) {
    return <BradescoFontesPage />;
  }

  if (
    location.pathname === '/producao/bradesco/corretoras' ||
    location.pathname === '/producao/bradesco/corretoras/'
  ) {
    return <ProducaoCorretorasPage />;
  }

  if (
    location.pathname === '/producao/corretoras' ||
    location.pathname === '/producao/corretoras/'
  ) {
    return (
      <Redirect
        to={comBuscaEHash('/producao/bradesco/corretoras', location.search, location.hash)}
      />
    );
  }

  if (
    location.pathname === '/producao/bradesco/regioes' ||
    location.pathname === '/producao/bradesco/regioes/'
  ) {
    return <ProducaoRegioesPage />;
  }

  if (location.pathname === '/producao/regioes' || location.pathname === '/producao/regioes/') {
    return (
      <Redirect to={comBuscaEHash('/producao/bradesco/regioes', location.search, location.hash)} />
    );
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

  const producaoFichaAntigaMatch = PRODUCAO_FICHA_ANTIGA_RE.exec(location.pathname);
  if (producaoFichaAntigaMatch?.[1]) {
    return (
      <Redirect
        to={comBuscaEHash(
          `/producao/bradesco/corretoras/${producaoFichaAntigaMatch[1]}`,
          location.search,
          location.hash,
        )}
      />
    );
  }

  if (
    location.pathname === '/producao/bradesco/comparativo' ||
    location.pathname === '/producao/bradesco/comparativo/'
  ) {
    return <ProducaoComparativoPage />;
  }

  if (
    location.pathname === '/producao/comparativo' ||
    location.pathname === '/producao/comparativo/'
  ) {
    return (
      <Redirect
        to={comBuscaEHash('/producao/bradesco/comparativo', location.search, location.hash)}
      />
    );
  }

  if (
    location.pathname === '/producao/bradesco/importar' ||
    location.pathname === '/producao/bradesco/importar/'
  ) {
    return <ProducaoImportarPage />;
  }

  if (location.pathname === '/producao/importar' || location.pathname === '/producao/importar/') {
    return (
      <Redirect
        to={comBuscaEHash('/producao/bradesco/importar', location.search, location.hash)}
      />
    );
  }

  if (
    location.pathname === '/producao/bradesco/historico' ||
    location.pathname === '/producao/bradesco/historico/'
  ) {
    return <ProducaoHistoricoPage />;
  }

  if (
    location.pathname === '/producao/historico' ||
    location.pathname === '/producao/historico/'
  ) {
    return (
      <Redirect
        to={comBuscaEHash('/producao/bradesco/historico', location.search, location.hash)}
      />
    );
  }

  if (
    location.pathname === '/producao/bradesco/nao-vinculados' ||
    location.pathname === '/producao/bradesco/nao-vinculados/'
  ) {
    return <ProducaoNaoVinculadosPage />;
  }

  if (
    location.pathname === '/producao/nao-vinculados' ||
    location.pathname === '/producao/nao-vinculados/' ||
    location.pathname === '/nao-vinculados' ||
    location.pathname === '/nao-vinculados/'
  ) {
    return (
      <Redirect
        to={comBuscaEHash('/producao/bradesco/nao-vinculados', location.search, location.hash)}
      />
    );
  }

  if (
    location.pathname === '/producao/bradesco/ramos-internos' ||
    location.pathname === '/producao/bradesco/ramos-internos/'
  ) {
    return <ProducaoRamosInternosPage />;
  }

  if (
    location.pathname === '/producao/ramos-internos' ||
    location.pathname === '/producao/ramos-internos/' ||
    location.pathname === '/ramos-internos' ||
    location.pathname === '/ramos-internos/'
  ) {
    return (
      <Redirect
        to={comBuscaEHash('/producao/bradesco/ramos-internos', location.search, location.hash)}
      />
    );
  }

  return <HomePage />;
}

function AppContent() {
  const { location } = useRouter();
  return (
    <ChunkErrorBoundary resetKey={location.pathname}>
      <Suspense
        fallback={
          <main className="session-loading" role="status" aria-live="polite">
            Carregando…
          </main>
        }
      >
        <AppRoutes />
      </Suspense>
    </ChunkErrorBoundary>
  );
}

export function App() {
  return (
    <RouterProvider>
      <AuthProvider>
        <AppContent />
      </AuthProvider>
    </RouterProvider>
  );
}

export default App;
