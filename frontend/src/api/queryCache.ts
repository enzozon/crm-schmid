/**
 * Cache de consultas estritamente em memória (regra 19 — spec 010).
 * Nunca persiste em localStorage/sessionStorage e é limpo em logout, 401 e troca de identidade.
 */

const cacheStore = new Map<string, unknown>();
const clearListeners = new Set<() => void>();
let cacheGeneration = 0;

export function getCachedQuery<T>(key: string): T | undefined {
  if (!cacheStore.has(key)) {
    return undefined;
  }
  return cacheStore.get(key) as T;
}

export function setCachedQuery<T>(key: string, value: T): void {
  cacheStore.set(key, value);
}

export function deleteCachedQuery(key: string): void {
  cacheStore.delete(key);
}

export function getQueryCacheSize(): number {
  return cacheStore.size;
}

export function getQueryCacheGeneration(): number {
  return cacheGeneration;
}

export function clearQueryCache(): void {
  cacheStore.clear();
  cacheGeneration += 1;
  for (const listener of clearListeners) {
    listener();
  }
}

export function subscribeQueryCacheClear(listener: () => void): () => void {
  clearListeners.add(listener);
  return () => {
    clearListeners.delete(listener);
  };
}
