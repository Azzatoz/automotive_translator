<script lang="ts">
  import type { FillModuleMode, FillModuleOptions, ModuleRow } from "../types";
  import ModalShell from "./ModalShell.svelte";

  interface Props {
    target: ModuleRow;
    busy: boolean;
    opts: FillModuleOptions;
    modeHints: Record<FillModuleMode, string>;
    onClose: () => void;
    onRun: () => void;
  }

  let {
    target,
    busy,
    opts,
    modeHints,
    onClose,
    onRun,
  }: Props = $props();
</script>

<ModalShell {onClose} modalClass="fill-modal" bare>
  {#snippet header()}
    <strong>Перевести модуль</strong>
  {/snippet}
  <p class="hint"><b>{target.display}</b> — fill_values_ru_from_library.py</p>
  <fieldset class="fill-fieldset">
    <legend>Режим</legend>
    <label class="fill-radio"
      ><input type="radio" bind:group={opts.mode} value="normal" /> Словарь + Google</label
    >
    <label class="fill-radio"
      ><input type="radio" bind:group={opts.mode} value="library_only" /> Только словарь</label
    >
    <label class="fill-radio"
      ><input type="radio" bind:group={opts.mode} value="library_placeholders" /> Словарь +
      заглушки</label
    >
    <label class="fill-radio"
      ><input type="radio" bind:group={opts.mode} value="google_placeholders" /> Словарь + Google +
      заглушки</label
    >
  </fieldset>
  <div class="opts">
    <label class="chk"
      ><input type="checkbox" bind:checked={opts.noOverwrite} /> не трогать готовые</label
    >
    <label class="chk"
      ><input type="checkbox" bind:checked={opts.dryRun} /> пробный запуск</label
    >
    <label class="chk"
      ><input type="checkbox" bind:checked={opts.stringsOnly} /> только strings.xml</label
    >
    <label class="chk"
      ><input
        type="checkbox"
        bind:checked={opts.autoCollect}
        disabled={opts.dryRun}
      /> после — collect</label
    >
  </div>
  <p class="hint">{modeHints[opts.mode]}</p>
  <div class="modal-actions">
    <button type="button" onclick={onClose}>Отмена</button>
    <button class="primary" type="button" disabled={busy} onclick={onRun}>Запустить</button>
  </div>
</ModalShell>

<style>
  .hint {
    color: var(--text-secondary);
    font-size: 13px;
    margin: 8px 0;
  }
  .opts {
    display: flex;
    flex-wrap: wrap;
    gap: 10px;
  }
</style>
