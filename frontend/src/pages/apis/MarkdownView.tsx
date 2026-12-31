import { Fragment, useCallback, useEffect, useRef, useState, type MouseEvent, type ReactNode } from 'react';
import { IconCheck, IconCopy } from '../../components/Icons';
import { slugifyHeading } from './parseApiDocs';

interface MarkdownViewProps {
  markdown: string;
  onSelectModule?: (moduleSlug: string) => void;
  onNavigateAnchor?: (targetId: string) => void;
}

type Align = 'left' | 'right' | 'center' | undefined;

function isSafeHref(href: string): boolean {
  const trimmed = href.trim().toLowerCase();
  if (
    trimmed.startsWith('javascript:') ||
    trimmed.startsWith('data:') ||
    trimmed.startsWith('vbscript:')
  ) {
    return false;
  }
  return true;
}

function splitTableCells(row: string): string[] {
  let inner = row.trim();
  if (inner.startsWith('|')) {
    inner = inner.slice(1);
  }
  if (inner.endsWith('|')) {
    inner = inner.slice(0, -1);
  }

  const cells: string[] = [];
  let current = '';
  let inCode = false;

  for (let i = 0; i < inner.length; i += 1) {
    const ch = inner[i];
    if (ch === '`') {
      inCode = !inCode;
      current += ch;
      continue;
    }
    if (ch === '\\' && i + 1 < inner.length && inner[i + 1] === '|') {
      current += '|';
      i += 1;
      continue;
    }
    if (ch === '|' && !inCode) {
      cells.push(current.trim());
      current = '';
      continue;
    }
    current += ch;
  }
  cells.push(current.trim());
  return cells;
}

function isTableSeparatorRow(line: string): boolean {
  const trimmed = line.trim();
  if (!trimmed.includes('|') || !trimmed.includes('-')) {
    return false;
  }
  const cells = splitTableCells(trimmed);
  return cells.length > 0 && cells.every((c) => /^:?-{2,}:?$/.test(c));
}

function parseTableAlignments(separatorLine: string): Align[] {
  return splitTableCells(separatorLine).map((cell) => {
    const left = cell.startsWith(':');
    const right = cell.endsWith(':');
    if (left && right) return 'center';
    if (right) return 'right';
    if (left) return 'left';
    return undefined;
  });
}

const INLINE_TOKEN_RE =
  /(`[^`]+`)|(\[(?:`[^`]+`|[^\]]+)\]\([^)]+\))|(\*\*[^*]+\*\*)|(\*[^*\n]+\*)/g;

function renderInline(
  text: string,
  onSelectModule?: (moduleSlug: string) => void,
  onNavigateAnchor?: (targetId: string) => void,
  keyPrefix = 'in',
): ReactNode[] {
  const nodes: ReactNode[] = [];
  let lastIndex = 0;
  let seq = 0;

  for (const match of text.matchAll(INLINE_TOKEN_RE)) {
    const idx = match.index ?? 0;
    if (idx > lastIndex) {
      nodes.push(text.slice(lastIndex, idx));
    }

    const token = match[0];
    const key = `${keyPrefix}-${seq}`;
    seq += 1;

    if (match[1]) {
      // `code`
      nodes.push(
        <code key={key} className="apis-inline-code">
          {token.slice(1, -1)}
        </code>,
      );
    } else if (match[2]) {
      // [label](href)
      const closeBracket = token.lastIndexOf('](');
      const rawLabel = token.slice(1, closeBracket);
      const rawHref = token.slice(closeBracket + 2, -1).trim();

      if (!isSafeHref(rawHref)) {
        nodes.push(<span key={key}>{rawLabel}</span>);
      } else {
        const mdModuleMatch = /^(?:\.\/)?([a-zA-Z0-9_-]+)\.md$/i.exec(rawHref);
        const isExternal = /^https?:\/\//i.test(rawHref);
        const isInternalHash = rawHref.startsWith('#');

        const resolvedHref = mdModuleMatch?.[1]
          ? `/apis#/apis/${mdModuleMatch[1].toLowerCase()}`
          : rawHref;

        const handleLinkClick = (event: MouseEvent<HTMLAnchorElement>) => {
          if (mdModuleMatch?.[1] && onSelectModule) {
            event.preventDefault();
            onSelectModule(mdModuleMatch[1].toLowerCase());
            return;
          }
          if (isInternalHash) {
            const targetId = rawHref.slice(1);
            if (onNavigateAnchor) {
              event.preventDefault();
              onNavigateAnchor(targetId);
              return;
            }
            const targetEl = document.getElementById(targetId);
            if (targetEl) {
              event.preventDefault();
              if (typeof targetEl.scrollIntoView === 'function') {
                targetEl.scrollIntoView({ behavior: 'smooth', block: 'start' });
              }
            }
          }
        };

        nodes.push(
          <a
            key={key}
            href={resolvedHref}
            className="text-link"
            target={isExternal ? '_blank' : undefined}
            rel={isExternal ? 'noopener noreferrer' : undefined}
            onClick={handleLinkClick}
          >
            {renderInline(rawLabel, onSelectModule, onNavigateAnchor, `${key}-lbl`)}
          </a>,
        );
      }
    } else if (match[3]) {
      // **bold**
      nodes.push(
        <strong key={key}>
          {renderInline(token.slice(2, -2), onSelectModule, onNavigateAnchor, `${key}-b`)}
        </strong>,
      );
    } else if (match[4]) {
      // *italic*
      nodes.push(
        <em key={key}>
          {renderInline(token.slice(1, -1), onSelectModule, onNavigateAnchor, `${key}-i`)}
        </em>,
      );
    }

    lastIndex = idx + token.length;
  }

  if (lastIndex < text.length) {
    nodes.push(text.slice(lastIndex));
  }

  return nodes;
}

function CodeBlockWithCopy({ code, language }: { code: string; language: string }) {
  const [copied, setCopied] = useState(false);
  const timerRef = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (timerRef.current !== null) {
        window.clearTimeout(timerRef.current);
      }
    };
  }, []);

  const handleCopy = useCallback(async () => {
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(code);
      } else {
        const area = document.createElement('textarea');
        area.value = code;
        area.style.position = 'fixed';
        area.style.opacity = '0';
        document.body.appendChild(area);
        area.select();
        document.execCommand('copy');
        document.body.removeChild(area);
      }
      setCopied(true);
      if (timerRef.current !== null) {
        window.clearTimeout(timerRef.current);
      }
      timerRef.current = window.setTimeout(() => {
        setCopied(false);
      }, 1800);
    } catch {
      // Ignora silenciosamente se a área de transferência não estiver disponível
    }
  }, [code]);

  return (
    <div className="apis-code-block">
      <div className="apis-code-toolbar">
        <span className="apis-code-lang mono">{language || 'exemplo'}</span>
        <button
          type="button"
          className="btn btn-ghost btn-sm apis-copy-btn"
          onClick={handleCopy}
          aria-label={copied ? 'Exemplo copiado' : 'Copiar'}
        >
          {copied ? IconCheck : IconCopy}
          <span>{copied ? 'Copiado' : 'Copiar'}</span>
        </button>
      </div>
      <pre className="apis-pre">
        <code className="mono">{code}</code>
      </pre>
    </div>
  );
}

export function MarkdownView({ markdown, onSelectModule, onNavigateAnchor }: MarkdownViewProps) {
  if (!markdown.trim()) {
    return null;
  }

  const lines = markdown.replace(/\r\n/g, '\n').split('\n');
  const blocks: ReactNode[] = [];
  let i = 0;
  let blockKey = 0;

  while (i < lines.length) {
    const rawLine = lines[i] ?? '';
    const trimmed = rawLine.trim();

    if (!trimmed) {
      i += 1;
      continue;
    }

    // Bloco de código ```lang
    if (trimmed.startsWith('```')) {
      const language = trimmed.slice(3).trim();
      const codeLines: string[] = [];
      i += 1;
      while (i < lines.length && !(lines[i] ?? '').trim().startsWith('```')) {
        codeLines.push(lines[i] ?? '');
        i += 1;
      }
      if (i < lines.length) {
        i += 1; // fecha ```
      }
      blocks.push(
        <CodeBlockWithCopy
          key={`code-${blockKey++}`}
          code={codeLines.join('\n')}
          language={language}
        />,
      );
      continue;
    }

    // Títulos # .. ######
    const headingMatch = /^(#{1,6})\s+(.+)$/.exec(trimmed);
    if (headingMatch?.[1] && headingMatch[2]) {
      const level = headingMatch[1].length;
      const text = headingMatch[2].trim();
      const headingId = slugifyHeading(text);
      const children = renderInline(text, onSelectModule, onNavigateAnchor, `h-${blockKey}`);
      const key = `h-${blockKey++}`;

      if (level === 1) {
        blocks.push(
          <h2 key={key} id={headingId} className="apis-md-h2">
            {children}
          </h2>,
        );
      } else if (level === 2) {
        blocks.push(
          <h2 key={key} id={headingId} className="apis-md-h2">
            {children}
          </h2>,
        );
      } else if (level === 3) {
        blocks.push(
          <h3 key={key} id={headingId} className="apis-md-h3">
            {children}
          </h3>,
        );
      } else {
        blocks.push(
          <h4 key={key} id={headingId} className="apis-md-h4">
            {children}
          </h4>,
        );
      }
      i += 1;
      continue;
    }

    // Tabelas GFM
    if (
      trimmed.includes('|') &&
      i + 1 < lines.length &&
      isTableSeparatorRow(lines[i + 1] ?? '')
    ) {
      const headers = splitTableCells(trimmed);
      const alignments = parseTableAlignments(lines[i + 1] ?? '');
      i += 2;
      const rows: string[][] = [];
      while (i < lines.length) {
        const rowLine = (lines[i] ?? '').trim();
        if (!rowLine || !rowLine.includes('|')) {
          break;
        }
        rows.push(splitTableCells(rowLine));
        i += 1;
      }

      const key = `tbl-${blockKey++}`;
      blocks.push(
        <div key={key} className="table-wrap apis-md-table-wrap">
          <div className="table-scroll">
            <table className="data-table apis-md-table">
              <thead>
                <tr>
                  {headers.map((header, colIdx) => (
                    <th
                      key={`${key}-th-${colIdx}`}
                      scope="col"
                      style={alignments[colIdx] ? { textAlign: alignments[colIdx] } : undefined}
                    >
                      {renderInline(header, onSelectModule, onNavigateAnchor, `${key}-th-${colIdx}`)}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.map((cells, rowIdx) => (
                  <tr key={`${key}-tr-${rowIdx}`}>
                    {headers.map((_, colIdx) => (
                      <td
                        key={`${key}-td-${rowIdx}-${colIdx}`}
                        style={alignments[colIdx] ? { textAlign: alignments[colIdx] } : undefined}
                      >
                        {renderInline(
                          cells[colIdx] ?? '',
                          onSelectModule,
                          onNavigateAnchor,
                          `${key}-td-${rowIdx}-${colIdx}`,
                        )}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>,
      );
      continue;
    }

    // Citações > ...
    if (trimmed.startsWith('>')) {
      const quoteLines: string[] = [];
      while (i < lines.length && (lines[i] ?? '').trim().startsWith('>')) {
        quoteLines.push((lines[i] ?? '').trim().replace(/^>\s?/, ''));
        i += 1;
      }
      const key = `bq-${blockKey++}`;
      blocks.push(
        <blockquote key={key} className="apis-md-quote">
          {renderInline(quoteLines.join(' '), onSelectModule, onNavigateAnchor, key)}
        </blockquote>,
      );
      continue;
    }

    // Lista não ordenada (- ou *)
    if (/^[-*]\s+/.test(trimmed)) {
      const items: string[] = [];
      while (i < lines.length && /^[-*]\s+/.test((lines[i] ?? '').trim())) {
        items.push((lines[i] ?? '').trim().replace(/^[-*]\s+/, ''));
        i += 1;
      }
      const key = `ul-${blockKey++}`;
      blocks.push(
        <ul key={key} className="apis-md-list">
          {items.map((item, idx) => (
            <li key={`${key}-li-${idx}`}>
              {renderInline(item, onSelectModule, onNavigateAnchor, `${key}-li-${idx}`)}
            </li>
          ))}
        </ul>,
      );
      continue;
    }

    // Lista ordenada (1. ...)
    if (/^\d+\.\s+/.test(trimmed)) {
      const items: string[] = [];
      while (i < lines.length && /^\d+\.\s+/.test((lines[i] ?? '').trim())) {
        items.push((lines[i] ?? '').trim().replace(/^\d+\.\s+/, ''));
        i += 1;
      }
      const key = `ol-${blockKey++}`;
      blocks.push(
        <ol key={key} className="apis-md-list apis-md-list-ordered">
          {items.map((item, idx) => (
            <li key={`${key}-li-${idx}`}>
              {renderInline(item, onSelectModule, onNavigateAnchor, `${key}-li-${idx}`)}
            </li>
          ))}
        </ol>,
      );
      continue;
    }

    // Parágrafo comum (agrupa linhas consecutivas até bloco especial ou linha vazia)
    const paraLines: string[] = [];
    while (i < lines.length) {
      const nextRaw = lines[i] ?? '';
      const nextTrim = nextRaw.trim();
      if (
        !nextTrim ||
        nextTrim.startsWith('```') ||
        nextTrim.startsWith('#') ||
        nextTrim.startsWith('>') ||
        /^[-*]\s+/.test(nextTrim) ||
        /^\d+\.\s+/.test(nextTrim) ||
        (nextTrim.includes('|') &&
          i + 1 < lines.length &&
          isTableSeparatorRow(lines[i + 1] ?? ''))
      ) {
        break;
      }
      paraLines.push(nextTrim);
      i += 1;
    }

    const key = `p-${blockKey++}`;
    blocks.push(
      <p key={key} className="apis-md-p">
        {paraLines.map((line, idx) => (
          <Fragment key={`${key}-ln-${idx}`}>
            {idx > 0 ? ' ' : null}
            {renderInline(line, onSelectModule, onNavigateAnchor, `${key}-ln-${idx}`)}
          </Fragment>
        ))}
      </p>,
    );
  }

  return <div className="apis-markdown">{blocks}</div>;
}
