import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from '../../App';
import { calcularFatias } from '../../components/comum/BarraValor';
import { BarraValor } from '../../components/producao/conferencia/BarraValor';
import { frase, mesesDaLista, type Conferencia, type DetalheConferencia, type PreviaMetas, type Seguradora } from '../../components/producao/conferencia/textos';

const seg = (seguradora: string, nome: string, estado: Seguradora['estado'], valor: string | null, extra: Partial<Seguradora> = {}): Seguradora => ({
  seguradora, nome, estado, valor, portal: valor, crm: valor, metas: valor, motivo_metas: null, onde: null, falta: null,
  motivo: null, dados_de: '2026-12-01T10:42:00Z', dados_ate: null, nao_enviado_metas: false, acao: null, ...extra,
});
const JUSTOS = seg('justos', 'Justos', 'nao_bate', '1000.00', {
  metas: '900.00', onde: 'metas', falta: '100.00', motivo: 'metas_diferente',
});
const BRADESCO = seg('bradesco', 'Bradesco', 'nao_bate', '500.00', {
  portal: null, metas: '450.00', onde: 'metas', falta: '50.00', motivo: 'acumulado_de_dia_anterior',
});
const YOUSE = seg('youse', 'Youse', 'bate', '1500.00', { metas: null, motivo_metas: 'fora_das_metas' });
const MAPFRE = seg('mapfre', 'MAPFRE', 'falta_conferir', '300.00', { motivo: 'sem_conferencia' });
const TOKIO = seg('tokio', 'Tokio', 'fora', '80.00', { motivo: 'mes_incompleto', dados_ate: '2026-11-24' });
const ZURICH = seg('zurich', 'Zurich', 'fora', null, { motivo: 'sem_dado' });

const lista = (seguradoras: Seguradora[], extra: Partial<Conferencia> = {}): Conferencia => ({
  mes: '2026-11-01', percentual: '45.4', conferido_em: '2026-12-01T10:42:00Z', valor_total: '3300.00', valor_batendo: '1500.00',
  seguradoras, ...extra,
});
const detalhe = (s: Seguradora, extra: Partial<DetalheConferencia> = {}): DetalheConferencia => ({
  ...s, diferencas: [], corretoras: null, corretoras_batem: null, motivo_sem_corretoras: 'origem_sem_corretora', ...extra,
});
const json = (corpo: unknown, status = 200) =>
  new Response(JSON.stringify(corpo), { status, headers: { 'Content-Type': 'application/json' } });

type Rota = (url: URL, corpo?: unknown) => Response | Promise<Response>;
function abrir(rotas: Record<string, Rota>) {
  const chamadas: { rota: string; corpo?: unknown }[] = [];
  vi.stubGlobal('fetch', vi.fn(async (entrada: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(entrada));
    if (url.pathname.endsWith('/auth/me')) return json({ id: 'u', nome: 'Pessoa Teste', email: 'p@exemplo.test', papel: 'gestor' });
    const i = url.pathname.indexOf('/producao/conferencia');
    if (i < 0) return json({});
    const rota = `${init?.method ?? 'GET'} ${url.pathname.slice(i + '/producao/conferencia'.length)}`;
    const corpo: unknown = init?.body ? JSON.parse(String(init.body)) : undefined;
    chamadas.push({ rota, corpo });
    const resposta = rotas[rota]?.(url, corpo) ?? json({ detail: `sem rota ${rota}` }, 500);
    // como o fetch de verdade: pedido cancelado rejeita, mesmo que a resposta chegue depois
    return Promise.race([resposta, new Promise<never>((_ok, falhar) => {
      init?.signal?.addEventListener('abort', () => { falhar(new DOMException('cancelado', 'AbortError')); });
    })]);
  }));
  window.history.replaceState(null, '', '/producao/conferencia');
  render(<App />);
  return chamadas;
}
const verOnde = (nome: string) => screen.findByRole('button', { name: `Ver onde em ${nome}` });

describe('Conferência de valores', () => {
  afterEach(() => { vi.unstubAllGlobals(); });

  it('mostra o percentual do servidor, quem não bate e o resto na sanfona', async () => {
    abrir({ 'GET ': () => json(lista([JUSTOS, YOUSE, MAPFRE, TOKIO, ZURICH])) });
    // A primeira montagem carrega a página e o motion: com a suíte em paralelo passa de 6 s.
    expect(await screen.findByText('45,4%', {}, { timeout: 25000 })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: '1 precisa de você' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: /^Justos: faltam R\$\s100,00 nas Metas$/ })).toBeInTheDocument();
    const tabela = screen.getByRole('table', { name: 'Valor por seguradora' });
    expect(within(tabela).queryByText('Tokio')).not.toBeInTheDocument();
    const fora = screen.getByRole('button', { name: '2 fora da conta' });
    expect(fora).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(fora);
    expect(fora).toHaveAttribute('aria-expanded', 'true');
    const painel = screen.getByRole('region', { name: '2 fora da conta' });
    expect(painel).toHaveTextContent('Incompleto, dados até 24/11');
    expect(painel).toHaveTextContent(/ZurichO CRM não tem valor deste mês\.sem dado/);
    expect(painel).not.toHaveTextContent(/R\$\s0,00/);
  });

  it('sem percentual diz o porquê, nunca zero', async () => {
    abrir({ 'GET ': () => json(lista([ZURICH], { percentual: null, valor_total: null, conferido_em: null })) });
    expect(await screen.findByText('Sem percentual')).toBeInTheDocument();
    expect(screen.getByText('Nenhuma seguradora tem valor que entre na conta deste mês.')).toBeInTheDocument();
    expect(screen.getByText(/Sem horário de conferência/)).toBeInTheDocument();
    expect(screen.getByText('Nenhuma diferença encontrada no que já foi conferido.')).toBeInTheDocument();
    expect(document.body).not.toHaveTextContent('0,0%');
  });

  it('lista vazia fala de acesso, não de "tudo certo"', async () => {
    abrir({ 'GET ': () => json(lista([], { percentual: null, valor_total: null, conferido_em: null })) });
    expect(await screen.findByRole('heading', { name: 'Sem acesso aos valores' })).toBeInTheDocument();
    expect(screen.getByText(/não tem acesso às Metas/)).toBeInTheDocument();
    expect(screen.queryByText('Nada esperando você')).not.toBeInTheDocument();
  });

  it('trocar o mês descarta a resposta atrasada do anterior e guarda os centavos', async () => {
    const meses = mesesDaLista();
    let atrasada = (r: Response) => { void r; };
    abrir({ 'GET ': (url) => (url.searchParams.get('mes') === meses[1]
      ? new Promise<Response>((ok) => { atrasada = ok; })
      : json(lista([{ ...JUSTOS, falta: '1234.56' }], { percentual: '12.3' }))) });
    fireEvent.change(await screen.findByLabelText('Mês', {}, { timeout: 25000 }), { target: { value: meses[2] } });
    expect(await screen.findByText('12,3%')).toBeInTheDocument();
    atrasada(json(lista([YOUSE], { percentual: '99.9' })));
    await new Promise((ok) => setTimeout(ok, 50));
    expect(screen.queryByText('99,9%')).not.toBeInTheDocument();
    expect(screen.getByRole('heading', { name: /faltam R\$\s1\.234,56/ })).toBeInTheDocument();
  });

  it('falha mostra o erro e deixa tentar de novo', async () => {
    let vez = 0;
    abrir({ 'GET ': () => (vez++ ? json(lista([YOUSE])) : json({ detail: 'Serviço fora do ar' }, 503)) });
    expect(await screen.findByRole('alert')).toHaveTextContent('Serviço fora do ar');
    fireEvent.click(screen.getByRole('button', { name: 'Tentar novamente' }));
    expect(await screen.findByText('Tudo o que foi lido está batendo.')).toBeInTheDocument();
  });

  it('o detalhe lista as corretoras, explica o valor nulo e devolve o foco', async () => {
    abrir({
      'GET ': () => json(lista([BRADESCO])),
      'GET /bradesco': () => json(detalhe(BRADESCO, {
        corretoras: [{ corretor_id: 'c1', nome: 'Corretora Exemplo Baía', portal: null, crm: '80.00', metas: '20.00', falta: '60.00' },
          { corretor_id: 'c2', nome: 'Corretora Exemplo Cedro', portal: null, crm: '10.00', metas: '20.00', falta: '-10.00' }],
        corretoras_batem: 3, motivo_sem_corretoras: null,
      })),
    });
    const botao = await verOnde('Bradesco');
    botao.focus();
    fireEvent.click(botao);
    const folha = await screen.findByRole('dialog', { name: 'Detalhe da seguradora' });
    expect(await within(folha).findByText('Está em 2 corretoras')).toBeInTheDocument();
    expect(folha).toHaveTextContent('Corretora Exemplo Baía− 60,00');
    expect(folha).toHaveTextContent('Corretora Exemplo Cedro+ 10,00');
    expect(folha).toHaveTextContent('As outras 3 batem.');
    expect(folha).toHaveTextContent('Portal: A leitura guardada não traz um total do portal');
    fireEvent.click(within(folha).getByRole('button', { name: 'Fechar detalhe' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  });

  it('no computador já abre no primeiro problema, e "Ver onde" troca a seguradora', async () => {
    vi.stubGlobal('matchMedia', (q: string) => ({ matches: q.includes('1180px'), addEventListener() {}, removeEventListener() {} }));
    const chamadas = abrir({
      'GET ': () => json(lista([YOUSE, JUSTOS, BRADESCO])),
      'GET /justos': () => json(detalhe(JUSTOS)),
      'GET /bradesco': () => json(detalhe(BRADESCO)),
    });
    const lateral = await screen.findByRole('complementary', { name: 'Detalhe da seguradora' });
    expect(await within(lateral).findByText('A origem dos dados não separa este valor por corretora.')).toBeInTheDocument();
    expect(within(lateral).getByText('Justos')).toBeInTheDocument();
    expect(chamadas.map((c) => c.rota)).not.toContain('GET /bradesco');
    fireEvent.click(await verOnde('Bradesco'));
    expect(await within(lateral).findByText('Bradesco')).toBeInTheDocument();
  });

  it('sem divisão por corretora mostra o motivo, nunca lista vazia', async () => {
    abrir({ 'GET ': () => json(lista([JUSTOS])), 'GET /justos': () => json(detalhe(JUSTOS)) });
    fireEvent.click(await verOnde('Justos'));
    expect(await screen.findByText('A origem dos dados não separa este valor por corretora.')).toBeInTheDocument();
  });

  it('troca de mês pede o mês novo', async () => {
    const vistos: (string | null)[] = [];
    abrir({ 'GET ': (u) => { vistos.push(u.searchParams.get('mes')); return json(lista([YOUSE])); } });
    await screen.findByText('45,4%');
    fireEvent.change(screen.getByRole('combobox', { name: 'Mês' }), { target: { value: mesesDaLista()[3] } });
    await waitFor(() => expect(vistos).toEqual([mesesDaLista()[1], mesesDaLista()[3]]));
  });

  it('o menu marca a Conferência, e não a Produção', async () => {
    abrir({ 'GET ': () => json(lista([YOUSE])) });
    const menu = await screen.findByRole('navigation', { name: 'Seções do sistema' });
    expect(within(menu).getByRole('link', { name: 'Conferência' })).toHaveAttribute('aria-current', 'page');
    expect(within(menu).getByRole('link', { name: 'Produção' })).not.toHaveAttribute('aria-current');
  });

  it('a escolha de produção leva à conferência', async () => {
    abrir({ 'GET ': () => json(lista([YOUSE])) });
    const menu = await screen.findByRole('navigation', { name: 'Seções do sistema' });
    fireEvent.click(within(menu).getByRole('link', { name: 'Produção' }));
    fireEvent.click(await screen.findByRole('link', { name: 'Abrir conferência de valores →' }));
    expect(await screen.findByRole('heading', { name: 'Conferência de valores' })).toBeInTheDocument();
  });

  it('frase não inventa número e diz quando sobra', () => {
    expect(frase({ ...JUSTOS, falta: null, metas: null })).toBe('as Metas estão diferentes do CRM');
    expect(frase({ ...JUSTOS, onde: 'crm', falta: '-10.00' })).toMatch(/^sobram R\$\s10,00 no CRM$/);
  });

  it('as fatias da rosca têm piso visível, mantêm percentual real e tratam vazio', () => {
    for (const v of [[1, 1, 1], [1, 999999, 5], [412860, 238604, 96540, 186420, 92315, 148730]]) {
      const fatias = calcularFatias(v);
      expect(fatias).toHaveLength(v.length);
      for (const f of fatias) {
        expect(f.fim - f.inicio).toBeGreaterThan(0);
      }
      expect(fatias.reduce((a, b) => a + b.pct, 0)).toBeCloseTo(100, 5);
    }
    expect(calcularFatias([500])).toEqual([{ inicio: 0, fim: 360, pct: 100 }]);
    expect(calcularFatias([])).toEqual([]);
    expect(calcularFatias([0, 0])).toEqual([]);
  });

  describe('Atualizar as Metas', () => {
    const COM_ACAO: Seguradora = { ...JUSTOS, acao: 'atualizar_metas' };
    const BATENDO: Seguradora = { ...JUSTOS, estado: 'bate', metas: '1000.00', onde: null, falta: null, motivo: null };
    const previa = (extra: Partial<PreviaMetas> = {}): PreviaMetas => ({
      seguradora: 'justos', mes: '2026-11-01', antes: '900.00', depois: '1000.00',
      meses: [{ mes: '2026-11-01', antes: '900.00', depois: '1000.00', fecha: false }],
      reativa_automatica: false, corretoras: null, motivo_sem_corretoras: 'origem_sem_corretora', versao: 'a'.repeat(64), ...extra,
    });
    const abrirPrevia = async () => {
      fireEvent.click(await screen.findByRole('button', { name: 'Atualizar as Metas com Justos' }));
      return screen.findByRole('dialog', { name: 'Atualizar as Metas: Justos' });
    };
    const envios = (chamadas: { rota: string }[]) => chamadas.filter((c) => c.rota.startsWith('POST'));

    it('sem ação da API não há botão', async () => {
      abrir({ 'GET ': () => json(lista([JUSTOS])) });
      await verOnde('Justos');
      expect(screen.queryByRole('button', { name: /Atualizar as Metas/ })).not.toBeInTheDocument();
    });

    it('mostra todos os meses, avisa o que fecha e só libera depois do aceite; clique duplo envia uma vez', async () => {
      let enviado = false;
      const chamadas = abrir({
        'GET ': () => json(lista([enviado ? BATENDO : COM_ACAO], { percentual: enviado ? '100.0' : '0.0' })),
        'GET /justos/metas': () => json(previa({
          reativa_automatica: true,
          meses: [{ mes: '2026-10-01', antes: '700.00', depois: '700.00', fecha: true }, ...previa().meses,
            { mes: '2026-12-01', antes: null, depois: '50.00', fecha: false }],
        })),
        'POST /justos/metas': () => { enviado = true; return json(BATENDO); },
      });
      const janela = await abrirPrevia();
      const tabela = await within(janela).findByRole('table', { name: 'O envio mexe em 3 meses' });
      expect(within(tabela).getByRole('row', { name: /Outubro.*vai fechar.*700,00.*não muda/ })).toBeInTheDocument();
      expect(within(tabela).getByRole('row', { name: /Dezembro.*não estava.*50,00/ })).toBeInTheDocument();
      expect(janela).toHaveTextContent('Outubro de 2026 vai fechar.');
      expect(janela).toHaveTextContent('Este envio liga a publicação automática');
      expect(janela).toHaveTextContent('A origem dos dados não separa este valor por corretora.');
      const confirmar = within(janela).getByRole('button', { name: 'Confirmar envio' });
      expect(confirmar).toBeDisabled();
      fireEvent.click(within(janela).getByRole('checkbox', { name: 'Entendi que esse mês vai fechar' }));
      confirmar.click();
      confirmar.click();
      expect(await screen.findByText('Metas atualizadas')).toBeInTheDocument();
      expect(await screen.findAllByText('100,0%')).not.toHaveLength(0);
      expect(await screen.findByText('Tudo o que foi lido está batendo.')).toBeInTheDocument();
      expect(envios(chamadas)).toEqual([{ rota: 'POST /justos/metas', corpo: { mes: '2026-11-01', versao: 'a'.repeat(64) } }]);
    });

    it('mostra a divisão por corretora quando ela existe', async () => {
      abrir({
        'GET ': () => json(lista([COM_ACAO])),
        'GET /justos/metas': () => json(previa({
          motivo_sem_corretoras: null,
          corretoras: [{ corretor_id: 'c1', nome: 'Corretora Exemplo Baía', portal: null, crm: '1000.00', metas: '900.00', falta: '100.00' }],
        })),
      });
      const janela = await abrirPrevia();
      await waitFor(() => expect(janela).toHaveTextContent(/Corretora Exemplo BaíaR\$\s900,00 → R\$\s1\.000,00/));
      expect(within(janela).getByRole('button', { name: 'Confirmar envio' })).toBeEnabled();
    });

    it('409 no envio diz que mudou, joga a prévia fora e pede outra', async () => {
      let n = 0;
      const chamadas = abrir({
        'GET ': () => json(lista([COM_ACAO])),
        'GET /justos/metas': () => json(previa({ versao: (n++ ? 'b' : 'a').repeat(64) })),
        'POST /justos/metas': () => json({ detail: 'O valor mudou desde a prévia. Confira de novo' }, 409),
      });
      const janela = await abrirPrevia();
      await within(janela).findByRole('table');
      fireEvent.click(within(janela).getByRole('button', { name: 'Confirmar envio' }));
      expect(await within(janela).findByRole('alert')).toHaveTextContent('O valor mudou desde a prévia. Confira de novo. Nada foi enviado às Metas.');
      expect(within(janela).queryByRole('table')).not.toBeInTheDocument();
      expect(within(janela).queryByRole('button', { name: 'Confirmar envio' })).not.toBeInTheDocument();
      fireEvent.click(within(janela).getByRole('button', { name: 'Ver nova prévia' }));
      await within(janela).findByRole('table');
      fireEvent.click(within(janela).getByRole('button', { name: 'Confirmar envio' }));
      await waitFor(() => expect(envios(chamadas).at(-1)).toMatchObject({ corpo: { versao: 'b'.repeat(64) } }));
    });

    it('queda no meio do envio não afirma que nada foi gravado', async () => {
      abrir({
        'GET ': () => json(lista([COM_ACAO])),
        'GET /justos/metas': () => json(previa()),
        'POST /justos/metas': () => Promise.reject(new TypeError('rede')),
      });
      const janela = await abrirPrevia();
      await within(janela).findByRole('table');
      fireEvent.click(within(janela).getByRole('button', { name: 'Confirmar envio' }));
      expect(await within(janela).findByRole('alert')).toHaveTextContent('Não deu para saber se o envio chegou');
      expect(janela).not.toHaveTextContent('Nada foi enviado');
    });

    it('envio com 503 não afirma nada, e fechar relê a lista', async () => {
      let gravou = false;
      abrir({
        'GET ': () => json(lista([gravou ? BATENDO : COM_ACAO], { percentual: gravou ? '100.0' : '0.0' })),
        'GET /justos/metas': () => json(previa()),
        'POST /justos/metas': () => { gravou = true; return json({ detail: 'Serviço fora do ar' }, 503); },
      });
      const janela = await abrirPrevia();
      await within(janela).findByRole('table');
      fireEvent.click(within(janela).getByRole('button', { name: 'Confirmar envio' }));
      expect(await within(janela).findByRole('alert')).toHaveTextContent('Não deu para saber se o envio chegou');
      expect(janela).not.toHaveTextContent('Nada foi enviado');
      expect(janela.contains(document.activeElement)).toBe(true);
      fireEvent.click(within(janela).getByRole('button', { name: 'Cancelar' }));
      expect(await screen.findAllByText('100,0%')).not.toHaveLength(0);
      await waitFor(() => expect(screen.queryByRole('button', { name: /Atualizar as Metas/ })).not.toBeInTheDocument());
    });

    it('o "Entendi" não vale para a prévia seguinte', async () => {
      abrir({
        'GET ': () => json(lista([COM_ACAO])),
        'GET /justos/metas': () => json(previa({ meses: [{ mes: '2026-11-01', antes: '900.00', depois: '1000.00', fecha: true }] })),
        'POST /justos/metas': () => json({ detail: 'O valor mudou desde a prévia. Confira de novo' }, 409),
      });
      const janela = await abrirPrevia();
      const caixa = { name: 'Entendi que esse mês vai fechar' };
      fireEvent.click(await within(janela).findByRole('checkbox', caixa));
      fireEvent.click(within(janela).getByRole('button', { name: 'Confirmar envio' }));
      fireEvent.click(await within(janela).findByRole('button', { name: 'Ver nova prévia' }));
      expect(await within(janela).findByRole('checkbox', caixa)).not.toBeChecked();
      expect(within(janela).getByRole('button', { name: 'Confirmar envio' })).toBeDisabled();
    });

    it('fechamento forçado pelo navegador durante o envio não esconde a falha', async () => {
      let recusar = (r: Response) => { void r; };
      abrir({
        'GET ': () => json(lista([COM_ACAO])),
        'GET /justos/metas': () => json(previa()),
        'POST /justos/metas': () => new Promise<Response>((ok) => { recusar = ok; }),
      });
      const janela = await abrirPrevia();
      await within(janela).findByRole('table');
      fireEvent.click(within(janela).getByRole('button', { name: 'Confirmar envio' }));
      await within(janela).findByRole('button', { name: 'Enviando às Metas…' });
      janela.removeAttribute('open');
      fireEvent(janela, new Event('close'));
      expect(janela).toHaveAttribute('open');
      recusar(json({ detail: 'Sem permissão' }, 403));
      expect(await within(janela).findByRole('alert')).toHaveTextContent('Sem permissão. Nada foi enviado às Metas.');
    });

    it('prévia recusada mostra o motivo e não oferece envio', async () => {
      abrir({
        'GET ': () => json(lista([COM_ACAO])),
        'GET /justos/metas': () => json({ detail: '10/2026: A leitura não cobre o mês inteiro. Nada foi enviado às Metas' }, 409),
      });
      const janela = await abrirPrevia();
      expect(await within(janela).findByRole('alert')).toHaveTextContent('10/2026: A leitura não cobre o mês inteiro.');
      expect(within(janela).queryByRole('button', { name: 'Confirmar envio' })).not.toBeInTheDocument();
    });

    it('envio certo com releitura falha não diz que falhou', async () => {
      let n = 0;
      abrir({
        'GET ': () => (n++ ? json({ detail: 'Serviço fora do ar' }, 503) : json(lista([COM_ACAO]))),
        'GET /justos/metas': () => json(previa()),
        'POST /justos/metas': () => json(BATENDO),
      });
      const janela = await abrirPrevia();
      await within(janela).findByRole('table');
      fireEvent.click(within(janela).getByRole('button', { name: 'Confirmar envio' }));
      expect(await screen.findByRole('alert')).toHaveTextContent('As Metas foram atualizadas, mas a tela não leu os valores novos. Serviço fora do ar');
      expect(screen.queryByRole('button', { name: /Atualizar as Metas/ })).not.toBeInTheDocument();
    });

    it('Justos que bate e não foi enviada tem o botão na sanfona', async () => {
      abrir({ 'GET ': () => json(lista([{ ...BATENDO, metas: null, nao_enviado_metas: true, acao: 'atualizar_metas' }])) });
      fireEvent.click(await screen.findByRole('button', { name: '1 bate' }));
      const painel = screen.getByRole('region', { name: '1 bate' });
      expect(painel).toHaveTextContent('Não enviado às Metas');
      expect(within(painel).getByRole('button', { name: 'Atualizar as Metas com Justos' })).toBeInTheDocument();
    });
  });

  describe('Ler o portal de novo', () => {
    const BRAD: Seguradora = { ...BRADESCO, acao: 'ler_portal' };
    const NOME = { name: 'Ler o portal de novo com Bradesco' };

    it('clique duplo pede uma vez, e a diferença continua na lista', async () => {
      const chamadas = abrir({ 'GET ': () => json(lista([BRAD])), 'POST /bradesco/leitura': () => json({ id: 'x' }, 201) });
      const botao = await screen.findByRole('button', NOME);
      botao.click();
      botao.click();
      expect(await screen.findByText('Leitura pedida. Confira de novo quando ela terminar.')).toBeInTheDocument();
      expect(chamadas.filter((c) => c.rota.startsWith('POST'))).toHaveLength(1);
      expect(screen.getByRole('heading', { name: '1 precisa de você' })).toBeInTheDocument();
    });

    it('recusa mostra o motivo e deixa tentar de novo', async () => {
      abrir({
        'GET ': () => json(lista([BRAD])),
        'POST /bradesco/leitura': () => json({ detail: 'Já há uma leitura do portal em andamento' }, 409),
      });
      fireEvent.click(await screen.findByRole('button', NOME));
      expect(await screen.findByRole('alert')).toHaveTextContent('A leitura não foi confirmada. Já há uma leitura do portal em andamento.');
      expect(screen.getByRole('button', NOME)).toBeEnabled();
    });

    it('sem dado no mês corrente, o botão fica na linha da sanfona; sem ação, não existe', async () => {
      abrir({ 'GET ': () => json(lista([{ ...ZURICH }, { ...BRAD, estado: 'fora', valor: null, motivo: 'sem_dado' }])) });
      fireEvent.click(await screen.findByRole('button', { name: '2 fora da conta' }));
      expect(screen.getAllByRole('button', { name: /Ler o portal de novo/ })).toHaveLength(1);
    });
  });
});

it('avisa na rosca quando a seguradora não tem data dos dados', () => {
  render(<BarraValor seguradoras={[seg('youse', 'Youse', 'bate', '10.00')]} />);
  expect(screen.getAllByText(/sem data/i).length).toBeGreaterThan(0);
});
