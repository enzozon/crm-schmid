import '@testing-library/jest-dom/vitest';
import { cleanup, configure } from '@testing-library/react';
import { afterEach } from 'vitest';
import { clearQueryCache } from '../api/queryCache';

// a 1ª montagem do App com páginas lazy (echarts/openapi) pode passar de 3 s com a suíte em paralelo
configure({ asyncUtilTimeout: 6000 });

if (typeof HTMLDialogElement !== 'undefined') {
  if (!HTMLDialogElement.prototype.showModal) {
    HTMLDialogElement.prototype.showModal = function showModal() {
      this.setAttribute('open', '');
    };
  }
  if (!HTMLDialogElement.prototype.close) {
    HTMLDialogElement.prototype.close = function close() {
      this.removeAttribute('open');
      this.dispatchEvent(new Event('close'));
    };
  }
}

if (typeof HTMLCanvasElement !== 'undefined') {
  Object.defineProperty(HTMLCanvasElement.prototype, 'getContext', {
    configurable: true,
    value: () => ({
      measureText: (text: string) => ({ width: text.length * 7 }),
      font: '',
      fillText: () => {},
      clearRect: () => {},
      save: () => {},
      restore: () => {},
      translate: () => {},
      scale: () => {},
      rotate: () => {},
      beginPath: () => {},
      moveTo: () => {},
      lineTo: () => {},
      stroke: () => {},
      fill: () => {},
      arc: () => {},
      rect: () => {},
      clip: () => {},
      setTransform: () => {},
    }),
  });
}

afterEach(() => {
  cleanup();
  clearQueryCache();
  window.history.replaceState(null, '', '/');
  document.title = 'CRM Schmid';
});
