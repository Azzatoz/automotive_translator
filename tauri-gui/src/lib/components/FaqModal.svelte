<script lang="ts">
  import ModalShell from "./ModalShell.svelte";

  interface Props {
    html: string;
    onClose: () => void;
  }

  let { html, onClose }: Props = $props();
</script>

<ModalShell {onClose} modalClass="faq-modal" bodyClass="faq-body">
  {#snippet header()}
    <strong>Справка</strong>
  {/snippet}
  {@html html}
</ModalShell>
