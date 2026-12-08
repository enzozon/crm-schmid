import type { Metadata } from "next";
import { LabShowcase } from "./lab-showcase";

export const metadata: Metadata = {
  title: "Lab de efeitos (prévia)",
  description: "Página interna de demonstração dos componentes de efeito do redesign do portal Schmid.",
  robots: { index: false, follow: false },
};

export default function LabPage() {
  return <LabShowcase />;
}
