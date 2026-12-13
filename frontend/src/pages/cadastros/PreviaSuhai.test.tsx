import { cleanup, render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { PreviaSuhai } from './PreviaSuhai';

// Spec 027: só dados fictícios.
const SHA = 'ab'.repeat(32);

describe('PreviaSuhai', () => {
  afterEach(cleanup);

  it('mostra as seções, o aviso de zero à esquerda e os anexos sem subir nada', () => {
    render(
      <PreviaSuhai
        previa={[
          { etapa: 'empresa', campo: 'razao_social', valor: 'Corretora Ficticia Ltda' },
          { etapa: 'endereco', campo: 'cep', valor: '01001000' },
          {
            etapa: 'aviso',
            campo: 'zero_a_esquerda',
            valor: 'o formulário da Suhai remove o zero à esquerda de: CEP',
          },
          {
            etapa: 'anexo',
            campo: 'anexar_c_pia_rg',
            valor: SHA,
            nome: 'rg_socio.pdf',
            mime: 'application/pdf',
            tamanho: 2048,
          },
        ]}
      />,
    );
    expect(screen.getByRole('status')).toHaveTextContent('remove o zero à esquerda de: CEP');
    const campos = screen.getByRole('table', { name: /como será enviado/ });
    expect(within(campos).getByText('Empresa')).toBeInTheDocument();
    expect(within(campos).getByText('Endereço')).toBeInTheDocument();
    expect(within(campos).queryByText('zero_a_esquerda')).toBeNull();
    const anexos = screen.getByRole('table', { name: /Anexos/ });
    expect(within(anexos).getByRole('rowheader', { name: 'rg_socio.pdf' })).toBeInTheDocument();
    expect(within(anexos).getByText('2,0 KB')).toBeInTheDocument();
    expect(within(anexos).getByText(`${SHA.slice(0, 16)}…`)).toBeInTheDocument();
  });

  it('Bradesco (spec 028): seções do site, uma por sócio, e anexos com o tipo do Bradesco', () => {
    render(
      <PreviaSuhai
        seguradora="bradesco"
        previa={[
          { etapa: 'sucursal', campo: 'sucursal', valor: '617 - SUCURSAL FICTICIA' },
          { etapa: 'empresa', campo: 'razao_social', valor: 'Corretora Ficticia Ltda' },
          { etapa: 'socio_1', campo: 'socio_nome', valor: 'Socio Ficticio Um' },
          { etapa: 'socio_2', campo: 'socio_nome', valor: 'Socio Ficticio Dois' },
          { etapa: 'declaracao', campo: 'declaracao', valor: true },
          { etapa: 'anexo', campo: 'CNPJ', valor: SHA, nome: 'cartao_cnpj.pdf', tamanho: 1024 },
          { etapa: 'anexo', campo: 'CART_ID_SOCIO', valor: SHA, nome: 'socio_rg_socio_1.pdf', tamanho: 1024 },
        ]}
      />,
    );
    const campos = screen.getByRole('table', { name: 'Formulário do Bradesco como será enviado' });
    for (const secao of ['Sucursal', 'Empresa', 'Sócio 1', 'Sócio 2', 'Declaração']) {
      expect(within(campos).getByText(secao)).toBeInTheDocument();
    }
    expect(within(campos).getByText('Sim')).toBeInTheDocument();
    const anexos = screen.getByRole('table', { name: /Anexos/ });
    expect(within(anexos).getByRole('rowheader', { name: 'socio_rg_socio_1.pdf' })).toBeInTheDocument();
    expect(within(anexos).getByText('CART_ID_SOCIO')).toBeInTheDocument();
  });
});
