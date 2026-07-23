import { listen } from "@tauri-apps/api/event";
import { cancelProcess, recordApkOp, runRepoPython, type CommandStep } from "../commands";
import { parseProgLine, progStatusText } from "../progress";
import { parseApkOpLabel } from "../utils/module-ops";

export type AppTabId = "overview" | "actions" | "conflicts" | "dictionary" | "log";

const MAX_LOG_LINES = 400;

export const runtime = $state({
  logLines: [] as string[],
  busy: false,
  scanning: false,
  cmdProgress: 0,
  statusText: "Готово",
});

type RunnerConfig = {
  getRepoRoot: () => string;
  getProjectRoot: () => string;
  getModules: () => { name: string; display: string }[];
  refreshProject: () => Promise<void>;
  setTab: (tab: AppTabId) => void;
};

let cfg: RunnerConfig = {
  getRepoRoot: () => "",
  getProjectRoot: () => "",
  getModules: () => [],
  refreshProject: async () => {},
  setTab: () => {},
};

async function recordApkOpFromLabel(label: string) {
  const parsed = parseApkOpLabel(label);
  if (!parsed) return;
  const root = cfg.getProjectRoot();
  if (!root) return;
  const mod = cfg.getModules().find((m) => m.display === parsed.display);
  if (!mod) return;
  try {
    await recordApkOp(root, mod.name, parsed.op);
  } catch {
    // не критично
  }
}

export function configureRunner(partial: Partial<RunnerConfig>) {
  cfg = { ...cfg, ...partial };
}

export function appendLog(line: string, stream = "stdout") {
  const prefix = stream === "stderr" ? "⚠ " : "";
  const next =
    runtime.logLines.length >= MAX_LOG_LINES
      ? runtime.logLines.slice(-MAX_LOG_LINES + 1)
      : runtime.logLines;
  runtime.logLines = [...next, prefix + line];
  const prog = parseProgLine(line);
  if (prog) {
    if (typeof prog.pct === "number") runtime.cmdProgress = prog.pct;
    runtime.statusText = progStatusText(prog);
  }
}

export function appendStatusSuffix(suffix: string) {
  runtime.statusText = `${runtime.statusText}${suffix}`;
}

export function setStatusText(text: string) {
  runtime.statusText = text;
}

export function clearLog() {
  runtime.logLines = [];
}

export type BatchRunResult = { ok: number; failed: number; total: number; code: number };

export async function runCommandChain(steps: CommandStep[], refresh = true) {
  const repoRoot = cfg.getRepoRoot();
  if (!repoRoot || runtime.busy) return -1;
  runtime.busy = true;
  runtime.cmdProgress = 0;
  try {
    for (const step of steps) {
      runtime.statusText = step.label;
      const code = await runRepoPython(repoRoot, step.args, step.label);
      if (code !== 0) {
        runtime.statusText = `${step.label}: код ${code}`;
        if (refresh && cfg.getProjectRoot()) await cfg.refreshProject();
        return code;
      }
      await recordApkOpFromLabel(step.label);
    }
    runtime.statusText = "готово";
    if (refresh && cfg.getProjectRoot()) await cfg.refreshProject();
    return 0;
  } catch (e) {
    appendLog(String(e), "stderr");
    runtime.statusText = "ошибка";
    return -1;
  } finally {
    runtime.busy = false;
  }
}

/** Последовательный запуск шагов; по умолчанию продолжает после ошибки отдельного модуля. */
export async function runCommandBatch(
  steps: CommandStep[],
  opts?: { stopOnError?: boolean; refresh?: boolean; goLog?: boolean },
): Promise<BatchRunResult> {
  const refresh = opts?.refresh ?? true;
  const stopOnError = opts?.stopOnError ?? false;
  const repoRoot = cfg.getRepoRoot();
  const empty: BatchRunResult = { ok: 0, failed: 0, total: 0, code: -1 };
  if (!repoRoot || runtime.busy || steps.length === 0) return empty;

  runtime.busy = true;
  runtime.cmdProgress = 0;
  if (opts?.goLog) cfg.setTab("log");

  let ok = 0;
  let failed = 0;
  try {
    for (let i = 0; i < steps.length; i++) {
      const step = steps[i];
      runtime.statusText = `[${i + 1}/${steps.length}] ${step.label}`;
      const code = await runRepoPython(repoRoot, step.args, step.label);
      if (code === 0) {
        ok += 1;
        await recordApkOpFromLabel(step.label);
      } else {
        failed += 1;
        appendLog(`${step.label}: код ${code}`, "stderr");
        if (stopOnError) break;
      }
    }
    runtime.statusText = `готово: ${ok} ok, ${failed} ошибок`;
    if (refresh && cfg.getProjectRoot()) await cfg.refreshProject();
    return { ok, failed, total: steps.length, code: failed === 0 ? 0 : 1 };
  } catch (e) {
    appendLog(String(e), "stderr");
    runtime.statusText = "ошибка пакетного запуска";
    return { ok, failed: failed + 1, total: steps.length, code: -1 };
  } finally {
    runtime.busy = false;
  }
}

export async function runCommand(
  args: string[],
  label: string,
  refresh = true,
  goLog = false,
) {
  const repoRoot = cfg.getRepoRoot();
  if (!repoRoot || runtime.busy) return -1;
  runtime.busy = true;
  runtime.cmdProgress = 0;
  runtime.statusText = label;
  if (goLog) cfg.setTab("log");
  try {
    const code = await runRepoPython(repoRoot, args, label);
    if (code === 0) await recordApkOpFromLabel(label);
    runtime.statusText = code === 0 ? `${label}: ok` : `${label}: код ${code}`;
    if (refresh && cfg.getProjectRoot()) await cfg.refreshProject();
    return code;
  } catch (e) {
    appendLog(String(e), "stderr");
    runtime.statusText = `${label}: ошибка`;
    return -1;
  } finally {
    runtime.busy = false;
  }
}

export async function stopCommand() {
  try {
    const stopped = await cancelProcess();
    if (stopped) {
      appendLog("[gui] команда прервана", "stderr");
      runtime.statusText = "прервано";
    }
  } catch (e) {
    appendLog(String(e), "stderr");
  }
}

export async function setupCommandListeners() {
  await listen<{ stream: string; line: string }>("command-line", (ev) => {
    appendLog(ev.payload.line, ev.payload.stream);
  });
  await listen<{ cancelled?: boolean }>("command-finished", (ev) => {
    runtime.busy = false;
    if (ev.payload.cancelled) runtime.statusText = "прервано";
  });
}
