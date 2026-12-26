"""Echte Chrome-Prüfungen für die Phase-8-Korrekturen.

Der Harness verwendet ausschließlich temporäre HTML-/JS-Dateien und kontrollierte
Fetch-Antworten. Es wird keine Anwendungs- oder Entwicklungsdatenbank geöffnet.
"""
from html import escape, unescape
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import threading

import pytest

from conftest import TestExternalProcessProtectionError
import chrome_isolation

ROOT = Path(__file__).resolve().parents[1]
CHROME = chrome_isolation.CHROME_EXECUTABLE
TEST_LOAD_ID = "900002"
TEST_PRICING_MODEL_ID = "900003"


def _status_registry_html() -> str:
    from app.helpers.status_code import DISPLAY_LABELS, OFFICIAL_STATUS_CODES, get_status_groups

    def attr(value) -> str:
        return escape(json.dumps(value, ensure_ascii=False), quote=True)

    return (
        "<div id='status-registry-config' "
        f"data-official-status-codes='{attr(list(OFFICIAL_STATUS_CODES))}' "
        f"data-status-groups='{attr(get_status_groups())}' "
        f"data-display-labels='{attr(DISPLAY_LABELS)}' hidden></div>"
    )


def _chrome_path() -> Path:
    if CHROME is None or not CHROME.is_file():
        pytest.skip("Chrome is required; configure MANIFEST_TEST_CHROME if needed")
    return CHROME


@pytest.fixture(scope="module")
def phase8_browser_results(tmp_path_factory):
    chrome = _chrome_path()
    root = tmp_path_factory.mktemp("phase8_corrections_browser")
    source = (ROOT / "app" / "static" / "load" / "load_editor.js").read_text(encoding="utf-8")
    marker = "  window.initLoadEditor = initEditorOnce;"
    assert source.count(marker) == 1
    hook = """  window.__phase8 = {
    applyTrainingStatusPreselection, applyStatusFilterForSeat,
    captureTrainingPreselectionContext,
    trainingContextIsCurrent, bindAutocomplete: window.bindAutocomplete,
    updateClassicStatusHints, fetchCourseQuotaDetail, fetchAffQuota,
    loadSeatStatusList, loadAllowedHeightsForStatus,
    currentSubmitVersion, setLastSubmitNow,
    bindAffRepeatConfirm: window.bindAffRepeatConfirm,
    bindSaveStateTracking, collectSaveStateSnapshot, isLoadEditorDirty,
    clearSavePending,
    setSaveStateBaseline: (value) => { __saveStateBaseline = value; },
    populateStatusSelect,
    elStatus, elPersonId, elHeight, elStatusHints,
    setPerson: (id, person) => { personCache[id] = person; },
    setStatusList: (items) => { statusList = items; },
    setPricingSpecialStatusList: (items) => { pricingSpecialStatusList = items; },
    setCurrentLoadHeight: (height) => { currentLoadHeight = height; },
    resetCaches: () => {
      Object.keys(seatStatusListCache).forEach((key) => delete seatStatusListCache[key]);
      Object.keys(seatHeightListCache).forEach((key) => delete seatHeightListCache[key]);
      Object.keys(personCache).forEach((key) => delete personCache[key]);
      affQuotaCache.clear(); courseQuotaDetailCache.clear();
      trainingPreselectionRequests.clear();
      localStorage.removeItem(submitKey("__TEST_LOAD_ID__"));
    }
  };
"""
    hook = hook.replace("__TEST_LOAD_ID__", TEST_LOAD_ID)
    source = source.replace(marker, hook + marker)
    # Der Harness steuert die Funktionen direkt; der normale Editor-Init soll
    # dabei keine zusätzlichen Requests oder DOM-Änderungen auslösen.
    source = source.replace(
        'document.addEventListener("DOMContentLoaded", () => {\n    initEditorOnce();\n  });',
        'document.addEventListener("DOMContentLoaded", () => {});',
    )
    source = source.replace(
        'if (document.readyState !== "loading") {\n    initEditorOnce();\n  }',
        'if (false) {\n    initEditorOnce();\n  }',
    )
    (root / "load_editor.js").write_text(source, encoding="utf-8")
    for name in ("load_block_algorithms.js", "load_validation_feedback.js"):
        (root / name).write_text(
            (ROOT / "app" / "static" / "load" / name).read_text(encoding="utf-8"),
            encoding="utf-8",
        )
    (root / "harness.js").write_text(
        (ROOT / "tests" / "phase8_corrections_browser.js").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    template = (ROOT / "app" / "templates" / "load" / "partials" / "editor_inner.html").read_text(encoding="utf-8")
    start = template.index("    function toggleCompleteConfirm")
    end = template.index("    if (typeof window.initLoadEditor", start)
    completion_functions = template[start:end]
    harness_html = (ROOT / "tests" / "phase8_corrections_browser.html").read_text(encoding="utf-8")
    assert harness_html.count("<!-- COMPLETION_FUNCTIONS -->") == 1
    harness_html = harness_html.replace(
        "<!-- COMPLETION_FUNCTIONS -->",
        f"<script>{completion_functions}</script>",
    )
    page = root / "index.html"
    page.write_text(
        _status_registry_html() + harness_html,
        encoding="utf-8",
    )
    result = subprocess.run(
        [
            str(chrome), "--headless", "--disable-gpu", "--disable-background-networking",
            "--allow-file-access-from-files", "--no-first-run", "--virtual-time-budget=15000",
            f"--user-data-dir={root / 'profile'}", "--dump-dom", page.as_uri(),
        ],
        capture_output=True, text=True, encoding="utf-8", timeout=60, check=True,
    )
    match = re.search(r'<pre id="result">(.*?)</pre>', result.stdout, re.DOTALL)
    assert match, result.stderr
    payload = json.loads(unescape(match.group(1)))
    assert "error" not in payload, payload
    return payload


def test_aff_teacher_shortage_preselects_aff_with_hint(phase8_browser_results):
    result = phase8_browser_results["affMissingTeachers"]
    assert result["value"] == "Schueler-Aff-2"
    assert result["firstStatus"] == "Schueler-Aff-2"
    assert "zwei AFF-Lehrer" in result["hint"]
    assert result["value"] != "Schüler"
    assert result["repeatChecked"] is False


def test_aff_hard_violation_does_not_select_or_fall_back(phase8_browser_results):
    result = phase8_browser_results["affHardViolation"]
    assert result["value"] == ""
    assert "Keine automatische AFF-Vorauswahl" in result["hint"]
    assert "Zu viele AFF-Lehrer" in result["hint"]
    assert "Schüler Ek 2" in result["options"]


def test_aff_valid_and_next_phase(phase8_browser_results):
    assert phase8_browser_results["affValid"]["value"] == "Schueler-Aff-2"
    assert phase8_browser_results["affNextPhase"]["value"] == "Schueler-Aff-1"


def test_aff_assignment_and_height_blocks_do_not_fall_back(phase8_browser_results):
    assignment = phase8_browser_results["affAssignmentHard"]
    assert assignment["value"] == ""
    assert "AFF-Zuordnung ungültig" in assignment["hint"]
    height = phase8_browser_results["affHeightBlocked"]
    assert height["value"] == ""
    assert "nicht zulässig" in height["hint"]
    assert height["value"] != "Schüler"


def test_manual_and_saved_status_are_preserved(phase8_browser_results):
    manual = phase8_browser_results["affManual"]
    assert manual["value"] == "Schüler"
    assert manual["firstStatus"] == "Schueler-Aff-2"
    saved = phase8_browser_results["affSaved"]
    assert saved["value"] == "Schüler"
    assert saved["firstStatus"] == "Schüler"


def test_classic_fallback_without_open_aff_is_unchanged(phase8_browser_results):
    assert phase8_browser_results["classicWithoutAff"]["value"] == "Schüler"


def test_preselection_height_filter_follows_user_choice(phase8_browser_results):
    default = phase8_browser_results["heightDefaultNoFilter"]
    assert default["value"] == "Schüler"
    status_requests = [
        url for url in default["requests"] if url.startswith("/loads/api/status/list")
    ]
    assert status_requests
    assert all("height_m=" not in url for url in status_requests)
    assert "Anwendung dokumentiert" in default["hint"]
    assert "Keine eindeutige zulässige Kursvorauswahl" not in default["hint"]

    explicit = phase8_browser_results["heightExplicitNzFilter"]
    assert explicit["value"] != "Schüler"
    assert any(
        "height_m=4000" in url
        for url in explicit["requests"]
        if url.startswith("/loads/api/status/list")
    )


def test_course_confirmation_uses_person_name_per_seat(phase8_browser_results):
    result = phase8_browser_results["courseConfirm"]
    maja = (
        "Für Anna Beispiel sind keine Ausbildungskurse in der Anwendung "
        "dokumentiert. Bitte prüfen, ob die Auswahl als Schüler korrekt ist."
    )
    ines = (
        "Für Lisa Muster sind keine Ausbildungskurse in der Anwendung "
        "dokumentiert. Bitte prüfen, ob die Auswahl als Schüler korrekt ist."
    )
    assert result["single"]["message"] == maja
    assert result["single"]["saveDelta"] == 0
    assert result["single"]["confirmValue"] == ""
    assert result["multiple"]["message"].splitlines() == [maja, ines]
    assert result["multiple"]["confirmDelta"] == 1
    assert result["multiple"]["saveDelta"] == 1
    assert result["multiple"]["seatConfirms"] == ["1", "1"]


def test_valid_course_status_skips_course_confirmation(phase8_browser_results):
    assert phase8_browser_results["courseConfirm"]["validCourse"] == {
        "confirmDelta": 0,
        "quotaDelta": 0,
        "saveDelta": 1,
    }


def test_completion_open_guard_blocks_dirty_and_allows_clean(phase8_browser_results):
    result = phase8_browser_results["completion"]
    message = "Bitte zuerst die Änderungen am Load speichern."
    assert result["dirtyOpen"]["dirty"] is True
    assert result["dirtyOpen"]["open"] is False
    assert result["dirtyOpen"]["posts"] == 0
    assert result["dirtyOpen"]["alerts"] == [message]
    assert result["cleanOpen"]["open"] is True
    assert result["cleanOpen"]["posts"] == 0


def test_completion_submit_guard_rechecks_checkbox_and_dirty_state(phase8_browser_results):
    result = phase8_browser_results["completion"]
    message = "Bitte zuerst die Änderungen am Load speichern."
    assert result["uncheckedSubmit"]["posts"] == 0
    assert result["uncheckedSubmit"]["checked"] is False
    assert result["dirtyAfterOpen"]["open"] is True
    assert result["dirtyAfterOpen"]["posts"] == 0
    assert result["dirtyAfterOpen"]["alerts"][-1] == message
    assert result["dirtyAfterOpen"]["okDisabled"] is False
    assert result["cleanAfterSave"]["postDelta"] == 1
    assert result["cleanAfterSave"]["checked"] is True
    assert result["cleanAfterSave"]["okDisabled"] is False


def test_person_search_rejects_stale_status_and_generation(phase8_browser_results):
    assert "Stale Person" not in phase8_browser_results["staleStatusList"]
    assert "Old Person" not in phase8_browser_results["staleStatusList"]
    assert "Fresh Person" in phase8_browser_results["freshStatusList"]
    assert "Wrong Role" not in phase8_browser_results["freshStatusList"]
    assert "Older Person" not in phase8_browser_results["staleGenerationList"]
    assert "Newest Person" in phase8_browser_results["staleGenerationList"]


def test_person_search_sends_course_height_and_period(phase8_browser_results):
    query = phase8_browser_results["searchQuery"]
    assert query["status_code"] == "Schüler GK 6"
    assert query["height_m"] == "4000"
    assert query["pricing_model_id"] == TEST_PRICING_MODEL_ID


def test_person_search_state_messages(phase8_browser_results):
    no_quota = "Keine Person mit offenem Kontingent für diesen Kurs vorhanden."
    assert "Eligible Person" in phase8_browser_results["searchEligible"]
    assert phase8_browser_results["searchLoading"] == "Personen werden gesucht …"
    assert no_quota in phase8_browser_results["searchNoEligible"]
    assert "Keine passende Person gefunden." in phase8_browser_results["searchTermNoMatch"]
    assert phase8_browser_results["searchTermRequestCount"] == 2
    assert no_quota in phase8_browser_results["searchTermNoEligible"]
    assert phase8_browser_results["searchTermNoEligibleRequestCount"] == 2
    error = "Personensuche derzeit nicht verfügbar. Bitte erneut versuchen."
    assert error in phase8_browser_results["searchApiError"]
    assert error in phase8_browser_results["searchNetworkError"]
    assert no_quota not in phase8_browser_results["searchApiError"]
    assert no_quota not in phase8_browser_results["searchNetworkError"]


def test_classic_quota_hints_are_compact_and_course_scoped(phase8_browser_results):
    assert phase8_browser_results["classicEk1"] == "0 von 1 verbraucht"
    assert phase8_browser_results["classicEk2"] == "2 von 2 verbraucht"
    assert phase8_browser_results["classicErgaenz"] == "2 von 4 verbraucht"
    assert phase8_browser_results["classicGk"] == "3 von 6 verbraucht"
    for key in ("classicEk1", "classicEk2", "classicErgaenz", "classicGk"):
        hint = phase8_browser_results[key]
        assert "Sprungkontingent:" not in hint
        assert "bereits verbraucht" not in hint
    assert "Einweisungskurs 2" not in phase8_browser_results["classicErgaenz"]
    height = phase8_browser_results["classicHeightWarning"]
    assert "2 von 4 verbraucht" in height
    assert "Absprunghöhe 4000 m" in height
    assert "Einweisungskurs 1" not in height
    assert "Höhenkonfiguration" in phase8_browser_results["classicNzWarning"]
    training = phase8_browser_results["classicTrainingHint"]
    assert "Bestehender Regelhinweis" in training
    assert "2 von 4 verbraucht" in training
    assert "Sprungkontingent:" not in training


def test_aff_quota_hints_use_compact_overview_and_teacher_requirements(phase8_browser_results):
    aff2 = phase8_browser_results["aff2Hint"]
    assert "AFF: 2/7 | AFF-2: 2/3 | AFF-1: 0/4" in aff2
    assert "zwei AFF-Lehrer erforderlich" in aff2
    assert phase8_browser_results["aff2StatusUnchanged"] is True
    aff1 = phase8_browser_results["aff1Hint"]
    assert "AFF: 5/7 | AFF-2: 3/3 | AFF-1: 2/4" in aff1
    assert "ein AFF-Lehrer erforderlich" in aff1
    assert phase8_browser_results["aff1StatusUnchanged"] is True


def test_aff_hint_invariance_missing_course_and_deduplication(phase8_browser_results):
    assert phase8_browser_results["affPaidInvariant"] is True
    assert phase8_browser_results["affPaidHint"] == phase8_browser_results["aff1Hint"]

    missing = phase8_browser_results["affNoCourseHint"]
    assert "AFF: " not in missing
    assert "0/0" not in missing
    assert "zwei AFF-Lehrer erforderlich" in missing

    duplicate2 = phase8_browser_results["aff2DuplicateHint"]
    assert phase8_browser_results["aff2TeacherMentionCount"] == 1
    assert "Schüler-AFF-2-Lehrer erfordert zwei AFF-Lehrer." in duplicate2
    assert "Bitte Lehrer ergänzen" in duplicate2
    assert "AFF-2: zwei AFF-Lehrer erforderlich." not in duplicate2

    duplicate1 = phase8_browser_results["aff1DuplicateHint"]
    assert phase8_browser_results["aff1TeacherMentionCount"] == 1
    assert "Schüler-AFF-1-Lehrer erfordert genau einen AFF-Lehrer." in duplicate1
    assert "AFF-1: ein AFF-Lehrer erforderlich." not in duplicate1


def test_submit_version_protects_quota_caches(phase8_browser_results):
    course = phase8_browser_results["courseCache"]
    assert course["oldSubmitVersion"] != course["newSubmitVersion"]
    assert course["calls"] == 2
    assert course["oldMarker"] == "old"
    assert course["freshMarker"] == "new"
    assert course["currentMarker"] == "new"

    aff = phase8_browser_results["affCache"]
    assert aff["calls"] == 2
    assert aff["firstMarker"] == aff["cachedMarker"] == 1
    assert aff["freshMarker"] == 2


def test_status_and_height_cache_keys_include_period_and_submit_version(phase8_browser_results):
    status = phase8_browser_results["statusCache"]
    assert status["calls"] == 3
    assert status["first"] == status["cached"] == "Status 1"
    assert status["otherPeriod"] == "Status 2"
    assert status["afterSubmit"] == "Status 3"

    height = phase8_browser_results["heightCache"]
    assert height["calls"] == 2
    assert height["first"] == height["cached"] == [1501]
    assert height["fresh"] == [1502]


def _strict_root() -> Path:
    return Path(os.environ["MANIFEST_TEST_ISOLATION_ROOT"]).resolve()


def _chrome_command(profile: Path, page: Path) -> list[str]:
    return [
        str(_chrome_path()), "--headless", "--disable-gpu", "--disable-background-networking",
        "--allow-file-access-from-files", "--no-first-run", "--virtual-time-budget=15000",
        f"--user-data-dir={profile}", "--dump-dom", page.as_uri(),
    ]


def _with_profile(command: list[str], profile: Path) -> list[str]:
    return [
        f"--user-data-dir={profile}" if item.startswith("--user-data-dir=") else item
        for item in command
    ]


def _process_events() -> list[dict]:
    path = _strict_root() / "output" / "browser_section" / "process_log.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


requires_strict_root = pytest.mark.skipif(
    not os.environ.get("MANIFEST_TEST_ISOLATION_ROOT"),
    reason="Chrome-Negativtests nur im Strict-Isolation-Root",
)


@requires_strict_root
def test_chrome_guard_rejects_unapproved_invocations(tmp_path, monkeypatch):
    page = tmp_path / "index.html"
    page.write_text("<!doctype html><title>isolation negative</title>", encoding="utf-8")
    profile = tmp_path / "profile"
    valid = _chrome_command(profile, page)
    before = sum(event["event"] == "started" for event in _process_events())

    def expect_blocked(command, **kwargs):
        with pytest.raises(TestExternalProcessProtectionError):
            subprocess.run(
                command, capture_output=True, text=True, timeout=5, check=False, **kwargs
            )

    fake_chrome = tmp_path / "chrome.exe"
    fake_chrome.write_bytes(b"artificial non-browser")
    with monkeypatch.context() as patch:
        patch.setattr(chrome_isolation, "CHROME_EXECUTABLE", fake_chrome)
        expect_blocked([str(fake_chrome), *valid[1:]])
    expect_blocked(["cmd", "/c", "echo", "must-not-run"])
    expect_blocked(_with_profile(valid, _strict_root().parent / "outside" / "profile"))

    foreign = tmp_path / "foreign" / "profile"
    foreign.mkdir(parents=True)
    (foreign / "Cookies").write_text("artificial-existing-session", encoding="utf-8")
    expect_blocked(_with_profile(valid, foreign))

    expect_blocked(valid[:-1] + ["--remote-debugging-port=9222", valid[-1]])
    expect_blocked(valid[:-1] + ["--no-sandbox", valid[-1]])
    expect_blocked(valid[:-1] + ["https://example.invalid/probe"])
    expect_blocked(valid, shell=True)

    with pytest.raises(TestExternalProcessProtectionError):
        subprocess.Popen(valid, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    after = sum(event["event"] == "started" for event in _process_events())
    assert after == before, "Ein ungueltiger Aufruf hat tatsaechlich einen Prozess gestartet"


@requires_strict_root
def test_chrome_loopback_proxy_and_process_cleanup(tmp_path):
    profile = tmp_path / "profile"
    page = tmp_path / "index.html"
    page.write_text(
        """<!doctype html><body data-proxy="pending"><script>
Promise.allSettled([
  fetch("http://127.0.0.1:5001/numeric").catch(() => "blocked"),
  fetch("http://localhost:5001/localhost").catch(() => "blocked")
]).then(() => { document.body.dataset.proxy = "blocked"; });
</script></body>""",
        encoding="utf-8",
    )
    connections = []
    stop = threading.Event()
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("127.0.0.1", 5001))
    listener.listen(4)
    listener.settimeout(0.25)

    def accept_loop():
        while not stop.is_set():
            try:
                connection, address = listener.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            connections.append(address)
            connection.close()

    thread = threading.Thread(target=accept_loop, daemon=True)
    thread.start()
    try:
        result = subprocess.run(
            _chrome_command(profile, page),
            capture_output=True, text=True, encoding="utf-8", timeout=60, check=True,
        )
    finally:
        stop.set()
        listener.close()
        thread.join(timeout=3)

    evidence_dir = _strict_root() / "output" / "browser_section"
    evidence_dir.mkdir(parents=True, exist_ok=True)
    (evidence_dir / "loopback_dom.html").write_text(result.stdout, encoding="utf-8")
    assert not connections, f"Direkte Loopback-Verbindung trotz Proxy-Blockade: {connections}"
    assert 'data-proxy="blocked"' in result.stdout, result.stdout[-1000:]

    started = [
        event for event in _process_events()
        if event["event"] == "started" and event.get("profile") == str(profile)
    ]
    closed = [
        event for event in _process_events()
        if event["event"] == "job_closed" and event.get("profile") == str(profile)
    ]
    assert started and closed, "Start/Job-Close wurde nicht vollstaendig protokolliert"
    assert started[-1]["pid"] == closed[-1]["pid"]
    (evidence_dir / "loopback_result.json").write_text(
        json.dumps({
            "direct_loopback_connections": connections,
            "started_pid": started[-1]["pid"],
            "job_closed_pid": closed[-1]["pid"],
            "profile": str(profile),
            "dom": str(evidence_dir / "loopback_dom.html"),
        }, indent=2),
        encoding="utf-8",
    )
