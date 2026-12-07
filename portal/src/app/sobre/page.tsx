import type { Metadata } from "next";
import Image from "next/image";
import { Handshake, ShieldCheck } from "lucide-react";
import { PageHero } from "@/components/content/page-hero";
import { SectionHeading } from "@/components/content/section-heading";
import { CtaBand } from "@/components/content/cta-band";
import { Reveal } from "@/components/content/reveal";
import { AboutGallery } from "@/components/content/about-gallery";

export const metadata: Metadata = { title: "Sobre a Schmid", description: "Conheça a atuação institucional da Schmid Assessoria de Seguros e sua equipe comercial." };

const commercialTeam = [
  { name: "Hevelyn Valério", photo: "/about/hevelyn-valerio.png", description: "Hevelyn atende os corretores nas carteiras de Automóvel Individual, Residencial e Vida Individual das seguradoras Mapfre, Zurich, Youse e Justos. Ela esclarece dúvidas sobre produtos, auxilia em cotações, negociações e aplicação de descontos, e acompanha as demandas comerciais para facilitar o fechamento de negócios." },
  { name: "Elder Cavassani", photo: "/about/elder-cavassani.png", description: "Elder atende corretores que precisam de seguro para riscos especiais. Ele analisa as características de cada operação, identifica os riscos envolvidos e consulta as seguradoras parceiras para encontrar alternativas de cobertura adequadas à necessidade apresentada." },
  { name: "Lucas Lyrio", photo: "/about/lucas-lyrio.png", description: "Lucas é responsável pelo atendimento comercial das seguradoras Ezze e Suhai e responde exclusivamente pela Bradesco na equipe da Schmid. Ele acompanha os corretores da base, ajuda a desenvolver novas oportunidades de negócio e oferece suporte comercial e estratégico às demandas do dia a dia." },
] as const;

export default function SobrePage() {
  return <><PageHero eyebrow="Sobre a Schmid" title="Pessoas, proteção e parceria no centro de cada conversa." description="Em Vitória, a Schmid Assessoria de Seguros apoia clientes e corretores com atendimento especializado e compromisso com relações de confiança." />
    <section className="section-pad"><div className="container-shell grid gap-12 lg:grid-cols-2 lg:items-center lg:gap-24"><Reveal><SectionHeading eyebrow="Nossa essência" title="Uma assessoria feita para aproximar soluções e necessidades." description="A Schmid atua no apoio a demandas de seguros, com atenção às particularidades de cada situação. Para corretores parceiros, oferece suporte comercial e operacional; para clientes, um caminho de orientação e atendimento." /><p className="mt-6 text-base leading-8 text-[#65707d]">Nosso compromisso é cultivar uma comunicação clara, responsável e próxima em cada interação.</p></Reveal><Reveal delay={.1}><div className="grid gap-4 sm:grid-cols-2"><div className="flex min-h-52 flex-col justify-between bg-[#F1F2F4] p-7"><ShieldCheck className="size-8 text-[#b58d31]" /><p className="text-lg font-semibold">Atenção a diferentes necessidades de proteção.</p></div><div className="flex min-h-52 flex-col justify-between bg-[#242932] p-7 text-white"><Handshake className="size-8 text-[#D8AF45]" /><p className="text-lg font-semibold">Parcerias construídas com proximidade.</p></div></div></Reveal></div></section>
    <AboutGallery />
    <section id="equipe" className="section-pad scroll-mt-24 bg-[#F1F2F4]">
      <div className="container-shell">
        <Reveal><h2 className="text-3xl font-semibold tracking-[-0.045em] sm:text-4xl">Equipe comercial</h2></Reveal>
        <article className="mt-10 grid overflow-hidden bg-white lg:grid-cols-[.8fr_1.2fr]">
          <div className="relative min-h-80 bg-[#343a44] lg:min-h-[430px]">
            <Image src="/about/thiago-schmid.png" alt="Thiago Schmid" fill sizes="(max-width: 1023px) calc(100vw - 40px), 460px" className="object-cover object-center" />
          </div>
          <div className="flex flex-col justify-center p-8 sm:p-12 lg:p-16">
            <p className="eyebrow">Fundador e diretor</p>
            <h3 className="mt-4 text-3xl font-semibold tracking-[-.04em]">Thiago Schmid</h3>
            <p className="mt-5 text-base leading-8 text-[#65707d]">Thiago iniciou sua carreira na área comercial e trabalhou por anos na Autoglass. Essa experiência inspirou a criação da Schmid Assessoria de Seguros, que ele dirige desde 2022. Hoje, coordena a operação e o relacionamento com uma rede de mais de 600 corretoras aliadas e 14 seguradoras parceiras.</p>
            <div className="mt-5 gold-rule" />
          </div>
        </article>
        <div className="mt-6 grid gap-6 sm:grid-cols-2 lg:grid-cols-3">
          {commercialTeam.map(member => (
            <article key={member.name} className="overflow-hidden bg-white">
              <div className="relative aspect-[4/5] bg-[#e4e7eb]">
                <Image src={member.photo} alt={member.name} fill sizes="(max-width: 639px) calc(100vw - 40px), (max-width: 1023px) 45vw, 30vw" className="object-cover object-[center_42%]" />
              </div>
              <div className="p-6 sm:p-8">
                <h3 className="text-xl font-semibold tracking-[-.03em]">{member.name}</h3>
                {member.description && <p className="mt-4 text-sm leading-7 text-[#65707d]">{member.description}</p>}
                <div className="mt-4 gold-rule" />
              </div>
            </article>
          ))}
        </div>
      </div>
    </section>
    <section className="section-pad"><div className="container-shell"><Reveal><SectionHeading eyebrow="Parceiros comerciais" title="Relações que ampliam possibilidades." description="A Schmid trabalha com seguradoras parceiras como Mapfre, Zurich, Bradesco Seguros, Ezze, Suhai, Youse, Justos e AXA. Essa rede oferece alternativas para diferentes tipos de seguro e ajuda nossa equipe a apoiar os corretores conforme a necessidade de cada cliente." /></Reveal></div></section>
    <CtaBand />
  </>;
}
