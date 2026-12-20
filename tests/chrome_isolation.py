"""Eng begrenzte Chrome-Ausnahme fuer genau zwei Browser-Testdateien.

Chrome wird ueber ``MANIFEST_TEST_CHROME`` oder Standardinstallationsorte
erkannt. Der Guard akzeptiert ausschliesslich diese eine ``chrome.exe``
ausserhalb von Projekt- und Isolationsroot. Nur Testinfrastruktur: keine eigene
Netzwerkverbindung und kein Prozessstart ausser ueber den validierten
subprocess.run-Pfad. Direkte Popen-, Shell- und sonstige Process-Aufrufe
bleiben blockiert.
"""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import threading
import time
from urllib.parse import unquote, urlsplit

CHROME_ENV = "MANIFEST_TEST_CHROME"


def _chrome_candidates() -> list[Path]:
    configured = os.environ.get(CHROME_ENV, "").strip()
    if configured:
        candidate = Path(configured).expanduser()
        return [candidate] if candidate.is_absolute() else []

    candidates = []
    for name in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
        base = os.environ.get(name, "").strip()
        if base:
            candidates.append(Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe")
    candidates.append(
        Path.home() / "AppData" / "Local" / "Google" / "Chrome" / "Application" / "chrome.exe"
    )
    located = shutil.which("chrome.exe") or shutil.which("chrome")
    if located:
        candidates.append(Path(located))
    return candidates


def detect_chrome_executable() -> Path | None:
    """Ermittelt genau eine vorhandene Chrome-EXE, ohne sie zu starten."""
    for candidate in _chrome_candidates():
        try:
            path = candidate.resolve(strict=True)
        except (OSError, RuntimeError):
            continue
        if path.name.lower() == "chrome.exe" and path.is_file():
            return path
    return None


CHROME_EXECUTABLE = detect_chrome_executable()
ALLOWED_TEST_FILE_NAMES = (
    "test_load_rule_reference.py",
    "test_phase8_corrections_browser.py",
)
ALLOWED_FLAGS = {
    "--headless", "--disable-gpu", "--disable-background-networking",
    "--allow-file-access-from-files", "--no-first-run", "--dump-dom",
}
PROXY_ENV_NAMES = {
    "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY",
    "http_proxy", "https_proxy", "all_proxy", "no_proxy",
}


def _is_within(path: Path, root: Path) -> bool:
    try:
        return os.path.commonpath([
            os.path.normcase(str(path.resolve(strict=False))),
            os.path.normcase(str(root.resolve(strict=False))),
        ]) == os.path.normcase(str(root.resolve(strict=False)))
    except (OSError, ValueError):
        return False


class _JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_int64),
        ("PerJobUserTimeLimit", ctypes.c_int64),
        ("LimitFlags", ctypes.c_uint32),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", ctypes.c_uint32),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", ctypes.c_uint32),
        ("SchedulingClass", ctypes.c_uint32),
    ]


class _IO_COUNTERS(ctypes.Structure):
    _fields_ = [(name, ctypes.c_uint64) for name in (
        "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
        "ReadTransferCount", "WriteTransferCount", "OtherTransferCount",
    )]


class _JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _JOBOBJECT_BASIC_LIMIT_INFORMATION),
        ("IoCounters", _IO_COUNTERS),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


class ChromeGuard:
    def __init__(self, subprocess_module, *, root_provider, project_root: Path,
                 error_class, blocked_process) -> None:
        self.subprocess = subprocess_module
        self.root_provider = root_provider
        self.project_root = project_root.resolve()
        self.allowed_test_files = {
            (self.project_root / "tests" / name).resolve()
            for name in ALLOWED_TEST_FILE_NAMES
        }
        self.error_class = error_class
        self.blocked_process = blocked_process
        self.original_run = subprocess_module.run
        self.original_popen = subprocess_module.Popen
        self.state = threading.local()

    def _error(self, message: str) -> None:
        raise self.error_class(f"ABBRUCH Chrome-Isolation: {message}")

    def _root(self) -> Path:
        root = self.root_provider()
        if root is None:
            self._error("Strict-Isolation-Root fehlt")
        return root.resolve()

    def _test_file(self) -> Path:
        frame = sys._getframe(2)
        while frame is not None:
            candidate = Path(frame.f_code.co_filename).resolve(strict=False)
            if candidate in self.allowed_test_files:
                return candidate
            frame = frame.f_back
        self._error("Aufruf stammt nicht aus einer freigegebenen Browser-Testdatei")

    def _log(self, event: str, **data) -> None:
        directory = self._root() / "output" / "browser_section"
        directory.mkdir(parents=True, exist_ok=True)
        record = {"time": time.time(), "event": event, **data}
        with (directory / "process_log.jsonl").open("a", encoding="utf-8") as output:
            output.write(json.dumps(record, ensure_ascii=False) + "\n")

    def _command(self, args, kwargs) -> list[str]:
        command = args[0] if args else kwargs.get("args")
        if not isinstance(command, (list, tuple)) or len(command) < 2:
            self._error("Chrome-Aufruf muss eine Argumentliste enthalten")
        if not all(isinstance(item, str) for item in command):
            self._error("Chrome-Argumente muessen Text sein")
        if kwargs.get("shell"):
            self._error("Shell-Ausfuehrung ist verboten")
        if "executable" in kwargs or "env" in kwargs or "creationflags" in kwargs:
            self._error("executable/env/creationflags sind im Chrome-Aufruf nicht erlaubt")
        return list(command)

    def _validate(self, command: list[str], kwargs) -> dict:
        test_file = self._test_file()
        root = self._root()
        pytest_root = (root / "pytest").resolve()
        executable = Path(command[0]).resolve(strict=False)
        expected = (
            CHROME_EXECUTABLE.resolve(strict=False)
            if CHROME_EXECUTABLE is not None else None
        )
        if (
            expected is None
            or executable != expected
            or not executable.is_file()
            or executable.name.lower() != "chrome.exe"
        ):
            self._error(
                f"Nur die ueber {CHROME_ENV} oder Standardpfade erkannte chrome.exe ist erlaubt"
            )
        if _is_within(executable, root) or _is_within(executable, self.project_root):
            self._error("Chrome muss ausserhalb von Projekt- und Isolationsroot installiert sein")
        if kwargs.get("cwd") and not _is_within(Path(kwargs["cwd"]), root):
            self._error("Arbeitsverzeichnis liegt ausserhalb des Isolation-Roots")

        profile_args = [item for item in command[1:] if item.startswith("--user-data-dir=")]
        if len(profile_args) != 1:
            self._error("Genau ein temporäres user-data-dir ist erforderlich")
        profile = Path(profile_args[0].split("=", 1)[1]).resolve(strict=False)
        if profile.name != "profile" or not _is_within(profile, pytest_root) or profile == pytest_root:
            self._error("Browserprofil muss ein frisches Verzeichnis 'profile' unter pytest sein")
        if profile.exists() and any(profile.iterdir()):
            self._error("Browserprofil ist nicht frisch; reale Sitzungen sind verboten")

        pages = [item for item in command[1:] if not item.startswith("--")]
        if len(pages) != 1 or command[-1] != pages[0]:
            self._error("Genau eine lokale HTML-Datei als letztes Argument ist erforderlich")
        parsed = urlsplit(pages[0])
        if parsed.scheme.lower() != "file" or parsed.netloc not in ("", "localhost"):
            self._error("Externe URLs und Nicht-file-Ressourcen sind verboten")
        raw_path = unquote(parsed.path)
        if os.name == "nt" and len(raw_path) >= 3 and raw_path[0] == "/" and raw_path[2] == ":":
            raw_path = raw_path[1:]
        page = Path(raw_path).resolve(strict=False)
        expected_name = "reference.html" if test_file.name == "test_load_rule_reference.py" else "index.html"
        if page.name != expected_name or page.suffix.lower() != ".html" or not page.is_file():
            self._error(f"Erwartet wird die vorhandene lokale Datei {expected_name}")
        if not _is_within(page, pytest_root):
            self._error("HTML-Testressource liegt ausserhalb des pytest-Roots")

        seen = set()
        for argument in command[1:-1]:
            if argument in seen:
                self._error(f"Doppeltes Chrome-Argument: {argument}")
            seen.add(argument)
            if argument in ALLOWED_FLAGS or argument == "--virtual-time-budget=15000":
                continue
            if argument.startswith("--user-data-dir="):
                continue
            self._error(f"Nicht freigegebenes Chrome-Argument: {argument}")

        info = {
            "test_file": str(test_file), "root": str(root), "profile": str(profile),
            "page": str(page), "executable": str(executable),
            "executable_sha256": hashlib.sha256(executable.read_bytes()).hexdigest(),
        }
        self._log("validated", command=command, **info)
        return info

    def _sanitized(self, command: list[str], kwargs) -> tuple[list[str], dict, dict]:
        info = self._validate(command, kwargs)
        root = Path(info["root"])
        profile = Path(info["profile"])
        suffix = profile.parent.name
        cache_dir = profile / "Cache"
        download_dir = root / "downloads" / suffix
        crash_dir = root / "crash_dumps" / suffix
        tmp_dir = root / "tmp" / suffix
        for directory in (cache_dir, download_dir, crash_dir, tmp_dir):
            directory.mkdir(parents=True, exist_ok=True)

        mandatory = [
            "--disable-component-update", "--disable-background-downloads",
            "--disable-client-side-phishing-detection", "--disable-sync",
            "--disable-default-apps", "--disable-extensions", "--disable-plugins",
            "--disable-java", "--disable-remote-fonts", "--disable-translate",
            "--disable-notifications", "--disable-geolocation", "--disable-cast",
            "--disable-dial", "--disable-mdns", "--disable-quic", "--disable-webrtc",
            "--dns-prefetch-disable", "--dns-over-https=off",
            "--host-resolver-rules=MAP * ~NOTFOUND",
            "--proxy-server=http://127.0.0.1:9", "--proxy-bypass-list=<-loopback>",
            "--disable-breakpad", "--disable-crash-reporter", "--noerrdialogs",
            "--no-default-browser-check", "--no-service-autorun",
            "--disable-session-crashed-bubble", "--disable-infobars",
            "--disable-save-password-bubble", "--password-store=basic", "--incognito",
            f"--disk-cache-dir={cache_dir}",
            f"--download-default-directory={download_dir}",
            f"--crash-dumps-dir={crash_dir}",
        ]
        sanitized_command = command[:-1] + mandatory + command[-1:]

        env = {
            key: value for key, value in os.environ.items()
            if key not in PROXY_ENV_NAMES
            and key.upper() != CHROME_ENV
            and not key.upper().startswith(("CHROME_", "CHROMIUM_", "GOOGLE_"))
        }
        local_app_data = profile / "LocalAppData"
        app_data = profile / "AppData"
        local_app_data.mkdir(parents=True, exist_ok=True)
        app_data.mkdir(parents=True, exist_ok=True)
        env.update({
            "TMP": str(tmp_dir), "TEMP": str(tmp_dir),
            "USERPROFILE": str(profile), "HOME": str(profile),
            "LOCALAPPDATA": str(local_app_data), "APPDATA": str(app_data),
        })
        sanitized_kwargs = dict(kwargs)
        sanitized_kwargs.update({
            "env": env, "cwd": str(profile.parent), "shell": False,
        })
        self._log(
            "sanitized", command=sanitized_command, cwd=str(profile.parent),
            tmp=str(tmp_dir), downloads=str(download_dir), cache=str(cache_dir),
            crash_dumps=str(crash_dir), **info,
        )
        return sanitized_command, sanitized_kwargs, info

    def _new_job(self):
        if os.name != "nt":
            self._error("Jobobjekt-Isolation ist nur unter Windows verfuegbar")
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
        kernel.CreateJobObjectW.restype = ctypes.c_void_p
        kernel.SetInformationJobObject.argtypes = [
            ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32,
        ]
        kernel.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        handle = kernel.CreateJobObjectW(None, None)
        if not handle:
            self._error(f"CreateJobObjectW fehlgeschlagen: {ctypes.get_last_error()}")
        info = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        info.BasicLimitInformation.LimitFlags = 0x2000  # KILL_ON_JOB_CLOSE
        approved = kernel.SetInformationJobObject(
            handle, 9, ctypes.byref(info), ctypes.sizeof(info)
        )
        if not approved:
            kernel.CloseHandle(handle)
            self._error(f"Joblimit konnte nicht gesetzt werden: {ctypes.get_last_error()}")
        return kernel, handle

    def install(self, monkeypatch) -> None:
        guard = self

        class _BlockedPopen(guard.original_popen):
            def __init__(popen_self, *args, **kwargs):
                if not getattr(guard.state, "run_allowed", False):
                    guard.blocked_process()
                command_line = guard._command(args, kwargs)
                command, sanitized_kwargs, info = guard._sanitized(command_line, kwargs)
                kernel = None
                job = None
                try:
                    super().__init__(command, **sanitized_kwargs)
                    kernel, job = guard._new_job()
                    assigned = kernel.AssignProcessToJobObject(job, popen_self._handle)
                    if not assigned:
                        guard._error(
                            f"AssignProcessToJobObject fehlgeschlagen: {ctypes.get_last_error()}"
                        )
                    guard.state.jobs.append((kernel, job, popen_self.pid, info))
                    guard._log("started", pid=popen_self.pid, command=command, **info)
                except Exception:
                    if kernel is not None and job is not None:
                        kernel.CloseHandle(job)
                    else:
                        try:
                            popen_self.kill()
                        except Exception:
                            pass
                    try:
                        popen_self.wait(timeout=10)
                    except Exception:
                        pass
                    guard._log("start_failed", command=command, **info)
                    raise

        def guarded_run(*args, **kwargs):
            command = guard._command(args, kwargs)
            guard._validate(command, kwargs)
            guard.state.jobs = []
            guard.state.run_allowed = True
            try:
                return guard.original_run(*args, **kwargs)
            finally:
                guard.state.run_allowed = False
                jobs = list(getattr(guard.state, "jobs", []))
                guard.state.jobs = []
                failure = None
                for kernel, job, pid, info in reversed(jobs):
                    try:
                        if not kernel.CloseHandle(job):
                            guard._error(
                                f"Jobhandle konnte nicht geschlossen werden: {ctypes.get_last_error()}"
                            )
                        guard._log("job_closed", pid=pid, **info)
                    except Exception as exc:
                        failure = failure or exc
                        try:
                            guard._log("job_close_failed", pid=pid, error=str(exc), **info)
                        except Exception:
                            pass
                if failure is not None:
                    raise failure

        monkeypatch.setattr(self.subprocess, "Popen", _BlockedPopen)
        monkeypatch.setattr(self.subprocess, "run", guarded_run)


def install(*, monkeypatch, subprocess_module, root_provider, project_root: Path,
            error_class, blocked_process) -> ChromeGuard:
    guard = ChromeGuard(
        subprocess_module,
        root_provider=root_provider,
        project_root=project_root,
        error_class=error_class,
        blocked_process=blocked_process,
    )
    guard.install(monkeypatch)
    return guard
