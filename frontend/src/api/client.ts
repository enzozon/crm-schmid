import type { components } from './schema';

// tipos gerados de backend/openapi.json (pnpm gen:api)
export type HealthResponse = components['schemas']['HealthOut'];

export async function getHealth(): Promise<HealthResponse> {
  const response = await fetch('/api/health');

  if (!response.ok) {
    throw new Error(`Falha ao consultar API: HTTP ${response.status}`);
  }

  const data: unknown = await response.json();

  if (
    typeof data !== 'object' ||
    data === null ||
    !('status' in data) ||
    typeof data.status !== 'string'
  ) {
    throw new Error('Resposta inválida do endpoint /api/health');
  }

  return { status: data.status };
}
