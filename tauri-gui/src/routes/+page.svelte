<script lang="ts">
  import { onMount } from "svelte";
  import AppShell from "../lib/components/AppShell.svelte";
  import { initAppSession, teardownAppSession } from "../lib/stores/app-session.svelte";
  import { setTab } from "../lib/stores/app-session-tab.svelte";

  onMount(() => {
    void initAppSession(setTab);
    return () => teardownAppSession();
  });
</script>

<AppShell />
