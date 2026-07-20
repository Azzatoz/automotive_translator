<script lang="ts">
  import AppEffects from "./AppEffects.svelte";
  import AppHeader from "./AppHeader.svelte";
  import AppStatusBar from "./AppStatusBar.svelte";
  import AppTabBar from "./AppTabBar.svelte";
  import AppTabPanels from "./AppTabPanels.svelte";
  import EditorModalsHost from "./EditorModalsHost.svelte";
  import ModuleContextMenu from "./ModuleContextMenu.svelte";
  import ModuleSidebar from "./ModuleSidebar.svelte";
  import {
    openApkInExplorer,
    openModuleFolder,
    openValuesFolder,
    openValuesRuFolder,
    runBuild,
    runBuildAndPush,
    runDecompile,
    runPushApk,
  } from "../stores/apk-actions.svelte";
  import { onModuleDoubleClick } from "../stores/app-session.svelte";
  import { setTab, tabBox } from "../stores/app-session-tab.svelte";
  import {
    closeCtxMenu,
    cycleSidebarMode,
    openAlignTab,
    openEditorModal,
    openFaq,
    openSearchModal,
    openTranslateTab,
    showModuleContextMenu,
    toggleTheme,
    ui,
  } from "../stores/app-ui.svelte";
  import { openFillModuleDialog } from "../stores/fill-actions.svelte";
  import {
    checkAllSrcModules,
    clearCheckedModules,
    getFilteredModules,
    pickFolder,
    project,
    refreshGoogleModules,
    refreshProject,
    selectModule,
    setFilter,
    setModuleChecked,
    setModuleSort,
    setModuleStatusFilter,
    setProjectRoot,
    toggleModuleChecked,
  } from "../stores/project-session.svelte";
  import { runtime, stopCommand } from "../stores/runtime.svelte";
  import {
    sidebarModeIcon,
    sidebarModeTitle,
    themeToggleIcon,
    themeToggleTitle,
  } from "../ui-prefs";

  const filteredModules = $derived(getFilteredModules());
</script>

<div class="app" class:drag-over={project.dragOver}>
  <AppEffects />

  <AppHeader
    projectRoot={project.projectRoot}
    presets={project.presets}
    recents={project.recents}
    busy={runtime.busy}
    toolchainOk={project.toolchainOk}
    themeIcon={themeToggleIcon(ui.themeMode === "dark")}
    themeTitle={themeToggleTitle(ui.themeMode === "dark")}
    sidebarIcon={sidebarModeIcon(ui.sidebarMode)}
    sidebarTitle={sidebarModeTitle(ui.sidebarMode)}
    onProjectChange={setProjectRoot}
    onPickFolder={pickFolder}
    onRefresh={refreshProject}
    onSearch={() => openSearchModal("apk")}
    onFaq={openFaq}
    onToggleTheme={toggleTheme}
    onCycleSidebar={cycleSidebarMode}
  />

  <div class="body sidebar-{ui.sidebarMode}">
    <ModuleSidebar
      filter={project.filter}
      onFilterInput={setFilter}
      moduleSort={project.moduleSort}
      onModuleSortChange={setModuleSort}
      moduleStatusFilter={project.moduleStatusFilter}
      onModuleStatusFilterChange={setModuleStatusFilter}
      modules={filteredModules}
      selected={project.selected}
      checkedModules={project.checkedModules}
      onSelect={selectModule}
      onToggleChecked={setModuleChecked}
      onCheckAllSrc={checkAllSrcModules}
      onClearChecked={clearCheckedModules}
      onDoubleClick={onModuleDoubleClick}
      onContextMenu={showModuleContextMenu}
      onStatusFilterChange={() => {
        if (project.moduleStatusFilter === "google") void refreshGoogleModules();
      }}
    />

    <section class="content">
      <AppTabBar tab={tabBox.current} onTabChange={setTab} />
      <div class="panel">
        <AppTabPanels activeTab={tabBox.current} />
      </div>
    </section>
  </div>

  <AppStatusBar
    statusText={runtime.statusText}
    busy={runtime.busy}
    scanning={runtime.scanning}
    cmdProgress={runtime.cmdProgress}
    onStop={stopCommand}
    onOpenLog={() => setTab("log")}
  />

  <ModuleContextMenu
    menu={ui.ctxMenu}
    onClose={closeCtxMenu}
    onDecompile={(mod) => runDecompile(mod)}
    onShowApk={openApkInExplorer}
    onOpenFolder={openModuleFolder}
    onOpenValues={openValuesFolder}
    onOpenValuesRu={openValuesRuFolder}
    onOpenPlaceholders={(mod) => openEditorModal("placeholders", mod)}
    onOpenTranslate={openTranslateTab}
    onFillModule={(mod) => openFillModuleDialog(mod)}
    onOpenAlign={openAlignTab}
    onToggleChecked={(mod) => toggleModuleChecked(mod.name)}
    onBuildAndPush={(mod) => runBuildAndPush(mod)}
    onBuild={(mod) => runBuild(mod)}
    onPushApk={(mod) => {
      selectModule(mod.name);
      setTab("actions");
      void runPushApk(mod);
    }}
  />

  <EditorModalsHost />
</div>
