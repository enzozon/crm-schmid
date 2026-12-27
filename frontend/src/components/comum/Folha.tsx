/* Escrito a partir do comportamento do beUI. Aviso MIT em ./LICENCAS.md. */
import { AnimatePresence, motion, useDragControls } from 'motion/react';
import { useEffect, useRef, type ReactNode } from 'react';
import './comum.css';

/** Folha que sobe do pé da tela. O `<dialog>` nativo prende o foco e o devolve ao fechar. */
export function Folha({ aberta, rotulo, onFechar, children }: {
  aberta: boolean; rotulo: string; onFechar: () => void; children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const arrasto = useDragControls();
  useEffect(() => {
    if (aberta && ref.current && !ref.current.open) ref.current.showModal();
  }, [aberta]);
  return (
    <dialog ref={ref} className="peca-folha" aria-label={rotulo}
      onCancel={(e) => { if (e.target === ref.current) { e.preventDefault(); onFechar(); } }}>
      <AnimatePresence onExitComplete={() => ref.current?.close()}>
        {aberta ? (
          <motion.div key="fundo" className="peca-folha-fundo" aria-hidden="true" onClick={onFechar}
            initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.25 }} />
        ) : null}
        {aberta ? (
          <motion.div key="folha" className="peca-folha-corpo"
            initial={{ y: '100%' }} animate={{ y: 0 }} exit={{ y: '100%' }}
            transition={{ duration: 0.4, ease: [0.32, 0.72, 0, 1] }}
            drag="y" dragListener={false} dragControls={arrasto} dragConstraints={{ top: 0, bottom: 0 }}
            dragElastic={{ top: 0, bottom: 1 }}
            onDragEnd={(_, i) => { if (i.offset.y > 110 || i.velocity.y > 600) onFechar(); }}>
            <div className="peca-puxador" aria-hidden="true" onPointerDown={(e) => arrasto.start(e)} />
            {children}
          </motion.div>
        ) : null}
      </AnimatePresence>
    </dialog>
  );
}
