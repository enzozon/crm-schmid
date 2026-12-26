import { cleanup, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ApiDeTeste, cartao, iso } from './apiDeTeste';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const rotina = (id: string, nome: string, situacao: string, boa: string | null) => ({
  id,
  nome,
  situacao,
  ultima_boa: boa,
  ultima_tentativa: boa,
});

describe('saúde das rotinas', () => {
  it('mostra o problema primeiro, com situação em texto, e sem registro não é verde', async () => {
    const api = new ApiDeTeste();
    api.rotinas = [
      rotina('a', 'Rotina em dia', 'em_dia', iso(10)),
      rotina('b', 'Rotina sem nada', 'sem_registro', null),
      rotina('c', 'Rotina quebrada', 'com_erro', iso(60)),
    ];
    api.montar('gestor');
    const bloco = await screen.findByRole('region', { name: 'Saúde das rotinas' });
    const linhas = await within(bloco).findAllByRole('listitem');
    expect(linhas.map((l) => l.textContent)).toEqual([
      expect.stringContaining('Rotina quebradaCom erro'),
      expect.stringContaining('Rotina sem nadaSem registroÚltima boa: sem registro'),
      expect.stringContaining('Rotina em dia'),
    ]);
    expect(linhas[1]?.querySelector('.badge-success')).toBeNull();
  });

  it('Youse sem registro diz que nenhum pacote foi importado, só nela', async () => {
    const api = new ApiDeTeste();
    api.rotinas = [
      rotina('coleta_youse', 'Coleta Youse', 'sem_registro', null),
      rotina('b', 'Outra', 'sem_registro', null),
    ];
    api.montar('gestor');
    const bloco = await screen.findByRole('region', { name: 'Saúde das rotinas' });
    const linhas = await within(bloco).findAllByRole('listitem');
    expect(linhas.map((l) => l.textContent)).toEqual([
      'Coleta YouseSem pacoteNenhum pacote importado aindaImportar pacote',
      'OutraSem registroÚltima boa: sem registro',
    ]);
  });

  it('separa em grupos com contagem, sem sumir rotina nem criar grupo vazio', async () => {
    const api = new ApiDeTeste();
    api.rotinas = [
      rotina('leitura_suhai', 'Atrasada', 'atrasada', iso(60)),
      rotina('coleta_youse', 'Youse', 'sem_registro', null),
      rotina('leitura_mapfre', 'Quebrada', 'com_erro', iso(60)),
      rotina('a', 'Rodando', 'em_andamento', null),
      rotina('b', 'Sem agenda', 'sem_prazo', iso(60)),
      rotina('c', 'Boa', 'em_dia', iso(10)),
    ];
    api.montar('gestor');
    const bloco = await screen.findByRole('region', { name: 'Saúde das rotinas' });
    expect(
      (await within(bloco).findAllByRole('heading', { level: 3 })).map((h) => h.textContent),
    ).toEqual(['Precisam de atenção (3)', 'Outras situações (2)', 'Em dia (1)']);
    const atencao = within(bloco).getByRole('list', { name: 'Precisam de atenção (3)' });
    expect(within(atencao).getAllByRole('listitem').map((l) => l.textContent)).toEqual([
      expect.stringContaining('QuebradaCom erro'),
      expect.stringContaining('AtrasadaAtrasada'),
      expect.stringContaining('YouseSem pacote'),
    ]);
    expect(
      within(atencao)
        .getAllByRole('link')
        .map((a) => [a.textContent, a.getAttribute('href')]),
    ).toEqual([
      ['Abrir o robô', '/robos/mapfre'],
      ['Abrir o robô', '/robos/suhai'],
      ['Importar pacote', '/producao/youse'],
    ]);
    expect(within(bloco).getAllByRole('listitem')).toHaveLength(6);
  });

  it('mostra a tentativa que não deu certo, a situação desconhecida e o nome no botão', async () => {
    const api = new ApiDeTeste();
    api.rotinas = [
      { ...rotina('backup', 'Backup', 'sem_registro', null), ultima_tentativa: iso(10) },
      rotina('b', 'Nova', 'situacao_nova', null),
      rotina('leitura_suhai', 'Leitura Suhai', 'atrasada', iso(60)),
    ];
    api.montar('gestor');
    const bloco = await screen.findByRole('region', { name: 'Saúde das rotinas' });
    expect(await within(bloco).findByText(/^Última tentativa: .+ · Última boa: sem registro$/)).toBeInTheDocument();
    expect(within(bloco).getByText('Situação desconhecida')).toBeInTheDocument();
    expect(within(bloco).getByRole('link', { name: 'Abrir o robô: Leitura Suhai' })).toBeInTheDocument();
  });

  it('diz numa linha que nada precisa de atenção, e não põe botão onde não há destino', async () => {
    const api = new ApiDeTeste();
    api.rotinas = [rotina('backup', 'Backup', 'em_dia', iso(10))];
    api.montar('gestor');
    const bloco = await screen.findByRole('region', { name: 'Saúde das rotinas' });
    expect(await within(bloco).findByText('Nenhuma rotina precisa de atenção.')).toBeInTheDocument();
    expect(within(bloco).getAllByRole('heading', { level: 3 })).toHaveLength(1);

    cleanup();
    api.rotinas = [rotina('coleta_justos', 'Justos', 'com_erro', iso(60))];
    api.montar('gestor');
    const outro = await screen.findByRole('region', { name: 'Saúde das rotinas' });
    await within(outro).findByRole('listitem');
    expect(within(outro).queryByRole('link')).toBeNull();
  });

  it.each(['com_erro', 'atrasada'])('não diz "Tudo em dia" com rotina %s', async (situacao) => {
    const api = new ApiDeTeste();
    api.rotinas = [rotina('a', 'Rotina ruim', situacao, iso(60))];
    api.montar('gestor');
    const bloco = await screen.findByRole('region', { name: 'Precisa de você agora' });
    expect(await within(bloco).findByText('1 rotina com problema')).toBeInTheDocument();
    expect(within(bloco).queryByText('Tudo em dia')).toBeNull();
  });

  it('não diz "Tudo em dia" quando a leitura das rotinas falha', async () => {
    const api = new ApiDeTeste();
    api.falhas['/robos/rotinas'] = 500;
    api.montar('gestor');
    const bloco = await screen.findByRole('region', { name: 'Precisa de você agora' });
    expect(await within(bloco).findByText('Rotinas sem conferência')).toBeInTheDocument();
    expect(within(bloco).queryByText('Tudo em dia')).toBeNull();
  });

  it('avisa quando não consegue ler', async () => {
    const api = new ApiDeTeste();
    api.falhas['/robos/rotinas'] = 500;
    api.montar('gestor');
    expect(
      await screen.findByText('Não foi possível carregar a saúde das rotinas.'),
    ).toBeInTheDocument();
  });
});

describe('portal do Bradesco em manutenção', () => {
  const texto = 'Bradesco em manutenção até 27/12';

  it('aparece em tom neutro na rotina e no cartão, sem erro nem instrução de login', async () => {
    const api = new ApiDeTeste();
    api.rotinas = [{ ...rotina('coleta_bradesco', 'Coleta', 'manutencao', iso(60)), aviso: texto }];
    api.cartoes = [cartao('bradesco', { manutencao: texto, estado: 'no_ar' })];
    api.montar('gestor');
    const saude = await screen.findByRole('region', { name: 'Saúde das rotinas' });
    const situacao = await within(saude).findByText(texto);
    expect(situacao.closest('li')).toHaveClass('saude-cartao-neutro');
    expect(within(saude).getByRole('list', { name: 'Fora do ar por aviso (1)' })).toBeInTheDocument();
    expect(within(saude).queryByRole('link')).toBeNull();
    expect(screen.queryByText('Com erro')).toBeNull();
    expect(screen.queryByText(/Entre no portal/)).toBeNull();

    cleanup();
    api.montar('gestor', '/robos/bradesco');
    expect(await screen.findByText('Em manutenção')).toBeInTheDocument();
    expect(screen.getByText(texto)).toBeInTheDocument();
    expect(screen.queryByText(/Entre no portal|Falhou/)).toBeNull();
  });
});
