<script lang="ts">
  import { refreshModuleApkInfo } from "../stores/apk-actions.svelte";
  import { handleGlobalKeydown } from "../stores/app-ui.svelte";
  import { tabBox } from "../stores/app-session-tab.svelte";
  import { loadConflictsEditor } from "../stores/conflicts-editor.svelte";
  import { loadDictionaryView } from "../stores/dictionary-tab.svelte";
  import { project } from "../stores/project-session.svelte";

  $effect(() => {
    const sel = project.selected;
    const mod = sel ? project.modules.find((m) => m.name === sel) : null;
    if (mod?.kind === "src") void refreshModuleApkInfo();
  });

  $effect(() => {
    if (tabBox.current === "conflicts") void loadConflictsEditor();
  });

  $effect(() => {
    if (tabBox.current === "dictionary") void loadDictionaryView();
  });
</script>

<svelte:window onkeydown={handleGlobalKeydown} />
