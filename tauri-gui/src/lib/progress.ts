export type ProgPayload = {
  kind?: string;
  pct?: number;
  message?: string;
  module?: string;
  [key: string]: unknown;
};

export function parseProgLine(line: string): ProgPayload | null {
  const trimmed = line.trim();
  if (!trimmed.startsWith("[prog]")) return null;
  try {
    return JSON.parse(trimmed.slice("[prog]".length).trim()) as ProgPayload;
  } catch {
    return null;
  }
}

export function progStatusText(payload: ProgPayload): string {
  if (payload.kind === "done") return "fill завершён";
  if (payload.kind === "module_done" && payload.module)
    return `модуль: ${payload.module}`;
  if (typeof payload.pct === "number") return `${payload.pct}%`;
  if (payload.message) return String(payload.message);
  return payload.kind ?? "…";
}
