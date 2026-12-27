import { render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { BarraValor } from './BarraValor';
import { Decisoes } from './Decisoes';

describe('peças comuns com dados que não são de seguradora', () => {
  it('a barra conta na tabela só o que tem valor, na ordem dos estados', () => {
    const { container } = render(<BarraValor titulo="Horas por projeto" coluna="Projeto"
      estados={[{ id: 'ok', rotulo: 'Entregue' }, { id: 'espera', rotulo: 'Em aberto' }]}
      itens={[
        { id: 'b', nome: 'Projeto Beta', estado: 'espera', valor: 1, texto: '1 h' },
        { id: 'a', nome: 'Projeto Alfa', estado: 'ok', valor: 3, texto: '3 h' },
        { id: 'c', nome: 'Projeto Gama', estado: 'ok', valor: 0, texto: '0 h' },
      ]} />);
    const linhas = within(screen.getByRole('table', { name: 'Horas por projeto' })).getAllByRole('row');
    expect(linhas.map((l) => l.textContent)).toEqual(['ProjetoSituaçãoValor', 'Projeto AlfaEntregue3 h', 'Projeto BetaEm aberto1 h']);
    expect(container.querySelectorAll('.peca-barra > span')).toHaveLength(50);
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
