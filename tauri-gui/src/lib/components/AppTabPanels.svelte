<script lang="ts">
  import ActionsPanel from "./ActionsPanel.svelte";
  import ConflictsTab from "./ConflictsTab.svelte";
  import DictionaryTab from "./DictionaryTab.svelte";
  import LogTab from "./LogTab.svelte";
  import OverviewPanel from "./OverviewPanel.svelte";
  import { apk, fillPackageFromModule, runBuild, runBuildAll, runBuildAndPush, runBuildFolder, runDecompile, runDecompileAll, runDecompileOtherApk, runFullPass, runLayout, runPushAll, runPushApk, runPushApkFile, runSetupTools, pickCustomKey, setLayoutDryRun, setLayoutKeyPrefix, setLayoutMode, setLayoutScope, setPushPackage, setRemoveSrcAfterBuild, setSignProfile } from "../stores/apk-actions.svelte";
  import { openSearchModal } from "../stores/app-ui.svelte";
  import { tabBox } from "../stores/app-session-tab.svelte";
  import {
    applyConflictsToApk,
    canApplyConflictsModule,
    canSaveConflicts,
    cfDisplayChoice,
    conflictKey,
    conflicts,
    loadConflictsEditor,
    saveConflicts,
    setCfApplyToApk,
    setCfChoice,
    setCfFilterModule,
  } from "../stores/conflicts-editor.svelte";
  import { dictTab, loadDictionaryView, runMergePending, setDictViewKind } from "../stores/dictionary-tab.svelte";
  import { copyToClipboard, openDictionaryJson, openPendingJson } from "../stores/editor-common.svelte";
  import {
    fill,
    getFillModeHint,
    getFillScopeHint,
    openFillModuleDialog,
    runAuditLibrary,
    runCollectPlaceholders,
    runEnsureDictionaryQuick,
    runFill,
    runFixDateFormats,
    runInitConflicts,
    runQuickLayout,
    runSortLibraries,
    setFillAutoCollect,
    setFillDryRun,
    setFillMode,
    setFillNoOverwrite,
    setFillScope,
    setFillStringsOnly,
    setFillTask,
  } from "../stores/fill-actions.svelte";
  import {
    checkToolchain,
    getCheckedSrcModules,
    getModuleProgressPct,
    getSelectedMod,
    project,
    setCustomPk8Value,
    setCustomX509Value,
  } from "../stores/project-session.svelte";
  import { clearLog, runtime, stopCommand } from "../stores/runtime.svelte";
  import type { AppTabId } from "../stores/runtime.svelte";

  interface Props {
    activeTab: AppTabId;
  }

  let { activeTab }: Props = $props();

  const selectedMod = $derived(getSelectedMod());
  const checkedSrcCount = $derived(getCheckedSrcModules().length);
  const fillScopeHint = $derived(getFillScopeHint());
  const fillModeHint = $derived(getFillModeHint());
  const moduleProgressPct = $derived(getModuleProgressPct());
  const canSave = $derived(canSaveConflicts());
  const canApplyModule = $derived(canApplyConflictsModule());
</script>

{#if activeTab === "overview"}
  <OverviewPanel
    summary={project.summary}
    {selectedMod}
    moduleProgressPct={moduleProgressPct}
    fillTask={fill.task}
    fillScope={fill.scope}
    fillMode={fill.mode}
    fillNoOverwrite={fill.noOverwrite}
    fillDryRun={fill.dryRun}
    fillStringsOnly={fill.stringsOnly}
    fillAutoCollect={fill.autoCollect}
    onFillTaskChange={setFillTask}
    onFillScopeChange={setFillScope}
    onFillModeChange={setFillMode}
    onFillNoOverwriteChange={setFillNoOverwrite}
    onFillDryRunChange={setFillDryRun}
    onFillStringsOnlyChange={setFillStringsOnly}
    onFillAutoCollectChange={setFillAutoCollect}
    {fillScopeHint}
    {fillModeHint}
    projectRoot={project.projectRoot}
    busy={runtime.busy}
    onRunFill={runFill}
    onOpenFillModuleDialog={() => openFillModuleDialog()}
    onEnsureDictionaryQuick={runEnsureDictionaryQuick}
    onCollectPlaceholders={runCollectPlaceholders}
    onFixDateFormats={runFixDateFormats}
    onInitConflicts={runInitConflicts}
    onQuickLayout={(m) => runQuickLayout(m, apk.layoutKeyPrefix)}
  />
{:else if activeTab === "actions"}
  <ActionsPanel
    projectRoot={project.projectRoot}
    busy={runtime.busy}
    {selectedMod}
    checkedSrcCount={checkedSrcCount}
    signedApkHint={apk.signedApkHint}
    layoutMode={apk.layoutMode}
    layoutScope={apk.layoutScope}
    layoutDryRun={apk.layoutDryRun}
    layoutKeyPrefix={apk.layoutKeyPrefix}
    signProfile={apk.signProfile}
    customPk8={project.customPk8}
    customX509={project.customX509}
    onCustomPk8Input={setCustomPk8Value}
    onCustomX509Input={setCustomX509Value}
    removeSrcAfterBuild={apk.removeSrcAfterBuild}
    pushPackage={apk.pushPackage}
    onLayoutModeChange={setLayoutMode}
    onLayoutScopeChange={setLayoutScope}
    onLayoutDryRunChange={setLayoutDryRun}
    onLayoutKeyPrefixChange={setLayoutKeyPrefix}
    onSignProfileChange={setSignProfile}
    onRemoveSrcAfterBuildChange={setRemoveSrcAfterBuild}
    onPushPackageChange={setPushPackage}
    onRunLayout={runLayout}
    onLayoutReportScan={() => {
      setLayoutMode("report");
      void runLayout();
    }}
    onRunFullPass={() => runFullPass(fill.noOverwrite)}
    onRunSetupTools={runSetupTools}
    onCheckToolchain={checkToolchain}
    onRunDecompile={() => runDecompile()}
    onRunDecompileAll={() => runDecompileAll()}
    onRunDecompileOtherApk={runDecompileOtherApk}
    onPickCustomKey={pickCustomKey}
    onRunBuild={() => runBuild()}
    onRunBuildAndPush={() => runBuildAndPush()}
    onRunBuildAll={() => runBuildAll()}
    onRunBuildFolder={runBuildFolder}
    onFillPackageFromModule={fillPackageFromModule}
    onRunPushApk={runPushApk}
    onRunPushAll={() => runPushAll()}
    onRunPushApkFile={runPushApkFile}
    onOpenSearchModal={openSearchModal}
    onRunSortLibraries={runSortLibraries}
    onRunAuditLibrary={runAuditLibrary}
    onRunFixDateFormats={runFixDateFormats}
  />
{:else if activeTab === "dictionary"}
  <DictionaryTab
    dictViewKind={dictTab.viewKind}
    onDictViewKindChange={setDictViewKind}
    dictListRows={dictTab.listRows}
    dictListLoading={dictTab.listLoading}
    busy={runtime.busy}
    onReload={() => loadDictionaryView()}
    onOpenDictionaryJson={openDictionaryJson}
    onOpenPendingJson={openPendingJson}
    onMergePending={() =>
      runMergePending(() => {
        if (tabBox.current === "dictionary") void loadDictionaryView();
      })}
    onCopySource={(s) => copyToClipboard(s, "Исходник скопирован")}
  />
{:else if activeTab === "conflicts"}
  <ConflictsTab
    cfFilterModule={conflicts.filterModule}
    cfApplyToApk={conflicts.applyToApk}
    onCfFilterModuleChange={setCfFilterModule}
    onCfApplyToApkChange={setCfApplyToApk}
    cfRows={conflicts.rows}
    cfLoading={conflicts.loading}
    busy={runtime.busy}
    projectRoot={project.projectRoot}
    {canSave}
    {canApplyModule}
    {conflictKey}
    displayChoice={cfDisplayChoice}
    onReload={() => loadConflictsEditor()}
    onSave={saveConflicts}
    onApplyModule={() => applyConflictsToApk(true)}
    onInitConflicts={runInitConflicts}
    onSetChoice={setCfChoice}
  />
{:else}
  <LogTab
    logLines={runtime.logLines}
    busy={runtime.busy}
    cmdProgress={runtime.cmdProgress}
    onClear={clearLog}
    onStop={stopCommand}
  />
{/if}
