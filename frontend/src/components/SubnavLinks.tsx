import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import { useRouter } from '../router';

interface SubnavLinksProps {
  ariaLabel: string;
  children: ReactNode;
}

/** Barra de abas horizontal: mantém a aba ativa visível e sinaliza itens fora da borda. */
export function SubnavLinks({ ariaLabel, children }: SubnavLinksProps) {
  const { location } = useRouter();
  const navRef = useRef<HTMLElement | null>(null);
  const [borda, setBorda] = useState({ esquerda: false, direita: false });

  const atualizarBordas = useCallback(() => {
    const el = navRef.current;
    if (!el) return;
    const esquerda = el.scrollLeft > 2;
    const direita = el.scrollLeft + el.clientWidth < el.scrollWidth - 2;
    setBorda((prev) =>
      prev.esquerda === esquerda && prev.direita === direita ? prev : { esquerda, direita },
    );
  }, []);

  useEffect(() => {
    const el = navRef.current;
    if (!el) return;
    const ativo = el.querySelector<HTMLElement>('[aria-current="page"]');
    if (ativo && typeof ativo.scrollIntoView === 'function') {
      ativo.scrollIntoView({ block: 'nearest', inline: 'nearest' });
    }
    const raf = window.requestAnimationFrame(atualizarBordas);
    return () => window.cancelAnimationFrame(raf);
  }, [location.pathname, atualizarBordas]);

  useEffect(() => {
    const el = navRef.current;
    if (!el) return;
    window.addEventListener('resize', atualizarBordas);
    let ro: ResizeObserver | undefined;
    if (typeof ResizeObserver !== 'undefined') {
      ro = new ResizeObserver(atualizarBordas);
      ro.observe(el);
    }
    return () => {
      window.removeEventListener('resize', atualizarBordas);
      ro?.disconnect();
    };
  }, [atualizarBordas]);

  return (
    <div
      className="producao-subnav-scroll"
      data-scroll-esq={borda.esquerda ? 'true' : undefined}
      data-scroll-dir={borda.direita ? 'true' : undefined}
    >
      <nav
        ref={navRef}
        className="producao-subnav-links"
        aria-label={ariaLabel}
        onScroll={atualizarBordas}
      >
        {children}
      </nav>
    </div>
  );
}
