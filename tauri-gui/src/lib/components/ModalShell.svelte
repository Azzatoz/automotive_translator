<script lang="ts">
  import type { Snippet } from "svelte";

  interface Props {
    onClose: () => void;
    modalClass?: string;
    bodyClass?: string;
    bare?: boolean;
    header: Snippet;
    children: Snippet;
  }

  let {
    onClose,
    modalClass = "editor-modal",
    bodyClass = "editor-modal-body",
    bare = false,
    header,
    children,
  }: Props = $props();
</script>

<!-- svelte-ignore a11y_click_events_have_key_events -->
<div class="modal-backdrop" role="button" tabindex="-1" aria-label="Закрыть" onclick={onClose} onkeydown={(e) => e.key === "Escape" && onClose()}></div>
<div class="modal {modalClass}" role="dialog">
  <div class="modal-head">
    {@render header()}
    <button type="button" onclick={onClose}>✕</button>
  </div>
  {#if bare}
    {@render children()}
  {:else}
    <div class={bodyClass}>
      {@render children()}
    </div>
  {/if}
</div>
