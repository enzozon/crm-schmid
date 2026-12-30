import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { BarraValor, calcularFatias } from './BarraValor';
import { Decisoes } from './Decisoes';

describe('peças comuns com dados que não são de seguradora', () => {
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
