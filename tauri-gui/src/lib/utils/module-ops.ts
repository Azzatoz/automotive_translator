/** Время последней сборки / push из stats модуля (как module_ops_tooltip в PyQt). */

export function moduleOpsTooltip(
  stats: Record<string, number | string> | undefined | null,
): string {
  if (!stats) return "";
  const parts: string[] = [];
  const build = stats.last_build_fmt;
  const push = stats.last_push_fmt;
  if (typeof build === "string" && build) parts.push(`Сборка: ${build}`);
  if (typeof push === "string" && push) parts.push(`Push: ${push}`);
  return parts.join(" · ");
}

export function parseApkOpLabel(
  label: string,
): { op: "build" | "push"; display: string } | null {
  if (label.startsWith("apk build ")) {
    return { op: "build", display: label.slice("apk build ".length).trim() };
  }
  if (label.startsWith("apk push ")) {
    return { op: "push", display: label.slice("apk push ".length).trim() };
  }
  return null;
}
