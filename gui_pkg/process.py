from __future__ import annotations

import sys
from pathlib import Path

from PyQt6.QtCore import QObject, QProcess, pyqtSignal

from gui_pkg.config import REPO_ROOT


_COMMAND_TITLES = (
    ("fill", "Перевод по словарю"),
    ("collect", "Сбор строк в словарь"),
    ("layout inject", "Вынос текста из разметки"),
    ("sort", "Сортировка словаря"),
    ("audit", "Проверка словаря"),
    ("fix date formats", "Исправление форматов дат"),
    ("apply conflicts", "Сохранение решений в словарь"),
    ("merge pending", "Перенос очереди в словарь"),
    ("apk decompile", "Распаковка"),
    ("apk build", "Сборка"),
    ("rro build", "Сборка RRO"),
    ("rro pack", "Сборка пакета RRO"),
    ("rro install", "Установка RRO на ГУ"),
    ("apk push", "Установка на устройство"),
    ("apk pull-framework", "Загрузка framework-res"),
    ("apk pull-apks", "Загрузка APK с устройства"),
    ("apk pull", "Копия с устройства"),
    ("apk setup", "Установка инструментов"),
)


def command_title(label: str) -> str:
    """Название команды для человека: метки шагов служат ещё и ключами в коде."""
    for prefix, title in _COMMAND_TITLES:
        if label.startswith(prefix):
            return title + label[len(prefix):]
    return label


class ProcessController(QObject):
    line_received = pyqtSignal(str, str)
    started = pyqtSignal(str)
    finished = pyqtSignal(int)
    batch_finished = pyqtSignal(object, bool)  # (code, label, log tail) or None, cancelled
    status_changed = pyqtSignal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._process = QProcess(self)
        self._process.setProcessChannelMode(QProcess.ProcessChannelMode.SeparateChannels)
        self._process.readyReadStandardOutput.connect(self._on_stdout)
        self._process.readyReadStandardError.connect(self._on_stderr)
        self._process.finished.connect(self._on_finished)
        self._process.errorOccurred.connect(self._on_error)
        self._queue: list[tuple[list[str], str, str | None, str | Path | None]] = []
        self._running = False
        self._current_label = ""
        self._last_lines: list[str] = []
        self._output = {"stdout": b"", "stderr": b""}
        self._failure: tuple[int, str, str] | None = None
        self._cancelled = False
        self._stop_on_error = False

    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def current_label(self) -> str:
        return self._current_label

    def enqueue(self, args: list[str], label: str) -> None:
        self._queue.append((args, label, None, None))
        if not self._running:
            self._start_next()

    def run_single(self, args: list[str], label: str) -> None:
        self.run_steps([(args, label)])

    def run_steps(self, steps: list[tuple[list[str], str]], *, stop_on_error: bool = False) -> None:
        if steps:
            self._replace_queue(
                [(args, label, None, None) for args, label in steps],
                stop_on_error=stop_on_error,
            )

    def enqueue_program(
        self,
        program: str,
        args: list[str],
        label: str,
        *,
        cwd: str | Path | None = None,
    ) -> None:
        self._queue.append((args, label, program, cwd))
        if not self._running:
            self._start_next()

    def run_program(
        self,
        program: str,
        args: list[str],
        label: str,
        *,
        cwd: str | Path | None = None,
    ) -> None:
        self._replace_queue([(args, label, program, cwd)])

    def _replace_queue(
        self,
        queue: list[tuple[list[str], str, str | None, str | Path | None]],
        *,
        stop_on_error: bool = False,
    ) -> None:
        self._queue = queue
        self._stop_on_error = stop_on_error
        self._failure = None
        if self._running:
            self._stop_current()
        else:
            self._start_next()

    def _start_next(self) -> None:
        args, label, program, cwd = self._queue.pop(0)
        self._current_label = label
        self._last_lines = []
        self._running = True
        self.started.emit(label)
        if self._cancelled:
            self._finish_step(-1)
            return
        self.status_changed.emit(f"{command_title(label)}…")
        work_dir = str(cwd) if cwd else str(REPO_ROOT)
        self._process.setWorkingDirectory(work_dir)
        if program:
            self._process.start(program, args)
        else:
            self._process.start(sys.executable, args)

    def _on_stdout(self) -> None:
        self._read_output("stdout", bytes(self._process.readAllStandardOutput()))

    def _on_stderr(self) -> None:
        self._read_output("stderr", bytes(self._process.readAllStandardError()))

    def _read_output(self, stream: str, data: bytes, *, flush: bool = False) -> None:
        lines = (self._output[stream] + data).split(b"\n")
        tail = lines.pop()
        self._output[stream] = b"" if flush else tail
        if flush and tail:
            lines.append(tail)
        for raw in lines:
            self._emit_line(raw.removesuffix(b"\r").decode("utf-8", errors="replace"), stream)

    def _emit_line(self, line: str, stream: str) -> None:
        self._last_lines.append(line)
        if len(self._last_lines) > 50:
            self._last_lines.pop(0)
        self.line_received.emit(line, stream)

    def _on_finished(self, exit_code: int, status: QProcess.ExitStatus) -> None:
        self._on_stdout()
        self._on_stderr()
        for stream in self._output:
            self._read_output(stream, b"", flush=True)
        if status == QProcess.ExitStatus.CrashExit and exit_code == 0:
            exit_code = -1
        self._finish_step(exit_code)

    def _finish_step(self, exit_code: int) -> None:
        if not self._cancelled:
            if exit_code:
                self._failure = (exit_code, self._current_label, self.last_lines_text())
                if self._stop_on_error:
                    self.discard_pending()
            self.finished.emit(exit_code)

        cancelled = self._cancelled
        self._cancelled = False
        if self._queue:
            self._start_next()
            return

        failure = self._failure
        self._failure = None
        self._stop_on_error = False
        self._running = False
        status = "Прервано" if cancelled else "Ошибка" if failure else "Готово"
        self.status_changed.emit(status)
        self.batch_finished.emit(failure, cancelled)

    def _on_error(self, error: QProcess.ProcessError) -> None:
        # FailedToStart не даёт finished(): без этого GUI навсегда остаётся
        # в состоянии «выполняется» — прогресс крутится, кнопки заблокированы.
        if error != QProcess.ProcessError.FailedToStart or not self._running:
            return
        if not self._cancelled:
            self.discard_pending()
            self._emit_line(
                f"Не удалось запустить: {self._current_label} — {self._process.errorString()}",
                "stderr",
            )
        self._finish_step(-1)

    def _stop_current(self) -> None:
        self._cancelled = True
        if self._process.state() != QProcess.ProcessState.NotRunning:
            self._process.kill()

    def discard_pending(self) -> None:
        self._queue.clear()

    def kill(self) -> None:
        if self._running:
            self.discard_pending()
            self._stop_current()

    def last_lines_text(self) -> str:
        return "\n".join(self._last_lines[-15:])
