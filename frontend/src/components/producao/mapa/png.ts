import type { RegioesProducao } from '../../../api/producao';
import type { Map as MapaGL } from 'maplibre-gl';
import { FONTE_CURTA, formatarCurto } from '../../../utils/producaoFormat';
import { contexto } from './modelo';

export function nomePng({ referencia, periodo }: RegioesProducao) {
  return `producao-regioes-${referencia}-${periodo}.png`;
}

function marcadores(ctx: CanvasRenderingContext2D, map: MapaGL, area: DOMRect) {
  ctx.save();
  ctx.beginPath();
  ctx.rect(0, 0, area.width, area.height);
  ctx.clip();
  ctx.textBaseline = 'middle';
  ctx.textAlign = 'center';
  const itens = map
    .getContainer()
    .querySelectorAll<HTMLElement>('.mapa-vizinho,.mapa-indice,.mapa-grupo,.mapa-ponto');
  for (const el of itens) {
    const box = el.getBoundingClientRect();
    const x = box.left - area.left + box.width / 2;
    const y = box.top - area.top + box.height / 2;
    if (
      x < -box.width ||
      x > area.width + box.width ||
      y < -box.height ||
      y > area.height + box.height
    )
      continue;
    const estilo = getComputedStyle(el);
    if (!el.classList.contains('mapa-vizinho')) {
      ctx.beginPath();
      if (el.classList.contains('mapa-indice'))
        ctx.roundRect(x - box.width / 2, y - box.height / 2, box.width, box.height, 5);
      else ctx.arc(x, y, box.width / 2, 0, 2 * Math.PI);
      if (el.dataset.ativo === 'true') {
        ctx.lineWidth = 8;
        ctx.strokeStyle = estilo.outlineColor;
        ctx.stroke();
      }
      ctx.fillStyle = estilo.backgroundColor;
      ctx.fill();
      ctx.strokeStyle = estilo.borderColor;
      ctx.lineWidth = parseFloat(estilo.borderWidth);
      ctx.stroke();
    }
    ctx.font = 'bold ' + estilo.fontSize + ' sans-serif';
    ctx.fillStyle = estilo.color;
    ctx.fillText(el.textContent ?? '', x, y);
  }
  ctx.restore();
}

function compor(map: MapaGL, dados: RegioesProducao, pontos: boolean) {
  const gl = map.getCanvas();
  const area = gl.getBoundingClientRect();
  const escala = gl.width / area.width;
  const canvas = document.createElement('canvas');
  const responsaveis = pontos ? dados.responsaveis : [];
  const largura = Math.max(680, area.width + 345);
  const altura = Math.max(area.height, 190 + dados.regioes.length * 31 + responsaveis.length * 24);
  canvas.width = Math.ceil(largura * escala);
  canvas.height = Math.ceil((altura + 145) * escala);
  const ctx = canvas.getContext('2d');
  if (!ctx) throw new Error('Canvas indisponível');
  ctx.scale(escala, escala);
  ctx.fillStyle = '#101e2d';
  ctx.fillRect(0, 0, largura, altura + 145);
  ctx.fillStyle = '#ffffff';
  ctx.font = 'bold 24px sans-serif';
  ctx.fillText('Produção Bradesco · Espírito Santo', 22, 35);
  ctx.font = '16px sans-serif';
  ctx.fillStyle = '#bfdaef';
  ctx.fillText(contexto(dados), 22, 62);
  ctx.save();
  ctx.translate(0, 80 + (altura - area.height) / 2);
  ctx.drawImage(gl, 0, 0, area.width, area.height);
  marcadores(ctx, map, area);
  ctx.restore();

  const x = largura - 322;
  let y = 108;
  ctx.fillStyle = '#fff';
  ctx.font = 'bold 17px sans-serif';
  ctx.fillText('Realizado por região', x, y);
  ctx.font = '15px sans-serif';
  dados.regioes.forEach((r, i) => {
    y += 31;
    ctx.fillText(i + 1 + '. ' + r.nome, x, y, 198);
    ctx.textAlign = 'right';
    ctx.fillText(formatarCurto(r.realizado), largura - 22, y, 96);
    ctx.textAlign = 'left';
  });
  ctx.fillStyle = '#bfdaef';
  ctx.fillText('Altura e cor pelo realizado', x, (y += 36));
  const gradiente = ctx.createLinearGradient(x + 45, 0, x + 190, 0);
  gradiente.addColorStop(0, '#b3e4f2');
  gradiente.addColorStop(
    0.5,
    getComputedStyle(gl).getPropertyValue('--s-auto').trim() || '#338ced',
  );
  gradiente.addColorStop(1, '#153d91');
  ctx.fillText('R$ 0', x, (y += 25));
  ctx.fillText(formatarCurto(Math.max(0, ...dados.regioes.map((r) => r.realizado))), x + 200, y);
  ctx.fillStyle = gradiente;
  ctx.fillRect(x + 45, y - 10, 145, 10);
  ctx.fillStyle = '#bfdaef';
  ctx.fillText('Cinza ≤ 0 · Dourado indica seleção', x, (y += 25));
  if (pontos) {
    ctx.fillText('Círculos · valor ou nº de corretores', x, (y += 27));
    for (const r of responsaveis) {
      y += 24;
      ctx.fillStyle = r.cor;
      ctx.beginPath();
      ctx.arc(x + 6, y - 5, 6, 0, Math.PI * 2);
      ctx.fill();
      ctx.fillStyle = '#fff';
      ctx.fillText(r.nome, x + 22, y, 270);
    }
  }
  const fonte = dados.kpis.total?.fonte;
  ctx.font = '14px sans-serif';
  ctx.fillStyle = '#bfdaef';
  ctx.fillText(
    'Fonte: Produção Bradesco' +
      (fonte ? ' · ' + FONTE_CURTA[fonte] : '') +
      '    |    Malha municipal: IBGE',
    22,
    altura + 120,
  );
  return canvas;
}

export function exportar(
  map: MapaGL,
  dados: RegioesProducao,
  pontos: boolean,
  finalizar: (ok: boolean) => void,
) {
  // Ler o WebGL no próprio quadro evita preservar o buffer em todos os renders.
  let cancelado = false;
  function capturar() {
    try {
      compor(map, dados, pontos).toBlob((blob) => {
        if (cancelado) return;
        if (!blob) return finalizar(false);
        const url = URL.createObjectURL(blob);
        const link = document.createElement('a');
        link.href = url;
        link.download = nomePng(dados);
        link.click();
        URL.revokeObjectURL(url);
        finalizar(true);
      }, 'image/png');
    } catch {
      finalizar(false);
    }
  }
  map.once('render', capturar);
  map.triggerRepaint();
  return () => {
    cancelado = true;
    map.off('render', capturar);
  };
}
