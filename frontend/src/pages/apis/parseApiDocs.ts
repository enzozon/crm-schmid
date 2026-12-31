export type HttpMethod = 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';

export interface ParsedApiRoute {
  method: HttpMethod;
  path: string;
  slug: string;
  elementId: string;
  anchorHref: string;
  summaryLine: string;
  bodyMarkdown: string;
  searchBlob: string;
}

export interface ParsedApiModule {
  slug: string;
  fileName: string;
  title: string;
  summary: string;
  isOverview: boolean;
  introMarkdown: string;
  routes: ParsedApiRoute[];
  outroMarkdown: string;
  searchBlob: string;
}

const MODULE_ORDER: readonly string[] = [
  'readme',
  'auth',
  'usuarios',
  'corretores',
  'base-corretores',
  'producao',
  'portal',
  'painel',
  'auditoria',
  'cadastros',
  'publico',
  'health',
];

const ROUTE_HEADING_RE = /^###\s+(GET|POST|PUT|PATCH|DELETE)\s+(\/\S*)\s*$/i;
const H2_HEADING_RE = /^##\s+/;

export function normalizeSearchText(text: string): string {
  return text
    .toLowerCase()
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '');
}

export function slugifyHeading(text: string): string {
  return text
    .trim()
    .replace(/`/g, '')
    .toLowerCase()
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .replace(/[^a-z0-9_-]+/g, '-')
    .replace(/-+/g, '-')
    .replace(/^-|-$/g, '');
}

export function buildRouteSlug(method: string, path: string): string {
  const cleanPath = path
    .replace(/^\/+/, '')
    .replace(/[{}]/g, '')
    .replace(/[^a-zA-Z0-9_-]+/g, '-')
    .replace(/-+/g, '-')
    .replace(/^-|-$/g, '')
    .toLowerCase();
  return `${method.toLowerCase()}-${cleanPath || 'raiz'}`;
}

function extractRawString(entry: unknown): string {
  if (typeof entry === 'string') {
    return entry;
  }
  if (
    typeof entry === 'object' &&
    entry !== null &&
    'default' in entry &&
    typeof (entry as { default: unknown }).default === 'string'
  ) {
    return (entry as { default: string }).default;
  }
  return '';
}

function extractFirstParagraph(lines: string[]): string {
  for (const raw of lines) {
    const trimmed = raw.trim();
    if (
      !trimmed ||
      trimmed.startsWith('#') ||
      trimmed.startsWith('```') ||
      trimmed.startsWith('**') ||
      trimmed.startsWith('- ') ||
      trimmed.startsWith('|') ||
      trimmed.startsWith('>')
    ) {
      continue;
    }
    return trimmed;
  }
  return '';
}

export function parseSingleApiMarkdown(filePath: string, rawContent: string): ParsedApiModule {
  const fileName = filePath.split('/').pop() ?? filePath;
  const baseName = fileName.replace(/\.md$/i, '');
  const isOverview = baseName.toLowerCase() === 'readme';
  const slug = baseName.toLowerCase();

  const lines = rawContent.replace(/\r\n/g, '\n').split('\n');
  let title = baseName;
  let summary = '';
  let contentStartIdx = 0;

  // Extrai # Título e > resumo: ... do cabeçalho do arquivo
  for (let i = 0; i < Math.min(lines.length, 8); i += 1) {
    const line = lines[i]?.trim() ?? '';
    if (!line) {
      continue;
    }
    if (line.startsWith('# ') && title === baseName) {
      title = line.slice(2).trim();
      contentStartIdx = i + 1;
      continue;
    }
    const resumoMatch = /^>\s*\*?\*?resumo\*?\*?:\s*(.+)$/i.exec(line);
    if (resumoMatch?.[1]) {
      summary = resumoMatch[1].trim();
      contentStartIdx = i + 1;
      continue;
    }
    break;
  }

  const bodyLines = lines.slice(contentStartIdx);

  const introLines: string[] = [];
  const outroLines: string[] = [];
  const routes: ParsedApiRoute[] = [];
  const routeSlugCounts = new Map<string, number>();

  let state: 'intro' | 'route' | 'outro' = 'intro';
  let currentMethod: HttpMethod | null = null;
  let currentPath = '';
  let currentRouteLines: string[] = [];

  const flushRoute = () => {
    if (!currentMethod || !currentPath) {
      return;
    }
    const baseSlug = buildRouteSlug(currentMethod, currentPath);
    const count = (routeSlugCounts.get(baseSlug) ?? 0) + 1;
    routeSlugCounts.set(baseSlug, count);
    const routeSlug = count === 1 ? baseSlug : `${baseSlug}--${count}`;
    const bodyMarkdown = currentRouteLines.join('\n').trim();
    const summaryLine = extractFirstParagraph(currentRouteLines);
    const elementId = `rota-${slug}-${routeSlug}`;
    const anchorHref = `/apis#/apis/${slug}/${routeSlug}`;
    const apiPrefixedPath = currentPath.startsWith('/api/') ? currentPath : `/api${currentPath}`;
    const searchBlob = normalizeSearchText(
      `${currentMethod} ${currentPath} ${apiPrefixedPath} ${bodyMarkdown}`,
    );

    routes.push({
      method: currentMethod,
      path: currentPath,
      slug: routeSlug,
      elementId,
      anchorHref,
      summaryLine,
      bodyMarkdown,
      searchBlob,
    });

    currentMethod = null;
    currentPath = '';
    currentRouteLines = [];
  };

  for (const line of bodyLines) {
    const routeMatch = ROUTE_HEADING_RE.exec(line.trim());
    if (routeMatch?.[1] && routeMatch[2]) {
      if (state === 'route') {
        flushRoute();
      }
      state = 'route';
      currentMethod = routeMatch[1].toUpperCase() as HttpMethod;
      currentPath = routeMatch[2];
      currentRouteLines = [];
      continue;
    }

    if (state === 'route' && H2_HEADING_RE.test(line.trim())) {
      flushRoute();
      state = 'outro';
      outroLines.push(line);
      continue;
    }

    if (state === 'intro') {
      introLines.push(line);
    } else if (state === 'route') {
      currentRouteLines.push(line);
    } else {
      outroLines.push(line);
    }
  }

  if (state === 'route') {
    flushRoute();
  }

  const introMarkdown = introLines.join('\n').trim();
  const outroMarkdown = outroLines.join('\n').trim();
  const searchBlob = normalizeSearchText(
    `${title} ${summary} ${slug} ${introMarkdown} ${outroMarkdown}`,
  );

  return {
    slug,
    fileName,
    title,
    summary,
    isOverview,
    introMarkdown,
    routes,
    outroMarkdown,
    searchBlob,
  };
}

export function parseApiDocsMap(globMap: Record<string, unknown>): ParsedApiModule[] {
  const modules: ParsedApiModule[] = [];
  for (const [filePath, entry] of Object.entries(globMap)) {
    const content = extractRawString(entry);
    if (!content.trim()) {
      continue;
    }
    modules.push(parseSingleApiMarkdown(filePath, content));
  }

  modules.sort((a, b) => {
    const idxA = MODULE_ORDER.indexOf(a.slug);
    const idxB = MODULE_ORDER.indexOf(b.slug);
    if (idxA !== -1 && idxB !== -1) {
      return idxA - idxB;
    }
    if (idxA !== -1) return -1;
    if (idxB !== -1) return 1;
    return a.title.localeCompare(b.title, 'pt-BR');
  });

  return modules;
}

export interface FilteredApiModule {
  module: ParsedApiModule;
  matchingRoutes: ParsedApiRoute[];
  moduleTextMatched: boolean;
}

export function filterApiModules(
  modules: ParsedApiModule[],
  rawQuery: string,
): FilteredApiModule[] {
  const trimmed = rawQuery.trim();
  if (!trimmed) {
    return modules.map((module) => ({
      module,
      matchingRoutes: module.routes,
      moduleTextMatched: true,
    }));
  }

  const tokens = normalizeSearchText(trimmed)
    .split(/\s+/)
    .filter((t) => t.length > 0);

  const results: FilteredApiModule[] = [];

  for (const module of modules) {
    const matchingRoutes = module.routes.filter((route) =>
      tokens.every((token) => route.searchBlob.includes(token)),
    );
    const moduleTextMatched = tokens.every((token) => module.searchBlob.includes(token));

    if (matchingRoutes.length > 0 || moduleTextMatched) {
      results.push({
        module,
        matchingRoutes: matchingRoutes.length > 0 ? matchingRoutes : module.routes,
        moduleTextMatched,
      });
    }
  }

  return results;
}

export interface ParsedApisAnchor {
  moduleSlug: string | null;
  routeSlug: string | null;
}

export interface MarkdownSection {
  id: string;
  title: string;
  markdown: string;
  headingIds: string[];
}

export function extractMarkdownHeadingIds(markdown: string): string[] {
  const ids: string[] = [];
  let inCode = false;
  for (const rawLine of markdown.replace(/\r\n/g, '\n').split('\n')) {
    const trimmed = rawLine.trim();
    if (trimmed.startsWith('```')) {
      inCode = !inCode;
      continue;
    }
    if (inCode) {
      continue;
    }
    const match = /^#{1,6}\s+(.+)$/.exec(trimmed);
    if (match?.[1]) {
      ids.push(slugifyHeading(match[1]));
    }
  }
  return ids;
}

export function splitMarkdownSections(
  markdown: string,
  fallbackTitle = 'Modelos e regras',
): MarkdownSection[] {
  const trimmedAll = markdown.trim();
  if (!trimmedAll) {
    return [];
  }

  const lines = trimmedAll.replace(/\r\n/g, '\n').split('\n');
  const sections: MarkdownSection[] = [];
  let currentTitle: string | null = null;
  let currentLines: string[] = [];
  let inCode = false;

  const flush = () => {
    const body = currentLines.join('\n').trim();
    if (!body && !currentTitle) {
      return;
    }
    const title = currentTitle ?? fallbackTitle;
    const id = slugifyHeading(title) || `secao-${sections.length + 1}`;
    sections.push({
      id,
      title,
      markdown: body,
      headingIds: [id, ...extractMarkdownHeadingIds(body)],
    });
  };

  for (const rawLine of lines) {
    const trimmed = rawLine.trim();
    if (trimmed.startsWith('```')) {
      inCode = !inCode;
      currentLines.push(rawLine);
      continue;
    }
    if (!inCode && H2_HEADING_RE.test(trimmed)) {
      flush();
      currentTitle = trimmed.replace(/^##\s+/, '').trim();
      currentLines = [];
      continue;
    }
    currentLines.push(rawLine);
  }
  flush();

  return sections;
}

export function parseApisAnchor(pathname: string, hash: string): ParsedApisAnchor {
  const cleanHash = hash.startsWith('#') ? hash.slice(1) : hash;

  // Padrão principal: #/apis/<modulo>/<rota> ou #/apis/<modulo>
  if (cleanHash.startsWith('/apis/')) {
    const rest = cleanHash.slice('/apis/'.length);
    const [mod, route] = rest.split('/');
    return {
      moduleSlug: mod ? decodeURIComponent(mod).toLowerCase() : null,
      routeSlug: route ? decodeURIComponent(route).toLowerCase() : null,
    };
  }

  // Também aceita pathname /apis/<modulo>/<rota> caso acessado direto
  if (pathname.startsWith('/apis/')) {
    const rest = pathname.slice('/apis/'.length).replace(/\/+$/, '');
    if (rest) {
      const [mod, route] = rest.split('/');
      return {
        moduleSlug: mod ? decodeURIComponent(mod).toLowerCase() : null,
        routeSlug: route
          ? decodeURIComponent(route).toLowerCase()
          : cleanHash
            ? decodeURIComponent(cleanHash).toLowerCase()
            : null,
      };
    }
  }

  if (cleanHash && cleanHash.includes('/')) {
    const [mod, route] = cleanHash.split('/');
    return {
      moduleSlug: mod ? decodeURIComponent(mod).toLowerCase() : null,
      routeSlug: route ? decodeURIComponent(route).toLowerCase() : null,
    };
  }

  return { moduleSlug: null, routeSlug: null };
}
