export interface OpenApiSchemaObject {
  $ref?: string;
  title?: string;
  type?: string | string[];
  format?: string;
  description?: string;
  default?: unknown;
  const?: unknown;
  enum?: unknown[];
  anyOf?: OpenApiSchemaObject[];
  oneOf?: OpenApiSchemaObject[];
  allOf?: OpenApiSchemaObject[];
  items?: OpenApiSchemaObject;
  properties?: Record<string, OpenApiSchemaObject>;
  required?: string[];
  additionalProperties?: boolean | OpenApiSchemaObject;
  minLength?: number;
  maxLength?: number;
  minimum?: number;
  maximum?: number;
}

export interface OpenApiParameter {
  name: string;
  in: 'path' | 'query' | 'header' | 'cookie' | string;
  required?: boolean;
  description?: string;
  schema?: OpenApiSchemaObject;
}

export interface OpenApiMediaType {
  schema?: OpenApiSchemaObject;
}

export interface OpenApiRequestBody {
  required?: boolean;
  description?: string;
  content?: Record<string, OpenApiMediaType>;
}

export interface OpenApiResponse {
  description?: string;
  content?: Record<string, OpenApiMediaType>;
}

export interface OpenApiOperation {
  tags?: string[];
  summary?: string;
  description?: string;
  operationId?: string;
  parameters?: OpenApiParameter[];
  requestBody?: OpenApiRequestBody;
  responses?: Record<string, OpenApiResponse>;
}

export interface OpenApiDocument {
  openapi?: string;
  info?: { title?: string; version?: string };
  paths?: Record<string, Record<string, OpenApiOperation>>;
  components?: {
    schemas?: Record<string, OpenApiSchemaObject>;
  };
}

export interface SchemaFieldRow {
  name: string;
  type: string;
  required: boolean;
  description?: string;
  location?: 'path' | 'query';
}

export interface SchemaSection {
  title: string;
  schemaName?: string;
  contentType?: string;
  statusCode?: string;
  fields: SchemaFieldRow[];
  emptyNote?: string;
}

export interface RouteSchemaInfo {
  method: string;
  path: string;
  summary?: string;
  sections: SchemaSection[];
  totalFields: number;
}

function refName(ref: string): string {
  const prefix = '#/components/schemas/';
  return ref.startsWith(prefix) ? ref.slice(prefix.length) : ref;
}

function resolveRef(
  doc: OpenApiDocument,
  schema: OpenApiSchemaObject | undefined,
): { resolved: OpenApiSchemaObject | undefined; name?: string } {
  if (!schema) {
    return { resolved: undefined };
  }
  if (!schema.$ref) {
    return { resolved: schema, name: schema.title };
  }
  const name = refName(schema.$ref);
  const target = doc.components?.schemas?.[name];
  return { resolved: target, name };
}

export function formatSchemaType(
  doc: OpenApiDocument,
  schema: OpenApiSchemaObject | undefined,
  depth = 0,
): string {
  if (!schema || depth > 5) {
    return 'qualquer';
  }
  if (schema.$ref) {
    return refName(schema.$ref);
  }
  if (schema.const !== undefined) {
    return JSON.stringify(schema.const);
  }
  if (Array.isArray(schema.enum) && schema.enum.length > 0) {
    return schema.enum.map((v) => JSON.stringify(v)).join(' | ');
  }
  const union = schema.anyOf ?? schema.oneOf;
  if (Array.isArray(union) && union.length > 0) {
    const parts = union.map((branch) => formatSchemaType(doc, branch, depth + 1));
    return Array.from(new Set(parts)).join(' | ');
  }
  if (Array.isArray(schema.allOf) && schema.allOf.length > 0) {
    return schema.allOf.map((branch) => formatSchemaType(doc, branch, depth + 1)).join(' & ');
  }
  if (Array.isArray(schema.type)) {
    return schema.type.join(' | ');
  }
  if (schema.type === 'array') {
    const itemType = formatSchemaType(doc, schema.items, depth + 1);
    const needsParens = itemType.includes(' | ') || itemType.includes(' & ');
    return needsParens ? `(${itemType})[]` : `${itemType}[]`;
  }
  if (schema.type === 'object') {
    if (schema.additionalProperties && typeof schema.additionalProperties === 'object') {
      const valType = formatSchemaType(doc, schema.additionalProperties, depth + 1);
      return `Record<string, ${valType}>`;
    }
    return schema.title ?? 'objeto';
  }
  if (schema.type) {
    if (schema.format) {
      return `${schema.type} (${schema.format})`;
    }
    return schema.type;
  }
  return 'qualquer';
}

function extractFieldsFromSchema(
  doc: OpenApiDocument,
  rawSchema: OpenApiSchemaObject | undefined,
  visited = new Set<string>(),
  prefix = '',
): SchemaFieldRow[] {
  if (!rawSchema) {
    return [];
  }

  let schema = rawSchema;
  if (rawSchema.$ref) {
    const name = refName(rawSchema.$ref);
    if (visited.has(name)) {
      return [];
    }
    visited = new Set(visited);
    visited.add(name);
    const target = doc.components?.schemas?.[name];
    if (!target) {
      return [];
    }
    schema = target;
  }

  // Se o schema de topo for um array de objetos, extrai os campos do item com prefixo [].
  if (schema.type === 'array' && schema.items) {
    const itemFields = extractFieldsFromSchema(
      doc,
      schema.items,
      visited,
      prefix ? `${prefix}[]` : '[]',
    );
    if (itemFields.length > 0) {
      return itemFields;
    }
    return [
      {
        name: prefix || '[]',
        type: formatSchemaType(doc, schema),
        required: true,
        description: schema.description,
      },
    ];
  }

  const props = schema.properties;
  if (!props || Object.keys(props).length === 0) {
    const union = schema.anyOf ?? schema.oneOf;
    if (Array.isArray(union)) {
      const nonNull = union.filter((b) => b.type !== 'null');
      if (nonNull.length === 1 && nonNull[0]) {
        return extractFieldsFromSchema(doc, nonNull[0], visited, prefix);
      }
    }
    return [];
  }

  const requiredSet = new Set(schema.required ?? []);
  const rows: SchemaFieldRow[] = [];

  for (const [propName, propSchema] of Object.entries(props)) {
    const fullName = prefix ? `${prefix}.${propName}` : propName;
    const isRequired = requiredSet.has(propName);
    const typeLabel = formatSchemaType(doc, propSchema);
    rows.push({
      name: fullName,
      type: typeLabel,
      required: isRequired,
      description: propSchema.description,
    });

    // Expande um nível de objetos/listas aninhadas para facilitar leitura do contrato.
    if (!prefix.includes('.')) {
      let nestedTarget: OpenApiSchemaObject | undefined;
      let nestedPrefix = fullName;

      if (propSchema.$ref) {
        nestedTarget = propSchema;
      } else if (propSchema.type === 'array' && propSchema.items) {
        nestedTarget = propSchema.items;
        nestedPrefix = `${fullName}[]`;
      } else {
        const union = propSchema.anyOf ?? propSchema.oneOf;
        const refBranch = union?.find((b) => b.$ref || (b.type === 'array' && b.items));
        if (refBranch?.$ref) {
          nestedTarget = refBranch;
        } else if (refBranch?.type === 'array' && refBranch.items) {
          nestedTarget = refBranch.items;
          nestedPrefix = `${fullName}[]`;
        }
      }

      if (nestedTarget) {
        const { resolved } = resolveRef(doc, nestedTarget);
        if (resolved?.properties && Object.keys(resolved.properties).length > 0) {
          const childRows = extractFieldsFromSchema(doc, nestedTarget, visited, nestedPrefix);
          rows.push(...childRows);
        }
      }
    }
  }

  return rows;
}

export function getRouteSchemaInfo(
  doc: OpenApiDocument,
  method: string,
  rawPath: string,
): RouteSchemaInfo | null {
  const paths = doc.paths;
  if (!paths) {
    return null;
  }

  const normalizedPath =
    paths[rawPath] !== undefined
      ? rawPath
      : rawPath.startsWith('/api/') && paths[rawPath.slice(4)] !== undefined
        ? rawPath.slice(4)
        : rawPath;

  const pathItem = paths[normalizedPath];
  const op = pathItem?.[method.toLowerCase()];
  if (!op) {
    return null;
  }

  const sections: SchemaSection[] = [];

  if (Array.isArray(op.parameters) && op.parameters.length > 0) {
    const paramFields: SchemaFieldRow[] = op.parameters.map((param) => ({
      name: param.name,
      type: formatSchemaType(doc, param.schema),
      required: Boolean(param.required || param.in === 'path'),
      description: param.description ?? param.schema?.description,
      location: param.in === 'path' ? 'path' : 'query',
    }));
    sections.push({
      title: 'Parâmetros',
      fields: paramFields,
    });
  }

  if (op.requestBody?.content) {
    for (const [contentType, media] of Object.entries(op.requestBody.content)) {
      const { name } = resolveRef(doc, media.schema);
      const fields = extractFieldsFromSchema(doc, media.schema);
      sections.push({
        title: 'Corpo da requisição',
        schemaName: name ?? (media.schema ? formatSchemaType(doc, media.schema) : undefined),
        contentType,
        fields,
        emptyNote:
          fields.length === 0 && media.schema
            ? `Tipo: ${formatSchemaType(doc, media.schema)}`
            : undefined,
      });
    }
  }

  if (op.responses) {
    const entries = Object.entries(op.responses).sort(([a], [b]) => a.localeCompare(b));
    for (const [code, resp] of entries) {
      // Ignora o schema padrão HTTPValidationError de 422 quando já existem respostas 2xx documentadas,
      // mantendo os códigos 2xx completos e respostas sem corpo explícitas.
      if (code === '422' && entries.some(([c]) => c.startsWith('2'))) {
        continue;
      }
      const contents = resp.content ? Object.entries(resp.content) : [];
      if (contents.length === 0) {
        if (code.startsWith('2')) {
          sections.push({
            title: `Resposta ${code}`,
            statusCode: code,
            fields: [],
            emptyNote: resp.description ? `Sem corpo (${resp.description})` : 'Sem corpo',
          });
        }
        continue;
      }

      for (const [contentType, media] of contents) {
        const { name } = resolveRef(doc, media.schema);
        const fields = extractFieldsFromSchema(doc, media.schema);
        sections.push({
          title: `Resposta ${code}`,
          statusCode: code,
          schemaName: name ?? (media.schema ? formatSchemaType(doc, media.schema) : undefined),
          contentType,
          fields,
          emptyNote:
            fields.length === 0
              ? media.schema
                ? `Tipo: ${formatSchemaType(doc, media.schema)}`
                : `Conteúdo: ${contentType}`
              : undefined,
        });
      }
    }
  }

  const totalFields = sections.reduce((acc, s) => acc + s.fields.length, 0);

  return {
    method: method.toUpperCase(),
    path: normalizedPath,
    summary: op.summary,
    sections,
    totalFields,
  };
}
