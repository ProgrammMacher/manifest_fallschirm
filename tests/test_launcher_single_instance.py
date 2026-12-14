"""Launcher-Integration: Single-Instance-Guard vor Secrets/DB/Waitress."""

from __future__ import annotations

import ast
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = ROOT / "manifest_launcher.py"

FAKE_WAITRESS = '''\
import os
import time


def serve(app, **kwargs):
    marker = os.environ.get("TEST_SERVE_MARKER")
    if marker:
        with open(marker, "a", encoding="utf-8") as handle:
            handle.write(str(os.getpid()) + "\\n")
    if os.environ.get("TEST_SERVE_MODE") == "hold":
        stop_file = os.environ.get("TEST_STOP_FILE", "")
        deadline = time.time() + 30
        while time.time() < deadline:
            if stop_file and os.path.exists(stop_file):
                break
            time.sleep(0.05)
'''

WRAPPER = '''\
import ctypes
import os
import runpy
import socket
import subprocess
import sys
from pathlib import Path


def _record(env_name, text):
    path = os.environ.get(env_name, "")
    if path:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(str(text) + "\\n")


import app.helpers.single_instance as single_instance

single_instance._open_url = lambda url: (_record("TEST_OPEN_MARKER", url) or True)
single_instance._show_error = lambda message, title="MANIFeST OU": _record(
    "TEST_ERROR_MARKER", message
)
# Health-Check im Integrationstest deterministisch halten (Unit-Tests decken ihn ab).
if os.environ.get("TEST_HEALTH_FORCE_FAIL") == "1":
    single_instance.is_manifest_health_ok = lambda *args, **kwargs: False
else:
    single_instance.is_manifest_health_ok = lambda *args, **kwargs: True

if os.environ.get("TEST_VALID_LICENSE") == "1":
    import app.security.hardware_fingerprint as hardware
    import app.security.license as licensing

    hardware.get_machine_fingerprint = lambda: "a" * 64
    licensing.validate_license_key = lambda key, machine_fingerprint: (
        True,
        "ok",
        {
            "hwfp": "a" * 64,
            "exp": "2099-01-01T00:00:00+00:00",
            "customer": "Test",
            "tier": "Test",
        },
    )

if os.environ.get("TEST_SINGLE_DB_ONLY") == "1":
    import app.helpers.upgrade_review as upgrade_review

    upgrade_review.database_candidates = lambda *args, **kwargs: [
        Path(os.environ["MANIFEST_DB_PATH"])
    ]

_real_popen = subprocess.Popen


def _fake_popen(args, *rest, **kwargs):
    if isinstance(args, (list, tuple)) and "start" in args:
        _record("TEST_BROWSER_MARKER", "browser")
        class _BrowserProcess:
            pid = 0
        return _BrowserProcess()
    return _real_popen(args, *rest, **kwargs)


subprocess.Popen = _fake_popen

try:
    ctypes.windll.user32.MessageBoxW = lambda *args: 1
except Exception:
    pass

_original_connect_ex = socket.socket.connect_ex
_port_connect_result = 0 if os.environ.get("TEST_PORT_IN_USE") == "1" else 1


def _connect_ex(self, address):
    try:
        if tuple(address)[:2] == ("127.0.0.1", 5000):
            # Im Test wird der lokale Dev-Server simuliert bzw. ausgeblendet.
            return _port_connect_result
    except Exception:
        pass
    return _original_connect_ex(self, address)


socket.socket.connect_ex = _connect_ex

if len(sys.argv) > 3 and sys.argv[1] == "--exec-wrapper":
    exec_wrapper = sys.argv[2]
    launcher_path = sys.argv[3]
    sys.argv = [exec_wrapper, launcher_path]
    runpy.run_path(exec_wrapper, run_name="__main__")
else:
    runpy.run_path(sys.argv[1], run_name="__main__")
'''


def _call_lines(tree: ast.AST, function_name: str) -> list[int]:
    lines = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Name) and func.id == function_name:
            lines.append(node.lineno)
        elif isinstance(func, ast.Attribute) and func.attr == function_name:
            lines.append(node.lineno)
    return sorted(lines)


def test_guard_is_called_before_secrets_create_app_and_waitress():
    tree = ast.parse(LAUNCHER.read_text(encoding="utf-8"))

    guard = _call_lines(tree, "acquire_instance_guard")
    port = _call_lines(tree, "port_in_use")
    secrets = _call_lines(tree, "_apply_runtime_secrets")
    create_app = _call_lines(tree, "create_app")
    serve = _call_lines(tree, "serve")
    handoff = _call_lines(tree, "handoff_to_existing_instance")

    assert guard and port and secrets and create_app and serve and handoff
    assert min(guard) < min(port)
    assert min(port) < min(secrets)
    assert min(guard) < min(create_app)
    assert min(guard) < min(serve)
    assert min(guard) < min(handoff)


def test_program_entry_detection_is_robust_for_nuitka_executable(tmp_path):
    """Nuitka ``--mode=accelerated`` importiert das Hauptmodul; der Start muss
    trotzdem über den EXE-Namen erkannt werden."""
    stage = _prepare_stage(tmp_path)
    home = tmp_path / "home"
    (home / "data").mkdir(parents=True)
    serve_calls = home / "serve_calls.txt"
    exec_wrapper = stage / "exec_as_exe.py"
    exec_wrapper.write_text(
        "import os, sys\n"
        "path = sys.argv[1]\n"
        "sys.argv[0] = os.path.join(os.path.dirname(path), 'manifest_launcher.exe')\n"
        "code = compile(open(path, encoding='utf-8').read(), path, 'exec')\n"
        "globals_dict = {'__name__': 'manifest_launcher', '__file__': path, "
        "'__package__': None, '__builtins__': __builtins__}\n"
        "exec(code, globals_dict)\n",
        encoding="utf-8",
    )
    env = os.environ.copy()
    env.update(
        {
            "MANIFEST_ENV": "dev",
            "MANIFEST_RUNTIME_HOME": str(home),
            "MANIFEST_DB_PATH": str(home / "data" / "manifest.db"),
            "MANIFEST_SECRETS_PATH": str(home / "secrets" / "auth_config.json"),
            "MANIFEST_AUTO_CREATE_DB": "1",
            "MANIFEST_AUTO_DB_UPGRADE": "1",
            "MANIFEST_STARTUP_TIMEOUT_SECONDS": "2",
            "MANIFEST_WATCHDOG_INACTIVITY_SECONDS": "0",
            "PYTHONPATH": os.pathsep.join([str(stage / "fake"), str(ROOT)]),
            "PYTHONDONTWRITEBYTECODE": "1",
            "MANIFEST_SPLASH_SIGNAL": "",
            "TEST_SERVE_MARKER": str(serve_calls),
            "TEST_SERVE_MODE": "return",
        }
    )
    # Wrapper patcht Browser/MessageBox/Port; das Exec-Skript läuft danach im selben Prozess.
    subprocess.run(
        [
            sys.executable,
            "-B",
            str(stage / "wrapper.py"),
            "--exec-wrapper",
            str(exec_wrapper),
            str(stage / "manifest_launcher.py"),
        ],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=90,
        check=False,
    )
    assert serve_calls.exists(), "EXE-Einstieg wurde nicht erkannt"
    assert len(serve_calls.read_text(encoding="utf-8").splitlines()) >= 1


def test_port_in_use_aborts_before_secrets_and_database(tmp_path):
    stage = _prepare_stage(tmp_path)
    home = tmp_path / "home"
    (home / "data").mkdir(parents=True)
    serve_calls = home / "serve_calls.txt"

    process = _start_launcher(
        stage,
        home,
        {"TEST_SERVE_MODE": "return", "TEST_PORT_IN_USE": "1"},
    )
    out, err = _communicate(process)
    assert process.returncode == 5, out + err
    assert not (home / "data" / "manifest.db").exists(), "keine DB anlegen"
    assert not (home / "secrets" / "auth_config.json").exists(), "keine Secrets anlegen"
    assert not serve_calls.exists(), "Waitress darf nicht starten"
    log = (stage / "logs" / "manifest_launcher.log").read_text(encoding="utf-8")
    assert "Port 5000 ist belegt" in log
    assert "Start abgebrochen" in log


def test_launcher_logs_single_instance_events():
    text = LAUNCHER.read_text(encoding="utf-8")
    for message in (
        "Bestehende MANIFeST-Instanz erkannt",
        "Single-Instance-Mutex erhalten",
        "Start freigegeben",
        "Handoff durchgeführt",
        "Start abgebrochen",
        "Aktive Datenbank:",
        "Waitress konnte Port",
    ):
        assert message in text


def _prepare_stage(tmp_path: Path) -> Path:
    stage = tmp_path / "stage"
    (stage / "fake").mkdir(parents=True)
    shutil.copyfile(LAUNCHER, stage / "manifest_launcher.py")
    (stage / "fake" / "waitress.py").write_text(FAKE_WAITRESS, encoding="utf-8")
    (stage / "wrapper.py").write_text(WRAPPER, encoding="utf-8")
    return stage


def _start_launcher(stage: Path, home: Path, extra_env: dict) -> subprocess.Popen:
    env = os.environ.copy()
    env.update(
        {
            "MANIFEST_ENV": "dev",
            "MANIFEST_RUNTIME_HOME": str(home),
            "MANIFEST_DB_PATH": str(home / "data" / "manifest.db"),
            "MANIFEST_SECRETS_PATH": str(home / "secrets" / "auth_config.json"),
            "MANIFEST_AUTO_CREATE_DB": "1",
            "MANIFEST_AUTO_DB_UPGRADE": "1",
            "MANIFEST_STARTUP_TIMEOUT_SECONDS": "2",
            "MANIFEST_WATCHDOG_INACTIVITY_SECONDS": "0",
            "PYTHONPATH": os.pathsep.join([str(stage / "fake"), str(ROOT)]),
            "PYTHONDONTWRITEBYTECODE": "1",
            "MANIFEST_SPLASH_SIGNAL": "",
            "TEST_SERVE_MARKER": str(home / "serve_calls.txt"),
        }
    )
    env.update(extra_env)
    return subprocess.Popen(
        [
            sys.executable,
            "-B",
            str(stage / "wrapper.py"),
            str(stage / "manifest_launcher.py"),
        ],
        cwd=str(ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def _wait_until(predicate, timeout: float = 45.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return False


def _communicate(process: subprocess.Popen, timeout: float = 90.0):
    try:
        return process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        process.kill()
        return process.communicate(timeout=10)


def _backups(home: Path) -> list[Path]:
    folder = home / "data" / "backup"
    return sorted(folder.glob("*.db")) if folder.is_dir() else []


def test_second_start_does_not_touch_database_or_secrets(tmp_path):
    stage = _prepare_stage(tmp_path)
    home = tmp_path / "home"
    (home / "data").mkdir(parents=True)
    serve_calls = home / "serve_calls.txt"

    warm = _start_launcher(stage, home, {"TEST_SERVE_MODE": "return"})
    _warm_out, warm_err = _communicate(warm)
    assert warm.returncode == 0, warm_err

    db_file = home / "data" / "manifest.db"
    assert db_file.is_file(), "Warmup muss die temporäre Datenbank anlegen"
    warm_serve_count = len(serve_calls.read_text(encoding="utf-8").splitlines())

    stop = home / "stop.flag"
    first = _start_launcher(
        stage,
        home,
        {"TEST_SERVE_MODE": "hold", "TEST_STOP_FILE": str(stop)},
    )
    try:
        assert _wait_until(
            lambda: len(serve_calls.read_text(encoding="utf-8").splitlines())
            > warm_serve_count
        ), "erste Instanz hat Waitress nicht erreicht"
        assert _wait_until(lambda: bool(_backups(home)), timeout=20), (
            "Start mit vorhandener DB muss ein Backup erzeugen; "
            f"data={sorted(p.name for p in (home / 'data').iterdir())}"
        )
        backups_first = _backups(home)

        stat_before = db_file.stat()
        serve_count_before = len(serve_calls.read_text(encoding="utf-8").splitlines())

        for attempt in range(3):
            second = _start_launcher(stage, home, {"TEST_SERVE_MODE": "return"})
            second_out, second_err = _communicate(second)
            assert second.returncode == 0, f"Zweitstart {attempt + 1}: {second_out}{second_err}"

            assert _backups(home) == backups_first, "Zweitstart darf kein DB-Backup erzeugen"
            stat_after = db_file.stat()
            assert stat_after.st_mtime_ns == stat_before.st_mtime_ns, (
                "Zweitstart darf DB nicht öffnen"
            )
            assert stat_after.st_size == stat_before.st_size
            assert (
                len(serve_calls.read_text(encoding="utf-8").splitlines()) == serve_count_before
            ), "Zweitstart darf Waitress nicht starten"
            assert not (home / "secrets" / "auth_config.json").exists()

        log = (stage / "logs" / "manifest_launcher.log").read_text(encoding="utf-8")
        assert log.count("Bestehende MANIFeST-Instanz erkannt") >= 3
        assert "Handoff durchgeführt" in log
        assert "Single-Instance-Mutex erhalten" in log

        # Simulierter hektischer Doppelklick: drei Starts gleichzeitig.
        burst = [
            _start_launcher(stage, home, {"TEST_SERVE_MODE": "return"}) for _ in range(3)
        ]
        for index, process in enumerate(burst):
            burst_out, burst_err = _communicate(process)
            assert process.returncode == 0, f"Burst {index + 1}: {burst_out}{burst_err}"

        assert _backups(home) == backups_first, "Burst darf kein DB-Backup erzeugen"
        burst_stat = db_file.stat()
        assert burst_stat.st_mtime_ns == stat_before.st_mtime_ns
        assert burst_stat.st_size == stat_before.st_size
        assert (
            len(serve_calls.read_text(encoding="utf-8").splitlines()) == serve_count_before
        ), "Burst darf Waitress nicht starten"
    finally:
        stop.write_text("stop", encoding="utf-8")
        _communicate(first)

    assert first.returncode == 0

    restarted = _start_launcher(stage, home, {"TEST_SERVE_MODE": "return"})
    _out, restart_err = _communicate(restarted)
    assert restarted.returncode == 0, restart_err
    assert (
        len(serve_calls.read_text(encoding="utf-8").splitlines()) == serve_count_before + 1
    ), "Nach regulärem Ende muss ein Neustart wieder erlaubt sein"


def test_second_start_does_not_write_secrets_in_production_mode(tmp_path):
    stage = _prepare_stage(tmp_path)
    home = tmp_path / "home"
    (home / "data").mkdir(parents=True)
    secrets_dir = home / "secrets"
    secrets_dir.mkdir()
    secrets_file = secrets_dir / "auth_config.json"
    secrets_file.write_text(
        json.dumps(
            {
                "runtime_state_key": "test-runtime-state-key",
                "admin_password_hash": "test-admin-hash",
                "db_admin_password_hash": "test-db-admin-hash",
                "license_key": "test-license-key",
                "secret_key": "test-secret-key",
            }
        ),
        encoding="utf-8",
    )
    serve_calls = home / "serve_calls.txt"
    stop = home / "stop.flag"
    production_env = {
        "MANIFEST_ENV": "production",
        "TEST_VALID_LICENSE": "1",
        "TEST_SINGLE_DB_ONLY": "1",
    }

    first = _start_launcher(
        stage,
        home,
        {
            **production_env,
            "TEST_SERVE_MODE": "hold",
            "TEST_STOP_FILE": str(stop),
        },
    )
    try:
        started = _wait_until(
            lambda: serve_calls.exists()
            and len(serve_calls.read_text(encoding="utf-8").splitlines()) >= 1
        )
        if not started:
            first_out, first_err = _communicate(first, timeout=10)
            log_path = stage / "logs" / "manifest_launcher.log"
            log_text = log_path.read_text(encoding="utf-8") if log_path.exists() else ""
            raise AssertionError(
                "Produktivstart hat Waitress nicht erreicht.\n"
                f"stdout:\n{first_out}\nstderr:\n{first_err}\nlog:\n{log_text}"
            )
        secrets_before = secrets_file.read_bytes()
        secrets_stat_before = secrets_file.stat()
        db_file = home / "data" / "manifest.db"
        db_stat_before = db_file.stat()
        backups_before = _backups(home)
        serve_count_before = len(serve_calls.read_text(encoding="utf-8").splitlines())

        second = _start_launcher(
            stage, home, {**production_env, "TEST_SERVE_MODE": "return"}
        )
        second_out, second_err = _communicate(second)
        assert second.returncode == 0, second_out + second_err

        assert secrets_file.read_bytes() == secrets_before, (
            "Zweitstart darf die Secrets-Datei nicht verändern"
        )
        assert secrets_file.stat().st_mtime_ns == secrets_stat_before.st_mtime_ns
        assert db_file.stat().st_mtime_ns == db_stat_before.st_mtime_ns
        assert db_file.stat().st_size == db_stat_before.st_size
        assert _backups(home) == backups_before
        assert (
            len(serve_calls.read_text(encoding="utf-8").splitlines()) == serve_count_before
        ), "Zweitstart darf keine zweite Waitress-Instanz starten"
    finally:
        stop.write_text("stop", encoding="utf-8")
        _communicate(first)

    assert first.returncode == 0


def test_restart_is_allowed_after_hard_process_kill(tmp_path):
    stage = _prepare_stage(tmp_path)
    home = tmp_path / "home"
    (home / "data").mkdir(parents=True)
    serve_calls = home / "serve_calls.txt"

    first = _start_launcher(stage, home, {"TEST_SERVE_MODE": "hold"})
    try:
        assert _wait_until(
            lambda: serve_calls.exists()
            and len(serve_calls.read_text(encoding="utf-8").splitlines()) >= 1
        ), "erste Instanz hat Waitress nicht erreicht"
        count_before_kill = len(serve_calls.read_text(encoding="utf-8").splitlines())
        first.kill()
        first.wait(timeout=15)
    finally:
        if first.poll() is None:
            first.terminate()
            first.wait(timeout=5)

    restarted = _start_launcher(
        stage,
        home,
        {"TEST_SERVE_MODE": "return", "TEST_HEALTH_FORCE_FAIL": "1"},
    )
    restarted_out, restarted_err = _communicate(restarted)
    assert restarted.returncode == 0, restarted_out + restarted_err
    assert (
        len(serve_calls.read_text(encoding="utf-8").splitlines()) == count_before_kill + 1
    ), "Nach hartem Prozessende muss ein Neustart möglich sein"

