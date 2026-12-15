import { useCallback, useState } from 'react';
import { podeGerirCarteira } from '../../api/types';
import { useAuth } from '../../auth/AuthContext';
import { AppShell } from '../../components/AppShell';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';
import { Link, useRouter } from '../../router';
import {
  lerSemana,
  lerVisao,
  REFETCH_DISPARO_MS,
  REFETCH_ROBOS_MS,
  ROBOS,
  ROTINAS,
  SEGURADORAS,
  useCatalogo,
  useConsulta,
  type Cartao,
  type Catalogo,
  type NomeRobo,
  type Semana,
  type Visao,
} from './api';
import { ChipSituacao, Icone, UltimasRodadas } from './Chips';
import {
  detalheSituacao,
  emAndamento,
  motivoIndisponivel,
  situacaoDe,
  useDisparo,
  type Envios,
  type Situacao,
} from './disparo';
import { ErrosRecentes, SeletoresPropostos } from './ErrosRobos';
import { PainelDisparo } from './PainelDisparo';
import {
  contar,
  diaEmSaoPaulo,
  FUNCAO,
  haQuanto,
  NOME,
  proximaVez,
  quando,
  textoEsperando,
  textoSequencia,
} from './robosUtils';
import './robos.css';

const lerTodos = (signal: AbortSignal, anterior: Visao | null) => lerVisao(ROBOS, signal, anterior);

interface Linha {
  cartao: Cartao;
  situacao: Situacao;
  detalhe: string | null;
}

function FraseDoTopo({ linhas, catalogo }: { linhas: Linha[]; catalogo: Catalogo }) {
  const com = (...situacoes: Situacao[]) => linhas.filter((l) => situacoes.includes(l.situacao));
  const precisam = com('precisa');
  const correndo = com('na_fila', 'rodando');
  const emDia = com('em_dia', 'pronto').length;
  const semDados = com('sem_dados').length;
  const esperando = linhas.reduce((soma, l) => soma + l.cartao.esperando, 0);
  const fraseEspera =
    esperando > 0 ? `Há ${textoEsperando(esperando)} disparo.` : 'Nenhum pedido esperando.';
  const andamento = `Disparo em andamento: ${com('rodando').length} rodando e ${com('na_fila').length} na fila.`;

  const primeiro = precisam[0];
  if (primeiro) {
    const { robo, estado, ultimo_erro: erro } = primeiro.cartao;
    const nome = NOME[robo];
    const guia =
      estado === 'com_erro' && erro ? (catalogo[`${robo}.${erro.codigo}`] ?? catalogo[erro.codigo]) : undefined;
    const quem =
      precisam.length === 1
        ? `${nome} precisa de você.`
        : `${precisam.length} robôs precisam de você: ${precisam.map((l) => NOME[l.cartao.robo]).join(', ')}.`;
    return (
      <section className="robo-faixa robo-tom-erro" aria-label="Situação geral dos robôs">
        <Icone forma="erro" tamanho={24} />
        <div>
          <p className="robo-faixa-frase">
            {quem} {correndo.length > 0 ? andamento : `${contar(emDia, 'robô está', 'robôs estão')} em dia.`} {fraseEspera}
          </p>
          <p className="robo-faixa-nota">
            {nome}: {(primeiro.detalhe ?? 'veja o que aconteceu na página dele').replace(/\.$/, '')}. {guia?.como_corrigir}
          </p>
        </div>
        <Link to={`/robos/${robo}`} className="btn btn-primary">
          Resolver {nome}
        </Link>
      </section>
    );
  }
  if (correndo.length > 0) {
    return (
      <section className="robo-faixa robo-tom-andamento" aria-label="Situação geral dos robôs">
        <Icone forma="rodando" tamanho={24} />
        <div>
          <p className="robo-faixa-frase">{andamento}</p>
          <p className="robo-faixa-nota">Acompanhe cada robô nas linhas abaixo. Só as prévias estão sendo preparadas.</p>
        </div>
      </section>
    );
  }
  return (
    <section className="robo-faixa robo-tom-ok" aria-label="Situação geral dos robôs">
      <Icone forma="ok" tamanho={24} />
      <div>
        <p className="robo-faixa-frase">
          {semDados > 0
            ? `Nenhum robô com problema: ${emDia} em dia e ${semDados} ainda sem dados. `
            : `Tudo em dia com os ${linhas.length} robôs. `}
          {fraseEspera}
        </p>
        <p className="robo-faixa-nota">
          {esperando > 0 ? 'Dispare os robôs para preparar as prévias.' : 'Você não precisa fazer nada agora.'}
        </p>
      </div>
    </section>
  );
}

const NOMES_DIAS = ['Seg', 'Ter', 'Qua', 'Qui', 'Sex'];

function MetaSemana({ semana, erro, onTentar }: { semana: Semana | null; erro: boolean; onTentar: () => void }) {
  if (!semana) {
    return erro ? (
      <div className="alert alert-error" role="alert">
        Não foi possível carregar a meta da semana.
        <button type="button" className="btn btn-secondary" onClick={onTentar}>
          Tentar de novo
        </button>
      </div>
    ) : (
      <div className="skeleton-block" style={{ height: 96 }} role="status" aria-label="Carregando a meta da semana" />
    );
  }
  const total = semana.preparados + semana.esperando;
  if (total === 0) return <p className="robo-vazio">Nenhum pedido nesta semana</p>;
  const hoje = diaEmSaoPaulo();
  const maior = Math.max(1, ...semana.dias.map((d) => d.preparados));
  return (
    <>
      <div className="robo-meta-numeros">
        <p className="robo-meta-total">
          {semana.preparados} <span>de {contar(total, 'pedido', 'pedidos')}</span>
        </p>
        <p className="robo-sub">
          {semana.esperando === 0
            ? 'Todos preparados'
            : contar(semana.esperando, 'ainda espera', 'ainda esperam')}
        </p>
      </div>
      <ol className="robo-semana" aria-label="Pedidos preparados por dia">
        {semana.dias.map((d, i) => (
          <li key={d.data} className={d.data === hoje ? 'robo-dia robo-dia-hoje' : 'robo-dia'}>
            <span className="robo-dia-barra" aria-hidden="true">
              <span style={{ width: `${(d.preparados / maior) * 100}%` }} />
            </span>
            <strong>
              {NOMES_DIAS[i]}
              {d.data === hoje ? ' · hoje' : ''}
            </strong>
            <span className="robo-sub">{d.data > hoje ? 'A seguir' : contar(d.preparados, 'pedido', 'pedidos')}</span>
          </li>
        ))}
      </ol>
    </>
  );
}

function Sequencias({ cartoes }: { cartoes: Cartao[] }) {
  const ordenados = [...cartoes].sort((a, b) => (b.dias_sem_falha ?? -1) - (a.dias_sem_falha ?? -1));
  const mantendo = cartoes.filter((c) => (c.dias_sem_falha ?? 0) > 0).length;
  return (
    <div className="robo-sequencia">
      <div className="robo-cabecalho">
        <h2 className="robo-titulo">Dias seguidos sem falha</h2>
        <span className="robo-sub">
          {mantendo} de {cartoes.length} mantendo a sequência
        </span>
      </div>
      <ul className="robo-sequencia-lista">
        {ordenados.map(({ robo, dias_sem_falha: dias }) => (
          <li key={robo}>
            <span className="robo-sequencia-nome">{NOME[robo]}</span>
            {dias ? (
              // 30 dias é o que o histórico guarda
              <span className="robo-trilho" aria-hidden="true">
                <span style={{ width: `${Math.min(100, (dias / 30) * 100)}%` }} />
              </span>
            ) : null}
            <span className={dias === 0 ? 'robo-sequencia-zero' : 'robo-sub'}>{textoSequencia(dias)}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function TabelaRobos({
  titulo,
  linhas,
  visao,
  envios,
  gestor,
  onDisparar,
}: {
  titulo: string;
  linhas: Linha[];
  visao: Visao;
  envios: Envios;
  gestor: boolean;
  onDisparar: (robo: NomeRobo) => void;
}) {
  return (
    <section className="robo-grupo" aria-label={titulo}>
      <div className="robo-cabecalho">
        <h2 className="robo-titulo robo-titulo-grupo">{titulo}</h2>
        <span className="robo-sub">{contar(linhas.length, 'robô', 'robôs')}</span>
      </div>
      {linhas.length === 0 ? (
        <p className="robo-bloco robo-vazio">Nenhum robô neste grupo.</p>
      ) : (
        <div className="robo-tabela-caixa">
          <table className="robo-tabela">
            <thead>
              <tr>
                <th scope="col">Robô</th>
                <th scope="col">Estado</th>
                <th scope="col">Última vez</th>
                <th scope="col">Próxima vez</th>
                <th scope="col">Últimas rodadas</th>
                <th scope="col">Ação</th>
              </tr>
            </thead>
            <tbody>
              {linhas.map(({ cartao, situacao, detalhe }) => {
                const { robo, esperando, ultima_execucao: ultima } = cartao;
                const impedimento = motivoIndisponivel(cartao, situacao, gestor);
                const idMotivo = `motivo-${robo}`;
                return (
                  <tr key={robo} className={situacao === 'precisa' ? 'robo-linha-atencao' : undefined}>
                    <th scope="row" className="robo-cel-nome">
                      <Link to={`/robos/${robo}`} className="robo-link">
                        {NOME[robo]}
                      </Link>
                      <p className="robo-sub">{FUNCAO[robo]}</p>
                      {SEGURADORAS.includes(robo) ? (
                        <p className={esperando > 0 ? 'robo-espera' : 'robo-sub'}>
                          {esperando > 0 ? textoEsperando(esperando) : 'Nenhum pedido esperando'}
                        </p>
                      ) : null}
                    </th>
                    <td className="robo-cel-estado">
                      <span className="robo-rotulo">Estado</span>
                      <ChipSituacao situacao={situacao} />
                      {detalhe ? (
                        <p className="robo-sub robo-detalhe" role={envios[robo]?.mensagem ? 'alert' : undefined}>
                          {detalhe}
                        </p>
                      ) : null}
                    </td>
                    <td>
                      <span className="robo-rotulo">Última vez</span>
                      <p className="robo-tempo">{ultima ? quando(ultima) : 'Ainda não rodou'}</p>
                      {ultima ? <p className="robo-sub">{haQuanto(ultima)}</p> : null}
                    </td>
                    <td>
                      <span className="robo-rotulo">Próxima vez</span>
                      <p className="robo-tempo">{proximaVez(cartao)}</p>
                    </td>
                    <td className="robo-cel-rodadas">
                      <span className="robo-rotulo">Últimas rodadas</span>
                      <UltimasRodadas rodadas={visao.robos[robo]?.rodadas ?? null} />
                    </td>
                    <td className="robo-cel-acao">
                      <button
                        type="button"
                        className="btn btn-secondary"
                        aria-label={`Disparar ${NOME[robo]}`}
                        aria-describedby={impedimento ? idMotivo : undefined}
                        disabled={Boolean(impedimento)}
                        onClick={() => onDisparar(robo)}
                      >
                        Disparar
                      </button>
                      {impedimento ? (
                        <p id={idMotivo} className="robo-sub">
                          {impedimento}
                        </p>
                      ) : null}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

function RobosConteudo() {
  const { user, clearSession } = useAuth();
  const { navigate } = useRouter();
  const gestor = user?.papel === 'gestor';
  const catalogo = useCatalogo();

  const [recarga, setRecarga] = useState(0);
  const [painel, setPainel] = useState(false);
  const [lote, setLote] = useState<NomeRobo[] | null>(null);
  const [rapido, setRapido] = useState(false);

  const recarregar = useCallback(() => setRecarga((n) => n + 1), []);
  const onUnauthorized = useCallback(() => {
    clearSession();
    navigate('/entrar', { replace: true });
  }, [clearSession, navigate]);

  const consulta = { onUnauthorized, recarga, intervaloMs: rapido ? REFETCH_DISPARO_MS : REFETCH_ROBOS_MS };
  const { dados: visao } = useConsulta(lerTodos, consulta);
  const { dados: semana, erro: erroSemana } = useConsulta(lerSemana, consulta);
  const { envios, disparar } = useDisparo(onUnauthorized, recarregar);

  const cartoes = visao?.cartoes ?? null;
  const linhas: Linha[] = (cartoes ?? []).map((cartao) => {
    const leitura = visao?.robos[cartao.robo];
    const situacao = situacaoDe(cartao, leitura, envios[cartao.robo]);
    return {
      cartao,
      situacao,
      detalhe: detalheSituacao(situacao, cartao, catalogo, leitura, envios[cartao.robo]),
    };
  });
  const correndo = linhas.filter((l) => emAndamento(l.situacao));
  if (rapido !== correndo.length > 0) setRapido(correndo.length > 0);
  const loteCorrendo = correndo.some((l) => lote?.includes(l.cartao.robo));
  const esperando = linhas.reduce((soma, l) => soma + l.cartao.esperando, 0);
  const doGrupo = (grupo: readonly NomeRobo[]) =>
    grupo.flatMap((robo) => linhas.find((l) => l.cartao.robo === robo) ?? []);

  function abrirPainel() {
    if (!loteCorrendo) setLote(null);
    setPainel(true);
  }

  return (
    <AppShell sectionTitle="Robôs" wide>
      <div className="robos-tela">
        <div className="robos-conteudo">
          <div className="robo-cabecalho">
            <div>
              <h1 className="page-title">Robôs</h1>
              {cartoes ? (
                <p className="robo-sub">
                  {contar(cartoes.length, 'robô', 'robôs')} · {textoEsperando(esperando)}
                </p>
              ) : null}
            </div>
            {cartoes ? (
              <button
                type="button"
                className={`btn ${linhas.some((l) => l.situacao === 'precisa') ? 'btn-secondary' : 'btn-primary'}`}
                onClick={abrirPainel}
              >
                <Icone forma="disparar" />
                {loteCorrendo ? 'Ver andamento do disparo' : 'Disparar todos'}
              </button>
            ) : null}
          </div>

          {!visao ? (
            <div className="skeleton-stack" role="status" aria-label="Carregando robôs">
              <div className="skeleton-block" style={{ height: 76 }} />
              <div className="skeleton-block" style={{ height: 210 }} />
              <div className="skeleton-block" style={{ height: 380 }} />
            </div>
          ) : !cartoes ? (
            <div className="alert alert-error" role="alert">
              Não foi possível carregar os robôs.
              <button type="button" className="btn btn-secondary" onClick={recarregar}>
                Tentar de novo
              </button>
            </div>
          ) : (
            <>
              <FraseDoTopo linhas={linhas} catalogo={catalogo} />
              <section className="robo-bloco robo-ritmo" aria-label="Meta da semana e sequência sem falha">
                <div className="robo-meta">
                  <div>
                    <h2 className="robo-titulo">Meta da semana</h2>
                    <p className="robo-sub">Pedidos com a prévia preparada, de segunda a sexta</p>
                  </div>
                  <MetaSemana semana={semana} erro={erroSemana} onTentar={recarregar} />
                </div>
                <Sequencias cartoes={cartoes} />
              </section>
              {(
                [
                  ['Cadastro nas seguradoras', SEGURADORAS],
                  ['Rotinas', ROTINAS],
                ] as const
              ).map(([titulo, grupo]) => (
                <TabelaRobos
                  key={titulo}
                  titulo={titulo}
                  linhas={doGrupo(grupo)}
                  visao={visao}
                  envios={envios}
                  gestor={gestor}
                  onDisparar={(robo) => void disparar([robo], visao.robos)}
                />
              ))}
            </>
          )}

          {gestor ? <SeletoresPropostos /> : null}
          <ErrosRecentes onUnauthorized={onUnauthorized} />
        </div>

        {painel && visao && cartoes ? (
          <PainelDisparo
            cartoes={cartoes}
            visao={visao}
            envios={envios}
            catalogo={catalogo}
            gestor={gestor}
            lote={lote}
            onConfirmar={(robos) => {
              setLote(robos);
              void disparar(robos, visao.robos);
            }}
            onClose={() => setPainel(false)}
          />
        ) : null}
      </div>
    </AppShell>
  );
}

export function RobosPage() {
  useDocumentTitle('Robôs');
  const { user } = useAuth();
  if (!podeGerirCarteira(user?.papel)) return <AcessoRestrito />;
  return <RobosConteudo />;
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
