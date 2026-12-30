import { useCallback, useEffect, useId, useMemo, useRef, useState } from 'react';
import { ApiError } from '../../api/client';
import {
  getFontesBradesco,
  type CorretoraFontesBradesco,
  type FontesBradesco,
  type MesFontesBradesco,
  type MotivoSemDiferencaBradesco,
  type SituacaoConsultaBradesco,
} from '../../api/producao';
import { useAuth } from '../../auth/AuthContext';
import { AppShell } from '../../components/AppShell';
import { IconChevronDown } from '../../components/Icons';
import {
  ProducaoAcessoRestrito,
  ProducaoErro,
  ProducaoSkeleton,
} from '../../components/producao/ProducaoStates';
import { ProducaoSubnav } from '../../components/producao/ProducaoSubnav';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';
import { useRouter } from '../../router';
import './BradescoFontesPage.css';

const MESES_NOME = [
  'Janeiro',
  'Fevereiro',
  'Março',
  'Abril',
  'Maio',
  'Junho',
  'Julho',
  'Agosto',
  'Setembro',
  'Outubro',
  'Novembro',
  'Dezembro',
] as const;

const MOTIVO_SEM_DIFERENCA: Record<MotivoSemDiferencaBradesco, string> = {
  sem_consulta: 'sem Consulta',
  sem_fonte: 'sem arquivo',
  periodo_diferente: 'período diferente',
};

const DATE_BR_SP = new Intl.DateTimeFormat('pt-BR', {
  timeZone: 'America/Sao_Paulo',
  day: '2-digit',
  month: '2-digit',
  year: 'numeric',
});

function parsePartesMes(iso: string): { ano: string; mesNumero: number } | null {
  const m = /^(\d{4})-(\d{2})-\d{2}/.exec(iso);
  if (!m) return null;
  const mesNumero = Number.parseInt(m[2]!, 10);
  if (mesNumero < 1 || mesNumero > 12) return null;
  return { ano: m[1]!, mesNumero };
}

function nomeMesSimples(iso: string): string {
  const partes = parsePartesMes(iso);
  if (!partes) return iso;
  return MESES_NOME[partes.mesNumero - 1] ?? iso;
}

function rotuloMes(iso: string, situacao: SituacaoConsultaBradesco): string {
  const partes = parsePartesMes(iso);
  const base = partes ? `${MESES_NOME[partes.mesNumero - 1]} ${partes.ano}` : iso;
  if (situacao === 'parcial') return `${base} (parcial)`;
  if (situacao === 'sem_leitura') return `${base} (sem leitura)`;
  return base;
}

function diaMes(iso: string): string {
  const m = /^\d{4}-(\d{2})-(\d{2})/.exec(iso);
  return m ? `${m[2]}/${m[1]}` : iso;
}

function diaMesAno(iso: string): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso);
  return m ? `${m[3]}/${m[2]}/${m[1]}` : iso;
}

function mesAno(iso: string): string {
  const m = /^(\d{4})-(\d{2})/.exec(iso);
  return m ? `${m[2]}/${m[1]}` : iso;
}

function formatarDataLeitura(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return diaMesAno(iso);
  return DATE_BR_SP.format(date);
}

function parseCentavos(valor: string | null | undefined): number | null {
  if (valor === null || valor === undefined) return null;
  const trimmed = valor.trim();
  if (!trimmed) return null;
  const num = Number(trimmed);
  if (!Number.isFinite(num)) return null;
  return Math.round(num * 100);
}

function formatarReais(centavos: number): string {
  const abs = Math.abs(centavos) / 100;
  const formatted = abs.toLocaleString('pt-BR', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
  return `${centavos < 0 ? '− ' : ''}R$ ${formatted}`;
}

function formatarDiferenca(centavos: number): string {
  if (centavos === 0) return formatarReais(0);
  return `${centavos > 0 ? '+ ' : ''}${formatarReais(centavos)}`;
}

function foraDaJanela180Dias(mesIso: string): boolean {
  const partes = parsePartesMes(mesIso);
  if (!partes) return false;
  const agora = new Date();
  const hojeUtc = Date.UTC(agora.getFullYear(), agora.getMonth(), agora.getDate());
  const mesUtc = Date.UTC(Number(partes.ano), partes.mesNumero - 1, 1);
  return Math.floor((hojeUtc - mesUtc) / 86_400_000) > 180;
}

function ordenarCorretoras(
  corretoras: CorretoraFontesBradesco[],
  mapaComparavel: boolean,
): CorretoraFontesBradesco[] {
  return corretoras
    .map((item, idx) => ({ item, idx }))
    .sort((a, b) => {
      if (a.item.fora !== b.item.fora) return a.item.fora ? 1 : -1;
      if (mapaComparavel) {
        const da = parseCentavos(a.item.dif_mapa);
        const db = parseCentavos(b.item.dif_mapa);
        if ((da === null) !== (db === null)) return da === null ? 1 : -1;
        if (da !== null && db !== null) {
          const diff = Math.abs(db) - Math.abs(da);
          if (diff !== 0) return diff;
        }
      }
      return a.idx - b.idx;
    })
    .map(({ item }) => item);
}

interface CartaoFonteProps {
  titulo: string;
  mede: string;
  valor: string | null;
  vazioTexto: string;
  quando: string;
  itens: readonly string[];
}

function CartaoFonte({ titulo, mede, valor, vazioTexto, quando, itens }: CartaoFonteProps) {
  const centavos = parseCentavos(valor);
  return (
    <article className="cf-card">
      <h2>{titulo}</h2>
      <p className="cf-mede">{mede}</p>
      <p className={centavos === null ? 'cf-valor vazio' : 'cf-valor'}>
        {centavos === null ? vazioTexto : formatarReais(centavos)}
      </p>
      <p className="cf-quando">{quando}</p>
      <ul>
        {itens.map((item) => (
          <li key={item}>{item}</li>
        ))}
      </ul>
    </article>
  );
}

function renderValorCelula(valor: string | null, ausenteFonte: boolean, textoAusenteFonte: string) {
  if (ausenteFonte) {
    return <span className="cf-nada">{textoAusenteFonte}</span>;
  }
  const centavos = parseCentavos(valor);
  if (centavos === null) {
    return <span className="cf-nada">não aparece</span>;
  }
  return formatarReais(centavos);
}

function renderDiferencaCelula(
  valor: string | null,
  fora: boolean,
  motivo: MotivoSemDiferencaBradesco | null,
) {
  if (fora) {
    return <span className="cf-nada">fora da Consulta</span>;
  }
  if (motivo !== null) {
    return <span className="cf-nada">{MOTIVO_SEM_DIFERENCA[motivo]}</span>;
  }
  const centavos = parseCentavos(valor);
  if (centavos === null) {
    return <span className="cf-nada">só em uma fonte</span>;
  }
  return formatarDiferenca(centavos);
}

interface ResultadoCarga {
  key: string;
  resolvedKey: string;
  dados?: FontesBradesco;
  erro?: string;
}

export function BradescoFontesPage() {
  useDocumentTitle('Produção · Bradesco · Fontes');

  const { user, clearSession } = useAuth();
  const { location, navigate } = useRouter();
  const gestor = user?.papel === 'gestor';
  const mesSelectId = useId();

  const mesUrl = useMemo(() => {
    return new URLSearchParams(location.search).get('mes')?.trim() ?? '';
  }, [location.search]);

  const [reloadKey, setReloadKey] = useState(0);
  const requestKey = `${mesUrl}|${reloadKey}`;

  const [resultado, setResultado] = useState<ResultadoCarga | null>(null);
  const [mesesOpcoes, setMesesOpcoes] = useState<MesFontesBradesco[]>([]);

  const reqIdRef = useRef(0);
  const loadedKeyRef = useRef<string | null>(null);

  const handleUnauthorized = useCallback(() => {
    clearSession();
    navigate('/entrar', { replace: true });
  }, [clearSession, navigate]);

  useEffect(() => {
    if (!gestor) return;
    if (loadedKeyRef.current === requestKey) return;

    let active = true;
    const reqId = ++reqIdRef.current;
    const controller = new AbortController();

    getFontesBradesco(mesUrl || undefined, controller.signal)
      .then((res) => {
        if (!active || reqId !== reqIdRef.current) return;
        const resolvedKey = `${res.mes}|${reloadKey}`;
        loadedKeyRef.current = resolvedKey;
        setResultado({ key: requestKey, resolvedKey, dados: res });

        const temAtual = res.meses.some((item) => item.mes === res.mes);
        setMesesOpcoes(
          temAtual ? res.meses : [{ mes: res.mes, consulta: res.consulta.situacao }, ...res.meses],
        );

        if (!mesUrl) {
          navigate(`${location.pathname}?mes=${encodeURIComponent(res.mes)}`, {
            replace: true,
            state: location.state,
          });
        }
      })
      .catch((error: unknown) => {
        if (!active || reqId !== reqIdRef.current) return;
        if (error instanceof DOMException && error.name === 'AbortError') return;
        if (error instanceof ApiError && error.status === 401) {
          handleUnauthorized();
          return;
        }
        loadedKeyRef.current = null;
        setResultado({
          key: requestKey,
          resolvedKey: requestKey,
          erro:
            error instanceof ApiError && error.detail
              ? error.detail
              : 'Não foi possível carregar a comparação das fontes.',
        });
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [
    gestor,
    mesUrl,
    reloadKey,
    requestKey,
    handleUnauthorized,
    location.pathname,
    location.state,
    navigate,
  ]);

  const atual =
    resultado && (resultado.key === requestKey || resultado.resolvedKey === requestKey)
      ? resultado
      : null;
  const dados = atual?.dados ?? null;
  const erro = atual?.erro ?? null;
  const loading = gestor && !atual;

  const mapaComparavel = dados?.sem_diferenca_mapa === null;
  const premioComparavel = dados?.sem_diferenca_premio_aceito === null;

  const corretorasOrdenadas = useMemo(() => {
    if (!dados) return [];
    return ordenarCorretoras(dados.corretoras, mapaComparavel);
  }, [dados, mapaComparavel]);

  const handleTrocarMes = (novoMes: string) => {
    if (!novoMes || novoMes === mesUrl) return;
    loadedKeyRef.current = null;
    navigate(`${location.pathname}?mes=${encodeURIComponent(novoMes)}`, {
      state: location.state,
    });
  };

  if (user && !gestor) {
    return (
      <AppShell sectionTitle="Bradesco" sectionParent={{ to: '/producao', label: 'Produção' }}>
        <ProducaoSubnav />
        <ProducaoAcessoRestrito mensagem="Esta área está disponível apenas para o perfil gestor." />
      </AppShell>
    );
  }

  const mesAtivo = mesUrl || dados?.mes || '';
  const semLeitura = dados?.consulta.situacao === 'sem_leitura';
  const parcial = dados?.consulta.situacao === 'parcial';
  const algumaComparavel = mapaComparavel || premioComparavel;

  const consultaQuando = (() => {
    if (!dados || semLeitura) return 'nunca foi lida';
    const { lida_em, lida_de, lida_ate } = dados.consulta;
    if (!lida_em || !lida_de || !lida_ate) return 'leitura registrada';
    return `lida em ${formatarDataLeitura(lida_em)} · emissões de ${diaMes(lida_de)} a ${diaMes(lida_ate)}`;
  })();

  const mapaQuando = (() => {
    if (!dados || dados.mapa.total === null || !dados.mapa.corte) {
      return 'nenhum arquivo importado';
    }
    const prefixo = dados.mapa.origem === 'bi_xlsx' ? 'planilha do BI' : 'PDF do Mapa';
    return `${prefixo} · corte em ${diaMesAno(dados.mapa.corte)}`;
  })();

  const premioQuando = (() => {
    if (!dados || dados.premio_aceito.total === null || !dados.premio_aceito.competencia) {
      return 'nenhum arquivo importado';
    }
    return `arquivo de Prêmio Aceito de ${mesAno(dados.premio_aceito.competencia)}`;
  })();

  const subtituloDiferencas = (() => {
    if (!dados) return '';
    if (mapaComparavel) {
      return 'Cada diferença é a fonte menos a Consulta. Maiores diferenças do Mapa primeiro.';
    }
    if (premioComparavel) {
      return 'Cada diferença é a fonte menos a Consulta.';
    }
    if (semLeitura) {
      return 'Sem diferença calculada neste mês: falta a leitura da Consulta.';
    }
    if (
      dados.sem_diferenca_mapa === 'periodo_diferente' ||
      dados.sem_diferenca_premio_aceito === 'periodo_diferente'
    ) {
      return 'Sem diferença calculada neste mês: os períodos não são os mesmos.';
    }
    return 'Sem diferença calculada neste mês.';
  })();

  const somaCruaCentavos = parseCentavos(dados?.consulta.soma_crua);
  const frotaCentavos = parseCentavos(dados?.consulta.frota);
  const endossoCentavos = parseCentavos(dados?.consulta.endosso);
  const foraCentavos = parseCentavos(dados?.consulta.corretoras_fora);
  const consultaTotalCentavos = parseCentavos(dados?.consulta.total);
  const frotasSemItem0 = dados?.consulta.frotas_sem_item_0 ?? 0;

  return (
    <AppShell sectionTitle="Bradesco" sectionParent={{ to: '/producao', label: 'Produção' }}>
      <ProducaoSubnav />

      <div className="cf">
        <header className="cf-topo">
          <h1>Comparar fontes</h1>
          {mesesOpcoes.length > 0 ? (
            <span className="cf-mes">
              <label className="sr-only" htmlFor={mesSelectId}>
                Mês
              </label>
              <select
                id={mesSelectId}
                value={mesAtivo}
                onChange={(e) => handleTrocarMes(e.target.value)}
              >
                {mesesOpcoes.map((item) => (
                  <option key={item.mes} value={item.mes}>
                    {rotuloMes(item.mes, item.consulta)}
                  </option>
                ))}
              </select>
              {IconChevronDown}
            </span>
          ) : null}
        </header>

        {erro ? (
          <ProducaoErro
            mensagem={erro}
            onRetry={() => {
              loadedKeyRef.current = null;
              setReloadKey((k) => k + 1);
            }}
          />
        ) : null}

        {loading ? <ProducaoSkeleton label="Carregando comparação das fontes…" /> : null}

        {!loading && !erro && dados ? (
          <div className="cf-grid" aria-live="polite">
            {parcial ? (
              <div className="alert alert-warn" role="status">
                <span>
                  <strong>{nomeMesSimples(dados.mes)} está incompleto na Consulta.</strong>{' '}
                  {dados.consulta.lida_de
                    ? `Ela começa em ${diaMes(dados.consulta.lida_de)}: o portal só mostra 180 dias. `
                    : 'O portal só mostra 180 dias. '}
                  {!algumaComparavel
                    ? 'Os outros dois valem o mês inteiro, por isso a tela não calcula diferença.'
                    : null}
                </span>
              </div>
            ) : null}

            {semLeitura ? (
              <div className="alert alert-warn" role="status">
                <span>
                  {foraDaJanela180Dias(dados.mes) ? (
                    <>
                      <strong>{nomeMesSimples(dados.mes)} não tem Consulta Expressa.</strong> O mês
                      saiu da janela de 180 dias do portal antes da primeira leitura e não dá mais
                      para recuperar.
                    </>
                  ) : (
                    <>
                      <strong>{nomeMesSimples(dados.mes)} ainda não tem Consulta Expressa.</strong>{' '}
                      Quando houver leitura para este mês, ela aparece aqui.
                    </>
                  )}
                </span>
              </div>
            ) : null}

            <section className="cf-fontes" aria-label="As três fontes">
              <CartaoFonte
                titulo="Consulta Expressa"
                mede="Apólices emitidas no mês."
                valor={semLeitura ? null : dados.consulta.total}
                vazioTexto="Sem leitura"
                quando={consultaQuando}
                itens={[
                  'Conta o prêmio líquido na data de emissão.',
                  'Não conta endosso nem as corretoras fora.',
                  'Frota entra uma vez só.',
                ]}
              />
              <CartaoFonte
                titulo="Mapa de Produção"
                mede="A produção que o portal do Bradesco calcula."
                valor={dados.mapa.total}
                vazioTexto="Sem arquivo"
                quando={mapaQuando}
                itens={[
                  'Inclui endosso e valores negativos.',
                  'Inclui as corretoras fora.',
                  'Segue o critério do próprio Bradesco.',
                ]}
              />
              <CartaoFonte
                titulo="Prêmio Aceito"
                mede="Parcelas pagas no mês."
                valor={dados.premio_aceito.total}
                vazioTexto="Sem arquivo"
                quando={premioQuando}
                itens={[
                  'Conta pela data do pagamento, não pela emissão.',
                  'Venda de um mês pode aparecer nos seguintes.',
                ]}
              />
            </section>

            <p className="cf-mede">
              Os três valores não são somados: cada um mede uma coisa.{' '}
              <strong>Prêmio Aceito não bate mês a mês</strong> com os outros porque usa outra
              data; diferença nele não é erro. Nada aqui muda as Metas.
            </p>

            {!semLeitura ? (
              <section className="cf-card cf-lado" aria-labelledby="cf-fora-heading">
                <h3 id="cf-fora-heading">O que a Consulta deixou de fora</h3>
                <dl className="cf-fora">
                  <div>
                    <dt>Tudo o que a Consulta listou</dt>
                    <dd>{somaCruaCentavos === null ? '—' : formatarReais(somaCruaCentavos)}</dd>
                  </div>
                  <div>
                    <dt>
                      Frota
                      <small>itens já somados na linha da frota</small>
                    </dt>
                    <dd>
                      {frotaCentavos === null
                        ? '—'
                        : `− ${formatarReais(Math.abs(frotaCentavos))}`}
                    </dd>
                  </div>
                  <div>
                    <dt>
                      Endosso
                      <small>alterações de apólice</small>
                    </dt>
                    <dd>
                      {endossoCentavos === null
                        ? '—'
                        : `− ${formatarReais(Math.abs(endossoCentavos))}`}
                    </dd>
                  </div>
                  <div>
                    <dt>
                      Corretoras fora
                      <small>lista definida pela gestão</small>
                    </dt>
                    <dd>
                      {foraCentavos === null ? '—' : `− ${formatarReais(Math.abs(foraCentavos))}`}
                    </dd>
                  </div>
                  <div className="total">
                    <dt>Valor da Consulta</dt>
                    <dd>
                      {consultaTotalCentavos === null ? '—' : formatarReais(consultaTotalCentavos)}
                    </dd>
                  </div>
                </dl>
                {frotasSemItem0 > 0 ? (
                  <p className="cf-mede cf-frotas-nota">
                    {frotasSemItem0 === 1
                      ? '1 frota veio sem a linha de total; os itens dela foram contados um a um.'
                      : `${frotasSemItem0} frotas vieram sem a linha de total; os itens delas foram contados um a um.`}
                  </p>
                ) : null}
              </section>
            ) : null}

            <section className="cf-card" aria-labelledby="cf-corretoras-heading">
              <h3 id="cf-corretoras-heading">Diferença por corretora</h3>
              <p className="cf-mede">{subtituloDiferencas}</p>
              {corretorasOrdenadas.length > 0 ? (
                <div className="cf-tabela-wrap">
                  <table className="cf-tabela">
                    <thead>
                      <tr>
                        <th scope="col">Corretora</th>
                        <th scope="col">Consulta</th>
                        <th scope="col">Mapa</th>
                        <th scope="col">Mapa − Consulta</th>
                        <th scope="col">Prêmio Aceito</th>
                        <th scope="col">P. Aceito − Consulta</th>
                      </tr>
                    </thead>
                    <tbody>
                      {corretorasOrdenadas.map((c, idx) => (
                        <tr key={`${c.nome}-${idx}`}>
                          <td>{c.nome}</td>
                          <td data-r="Consulta">
                            {semLeitura ? (
                              <span className="cf-nada">sem leitura</span>
                            ) : c.fora ? (
                              <span className="cf-nada">fora da conta</span>
                            ) : (
                              renderValorCelula(c.consulta, false, 'sem leitura')
                            )}
                          </td>
                          <td data-r="Mapa">
                            {renderValorCelula(c.mapa, dados.mapa.total === null, 'sem arquivo')}
                          </td>
                          <td className="cf-dif" data-r="Mapa − Consulta">
                            {renderDiferencaCelula(
                              c.dif_mapa,
                              c.fora,
                              dados.sem_diferenca_mapa,
                            )}
                          </td>
                          <td data-r="Prêmio Aceito">
                            {renderValorCelula(
                              c.premio_aceito,
                              dados.premio_aceito.total === null,
                              'sem arquivo',
                            )}
                          </td>
                          <td className="cf-nada" data-r="P. Aceito − Consulta">
                            {renderDiferencaCelula(
                              c.dif_premio_aceito,
                              c.fora,
                              dados.sem_diferenca_premio_aceito,
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <p className="cf-mede cf-vazio-tabela">
                  Nenhuma corretora encontrada nas fontes deste mês.
                </p>
              )}
            </section>
          </div>
        ) : null}
      </div>
    </AppShell>
  );
}
