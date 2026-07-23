export const DEFAULT_PAGE_SIZE = 100;
export const PAGE_SIZE_OPTIONS = [50, 100, 200, 500] as const;

export function totalPages(total: number, pageSize: number): number {
  if (total <= 0) return 1;
  return Math.max(1, Math.ceil(total / pageSize));
}

export function clampPage(page: number, total: number, pageSize: number): number {
  return Math.min(Math.max(1, page), totalPages(total, pageSize));
}

export function slicePage<T>(items: readonly T[], page: number, pageSize: number): T[] {
  if (!items.length) return [];
  const safePage = clampPage(page, items.length, pageSize);
  const start = (safePage - 1) * pageSize;
  return items.slice(start, start + pageSize);
}

export function pageRangeLabel(
  page: number,
  pageSize: number,
  total: number,
): string {
  if (total <= 0) return "0 записей";
  const safePage = clampPage(page, total, pageSize);
  const from = (safePage - 1) * pageSize + 1;
  const to = Math.min(safePage * pageSize, total);
  return `${from}–${to} из ${total}`;
}
