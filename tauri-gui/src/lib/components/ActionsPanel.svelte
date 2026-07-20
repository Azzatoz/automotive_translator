<script lang="ts">
  import type { LayoutMode } from "../commands";
  import type { ModuleRow } from "../types";

  interface Props {
    projectRoot: string;
    busy: boolean;
    selectedMod: ModuleRow | null;
    checkedSrcCount: number;
    signedApkHint: string | null;
    layoutMode: LayoutMode;
    layoutScope: "project" | "module";
    layoutDryRun: boolean;
    layoutKeyPrefix: string;
    signProfile: string;
    customPk8: string;
    customX509: string;
    onCustomPk8Input: (value: string) => void;
    onCustomX509Input: (value: string) => void;
    removeSrcAfterBuild: boolean;
    pushPackage: string;
    onLayoutModeChange: (v: import("../commands").LayoutMode) => void;
    onLayoutScopeChange: (v: "project" | "module") => void;
    onLayoutDryRunChange: (v: boolean) => void;
    onLayoutKeyPrefixChange: (v: string) => void;
    onSignProfileChange: (v: string) => void;
    onRemoveSrcAfterBuildChange: (v: boolean) => void;
    onPushPackageChange: (v: string) => void;
    onRunLayout: () => void;
    onLayoutReportScan: () => void;
    onRunFullPass: () => void;
    onRunSetupTools: () => void;
    onCheckToolchain: () => void;
    onRunDecompile: () => void;
    onRunDecompileAll: () => void;
    onRunDecompileOtherApk: () => void;
    onPickCustomKey: (kind: "pk8" | "x509") => void;
    onRunBuild: () => void;
    onRunBuildAndPush: () => void;
    onRunBuildAll: () => void;
    onRunBuildFolder: () => void;
    onFillPackageFromModule: () => void;
    onRunPushApk: () => void;
    onRunPushAll: () => void;
    onRunPushApkFile: () => void;
    onOpenSearchModal: (mode: "dictionary") => void;
    onRunSortLibraries: () => void;
    onRunAuditLibrary: () => void;
    onRunFixDateFormats: () => void;
  }

  let {
    projectRoot,
    busy,
    selectedMod,
    checkedSrcCount,
    signedApkHint,
    layoutMode,
    layoutScope,
    layoutDryRun,
    layoutKeyPrefix,
    signProfile,
    onLayoutModeChange,
    onLayoutScopeChange,
    onLayoutDryRunChange,
    onLayoutKeyPrefixChange,
    onSignProfileChange,
    customPk8,
    customX509,
    onCustomPk8Input,
    onCustomX509Input,
    removeSrcAfterBuild,
    pushPackage,
    onRemoveSrcAfterBuildChange,
    onPushPackageChange,
    onRunLayout,
    onLayoutReportScan,
    onRunFullPass,
    onRunSetupTools,
    onCheckToolchain,
    onRunDecompile,
    onRunDecompileAll,
    onRunDecompileOtherApk,
    onPickCustomKey,
    onRunBuild,
    onRunBuildAndPush,
    onRunBuildAll,
    onRunBuildFolder,
    onFillPackageFromModule,
    onRunPushApk,
    onRunPushAll,
    onRunPushApkFile,
    onOpenSearchModal,
    onRunSortLibraries,
    onRunAuditLibrary,
    onRunFixDateFormats,
  }: Props = $props();
  const canApkTarget = $derived(checkedSrcCount > 0 || selectedMod?.kind === "src");
  const targetLabel = $derived(checkedSrcCount > 0 ? ` (${checkedSrcCount})` : "");
</script>

<div class="actions-panel">
          <div class="action-section">
            <h3>1. Хардкод в layout-файлах</h3>
            <p class="hint">
              Три режима: <b>отчёт</b> → <b>перенос в strings.xml</b> → при необходимости
              <b>in-place</b> перевод прямо в layout.
            </p>
            <div class="action-row control-row">
              <select value={layoutMode} onchange={(e) => onLayoutModeChange((e.currentTarget as HTMLSelectElement).value as import("../commands").LayoutMode)} title="Режим обработки layout">
                <option value="report">Только отчёт (dry-run)</option>
                <option value="inject">Перенос в strings.xml (рекомендуется)</option>
                <option value="inplace">Перевод текста в layout (без strings.xml)</option>
              </select>
              <select value={layoutScope} onchange={(e) => onLayoutScopeChange((e.currentTarget as HTMLSelectElement).value as "project" | "module")} title="Область">
                <option value="module">Только выбранный модуль</option>
                <option value="project">Все модули в папке</option>
              </select>
            </div>
            <div class="action-row chk-row">
              <label class="chk"
                ><input
                  type="checkbox"
                  checked={layoutDryRun} onchange={(e) => onLayoutDryRunChange((e.currentTarget as HTMLInputElement).checked)}
                  disabled={layoutMode === "report"}
                /> пробный запуск — показать отчёт без изменений, файлы не трогать</label
              >
            </div>
            <div class="action-row">
              <label class="field-label"
                >Префикс новых ключей
                <input class="prefix-input" value={layoutKeyPrefix} oninput={(e) => onLayoutKeyPrefixChange((e.currentTarget as HTMLInputElement).value)} placeholder="hw" title="hw_settings, hw_0001" />
              </label>
              <span class="hint inline-hint">→ hw_settings, hw_0001…</span>
            </div>
            <div class="action-row btn-grid actions-primary-row">
              <button
                class="primary"
                type="button"
                disabled={!projectRoot || busy || (layoutScope === "module" && (!selectedMod || selectedMod.kind !== "src"))}
                onclick={onRunLayout}>Обработать layout</button
              >
              <button
                type="button"
                disabled={!projectRoot || busy || (layoutScope === "module" && (!selectedMod || selectedMod.kind !== "src"))}
                title="Быстрый режим без изменений"
                onclick={() => {
                  onLayoutReportScan()
                }}>Только отчёт (скан)</button
              >
            </div>
          </div>

          <div class="action-section">
            <h3>2. Полный проход модуля</h3>
            <p class="hint">Layout inject → fill (словарь) → collect для выбранного модуля.</p>
            <button
              class="primary"
              type="button"
              disabled={!selectedMod || selectedMod.kind !== "src" || busy}
              onclick={onRunFullPass}>Полный проход</button
            >
          </div>

          <div class="action-section">
            <h3>3. APK: распаковка, сборка, push</h3>
            <p class="hint">
              Список модулей слева: <b>чекбокс</b> — отметить для сборки/push;
              <b>распакованные *_src</b> и <b>APK без *_src</b>. Двойной щелчок по APK — распаковка.
            </p>
            <div class="action-row btn-grid">
              <button type="button" disabled={busy} onclick={onRunSetupTools} title="Скопировать apktool/apksigner/ключи в vendor/apktools"
                >Установить инструменты</button
              >
              <button type="button" disabled={busy} onclick={onCheckToolchain} title="Проверить java, adb и vendor/apktools"
                >Проверить</button
              >
            </div>
            <div class="action-row btn-grid">
              <button
                class="primary"
                type="button"
                disabled={!projectRoot || busy}
                onclick={onRunDecompileAll}
                title="Все APK без *_src в папке проекта"
                >Распаковать все APK</button
              >
              <button
                type="button"
                disabled={!selectedMod || busy}
                onclick={onRunDecompile}>Распаковать выбранный APK</button
              >
              <button type="button" disabled={busy} onclick={onRunDecompileOtherApk}>Другой APK…</button>
            </div>
            <div class="action-row control-row">
              <label class="field-label">Подпись
                <select value={signProfile} onchange={(e) => onSignProfileChange((e.currentTarget as HTMLSelectElement).value)}>
                  <option value="deepal">Deepal (системные APK)</option>
                  <option value="testkey">Testkey</option>
                  <option value="custom">Свои ключи</option>
                </select>
              </label>
            </div>
            {#if signProfile === "custom"}
              <div class="action-row">
                <input
                  class="key-input"
                  placeholder="Путь к .pk8"
                  value={customPk8}
                  oninput={(e) => onCustomPk8Input((e.currentTarget as HTMLInputElement).value)}
                />
                <button type="button" onclick={() => onPickCustomKey("pk8")}>…</button>
                <input
                  class="key-input"
                  placeholder="Путь к .x509.pem"
                  value={customX509}
                  oninput={(e) => onCustomX509Input((e.currentTarget as HTMLInputElement).value)}
                />
                <button type="button" onclick={() => onPickCustomKey("x509")}>…</button>
              </div>
            {/if}
            <div class="action-row chk-row">
              <label class="chk"
                ><input type="checkbox" checked={removeSrcAfterBuild} onchange={(e) => onRemoveSrcAfterBuildChange((e.currentTarget as HTMLInputElement).checked)} /> удалить папку *_src после сборки
                (опасно)</label
              >
            </div>
            <div class="action-row btn-grid">
              <button
                class="primary"
                type="button"
                disabled={!projectRoot || busy}
                onclick={onRunBuildAll}
                title="Все папки *_src в проекте"
                >Собрать все модули</button
              >
              <button
                type="button"
                disabled={!canApkTarget || busy}
                onclick={onRunBuild}
                title="Отмеченные чекбоксом; если никого — текущий модуль"
                >Собрать отмеченные{targetLabel}</button
              >
              <button
                class="primary"
                type="button"
                disabled={!canApkTarget || busy}
                onclick={onRunBuildAndPush}
                title="Сборка + adb push для каждого отмеченного"
                >Собрать и запушить{targetLabel}</button
              >
              <button type="button" disabled={busy} onclick={onRunBuildFolder}>Собрать папку…</button>
            </div>
            <div class="action-row push-row">
              <input
                class="pkg-input"
                placeholder="package (com.example.app) — из AndroidManifest"
                value={pushPackage} oninput={(e) => onPushPackageChange((e.currentTarget as HTMLInputElement).value)}
              />
              <button
                type="button"
                disabled={!selectedMod || selectedMod.kind !== "src"}
                onclick={onFillPackageFromModule}>из manifest</button
              >
            </div>
            <div class="action-row btn-grid">
              <button
                class="primary"
                type="button"
                disabled={!projectRoot || busy}
                onclick={onRunPushAll}
                title="adb push для каждого *_src (package из manifest)"
                >Push все модули</button
              >
              <button
                type="button"
                disabled={!canApkTarget || busy}
                onclick={onRunPushApk}
                title="Отмеченные чекбоксом; если никого — текущий модуль"
                >Push отмеченные{targetLabel}</button
              >
              <button
                type="button"
                class="danger"
                disabled={busy || !pushPackage.trim()}
                onclick={onRunPushApkFile}>Push APK…</button
              >
            </div>
            {#if signedApkHint}
              <p class="hint">Подписанный APK: {signedApkHint}</p>
            {/if}
          </div>

          <div class="action-section">
            <h3>4. Обслуживание словаря</h3>
            <p class="hint">
              <b>Сортировать</b> — ключи A–Z, заглушки в конец. После массовых правок JSON.<br />
              <b>Аудит</b> — подозрительные строки (Win→Победа, незакрытые теги). Только отчёт.<br />
              <b>Исправить даты</b> — шаблоны 月/年/日 → dd.MM.yyyy и плейсхолдеры.
            </p>
            <div class="action-row btn-grid">
              <button
                type="button"
                onclick={() => onOpenSearchModal("dictionary")}>Поиск в словаре</button
              >
              <button type="button" disabled={busy} onclick={onRunSortLibraries}>Сортировать словарь</button>
              <button type="button" disabled={busy} onclick={onRunAuditLibrary}>Аудит переводов</button>
              <button type="button" disabled={busy} onclick={onRunFixDateFormats}>Исправить даты</button>
            </div>
          </div>
</div>
