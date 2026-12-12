from __future__ import annotations

import argparse
import ast
import hashlib
import importlib.util
import json
import marshal
import re
import zipfile
from pathlib import Path
from typing import TypeVar


NATIVE_MODULES = (
    "app.security.license",
    "app.security.hardware_fingerprint",
    "app.services.billing_service",
    "app.services.pricing_service",
    "app.services.price_seed_service",
    "app.services.invoice_state_service",
    "app.helpers.status_code",
    "app.services.load_service",
    "app.services.tandem_block_service",
    "app.services.payment_data_service",
    "app.services.sepa_export_service",
    "app.services.person_import_service",
    "app.services.load_rules",
    "app.models.aircraft",
    "app.models.billing_config",
    "app.models.sepa_export",
    "app.models.invoice",
    "app.models.invoice_item",
    "app.models.load",
    "app.models.load_entry",
    "app.models.person",
    "app.models.pricing_special_status",
    "app.models.status_definition",
    "app.routes.pricing",
    "app.routes.billing",
    "app.routes.load",
)
NATIVE_FILES = (
    "manifest_launcher.exe",
    *(name.replace(".", "/") + ".cp314-win_amd64.pyd" for name in NATIVE_MODULES),
)
NATIVE_BYTECODE = (
    "manifest_launcher.pyc",
    *(name.replace(".", "/") + ".pyc" for name in NATIVE_MODULES),
)

PRIVATE_KEY = re.compile(
    rb"-----BEGIN (?:RSA |EC |DSA |OPENSSH |ENCRYPTED )?PRIVATE KEY-----"
    rb"(?:\s|\\n|\\r)+"
    rb"[A-Za-z0-9+/=]{32}"
)
PRIVATE_NAME = re.compile(
    r"(?i)(?:\.dpapi|\.p12|\.pfx|\.key|\.ppk|[^/]*private[^/]*\.(?:pem|der)|(?:^|/)id_(?:rsa|ed25519|ecdsa))$"
)
UNUSED_FILES = (
    "app/test_personen.txt",
    "app/helpers/file_utils vielleicht löschen.py",
    "app/static/pwa/js/connect-löschen-kann-weg.js",
    "app/static/pwa/js/connect_ui-löschen-kann.weg.js",
    "app/templates/load/debug.html",
)


Statement = TypeVar("Statement", bound=ast.stmt)


def _one(nodes: list[Statement], description: str) -> Statement:
    if len(nodes) != 1:
        raise ValueError(f"Expected exactly one {description}, found {len(nodes)}")
    return nodes[0]


def _end_line(node: ast.stmt) -> int:
    if node.end_lineno is None:
        raise ValueError("Missing source location in parsed code")
    return node.end_lineno


def _replace_nodes(source: str, changes: list[tuple[int, int, str]]) -> str:
    lines = source.splitlines(keepends=True)
    for start, end, replacement in sorted(changes, reverse=True):
        lines[start - 1 : end] = [replacement]
    return "".join(lines)


def production_launcher(source: str) -> str:
    tree = ast.parse(source)
    env = _one(
        [
            node
            for node in tree.body
            if isinstance(node, ast.Expr)
            and ast.unparse(node.value)
            == "os.environ.setdefault('MANIFEST_ENV', 'production')"
        ],
        "launcher environment default",
    )
    dev = _one(
        [
            node
            for node in tree.body
            if isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and node.targets[0].id == "_IS_DEV"
        ],
        "launcher development flag",
    )
    branch = _one(
        [
            node
            for node in tree.body
            if isinstance(node, ast.If)
            and ast.unparse(node.test) == "not _IS_DEV"
        ],
        "launcher license branch",
    )
    if (
        not isinstance(branch, ast.If)
        or len(branch.body) != 1
        or ast.unparse(branch.body[0]) != "_apply_runtime_secrets()"
        or not branch.orelse
        or tree.body.index(branch) != tree.body.index(dev) + 1
    ):
        raise ValueError("Unexpected launcher license branch; refusing to build")
    result = _replace_nodes(
        source,
        [
            (env.lineno, _end_line(env), 'os.environ["MANIFEST_ENV"] = "production"\nos.environ["FLASK_DEBUG"] = "0"\n'),
            (dev.lineno, _end_line(dev), ""),
            (
                branch.lineno,
                _end_line(branch),
                "_apply_runtime_secrets()\n_MANIFEST_LICENSE_VALIDATED = True\n",
            ),
        ],
    )
    transformed = ast.parse(result)
    if any(isinstance(node, ast.Name) and node.id == "_IS_DEV" for node in ast.walk(transformed)):
        raise ValueError("Unexpected development flag in production launcher")
    if sum(
        isinstance(node, ast.Constant) and node.value == "MANIFEST_ENV"
        for node in ast.walk(transformed)
    ) != 1:
        raise ValueError("Unexpected environment handling in production launcher")
    return result


def production_app(source: str) -> str:
    tree = ast.parse(source)
    factory = _one(
        [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "create_app"],
        "application factory",
    )
    if not factory.body or ast.unparse(factory.body[0]) != "_ensure_windows_gtk_runtime()":
        raise ValueError("Unexpected application factory; refusing to build")
    lines = source.splitlines(keepends=True)
    lines.insert(
        factory.body[0].lineno - 1,
        '    import sys as _production_sys\n'
        '    if not getattr(_production_sys.modules.get("__main__"), "_MANIFEST_LICENSE_VALIDATED", False):\n'
        '        raise RuntimeError("Produktionsstart erfordert eine gueltige Lizenzpruefung.")\n'
        '    os.environ["MANIFEST_ENV"] = "production"\n'
        '    os.environ["FLASK_DEBUG"] = "0"\n',
    )
    return "".join(lines)


def production_load_routes(source: str) -> str:
    tree = ast.parse(source)
    debug = _one(
        [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "debug_loads"],
        "load debug route",
    )
    if not isinstance(debug, ast.FunctionDef) or [
        ast.unparse(decorator) for decorator in debug.decorator_list
    ] != ["bp_load.route('/debug')"]:
        raise ValueError("Unexpected load debug route; refusing to build")
    return _replace_nodes(source, [(debug.decorator_list[0].lineno, _end_line(debug), "")])


def _replace_once(source: str, old: str, new: str, description: str) -> str:
    if source.count(old) != 1:
        raise ValueError(f"Expected exactly one {description}; refusing to build")
    return source.replace(old, new, 1)


def production_starter(source: str) -> str:
    source = _replace_once(
        source,
        'set "DEV_MODE=0"\nif /i "%1"=="--dev" (\n'
        '    set "DEV_MODE=1"\n    set "MANIFEST_ENV=dev"\n)\n',
        'set "MANIFEST_ENV=production"\nset "FLASK_DEBUG=0"\n',
        "starter development option",
    )
    source = _replace_once(
        source,
        'if /I not "%MANIFEST_ENV%"=="dev" (\n'
        '    if not exist "%SECRETS_PATH%" (\n'
        '        echo [WARNUNG] Secrets-Datei fehlt: %SECRETS_PATH%\n'
        '        call :provision_runtime_secrets\n'
        '        if errorlevel 1 (\n'
        '            pause\n            exit /b 1\n        )\n    )\n)\n',
        'if not exist "%SECRETS_PATH%" (\n'
        '    echo [WARNUNG] Secrets-Datei fehlt: %SECRETS_PATH%\n'
        '    call :provision_runtime_secrets\n'
        '    if errorlevel 1 (\n        pause\n        exit /b 1\n    )\n)\n',
        "starter secrets check",
    )
    start = source.find("REM DEV-MODUS:")
    end = source.find("echo Starte Manifest (Waitress)...", start)
    if start < 0 or end < 0 or source.count("REM DEV-MODUS:") != 1:
        raise ValueError("Unexpected starter development block; refusing to build")
    return source[:start] + source[end:]


def native_launcher(source: str) -> str:
    source = production_launcher(source)
    return _replace_once(
        source, "import sys\n",
        'import sys\n'
        '_native_root = os.path.dirname(os.path.abspath(sys.argv[0]))\n'
        '__file__ = os.path.join(_native_root, "manifest_launcher.py")\n'
        '_native_python = os.path.join(_native_root, "runtime", "python")\n'
        'sys.executable = os.path.join(_native_python, "python.exe")\n'
        'sys.path[:] = [_native_root, os.path.join(_native_python, "python314.zip"), '
        'os.path.join(_native_python, "DLLs"), os.path.join(_native_python, "Lib"), '
        '_native_python, os.path.join(_native_python, "Lib", "site-packages")]\n',
        "launcher runtime imports",
    )


def native_starter(source: str) -> str:
    source = production_starter(source)
    old = (
        'set "APP_ENTRY=manifest_launcher.py"\n'
        'if exist "manifest_launcher.pyc" (\n'
        '    set "APP_ENTRY=manifest_launcher.pyc"\n'
        ')\n\n'
        '"%LOCAL_PYTHON%" "%APP_ENTRY%"'
    )
    new = (
        'set "NATIVE_LAUNCHER=%PROJECT_ROOT%\\manifest_launcher.exe"\n'
        'if not exist "%NATIVE_LAUNCHER%" (\n'
        '    echo [FEHLER] Kompilierter Launcher fehlt. Bitte MANIFeST OU neu installieren.\n'
        '    exit /b 1\n'
        ')\n'
        'set "PYTHONHOME=%PROJECT_ROOT%\\runtime\\python"\n'
        'set "PYTHONPATH="\n'
        'set "PYTHONNOUSERSITE=1"\n'
        'set "NUITKA_PYTHONPATH=%PROJECT_ROOT%;%PYTHONHOME%\\DLLs;%PYTHONHOME%\\Lib;%PYTHONHOME%;%PYTHONHOME%\\Lib\\site-packages"\n'
        'set "PATH=%PYTHONHOME%;%PATH%"\n'
        '"%NATIVE_LAUNCHER%"'
    )
    return _replace_once(source, old, new, "native BAT launch")


def native_vbs(source: str) -> str:
    source = _replace_once(
        source,
        'entryPy = scriptDir & "\\manifest_launcher.py"\n'
        'entryPyc = scriptDir & "\\manifest_launcher.pyc"\n'
        'startBat = scriptDir & "\\start_manifest_prod.bat"\n\n'
        'entry = entryPy\nIf fso.FileExists(entryPyc) Then\n'
        '\tentry = entryPyc\nEnd If\n',
        'startBat = scriptDir & "\\start_manifest_prod.bat"\n',
        "VBS bytecode selection",
    )
    source = _replace_once(
        source, "Dim shell, fso, scriptDir, entryPy, entryPyc, startBat\n",
        "Dim shell, fso, scriptDir, startBat\n", "VBS entry variables",
    )
    source = _replace_once(
        source,
        'shell.Run """" & activePythonw & """ """ & entry & """", 0, False',
        'entry = scriptDir & "\\manifest_launcher.exe"\n'
        'If Not fso.FileExists(entry) Then\n'
        '\tMsgBox "Kompilierter Launcher fehlt. Bitte MANIFeST OU neu installieren.", 16, "MANIFeST OU"\n'
        '\tWScript.Quit 1\n'
        'End If\n'
        'Dim pythonHome\n'
        'pythonHome = scriptDir & "\\runtime\\python"\n'
        'shell.Environment("Process").Item("PYTHONHOME") = pythonHome\n'
        'shell.Environment("Process").Item("PYTHONPATH") = ""\n'
        'shell.Environment("Process").Item("PYTHONNOUSERSITE") = "1"\n'
        'shell.Environment("Process").Item("NUITKA_PYTHONPATH") = scriptDir & ";" & pythonHome & "\\DLLs;" & pythonHome & "\\Lib;" & pythonHome & ";" & pythonHome & "\\Lib\\site-packages"\n'
        'shell.Environment("Process").Item("PATH") = pythonHome & ";" & shell.Environment("Process").Item("PATH")\n'
        'shell.Run """" & entry & """", 0, False',
        "native VBS launch",
    )
    return source


def prepare_stage(stage: Path, native: bool = False) -> None:
    for relative, transform in (
        ("manifest_launcher.py", native_launcher if native else production_launcher),
        ("app/__init__.py", production_app),
        ("app/routes/load.py", production_load_routes),
        ("start_manifest_prod.bat", native_starter if native else production_starter),
        ("start_manifest_prod.vbs", native_vbs if native else lambda source: source),
    ):
        path = stage / relative
        path.write_text(transform(path.read_text(encoding="utf-8")), encoding="utf-8", newline="\n")
    for relative in UNUSED_FILES:
        path = stage / relative
        if path.is_file():
            path.unlink()


def _verify_bytecode(path: Path, expected_source: str) -> None:
    data = path.read_bytes()
    if len(data) < 16 or data[:4] != importlib.util.MAGIC_NUMBER:
        raise ValueError(f"Invalid bytecode: {path}")
    code = marshal.loads(data[16:])
    expected = compile(expected_source, code.co_filename, "exec", dont_inherit=True)
    if code != expected:
        raise ValueError(f"Unverified production bytecode: {path}")


def _check_private_file(name: str, data: bytes) -> None:
    if PRIVATE_NAME.search(name) or PRIVATE_KEY.search(data):
        raise ValueError(f"Private key material in installer stage: {name}")


def verify_stage(stage: Path, project: Path, installer: bool, native: bool = False) -> None:
    if native:
        manifest = json.loads((stage / "native-build-manifest.json").read_text(encoding="utf-8"))
        names = set(NATIVE_FILES)
        if manifest.get("nuitka") != "4.2" or set(manifest.get("files", {})) != names:
            raise ValueError("Invalid native build manifest")
        for name in names:
            if hashlib.sha256((stage / name).read_bytes()).hexdigest() != manifest["files"][name]:
                raise ValueError(f"Native artifact differs from build manifest: {name}")
        for name in NATIVE_BYTECODE:
            if (stage / name).exists():
                raise ValueError(f"Unprotected bytecode in native stage: {name}")
    else:
        _verify_bytecode(
            stage / "manifest_launcher.pyc",
            production_launcher((project / "manifest_launcher.py").read_text(encoding="utf-8")),
        )
    _verify_bytecode(
        stage / "app/__init__.pyc",
        production_app((project / "app/__init__.py").read_text(encoding="utf-8")),
    )
    if not native:
        _verify_bytecode(
            stage / "app/routes/load.pyc",
            production_load_routes((project / "app/routes/load.py").read_text(encoding="utf-8")),
        )
    starter = (stage / "start_manifest_prod.bat").read_text(encoding="utf-8")
    expected_starter = native_starter if native else production_starter
    if starter != expected_starter((project / "start_manifest_prod.bat").read_text(encoding="utf-8")):
        raise ValueError("Unverified production starter")
    if re.search(r"(?i)--dev|DEV_MODE|ENTWICKLERMODUS|MANIFEST_ENV[^\n]*dev", starter):
        raise ValueError("Development option in production starter")
    vbs = (stage / "start_manifest_prod.vbs").read_text(encoding="utf-8")
    expected_vbs = (project / "start_manifest_prod.vbs").read_text(encoding="utf-8")
    if native:
        expected_vbs = native_vbs(expected_vbs)
    if vbs != expected_vbs:
        raise ValueError("Unverified production VBS starter")
    if re.search(r"(?i)--dev|DEV_MODE|ENTWICKLERMODUS|MANIFEST_ENV|FLASK_DEBUG", vbs):
        raise ValueError("Development option in production VBS starter")
    if installer:
        provisioner = stage / "tools/license/provision_runtime_secrets.py"
        if provisioner.read_bytes() != (project / "installer/inno/provision_runtime_secrets.py").read_bytes():
            raise ValueError("Unverified installer secrets provisioner")

    splash_path = stage / "splash.hta"
    if splash_path.is_file() and splash_path.read_text(encoding="utf-8") != (
        project / "splash.hta"
    ).read_text(encoding="utf-8"):
        raise ValueError("Unverified HTA splash")

    allowed_tools = {
        "tools/license/install_runtime_secrets.py",
        "tools/license/provision_runtime_secrets.py",
        "tools/pin_taskbar.ps1",
    } if installer else set()
    allowed_root_scripts = {"manifest_launcher.exe" if native else "manifest_launcher.pyc",
                            "start_manifest_prod.bat", "start_manifest_prod.vbs", "splash.hta"}
    allowed_root_files = allowed_root_scripts | {
        "requirements.txt", "error_response.html", "offline_compiled_installer_contents.txt",
        "native-build-manifest.json" if native else ""
    }
    for path in stage.rglob("*"):
        if not path.is_file():
            continue
        name = path.relative_to(stage).as_posix()
        lower = name.lower()
        if "/" in lower and lower.split("/", 1)[0] not in {"app", "runtime", "packages", "migrations", "tools"}:
            raise ValueError(f"Unexpected directory in installer stage: {name}")
        if "/" not in lower and lower not in allowed_root_files:
            raise ValueError(f"Unexpected root file in installer stage: {name}")
        if any(lower == unused.lower() or lower == (unused + "c").lower() for unused in UNUSED_FILES):
            raise ValueError(f"Internal development file in installer stage: {name}")
        if lower.startswith("tools/") and lower not in allowed_tools:
            raise ValueError(f"Internal tool in installer stage: {name}")
        if lower.startswith("runtime/python/scripts/"):
            raise ValueError(f"Development runtime script in installer stage: {name}")
        if lower.startswith("app/") and re.search(
            r"(?:^|/)(?:test(?:_|\.|/)|debug(?:_|\.|/)|dev(?:elop(?:er|ment)?)?(?:_|\.|/))",
            lower,
        ):
            raise ValueError(f"Development file in installer stage: {name}")
        if lower.startswith("app/") and lower.endswith((".py", ".bat", ".vbs", ".ps1", ".exe")):
            raise ValueError(f"Unexpected application source or script in installer stage: {name}")
        if lower.startswith("migrations/") and not (
            lower in {"migrations/env.pyc", "migrations/alembic.ini"}
            or re.fullmatch(r"migrations/versions/[^/]+\.pyc", lower)
        ):
            raise ValueError(f"Internal migration helper in installer stage: {name}")
        if PRIVATE_NAME.search(lower):
            raise ValueError(f"Private key file in installer stage: {name}")
        if lower.startswith(("app/", "tools/")) or path.suffix.lower() in {".pem", ".key", ".txt", ".json", ".ini", ".cfg", ".py", ".pyc"}:
            _check_private_file(name, path.read_bytes())
        if path.suffix.lower() == ".whl":
            with zipfile.ZipFile(path) as wheel:
                for entry in wheel.infolist():
                    if not entry.is_dir():
                        if PRIVATE_NAME.search(entry.filename):
                            raise ValueError(f"Private key file in wheel: {name}: {entry.filename}")
                        if entry.filename.lower().endswith((".pem", ".key", ".txt", ".json", ".ini", ".cfg")):
                            _check_private_file(f"{name}: {entry.filename}", wheel.read(entry))


def main() -> None:
    parser = argparse.ArgumentParser(description="Prepare and verify a production installer stage")
    parser.add_argument("action", choices=("prepare", "verify"))
    parser.add_argument("--stage", type=Path, required=True)
    parser.add_argument("--project", type=Path)
    parser.add_argument("--installer", action="store_true")
    parser.add_argument("--native", action="store_true")
    args = parser.parse_args()
    if args.action == "prepare":
        prepare_stage(args.stage, native=args.native)
    else:
        if args.project is None:
            parser.error("--project is required for verification")
        verify_stage(args.stage, args.project, args.installer, native=args.native)


if __name__ == "__main__":
    main()
