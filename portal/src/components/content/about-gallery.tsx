import Image from "next/image";
import { aboutGallery } from "@/data/about-gallery";

// Fotos reais do escritório e dos encontros, sem legenda (o alt descreve cada uma).
export function AboutGallery() {
  return <ul className="grid gap-4 sm:grid-cols-2 lg:grid-cols-12">
    {aboutGallery.map((photo, index) => <li key={photo.src} className={["lg:col-span-5", "lg:col-span-7", "lg:col-span-7", "lg:col-span-5"][index]}>
      <div className="photo-frame relative aspect-[4/3]">
        <Image src={photo.src} alt={photo.alt} fill loading="lazy" sizes="(min-width: 1024px) 700px, (min-width: 640px) 50vw, calc(100vw - 2.5rem)" className="object-cover" style={{ objectPosition: photo.position }} />
      </div>
    </li>)}
  </ul>;
}
