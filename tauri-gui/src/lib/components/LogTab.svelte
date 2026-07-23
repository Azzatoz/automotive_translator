<script lang="ts">
  interface Props {
    logLines: string[];
    busy: boolean;
    cmdProgress: number;
    onClear: () => void;
    onStop: () => void;
  }

  let { logLines, busy, cmdProgress, onClear, onStop }: Props = $props();
</script>

<div class="log-toolbar">
  <button type="button" onclick={onClear}>Очистить</button>
  {#if busy}
    <button type="button" class="danger" onclick={onStop}>Стоп</button>
    <span class="busy">выполняется… {cmdProgress ? `${cmdProgress}%` : ""}</span>
  {/if}
</div>
<pre class="log">{logLines.join("\n")}</pre>
