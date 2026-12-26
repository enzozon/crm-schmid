import { useEffect, useId, useRef, type MouseEvent, type ReactNode } from 'react';
import { IconClose } from './Icons';

interface ModalDialogProps {
  open: boolean;
  title: string;
  description?: string;
  size?: 'default' | 'wide' | 'drawer';
  onClose: () => void;
  children: ReactNode;
  footer?: ReactNode;
}

export function ModalDialog({
  open,
  title,
  description,
  size = 'default',
  onClose,
  children,
  footer,
}: ModalDialogProps) {
  const dialogRef = useRef<HTMLDialogElement | null>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);
  const titleId = useId();
  const descId = useId();

  // Antes do efeito que abre: a limpeza segue a ordem, e o `close()` dele não pode achar este ouvinte ligado.
  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) {
      return;
    }

    const handleCancel = (event: Event) => {
      event.preventDefault();
      onClose();
    };

    // O Chrome fecha sozinho no Esc repetido, sem deixar barrar: quem decide fechar é `open`.
    const handleClose = () => {
      if (!open || dialog.open) return;
      dialog.showModal();
      onClose();
    };

    dialog.addEventListener('cancel', handleCancel);
    dialog.addEventListener('close', handleClose);
    return () => {
      dialog.removeEventListener('cancel', handleCancel);
      dialog.removeEventListener('close', handleClose);
    };
  }, [open, onClose]);

  // O cleanup fecha e devolve o foco tanto ao passar `open` para false quanto ao desmontar.
  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog || !open) {
      return;
    }
    if (!dialog.open) {
      previousFocusRef.current =
        document.activeElement instanceof HTMLElement ? document.activeElement : null;
      if (typeof dialog.showModal === 'function') {
        dialog.showModal();
      } else {
        dialog.setAttribute('open', '');
      }
    }
    return () => {
      if (dialog.open) {
        if (typeof dialog.close === 'function') dialog.close();
        else dialog.removeAttribute('open');
      }
      const previous = previousFocusRef.current;
      if (previous && previous.isConnected) {
        previous.focus();
      }
      previousFocusRef.current = null;
    };
  }, [open]);

  const handleBackdropClick = (event: MouseEvent<HTMLDialogElement>) => {
    // detail > 1: 2º clique de um duplo; a janela encolheu e ele caiu no fundo
    if (event.target === dialogRef.current && event.detail < 2) {
      onClose();
    }
  };

  return (
    <dialog
      ref={dialogRef}
      className={size === 'default' ? 'crm-dialog' : `crm-dialog crm-dialog-${size}`}
      aria-labelledby={titleId}
      aria-describedby={description ? descId : undefined}
      onClick={handleBackdropClick}
    >
      {open ? (
        <>
          <div className="crm-dialog-head">
            <h2 id={titleId} className="crm-dialog-title">
              {title}
            </h2>
            <button
              type="button"
              className="icon-btn"
              onClick={onClose}
              aria-label="Fechar diálogo"
            >
              {IconClose}
            </button>
          </div>
          <div className="crm-dialog-body">
            {description ? (
              <p id={descId} className="surface-card-desc">
                {description}
              </p>
            ) : null}
            {children}
          </div>
          {footer ? <div className="crm-dialog-foot">{footer}</div> : null}
        </>
      ) : null}
    </dialog>
  );
}
