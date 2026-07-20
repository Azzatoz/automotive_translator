<script lang="ts">
  import type { ModuleRow } from "../types";
  import { getCheckedSrcModules, isModuleChecked } from "../stores/project-session.svelte";

  export type ContextMenuState = { x: number; y: number; mod: ModuleRow };

  interface Props {
    menu: ContextMenuState | null;
    onClose: () => void;
    onDecompile: (mod: ModuleRow) => void;
    onShowApk: (mod: ModuleRow) => void;
    onOpenFolder: (mod: ModuleRow) => void;
    onOpenValues: (mod: ModuleRow) => void;
    onOpenValuesRu: (mod: ModuleRow) => void;
    onOpenPlaceholders: (mod: ModuleRow) => void;
    onOpenTranslate: (mod: ModuleRow) => void;
    onFillModule: (mod: ModuleRow) => void;
    onOpenAlign: (mod: ModuleRow) => void;
    onToggleChecked: (mod: ModuleRow) => void;
    onBuildAndPush: (mod: ModuleRow) => void;
    onBuild: (mod: ModuleRow) => void;
    onPushApk: (mod: ModuleRow) => void;
  }

  let {
    menu,
    onClose,
    onDecompile,
    onShowApk,
    onOpenFolder,
    onOpenValues,
    onOpenValuesRu,
    onOpenPlaceholders,
    onOpenTranslate,
    onFillModule,
    onOpenAlign,
    onToggleChecked,
    onBuildAndPush,
    onBuild,
    onPushApk,
  }: Props = $props();

  const checkedCount = $derived(getCheckedSrcModules().length);

  function act(fn: (mod: ModuleRow) => void) {
    if (!menu) return;
    const mod = menu.mod;
    onClose();
    fn(mod);
  }
</script>

{#if menu}
  <!-- svelte-ignore a11y_click_events_have_key_events -->
  <div class="ctx-backdrop" role="button" tabindex="-1" aria-label="Закрыть меню" onclick={onClose} onkeydown={(e) => e.key === "Escape" && onClose()}></div>
  <div class="ctx-menu" style:left="{menu.x}px" style:top="{menu.y}px">
    {#if menu.mod.kind === "apk"}
      <button type="button" onclick={() => act(onDecompile)}>Распаковать APK</button>
      <button type="button" onclick={() => act(onShowApk)}>Показать APK</button>
    {:else}
      <button type="button" onclick={() => act(onOpenFolder)}>Открыть папку</button>
      <button type="button" onclick={() => act(onOpenValues)}>values</button>
      <button type="button" onclick={() => act(onOpenValuesRu)}>values-ru</button>
      <button type="button" onclick={() => act(onOpenPlaceholders)}>Заглушки</button>
      <button type="button" onclick={() => act(onOpenTranslate)}>Редактировать values-ru</button>
      <button type="button" onclick={() => act(onFillModule)}>Перевести модуль…</button>
      <button type="button" onclick={() => act(onOpenAlign)}>Сравнить со словарем</button>
      <button type="button" onclick={() => act(onToggleChecked)}>
        {isModuleChecked(menu.mod.name) ? "Снять отметку для сборки" : "Отметить для сборки / push"}
      </button>
      <button type="button" class="primary" onclick={() => act(onBuildAndPush)}
        >Собрать APK и запушить{checkedCount > 1 ? ` (${checkedCount})` : ""}</button
      >
      <button type="button" onclick={() => act(onBuild)}
        >Собрать APK{checkedCount > 1 ? ` (${checkedCount})` : ""}</button
      >
      <button type="button" onclick={() => act(onPushApk)}
        >Push APK…{checkedCount > 1 ? ` (${checkedCount})` : ""}</button
      >
    {/if}
  </div>
{/if}
