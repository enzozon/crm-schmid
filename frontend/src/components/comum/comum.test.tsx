import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { BarraValor, calcularFatias } from './BarraValor';
import { Decisoes } from './Decisoes';

describe('peças comuns com dados que não são de seguradora', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });
  it('a rosca conta na tabela só o que tem valor positivo, na ordem dos estados', () => {
    const { container } = render(
      <BarraValor
        titulo="Horas por projeto"
        coluna="Projeto"
        estados={[{ id: 'ok', rotulo: 'Entregue' }, { id: 'espera', rotulo: 'Em aberto' }]}
        itens={[
          { id: 'b', nome: 'Projeto Beta', estado: 'espera', valor: 1, texto: '1 h' },
          { id: 'a', nome: 'Projeto Alfa', estado: 'ok', valor: 3, texto: '3 h' },
          { id: 'c', nome: 'Projeto Gama', estado: 'ok', valor: 0, texto: '0 h' },
          { id: 'd', nome: 'Projeto Delta', estado: 'ok', valor: -2, texto: '-2 h' },
        ]}
      />,
    );
    const linhas = within(screen.getByRole('table', { name: 'Horas por projeto' })).getAllByRole('row');
    expect(linhas.map((l) => l.textContent)).toEqual([
      'ProjetoSituaçãoValorParticipação',
      'Projeto AlfaEntregue3 h75,0%',
      'Projeto BetaEm aberto1 h25,0%',
    ]);
    expect(container.querySelectorAll('.peca-rosca-caixa svg path')).toHaveLength(2);
    expect(screen.getAllByText('75,0%')).toHaveLength(2);
    expect(screen.getAllByText('25,0%')).toHaveLength(2);
  });

  it('fatia menor que 1% recebe piso visível na rosca e mantém percentual real escrito', () => {
    const { container } = render(
      <BarraValor
        titulo="Projetos"
        coluna="Projeto"
        estados={[{ id: 'ok', rotulo: 'Em dia' }, { id: 'ruim', rotulo: 'Atenção' }]}
        itens={[
          { id: 'a', nome: 'Principal', estado: 'ok', valor: 995, texto: '995' },
          { id: 'b', nome: 'Pequeno', estado: 'ruim', valor: 5, texto: '5' },
        ]}
      />,
    );
    const fatias = calcularFatias([995, 5]);
    expect(fatias[1]!.fim - fatias[1]!.inicio).toBeGreaterThanOrEqual(8);
    expect(container.querySelectorAll('.peca-rosca-caixa svg path')).toHaveLength(2);
    expect(screen.getAllByText('0,5%')).toHaveLength(2);
    expect(screen.getAllByText('99,5%')).toHaveLength(2);
  });

  it('soma zero e itens negativos não quebram a rosca', () => {
    const { container } = render(
      <BarraValor
        titulo="Sem positivos"
        coluna="Item"
        estados={[{ id: 'ok', rotulo: 'Ok' }, { id: 'ruim', rotulo: 'Negativo' }]}
        itens={[
          { id: 'a', nome: 'Zero', estado: 'ok', valor: 0, texto: '0' },
          { id: 'b', nome: 'Negativo', estado: 'ruim', valor: -100, texto: '-100' },
        ]}
      />,
    );
    expect(container.querySelectorAll('.peca-rosca-caixa svg circle')).toHaveLength(1);
    expect(container.querySelectorAll('.peca-rosca-caixa svg path')).toHaveLength(0);
    expect(screen.getByText('Sem valor')).toBeInTheDocument();
    expect(screen.queryByRole('table', { name: 'Sem positivos' })).not.toBeInTheDocument();
  });

  it('item único fecha 360 graus sem recorte e exibe 100,0%', () => {
    const { container } = render(
      <BarraValor
        titulo="Único"
        coluna="Item"
        estados={[{ id: 'ok', rotulo: 'Ativo' }]}
        itens={[{ id: 'a', nome: 'Só um', estado: 'ok', valor: 420, texto: '420' }]}
      />,
    );
    expect(container.querySelectorAll('.peca-rosca-caixa svg circle')).toHaveLength(1);
    expect(container.querySelectorAll('.peca-rosca-caixa svg path')).toHaveLength(0);
    expect(screen.getAllByText('100,0%')).toHaveLength(2);
  });

  it('cinco ou mais itens mantêm todas as fatias positivas e somando 100%', () => {
    const valores = [5000, 3000, 1000, 500, 20, 10];
    const fatias = calcularFatias(valores);
    expect(fatias).toHaveLength(6);
    for (const f of fatias) {
      expect(f.fim - f.inicio).toBeGreaterThan(0);
    }
    expect(fatias.reduce((acc, f) => acc + f.pct, 0)).toBeCloseTo(100, 5);

    const { container } = render(
      <BarraValor
        titulo="Muitos"
        coluna="Item"
        estados={[{ id: 'ok', rotulo: 'Ok' }, { id: 'espera', rotulo: 'Aguardando' }]}
        itens={valores.map((v, i) => ({
          id: `i-${i}`,
          nome: `Item ${i + 1}`,
          estado: i < 4 ? 'ok' : 'espera',
          valor: v,
          texto: String(v),
        }))}
      />,
    );
    expect(container.querySelectorAll('.peca-rosca-caixa svg path')).toHaveLength(6);
    expect(container.querySelector('.peca-barra-caixa')).toHaveAttribute('data-muitos', 'true');
  });

  it('com fatias da mesma situação, a ordem da rosca é a da lista e há folga entre elas', () => {
    const valores = [500, 40, 300, 5, 200, 100];
    const { container } = render(
      <BarraValor titulo="Iguais" coluna="Item" estados={[{ id: 'ok', rotulo: 'Bate' }]}
        itens={valores.map((v, i) => ({ id: `s${i}`, nome: `S${i}`, estado: 'ok', valor: v, texto: String(v) }))} />,
    );
    const fatias = calcularFatias(valores);
    fatias.slice(1).forEach((f, i) => expect(f.inicio - fatias[i]!.fim).toBeCloseTo(3.2));
    expect(fatias.at(-1)!.fim + 3.2).toBeCloseTo(360);
    // Passar o ponteiro na terceira fatia deixa acesa só a terceira linha.
    fireEvent.pointerEnter(container.querySelectorAll('.peca-rosca-caixa svg path')[2]!);
    const acesas = [...container.querySelectorAll('.peca-rosca-item')].map((li) => !li.hasAttribute('data-apagada'));
    expect(acesas).toEqual([false, false, true, false, false, false]);
  });

  it('focar linha pelo teclado destaca a fatia, troca o centro e volta ao total ao sair', () => {
    const { container } = render(
      <BarraValor
        titulo="Carteira"
        coluna="Status"
        estados={[
          { id: 'ok', rotulo: 'Em dia' },
          { id: 'ruim', rotulo: 'Alerta' },
        ]}
        itens={[
          { id: 'ok', nome: 'Em dia', estado: 'ok', valor: 750, texto: 'R$ 750 mil' },
          { id: 'ruim', nome: 'Com queda', estado: 'ruim', valor: 250, texto: 'R$ 250 mil' },
        ]}
        centro={{ valor: 'R$ 1,00 mi', rotulo: 'no total' }}
      />,
    );

    const centro = container.querySelector('.peca-rosca-centro')!;
    const botoes = screen.getAllByRole('button');
    expect(botoes).toHaveLength(2);
    expect(botoes[0]!.closest('ul')).not.toHaveAttribute('aria-hidden', 'true');

    fireEvent.focus(botoes[1]!);
    expect(centro).toHaveAttribute('data-destaque', 'true');
    expect(within(centro as HTMLElement).getByText('Com queda')).toBeInTheDocument();
    expect(within(centro as HTMLElement).getByText('R$ 250 mil')).toBeInTheDocument();
    expect(within(centro as HTMLElement).getByText('25,0%')).toBeInTheDocument();

    const paths = container.querySelectorAll('.peca-rosca-caixa svg path[data-estado]');
    expect(paths[0]).toHaveAttribute('data-apagada', 'true');
    expect(paths[1]).toHaveAttribute('data-ativa', 'true');

    fireEvent.blur(botoes[1]!);
    expect(centro).not.toHaveAttribute('data-destaque');
    expect(within(centro as HTMLElement).getByText('no total')).toBeInTheDocument();
  });

  it('tocar na fatia ou linha fixa o destaque no centro e tocar de novo volta ao total', () => {
    const { container } = render(
      <BarraValor
        titulo="Produção"
        coluna="Seguradora"
        estados={[
          { id: 'ok', rotulo: 'Bate' },
          { id: 'espera', rotulo: 'Pendente' },
        ]}
        itens={[
          { id: 'a', nome: 'Bradesco', estado: 'ok', valor: 800, texto: 'R$ 800 mil' },
          { id: 'b', nome: 'Youse', estado: 'espera', valor: 200, texto: 'R$ 200 mil' },
        ]}
        centro={{ valor: 'R$ 1,00 mi', rotulo: 'total lido' }}
      />,
    );

    const centro = container.querySelector('.peca-rosca-centro')!;
    const paths = container.querySelectorAll('.peca-rosca-caixa svg path[data-estado]');
    const botoes = screen.getAllByRole('button');

    // Simula toque na segunda fatia
    fireEvent.pointerEnter(paths[1]!, { pointerType: 'touch' });
    fireEvent.click(paths[1]!);
    expect(centro).toHaveAttribute('data-destaque', 'true');
    expect(within(centro as HTMLElement).getByText('Youse')).toBeInTheDocument();
    expect(within(centro as HTMLElement).getByText('R$ 200 mil')).toBeInTheDocument();
    expect(within(centro as HTMLElement).getByText('20,0%')).toBeInTheDocument();
    expect(botoes[1]).toHaveAttribute('aria-pressed', 'true');

    // Tocar de novo na mesma fatia volta ao total
    fireEvent.click(paths[1]!);
    expect(centro).not.toHaveAttribute('data-destaque');
    expect(within(centro as HTMLElement).getByText('total lido')).toBeInTheDocument();
    expect(botoes[1]).toHaveAttribute('aria-pressed', 'false');

    // Tocar na primeira linha e depois apertar Escape também volta ao total
    fireEvent.pointerDown(botoes[0]!, { pointerType: 'touch' });
    fireEvent.focus(botoes[0]!);
    fireEvent.click(botoes[0]!);
    expect(within(centro as HTMLElement).getByText('Bradesco')).toBeInTheDocument();
    fireEvent.keyDown(container.querySelector('.peca-barra-caixa')!, { key: 'Escape' });
    expect(centro).not.toHaveAttribute('data-destaque');
  });

  it('prefers-reduced-motion mostra rosca e centro prontos sem animação e mantém tabela acessível', () => {
    vi.stubGlobal(
      'matchMedia',
      vi.fn().mockImplementation((query: string) => ({
        matches: query === '(prefers-reduced-motion: reduce)',
        media: query,
        onchange: null,
        addListener: vi.fn(),
        removeListener: vi.fn(),
        addEventListener: vi.fn(),
        removeEventListener: vi.fn(),
        dispatchEvent: vi.fn(),
      })),
    );

    const { container, rerender } = render(
      <BarraValor
        titulo="Uso do CRM"
        coluna="Situação"
        estados={[
          { id: 'ok', rotulo: 'Ativo' },
          { id: 'espera', rotulo: 'Inativo' },
        ]}
        itens={[
          { id: 'ok', nome: 'Entraram', estado: 'ok', valor: 7, texto: '7 pessoas' },
          { id: 'espera', nome: 'Sem acesso', estado: 'espera', valor: 2, texto: '2 pessoas' },
        ]}
        centro={{ valor: '9 pessoas', rotulo: 'cadastradas' }}
      />,
    );

    const centro = container.querySelector('.peca-rosca-centro')!;
    expect(within(centro as HTMLElement).getByText('9 pessoas')).toBeInTheDocument();
    const paths = container.querySelectorAll('.peca-rosca-caixa svg path[data-estado]');
    expect(paths).toHaveLength(2);
    expect(paths[0]!.getAttribute('d')).toBeTruthy();
    expect(paths[1]!.getAttribute('d')).toBeTruthy();
    expect(screen.getByRole('table', { name: 'Uso do CRM' })).toBeInTheDocument();

    // Mudança de filtro atualiza valor imediatamente sem animação
    rerender(
      <BarraValor
        titulo="Uso do CRM"
        coluna="Situação"
        estados={[
          { id: 'ok', rotulo: 'Ativo' },
          { id: 'espera', rotulo: 'Inativo' },
        ]}
        itens={[
          { id: 'ok', nome: 'Entraram', estado: 'ok', valor: 5, texto: '5 pessoas' },
          { id: 'espera', nome: 'Sem acesso', estado: 'espera', valor: 4, texto: '4 pessoas' },
        ]}
        centro={{ valor: '9 pessoas', rotulo: 'no filtro' }}
      />,
    );
    expect(within(centro as HTMLElement).getByText('no filtro')).toBeInTheDocument();
    expect(paths[0]!.getAttribute('d')).toBeTruthy();
  });

  it('mudança de filtro mantém a rosca montada, atualiza valores e limpa seleção de item que saiu', () => {
    const { container, rerender } = render(
      <BarraValor
        titulo="Produção"
        coluna="Produto"
        estados={[
          { id: 'ok', rotulo: 'Ativo' },
          { id: 'ruim', rotulo: 'Queda' },
        ]}
        itens={[
          { id: 'auto', nome: 'Auto', estado: 'ok', valor: 700, texto: 'R$ 700 mil' },
          { id: 'res', nome: 'Residencial', estado: 'ruim', valor: 300, texto: 'R$ 300 mil' },
        ]}
        centro={{ valor: 'R$ 1,00 mi', rotulo: 'no mês' }}
      />,
    );

    const caminhoInicial = container.querySelectorAll('.peca-rosca-caixa svg path[data-estado]')[1]!;
    fireEvent.click(caminhoInicial);
    expect(container.querySelector('.peca-rosca-centro')).toHaveAttribute('data-destaque', 'true');
    fireEvent.keyDown(document.body, { key: 'Escape' });
    expect(container.querySelector('.peca-rosca-centro')).not.toHaveAttribute('data-destaque');
    fireEvent.click(caminhoInicial);

    // Filtro remove o item selecionado ('res') e altera o valor restante
    rerender(
      <BarraValor
        titulo="Produção"
        coluna="Produto"
        estados={[
          { id: 'ok', rotulo: 'Ativo' },
          { id: 'ruim', rotulo: 'Queda' },
        ]}
        itens={[
          { id: 'auto', nome: 'Auto', estado: 'ok', valor: 700, texto: 'R$ 700 mil' },
        ]}
        centro={{ valor: 'R$ 700 mil', rotulo: 'no filtro' }}
      />,
    );

    const centro = container.querySelector('.peca-rosca-centro')!;
    expect(centro).not.toHaveAttribute('data-destaque');
    expect(within(centro as HTMLElement).getByText('no filtro')).toBeInTheDocument();
    expect(container.querySelectorAll('.peca-rosca-caixa svg circle[data-estado]')).toHaveLength(1);
    expect(container.querySelectorAll('.peca-rosca-caixa svg path[data-estado]')).toHaveLength(0);
  });

  it('item destacado que sai do filtro e volta não reaparece destacado', () => {
    const auto = { id: 'auto', nome: 'Auto', estado: 'ok' as const, valor: 700, texto: 'R$ 700 mil' };
    const res = { id: 'res', nome: 'Residencial', estado: 'ok' as const, valor: 300, texto: 'R$ 300 mil' };
    const peca = (itens: (typeof auto)[]) => (
      <BarraValor titulo="Produção" coluna="Produto" estados={[{ id: 'ok', rotulo: 'Ativo' }]} itens={itens} />
    );
    const { container, rerender } = render(peca([auto, res]));
    const centro = container.querySelector('.peca-rosca-centro');
    const destacar = [
      (b: HTMLElement) => fireEvent.click(b),
      (b: HTMLElement) => fireEvent.focus(b),
      (b: HTMLElement) => fireEvent.pointerEnter(b, { pointerType: 'mouse' }),
    ];
    for (const acao of destacar) {
      acao(screen.getByRole('button', { name: /^Residencial/ }));
      expect(centro).toHaveAttribute('data-destaque', 'true');
      rerender(peca([auto]));
      rerender(peca([auto, res]));
      expect(centro).not.toHaveAttribute('data-destaque');
      expect(screen.getByRole('button', { name: /^Residencial/ })).toHaveAttribute('aria-pressed', 'false');
    }
  });

  it('mudar os itens no meio da animação não deixa um total parcial no centro', async () => {
    const estados = [{ id: 'ok' as const, rotulo: 'Bate' }];
    const itens = ['a', 'b', 'c'].map((id) => ({
      id,
      nome: id,
      valor: 100,
      texto: 'R$ 100,00',
      estado: 'ok' as const,
      rotulo: 'Bate',
    }));
    const peca = (n: number) => (
      <BarraValor
        itens={itens.slice(0, n)}
        estados={estados}
        titulo="Situação"
        coluna="Item"
        centro={{ valor: 'R$ 1.000,00', rotulo: 'total' }}
      />
    );
    const { container, rerender } = render(peca(2));
    const centro = () => container.querySelector('.peca-rosca-centro strong')!.textContent;
    await waitFor(() => expect(centro()).not.toBe('R$ 1.000,00'));
    await new Promise((r) => setTimeout(r, 100));
    expect(centro()).not.toBe('R$ 1.000,00');
    rerender(peca(3));
    await waitFor(() => expect(centro()).toBe('R$ 1.000,00'), { timeout: 300 });
  });

  it('a lista anuncia o título e mostra o vazio só sem itens', () => {
    const lista = (itens: Parameters<typeof Decisoes>[0]['itens']) =>
      <Decisoes rotulo="Pendências" titulo={`${itens.length} pendências`} vazio="Nada na fila." itens={itens} />;
    const { rerender } = render(lista([{ id: '1', titulo: 'Relatório', texto: 'Sem assinatura.', acoes: <button type="button">Abrir</button> }]));
    expect(screen.getByRole('heading', { name: '1 pendências' })).toHaveAttribute('aria-live', 'polite');
    expect(screen.getByRole('button', { name: 'Abrir' })).toBeInTheDocument();
    expect(screen.queryByText('Nada na fila.')).not.toBeInTheDocument();
    rerender(lista([]));
    expect(screen.getByText('Nada na fila.')).toBeInTheDocument();
  });
});
