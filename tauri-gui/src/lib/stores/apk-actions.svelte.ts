import {
  apkBuildArgs,
  apkDecompileArgs,
  apkPushArgs,
  apkPushModuleArgs,
  apkSetupArgs,
  fillArgs,
  layoutArgs,
  loadModuleApkInfo,
  openPathInExplorer,
  pickApkFile,
  pickSigningKey,
  pickSrcFolder,
  type LayoutMode,
} from "../commands";
import { closeCtxMenu } from "./app-ui.svelte";
import { runCollect } from "./fill-actions.svelte";
import {
  checkToolchain,
  getSelectedMod,
  persistCustomKeys,
  project,
  setCustomSigningKey,
  targetSrcModules,
} from "./project-session.svelte";
import { appendLog, runCommand, runCommandBatch } from "./runtime.svelte";
import type { ModuleRow } from "../types";

export const apk = $state({
  layoutMode: "inject" as LayoutMode,
  layoutScope: "module" as "module" | "project",
  layoutDryRun: false,
  layoutKeyPrefix: "hw",
  signProfile: "deepal",
  removeSrcAfterBuild: false,
  pushPackage: "",
  signedApkHint: null as string | null,
});

export function setLayoutMode(v: LayoutMode) {
  apk.layoutMode = v;
}
export function setLayoutScope(v: "module" | "project") {
  apk.layoutScope = v;
}
export function setLayoutDryRun(v: boolean) {
  apk.layoutDryRun = v;
}
export function setLayoutKeyPrefix(v: string) {
  apk.layoutKeyPrefix = v;
}
export function setSignProfile(v: string) {
  apk.signProfile = v;
}
export function setRemoveSrcAfterBuild(v: boolean) {
  apk.removeSrcAfterBuild = v;
}
export function setPushPackage(v: string) {
  apk.pushPackage = v;
}

export async function runLayout() {
  if (!project.projectRoot) return;
  const mod = getSelectedMod();
  if (apk.layoutScope === "module") {
    if (!mod || mod.kind !== "src") return;
  }
  const args = layoutArgs({
    mode: apk.layoutMode,
    projectRoot: project.projectRoot,
    modulePath: apk.layoutScope === "module" ? mod!.path : undefined,
    dryRun: apk.layoutDryRun,
    keyPrefix: apk.layoutKeyPrefix,
  });
  const label =
    apk.layoutMode === "report"
      ? "layout report"
      : apk.layoutMode === "inplace"
        ? "layout inplace"
        : apk.layoutDryRun
          ? "layout inject (dry-run)"
          : "layout inject";
  await runCommand(args, label);
}

export async function runFullPass(fillNoOverwrite: boolean) {
  const mod = getSelectedMod();
  if (!mod || mod.kind !== "src") return;
  if (
    !confirm(
      `Полный проход для «${mod.display}»?\n\n` +
      "1) layout inject → strings.xml\n" +
      "2) fill (только словарь)\n" +
      "3) collect",
    )
  ) {
    return;
  }
  const layoutCode = await runCommand(
    layoutArgs({
      mode: "inject",
      projectRoot: project.projectRoot,
      modulePath: mod.path,
      keyPrefix: apk.layoutKeyPrefix,
    }),
    "full pass: layout inject",
  );
  if (layoutCode !== 0) return;
  const fillCode = await runCommand(
    fillArgs("library-only", project.projectRoot, mod.path, { noOverwrite: fillNoOverwrite }),
    "full pass: fill",
  );
  if (fillCode !== 0) return;
  await runCollect("module", mod);
}

function allApkOnlyModules(): ModuleRow[] {
  return project.modules.filter((m) => m.kind === "apk" && m.path);
}

function allSrcModules(): ModuleRow[] {
  return project.modules.filter((m) => m.kind === "src");
}

function buildOptsForCurrentSign() {
  return {
    sign: apk.signProfile,
    pk8: apk.signProfile === "custom" ? project.customPk8.trim() : undefined,
    x509: apk.signProfile === "custom" ? project.customX509.trim() : undefined,
    removeSrc: apk.removeSrcAfterBuild,
  };
}

function ensureCustomSignKeys(): boolean {
  if (apk.signProfile !== "custom") return true;
  if (project.customPk8.trim() && project.customX509.trim()) return true;
  appendLog("Укажите пути к .pk8 и .x509.pem", "stderr");
  return false;
}

export async function runDecompile(modOverride?: ModuleRow) {
  const mod = modOverride ?? getSelectedMod();
  if (!mod) return;
  const apkPath = mod.kind === "apk" ? mod.path : mod.apk_path;
  if (!apkPath) {
    appendLog("Нет APK для распаковки", "stderr");
    return;
  }
  await runCommand(apkDecompileArgs(apkPath), "apk decompile");
}

export async function runDecompileAll() {
  if (!project.projectRoot) return;
  const mods = allApkOnlyModules();
  if (mods.length === 0) {
    appendLog("Нет APK без *_src для распаковки", "stderr");
    return;
  }
  if (
    !confirm(
      `Распаковать все APK в проекте?\n\n` +
      `Модулей: ${mods.length}\n` +
      `Папка: ${project.projectRoot}\n\n` +
      `Существующие *_src не перезаписываются (apktool --no-force).`,
    )
  ) {
    return;
  }
  const steps = mods.map((mod) => ({
    args: apkDecompileArgs(mod.path, { noForce: true }),
    label: `apk decompile ${mod.display}`,
  }));
  await runCommandBatch(steps, { goLog: true });
}

function moduleListLabel(mods: ModuleRow[], limit = 8): string {
  const lines = mods.slice(0, limit).map((m) => m.display);
  if (mods.length > limit) lines.push(`… (+${mods.length - limit})`);
  return lines.join("\n");
}

export async function runBuild(modOverride?: ModuleRow, srcPath?: string) {
  if (srcPath) {
    const mod = modOverride ?? getSelectedMod();
    if (
      apk.signProfile === "custom" &&
      (!project.customPk8.trim() || !project.customX509.trim())
    ) {
      appendLog("Укажите пути к .pk8 и .x509.pem", "stderr");
      return;
    }
    if (apk.removeSrcAfterBuild) {
      if (
        !confirm(
          `Удалить папку исходников после сборки?\n\n${srcPath}\n\nПапка будет удалена после подписи.`,
        )
      ) {
        return;
      }
    }
    persistCustomKeys(project.customPk8, project.customX509);
    const label = mod ? `apk build ${mod.display}` : `apk build ${srcPath.split("/").pop()}`;
    await runCommand(
      apkBuildArgs(srcPath, {
        sign: apk.signProfile,
        pk8: apk.signProfile === "custom" ? project.customPk8.trim() : undefined,
        x509: apk.signProfile === "custom" ? project.customX509.trim() : undefined,
        removeSrc: apk.removeSrcAfterBuild,
      }),
      label,
      true,
    );
    if (!modOverride && mod) await refreshModuleApkInfo();
    return;
  }
  await runBuildModules(targetSrcModules(modOverride ?? null));
}

async function runBuildModules(mods: ModuleRow[]) {
  if (!mods.length) {
    appendLog("Отметьте модули чекбоксом слева или выберите распакованный *_src", "stderr");
    return;
  }
  if (!ensureCustomSignKeys()) return;
  const removeWarn = apk.removeSrcAfterBuild
    ? `\n\n⚠ После сборки папки *_src будут УДАЛЕНЫ (${mods.length} шт.)!`
    : "";
  if (
    !confirm(
      `Собрать ${mods.length} модул(ей)?\nПодпись: ${apk.signProfile}${removeWarn}\n\n${moduleListLabel(mods)}`,
    )
  ) {
    return;
  }
  persistCustomKeys(project.customPk8, project.customX509);
  const opts = buildOptsForCurrentSign();
  const steps = mods.map((mod) => ({
    args: apkBuildArgs(mod.path, opts),
    label: `apk build ${mod.display}`,
  }));
  if (steps.length === 1) {
    await runCommand(steps[0].args, steps[0].label, true);
  } else {
    await runCommandBatch(steps, { goLog: true, stopOnError: true });
  }
  await refreshModuleApkInfo();
}

export async function runBuildAndPush(modOverride?: ModuleRow) {
  const mods = targetSrcModules(modOverride ?? null);
  if (!mods.length) {
    appendLog("Отметьте модули чекбоксом слева или выберите распакованный *_src", "stderr");
    return;
  }
  if (!ensureCustomSignKeys()) return;
  const removeWarn = apk.removeSrcAfterBuild
    ? `\n\n⚠ Папки *_src будут удалены после сборки (${mods.length} шт.)!`
    : "";
  if (
    !confirm(
      `Собрать и запушить ${mods.length} модул(ей)?\n\n` +
        `1) apktool b + подпись (${apk.signProfile})\n` +
        `2) adb push\n\n${moduleListLabel(mods)}${removeWarn}`,
    )
  ) {
    return;
  }
  persistCustomKeys(project.customPk8, project.customX509);
  const opts = buildOptsForCurrentSign();
  const steps = mods.flatMap((mod) => [
    { args: apkBuildArgs(mod.path, opts), label: `apk build ${mod.display}` },
    { args: apkPushModuleArgs(mod.path), label: `apk push ${mod.display}` },
  ]);
  await runCommandBatch(steps, { goLog: true, stopOnError: true });
  await refreshModuleApkInfo();
}

export async function runBuildFolder() {
  const folder = await pickSrcFolder(project.projectRoot || undefined);
  if (!folder) return;
  await runBuild(undefined, folder);
}

export async function runBuildAll() {
  if (!project.projectRoot) return;
  if (!ensureCustomSignKeys()) return;
  const mods = allSrcModules();
  if (mods.length === 0) {
    appendLog("Нет распакованных *_src для сборки", "stderr");
    return;
  }
  const removeWarn = apk.removeSrcAfterBuild
    ? `\n\n⚠ После сборки папки *_src будут УДАЛЕНЫ (${mods.length} шт.)!`
    : "";
  if (
    !confirm(
      `Собрать все модули в проекте?\n\n` +
      `Модулей: ${mods.length}\n` +
      `Подпись: ${apk.signProfile}${removeWarn}`,
    )
  ) {
    return;
  }
  persistCustomKeys(project.customPk8, project.customX509);
  const opts = buildOptsForCurrentSign();
  const steps = mods.map((mod) => ({
    args: apkBuildArgs(mod.path, opts),
    label: `apk build ${mod.display}`,
  }));
  await runCommandBatch(steps, { goLog: true });
}

export async function runPushAll() {
  if (!project.projectRoot) return;
  const mods = allSrcModules();
  if (mods.length === 0) {
    appendLog("Нет распакованных *_src для push", "stderr");
    return;
  }
  if (
    !confirm(
      `Push signed APK для всех модулей?\n\n` +
      `Модулей: ${mods.length}\n` +
      `adb root + remount + push (package из AndroidManifest каждого модуля)`,
    )
  ) {
    return;
  }
  const steps = mods.map((mod) => ({
    args: apkPushModuleArgs(mod.path),
    label: `apk push ${mod.display}`,
  }));
  await runCommandBatch(steps, { goLog: true });
}

export async function runDecompileOtherApk() {
  const apkPath = await pickApkFile(project.projectRoot || undefined);
  if (!apkPath) return;
  await runCommand(apkDecompileArgs(apkPath), "apk decompile");
}

export async function pickCustomKey(kind: "pk8" | "x509") {
  const path = await pickSigningKey(kind);
  if (!path) return;
  setCustomSigningKey(kind, path);
}

export async function refreshModuleApkInfo() {
  const mod = getSelectedMod();
  if (!mod || mod.kind !== "src") {
    apk.signedApkHint = null;
    return;
  }
  try {
    const info = await loadModuleApkInfo(mod.path);
    if (info.package && !apk.pushPackage) apk.pushPackage = info.package;
    apk.signedApkHint = info.signed_apk;
  } catch {
    apk.signedApkHint = null;
  }
}

export async function fillPackageFromModule() {
  const mod = getSelectedMod();
  if (!mod || mod.kind !== "src") return;
  const info = await loadModuleApkInfo(mod.path);
  apk.pushPackage = info.package || "";
  apk.signedApkHint = info.signed_apk;
  if (!apk.pushPackage) appendLog("package не найден в AndroidManifest.xml", "stderr");
}

export async function runPushApk(modOverride?: ModuleRow) {
  const mods = targetSrcModules(modOverride ?? null);
  if (!mods.length) {
    appendLog("Отметьте модули чекбоксом слева или выберите распакованный *_src", "stderr");
    return;
  }
  if (
    !confirm(
      `Push signed APK для ${mods.length} модул(ей)?\n\nadb root + remount + push\n\n${moduleListLabel(mods)}`,
    )
  ) {
    return;
  }
  const steps = mods.map((mod) => ({
    args: apkPushModuleArgs(mod.path),
    label: `apk push ${mod.display}`,
  }));
  if (steps.length === 1) {
    await runCommand(steps[0].args, steps[0].label, true);
  } else {
    await runCommandBatch(steps, { goLog: true, stopOnError: true });
  }
}

export async function runPushApkFile() {
  const apkPath = await pickApkFile(project.projectRoot || undefined);
  if (!apkPath) return;
  const pkg = apk.pushPackage.trim();
  if (!pkg) {
    appendLog("Укажите package name", "stderr");
    return;
  }
  if (!confirm(`Push APK на устройство?\n\n${apkPath}\npackage: ${pkg}\nadb root + remount + push`)) {
    return;
  }
  await runCommand(apkPushArgs(pkg, { apkPath }), `apk push file`);
}

export async function runSetupTools() {
  await runCommand(apkSetupArgs(), "setup_apk_tools", false);
  await checkToolchain();
}

export async function openModuleFolder(mod?: ModuleRow) {
  const m = mod ?? getSelectedMod();
  if (!m) return;
  try {
    await openPathInExplorer(m.path);
  } catch (e) {
    appendLog(String(e), "stderr");
  }
  closeCtxMenu();
}

export async function openValuesRuFolder(mod?: ModuleRow) {
  const m = mod ?? getSelectedMod();
  if (!m || m.kind !== "src") return;
  try {
    await openPathInExplorer(`${m.path}/res/values-ru`);
  } catch (e) {
    appendLog(String(e), "stderr");
  }
  closeCtxMenu();
}

export async function openApkInExplorer(mod?: ModuleRow) {
  const m = mod ?? getSelectedMod();
  if (!m) return;
  const apkPath = m.kind === "apk" ? m.path : m.apk_path;
  if (!apkPath) {
    appendLog("APK не найден", "stderr");
    return;
  }
  try {
    await openPathInExplorer(apkPath);
  } catch (e) {
    appendLog(String(e), "stderr");
  }
  closeCtxMenu();
}

export async function openValuesFolder(mod?: ModuleRow) {
  const m = mod ?? getSelectedMod();
  if (!m || m.kind !== "src") return;
  try {
    const en = `${m.path}/res/values-en`;
    await openPathInExplorer(en);
  } catch {
    try {
      await openPathInExplorer(`${m.path}/res/values`);
    } catch (e) {
      appendLog(String(e), "stderr");
    }
  }
  closeCtxMenu();
}
