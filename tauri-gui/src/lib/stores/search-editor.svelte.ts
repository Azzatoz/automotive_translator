import { saveDictionaryEntry, searchApkStrings, searchDictionary, searchSimilar } from "../commands";
import type { ApkSearchHit, DictionarySearchHit, SimilarHit } from "../types";
import { project, selectModule } from "./project-session.svelte";
import { appendLog, setStatusText } from "./runtime.svelte";

export const search = $state({
  mode: "apk" as "apk" | "dictionary" | "similar",
  query: "",
  caseSensitive: false,
  track: "all",
  similarTrack: "en" as "en" | "zh-CN",
  field: "all",
  placeholdersOnly: false,
  loading: false,
  apkHits: [] as ApkSearchHit[],
  dictHits: [] as DictionarySearchHit[],
  similarHits: [] as SimilarHit[],
  dictEdits: {} as Record<string, string>,
});

export function setSearchMode(mode: "apk" | "dictionary" | "similar") {
  search.mode = mode;
}

export function setSearchQuery(value: string) {
  search.query = value;
}

export function setSearchCaseSensitive(value: boolean) {
  search.caseSensitive = value;
}

export function setSearchTrack(value: string) {
  search.track = value;
}

export function setSimilarTrack(value: "en" | "zh-CN") {
  search.similarTrack = value;
}

export function setSearchField(value: string) {
  search.field = value;
}

export function setSearchPlaceholdersOnly(value: boolean) {
  search.placeholdersOnly = value;
}

function dictEditKey(track: string, source: string) {
  return `${track}\u0000${source}`;
}

export function dictDisplayRu(hit: DictionarySearchHit) {
  return search.dictEdits[dictEditKey(hit.track, hit.source)] ?? hit.ru;
}

export function onDictEdit(track: string, source: string, value: string) {
  search.dictEdits = { ...search.dictEdits, [dictEditKey(track, source)]: value };
}

export async function runSearch() {
  const q = search.query.trim();
  if (!q) return;
  search.loading = true;
  try {
    if (search.mode === "apk") {
      if (!project.projectRoot) {
        setStatusText("Выберите папку проекта");
        return;
      }
      const data = await searchApkStrings(project.projectRoot, q, search.caseSensitive);
      search.apkHits = data.hits ?? [];
      search.dictHits = [];
      search.similarHits = [];
      setStatusText(`APK: ${search.apkHits.length} совпадений`);
    } else if (search.mode === "similar") {
      const data = await searchSimilar(q, search.similarTrack);
      search.similarHits = data.hits ?? [];
      search.apkHits = [];
      search.dictHits = [];
      setStatusText(`похожие: ${search.similarHits.length}`);
    } else {
      const data = await searchDictionary(project.projectRoot || undefined, q, {
        track: search.track,
        field: search.field,
        placeholdersOnly: search.placeholdersOnly,
      });
      search.dictHits = data.hits ?? [];
      search.apkHits = [];
      search.similarHits = [];
      search.dictEdits = {};
      setStatusText(`словарь: ${search.dictHits.length} совпадений`);
    }
  } catch (e) {
    appendLog(String(e), "stderr");
    setStatusText("Ошибка поиска");
  } finally {
    search.loading = false;
  }
}

export async function saveDictHit(hit: DictionarySearchHit) {
  const ru = dictDisplayRu(hit);
  try {
    await saveDictionaryEntry(hit.track, hit.source, ru);
    setStatusText("словарь: сохранено");
    await runSearch();
  } catch (e) {
    appendLog(String(e), "stderr");
    setStatusText("Ошибка сохранения в словарь");
  }
}

export function jumpToModule(moduleName: string, openTranslate: () => void) {
  selectModule(moduleName);
  openTranslate();
}
