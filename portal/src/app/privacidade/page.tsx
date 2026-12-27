import type { Metadata } from "next";
import Link from "next/link";
import { PageHero } from "@/components/content/page-hero";
import { site } from "@/data/site";

export const metadata: Metadata = {
  title: "Política de privacidade",
  description: "Como a Schmid Assessoria de Seguros trata os dados pessoais coletados no portal, em conformidade com a LGPD.",
  robots: { index: true, follow: true },
  alternates: { canonical: "/privacidade" },
};

export default function PrivacidadePage() {
  return <>
    <PageHero
      title="Política de privacidade"
      description="Transparência sobre como a Schmid Assessoria de Seguros coleta, utiliza, compartilha e protege os dados enviados neste portal, conforme a LGPD (Lei nº 13.709/2018)."
    />
    <section className="section">
      <div className="wrap max-w-3xl space-y-10 text-base leading-8 text-ink-2">
        <div>
          <h2 className="t-h3 text-ink">Controladora e Encarregada (DPO)</h2>
          <p className="mt-3">
            A controladora responsável pelo tratamento dos dados pessoais tratados neste portal é a{" "}
            <strong className="font-semibold text-ink">{site.name}</strong>, inscrita no CNPJ{" "}
            <strong className="font-semibold text-ink">{site.cnpj}</strong>, com sede em {site.address}.
          </p>
          <p className="mt-3">
            A função de Encarregada pelo Tratamento de Dados Pessoais (DPO) é exercida pela própria{" "}
            {site.name}, com canal direto de atendimento pelo e-mail{" "}
            <a className="link" href={`mailto:${site.dpoEmail}`}>{site.dpoEmail}</a>.
          </p>
        </div>

        <div>
          <h2 className="t-h3 text-ink">Quais dados o portal coleta</h2>
          <ul className="mt-3 list-disc space-y-2 pl-5">
            <li>
              <strong className="font-semibold text-ink">Cadastro de corretoras e complementação:</strong>{" "}
              dados empresariais e cadastrais (CNPJ, razão social, nome fantasia, registro SUSEP, endereço, regime tributário e dados bancários), dados de contato do representante (nome, e-mail e telefone), perfil de atuação, seguradoras escolhidas e documentos enviados em PDF ou imagem (como cartão CNPJ, contrato social, comprovante de endereço, comprovante bancário, inscrição municipal e documentos de sócios e do responsável técnico).
            </li>
            <li>
              <strong className="font-semibold text-ink">Formulário de contato:</strong>{" "}
              nome, e-mail, telefone, corretora (quando informada), perfil, assunto e mensagem são usados apenas no navegador para montar o e-mail no seu aplicativo. O envio só ocorre se você confirmar por lá.
            </li>
            <li>
              <strong className="font-semibold text-ink">Proteção técnica:</strong>{" "}
              no formulário de cadastro, utilizamos verificação antispam (Cloudflare Turnstile) para impedir envios automatizados abusivos. Este portal não utiliza cookies de publicidade, Google Analytics nem Meta Pixel.
            </li>
          </ul>
        </div>

        <div>
          <h2 className="t-h3 text-ink">Para quê os dados são utilizados</h2>
          <p className="mt-3">
            Os dados e documentos informados no cadastro servem exclusivamente para analisar, formalizar e acompanhar o credenciamento da corretora nas seguradoras escolhidas, bem como para comunicação sobre o andamento do pedido. As mensagens enviadas pelos canais de contato são usadas apenas para responder à sua solicitação.
          </p>
          <p className="mt-3">
            O tratamento observa as bases legais previstas na LGPD, em especial a execução de procedimentos preliminares e contratuais a pedido do titular ou da corretora, o cumprimento de obrigações legais e regulatórias do setor de seguros e o consentimento fornecido no formulário.
          </p>
        </div>

        <div>
          <h2 className="t-h3 text-ink">Com quem compartilhamos os dados</h2>
          <p className="mt-3">
            Os dados e documentos do cadastro são compartilhados <strong className="font-semibold text-ink">apenas com as seguradoras parceiras selecionadas pela corretora</strong>, estritamente para fins de credenciamento.
          </p>
          <p className="mt-3">
            A Schmid não vende, aluga nem cede dados pessoais para finalidades publicitárias ou estranhas ao credenciamento. Fornecedores de infraestrutura estritamente necessários à operação segura do portal atuam sob obrigações contratuais de sigilo e proteção de dados.
          </p>
        </div>

        <div>
          <h2 className="t-h3 text-ink">Google Maps no sistema interno</h2>
          <p className="mt-3">
            A equipe da Schmid vê as corretoras parceiras em um mapa que usa o Google Maps, no sistema interno (CRM). O nome, o documento, o endereço e a produção das corretoras não são enviados ao Google. O Google recebe o endereço IP e dados técnicos do navegador de quem usa o mapa e a área visualizada, conforme a{" "}
            <a className="link" href="https://policies.google.com/privacy">Política de Privacidade do Google</a> e os{" "}
            <a className="link" href="https://maps.google.com/help/terms_maps/">Termos Adicionais do Google Maps</a>. Este portal não usa o Google Maps.
          </p>
        </div>

        <div>
          <h2 className="t-h3 text-ink">Por quanto tempo guardamos os dados</h2>
          <p className="mt-3">
            Mantemos os dados pelo tempo necessário para concluir o credenciamento nas seguradoras escolhidas, sustentar o relacionamento comercial ativo com a corretora parceira e cumprir prazos legais, regulatórios ou de exercício regular de direitos.
          </p>
          <p className="mt-3">
            Documentos enviados para conferência cadastral passam por rotinas periódicas de expurgo após a conclusão ou encerramento do processo de credenciamento, salvo quando a guarda for exigida por lei ou regulação aplicável.
          </p>
        </div>

        <div>
          <h2 className="t-h3 text-ink">Seus direitos e como pedir acesso ou exclusão</h2>
          <p className="mt-3">
            Nos termos da LGPD, você pode solicitar a qualquer momento: confirmação da existência de tratamento, acesso aos seus dados, correção de informações incompletas ou desatualizadas, revogação do consentimento e eliminação dos dados pessoais tratados.
          </p>
          <p className="mt-3">
            Para exercer seus direitos ou tirar dúvidas sobre privacidade, escreva para{" "}
            <a className="link" href={`mailto:${site.dpoEmail}`}>{site.dpoEmail}</a> informando sua identificação e o pedido. Nossa equipe responderá dentro dos prazos previstos na legislação.
          </p>
        </div>

        <p><Link href="/contato" className="link">Voltar para contato</Link></p>
      </div>
    </section>
  </>;
}
