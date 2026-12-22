import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { Pedido } from '../../pages/cadastros/api';
import { PerguntasDialog } from './PerguntasDialog';

// Só dados fictícios; o diálogo usa apenas o id e as respostas do pedido.
const PEDIDO = { id: 'aaaaaaaa-0000-4000-8000-000000000001' } as Pedido;

function mockApi(resposta = new Response(JSON.stringify({ campos_alterados: [] }), { status: 200 })) {
  const corpos: unknown[] = [];
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (_url, init) => {
    corpos.push(JSON.parse(String(init?.body)));
    return resposta;
  });
  return corpos;
}

function abrir(pedido: Pedido = PEDIDO) {
  const onClose = vi.fn();
  render(<PerguntasDialog pedido={pedido} onClose={onClose} onRecarregar={vi.fn()} onUnauthorized={vi.fn()} />);
  return onClose;
}

const digitar = (rotulo: string, value: string) =>
  fireEvent.change(screen.getByLabelText(rotulo), { target: { value } });
const salvar = () => fireEvent.click(screen.getByRole('button', { name: 'Salvar respostas' }));

afterEach(() => {
  vi.restoreAllMocks();
});

describe('PerguntasDialog (spec 039)', () => {
  it('envia só o que foi respondido', async () => {
    const corpos = mockApi();
    const onClose = abrir();
    salvar();
    expect(await screen.findByRole('alert')).toHaveTextContent('Responda pelo menos uma pergunta');
    expect(corpos).toHaveLength(0);

    digitar('Produção anual na Zurich (R$)', '0');
    digitar('Tem ranking de seguradoras?', 'nao');
    salvar();
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(corpos).toEqual([{ producao_zurich: 0, ranking_seguradoras: [] }]);
  });

  it('envia a principal linha de negócio na Zurich', async () => {
    const corpos = mockApi();
    const onClose = abrir();
    digitar('Principal linha de negócio na Zurich', 'Transporte (Marine)');
    salvar();
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(corpos).toEqual([{ linha_negocio_zurich: 'Transporte (Marine)' }]);
  });

  it('envia a resposta de PEP', async () => {
    const corpos = mockApi();
    const onClose = abrir();
    digitar('Você ou algum sócio se enquadra como PEP (pessoa politicamente exposta)?', 'nao');
    salvar();
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(corpos).toEqual([{ pep: false }]);
  });

  it('envia o regime tributário', async () => {
    const corpos = mockApi();
    const onClose = abrir();
    digitar('Regime tributário', 'Lucro Presumido');
    salvar();
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(corpos).toEqual([{ regime_tributario: 'Lucro Presumido' }]);
  });

  it('detalha o relacionamento e o ranking, com vírgula no percentual', async () => {
    const corpos = mockApi();
    const onClose = abrir();
    digitar('Relacionamento com funcionário da Youse ou da CNP?', 'sim');
    digitar('Tem ranking de seguradoras?', 'sim');
    digitar('Patrimônio líquido (R$)', '-5');
    salvar();
    for (const rotulo of ['Tipo de relacionamento', 'Nome do funcionário', 'Seguradora 1', 'Percentual 1 (%)', 'Patrimônio líquido (R$)']) {
      expect(screen.getByLabelText(rotulo)).toHaveAttribute('aria-invalid', 'true');
    }
    expect(corpos).toHaveLength(0);

    digitar('Tipo de relacionamento', 'Parentesco fictício');
    digitar('Nome do funcionário', 'Pessoa Fictícia');
    digitar('Área do funcionário', 'Área Fictícia');
    digitar('Patrimônio líquido (R$)', '1.234,56');
    digitar('Seguradora 1', 'Seguradora A');
    digitar('Percentual 1 (%)', '66,67');
    fireEvent.click(screen.getByRole('button', { name: 'Adicionar seguradora' }));
    digitar('Seguradora 2', 'Seguradora B');
    digitar('Percentual 2 (%)', '33,33');
    salvar();
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(corpos).toEqual([
      {
        relacao_youse: true,
        relacao_youse_tipo: 'Parentesco fictício',
        relacao_youse_nome: 'Pessoa Fictícia',
        relacao_youse_area: 'Área Fictícia',
        patrimonio_liquido: 1234.56,
        ranking_seguradoras: [
          { seguradora: 'Seguradora A', percentual: 66.67 },
          { seguradora: 'Seguradora B', percentual: 33.33 },
        ],
      },
    ]);
  });

  it('a recusa do servidor aparece no campo do ranking e foca depois de reabilitar', async () => {
    let resolver!: (res: Response) => void;
    vi.spyOn(globalThis, 'fetch').mockImplementationOnce(
      () => new Promise((resolve) => { resolver = resolve; }),
    );
    abrir({ ...PEDIDO, ranking_seguradoras: [{ seguradora: 'Seguradora A', percentual: 60 }] });
    const campo = screen.getByLabelText('Tem ranking de seguradoras?');
    expect(screen.getByLabelText('Percentual 1 (%)')).toHaveValue('60');
    salvar();
    await waitFor(() => expect(campo).toBeDisabled());

    resolver(new Response(JSON.stringify({ detail: { campo: 'ranking_seguradoras' } }), { status: 422 }));
    await waitFor(() => expect(campo).toBeEnabled());
    expect(campo).toHaveAttribute('aria-invalid', 'true');
    expect(campo).toHaveAccessibleDescription(/exatamente 100%/);
    await waitFor(() => expect(campo).toHaveFocus());
  });

  it('omite "Não respondida" nas perguntas que já têm resposta gravada', () => {
    abrir({
      ...PEDIDO,
      relacao_youse: false,
      ranking_seguradoras: null,
    });

    const relacao = screen.getByLabelText('Relacionamento com funcionário da Youse ou da CNP?');
    const ranking = screen.getByLabelText('Tem ranking de seguradoras?');

    expect(within(relacao).queryByRole('option', { name: 'Não respondida' })).not.toBeInTheDocument();
    expect(within(relacao).getAllByRole('option').map((o) => (o as HTMLOptionElement).value)).toEqual(['sim', 'nao']);

    expect(within(ranking).getByRole('option', { name: 'Não respondida' })).toBeInTheDocument();
  });
});
