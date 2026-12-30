import { isPapelInterno, podeGerirCarteira } from '../../api/types';
import { useAuth } from '../../auth/AuthContext';
import { AppShell } from '../../components/AppShell';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';
import { Link } from '../../router';
import { ROBOS, SEGURADORAS, useConsulta, type Cartao, type Catalogo, type Fonte, type LeituraRobo, type NomeRobo } from './api';
import { CartaoFonte } from './CartaoFonte';
import { CaixaFalha, CartaoRobo } from './CartaoRobo';
import { AvisoSemAtualizacao, ChipSituacao, SeloEstado } from './Chips';
import { situacaoDe } from './disparo';
import { AlternadorVisao } from './NavegacaoRobos';
import { PrecisaDeVoce } from './PrecisaDeVoce';
import { lerRotinas, SaudeRotinas } from './SaudeRotinas';
import {
  formatarVersaoRobo,
  fraseRodada,
  FUNCAO,
  NOME,
  proximaVez,
  quando,
  RESULTADO_RODADA,
} from './robosUtils';
import { useTelaRobos } from './useTelaRobos';
import './robos.css';

function textoUltimaRotina(cartao: Cartao, leitura?: LeituraRobo): string {
  const rodada = leitura?.rodadas?.[0];
  if (leitura && leitura.rodadas === null && !cartao.ultima_rodada && !cartao.ultima_execucao) {
    return 'Não foi possível carregar';
  }
  if (rodada) {
    return `${quando(rodada.terminada_em)} — ${RESULTADO_RODADA[rodada.resultado]} (${fraseRodada(rodada)})`;
  }
  if (cartao.ultima_rodada) {
    return `${quando(cartao.ultima_rodada.terminada_em)} — ${RESULTADO_RODADA[cartao.ultima_rodada.resultado]}`;
  }
  if (cartao.ultima_execucao) {
    return quando(cartao.ultima_execucao);
  }
  return 'Ainda não rodou';
}

function CartaoRotina({
  cartao,
  leitura,
  catalogo,
  recem,
}: {
  cartao: Cartao;
  leitura?: LeituraRobo;
  catalogo: Catalogo;
  recem: boolean;
}) {
  const nome = NOME[cartao.robo];
  const situacao = situacaoDe(cartao, leitura, undefined, recem);
  const versao = formatarVersaoRobo(cartao.versao);

  return (
    <article className="routine-card">
      <div className="routine-top">
        <h3 className="routine-name">{nome}</h3>
        <ChipSituacao situacao={situacao} estado={cartao.estado} />
      </div>
      {cartao.versao ? (
        <div>
          <SeloEstado tom={versao.tom}>{versao.texto}</SeloEstado>
        </div>
      ) : null}
      <p className="routine-text">{FUNCAO[cartao.robo]}</p>
      <p className="routine-text">
        <strong>Última:</strong> {textoUltimaRotina(cartao, leitura)}
      </p>
      <p className="routine-text">
        <strong>Próxima:</strong> {proximaVez(cartao)}
      </p>
      <CaixaFalha cartao={cartao} catalogo={catalogo} />
      <div className="routine-foot">
        <Link
          to={`/robos/${cartao.robo}`}
          className="btn btn-secondary"
          aria-label={`Ver robô ${nome}`}
        >
          Ver robô
        </Link>
      </div>
    </article>
  );
}

function RobosConteudo() {
  const {
    gestor,
    catalogo,
    visao,
    cartoes,
    recentes,
    semAtualizacao,
    envios,
    recarregar,
    abrirDisparo,
    janelaDisparo,
    onUnauthorized,
  } = useTelaRobos();
  // Uma leitura só, para o bloco de saúde e para o "Precisa de você agora".
  const rotinas = useConsulta(lerRotinas, { onUnauthorized, recarga: 0 });

  const porGrupo = (grupo: readonly NomeRobo[]) =>
    grupo.flatMap((robo) => cartoes?.find((c) => c.robo === robo) ?? []);

  const seguradoras = porGrupo(SEGURADORAS);
  const coleta = porGrupo(['bradesco']);
  const apoio = porGrupo(['canario', 'backup']);
  const fontesDe = (grupo: Fonte['grupo']) => (visao?.fontes ?? []).filter((f) => f.grupo === grupo);

  const rotina = (cartao: Cartao) => (
    <CartaoRotina
      key={cartao.robo}
      cartao={cartao}
      leitura={visao?.robos[cartao.robo]}
      catalogo={catalogo}
      recem={recentes.has(cartao.robo)}
    />
  );
  const fonte = (f: Fonte) => <CartaoFonte key={f.id} fonte={f} recem={recentes.has(f.id)} />;
  const semFontes = (
    <p className="surface-card robo-vazio" role="alert">
      Não foi possível carregar estas leituras.
    </p>
  );

  return (
    <AppShell sectionTitle="Robôs" wide>
      <div className="robos-tela robos-painel">
        <div className="robos-conteudo">
          <div className="robo-cabecalho">
            <div>
              <h1 className="page-title">Robôs</h1>
              <p className="robo-sub">
                Os robôs preparam os cadastros e param na prévia. A Zurich faz a conferência documental e aguarda homologação do envio.
              </p>
            </div>
            <AlternadorVisao />
          </div>

          {visao && semAtualizacao ? (
            <AvisoSemAtualizacao boaEm={visao.boaEm} />
          ) : null}

          {!visao ? (
            <div className="skeleton-stack" role="status" aria-label="Carregando robôs">
              <div className="skeleton-block" style={{ height: 110 }} />
              <div className="skeleton-block" style={{ height: 280 }} />
              <div className="skeleton-block" style={{ height: 160 }} />
            </div>
          ) : !cartoes ? (
            <div className="alert alert-error" role="alert">
              <span>Não foi possível carregar os robôs.</span>
              <button type="button" className="btn btn-secondary" onClick={recarregar}>
                Tentar de novo
              </button>
            </div>
          ) : (
            <>
              <div className="robos-operacao">
                <PrecisaDeVoce
                  cartoes={cartoes}
                  catalogo={catalogo}
                  rotinas={rotinas}
                  semAtualizacao={semAtualizacao}
                />
                <SaudeRotinas {...rotinas} />
              </div>

              <section className="robo-secao" aria-labelledby="sec-seguradoras">
                <div className="robo-secao-topo">
                  <h2 id="sec-seguradoras" className="robo-titulo-secao">
                    Cadastro
                  </h2>
                  {seguradoras.length > 0 ? (
                    <span className="robo-sub">Abra uma etapa para ver os pedidos.</span>
                  ) : null}
                </div>
                {seguradoras.length === 0 ? (
                  <p className="surface-card robo-vazio">Nenhum robô de seguradora disponível.</p>
                ) : (
                  <div className="robots-grid">
                    {seguradoras.map((cartao) => (
                      <CartaoRobo
                        key={cartao.robo}
                        cartao={cartao}
                        leitura={visao.robos[cartao.robo]}
                        envio={envios[cartao.robo]}
                        catalogo={catalogo}
                        recem={recentes.has(cartao.robo)}
                        gestor={gestor}
                        onDisparar={abrirDisparo}
                      />
                    ))}
                  </div>
                )}
              </section>

              <section className="robo-secao" aria-labelledby="sec-coleta">
                <div className="robo-secao-topo">
                  <h2 id="sec-coleta" className="robo-titulo-secao">
                    Coleta de produção
                  </h2>
                  <span className="robo-sub">Produção baixada dos portais, no horário ou a pedido</span>
                </div>
                {coleta.length > 0 || fontesDe('coleta').length > 0 ? (
                  <div className="routines-grid">
                    {coleta.map(rotina)}
                    {fontesDe('coleta').map(fonte)}
                  </div>
                ) : visao.fontes ? (
                  <p className="surface-card robo-vazio">Nenhuma coleta disponível.</p>
                ) : null}
                {visao.fontes ? null : semFontes}
              </section>

              <section className="robo-secao" aria-labelledby="sec-leitura">
                <div className="robo-secao-topo">
                  <h2 id="sec-leitura" className="robo-titulo-secao">
                    Leitura das corretoras
                  </h2>
                  <span className="robo-sub">Lista de cada seguradora lida para a base de corretores</span>
                </div>
                {!visao.fontes ? semFontes : fontesDe('leitura').length > 0 ? (
                  <div className="routines-grid">{fontesDe('leitura').map(fonte)}</div>
                ) : (
                  <p className="surface-card robo-vazio">Nenhuma leitura disponível.</p>
                )}
              </section>

              <section className="robo-secao" aria-labelledby="sec-rotinas">
                <div className="robo-secao-topo">
                  <h2 id="sec-rotinas" className="robo-titulo-secao">
                    Rotinas
                  </h2>
                  <span className="robo-sub">Tarefas automáticas de apoio</span>
                </div>
                {apoio.length === 0 ? (
                  <p className="surface-card robo-vazio">Nenhuma rotina disponível.</p>
                ) : (
                  <div className="routines-grid">{apoio.map(rotina)}</div>
                )}
              </section>
            </>
          )}
        </div>

        {janelaDisparo}
      </div>
    </AppShell>
  );
}

export function RobosPage() {
  useDocumentTitle('Robôs');
  const { user } = useAuth();
  if (!isPapelInterno(user?.papel)) return <AcessoRestrito />;
  return podeGerirCarteira(user?.papel) ? <RobosConteudo /> : <ListaHistoricos />;
}

/** Comercial (#370): entrada para o histórico com prints de cada robô. */
function ListaHistoricos() {
  return (
    <AppShell sectionTitle="Robôs">
      <section className="robos-historicos">
        <h1 className="page-title">Robôs</h1>
        <p className="page-desc">Escolha um robô para ver as últimas rodadas e os prints.</p>
        <ul className="surface-card">
          {ROBOS.map((robo) => (
            <li key={robo}>
              <Link to={`/robos/${robo}`}>{NOME[robo]}</Link>
            </li>
          ))}
        </ul>
      </section>
    </AppShell>
  );
}

export function AcessoRestrito() {
  return (
    <AppShell sectionTitle="Acesso restrito">
      <section className="surface-card">
        <h1 className="page-title">Acesso restrito</h1>
        <p className="surface-card-desc">Esta área é exclusiva para gestor e administrativo.</p>
        <Link to="/" className="btn btn-secondary">
          Voltar ao início
        </Link>
      </section>
    </AppShell>
  );
}
