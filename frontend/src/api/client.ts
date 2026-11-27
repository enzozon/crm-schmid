// trocar por tipos de schema.d.ts quando backend/openapi.json existir
export interface HealthResponse {
  status: string;
}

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
