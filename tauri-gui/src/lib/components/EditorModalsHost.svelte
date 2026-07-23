<script lang="ts">
  import { FILL_MODULE_MODE_HINTS } from "../fill-hints";
  import { align, applyAlign, loadAlignEditor, toggleAlignRow, undoAlignLast } from "../stores/align-editor.svelte";
  import {
    closeEditorModal,
    closeFaqModal,
    openTranslateTab,
    runSimilarFromTranslate,
    ui,
  } from "../stores/app-ui.svelte";
  import { copyToClipboard } from "../stores/editor-common.svelte";
  import {
    closeFillModuleModal,
    fill,
    runFillModuleFromDialog,
  } from "../stores/fill-actions.svelte";
  import {
    loadPlaceholderEditor,
    ph,
    phDisplayRu,
    savePlaceholders,
    setPhEdit,
    setUpdateDictionaryOnSave,
    stageFromLibrary,
    undoPlaceholdersAll,
    undoPlaceholdersLast,
  } from "../stores/placeholders-editor.svelte";
  import { getSelectedMod } from "../stores/project-session.svelte";
  import { runtime } from "../stores/runtime.svelte";
  import {
    dictDisplayRu,
    jumpToModule,
    onDictEdit,
    runSearch,
    saveDictHit,
    search,
    setSearchCaseSensitive,
    setSearchField,
    setSearchMode,
    setSearchPlaceholdersOnly,
    setSearchQuery,
    setSearchTrack,
    setSimilarTrack,
  } from "../stores/search-editor.svelte";
  import {
    loadValuesRuEditor,
    saveValuesRu,
    setVrEdit,
    setVrFilter,
    setVrUpdateDictionary,
    stageVrFromLibrary,
    undoValuesRu,
    vr,
    vrDisplayRu,
  } from "../stores/values-ru-editor.svelte";
  import AlignEditorModal from "./AlignEditorModal.svelte";
  import FaqModal from "./FaqModal.svelte";
  import FillModuleModal from "./FillModuleModal.svelte";
  import PlaceholdersEditorModal from "./PlaceholdersEditorModal.svelte";
  import SearchEditorModal from "./SearchEditorModal.svelte";
  import ValuesRuEditorModal from "./ValuesRuEditorModal.svelte";

  const selectedMod = $derived(getSelectedMod());
</script>

{#if ui.editorModal === "translate"}
  <ValuesRuEditorModal
    module={selectedMod}
    rows={vr.rows}
    stats={vr.stats}
    loading={vr.loading}
    dirty={vr.dirty}
    undoDepth={vr.undoStack.length}
    filter={vr.filter}
    onFilterChange={setVrFilter}
    updateDictionary={vr.updateDictionary}
    onUpdateDictionaryChange={setVrUpdateDictionary}
    onClose={closeEditorModal}
    onReload={() => loadValuesRuEditor()}
    onStageFromLibrary={stageVrFromLibrary}
    onSimilar={runSimilarFromTranslate}
    onSave={saveValuesRu}
    onUndo={undoValuesRu}
    onEdit={setVrEdit}
    displayRu={vrDisplayRu}
  />
{/if}

{#if ui.editorModal === "align"}
  <AlignEditorModal
    module={selectedMod}
    rows={align.rows}
    selected={align.selected}
    loading={align.loading}
    undoDepth={align.undoStack.length}
    onClose={closeEditorModal}
    onReload={() => loadAlignEditor()}
    onAlignAll={() => applyAlign(false)}
    onAlignSelected={() => applyAlign(true)}
    onUndo={undoAlignLast}
    onToggleRow={toggleAlignRow}
  />
{/if}

{#if ui.editorModal === "placeholders"}
  <PlaceholdersEditorModal
    module={selectedMod}
    rows={ph.rows}
    stats={ph.stats}
    fromLibrary={ph.fromLibrary}
    loading={ph.loading}
    dirty={ph.dirty}
    undoDepth={ph.undoStack.length}
    updateDictionary={ph.updateDictionaryOnSave}
    onUpdateDictionaryChange={setUpdateDictionaryOnSave}
    onClose={closeEditorModal}
    onReload={() => loadPlaceholderEditor()}
    onStageFromLibrary={stageFromLibrary}
    onSave={savePlaceholders}
    onUndo={undoPlaceholdersLast}
    onUndoAll={undoPlaceholdersAll}
    onEdit={setPhEdit}
    displayRu={phDisplayRu}
  />
{/if}

{#if ui.editorModal === "search"}
  <SearchEditorModal
    loading={search.loading}
    mode={search.mode}
    query={search.query}
    caseSensitive={search.caseSensitive}
    track={search.track}
    similarTrack={search.similarTrack}
    field={search.field}
    placeholdersOnly={search.placeholdersOnly}
    onModeChange={setSearchMode}
    onQueryChange={setSearchQuery}
    onCaseSensitiveChange={setSearchCaseSensitive}
    onTrackChange={setSearchTrack}
    onSimilarTrackChange={setSimilarTrack}
    onFieldChange={setSearchField}
    onPlaceholdersOnlyChange={setSearchPlaceholdersOnly}
    apkHits={search.apkHits}
    dictHits={search.dictHits}
    similarHits={search.similarHits}
    dictEdits={search.dictEdits}
    onClose={closeEditorModal}
    onSearch={runSearch}
    onJumpModule={(name) => jumpToModule(name, openTranslateTab)}
    onCopy={copyToClipboard}
    onDictEdit={onDictEdit}
    onSaveDictHit={saveDictHit}
    dictDisplayRu={dictDisplayRu}
  />
{/if}

{#if fill.showModuleModal && fill.moduleTarget}
  <FillModuleModal
    target={fill.moduleTarget}
    busy={runtime.busy}
    opts={fill.moduleOpts}
    modeHints={FILL_MODULE_MODE_HINTS}
    onClose={closeFillModuleModal}
    onRun={runFillModuleFromDialog}
  />
{/if}

{#if ui.showFaqModal}
  <FaqModal html={ui.faqHtml} onClose={closeFaqModal} />
{/if}
