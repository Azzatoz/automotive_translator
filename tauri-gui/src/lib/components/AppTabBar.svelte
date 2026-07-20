<script lang="ts">
  export type AppTabId = "overview" | "actions" | "conflicts" | "dictionary" | "log";

  interface Props {
    tab: AppTabId;
    onTabChange: (tab: AppTabId) => void;
  }

  let { tab, onTabChange }: Props = $props();

  const tabs: { id: AppTabId; label: string }[] = [
    { id: "overview", label: "Обзор" },
    { id: "actions", label: "Действия" },
    { id: "conflicts", label: "Конфликты" },
    { id: "dictionary", label: "Словарь" },
    { id: "log", label: "Лог" },
  ];
</script>

<nav class="tabs">
  {#each tabs as t (t.id)}
    <button type="button" class:active={tab === t.id} onclick={() => onTabChange(t.id)}>{t.label}</button>
  {/each}
</nav>
