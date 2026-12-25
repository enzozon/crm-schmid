import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from '../../App';

// Só dados fictícios.
const PEDIDO = 'aaaaaaaa-0000-4000-8000-000000000450';
const PAR = 'bbbbbbbb-0000-4000-8000-000000000450';

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });

const falta = (onde: string, rotulo: string, codigo = 'campo_ausente') => ({ codigo, rotulo, onde });

function abrir({
  conferencias,
  papel = 'gestor',
  seguradora = 'excelsior',
  envio = null,
  documentos = [],
  socios = [],
  resumos = [],
}: {
  /** Uma resposta por chamada; a última se repete. */
  conferencias: (() => Response)[];
  papel?: string;
  seguradora?: string;
  envio?: unknown;
  documentos?: unknown[];
  socios?: unknown[];
  /** Respostas do resumo dos robôs que vêm antes da normal. */
  resumos?: (() => Response)[];
}) {
  const pedido = {
    id: PEDIDO,
    protocolo: 'EQP-450',
    cnpj: '11444777000161',
    razao_social: 'CORRETORA FICTÍCIA FALTAS LTDA',
    cep: '29000000',
    multicalculo: [],
    foco: [],
    simples: null,
    origem: 'portal',
    pares: [{ id: PAR, pedido_id: PEDIDO, seguradora, status: 'pronto_para_envio', historico: [] }],
    aceite: null,
    documentos,
    socios,
    outras_corretoras_cnpj: [],
    criado_em: '2026-12-20T12:00:00Z',
  };
  let chamadas = 0;
  let lidas = 0;
  window.history.replaceState(null, '', `/cadastros/pedidos/${PEDIDO}`);
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const url = String(input);
    const method = init?.method ?? 'GET';
    if (url.endsWith('/auth/me')) {
      return json({ id: 'u-1', nome: 'Teste', email: 't@exemplo.test', papel });
    }
    if (url.endsWith(`/cadastros/pedidos/${PEDIDO}`)) {
      return method === 'PATCH' ? json({ campos_alterados: ['cep'] }) : json(pedido);
    }
    if (url.endsWith(`/cadastros/pedidos/${PEDIDO}/robos`)) {
      const antes = resumos[lidas++];
      if (antes) return antes();
      return json({ pares: [{ par_id: PAR, seguradora, previa: null, finalizacao: envio }], canarios: {} });
    }
    if (url.endsWith('/robo/conferencia')) {
      return conferencias[Math.min(chamadas++, conferencias.length - 1)]!();
    }
    if (url.includes('/documentos/tipos')) {
      return json(['socio_rg', 'socio_cpf', 'contrato_social'].map((tipo) => ({ tipo, max: 5, usados: 0 })));
    }
    if (url.endsWith(`/cadastros/pares/${PAR}/robo`) && method === 'POST') {
      return json({ detail: 'falta_dado', faltas: [{ rotulo: 'CEP' }] }, 409);
    }
    return new Response(null, { status: 404 });
  });
  render(<App />);
  return () => chamadas;
}

/** Espera as requisições pararem de chegar. */
async function estavel() {
  const fetch = vi.mocked(globalThis.fetch);
  let antes: number;
  do {
    antes = fetch.mock.calls.length;
    await act(() => new Promise((r) => setTimeout(r, 50)));
  } while (fetch.mock.calls.length !== antes);
}

const pronto = () => json({ pronto: true, faltas: [] });
const com = (...faltas: unknown[]) => () => json({ pronto: false, faltas });
const robo = (nome = 'Excelsior') => screen.findByLabelText(`Robô ${nome}`);
const botao = () => screen.getByRole('button', { name: 'Disparar (preparar)' });

describe('Falta para a seguradora (spec 047)', () => {
  afterEach(() => vi.restoreAllMocks());

  it('lista as faltas com o caminho da correção e desativa o preparo com o motivo ligado', async () => {
    abrir({
      conferencias: [
        com(
          falta('pedido.cep', 'CEP'),
          falta('pedido.patrimonio_liquido', 'Patrimônio líquido'),
          falta('documentos.contrato_social', 'Contrato social', 'documento_ausente'),
          falta('configuracao.assessoria_nome', 'Nome da assessoria', 'config_incompleta'),
          falta('pedido', 'Cadastro duplicado', 'duplicado'),
        ),
      ],
    });
    const bloco = await screen.findByRole('region', { name: 'Falta para a Excelsior' });
    expect(botao()).toBeDisabled();
    expect(botao()).toHaveAttribute('aria-describedby', bloco.id);

    const item = (texto: string) => within(within(bloco).getByText(texto).closest('li')!);
    expect(item('Cadastro duplicado').queryByRole('button')).toBeNull();
    expect(item('Nome da assessoria').getByRole('link')).toHaveAttribute('href', '/cadastros/configuracao');

    fireEvent.click(item('Patrimônio líquido').getByRole('button'));
    expect(await screen.findByLabelText('Patrimônio líquido (R$)')).toHaveFocus();
  });

  it('pronto: sem bloco, com o preparo liberado', async () => {
    const chamadas = abrir({ conferencias: [pronto] });
    expect(await screen.findByText('Nada falta para a Excelsior.')).toBeInTheDocument();
    await estavel();
    expect(chamadas()).toBe(1);
    expect(screen.queryByText(/Falta para a/)).toBeNull();
    expect(botao()).toBeEnabled();
  });

  it('503: avisa, deixa tentar de novo e não trava o preparo', async () => {
    abrir({
      conferencias: [() => json({ detail: 'conferencia_indisponivel' }, 503), com(falta('pedido.cep', 'CEP'))],
    });
    expect(await screen.findByText('Não consegui conferir')).toBeInTheDocument();
    expect(botao()).toBeEnabled();
    fireEvent.click(screen.getByRole('button', { name: 'Tentar de novo' }));
    expect(await screen.findByRole('region', { name: 'Falta para a Excelsior' })).toBeInTheDocument();
  });

  it('confere de novo depois de editar o campo apontado', async () => {
    const chamadas = abrir({ conferencias: [com(falta('pedido.cep', 'CEP')), pronto] });
    fireEvent.click(await screen.findByRole('button', { name: 'Corrigir: CEP' }));
    const dialogo = await screen.findByRole('dialog', { name: 'Editar dados do pedido' });
    const cep = within(dialogo).getByLabelText('CEP');
    expect(cep).toHaveFocus();
    fireEvent.change(cep, { target: { value: '2900000' } });
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Salvar' }));
    await waitFor(() => expect(screen.queryByText(/Falta para a/)).toBeNull());
    expect(chamadas()).toBe(2);
    expect(botao()).toBeEnabled();
  });

  it('cadastro que o CRM já conhece leva ao Acompanhamento', async () => {
    abrir({ conferencias: [com(falta('pedido', 'Já cadastrado na seguradora', 'ja_cadastrado'))] });
    expect(await screen.findByRole('link', { name: 'Rever no Acompanhamento' })).toHaveAttribute(
      'href',
      '/cadastros/acompanhamento',
    );
  });

  it('quem não pode disparar não chama a conferência', async () => {
    const chamadas = abrir({ conferencias: [pronto], papel: 'comercial' });
    await screen.findByText('CORRETORA FICTÍCIA FALTAS LTDA');
    await estavel();
    expect(chamadas()).toBe(0);
  });

  it('Youse em retomada de anexos não é conferida nem travada', async () => {
    const chamadas = abrir({
      conferencias: [com(falta('pedido.cep', 'CEP'))],
      seguradora: 'youse',
      envio: { situacao: 'faltam_documentos', motivo: null, reconciliada_em: null },
    });
    expect(await screen.findByRole('button', { name: 'Reenviar anexos que faltam' })).toBeEnabled();
    expect(chamadas()).toBe(0);
  });

  const SOCIOS = [
    { id: 's-1', nome: 'SÓCIA FICTÍCIA UM', tipo: 'com_susep', responsavel: false },
    { id: 's-2', nome: 'SÓCIO FICTÍCIO DOIS', tipo: 'com_susep', responsavel: true },
  ];
  const doc = (id: string, tipo: string, socio_id: string | null) => ({
    id,
    tipo,
    socio_id,
    situacao: 'ok',
    mime: 'application/pdf',
    tamanho: 300,
    criado_em: '2026-12-20T12:00:00Z',
  });
  const item = async (rotulo: string) => {
    const bloco = await screen.findByRole('region', { name: /^Falta para a/ });
    return within(within(bloco).getByText(rotulo).closest('li')!);
  };

  it.each([
    ['documentos.socio_2.rg', 'socio_rg', 's-2'],
    ['documentos.cpf_socio', 'socio_cpf', 's-2'],
    ['documentos.contrato_social', 'contrato_social', null],
  ])('documento ausente (%s) abre o Anexar já preenchido', async (onde, tipo, socio) => {
    abrir({ conferencias: [com(falta(onde, 'Anexo', 'documento_ausente'))], socios: SOCIOS });
    fireEvent.click((await item('Anexo')).getByRole('button'));
    const dialogo = await screen.findByRole('dialog', { name: 'Anexar documento' });
    expect(await within(dialogo).findByLabelText('Tipo de documento')).toHaveValue(tipo);
    if (socio) expect(within(dialogo).getByLabelText('Sócio')).toHaveValue(socio);
  });

  it.each([
    ['documentos.socio_2.rg', 'd2'],
    ['documentos.socio_2.cpf', 'd2'],
    ['documentos.rg_socio', 'd2'],
  ])('documento com problema (%s) foca o anexo do sócio certo', async (onde, id) => {
    abrir({
      conferencias: [com(falta(onde, 'Anexo', 'anexo_grande'))],
      socios: SOCIOS,
      documentos: [doc('d1', 'socio_rg', 's-1'), doc('d2', 'socio_rg', 's-2')],
    });
    fireEvent.click((await item('Anexo')).getByRole('button'));
    const linhas = within(screen.getByRole('list', { name: 'Documentos enviados' })).getAllByRole('listitem');
    expect(linhas[id === 'd1' ? 0 : 1]).toHaveFocus();
  });

  it.each(['pedido.tipo', 'pedido.quota'])('%s leva ao diálogo Sócios', async (onde) => {
    abrir({ conferencias: [com(falta(onde, 'Composição'))] });
    fireEvent.click((await item('Composição')).getByRole('button', { name: 'Abrir sócios: Composição' }));
    expect(await screen.findByRole('dialog', { name: 'Sócios e dados do cadastro' })).toBeInTheDocument();
  });

  it('configuração para quem não é gestor diz quem corrige, sem link', async () => {
    abrir({
      conferencias: [com(falta('configuracao.assessoria_nome', 'Nome da assessoria', 'config_incompleta'))],
      papel: 'administrativo',
    });
    const linha = await item('Nome da assessoria');
    expect(linha.getByText(/o gestor corrige/)).toBeInTheDocument();
    expect(linha.queryByRole('link')).toBeNull();
  });

  it('detalhe da Youse que não está na tela foca a pergunta principal', async () => {
    abrir({ conferencias: [com(falta('pedido.relacao_youse_nome', 'Nome do funcionário'))], seguradora: 'youse' });
    fireEvent.click((await item('Nome do funcionário')).getByRole('button'));
    expect(await screen.findByLabelText('Relacionamento com funcionário da Youse ou da CNP?')).toHaveFocus();
  });

  it('falta da revisão anterior não bloqueia enquanto confere de novo', async () => {
    abrir({ conferencias: [com(falta('pedido.cep', 'CEP')), () => new Promise<Response>(() => {}) as never] });
    fireEvent.click(await screen.findByRole('button', { name: 'Corrigir: CEP' }));
    const dialogo = await screen.findByRole('dialog', { name: 'Editar dados do pedido' });
    fireEvent.change(within(dialogo).getByLabelText('CEP'), { target: { value: '2900000' } });
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Salvar' }));
    expect(await screen.findByText('Conferindo o que falta…')).toBeInTheDocument();
    expect(screen.queryByRole('region', { name: 'Falta para a Excelsior' })).toBeNull();
    expect(botao()).toBeEnabled();
  });

  it.each([
    ['pronto', pronto],
    ['503', () => json({ detail: 'conferencia_indisponivel' }, 503)],
  ])('a mensagem do 409 some quando a nova consulta termina (%s)', async (_, depois) => {
    let soltar!: () => void;
    const espera = new Promise<void>((r) => (soltar = r));
    abrir({ conferencias: [pronto, () => espera.then(depois) as never] });
    await screen.findByText('Nada falta para a Excelsior.');
    fireEvent.click(botao());
    expect(await screen.findByText(/Falta completar ou conferir/)).toBeInTheDocument();
    await act(async () => soltar());
    await waitFor(() => expect(screen.queryByText(/Falta completar ou conferir/)).toBeNull());
  });

  it('resumo do robô com falha: não confere e deixa ler o resumo de novo', async () => {
    const chamadas = abrir({ conferencias: [pronto], resumos: [() => json({}, 500)] });
    const tentar = await screen.findByRole('button', { name: 'Ler o resumo do robô de novo' });
    await estavel();
    expect(chamadas()).toBe(0);
    fireEvent.click(tentar);
    expect(await screen.findByText('Nada falta para a Excelsior.')).toBeInTheDocument();
    expect(chamadas()).toBe(1);
  });

  it('a região viva existe antes do resultado e anuncia faltas e erro', async () => {
    let soltar!: () => void;
    const espera = new Promise<void>((r) => (soltar = r));
    abrir({ conferencias: [() => espera.then(com(falta('pedido.cep', 'CEP'))) as never] });
    await robo();
    const viva = screen.getByTestId('faltas-anuncio');
    expect(viva).toHaveAttribute('role', 'status');
    expect(viva).toBeEmptyDOMElement();
    await act(async () => soltar());
    await waitFor(() => expect(viva).toHaveTextContent('Falta para a Excelsior: CEP.'));
    expect(screen.getByTestId('faltas-anuncio')).toBe(viva);
  });

  it('o erro da conferência é anunciado na mesma região', async () => {
    abrir({ conferencias: [() => json({ detail: 'conferencia_indisponivel' }, 503)] });
    await screen.findByText('Não consegui conferir');
    expect(screen.getByTestId('faltas-anuncio')).toHaveTextContent(
      'Não consegui conferir o que falta para a Excelsior.',
    );
  });
});
