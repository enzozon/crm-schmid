import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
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
}: {
  /** Uma resposta por chamada; a última se repete. */
  conferencias: (() => Response)[];
  papel?: string;
  seguradora?: string;
  envio?: unknown;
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
    documentos: [],
    socios: [],
    outras_corretoras_cnpj: [],
    criado_em: '2026-12-20T12:00:00Z',
  };
  let chamadas = 0;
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
      return json({ pares: [{ par_id: PAR, seguradora, previa: null, finalizacao: envio }], canarios: {} });
    }
    if (url.endsWith('/robo/conferencia')) {
      return conferencias[Math.min(chamadas++, conferencias.length - 1)]!();
    }
    return new Response(null, { status: 404 });
  });
  render(<App />);
  return () => chamadas;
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

    fireEvent.click(item('Contrato social').getByRole('button'));
    expect(screen.getByRole('heading', { name: 'Documentos' })).toHaveFocus();

    fireEvent.click(item('Patrimônio líquido').getByRole('button'));
    expect(await screen.findByLabelText('Patrimônio líquido (R$)')).toHaveFocus();
  });

  it('pronto: sem bloco, com o preparo liberado', async () => {
    const chamadas = abrir({ conferencias: [pronto] });
    await robo();
    await waitFor(() => expect(chamadas()).toBe(1));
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
});
