export function CtaLabel({ label, shortLabel }: { label: string; shortLabel?: string }) {
  if (!shortLabel) return <>{label}</>;
  return (
    <>
      <span className="hidden min-[400px]:inline">{label}</span>
      <span className="min-[400px]:hidden">{shortLabel}</span>
    </>
  );
}
