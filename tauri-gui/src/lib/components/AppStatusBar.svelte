<script lang="ts">
  interface Props {
    statusText: string;
    busy: boolean;
    scanning: boolean;
    cmdProgress: number;
    onStop: () => void;
    onOpenLog: () => void;
  }

  let { statusText, busy, scanning, cmdProgress, onStop, onOpenLog }: Props = $props();
</script>

<footer class="status" class:running={busy || scanning}>
  {#if busy || scanning}
    <span class="status-track" class:indeterminate={busy && !cmdProgress} aria-hidden="true">
      <span
        class="status-fill"
        style:width="{busy && cmdProgress ? `${cmdProgress}%` : scanning ? '35%' : '0%'}"
      ></span>
    </span>
    {#if busy && cmdProgress}
      <span class="status-pct">{cmdProgress}%</span>
    {/if}
  {/if}
  <span class="status-text">{statusText}</span>
  {#if busy}
    <button type="button" class="status-btn danger" onclick={onStop}>Стоп</button>
    <button type="button" class="status-btn" onclick={onOpenLog}>Лог</button>
  {/if}
</footer>
