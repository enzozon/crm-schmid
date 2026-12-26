import { useDocumentTitle } from '../hooks/useDocumentTitle';
import { Link } from '../router';

/** Termos e privacidade do CRM. Abre sem login: os termos do Google pedem página acessível. */
export function TermosPage() {
  useDocumentTitle('Termos de uso e privacidade');
  return (
    <main className="termos">
      <h1 className="page-title">Termos de uso e privacidade do CRM</h1>

      <h2>Termos de uso</h2>
      <p>
        O CRM Schmid é um sistema interno da Schmid Assessoria de Seguros, restrito a pessoas
        convidadas. Os dados servem só ao trabalho da assessoria e não podem ser repassados.
      </p>
      <p>
        A aba Regiões da Produção usa recursos e conteúdo do Google Maps. Ao usar o mapa, você
        aceita os{' '}
        <a href="https://maps.google.com/help/terms_maps/" target="_blank" rel="noreferrer">
          Termos de Serviço Adicionais do Google Maps
        </a>{' '}
        e a{' '}
        <a href="https://policies.google.com/privacy" target="_blank" rel="noreferrer">
          Política de Privacidade do Google
        </a>
        .
      </p>

      <h2>Privacidade</h2>
      <p>
        Quando o mapa abre, o seu navegador fala direto com o Google. O Google recebe o endereço IP,
        dados técnicos do navegador, o endereço do CRM e a área do mapa que você olha. Isso pode
        envolver tratamento fora do Brasil.
      </p>
      <p>
        O CRM não envia ao Google nome, documento, endereço nem produção das corretoras, e não pede
        a sua localização. Os pinos e o calor são desenhados no seu navegador.
      </p>
      <p>
        A posição das corretoras vem do CNEFE, Censo 2022, do IBGE. Para pessoa física, o mapa
        mostra só a localidade ou o município, nunca o endereço.
      </p>
      <p>
        Dúvidas e pedidos sobre dados pessoais:{' '}
        <a href="mailto:suporte@tschmid.com.br">suporte@tschmid.com.br</a>. Veja também a{' '}
        <a href="https://tschmid.com.br/privacidade" target="_blank" rel="noreferrer">
          política de privacidade do portal
        </a>
        .
      </p>
      <p>
        <Link className="corretor-link" to="/">
          Voltar ao CRM
        </Link>
      </p>
    </main>
  );
}
