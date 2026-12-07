import Image from "next/image";
import { Reveal } from "@/components/content/reveal";
import { SectionHeading } from "@/components/content/section-heading";
import { aboutGallery } from "@/data/about-gallery";

export function AboutGallery() {
  return <section className="section-pad border-t border-[#e8e9eb] bg-white" aria-labelledby="gallery-title">
    <div className="container-shell">
      <Reveal><div id="gallery-title"><SectionHeading eyebrow="Nossa convivência" title="Gerando vínculos acima de tudo." description="Em um ambiente de trabalho saudável e feliz, encontros e conversas fortalecem nossa relação com equipes e parceiros." /></div></Reveal>
      <div className="mx-auto mt-12 grid max-w-[1080px] gap-9 md:grid-cols-2 md:gap-x-8 md:gap-y-14">
        {aboutGallery.map((photo, index) => <Reveal key={photo.src} delay={(index % 2) * .08} className={index % 2 ? "md:translate-y-10" : undefined}>
          <figure>
            <div className="relative aspect-[4/3] overflow-hidden bg-[#F1F2F4]">
              <Image src={photo.src} alt={photo.alt} fill sizes="(max-width: 767px) calc(100vw - 40px), 510px" className="object-cover" style={{ objectPosition: photo.position }} />
            </div>
            <figcaption className="mt-4 flex items-start gap-3 border-t border-[#dfe2e6] pt-3"><span className="text-xs font-extrabold tracking-[.12em] text-[#b58d31]">{String(index + 1).padStart(2, "0")}</span><span className="text-sm leading-6 text-[#58636f]">{photo.caption}</span></figcaption>
          </figure>
        </Reveal>)}
      </div>
    </div>
  </section>;
}
