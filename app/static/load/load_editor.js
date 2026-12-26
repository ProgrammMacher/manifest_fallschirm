// === MANIFEST FILE START: app/static/load/load_editor.js ===
// C:\manifest_fallschirm\app\static\load\load_editor.js
(async () => {
  "use strict";
  const blockAlgorithms = await import("./load_block_algorithms.js");
  blockAlgorithms.configureStatusGroupsFromDocument();
  const validationFeedback = await import("./load_validation_feedback.js");

  // ---------------------------------------------------------------------------
  // 1) Konstanten
  // ---------------------------------------------------------------------------
  const registryCfg = document.getElementById("status-registry-config");
  if (!registryCfg) throw new Error("Statusregistry-Konfiguration fehlt");
  const OFFICIAL_STATUS_CODES = JSON.parse(registryCfg.getAttribute("data-official-status-codes"));
  const STATUS_GROUPS = JSON.parse(registryCfg.getAttribute("data-status-groups"));
  const DISPLAY_LABELS = JSON.parse(registryCfg.getAttribute("data-display-labels"));
  const STUDENT_STATUSES = STATUS_GROUPS.instruction_student;
  const TD_STATUSES = STATUS_GROUPS.tandem_pilot;
  const VIDEO_STATUS_CODES = STATUS_GROUPS.video;
  const TANDEM_GUEST_ALLOWED_STATUSES = STATUS_GROUPS.tandem_guest;
  const TANDEMMASTER_STATUSES = STATUS_GROUPS.tandem_pilot;
  const AFF_STUDENT_STATUSES = STATUS_GROUPS.aff_student;
  const MEMBER_ONLY_STATUSES = STATUS_GROUPS.member.filter(
    (code) => !STATUS_GROUPS.teacher.includes(code)
  );
  const PARTNER_ONLY_STATUSES = STATUS_GROUPS.partner_member;
  const GUEST_ONLY_STATUSES = STATUS_GROUPS.guest;
  function isOfficialStatusCode(code) {
    return OFFICIAL_STATUS_CODES.includes(safeStr(code));
  }
  function isAllowedStatusValue(code) {
    return isOfficialStatusCode(code) || Boolean(pricingSpecialStatusIdFromValue(code));
  }
  const TANDEM_PALETTE_SIZE = 10;
  const INSTRUCTION_PALETTE_SIZE = 5;
  const CLIPBOARD_KEY = "manifest_load_clipboard_v1";

  // Draft / Restore
  const DRAFT_PREFIX = "manifest_load_editor_draft_v1:";
  const LAST_SUBMIT_PREFIX = "manifest_load_editor_last_submit_v1:";
  const SAVE_PENDING_PREFIX = "manifest_load_editor_save_pending_v1:";
  const SAVE_STATE_IGNORED_FIELDS = new Set(["return_to", "show", "period", "from", "to"]);
  const COMPLETION_DIRTY_MESSAGE = "Bitte zuerst die Änderungen am Load speichern.";
  const AUTO_RESTORE_WINDOW_MS = 5 * 60 * 1000; // 5 Minuten
  const DRAFT_SAVE_DEBOUNCE_MS = 250;

  // UX Hint (einmal pro Page Load)
  const FILL_HINT_DURATION_MS = 4000;
  const MAX_EXTRA_SEATS_PER_LOAD = 4;

  // Gültige Höhen: aus zentraler Quelle (Template-data-attr), sonst Fallback.
  const VALID_HEIGHTS = new Set();
  (function hydrateValidHeights() {
    const cfg = document.getElementById("load-editor-config");
    const raw = cfg ? (cfg.getAttribute("data-global-heights") || cfg.getAttribute("data-valid-heights") || "") : "";
    raw.split(",").forEach((v) => {
      const n = parseInt(v, 10);
      if (Number.isFinite(n)) VALID_HEIGHTS.add(n);
    });
    if (VALID_HEIGHTS.size === 0) {
      [600, 1500, 3000, 3500, 4000, 6000, 7500].forEach((n) => VALID_HEIGHTS.add(n));
    }
  })();

  // Schirmmiete (gear_rental)
  const GEAR_RENTAL_FIELD_ALIASES = ["gear_rental", "schirmmiete", "rental"];

  // ---------------------------------------------------------------------------
  // 2) State
  // ---------------------------------------------------------------------------
  let currentLoadHeight = null;
  let statusList = [];
  let pricingSpecialStatusList = [];
  const seatStatusListCache = Object.create(null);
  const personCache = Object.create(null);
  const payloadWeights = Object.create(null);
  let instructionWarnTwoTeachers = false;
  let lastPayloadTotal = null;
  let lastMaxPayload = null;
  let payloadCalculationId = 0;
  let payloadRefreshRunning = false;
  let payloadRefreshFailed = false;
  let __autoLoadHeightInProgress = false;
  let __ruleValidationDirty = false;
  let __ruleValidationBaseline = null;
  let __ruleValidationTimer = null;
  let __ruleValidationRequestId = 0;
  let __validatorViolations = [];
  let __ruleValidationTransportError = false;

  // Draft state
  let __draftSaveTimer = null;
  let __serverDraftBaseline = null;
  let __saveStateBaseline = null;
  let __readingSaveState = false;
  let __pageLoadedAt = Date.now();

  // Guard: doppelte Bindings vermeiden
  let __submitGuardBound = false;
  let __aircraftVisibilityBound = false;

  // ---------------------------------------------------------------------------
  // 3) Kleine Utils
  // ---------------------------------------------------------------------------
  const qs = (sel, root = document) => root.querySelector(sel);
  const qsa = (sel, root = document) => Array.from(root.querySelectorAll(sel));
  const safeInt = (v, def = 0) => {
    const n = parseInt(String(v ?? "").trim(), 10);
    return Number.isFinite(n) ? n : def;
  };
  const safeStr = (v) => String(v ?? "").trim();

  function nowMs() {
    return Date.now();
  }

  function getSaveForm() {
    return (
      qs("#load-save-form") ||
      qs('form[action*="/loads/"][action*="/save"]') ||
      qs("form")
    );
  }

  function getLoadIdFromFormAction() {
    const form = getSaveForm();
    const action = safeStr(form?.getAttribute("action"));
    const m = action.match(/\/loads\/(\d+)\/save/);
    return m ? m[1] : null;
  }

  function loadCreatedAtIdentity() {
    return safeStr(getSaveForm()?.dataset.loadCreatedAt);
  }

  function loadCreatedAtMs() {
    const raw = loadCreatedAtIdentity();
    if (!raw) return null;
    // created_at ist naiver UTC; aware ISO-Werte behalten ihren Offset.
    const normalized = /(?:Z|[+-]\d{2}:\d{2})$/i.test(raw) ? raw : `${raw}Z`;
    const parsed = Date.parse(normalized);
    return Number.isFinite(parsed) ? parsed : null;
  }

  function draftKey(loadId) {
    return `${DRAFT_PREFIX}${loadId}`;
  }

  function submitKey(loadId) {
    return `${LAST_SUBMIT_PREFIX}${loadId}`;
  }

  function setLastSubmitNow(loadId) {
    try {
      localStorage.setItem(submitKey(loadId), String(nowMs()));
    } catch (_) {}
  }

  function getLastSubmitMs(loadId) {
    try {
      const raw = localStorage.getItem(submitKey(loadId));
      const n = raw ? parseInt(raw, 10) : 0;
      if (!Number.isFinite(n) || n <= 0) return 0;
      const createdAt = loadCreatedAtMs();
      // Ein Submit vor Entstehung dieses Loads darf weder Restore noch Caches steuern.
      if (createdAt === null || n < createdAt) return 0;
      return n;
    } catch (_) {
      return 0;
    }
  }

  function clearLastSubmit(loadId) {
    try {
      localStorage.removeItem(submitKey(loadId));
    } catch (_) {}
  }

  // Nur pro Browser-Tab: ein tatsächlich abgesendeter Save ist erst nach
  // erfolgreicher Serverbestätigung oder ausdrücklichem Verwerfen erledigt.
  function savePendingKey(loadId) {
    return `${SAVE_PENDING_PREFIX}${loadId}`;
  }

  function setSavePending(loadId) {
    try { sessionStorage.setItem(savePendingKey(loadId), String(nowMs())); } catch (_) {}
  }

  function hasSavePending(loadId) {
    try {
      const raw = sessionStorage.getItem(savePendingKey(loadId));
      if (!raw) return false;
      // Ältere boolesche Merker sind nur zusammen mit einem gültigen Submit-Zeitpunkt
      // eindeutige Hinweise auf einen fehlgeschlagenen Save desselben Loads.
      if (raw === "1") return getLastSubmitMs(loadId) > 0;
      const pendingAt = Number(raw);
      const createdAt = loadCreatedAtMs();
      return Number.isFinite(pendingAt) && pendingAt > 0 &&
        createdAt !== null && pendingAt >= createdAt;
    } catch (_) { return false; }
  }

  function clearSavePending(loadId) {
    try { sessionStorage.removeItem(savePendingKey(loadId)); } catch (_) {}
  }

  // Base seat count aus aktuellem Aircraft-Select (Optionstext: "(n Sitze)")
  function getBaseSeatCount() {
    const aircraftSelect = qs('select[name="aircraft_id"]');
    if (!aircraftSelect) {
      const seats = qsa("tr.seat-row[data-seat]")
        .map((r) => safeInt(r.dataset.seat, 0))
        .filter((n) => n > 0);
      return seats.length ? Math.max(...seats) : 0;
    }
    const opt = aircraftSelect.options[aircraftSelect.selectedIndex];
    const configuredSeats = safeInt(opt?.dataset.seats, 0);
    if (configuredSeats > 0) return configuredSeats;
    const txt = opt ? opt.textContent : "";
    const m = String(txt).match(/\((\d+)\s*Sitze\)/i);
    if (m) return safeInt(m[1], 0);

    const maxSeat = Math.max(...qsa("tr.seat-row[data-seat]").map((r) => safeInt(r.dataset.seat, 0)), 0);
    return maxSeat > 2 ? (maxSeat - 2) : maxSeat;
  }

  function areAllBaseSeatsFilled() {
    const base = getBaseSeatCount();
    if (!base) return false;
    for (let s = 1; s <= base; s++) {
      const hid = qs(`#seat_${s}_person`);
      if (!hid || !safeStr(hid.value)) return false;
    }
    return true;
  }

  // Extrasitz-UI: hidden input (editor_inner.html)
  function getExtraSeatsUiCount() {
    const hidden = qs("#extra_seats_ui");
    if (!hidden) return 0;
    const v = safeInt(hidden.value, 0);
    return Math.max(0, Math.min(MAX_EXTRA_SEATS_PER_LOAD, v));
  }

  function setExtraSeatsUiCount(n) {
    const hidden = qs("#extra_seats_ui");
    if (!hidden) return;
    const v = Math.max(0, Math.min(MAX_EXTRA_SEATS_PER_LOAD, safeInt(n, 0)));
    hidden.value = String(v);
  }

  function getOccupiedExtraSeatCount(baseSeatCount = getBaseSeatCount()) {
    if (!baseSeatCount) return 0;
    let occupied = 0;
    for (let seat = baseSeatCount + 1; seat <= baseSeatCount + MAX_EXTRA_SEATS_PER_LOAD; seat++) {
      if (isSeatRowOccupied(seat)) occupied += 1;
    }
    return Math.max(0, Math.min(MAX_EXTRA_SEATS_PER_LOAD, occupied));
  }

  function syncExtraSeatsUiCount(baseSeatCount = getBaseSeatCount()) {
    const synced = Math.max(getExtraSeatsUiCount(), getOccupiedExtraSeatCount(baseSeatCount));
    setExtraSeatsUiCount(synced);
    return synced;
  }

  function updateExtraSeatButtonState(baseSeatCount = getBaseSeatCount()) {
    const button = qs("#add_extra_seat");
    if (!button) return;
    const current = syncExtraSeatsUiCount(baseSeatCount);
    const locked = button.dataset.locked === "1";
    button.disabled = locked || current >= MAX_EXTRA_SEATS_PER_LOAD;
    if (current >= MAX_EXTRA_SEATS_PER_LOAD) {
      button.setAttribute("aria-disabled", "true");
      button.title = `Maximal ${MAX_EXTRA_SEATS_PER_LOAD} Extrasitze pro Load.`;
    } else {
      button.removeAttribute("aria-disabled");
      button.removeAttribute("title");
    }
  }

  function bindExtraSeatButton() {
    const button = qs("#add_extra_seat");
    if (!button || button.dataset.bound === "1") return;
    button.dataset.bound = "1";
    button.dataset.locked = button.disabled ? "1" : "0";

    updateExtraSeatButtonState();

    button.addEventListener("click", () => {
      const baseSeatCount = getBaseSeatCount();
      const current = syncExtraSeatsUiCount(baseSeatCount);
      if (current >= MAX_EXTRA_SEATS_PER_LOAD) {
        updateExtraSeatButtonState(baseSeatCount);
        return;
      }
      setExtraSeatsUiCount(current + 1);
      const aircraftSelect = qs('select[name="aircraft_id"]');
      if (aircraftSelect) {
        aircraftSelect.dispatchEvent(new Event("change"));
      } else {
        updateExtraSeatButtonState(baseSeatCount);
        updateLiveLogic();
        scheduleDraftSave();
      }
    });
  }

  function isSeatRowOccupied(seatNo) {
    const hid = qs(`#seat_${seatNo}_person`);
    return !!(hid && safeStr(hid.value));
  }

  function normalizeHeightValue(h) {
    const n = safeInt(h, 0);
    return VALID_HEIGHTS.has(n) ? n : 0;
  }

  function seatFromId(id, suffix) {
    const m = String(id ?? "").match(new RegExp(`^seat_(\\d+)_${suffix}$`));
    return m ? safeInt(m[1], 0) : 0;
  }

// ---------------------------------------------------------------------------
// 4) DOM Helper pro Seat
// ---------------------------------------------------------------------------
function elPersonInput(seat) { return qs(`input.person-input[data-seat="${seat}"]`); }
function elPersonId(seat) { return qs(`#seat_${seat}_person`); }
function elStatus(seat) { return qs(`#seat_${seat}_status_code`); }
function elPricingSpecialStatusId(seat) { return qs(`#seat_${seat}_pricing_special_status_id`); }
function elHeight(seat) { return qs(`#seat_${seat}_height_m`); }
function elHeightAttempted(seat) { return qs(`#seat_${seat}_height_attempted`); }
function elAffRepeat(seat) { return qs(`#seat_${seat}_is_aff_repeat`); }
function elAffConfirm(seat) { return qs(`#seat_${seat}_aff_confirm`); }
function elStudentConfirm(seat) { return qs(`#seat_${seat}_student_confirm`); }
function elStatusHints(seat) { return qs(`#seat_${seat}_status_hints`); }
function elAffRepeatWrapper(seat) { return qs(`#seat_${seat}_aff_repeat_wrapper`); }
function currentSubmitVersion() {
  return safeStr(getLastSubmitMs(safeStr(getLoadIdFromFormAction())));
}
const affQuotaCache = new Map();
const courseQuotaDetailCache = new Map();
async function fetchCourseQuotaDetail(personId, heightM, pricingModelId) {
  const pid = safeStr(personId);
  if (!pid) return null;
  const key = `${pid}|${safeStr(heightM) || "none"}|${safeStr(pricingModelId) || "none"}|${currentSubmitVersion() || "none"}`;
  if (courseQuotaDetailCache.has(key)) return courseQuotaDetailCache.get(key);
  const params = new URLSearchParams({ person_id: pid });
  if (safeStr(heightM)) params.set("height_m", safeStr(heightM));
  if (safeStr(pricingModelId)) params.set("pricing_model_id", safeStr(pricingModelId));
  try {
    const res = await fetch(`/loads/api/course/quota?${params.toString()}`);
    if (!res.ok) return null;
    const data = await res.json();
    courseQuotaDetailCache.set(key, data);
    return data;
  } catch (_) {
    return null;
  }
}
async function fetchAffQuota(personId) {
  const pid = safeStr(personId);
  if (!pid) return null;
  const key = `${pid}|${currentSubmitVersion() || "none"}`;
  if (affQuotaCache.has(key)) return affQuotaCache.get(key);
  try {
    const res = await fetch(`/loads/api/aff/quota?person_id=${encodeURIComponent(pid)}`);
    if (!res.ok) return null;
    const data = await res.json();
    affQuotaCache.set(key, data);
    return data;
  } catch (_) {
    return null;
  }
}
const trainingPreselectionRequests = new Map();

function trainingPricingModelId() {
  try {
    const cfg = document.getElementById("load-editor-config");
    return cfg ? safeStr(cfg.getAttribute("data-pricing-model-id")) : "";
  } catch (_) {
    return "";
  }
}

function trainingOtherEntriesSignature(seat) {
  return JSON.stringify(
    collectEntriesFromDom()
      .filter((entry) => entry.seat !== safeInt(seat, 0))
      .map((entry) => ({
        seat: entry.seat,
        personId: safeStr(entry.personId),
        status: safeStr(entry.status),
        height: safeInt(entry.height, 0),
      }))
  );
}

function trainingContextSnapshot(seat) {
  const seatNo = safeInt(seat, 0);
  const select = elStatus(seatNo);
  const person = elPersonId(seatNo);
  const height = elHeight(seatNo);
  const form = getSaveForm();
  return {
    seat: seatNo,
    loadId: safeStr(getLoadIdFromFormAction()),
    formAction: safeStr(form?.getAttribute("action")),
    personId: safeStr(person?.value),
    heightM: safeStr(height?.value),
    loadHeight: safeStr(elLoadHeight()?.value),
    pricingModelId: trainingPricingModelId(),
    submitMs: getLastSubmitMs(safeStr(getLoadIdFromFormAction())),
    capturedAt: nowMs(),
    savedStatus: safeStr(select?.dataset.savedStatus),
    personInitial: safeStr(person?.dataset.initial),
    serverHeight: safeStr(height?.dataset.serverHeight),
    manualStatus: safeStr(select?.value),
    manualSelected: select?.dataset.userSelected === "1",
    autoSelected: select?.dataset.autoSelected === "1",
    otherEntries: trainingOtherEntriesSignature(seatNo),
  };
}

function captureTrainingPreselectionContext(seat) {
  const context = trainingContextSnapshot(seat);
  const requestId = (trainingPreselectionRequests.get(context.seat) || 0) + 1;
  trainingPreselectionRequests.set(context.seat, requestId);
  context.requestId = requestId;
  return context;
}

function trainingContextIsCurrent(context) {
  if (!context || trainingPreselectionRequests.get(context.seat) !== context.requestId) {
    return false;
  }
  const row = qs(`tr.seat-row[data-seat="${context.seat}"]`);
  if (!row || row.isConnected === false) return false;
  const current = trainingContextSnapshot(context.seat);
  if (current.submitMs !== context.submitMs) return false;
  // Auch ein Submit in derselben Millisekunde wie die Kontext-Erfassung
  // macht die ausstehende Empfehlung konservativ ungültig.
  if (current.submitMs && current.submitMs >= context.capturedAt) return false;
  return [
    "loadId", "formAction", "personId", "heightM", "loadHeight",
    "pricingModelId", "submitMs", "savedStatus", "personInitial", "serverHeight", "otherEntries",
  ].every((key) => current[key] === context[key]);
}

function trainingSeatEligibleForPreference(context) {
  if (!context || !context.loadId || !context.personId || !context.heightM || !context.pricingModelId) {
    return false;
  }
  // Diese Marker identifizieren einen bereits serverseitig gespeicherten Sitz.
  if (context.savedStatus || context.personInitial || context.serverHeight) return false;
  const select = elStatus(context.seat);
  const input = elPersonInput(context.seat);
  const height = elHeight(context.seat);
  return !!(
    select && !select.disabled && input && !input.disabled && height && !height.disabled
  );
}

function trainingManualStatusProtected(context) {
  const select = elStatus(context.seat);
  if (!select || select.disabled || select.dataset.userSelected === "1") return true;
  if (context.manualSelected) return true;
  if (context.manualStatus && !context.autoSelected) return true;
  const current = safeStr(select.value);
  return !!current && select.dataset.autoSelected !== "1";
}

function trainingRuleEntries(context, candidate = "") {
  const entries = collectEntriesFromDom()
    .filter((entry) => entry.seat !== context.seat)
    .map((entry) => ({
      seat: entry.seat,
      person_id: safeInt(entry.personId, 0),
      status: safeStr(entry.status),
    }));
  if (candidate) {
    entries.push({
      seat: context.seat,
      person_id: safeInt(context.personId, 0),
      status: candidate,
    });
  }
  return entries;
}

async function requestTrainingRuleValidation(loadId, entries) {
  try {
    const response = await fetch(`/loads/api/${encodeURIComponent(loadId)}/rule-validation`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ entries, legacy: false }),
    });
    if (!response.ok) return null;
    const data = await response.json();
    return data && Array.isArray(data.violations) ? data : null;
  } catch (_) {
    return null;
  }
}

function trainingViolationSignature(violation) {
  return JSON.stringify({
    code: safeStr(violation?.code),
    message: safeStr(violation?.message),
    severity: safeStr(violation?.severity),
    seats: (violation?.seat_numbers || []).map((value) => safeInt(value, 0)).sort((a, b) => a - b),
    people: (violation?.person_ids || []).map((value) => safeInt(value, 0)).sort((a, b) => a - b),
    blocks: (violation?.block_ids || []).map(safeStr).sort(),
  });
}

function trainingNewViolations(baseline, candidate) {
  const existing = new Set((baseline || []).map(trainingViolationSignature));
  return (candidate || []).filter((violation) => !existing.has(trainingViolationSignature(violation)));
}

async function checkTrainingCandidateLoadRules(context, candidate, baselinePromise) {
  const baseline = await baselinePromise;
  if (!trainingContextIsCurrent(context) || !baseline) return null;
  const result = await requestTrainingRuleValidation(
    context.loadId,
    trainingRuleEntries(context, candidate)
  );
  if (!trainingContextIsCurrent(context) || !result) return null;
  const violations = trainingNewViolations(baseline.violations, result.violations);
  return { allowed: violations.length === 0, violations };
}

function trainingStatusLabel(code, rows) {
  const found = (rows || []).find((row) => safeStr(row?.code) === safeStr(code));
  return safeStr(found?.label) || safeStr(code);
}

function setTrainingPreselectionHint(seat, hint) {
  const select = elStatus(seat);
  const container = elStatusHints(seat);
  if (!select) return;
  const previous = safeStr(select.dataset.trainingPreselectionHint);
  const next = safeStr(hint);
  if (container) {
    let base = safeStr(container.textContent);
    if (previous && base === previous) base = "";
    else if (previous && base.endsWith(previous)) {
      base = base.slice(0, -previous.length).replace(/[ •]+$/, "");
    }
    container.textContent = [base, next].filter(Boolean).join(" • ");
  }
  select.dataset.trainingPreselectionHint = next;
}

function trainingPreferenceKey(context) {
  return [context.loadId, context.personId, context.heightM, context.pricingModelId].join("|");
}

function applyTrainingPreferredOption(select) {
  const code = safeStr(select?.dataset.trainingPreferredStatus);
  const key = safeStr(select?.dataset.trainingPreferredKey);
  if (!select || !code || !key) return;
  const seat = seatFromId(select.id, "status_code");
  if (!seat || key !== trainingPreferenceKey(trainingContextSnapshot(seat))) return;
  const placeholder = select.options[0];
  const preferred = Array.from(select.options).find((option) => safeStr(option.value) === code);
  if (placeholder && preferred && preferred !== placeholder.nextSibling) {
    const selectedValue = select.value;
    select.insertBefore(preferred, placeholder.nextSibling);
    select.value = selectedValue;
  }
}

function finishTrainingPreselection(context, { candidate = "", preferred = "", hint = "", clearAuto = false } = {}) {
  if (!trainingContextIsCurrent(context)) return;
  const select = elStatus(context.seat);
  if (!select) return;
  const manualProtected = trainingManualStatusProtected(context);
  const option = (code) => Array.from(select.options).find((item) => safeStr(item.value) === safeStr(code));
  if (candidate && !option(candidate)) return;

  // Bei manuellen Werten ist nur die Optionsreihenfolge erlaubt, niemals der Wert.
  if (!manualProtected) {
    if (candidate) {
      select.value = candidate;
      select.dataset.autoSelected = "1";
      select.dataset.userSelected = "";
    } else if (clearAuto && select.dataset.autoSelected === "1") {
      select.value = "";
      delete select.dataset.autoSelected;
    }
    select.dataset.prevValue = safeStr(select.value);
  }

  if (preferred) {
    select.dataset.trainingPreferredStatus = preferred;
    select.dataset.trainingPreferredKey = trainingPreferenceKey(context);
  } else {
    delete select.dataset.trainingPreferredStatus;
    delete select.dataset.trainingPreferredKey;
  }
  applyTrainingPreferredOption(select);
  setTrainingPreselectionHint(context.seat, hint);
}

async function applyTrainingStatusPreselection(seat, context, person) {
  if (!trainingSeatEligibleForPreference(context)) return;
  const p = person || await getPerson(context.personId);
  if (!trainingContextIsCurrent(context) || !p || !(p.is_student || p.is_aff_student)) return;

  const hselForFilter = elHeight(seat);
  const heightUserChosen = !!(hselForFilter && hselForFilter.dataset.userModified === "1");
  const seatHeightVal = heightUserChosen ? safeStr(hselForFilter?.value) : "";
  const rows = await loadSeatStatusList(seat, context.personId, p, seatHeightVal);
  if (!trainingContextIsCurrent(context)) return;
  const courseQuota = await fetchCourseQuotaDetail(
    context.personId,
    seatHeightVal,
    context.pricingModelId
  );
  const affQuota = p.is_aff_student ? await fetchAffQuota(context.personId) : null;
  if (!trainingContextIsCurrent(context)) return;

  const failureHint = "Automatische Vorauswahl nicht möglich: Kurs- oder Load-Regeldaten konnten nicht vollständig geprüft werden.";
  if (
    !Array.isArray(rows) || !courseQuota ||
    !Array.isArray(courseQuota.preselection_candidates) ||
    (p.is_aff_student && (
      !affQuota || !Object.prototype.hasOwnProperty.call(affQuota, "next_regular_status")
    ))
  ) {
    finishTrainingPreselection(context, { hint: failureHint });
    return;
  }

  const rawClassicCandidates = courseQuota.preselection_candidates.map(safeStr).filter(Boolean);
  const classicQuotaByStatus = new Map(
    (courseQuota.quotas || [])
      .map((item) => [safeStr(item.status_code), item])
      .filter(([code]) => !!code)
  );
  const classicMetadataConsistent = (
    rawClassicCandidates.every((code) => {
      if (code === "Schüler") return true;
      const item = classicQuotaByStatus.get(code);
      return !!item && Number(item.remaining || 0) > 0;
    }) &&
    !(rawClassicCandidates.includes("Schüler") &&
      courseQuota.has_any_course === true && courseQuota.all_exhausted === false) &&
    !(Array.isArray(courseQuota.open_codes) && courseQuota.open_codes.length > 0 &&
      rawClassicCandidates.length === 0)
  );
  const affCandidate = p.is_aff_student ? safeStr(affQuota.next_regular_status) : "";
  const affCourseOpen = p.is_aff_student &&
    affQuota?.has_invoice === true &&
    Number(affQuota.total_remaining || 0) > 0;
  const affMetadataConsistent = !p.is_aff_student || (
    (!affCandidate || AFF_STUDENT_STATUSES.includes(affCandidate)) &&
    (!affCandidate || affQuota.has_invoice === true) &&
    (!affCandidate || Number(affQuota.total_remaining || 0) > 0) &&
    (!(affQuota.regular_completed === true) || !affCandidate) &&
    (!affCourseOpen || !!affCandidate)
  );
  if (!classicMetadataConsistent || !affMetadataConsistent) {
    finishTrainingPreselection(context, { hint: failureHint });
    return;
  }

  const select = elStatus(seat);
  if (!select) return;
  const optionCodes = new Set(
    Array.from(select.options).map((option) => safeStr(option.value)).filter(Boolean)
  );
  const allowed = allowedStatusesForPerson(p, rows);
  const eligible = new Set(allowed.filter((code) =>
    optionCodes.has(code) &&
    personAllowedForStatus(p, code) &&
    isStatusAllowedInAuffuellerContext(seat, code)
  ));
  const classicCandidates = Array.from(new Set(
    rawClassicCandidates.filter((code) => eligible.has(code))
  ));
  const affEligible = !!affCandidate && eligible.has(affCandidate);

  let baselinePromise = null;
  const checkLoadRules = (candidate) => {
    if (!baselinePromise) {
      baselinePromise = requestTrainingRuleValidation(
        context.loadId,
        trainingRuleEntries(context)
      );
    }
    return checkTrainingCandidateLoadRules(context, candidate, baselinePromise);
  };

  let selected = "";
  let preferred = "";
  let rejection = "";
  let teacherHint = "";
  if (affEligible) {
    const result = await checkLoadRules(affCandidate);
    if (!trainingContextIsCurrent(context)) return;
    if (!result) {
      finishTrainingPreselection(context, { hint: failureHint });
      return;
    }
    const violations = result.violations || [];
    const hasTeacherShortage = violations.some((item) =>
      item.code === "aff2_missing_teachers" || item.code === "aff_teachers_insufficient"
    );
    // Fehlende AFF-Lehrer sind ein Hinweis zur Vorauswahl, kein Grund für
    // einen Fallback auf normalen Schüler. Die Save-Validierung bleibt hart.
    // aff_assignment_invalid darf nur zusammen mit einem Lehrermangel als
    // begleitender Hinweis behandelt werden; allein ist er ein harter Verstoß.
    const hardViolations = violations.filter((item) => {
      if (item.code === "aff2_missing_teachers" || item.code === "aff_teachers_insufficient") {
        return false;
      }
      if (item.code === "aff_assignment_invalid" && hasTeacherShortage) return false;
      return true;
    });
    const messages = violations.map((item) => safeStr(item.message)).filter(Boolean);
    if (!hardViolations.length) {
      selected = affCandidate;
      preferred = affCandidate;
      if (hasTeacherShortage) {
        const requirement = affCandidate === "Schueler-Aff-2"
          ? "Für diesen AFF-2-Sprung werden zwei AFF-Lehrer benötigt."
          : "Für diesen AFF-1-Sprung wird ein AFF-Lehrer benötigt.";
        teacherHint = [requirement, ...messages, "Bitte Lehrer ergänzen; die Speichervalidierung bleibt verbindlich."]
          .filter(Boolean).join(" ");
      }
    } else {
      rejection = messages.join(" ");
    }
  } else if (affCourseOpen) {
    rejection = `Der nächste reguläre AFF-Status (${affCandidate}) ist für die aktuelle Person, Höhe oder Load-Konstellation nicht zulässig.`;
  }

  // Bei offenem AFF-Kontingent gibt es keinen automatischen klassischen
  // Rückfall. Andere zulässige Kursstatus bleiben im Dropdown auswählbar.
  // Ohne offenes AFF-Kontingent bleibt die bisherige klassische Logik gleich.
  if (!selected && !affCourseOpen && classicCandidates.length === 1) {
    const candidate = classicCandidates[0];
    const result = await checkLoadRules(candidate);
    if (!trainingContextIsCurrent(context)) return;
    if (!result) {
      finishTrainingPreselection(context, { hint: failureHint });
      return;
    }
    if (result.allowed) selected = candidate;
    else rejection = result.violations.map((item) => safeStr(item.message)).filter(Boolean).join(" ");
  }

  const classicLabels = classicCandidates.map((code) => {
    const item = (courseQuota.quotas || []).find((quota) => safeStr(quota.status_code) === code);
    const label = safeStr(item?.status_label) || trainingStatusLabel(code, rows);
    return item ? `${label} (${safeInt(item.remaining, 0)} offen)` : label;
  });
  const allLabels = affEligible
    ? [`${trainingStatusLabel(affCandidate, rows)} (AFF)`, ...classicLabels]
    : classicLabels;
  let hint = "";
  if (selected && preferred) {
    const preferenceHint = allLabels.length > 1
      ? `Bevorzugt: ${trainingStatusLabel(preferred, rows)}. Offene Kursmöglichkeiten: ${allLabels.join(", ")}.`
      : "";
    hint = [preferenceHint, teacherHint].filter(Boolean).join(" ");
  } else if (affCourseOpen) {
    hint = [
      rejection
        ? `Keine automatische AFF-Vorauswahl: ${rejection}`
        : "Keine automatische AFF-Vorauswahl für die aktuelle Person, Höhe und Load-Konstellation.",
      allLabels.length ? `Offene Kursmöglichkeiten: ${allLabels.join(", ")}.` : "",
    ].filter(Boolean).join(" ");
  } else if (classicCandidates.length > 1) {
    hint = `Offene Kursmöglichkeiten: ${allLabels.join(", ")}. Bitte Status manuell wählen.`;
  } else if (rejection) {
    hint = `Keine automatische Vorauswahl: ${rejection}`;
  } else if (!selected) {
    hint = "Keine eindeutige zulässige Kursvorauswahl für die aktuelle Person, Höhe und Load-Konstellation.";
  }

  if (courseQuota.has_any_course === false && !affCourseOpen) {
    const documentationHint = safeStr(courseQuota.warning_no_course) ||
      "Für diese Person sind keine Ausbildungskurse in der Anwendung dokumentiert. Bitte prüfen, ob die Auswahl als Schüler korrekt ist.";
    if (documentationHint && !hint.includes(documentationHint)) {
      hint = [hint, documentationHint].filter(Boolean).join(" ");
    }
  }

  finishTrainingPreselection(context, {
    candidate: selected,
    preferred,
    hint,
    clearAuto: !selected,
  });
}

async function syncAffRepeatUi(seat, keepChecked = true, expectedContext = null) {
  const select = elStatus(seat);
  const checkbox = elAffRepeat(seat);
  const wrapper = elAffRepeatWrapper(seat);
  if (!select || !checkbox) return;
  const isAff = AFF_STUDENT_STATUSES.includes(safeStr(select.value));
  const pid = safeStr(elPersonId(seat)?.value);
  const pidInitial = safeStr(elPersonId(seat)?.dataset.initial);
  const savedRepeat =
    safeStr(checkbox.dataset.initial) === "1" &&
    (!pidInitial || pidInitial === pid);
  // Ohne neuen Kontext bleibt die bisherige Reihenfolge unverändert.
  if (!expectedContext && pidInitial && pid !== pidInitial && safeStr(checkbox.dataset.initial) === "1") {
    if (safeStr(checkbox.dataset.affInitialConsumed) !== "1") {
      checkbox.checked = false;
      checkbox.dataset.affInitialConsumed = "1";
      checkbox.dataset.initialApplied = "1";
    }
  }
  let available = false;
  if (isAff && pid) {
    const quota = await fetchAffQuota(pid);
    if (expectedContext && !trainingContextIsCurrent(expectedContext)) return;
    available = !!(quota && quota.repeat_allowed);
  }
  if (expectedContext && !trainingContextIsCurrent(expectedContext)) return;

  // Alle DOM-Änderungen erfolgen erst nach der Kontextprüfung.
  // Personenwechsel: gespeicherte Wiederholung nicht auf neue Person übertragen.
  if (expectedContext && pidInitial && pid !== pidInitial && safeStr(checkbox.dataset.initial) === "1") {
    if (safeStr(checkbox.dataset.affInitialConsumed) !== "1") {
      checkbox.checked = false;
      checkbox.dataset.affInitialConsumed = "1";
      checkbox.dataset.initialApplied = "1";
    }
  }
  if (savedRepeat && !available) {
    // Ohne Kurs/vorherigen regulären Sprung nicht anbieten, aber gespeicherte
    // Sprungart als Wert erhalten (keine automatische Umklassifizierung).
    if (wrapper) wrapper.style.display = "none";
    checkbox.checked = true;
    return;
  }
  if (wrapper) wrapper.style.display = isAff && available ? "" : "none";
  if (!isAff || !available) {
    checkbox.checked = false;
    return;
  }
  if (!keepChecked) {
    checkbox.checked = false;
    return;
  }
  if (checkbox.dataset.initialApplied !== "1" && safeStr(checkbox.dataset.initial) === "1") {
    checkbox.checked = true;
    checkbox.dataset.initialApplied = "1";
  }
}
async function updateClassicStatusHints(seat, expectedContext = null) {
  const container = elStatusHints(seat);
  if (!container) return;
  const select = elStatus(seat);
  const pid = safeStr(elPersonId(seat)?.value);
  const heightM = safeStr(elHeight(seat)?.value);
  const status = safeStr(select?.value);
  const trainingHint = safeStr(select?.dataset.trainingPreselectionHint);
  const isAffStatus = AFF_STUDENT_STATUSES.includes(status);
  if (!select || !pid || !heightM || (status && !STUDENT_STATUSES.includes(status) && !isAffStatus)) {
    if (expectedContext && !trainingContextIsCurrent(expectedContext)) return;
    if (trainingHint) setTrainingPreselectionHint(seat, trainingHint);
    else container.textContent = "";
    return;
  }

  if (isAffStatus) {
    const quota = await fetchAffQuota(pid);
    if (expectedContext && !trainingContextIsCurrent(expectedContext)) return;
    const messages = [];
    const isAff2 = status === "Schueler-Aff-2";
    const requirement = isAff2
      ? "AFF-2: zwei AFF-Lehrer erforderlich."
      : "AFF-1: ein AFF-Lehrer erforderlich.";
    const trainingHasRequirement = isAff2
      ? trainingHint.includes("zwei AFF-Lehrer")
      : /ein(?:en)? AFF-Lehrer/.test(trainingHint);
    const hasValue = (value) => value !== undefined && value !== null;
    const hasOverview = quota && quota.has_invoice === true && Number(quota.entitlement || 0) > 0 &&
      ["entitlement", "total_remaining", "regular_2", "regular_1", "phase2_capacity", "phase1_capacity"]
        .every((field) => hasValue(quota[field]));
    if (hasOverview) {
      // total_remaining stammt aus get_aff_quota und berücksichtigt nur reguläre
      // Kurssprünge; Wiederholungen und Einzelsprünge bleiben dadurch außen vor.
      const totalConsumed = Number(quota.entitlement) - Number(quota.total_remaining);
      messages.push(`AFF: ${totalConsumed}/${safeInt(quota.entitlement, 0)} | AFF-2: ${safeInt(quota.regular_2, 0)}/${safeInt(quota.phase2_capacity, 0)} | AFF-1: ${safeInt(quota.regular_1, 0)}/${safeInt(quota.phase1_capacity, 0)}`);
    }
    if (!trainingHasRequirement) messages.push(requirement);
    if (trainingHint && !messages.includes(trainingHint)) messages.push(trainingHint);
    if (expectedContext && !trainingContextIsCurrent(expectedContext)) return;
    container.textContent = messages.join(" • ");
    return;
  }

  let pricingModelId = "";
  try {
    const cfg = document.getElementById("load-editor-config");
    pricingModelId = cfg ? safeStr(cfg.getAttribute("data-pricing-model-id")) : "";
  } catch (_) { pricingModelId = ""; }
  const quota = await fetchCourseQuotaDetail(pid, heightM, pricingModelId);
  if (expectedContext && !trainingContextIsCurrent(expectedContext)) return;
  if (!quota) {
    container.textContent = trainingHint;
    return;
  }
  const messages = [];
  const item = (quota.quotas || []).find((entry) => safeStr(entry.status_code) === status);
  if (item && item.has_invoice) {
    const label = item.status_label || item.name || item.code;
    messages.push(`${safeInt(item.consumed, 0)} von ${safeInt(item.entitlement, 0)} verbraucht`);
    if (item.height_allowed === false) {
      messages.push(
        `${label}: Absprunghöhe ${heightM} m ist laut Preismatrix nicht zulässig.`
      );
    } else if (item.height_allowed === null && pricingModelId) {
      messages.push(
        `Für ${item.name} fehlt in der zugeordneten Preismatrix die Höhenkonfiguration.`
      );
    }
  }
  if (trainingHint && !messages.includes(trainingHint)) messages.push(trainingHint);
  if (expectedContext && !trainingContextIsCurrent(expectedContext)) return;
  container.textContent = messages.join(" • ");
}

function elLoadHeight() { return qs("#load_height_m"); }


// ✅ Schritt 4 (UI/UX): Placeholder für Ampel/Hint unter dem Personfeld
// (wird in editor_inner.html als <div id="seat_{{seat}}_validity_hints"> gerendert)
function elValidityHints(seat) { return qs(`#seat_${seat}_validity_hints`); }

  // ---------------------------------------------------------------------------
  // 5) Invalid-Person: rot hinterlegen
  // ---------------------------------------------------------------------------
  function setInvalidPersonVisual(inputEl, isInvalid) {
    if (!inputEl) return;
    inputEl.classList.toggle("invalid-person", !!isInvalid);
    inputEl.classList.toggle("is-invalid", !!isInvalid);
    inputEl.setAttribute("aria-invalid", isInvalid ? "true" : "false");
  }

  function evalInvalidPersonForSeat(seat) {
    const input = elPersonInput(seat);
    const hid = elPersonId(seat);
    if (!input) return false;
    const name = safeStr(input.value);
    const pid = safeStr(hid?.value);
    const invalid = !!(name && !pid);
    setInvalidPersonVisual(input, invalid);
    return invalid;
  }

  function clearInvalidPersonForSeat(seat) {
    const input = elPersonInput(seat);
    if (!input) return;
    setInvalidPersonVisual(input, false);
  }

  // ---------------------------------------------------------------------------
  // 6) Schirmmiete (gear_rental) UI
  // ---------------------------------------------------------------------------
  function isStatusForbiddenForGearRental(statusCode) {
    const st = safeStr(statusCode);
    if (!st) return true;
    if (isStudentStatusAny(st)) return true;
    if (TANDEM_GUEST_ALLOWED_STATUSES.includes(st)) return true;
    return false;
  }

  function ensureGearRentalSlot(seat) {
    const statusSel = elStatus(seat);
    if (!statusSel) return null;
    const wrap = statusSel.parentElement;
    if (!wrap) return null;
    let slot = wrap.querySelector(`.gear-rental-slot[data-seat="${seat}"]`);
    if (slot) return slot;
    slot = document.createElement("div");
    slot.className = "gear-rental-slot mt-1";
    slot.dataset.seat = String(seat);
    wrap.appendChild(slot);
    return slot;
  }

  function removeGearRentalUi(seat) {
    const slot = ensureGearRentalSlot(seat);
    if (!slot) return;
    slot.innerHTML = "";
  }

  function getGearRentalInputName(seat) {
    return `seat_${seat}_gear_rental`;
  }

  function findInitialGearRentalFromDataset(seat) {
    const sel = elStatus(seat);
    if (!sel || !sel.dataset) return null;
    const raw = safeStr(sel.dataset.gearRentalInitial);
    if (!raw) return null;
    return ["1", "true", "on", "yes", "ja"].includes(raw.toLowerCase());
  }

  function findExistingGearRentalValue(seat) {
    const name = getGearRentalInputName(seat);
    const slot = ensureGearRentalSlot(seat);
    if (slot) {
      const cbInSlot = slot.querySelector(`input[type="checkbox"][name="${CSS.escape(name)}"]`);
      if (cbInSlot) return !!cbInSlot.checked;
      const hiddenInSlot = slot.querySelector(`input[type="hidden"][name="${CSS.escape(name)}"]`);
      if (hiddenInSlot) {
        const v = safeStr(hiddenInSlot.value);
        if (!v) return false;
        return ["1", "true", "on", "yes", "ja"].includes(v.toLowerCase());
      }
    }
    const el = qs(`[name="${CSS.escape(name)}"]`);
    if (!el) return null;
    if (el.type === "checkbox") return !!el.checked;
    const v = safeStr(el.value);
    if (!v) return false;
    return ["1", "true", "on", "yes", "ja"].includes(v.toLowerCase());
  }

  function renderGearRentalUi(seat, { checked = null } = {}) {
    const slot = ensureGearRentalSlot(seat);
    if (!slot) return;
    const status = safeStr(elStatus(seat)?.value);
    if (isStatusForbiddenForGearRental(status)) {
      slot.innerHTML = "";
      return;
    }

    let isChecked = false;
    if (checked !== null) {
      isChecked = !!checked;
    } else {
      const existing = findExistingGearRentalValue(seat);
      if (existing !== null) {
        isChecked = !!existing;
      } else {
        const init = findInitialGearRentalFromDataset(seat);
        if (init !== null) isChecked = !!init;
      }
    }

    slot.innerHTML = "";
    const id = `seat_${seat}_gear_rental_cb`;
    const name = getGearRentalInputName(seat);

    const div = document.createElement("div");
    div.className = "form-check";
    div.innerHTML = `
      <input class="form-check-input" type="checkbox" id="${id}" name="${name}" value="1">
      <input type="hidden" name="${name}" value="0">
      <label class="form-check-label" for="${id}">Fallschirmmiete</label>
    `;
    slot.appendChild(div);

    const cb = qs(`#${CSS.escape(id)}`, slot);
    if (cb) {
      cb.checked = !!isChecked;
      cb.disabled = !!elStatus(seat)?.disabled;
      cb.addEventListener("change", () => {
        scheduleDraftSave();
      });
    }
  }

  function getGearRentalForSeatSerialize(seat) {
    const existing = findExistingGearRentalValue(seat);
    if (existing !== null) return !!existing;
    const init = findInitialGearRentalFromDataset(seat);
    if (init !== null) return !!init;
    return false;
  }

  // ---------------------------------------------------------------------------
  // 7) UX: Ausfüllhinweis (einmal pro Seite)
  // ---------------------------------------------------------------------------
  function ensureFillHintStyles() {
    if (qs("#fill-hint-styles")) return;
    const style = document.createElement("style");
    style.id = "fill-hint-styles";
    style.textContent = `
      .fill-hint-pop{
        position:fixed; z-index:9999; max-width:340px;
        background:rgba(31,41,55,0.98); color:#fff;
        padding:10px 12px; border-radius:12px;
        box-shadow:0 12px 28px rgba(0,0,0,0.25);
        font-size:0.9rem; line-height:1.25;
        pointer-events:none;
        opacity:0; transform:translateY(-2px);
        transition:opacity 140ms ease, transform 140ms ease;
      }
      .fill-hint-pop.show{ opacity:1; transform:translateY(0); }
      .fill-hint-pop .title{ font-weight:800; margin:0 0 4px 0; letter-spacing:0.2px; }
      .fill-hint-pop .body{ margin:0; opacity:0.95; }
    `;
    document.head.appendChild(style);
  }

  function positionFillHint(anchorEl, hintEl) {
    if (!anchorEl || !hintEl) return;
    const rect = anchorEl.getBoundingClientRect();
    const vw = window.innerWidth || document.documentElement.clientWidth;
    const hintW = hintEl.offsetWidth || 340;
    const hintH = hintEl.offsetHeight || 90;
    const gap = 10;

    let top = rect.top - hintH - gap;
    if (top < 8) top = rect.bottom + gap;
    let left = rect.left;
    left = Math.max(8, Math.min(left, vw - hintW - 8));

    hintEl.style.left = `${Math.round(left)}px`;
    hintEl.style.top = `${Math.round(top)}px`;
  }

  function showFillHintOnce(anchorEl, message) {
    if (window.__loadEditorFillHintShown) return;
    window.__loadEditorFillHintShown = true;
    ensureFillHintStyles();
    const hintEl = document.createElement("div");
    hintEl.className = "fill-hint-pop";
    hintEl.innerHTML = `<div class="title">Ausfüllhinweis</div><p class="body"></p>`;
    hintEl.querySelector(".body").textContent = message;
    document.body.appendChild(hintEl);

    const reflow = () => positionFillHint(anchorEl, hintEl);
    reflow();
    hintEl.classList.add("show");

    const onScroll = () => reflow();
    const onResize = () => reflow();
    window.addEventListener("scroll", onScroll, true);
    window.addEventListener("resize", onResize, true);

    window.setTimeout(() => {
      hintEl.classList.remove("show");
      window.setTimeout(() => {
        window.removeEventListener("scroll", onScroll, true);
        window.removeEventListener("resize", onResize, true);
        hintEl.remove();
      }, 180);
    }, FILL_HINT_DURATION_MS);
  }

  function maybeTriggerFillHintFromPerson(inputEl, seat) {
    if (!inputEl) return;
    const pid = safeStr(elPersonId(seat)?.value);
    if (!pid) return;
    showFillHintOnce(
      inputEl,
      "Person und Status kannst du in beliebiger Reihenfolge setzen. Tipp: Wählst du zuerst den Status, wird die Personenliste automatisch gefiltert (z.B. Verein/Gast/Lehrer)."
    );
  }

  function maybeTriggerFillHintFromStatus(selectEl) {
    if (!selectEl) return;
    if (!safeStr(selectEl.value)) return;
    showFillHintOnce(
      selectEl,
      "Tipp: Wenn du zuerst den Status wählst, wird die Personenliste automatisch gefiltert. Danach Person auswählen oder umgekehrt – beides ist möglich."
    );
  }

  // ---------------------------------------------------------------------------
  // 8) Statusliste (Backend)
  // ---------------------------------------------------------------------------
  async function loadStatusList() {
    try {
      const res = await fetch("/loads/api/status/list");
      if (!res.ok) throw new Error("status list http " + res.status);
      const data = await res.json();
      statusList = Array.isArray(data) ? data : [];
      Object.keys(seatStatusListCache).forEach((k) => { delete seatStatusListCache[k]; });
    } catch (err) {
      console.error("Konnte Statusliste nicht laden:", err);
      statusList = [];
      Object.keys(seatStatusListCache).forEach((k) => { delete seatStatusListCache[k]; });
    }
  }

  async function loadPricingSpecialStatusList() {
    try {
      const res = await fetch("/loads/api/pricing-special-statuses");
      if (!res.ok) throw new Error("special status list http " + res.status);
      const data = await res.json();
      pricingSpecialStatusList = Array.isArray(data)
        ? data.filter((item) => item && safeInt(item.id, 0) > 0 && safeStr(item.name))
        : [];
    } catch (err) {
      console.error("Konnte Sonderstatusliste nicht laden:", err);
      pricingSpecialStatusList = [];
    }
  }

  function statusLabelFor(s) {
    const code = safeStr(s?.code);
    return DISPLAY_LABELS[code] || safeStr(s?.label) || code;
  }

  function isAffTeacherStatus(code) {
    return STATUS_GROUPS.aff_teacher.includes(safeStr(code));
  }

  function isAffStudentStatus(code) {
    return AFF_STUDENT_STATUSES.includes(safeStr(code));
  }

  function isVideoStatus(code) {
    return VIDEO_STATUS_CODES.includes(safeStr(code));
  }

  function isStudentStatusAny(code) {
    const st = safeStr(code);
    return STUDENT_STATUSES.includes(st) || isAffStudentStatus(st);
  }

  function isTeacherStatusAny(code, sourceStatuses = null) {
    const st = safeStr(code);
    return STATUS_GROUPS.teacher.includes(st) && !isAffStudentStatus(st);
  }

  function ensureStatusOption(selectEl, code, label = null) {
    if (!selectEl) return false;
    const c = safeStr(code);
    if (!c || !isAllowedStatusValue(c)) return false;

    const exists = Array.from(selectEl.options).some((o) => safeStr(o.value) === c);
    if (exists) return true;

    const opt = document.createElement("option");
    opt.value = c;
    opt.textContent = safeStr(label) || c;
    selectEl.appendChild(opt);
    return true;
  }

  const PRICING_SPECIAL_STATUS_VALUE_PREFIX = "__pricing_special_status__:";

  function pricingSpecialStatusValue(id) {
    return `${PRICING_SPECIAL_STATUS_VALUE_PREFIX}${safeStr(id)}`;
  }

  function pricingSpecialStatusIdFromValue(value) {
    const raw = safeStr(value);
    if (!raw.startsWith(PRICING_SPECIAL_STATUS_VALUE_PREFIX)) return "";
    return raw.slice(PRICING_SPECIAL_STATUS_VALUE_PREFIX.length);
  }

  function populateStatusSelect(selectEl, allowedCodes = null, sourceStatuses = null) {
    if (!selectEl) return;
    const list = Array.isArray(sourceStatuses) ? sourceStatuses : statusList;
    const previous = safeStr(selectEl.value);
    const initial = safeStr(selectEl.dataset.initial);
    const seat = seatFromId(selectEl.id, "status_code");
    const specialStatusId = safeStr(elPricingSpecialStatusId(seat)?.value);
    const activeSpecialStatusSelected = pricingSpecialStatusList.some(
      (item) => String(item.id) === specialStatusId
    );

    selectEl.innerHTML = "";
    const placeholder = document.createElement("option");
    placeholder.value = "";
    placeholder.textContent = "– auswählen –";
    selectEl.appendChild(placeholder);

    for (const s of list) {
      const code = safeStr(s.code);

      if (!isOfficialStatusCode(code)) continue;
      if (allowedCodes && !allowedCodes.includes(code)) continue;

      const opt = document.createElement("option");
      opt.value = code;
      opt.textContent = statusLabelFor(s);
      selectEl.appendChild(opt);
    }

    // Nicht abgeschaffte Legacy-/Kopierstatus bleiben erhalten.
    if (
      previous &&
      isAllowedStatusValue(previous) &&
      !pricingSpecialStatusIdFromValue(previous) &&
      (!activeSpecialStatusSelected || !allowedCodes || allowedCodes.includes(previous))
    ) {
      ensureStatusOption(selectEl, previous, previous);
    }
    if (
      initial &&
      isAllowedStatusValue(initial) &&
      !pricingSpecialStatusIdFromValue(initial) &&
      (!activeSpecialStatusSelected || !allowedCodes || allowedCodes.includes(initial))
    ) {
      ensureStatusOption(selectEl, initial, initial);
    }

    pricingSpecialStatusList.forEach((item) => {
      const option = document.createElement("option");
      option.value = pricingSpecialStatusValue(item.id);
      option.textContent = safeStr(item.name);
      option.dataset.pricingSpecialStatusId = String(item.id);
      selectEl.appendChild(option);
    });

    if (selectEl.dataset.initial && selectEl.dataset.initialApplied !== "1") {
      selectEl.value = isAllowedStatusValue(initial) ? initial : "";
      selectEl.dataset.initialApplied = "1";
    } else {
      selectEl.value = isAllowedStatusValue(previous) ? previous : "";
    }

    const selectedSpecialStatus = pricingSpecialStatusList.find(
      (item) => String(item.id) === specialStatusId
    );
    if (selectedSpecialStatus) {
      selectEl.value = pricingSpecialStatusValue(selectedSpecialStatus.id);
    }
    applyTrainingPreferredOption(selectEl);
  }

  function setPricingSpecialStatusSelection(selectEl, specialStatusId) {
    const seat = seatFromId(selectEl?.id, "status_code");
    const idInput = elPricingSpecialStatusId(seat);
    const id = safeStr(specialStatusId);
    const exists = pricingSpecialStatusList.some((item) => String(item.id) === id);
    const option = Array.from(selectEl?.options || []).find(
      (candidate) => safeStr(candidate.dataset.pricingSpecialStatusId) === id
    );
    if (!seat || !idInput || !id || !exists || !option || option.disabled) {
      return false;
    }
    idInput.value = id;
    selectEl.selectedIndex = option.index;
    return true;
  }

  // ---------------------------------------------------------------------------
  // 9) Person Cache (Backend)
  // ---------------------------------------------------------------------------
  async function getPerson(personId) {
    const pid = safeStr(personId);
    if (!pid) return null;
    if (personCache[pid]) return personCache[pid];

    try {
      const res = await fetch(`/loads/api/person/${encodeURIComponent(pid)}`);
      if (res.ok) {
        const p = await res.json();
        personCache[pid] = p;
        return p;
      }
    } catch (_) {}

    try {
      const res = await fetch(`/loads/api/person/search?q=${encodeURIComponent(pid)}`);
      if (!res.ok) return null;
      const persons = await res.json();
      if (!Array.isArray(persons)) return null;
      const p = persons.find((x) => safeStr(x.id) === pid);
      if (p) {
        personCache[safeStr(p.id)] = p;
        return p;
      }
      return null;
    } catch (_) {
      return null;
    }
  }

  async function preloadPersons(personIds) {
    const ids = Array.from(new Set(personIds.map(safeStr).filter(Boolean)));
    const missing = ids.filter((id) => !personCache[id]);
    if (!missing.length) return;
    await Promise.all(missing.map((id) => getPerson(id).catch(() => null)));
  }

  async function loadSeatStatusList(seat, personId = "", personObj = null, heightOverride = null) {
    const pid = safeStr(personId);
    const p = personObj || (pid ? await getPerson(pid) : null);

    let slot = "";
    if (p) {
      const hasTeacher = !!(p.is_teacher || p.is_aff_teacher);
      const hasStudent = !!(p.is_student || p.is_aff_student);
      if (hasTeacher && !hasStudent) slot = "teacher";
      else if (hasStudent && !hasTeacher) slot = "student";
    }

    // Höhe der Sitzzeile (bestimmt, welche Status laut Preismatrix zulässig sind).
    // heightOverride steuert die Filterung:
    //  - null  -> Sitzhöhe lesen (klassisch, Höhe gilt als gewählt)
    //  - ""    -> keine Höhenfilterung (Höhe wurde noch nicht bewusst gewählt)
    let seatHeight = "";
    if (heightOverride !== null && heightOverride !== undefined) {
      seatHeight = safeStr(heightOverride);
    } else {
      try {
        const hsel = elHeight(seat);
        if (hsel) seatHeight = safeStr(hsel.value);
      } catch (_) { seatHeight = ""; }
    }

    let pricingModelId = "";
    try {
      const cfg = document.getElementById("load-editor-config");
      pricingModelId = cfg ? safeStr(cfg.getAttribute("data-pricing-model-id")) : "";
    } catch (_) { pricingModelId = ""; }

    const statusSelect = elStatus(seat);
    const pidInitial = safeStr(elPersonId(seat)?.dataset.initial);
    const savedStatus =
      statusSelect && (!pidInitial || pidInitial === pid)
        ? safeStr(statusSelect.dataset.savedStatus)
        : "";

    const cacheKey = `${slot || "any"}|${pid || "none"}|${seatHeight || "none"}|${savedStatus || "none"}|${pricingModelId || "none"}|${currentSubmitVersion() || "none"}`;
    if (seatStatusListCache[cacheKey]) {
      return seatStatusListCache[cacheKey].slice();
    }

    const params = new URLSearchParams();
    if (slot) params.set("slot", slot);
    if (pid) params.set("person_id", pid);
    if (seatHeight) params.set("height_m", seatHeight);
    if (pricingModelId) params.set("pricing_model_id", pricingModelId);
    if (savedStatus) params.set("saved_status", savedStatus);
    const url = params.toString() ? `/loads/api/status/list?${params.toString()}` : "/loads/api/status/list";

    try {
      const res = await fetch(url);
      if (!res.ok) throw new Error("status list seat http " + res.status);
      const data = await res.json();
      const list = Array.isArray(data) ? data : [];
      seatStatusListCache[cacheKey] = list.slice();
      return list;
    } catch (_) {
      return [];
    }
  }

  // ---------------------------------------------------------------------------
  // 10) Regeln: erlaubte Status / erlaubte Personen
  // ---------------------------------------------------------------------------

  /**
   * ✅ Schritt 3 Änderung:
   * - Wenn eine Person Lehrer ist, aber teacher_license_valid == false,
   *   soll der Status "Lehrer" NICHT auswählbar sein (Frontend-UX).
   * - Dafür muss die API teacher_license_valid liefern (Schritt 2).
   */
  function allowedStatusesForPerson(p, sourceStatuses = null) {
    const list = Array.isArray(sourceStatuses) ? sourceStatuses : statusList;
    let allowed = list.map((s) => safeStr(s.code)).filter(Boolean);
    if (p && p.deleted_at) return [];

    if (p && p.is_tandem_guest) {
      allowed = allowed.filter((c) => TANDEM_GUEST_ALLOWED_STATUSES.includes(c));
    } else {
      allowed = allowed.filter((c) => !TANDEM_GUEST_ALLOWED_STATUSES.includes(c));
    }

    if (p && !p.is_tandemmaster) {
      allowed = allowed.filter((c) => !TANDEMMASTER_STATUSES.includes(c));
    }

    if (p && !p.is_video) {
      allowed = allowed.filter((c) => !isVideoStatus(c));
    }

    const hasStudent = !!(p && (p.is_student || p.is_aff_student));
    const hasTeacher = !!(p && (p.is_teacher || p.is_aff_teacher));

    if (p && hasStudent && !hasTeacher) {
      allowed = allowed.filter((c) => isStudentStatusAny(c));
    }
    if (p && hasTeacher && !hasStudent) {
      allowed = allowed.filter((c) => !isStudentStatusAny(c));
    }

    if (p && !hasTeacher) {
      allowed = allowed.filter((c) => c !== "Lehrer" && !isAffTeacherStatus(c));
    }
    if (p && hasTeacher) {
      if (!p.is_teacher) {
        allowed = allowed.filter((c) => c !== "Lehrer");
      }
      if (!p.is_aff_teacher) {
        allowed = allowed.filter((c) => !isAffTeacherStatus(c));
      }

      // Lehrer ohne gültige Lizenz dürfen nicht als "Lehrer" eingetragen werden
      if (p.teacher_license_valid === false) {
        allowed = allowed.filter((c) => c !== "Lehrer");
      }
    }

    if (p && !hasStudent) {
      allowed = allowed.filter((c) => !isStudentStatusAny(c));
    }
    if (p && hasStudent) {
      if (!p.is_student) {
        allowed = allowed.filter((c) => !STUDENT_STATUSES.includes(c));
      }
      if (!p.is_aff_student) {
        allowed = allowed.filter((c) => !isAffStudentStatus(c));
      }
    }

    if (p && p.is_partner_verein) {
      allowed = allowed.filter((c) => !MEMBER_ONLY_STATUSES.includes(c));
      allowed = allowed.filter((c) => !GUEST_ONLY_STATUSES.includes(c));
    } else if (p && p.is_member) {
      allowed = allowed.filter((c) => !GUEST_ONLY_STATUSES.includes(c));
      allowed = allowed.filter((c) => !PARTNER_ONLY_STATUSES.includes(c));
    } else {
      allowed = allowed.filter((c) => !MEMBER_ONLY_STATUSES.includes(c));
      allowed = allowed.filter((c) => !PARTNER_ONLY_STATUSES.includes(c));
    }

    return allowed;
  }

  /**
   * ✅ Schritt 3 Änderung:
   * - Prüft jetzt zusätzlich teacher_license_valid beim Status "Lehrer"
   * - Enthaftung (liability_waiver_valid) bleibt verpflichtend für Nicht-Tandemgäste
   *   (Tandemgäste werden über TANDEM_GUEST_ALLOWED_STATUSES geregelt)
   */
  function personAllowedForStatus(p, statusCode) {
    if (!p) return false;
    if (p.deleted_at) return false;

    const st = safeStr(statusCode);
    if (!st) return true;

    // Tandemgäste: nur in diesen Statusen
    if (p.is_tandem_guest) {
      return TANDEM_GUEST_ALLOWED_STATUSES.includes(st);
    }
    if (TANDEM_GUEST_ALLOWED_STATUSES.includes(st)) return false;

    if (TANDEMMASTER_STATUSES.includes(st) && !p.is_tandemmaster) return false;
    if (isVideoStatus(st) && !p.is_video) return false;

    const hasStudent = !!(p.is_student || p.is_aff_student);
    const hasTeacher = !!(p.is_teacher || p.is_aff_teacher);

    if (isAffTeacherStatus(st) && !p.is_aff_teacher) return false;
    if (isAffStudentStatus(st) && !p.is_aff_student) return false;

    if (STUDENT_STATUSES.includes(st) && !p.is_student) return false;
    if (st === "Lehrer" && !p.is_teacher) return false;

    if (!hasStudent && isStudentStatusAny(st)) return false;
    if (!hasTeacher && isTeacherStatusAny(st)) return false;

    if (hasStudent && !hasTeacher && isTeacherStatusAny(st)) return false;
    if (hasTeacher && !hasStudent && isStudentStatusAny(st)) return false;

    // Mitglied/Gast Mapping
    if (MEMBER_ONLY_STATUSES.includes(st)) {
      if (!p.is_member) return false;
    }
    if (PARTNER_ONLY_STATUSES.includes(st)) {
      if (!p.is_partner_verein) return false;
    }
    if (GUEST_ONLY_STATUSES.includes(st)) {
      if (p.is_member || p.is_partner_verein) return false;
    }

    // ✅ Enthaftung: für Nicht-Tandemgäste verpflichtend
    if (!p.liability_waiver_valid) return false;

    // ✅ NEU: Lehrerlizenz prüfen (nur wenn Status Lehrer)
    if (st === "Lehrer") {
      // wenn Feld fehlt -> konservativ sperren
      if (p.teacher_license_valid !== true) return false;
    }

    return true;
  }

  /**
   * Status -> Person: Wiederverwendung der bestehenden Fachregeln (keine neue Regel).
   * - allowedStatusesForPerson(...)  = dieselbe Kategorie-Regel wie Status-Dropdown/Ablehnung
   * - personAllowedForStatus(...)    = Härtungen (Enthaftung, Lehrerlizenz, Tandem/Video/Mitglied)
   * Sonderstatus (Preis-Override): Kategorie-Regel wird NICHT angewandt (bisheriges Verhalten),
   * die Härtungen aus personAllowedForStatus bleiben jedoch erhalten.
   */
  function isPersonAllowedForSelectedStatus(p, statusCode) {
    const st = safeStr(statusCode);
    if (!st) return true;
    if (pricingSpecialStatusIdFromValue(st)) return personAllowedForStatus(p, st);
    // allowedStatusesForPerson erwartet Status-Objekte ({code,label}), nicht Strings.
    const allowed = allowedStatusesForPerson(p, [{ code: st, label: st }]);
    if (!allowed.includes(st)) return false;
    return personAllowedForStatus(p, st);
  }

  // -------------------------------
  // ✅ Auffüller-Regel (global + sitz-/block-basiert)
  // (unverändert)
  // -------------------------------
  function isAuffuellerStatus(code) {
    const c = safeStr(code);
    return c === "Auffüller Verein" || c === "Auffüller Gast" || c === "Auffüller Partner-Verein";
  }

  function isBlockStatusForAuffuellerRule(code) {
    const c = safeStr(code);
    if (!c) return false;

    if (
      c === "G-TD" ||
      c === "G-TD-Video" ||
      c === "TD" ||
      isVideoStatus(c) ||
      c === "Mitflieger" ||
      c === "Lehrer" ||
      STUDENT_STATUSES.includes(c) ||
      isAffTeacherStatus(c) ||
      isAffStudentStatus(c)
    ) {
      return true;
    }

    return false;
  }

  function isStatusAllowedInAuffuellerContext(seat, code) {
    const s = safeInt(seat, 0);
    const c = safeStr(code);
    if (!c) return false;

    // WICHTIG: Für die Auswahl dieses Sitzes den aktuellen Sitz aus dem Kontext ausklammern,
    // damit ein bereits gesetzter Nicht-Block-Status am selben Sitz auf Auffueller wechselbar bleibt.
    const entries = collectEntriesFromDom().filter((e) => e.seat !== s);
    const hasAuffuellerInLoad = entries.some((e) => isAuffuellerStatus(e.status));
    const hasNonBlockStatus = entries.some(
      (e) => !isAuffuellerStatus(e.status) && !isBlockStatusForAuffuellerRule(e.status)
    );

    // Sobald ein Nicht-Block-Status im Load vorhanden ist, darf kein Auffueller gesetzt werden.
    if (isAuffuellerStatus(c) && hasNonBlockStatus) {
      return false;
    }

    // Wenn bereits ein Auffueller im Load steht, sind nur Block-Status zulaessig.
    // (Auffueller selbst wird in applyStatusFilterForSeat separat ueber isAuffuellerAllowedForSeat geregelt.)
    if (hasAuffuellerInLoad && !isAuffuellerStatus(c) && !isBlockStatusForAuffuellerRule(c)) {
      return false;
    }

    return true;
  }

  /**
    * Auto-Bestimmung des Default-Status.
    *
    * Regel:
    * - Nur wenn nach Status-Filter genau ein Status verfügbar ist,
    *   wird dieser automatisch vorausgewählt.
    * - Sonst keine automatische Vorauswahl.
   */




  function computeDefaultStatusForPerson(person, availableStatusCodes = null) {
    if (!person) return null;
    if (person.deleted_at) return null;

    // Wenn nach Filterung nur ein Status übrig bleibt, diesen automatisch setzen
    if (Array.isArray(availableStatusCodes)) {
      const filtered = availableStatusCodes.map(safeStr).filter(Boolean);
      if (filtered.length === 1) {
        return filtered[0];
      }
    }

    // ...Fallback-Logik für Spezialfälle (optional, falls weitere Regeln nötig sind)...
    return null;
  }

  function getInvalidInputAlertMessage(videoRuleBlocked) {
    if (videoRuleBlocked) {
      return "Bitte korrigiere: Ungültige Eingaben. Status Video ist nur zusammen mit G-TD-Video und TD erlaubt.";
    }
    return "Bitte korrigiere: Ungültige Eingaben.";
  }

  // Dev-Selbsttest fuer die zwei kritischen Faelle im Load-Editor.
  // Aufruf in der Browser-Konsole: window.runLoadEditorStatusSmokeTest()
  if (typeof window.runLoadEditorStatusSmokeTest !== "function") {
    window.runLoadEditorStatusSmokeTest = function runLoadEditorStatusSmokeTest() {
      const results = [];

      const t1 = computeDefaultStatusForPerson({ id: 1, deleted_at: null }, ["Gast"]);
      results.push({
        name: "Auto-Status bei genau einer Option (Gast)",
        ok: t1 === "Gast",
        got: t1,
        expected: "Gast",
      });

      const t2 = computeDefaultStatusForPerson(
        { id: 2, deleted_at: null },
        ["Verein", "Video", "Lehrer"]
      );
      results.push({
        name: "Keine Auto-Auswahl bei mehreren Optionen",
        ok: t2 === null,
        got: t2,
        expected: null,
      });

      const t3 = getInvalidInputAlertMessage(false);
      results.push({
        name: "Generische Fehlermeldung ohne Video-Regelverstoß",
        ok: t3 === "Bitte korrigiere: Ungültige Eingaben.",
        got: t3,
        expected: "Bitte korrigiere: Ungültige Eingaben.",
      });

      const t4 = getInvalidInputAlertMessage(true);
      results.push({
        name: "Spezifische Fehlermeldung bei Video-Regelverstoß",
        ok: t4.indexOf("Status Video ist nur zusammen") >= 0,
        got: t4,
        expected: "...Status Video ist nur zusammen...",
      });

      const failed = results.filter((r) => !r.ok);
      const summary = {
        ok: failed.length === 0,
        total: results.length,
        passed: results.length - failed.length,
        failed: failed.length,
        results,
      };

      try {
        console.table(results.map((r) => ({ Test: r.name, OK: r.ok, Got: r.got, Expected: r.expected })));
      } catch (_) {}

      return summary;
    };
  }

  // ============================================================
  // BLOCK 2A — Statusauswertung nur auf belegten Sitzen
  //
  // Warum:
  // - Auffüller-Regeln und weitere Logik sollen nur echte Einträge berücksichtigen.
  // - "Status zuerst" (ohne Person-ID) darf globale Regeln nicht verfälschen.
  // - collectEntriesFromDom() liefert nur valide Entries (personId + status) und
  //   ignoriert Freitext ohne ID bereits zuverlässig.
  // ============================================================
  function getAllSelectedStatusCodes() {
    const entries = collectEntriesFromDom();
    return entries.map(e => safeStr(e.status)).filter(Boolean);
  }

  function hasAnySelectedStatus(codes) {
    const want = new Set((codes || []).map(safeStr).filter(Boolean));
    return getAllSelectedStatusCodes().some(v => want.has(v));
  }

  function collectEntriesFromDom() {
    const rows = qsa(".seat-row");
    const entries = [];
    for (const row of rows) {
      const seat = safeInt(row.dataset.seat, 0);
      if (!seat) continue;
      const input = elPersonInput(seat);
      const personId = safeStr(elPersonId(seat)?.value);
      const status = safeStr(elStatus(seat)?.value);
      const height = safeInt(elHeight(seat)?.value, 0);

      // Freitext ignorieren
      if (input && safeStr(input.value) && !personId) continue;

      if (!personId || !status) continue;
      entries.push({ seat, personId, status, height, row });
    }
    return entries;
  }

  function clearSeatBlockClasses() {
    qsa(".seat-row").forEach((row) => {
      const remove = [];
      row.classList.forEach((c) => {
        if (
          c === "tandem-seat" ||
          c.startsWith("tandem-seat-") ||
          c === "instruction-seat" ||
          c.startsWith("instruction-seat-")
        ) {
          remove.push(c);
        }
      });
      remove.forEach((c) => row.classList.remove(c));
    });
  }

  function hasSeatBlockClass(row, base) {
    if (!row || !row.classList) return false;
    if (row.classList.contains(base)) return true;
    for (const c of row.classList) {
      if (c.startsWith(`${base}-`)) return true;
    }
    return false;
  }

  function addSeatBlockClass(row, base, idx, { skipIfAlready = false } = {}) {
    if (!row || !row.classList) return;
    if (skipIfAlready && hasSeatBlockClass(row, base)) return;
    row.classList.add(base);
    row.classList.add(`${base}-${idx}`);
  }

  function applySeatBlockHighlights(entries) {
    clearSeatBlockClasses();
    if (!Array.isArray(entries) || !entries.length) return;

    const entriesNoAuff = entries.filter((e) => !isAuffuellerStatus(e.status));
    const bySeat = new Map(entriesNoAuff.map((e) => [e.seat, e.row]));

    const tandemBlocks = blockAlgorithms.computeTandemBlocks(entriesNoAuff);
    const tandemSeats = new Set();
    tandemBlocks.forEach((seats) => seats.forEach((seat) => tandemSeats.add(seat)));
    tandemBlocks.forEach((seats, i) => {
      const idx = (i % TANDEM_PALETTE_SIZE) + 1;
      seats.forEach((seat) => addSeatBlockClass(bySeat.get(seat), "tandem-seat", idx));
    });

    const instr = blockAlgorithms.computeInstructionBlocks(entriesNoAuff, tandemSeats);
    let blockNo = 0;
    (instr.blocks || []).forEach((seats) => {
      blockNo += 1;
      const idx = ((blockNo - 1) % INSTRUCTION_PALETTE_SIZE) + 1;
      seats.forEach((seat) => addSeatBlockClass(bySeat.get(seat), "instruction-seat", idx, { skipIfAlready: true }));
    });

    // Schüler (inkl. AFF) generell gelb darstellen, auch ohne erkannten Lehrer-Block.
    (instr.studentSeats || []).forEach((seat) => {
      const row = bySeat.get(seat);
      if (!row) return;
      if (hasSeatBlockClass(row, "tandem-seat")) return;
      if (!hasSeatBlockClass(row, "instruction-seat")) {
        addSeatBlockClass(row, "instruction-seat", 1);
      }
    });
  }

  function getBlockedSeatsForAuffueller() {
    const entriesAll = collectEntriesFromDom();
    const entries = entriesAll.filter((e) => !isAuffuellerStatus(e.status));
    const tandemBlocks = blockAlgorithms.computeTandemBlocks(entries);
    const tandemSeats = new Set();
    tandemBlocks.forEach((block) => block.forEach((seat) => tandemSeats.add(seat)));
    const instr = blockAlgorithms.computeInstructionBlocks(entries, tandemSeats);
    const blocked = new Set(tandemSeats);
    (instr.blocks || []).forEach((block) => block.forEach((seat) => blocked.add(seat)));
    (instr.studentSeats || []).forEach((seat) => blocked.add(seat));
    return blocked;
  }

  function getAuffuellerCandidateSeat() {
    const base = getBaseSeatCount();
    if (!base) return 0;
    const blocked = getBlockedSeatsForAuffueller();
    for (let s = base; s >= 1; s--) {
      if (!blocked.has(s)) return s;
    }
    return 0;
  }

  function isAuffuellerAllowedForSeat(seat) {
    const base = getBaseSeatCount();
    const s = safeInt(seat, 0);
    if (!base || !s) return false;
    if (s > base + MAX_EXTRA_SEATS_PER_LOAD) return false;

    const currentSeatPersonId = safeStr(elPersonId(s)?.value);
    if (!currentSeatPersonId) return false;

    const auffSeats = qsa(".status-select")
      .map((sel) => ({ seat: seatFromId(sel.id, "status_code"), st: safeStr(sel.value) }))
      .filter((x) => x.seat && isAuffuellerStatus(x.st))
      .map((x) => x.seat);

    if (auffSeats.length > 0 && !auffSeats.includes(s)) return false;
    if (auffSeats.length > 1) return false;

    // Auffueller ist der letzte freie Platz: alle regulaeren Sitze muessen bereits eine Person haben,
    // und ausser dem aktuellen Sitz muessen alle Sitze bereits einen Status haben.
    for (let seatNo = 1; seatNo <= base; seatNo++) {
      const pid = safeStr(elPersonId(seatNo)?.value);
      if (!pid) return false;
      if (seatNo === s) continue;
      const st = safeStr(elStatus(seatNo)?.value);
      if (!st) return false;
    }

    const otherStatuses = collectEntriesFromDom()
      .filter((entry) => entry.seat !== s)
      .map((entry) => entry.status);

    // Mit Auffueller sind nur Tandem- und/oder Schueler/Lehrer-Blockstatus erlaubt.
    if (otherStatuses.some((st) => !isBlockStatusForAuffuellerRule(st))) {
      return false;
    }

    return true;
  }

// ============================================================
// BLOCK 2B-0 — applyHeightFilterForSeat (Status -> zulässige Höhen)
//
// Ziel: Höhen-Dropdown eines Sitzes auf die laut Preismatrix für den
// gewählten Status zulässigen Höhen beschränken (Schnittmenge mit den
// vom Aircraft angebotenen Höhen). Keine NZ-Höhen auswählbar.
// ============================================================
const seatHeightListCache = Object.create(null);

async function loadAllowedHeightsForStatus(statusCode, specialStatusId, pricingModelId) {
  const cacheKey = `${pricingModelId || "none"}|${statusCode || ("sp:" + (specialStatusId || ""))}|${currentSubmitVersion() || "none"}`;
  if (cacheKey in seatHeightListCache) {
    return seatHeightListCache[cacheKey];
  }
  const params = new URLSearchParams();
  if (statusCode) params.set("status_code", statusCode);
  if (specialStatusId) params.set("special_status_id", String(specialStatusId));
  if (pricingModelId) params.set("pricing_model_id", String(pricingModelId));
  try {
    const res = await fetch(`/loads/api/height/list?${params.toString()}`);
    if (!res.ok) throw new Error("height list http " + res.status);
    const data = await res.json();
    const list = Array.isArray(data)
      ? data.map((x) => safeInt(x, 0)).filter((n) => n > 0)
      : null;
    seatHeightListCache[cacheKey] = list;
    return list;
  } catch (_) {
    return null; // Fehler -> keine Änderung (Dropdown unangetastet)
  }
}

async function applyHeightFilterForSeat(seat) {
  const hSel = elHeight(seat);
  if (!hSel || hSel.disabled) return;

  const statusVal = safeStr(elStatus(seat)?.value);
  let statusCode = statusVal;
  let specialStatusId = "";
  if (statusVal.startsWith(PRICING_SPECIAL_STATUS_VALUE_PREFIX)) {
    specialStatusId = pricingSpecialStatusIdFromValue(statusVal);
    statusCode = "";
  }
  // Ohne Status kann keine statusbasierte Höhenfilterung stattfinden (z. B. Variante B:
  // zuerst Höhe wählen, dann Status). Dann bleiben alle Aircraft-Höhen sichtbar.
  if (!statusCode && !specialStatusId) return;

  let pricingModelId = "";
  let aircraftHeights = null;
  try {
    const cfg = document.getElementById("load-editor-config");
    if (cfg) {
      pricingModelId = safeStr(cfg.getAttribute("data-pricing-model-id"));
      const rawAircraft = safeStr(cfg.getAttribute("data-aircraft-heights"));
      if (rawAircraft) {
        aircraftHeights = rawAircraft
          .split(",")
          .map((v) => safeInt(v, 0))
          .filter((n) => n > 0);
      }
    }
  } catch (_) {}

  // Ohne aktives Preismodell kann keine Matrix-Filterung erfolgen (Legacy-Loads).
  if (!pricingModelId) return;

  const allowed = await loadAllowedHeightsForStatus(statusCode, specialStatusId, pricingModelId);
  if (allowed === null) return; // Fehler -> unverändert

  // Schnittmenge: Aircraft-Höhen ∩ für Status zulässige Höhen
  const baseHeights = aircraftHeights && aircraftHeights.length
    ? aircraftHeights
    : Array.from(VALID_HEIGHTS);
  const baseSet = new Set(baseHeights.map((n) => safeInt(n, 0)).filter((n) => n > 0));
  const allowedSet = new Set(allowed.filter((n) => baseSet.has(n)));
  const heightsSorted = Array.from(allowedSet).sort((a, b) => b - a);

  const current = safeStr(hSel.value);
  hSel.innerHTML = "";
  if (!heightsSorted.length) {
    // Keine zulässige Höhe für diesen Status: leeres Dropdown (kein unzulässiger Fallback).
    const attempted = elHeightAttempted(seat);
    if (attempted) attempted.value = current || "";
    hSel.value = "";
    hSel.dataset.userModified = "1";
    return;
  }
  heightsSorted.forEach((h) => {
    const opt = document.createElement("option");
    opt.value = String(h);
    opt.textContent = h + " m";
    if (String(h) === current) opt.selected = true;
    hSel.appendChild(opt);
  });
  if (!heightsSorted.some((h) => String(h) === current)) {
    hSel.value = String(heightsSorted[0]);
    hSel.dataset.userModified = "1";
  }
}

// ============================================================
// BLOCK 2B — applyStatusFilterForSeat (silent refresh support)
//
// Ziel:
// - Bei globalen Refreshes sollen keine Alerts erscheinen.
// - Bei direkter User-Aktion bleibt der Alert erhalten.
// Steuerung über: window.__manifestSilentStatusRefresh === true
// ============================================================
async function applyStatusFilterForSeat(seat, trainingContext = null) {
  const sel = elStatus(seat);
  if (!sel) return;

  const before = safeStr(sel.value);
  const silent = !!window.__manifestSilentStatusRefresh;
  const pid = safeStr(elPersonId(seat)?.value);
  const p = pid ? await getPerson(pid) : null;
  if (trainingContext && !trainingContextIsCurrent(trainingContext)) return;

  // Höhe nur dann als Statusfilter nutzen, wenn sie bewusst vom Benutzer gewählt
  // wurde. Sonst wäre "Status zuerst" (Variante C) blockiert: die Default-Höhe
  // (Load-Höhe) ist für viele Status NZ und würde den gewünschten Status sofort entfernen.
  const hselForFilter = elHeight(seat);
  const heightUserChosen = !!(hselForFilter && hselForFilter.dataset.userModified === "1");
  const seatHeightVal = heightUserChosen ? safeStr(hselForFilter?.value) : "";

  const seatStatusList = await loadSeatStatusList(seat, pid, p, seatHeightVal);
  if (trainingContext && !trainingContextIsCurrent(trainingContext)) return;
  // Bei bewusst gewählter Höhe: kein Rückfall auf die ungefilterte globale Liste,
  // sonst erscheinen für diese Höhe unzulässige (NZ) Status.
  const sourceStatuses = seatHeightVal
    ? (Array.isArray(seatStatusList) ? seatStatusList : [])
    : (seatStatusList.length ? seatStatusList : statusList);
  const isKnownStatus = before
    ? sourceStatuses.some((s) => safeStr(s?.code) === before)
    : false;

  let allowed;

  if (!pid || !p) {
    allowed = sourceStatuses.map((s) => safeStr(s.code)).filter(Boolean);
  } else {
    allowed = allowedStatusesForPerson(p, sourceStatuses);
  }

  // Auffueller-Regel (inkl. Block-only-Kontext) zusaetzlich anwenden
  allowed = allowed.filter((code) => {
    if (!isStatusAllowedInAuffuellerContext(seat, code)) return false;
    if (isAuffuellerStatus(code)) return isAuffuellerAllowedForSeat(seat);
    return true;
  });

  // Legacy-/Altdatenstatus behalten (oder im stillen Global-Refresh nicht löschen).
  // ✅ Im stillen Modus: Auffüller-Status IMMER behalten (kein Alert auf passive Refresh)
  const beforeIsAuffueller = isAuffuellerStatus(before);
  // Nur unbekannte (nicht in der globalen Statusliste vorhandene) Legacy-Codes behalten.
  // Bekannte Status, die für diese Höhe als NZ/Nicht-zulässig gelten, werden NICHT künstlich
  // wieder eingefügt.
  const beforeIsKnownGlobal = !!before && statusList.some((s) => safeStr(s?.code) === before);
  const keepBefore = !!before && !allowed.includes(before) && !beforeIsKnownGlobal;
  if (keepBefore) {
    allowed = [...allowed, before];
  }

  if (trainingContext && !trainingContextIsCurrent(trainingContext)) return;
  populateStatusSelect(sel, allowed, sourceStatuses);

  const selectedSpecialStatus = pricingSpecialStatusList.find(
    (item) => String(item.id) === safeStr(elPricingSpecialStatusId(seat)?.value)
  );
  if (selectedSpecialStatus) {
    sel.value = pricingSpecialStatusValue(selectedSpecialStatus.id);
    sel.dataset.prevValue = safeStr(sel.value);
    await syncAffRepeatUi(seat, true, trainingContext);
    if (trainingContext && !trainingContextIsCurrent(trainingContext)) return;
    await updateClassicStatusHints(seat, trainingContext);
    return;
  }

  if (keepBefore) {
    ensureStatusOption(sel, before, before);
    sel.value = before;
    sel.dataset.prevValue = before;
  } else if (before && !allowed.includes(before)) {
    // Bekannter, aber in der aktuellen Konstellation unzulässiger Status.
    // ⚠️ Auffüller-Status im stillen Modus NICHT zurücksetzen/Alert zeigen
    if (!seatHeightVal && silent && beforeIsAuffueller) {
      // Stille Beibehaltung des Auffüller-Status
      ensureStatusOption(sel, before, before);
      sel.value = before;
      sel.dataset.prevValue = before;
    } else {
      const wasUserSelected = sel.dataset.userSelected === "1";
      sel.value = "";
      sel.dataset.userSelected = "";
      if (!silent && wasUserSelected) {
        alert("Der gewählte Status ist in dieser Konstellation nicht zulässig. Bitte Status neu wählen.");
      }
      sel.dataset.prevValue = "";
    }
  }
  if (trainingContext && !trainingContextIsCurrent(trainingContext)) return;
  if (trainingContext && p && (p.is_student || p.is_aff_student)) {
    trainingContext.handled = true;
    await applyTrainingStatusPreselection(seat, trainingContext, p);
  }
  if (trainingContext && !trainingContextIsCurrent(trainingContext)) return;
  await syncAffRepeatUi(seat, true, trainingContext);
  if (trainingContext && !trainingContextIsCurrent(trainingContext)) return;
  await updateClassicStatusHints(seat, trainingContext);
}

// ============================================================
// BLOCK 2B-2a — Globaler Refresh aller Status-Selects (debounced)
//
// Zweck:
// - Nach Änderungen an einem Sitz (Person/Status/Clear/Paste/Drop) müssen
//   andere Sitze ihre erlaubten Status neu berechnen (z.B. Auffüller).
// - Der Refresh soll NICHT mit Alerts nerven -> "silent refresh".
// - Debounce verhindert unnötig viele Recalculations bei Batch-Aktionen.
//
// Voraussetzung:
// - applyStatusFilterForSeat(seat) unterstützt silent refresh via:
//   window.__manifestSilentStatusRefresh === true
// ============================================================

let __refreshAllStatusFiltersTimer = null;

/**
 * Debounced Trigger für globalen Refresh.
 * Aufrufen nach Person-/Statusänderungen, Clear, Paste/Drop usw.
 */
function refreshAllStatusFiltersDebounced() {
  if (__refreshAllStatusFiltersTimer) window.clearTimeout(__refreshAllStatusFiltersTimer);
  __refreshAllStatusFiltersTimer = window.setTimeout(() => {
    __refreshAllStatusFiltersTimer = null;
    refreshAllStatusFilters().catch(() => {});
  }, 80);
}

/**
 * Refiltert alle Status-Selects anhand der aktuellen globalen Konstellation.
 * Läuft "silent": keine Alerts, wenn ein Status ungültig wird.
 */
async function refreshAllStatusFilters() {
  const seats = qsa("tr.seat-row[data-seat]")
    .map(r => safeInt(r.dataset.seat, 0))
    .filter(n => n > 0);

  // globaler Refresh ohne Alerts
  window.__manifestSilentStatusRefresh = true;
  try {
    for (const s of seats) {
      await applyStatusFilterForSeat(s);
      // Umkehrrichtung: Höhen-Dropdown an den (ggf. neu gesetzten) Status anpassen.
      // Rein idempotent, kein Event → keine Rekursion.
      try { await applyHeightFilterForSeat(s); } catch (_) {}
    }
  } finally {
    window.__manifestSilentStatusRefresh = false;
  }
}

// ============================================================
// BLOCK 2B-CLEANUP — Zentraler Recalc nach Sitz-Änderungen
//
// Zweck:
// - Alle typischen Folgeaktionen nach einer Sitzänderung bündeln
// - Verhindert Copy-Paste von 5–6 Zeilen an vielen Stellen
// - Macht klar: "Seat geändert" ist EIN semantischer Vorgang
// ============================================================
async function afterSeatChange({ refreshStatuses = true, immediateStatusRefresh = false } = {}) {
  await updatePayloadSum();
  updateLiveLogic();
  autoAdjustLoadHeightToOccupiedMax({ force: false });

  if (refreshStatuses && typeof refreshAllStatusFiltersDebounced === "function") {
    if (immediateStatusRefresh && typeof refreshAllStatusFilters === "function") {
      await refreshAllStatusFilters();
    } else {
      refreshAllStatusFiltersDebounced();
    }
  }

  scheduleDraftSave();
}

  // ---------------------------------------------------------------------------
  // 11) Hard Reset (Seat-Rebuild) für Person/Status Wechsel
  // ---------------------------------------------------------------------------
  function hardResetStatusSelect(selectEl) {
    if (!selectEl) return;
    selectEl.dataset.initialApplied = "1";
    try { delete selectEl.dataset.initial; } catch (_) {}
    selectEl.dataset.prevValue = "";
  }

  function hardResetSeatOnPersonChange(seat) {
    const sel = elStatus(seat);
    if (sel && !sel.disabled) {
      hardResetStatusSelect(sel);
      if (sel.dataset.userSelected !== "1") {
        sel.value = "";
        sel.dataset.prevValue = "";
      }
    }
    removeGearRentalUi(seat);
    scheduleDraftSave();
  }

  function hardResetSeatOnStatusChange(seat) {
    const sel = elStatus(seat);
    if (sel && !sel.disabled) {
      sel.dataset.initialApplied = "1";
      try { delete sel.dataset.initial; } catch (_) {}
    }
    removeGearRentalUi(seat);
  }

  // ---------------------------------------------------------------------------
  // 12) Height-Logik (Enforce + Auto-Adjust)
  // ---------------------------------------------------------------------------
  function getMaxOccupiedSeatHeight() {
    let maxH = 0;
    for (const row of qsa(".seat-row")) {
      const seat = safeInt(row.dataset.seat, 0);
      if (!seat) continue;
      const pid = safeStr(elPersonId(seat)?.value);
      if (!pid) continue;
      const h = normalizeHeightValue(elHeight(seat)?.value);
      if (h > maxH) maxH = h;
    }
    return maxH;
  }

  function applyLoadHeightToSeatDefaults(
    oldLoadHeight,
    newLoadHeight,
    { fromAuto = false, preserveOccupiedHeights = false } = {}
  ) {
    let clampedAny = false;
    const adjustedSeats = [];
    const newH = normalizeHeightValue(newLoadHeight);
    if (!newH) return;

    for (const sel of qsa("select.seat-height")) {
      if (sel.disabled) continue;
      const seat = seatFromId(sel.id, "height_m");
      if (!seat) continue;
      const pid = safeStr(elPersonId(seat)?.value);
      const cur = normalizeHeightValue(sel.value);
      const userTouched = sel.dataset.userModified === "1";
      const serverHeight = safeInt(sel.dataset.serverHeight, 0);

      // Zwingende Reduktion: Niemand springt oberhalb der Load-Höhe.
      if (cur && cur > newH) {
        sel.value = String(newH);
        clampedAny = true;
        adjustedSeats.push({ seat, oldHeight: cur, newHeight: newH });
        continue;
      }

      // Leerer Sitz folgt weiterhin der Load-Höhe.
      if (!pid) {
        if (cur !== newH) sel.value = String(newH);
        continue;
      }

      // Beim Flugzeugwechsel bleiben alle belegten Sitzhöhen erhalten,
      // außer der oben bereits gemeldeten zwingenden Reduktion.
      if (preserveOccupiedHeights && pid) continue;

      // Gespeicherter belegter Sitz: Höhe bei Load-Höhenänderung nicht
      // automatisch erhöhen/überschreiben.
      if (serverHeight > 0) {
        continue;
      }

      // Neuer belegter Sitz ohne gespeicherte Höhe: bisheriges Verhalten.
      if (!userTouched) {
        if (!cur || (oldLoadHeight && cur === oldLoadHeight)) {
          if (cur !== newH) sel.value = String(newH);
        }
      }
    }

    if (clampedAny && !fromAuto) {
      const details = adjustedSeats
        .map((item) => `Sitz ${item.seat}: ${item.oldHeight} m → ${item.newHeight} m`)
        .join("\n");
      alert(
        "Absprunghöhe höher als Load! Folgende Sitzhöhen wurden automatisch " +
        "auf die neue Load-Höhe reduziert:\n" + details
      );
    }
    updateLiveLogic();
  }

  function setLoadHeightValue(
    newHeight,
    { fromAuto = false, preserveOccupiedHeights = false } = {}
  ) {
    const loadSel = elLoadHeight();
    if (!loadSel) return false;
    const nh = normalizeHeightValue(newHeight);
    if (!nh) return false;

    const exists = Array.from(loadSel.options).some((o) => safeInt(o.value, 0) === nh);
    if (!exists) return false;

    const old = currentLoadHeight;
    if (old === nh && !preserveOccupiedHeights) return false;

    loadSel.value = String(nh);
    currentLoadHeight = nh;
    applyLoadHeightToSeatDefaults(old, nh, { fromAuto, preserveOccupiedHeights });
    return old !== nh;
  }

  function autoAdjustLoadHeightToOccupiedMax({ force = false } = {}) {
    if (__autoLoadHeightInProgress) return;
    if (!force && !areAllBaseSeatsFilled()) return;

    const maxH = getMaxOccupiedSeatHeight();
    if (!maxH) return;

    __autoLoadHeightInProgress = true;
    try {
      setLoadHeightValue(maxH, { fromAuto: true });
    } finally {
      __autoLoadHeightInProgress = false;
    }
  }

  function enforceSeatHeightNotAboveLoad(sel) {
    const loadH = normalizeHeightValue(currentLoadHeight);
    if (!loadH) return;
    const cur = normalizeHeightValue(sel.value);
    if (cur && cur > loadH) {
      sel.value = String(loadH);
      alert("Absprunghöhe höher als Load! Dieser Eintrag wurde auf die Load-Höhe begrenzt.");
    }
  }

  // ---------------------------------------------------------------------------
  // 14) Presentation warnings (validator rules come from the server)
  // ---------------------------------------------------------------------------
  function computeWarnings(entries) {
    return computeWarningFeedback(entries).map((warning) => warning.message);
  }

  function computeWarningFeedback(entries) {
    const warnings = [];
    if (currentLoadHeight && entries.some((e) => e.height > currentLoadHeight)) {
      const affected = entries.filter((e) => e.height > currentLoadHeight);
      warnings.push({
        severity: "WARNING",
        message: "Absprunghöhe höher als Load!",
        seat_numbers: affected.map((entry) => entry.seat),
        person_ids: affected.map((entry) => Number(entry.personId)).filter(Number.isSafeInteger),
      });
    }

    if (instructionWarnTwoTeachers) {
      warnings.push({
        severity: "WARNING",
        message: "Achtung, zwei Lehrer für einen Schüler!",
      });
    }

    const duplicateGroups = findDuplicatePersonGroups();
    for (const group of duplicateGroups) {
      const personLabel = safeStr(group.displayName) || "Diese Person";
      warnings.push({
        severity: "WARNING",
        message: `${personLabel} ist mehrfach eingetragen. Wirklich mehrfach oder Korrektur?`,
        seat_numbers: group.seats,
        person_ids: group.personIds.map(Number).filter(Number.isSafeInteger),
      });
    }

    if (lastMaxPayload && lastPayloadTotal) {
      if (lastPayloadTotal > lastMaxPayload) {
        warnings.push({
          severity: "WARNING",
          message: "Max. Nutzlast überschritten!",
        });
      } else if (lastPayloadTotal >= lastMaxPayload * 0.9) {
        warnings.push({
          severity: "WARNING",
          message: "Nutzlast nahe am Limit (ab 90%).",
        });
      }
    }
    return warnings;
  }

  function renderEditorFeedback(entries) {
    const items = [...__validatorViolations, ...computeWarningFeedback(entries)];
    if (__ruleValidationTransportError) {
      items.push({
        severity: "WARNING",
        message: "Live-Regelprüfung ist nicht erreichbar; beim Speichern wird serverseitig geprüft.",
      });
    }
    validationFeedback.renderLoadValidationFeedback({
      document,
      container: qs("#load_warnings"),
      items,
      entries,
    });
  }

  function getRuleValidationSnapshot() {
    const entries = qsa(".seat-row[data-seat]").map((row) => {
      const seat = safeInt(row.dataset.seat, 0);
      const personId = safeStr(elPersonId(seat)?.value);
      const status = safeStr(elStatus(seat)?.value);
      if (!seat || !personId) return null;
      return {
        seat,
        personId,
        status,
        height: safeStr(elHeight(seat)?.value),
        gearRental: isStatusForbiddenForGearRental(status)
          ? false
          : getGearRentalForSeatSerialize(seat),
      };
    }).filter(Boolean);
    return JSON.stringify({
      entries,
      loadHeight: safeStr(elLoadHeight()?.value),
      actualDate: safeStr(qs('input[name="actual_date"]')?.value),
      actualTime: safeStr(qs('input[name="actual_time_hm"]')?.value),
      fuelRequired: safeStr(qs("#fuel_required")?.value),
    });
  }

  function updateRuleValidationDirty() {
    if (__ruleValidationBaseline !== null) {
      __ruleValidationDirty =
        getRuleValidationSnapshot() !== __ruleValidationBaseline;
    }
  }

  function scheduleRuleValidation(entries) {
    if (__ruleValidationTimer !== null) {
      window.clearTimeout(__ruleValidationTimer);
    }
    const requestId = ++__ruleValidationRequestId;
    __ruleValidationTimer = window.setTimeout(async () => {
      __ruleValidationTimer = null;
      const loadId = getLoadIdFromFormAction();
      if (!loadId) return;
      try {
        const response = await fetch(`/loads/api/${encodeURIComponent(loadId)}/rule-validation`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            entries: entries.map((entry) => ({
              seat: entry.seat,
              person_id: entry.personId,
              status: entry.status,
            })),
            legacy: !__ruleValidationDirty,
          }),
        });
        if (!response.ok) {
          throw new Error(`Load-Regelprüfung HTTP ${response.status}`);
        }
        const result = await response.json();
        if (!Array.isArray(result.violations)) {
          throw new Error("Load-Regelprüfung lieferte keine violations-Liste.");
        }
        if (requestId !== __ruleValidationRequestId) return;
        __validatorViolations = result.violations;
        __ruleValidationTransportError = false;
        renderEditorFeedback(collectEntriesFromDom());
      } catch (error) {
        if (requestId !== __ruleValidationRequestId) return;
        __ruleValidationTransportError = true;
        console.error("Live-Regelprüfung fehlgeschlagen:", error);
        renderEditorFeedback(collectEntriesFromDom());
      }
    }, 180);
  }

  function applyHeightRowHighlight(entries) {
    qsa(".seat-row").forEach((r) => r.classList.remove("height-too-high"));
    if (!currentLoadHeight) return;
    for (const e of entries) {
      if (e.height > currentLoadHeight) e.row.classList.add("height-too-high");
    }
  }

  function ensureDuplicatePersonStyles() {
    if (qs("#load-editor-duplicate-person-styles")) return;
    const st = document.createElement("style");
    st.id = "load-editor-duplicate-person-styles";
    st.textContent = `
      .person-input.duplicate-person{
        border-color:var(--load-feedback-warning-border) !important;
        box-shadow:0 0 0 0.18rem rgba(232,165,184,0.2) !important;
        background-color:var(--load-feedback-warning-background);
      }
    `;
    document.head.appendChild(st);
  }

  function normalizeNameForDuplicateCheck(name) {
    return safeStr(name).toLowerCase().replace(/\s+/g, " ").trim();
  }

  function findDuplicatePersonGroups() {
    const groupsByKey = new Map();

    for (const row of qsa("tr.seat-row[data-seat]")) {
      const seat = safeInt(row.dataset.seat, 0);
      if (!seat) continue;

      const pid = safeStr(elPersonId(seat)?.value);
      const displayName = safeStr(elPersonInput(seat)?.value).trim();
      if (!pid && !displayName) continue;

      const nameKey = normalizeNameForDuplicateCheck(displayName);
      const key = pid ? `pid:${pid}` : `name:${nameKey}`;
      if (!key || key === "name:") continue;

      if (!groupsByKey.has(key)) {
        groupsByKey.set(key, {
          seats: [],
          personIds: [],
          displayName: displayName || "Diese Person"
        });
      }

      const group = groupsByKey.get(key);
      group.seats.push(seat);
      if (pid && !group.personIds.includes(pid)) group.personIds.push(pid);
      if (!group.displayName && displayName) {
        group.displayName = displayName;
      }
    }

    return Array.from(groupsByKey.values()).filter((g) => g.seats.length > 1);
  }

  function getDuplicateSeatInfoMap() {
    const bySeat = new Map();
    const groups = findDuplicatePersonGroups();
    for (const group of groups) {
      const label = safeStr(group.displayName) || "Diese Person";
      for (const seat of group.seats) {
        bySeat.set(seat, label);
      }
    }
    return bySeat;
  }

  function applyDuplicatePersonHighlights() {
    ensureDuplicatePersonStyles();
    qsa("input.person-input[data-seat]").forEach((inputEl) => {
      if (!inputEl) return;
      inputEl.classList.remove("duplicate-person");
    });

    const duplicateSeatMap = getDuplicateSeatInfoMap();
    duplicateSeatMap.forEach((_label, seat) => {
      const inputEl = elPersonInput(seat);
      if (!inputEl) return;
      inputEl.classList.add("duplicate-person");
    });
  }

  // ---------------------------------------------------------------------------
  // 15) Payload Sum
  // ---------------------------------------------------------------------------
  function payloadPersonIds() {
    return qsa("tr.seat-row[data-seat]")
      .map((row) => safeStr(elPersonId(safeInt(row.dataset.seat))?.value))
      .filter(Boolean);
  }

  async function updatePayloadSum() {
    const display = qs("#payload_sum_display");
    if (!display || display.dataset.payloadStatic === "1") return;

    const calculationId = ++payloadCalculationId;
    const ids = payloadPersonIds();
    lastPayloadTotal = null;
    lastMaxPayload = null;
    display.className = "fw-bold payload-neutral";
    display.textContent = "Nutzlast wird berechnet …";
    await preloadPersons(ids);
    if (calculationId !== payloadCalculationId || !display.isConnected) return;

    let total = 0;
    let missingWeight = false;
    for (const id of ids) {
      const rawWeight = Object.prototype.hasOwnProperty.call(payloadWeights, id)
        ? payloadWeights[id]
        : personCache[id]?.weight_kg;
      const weight = rawWeight === null || rawWeight === undefined || safeStr(rawWeight) === ""
        ? NaN : Number(rawWeight);
      if (!Number.isFinite(weight) || weight <= 0) {
        missingWeight = true;
      } else {
        total += weight + 15;
      }
    }

    const aircraft = qs('select[name="aircraft_id"]');
    const maxPayloadRaw = safeStr(aircraft?.selectedOptions[0]?.dataset.maxPayload);
    const maxPayload = Number(maxPayloadRaw);
    lastMaxPayload = maxPayloadRaw && Number.isFinite(maxPayload) && maxPayload > 0 ? maxPayload : null;
    const formatKg = (value) => value.toLocaleString("de-DE", { maximumFractionDigits: 20 });
    const limitLabel = lastMaxPayload ? `${formatKg(lastMaxPayload)} kg` : "Grenze nicht hinterlegt";

    if (missingWeight) {
      display.textContent = `Nutzlast: nicht berechenbar (Gewicht nicht verfügbar) / ${limitLabel}`;
      return;
    }

    lastPayloadTotal = total;
    display.textContent = `Nutzlast: ${formatKg(total)} kg / ${limitLabel}`;
    if (!lastMaxPayload) return;

    const ratio = total / lastMaxPayload;
    if (ratio > 1.0) display.className = "fw-bold payload-red";
    else if (ratio >= 0.9) display.className = "fw-bold payload-yellow";
    else display.className = "fw-bold payload-green";
  }

  async function refreshPayloadWeights() {
    const display = qs("#payload_sum_display");
    if (payloadRefreshRunning || !display || display.dataset.payloadStatic === "1") return;
    const ids = Array.from(new Set(payloadPersonIds()));
    if (!ids.length) return;

    payloadRefreshRunning = true;
    const controller = new AbortController();
    const timeout = window.setTimeout(() => controller.abort(), 3000);
    let changed = false;
    const setWeight = (id, value) => {
      const previous = Object.prototype.hasOwnProperty.call(payloadWeights, id)
        ? payloadWeights[id] : personCache[id]?.weight_kg;
      if (previous !== value) changed = true;
      payloadWeights[id] = value;
    };
    try {
      const weights = new Map();
      for (let offset = 0; offset < ids.length; offset += 500) {
        const params = new URLSearchParams();
        ids.slice(offset, offset + 500).forEach((id) => params.append("id", id));
        const response = await fetch(`/loads/api/person/weights?${params}`, {
          cache: "no-store", signal: controller.signal,
        });
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        const persons = await response.json();
        if (!Array.isArray(persons)) throw new Error("Ungültige Gewichtsantwort");
        persons.forEach((person) => weights.set(safeStr(person.id), person.weight_kg));
      }
      ids.forEach((id) => setWeight(id, weights.has(id) ? weights.get(id) : null));
      payloadRefreshFailed = false;
    } catch (error) {
      ids.forEach((id) => setWeight(id, null));
      if (!payloadRefreshFailed) console.error("[load_editor] Gewichte konnten nicht aktualisiert werden:", error);
      payloadRefreshFailed = true;
    } finally {
      window.clearTimeout(timeout);
      payloadRefreshRunning = false;
    }
    if (changed) {
      await updatePayloadSum();
      renderEditorFeedback(collectEntriesFromDom());
    }
  }

  function bindPayloadRefresh() {
    const display = qs("#payload_sum_display");
    if (!display || display.dataset.payloadStatic === "1") return;
    window.setInterval(() => {
      if (!document.hidden) refreshPayloadWeights();
    }, 2000);
    document.addEventListener("visibilitychange", () => {
      if (!document.hidden) refreshPayloadWeights();
    });
    refreshPayloadWeights();
  }

  // ---------------------------------------------------------------------------
  // 16) Lehrer/Schüler Warnung
  // ---------------------------------------------------------------------------
  function computeInstructionTwoTeacherWarning(entries) {
    instructionWarnTwoTeachers = false;
    const teachers = entries.filter((e) => e.status === "Lehrer");
    const students = entries.filter((e) => STUDENT_STATUSES.includes(e.status));
    if (!teachers.length || !students.length) return;

    const tandemSeats = new Set();
    blockAlgorithms.computeTandemBlocks(entries).forEach((b) => b.forEach((s) => tandemSeats.add(s)));

    const teachersAvail = teachers.filter((t) => !tandemSeats.has(t.seat));
    const studentsAvail = students.filter((s) => !tandemSeats.has(s.seat));
    if (!teachersAvail.length || !studentsAvail.length) return;

    const teacherDegree = new Map();
    teachersAvail.forEach((t) => teacherDegree.set(t.seat, 0));

    for (const s of studentsAvail) {
      let bestT = null;
      let bestD = null;
      for (const t of teachersAvail) {
        if (String(t.personId) === String(s.personId)) continue;
        const d = Math.abs(s.seat - t.seat);
        if (bestT === null || d < bestD || (d === bestD && t.seat < bestT.seat)) {
          bestT = t;
          bestD = d;
        }
      }
      if (bestT) teacherDegree.set(bestT.seat, (teacherDegree.get(bestT.seat) || 0) + 1);
    }

    for (const t of teachersAvail) {
      if ((teacherDegree.get(t.seat) || 0) > 0) continue;
      instructionWarnTwoTeachers = true;
      break;
    }
  }

// ---------------------------------------------------------------------------
// 18) Validierung (Feldfehler anzeigen)
// ---------------------------------------------------------------------------
function ensureValidationStyles() {
  if (qs("#load-editor-validation-styles")) return;
  const st = document.createElement("style");
  st.id = "load-editor-validation-styles";
  st.textContent = `
    .load-editor-error-note{
      color:#b91c1c; font-weight:700;
      font-size:0.85rem; margin-top:4px;
    }
    .load-editor-draftbar{
      position: sticky; top: 0; z-index: 4000;
      background: rgba(255,255,255,0.95);
      border: 1px solid #e5e7eb;
      border-radius: 10px;
      padding: 8px 10px;
      display:flex; gap:10px; align-items:center; justify-content:space-between;
      box-shadow: 0 6px 18px rgba(0,0,0,0.08);
      margin-bottom: 10px;
    }
    .load-editor-draftbar .msg{ font-size:0.9rem; color:#111827; }
    .load-editor-draftbar .btns{ display:flex; gap:8px; }

    #load_warnings.alert{
      padding: 0.45rem 0.65rem;
      margin-bottom: 0.5rem;
      font-size: 0.9rem;
      line-height: 1.25;
    }
    #load_warnings strong{
      font-size: 0.88rem;
      font-weight: 700;
    }
    #load_warnings ul{
      margin: 0.2rem 0 0 1rem;
      padding: 0;
    }
    #load_warnings li{
      margin: 0.05rem 0;
    }
  `;
  document.head.appendChild(st);
}

function clearFieldError(el) {
  if (!el) return;
  el.classList.remove("is-invalid");
  el.classList.remove("invalid-person");
  el.removeAttribute("aria-invalid");
  const wrap = el.parentElement;
  if (!wrap) return;
  const note = wrap.querySelector(".load-editor-error-note");
  if (note) note.remove();
}

function setFieldError(el, msg) {
  if (!el) return;
  ensureValidationStyles();
  el.classList.add("is-invalid");
  el.setAttribute("aria-invalid", "true");
  const wrap = el.parentElement;
  if (!wrap) return;
  let note = wrap.querySelector(".load-editor-error-note");
  if (!note) {
    note = document.createElement("div");
    note.className = "load-editor-error-note";
    wrap.appendChild(note);
  }
  note.textContent = msg || "Bitte Eingabe prüfen.";
}

// ---------------------------------------------------------------------------
// ✅ Schritt 4.2.1: Ampel/Hint unter dem Personfeld (Enthaftung + Lehrerlizenz)
// ---------------------------------------------------------------------------
function ensureSeatValidityHintStyles() {
  if (qs("#seat-validity-hint-styles")) return;
  const st = document.createElement("style");
  st.id = "seat-validity-hint-styles";
  st.textContent = `
    .seat-validity-hints{
      min-height: 18px;
      display:flex;
      gap:6px;
      flex-wrap:wrap;
      align-items:center;
    }
    .seat-validity-badge{
      display:inline-flex;
      align-items:center;
      gap:6px;
      padding:2px 8px;
      border-radius:999px;
      font-size:0.75rem;
      line-height:1.1;
      border:1px solid rgba(0,0,0,0.12);
      user-select:none;
      white-space:nowrap;
    }
    .sv-ok,.sv-note{
      background:var(--load-feedback-info-background); color:#245568; border-color:var(--load-feedback-info-border);
    }
    .sv-bad,.sv-warn{
      background:var(--load-feedback-warning-background); color:#60414b; border-color:var(--load-feedback-warning-border);
    }
    .sv-ok::before,.sv-note::before{ content:"i"; font-weight:900; }
    .sv-bad::before,.sv-warn::before{ content:"i"; font-weight:900; }
  `;
  document.head.appendChild(st);
}

function seatValidityEl(seat) {
  // Container kommt aus editor_inner.html:
  // <div id="seat_{{ seat }}_validity_hints" class="seat-validity-hints ..."></div>
  return qs(`#seat_${seat}_validity_hints`);
}

function formatIsoToDE(iso) {
  // Erwartet YYYY-MM-DD
  const s = safeStr(iso);
  if (!s || s.length < 10) return "";
  const parts = s.slice(0, 10).split("-");
  if (parts.length !== 3) return "";
  return `${parts[2]}.${parts[1]}.${parts[0]}`;
}

function buildBadge(text, cls, title = "") {
  const span = document.createElement("span");
  span.className = `seat-validity-badge ${cls}`;
  span.textContent = text;
  if (title) span.title = title;
  return span;
}

async function renderSeatValidityHints(seat) {
  ensureSeatValidityHintStyles();

  const box = seatValidityEl(seat);
  if (!box) return;

  const pid = safeStr(elPersonId(seat)?.value);
  const st = safeStr(elStatus(seat)?.value);

  if (!pid) {
    box.innerHTML = "";
    return;
  }

  // Persondaten sicher laden (Cache)
  const p = await getPerson(pid);
  if (!p) {
    box.innerHTML = "";
    return;
  }

  // Badges sammeln
  const badges = [];

  // Tandemgast-Hinweis (Enthaftung nicht erforderlich)
  if (p.is_tandem_guest) {
    badges.push(buildBadge("Tandemgast: Enthaftung frei", "sv-note"));
  }

  // Enthaftung nur sinnvoll, wenn kein Tandemgast
  if (!p.is_tandem_guest) {
    if (p.liability_waiver_valid) {
      badges.push(buildBadge("Enthaftung: OK", "sv-ok"));
    } else {
      const year = p.liability_waiver_year ? ` (Jahr ${p.liability_waiver_year})` : "";
      badges.push(
        buildBadge(
          "Enthaftung: FEHLT/UNGÜLTIG",
          "sv-bad",
          `Enthaftung ist nicht im laufenden Kalenderjahr gültig${year}.`
        )
      );
    }
  }

  // Lehrerlizenz nur anzeigen, wenn Status Lehrer gewählt ist ODER Person Lehrer ist
  const showTeacher = (st === "Lehrer") || !!p.is_teacher;
  if (showTeacher) {
    const expires = formatIsoToDE(p.teacher_license_expires);
    const status = safeStr(p.teacher_license_status);

    if (st === "Lehrer") {
      // Im Lehrer-Status ist die Lizenz zwingend
      if (p.teacher_license_valid) {
        const t = expires ? `Gültig bis ${expires}` : "Gültig";
        badges.push(buildBadge("Lizenz: OK", "sv-ok", t));
      } else {
        const t = expires ? `Ablaufdatum ${expires}` : "Kein Ablaufdatum hinterlegt";
        badges.push(buildBadge("Lizenz: NICHT OK", "sv-bad", t));
      }
    } else {
      // Nur Info (nicht zwingend), wenn Person Lehrer ist
      if (status === "warning") {
        const t = expires ? `Läuft bald ab: ${expires}` : "Läuft bald ab";
        badges.push(buildBadge("Lizenz: bald ablaufend", "sv-warn", t));
      } else if (status === "expired") {
        const t = expires ? `Abgelaufen: ${expires}` : "Abgelaufen";
        badges.push(buildBadge("Lizenz: abgelaufen", "sv-bad", t));
      } else if (status === "ok") {
        const t = expires ? `Gültig bis ${expires}` : "Gültig";
        badges.push(buildBadge("Lizenz: OK", "sv-ok", t));
      }
    }
  }

  const duplicateSeatMap = getDuplicateSeatInfoMap();
  const duplicateLabel = duplicateSeatMap.get(seat);
  if (duplicateLabel) {
    badges.push(
      buildBadge(
        "Mehrfach eingetragen",
        "sv-warn",
        `${duplicateLabel} ist mehrfach eingetragen. Wirklich mehrfach oder Korrektur?`
      )
    );
  }

  box.innerHTML = "";
  badges.forEach(b => box.appendChild(b));
}

async function renderAllSeatValidityHints() {
  const seats = qsa("tr.seat-row[data-seat]")
    .map(r => safeInt(r.dataset.seat, 0))
    .filter(n => n > 0);

  // parallel ist okay, getPerson cached
  await Promise.all(seats.map(s => renderSeatValidityHints(s).catch(() => null)));
}


// ---------------------------------------------------------------------------
// 19) Kompat-Stubs
// ---------------------------------------------------------------------------
if (typeof window.markInvalid !== "function") {
  window.markInvalid = function markInvalid(inputEl, isInvalid) {
    try { setInvalidPersonVisual(inputEl, !!isInvalid); } catch (_) {}
  };
} else {
  const prev = window.markInvalid;
  window.markInvalid = function markInvalidCompat(inputEl, isInvalid) {
    try { prev(inputEl, isInvalid); } catch (_) {}
    try { setInvalidPersonVisual(inputEl, !!isInvalid); } catch (_) {}
  };
}

if (typeof window.ensureAutocompleteScrollbarStyles !== "function") {
  window.ensureAutocompleteScrollbarStyles = function ensureAutocompleteScrollbarStyles() {
    if (qs("#autocomplete-scrollbar-styles")) return;
    const style = document.createElement("style");
    style.id = "autocomplete-scrollbar-styles";
    style.textContent = `
      .autocomplete-list{ max-height: 280px; overflow:auto; border:1px solid #94a3b8; background:#f8fafc; box-shadow:0 4px 12px rgba(0,0,0,0.15); }
      .autocomplete-list::-webkit-scrollbar{ width:12px; }
      .autocomplete-list::-webkit-scrollbar-thumb{ background:#94a3b8; border-radius:10px; }
      .autocomplete-list::-webkit-scrollbar-track{ background:#e2e8f0; }
    `;
    document.head.appendChild(style);
  };
}

if (typeof window.bindClearButton !== "function") {
  window.bindClearButton = function bindClearButton(btn, seat) {
    if (!btn) return;

    btn.addEventListener("click", async () => {
      const input = elPersonInput(seat);
      const hid = elPersonId(seat);
      const sel = elStatus(seat);
      const hsel = elHeight(seat);

      if (input && input.disabled) return;

      // Person + ID leeren
      if (input) input.value = "";
      if (hid) hid.value = "";

      // Status zurücksetzen
      if (sel && !sel.disabled) {
        hardResetStatusSelect(sel);
        sel.value = "";
        sel.dataset.userSelected = "";
        sel.dataset.prevValue = "";
      }
      const specialStatusId = elPricingSpecialStatusId(seat);
      if (specialStatusId) specialStatusId.value = "";

      // Höhe zurücksetzen
      if (hsel && !hsel.disabled && currentLoadHeight) {
        hsel.value = String(currentLoadHeight);
        hsel.dataset.userModified = "";
      }

      // Gear rental UI entfernen
      removeGearRentalUi(seat);

      // Validierung / Fehler / Hint zurücksetzen
      try { window.markInvalid(input, false); } catch (_) {}
      clearFieldError(input);
      clearInvalidPersonForSeat(seat);

      const hintBox = qs(`#seat_${seat}_validity_hints`);
      if (hintBox) hintBox.innerHTML = "";

      // Recalc
      await updatePayloadSum();
      updateLiveLogic();
      autoAdjustLoadHeightToOccupiedMax({ force: false });

      // ✅ 2B: Globalen Status-Refresh triggern (Auffüller sofort sichtbar)
      if (typeof refreshAllStatusFiltersDebounced === "function") {
        refreshAllStatusFiltersDebounced();
      }

      scheduleDraftSave();
    });
  };
}

if (typeof window.bindSubmitGuard !== "function") {
  window.bindSubmitGuard = function bindSubmitGuard() {
    if (__submitGuardBound) return;
    __submitGuardBound = true;

    const form = getSaveForm();
    if (!form) return;

    form.addEventListener("submit", (ev) => {
      saveDraftNow();
      const loadId = getLoadIdFromFormAction();
      if (loadId) setLastSubmitNow(loadId);

      let blocked = false;
      let videoRuleBlocked = false;
      const loadH = normalizeHeightValue(currentLoadHeight);

      for (const row of qsa(".seat-row")) {
        const seat = safeInt(row.dataset.seat, 0);
        if (!seat) continue;

        const input = elPersonInput(seat);
        const hid = elPersonId(seat);
        const ssel = elStatus(seat);
        const hsel = elHeight(seat);

        const name = safeStr(input?.value);
        const pid = safeStr(hid?.value);

        // Freitext blockieren
        if (name && !pid) {
          blocked = true;
          try { window.markInvalid(input, true); } catch (_) {}
          setFieldError(input, "Bitte Person aus der Liste auswählen (kein Freitext).");
        } else {
          clearFieldError(input);
          clearInvalidPersonForSeat(seat);
        }

        // Status ist Pflicht, sobald eine Person gesetzt ist.
        const status = safeStr(ssel?.value);
        if (pid && !status) {
          blocked = true;
          setFieldError(ssel, "Status erforderlich.");
        } else if (ssel) {
          clearFieldError(ssel);
        }

        // Höhe > Load blockieren
        if (loadH && hsel && !hsel.disabled) {
          const sh = normalizeHeightValue(hsel.value);
          if (sh && sh > loadH) {
            blocked = true;
            hsel.value = String(loadH);
            setFieldError(hsel, "Absprunghöhe darf nicht höher als Load sein.");
          }
        }
      }

      // Harte Tandem-Video-Regel: Video niemals alleinstehend speichern.
      const entries = collectEntriesFromDom();
      const countTd = entries.filter((e) => TD_STATUSES.includes(safeStr(e.status))).length;
      const countGtdVideo = entries.filter((e) => safeStr(e.status) === "G-TD-Video").length;
      const countVideo = entries.filter((e) => isVideoStatus(e.status)).length;
      if (countVideo > 0 && (countGtdVideo === 0 || countTd === 0)) {
        blocked = true;
        videoRuleBlocked = true;
      }

      if (blocked) {
        ev.preventDefault();
        alert(getInvalidInputAlertMessage(videoRuleBlocked));
      }
    }, { capture: true });
  };
}

// ---------------------------------------------------------------------------
// 19b) AFF-Wiederholung: bewusste Bestätigung bei fehlender Rechnung /
//      abgeschlossenem AFF-Kurs (serverseitig weiterhin verbindlich geprüft).
// ---------------------------------------------------------------------------
if (typeof window.bindAffRepeatConfirm !== "function") {
  window.bindAffRepeatConfirm = function bindAffRepeatConfirm() {
    if (window.__affRepeatConfirmBound) return;
    const form = getSaveForm();
    if (!form) return;
    window.__affRepeatConfirmBound = true;

    const quotaCache = new Map();
    const courseQuotaCache = new Map();

    async function fetchQuota(personId) {
      const pid = safeStr(personId);
      if (!pid) return null;
      if (quotaCache.has(pid)) return quotaCache.get(pid);
      try {
        const res = await fetch(`/loads/api/aff/quota?person_id=${encodeURIComponent(pid)}`);
        if (!res.ok) return null;
        const data = await res.json();
        quotaCache.set(pid, data);
        return data;
      } catch (_) {
        return null;
      }
    }

    async function fetchCourseQuota(personId) {
      const pid = safeStr(personId);
      if (!pid) return null;
      if (courseQuotaCache.has(pid)) return courseQuotaCache.get(pid);
      try {
        const res = await fetch(`/loads/api/course/quota?person_id=${encodeURIComponent(pid)}`);
        if (!res.ok) return null;
        const data = await res.json();
        courseQuotaCache.set(pid, data);
        return data;
      } catch (_) {
        return null;
      }
    }

    function affRepeatSeats() {
      const rows = [];
      for (const row of qsa(".seat-row")) {
        const seat = safeInt(row.dataset.seat, 0);
        if (!seat) continue;
        const select = elStatus(seat);
        const checkbox = elAffRepeat(seat);
        const pid = safeStr(elPersonId(seat)?.value);
        if (!select || !checkbox || !pid) continue;
        if (!AFF_STUDENT_STATUSES.includes(safeStr(select.value))) continue;
        const pidInitial = safeStr(elPersonId(seat)?.dataset.initial);
        const preservedSingle =
          safeStr(checkbox.dataset.affSingle) === "1" &&
          safeStr(select.dataset.userSelected) !== "1" &&
          (!pidInitial || pidInitial === pid);
        const savedRepeat =
          safeStr(checkbox.dataset.initial) === "1" &&
          safeStr(select.dataset.userSelected) !== "1" &&
          (!pidInitial || pidInitial === pid) &&
          !!(checkbox && checkbox.checked);
        rows.push({
          seat,
          pid,
          repeat: !!(checkbox && checkbox.checked),
          single: preservedSingle,
          savedRepeat,
        });
      }
      return rows;
    }

    function desiredRegularCounts() {
      const counts = new Map();
      for (const row of qsa(".seat-row")) {
        const seat = safeInt(row.dataset.seat, 0);
        if (!seat) continue;
        const select = elStatus(seat);
        const checkbox = elAffRepeat(seat);
        const pid = safeStr(elPersonId(seat)?.value);
        if (!select || !pid) continue;
        const status = safeStr(select.value);
        if (!AFF_STUDENT_STATUSES.includes(status)) continue;
        const pidInitial = safeStr(elPersonId(seat)?.dataset.initial);
        const preservedSingle =
          safeStr(checkbox?.dataset.affSingle) === "1" &&
          safeStr(select.dataset.userSelected) !== "1" &&
          (!pidInitial || pidInitial === pid);
        if ((checkbox && checkbox.checked) || preservedSingle) continue;
        const entry = counts.get(pid) || { reg2: 0, reg1: 0 };
        if (status === "Schueler-Aff-2") entry.reg2 += 1;
        if (status === "Schueler-Aff-1") entry.reg1 += 1;
        counts.set(pid, entry);
      }
      return counts;
    }

    function classicStudentSeats() {
      const rows = [];
      for (const row of qsa(".seat-row")) {
        const seat = safeInt(row.dataset.seat, 0);
        if (!seat) continue;
        const select = elStatus(seat);
        const pid = safeStr(elPersonId(seat)?.value);
        if (!select || !pid) continue;
        const currentStatus = safeStr(select.value);
        if (currentStatus !== "Schüler") continue;
        const pidInitial = safeStr(elPersonId(seat)?.dataset.initial);
        const savedStatus = safeStr(select.dataset.savedStatus);
        const unchanged =
          !!pidInitial && pidInitial === pid && !!savedStatus &&
          savedStatus === currentStatus;
        rows.push({ seat, pid, unchanged });
      }
      return rows;
    }

    form.addEventListener("submit", (ev) => {
      if (window.__affConfirmDone) {
        window.__affConfirmDone = false;
        return;
      }
      const seats = affRepeatSeats();
      const classicSeats = classicStudentSeats();

      // Nur abbrechen, wenn tatsächlich eine unbestätigte Warnung geprüft
      // werden muss. Reine Höhenänderungen unveränderter Schüler-Sitze und
      // unveränderte bestätigte AFF-Sitze laufen normal durch.
      const affCandidates = seats.filter(({ seat, single, savedRepeat }) =>
        !single && !savedRepeat && safeStr(elAffConfirm(seat)?.value) !== "1"
      );
      const classicCandidates = classicSeats.filter(({ seat, unchanged }) =>
        !unchanged && safeStr(elStudentConfirm(seat)?.value) !== "1"
      );
      if (!affCandidates.length && !classicCandidates.length) return;

      ev.preventDefault();
      (async () => {
        try {
          const counts = desiredRegularCounts();
          const messages = [];
          const warnedSeats = [];
          const warnedClassicSeats = [];
          let apiFailed = false;

          for (const { seat, pid } of affCandidates) {
            const quota = await fetchQuota(pid);
            if (!quota) {
              apiFailed = true;
              continue;
            }
            const regular = counts.get(pid) || { reg2: 0, reg1: 0 };
            const usedAfter = regular.reg2 + regular.reg1;
            const entitlement = Number(quota.entitlement || 0);
            const isRepeat = !!(elAffRepeat(seat) && elAffRepeat(seat).checked);
            let message = "";
            if (!quota.has_invoice) {
              message = safeStr(quota.warning_no_course);
            } else if (isRepeat ? usedAfter >= entitlement : usedAfter > entitlement) {
              message = safeStr(quota.warning_completed);
            }
            if (message) {
              if (!messages.includes(message)) messages.push(message);
              warnedSeats.push({ seat, noInvoice: !quota.has_invoice });
            }
          }

          for (const { seat, pid } of classicCandidates) {
            const quota = await fetchCourseQuota(pid);
            if (!quota) {
              apiFailed = true;
              continue;
            }
            if (quota.has_any_course) continue;
            const warning = safeStr(quota.warning_no_course);
            const personName = safeStr(elPersonInput(seat)?.value);
            const genericPrefix = "Für diese Person";
            const message = personName && warning.startsWith(genericPrefix)
              ? `Für ${personName}${warning.slice(genericPrefix.length)}`
              : warning;
            if (message) {
              if (!messages.includes(message)) messages.push(message);
              warnedClassicSeats.push(seat);
            }
          }

          if (apiFailed) {
            alert(
              "Die Warnprüfung konnte nicht abgeschlossen werden. Bitte erneut " +
              "speichern. Die serverseitige Prüfung bleibt aktiv."
            );
            return;
          }

          if (!messages.length) {
            window.__affConfirmDone = true;
            form.requestSubmit();
            setTimeout(() => { window.__affConfirmDone = false; }, 0);
            return;
          }
          if (!window.confirm(messages.join("\n"))) {
            alert("Speicherung abgebrochen. Es wurden keine Änderungen gespeichert.");
            return;
          }
          for (const { seat, noInvoice } of warnedSeats) {
            const checkbox = elAffRepeat(seat);
            // Ohne Kurs: einzelner kostenpflichtiger Sprung, keine Wiederholung.
            // Mit Kurs und erschöpftem Kontingent: kostenpflichtige Wiederholung.
            if (checkbox) checkbox.checked = !noInvoice;
            const input = elAffConfirm(seat);
            if (input) input.value = "1";
          }
          for (const seat of warnedClassicSeats) {
            const input = elStudentConfirm(seat);
            if (input) input.value = "1";
          }
          window.__affConfirmDone = true;
          form.requestSubmit();
          setTimeout(() => { window.__affConfirmDone = false; }, 0);
        } catch (_err) {
          alert(
            "Die Warnprüfung ist fehlgeschlagen. Bitte erneut speichern. " +
            "Die serverseitige Prüfung bleibt aktiv."
          );
        }
      })();
    }, { capture: true });
  };
}

// ---------------------------------------------------------------------------
// 20) Autocomplete (Statusfilter + open-up)
// ---------------------------------------------------------------------------
if (typeof window.bindAutocomplete !== "function") {
  window.bindAutocomplete = function bindAutocomplete(input, seat) {
    if (!input) return;
    const container = input.parentElement;
    if (!container) return;

    // Container-Position
    const cs = window.getComputedStyle(container);
    if (cs.position === "static") container.style.position = "relative";

    // Dropdown-Pfeil
    const arrow = container.querySelector(".autocomplete-arrow");
    if (arrow) {
      arrow.style.position = "absolute";
      arrow.style.right = "10px";
      arrow.style.top = "50%";
      arrow.style.transform = "translateY(-50%)";
      arrow.style.zIndex = "2100";
      arrow.style.cursor = "pointer";
      arrow.style.userSelect = "none";
      const pr = parseFloat(window.getComputedStyle(input).paddingRight || "0") || 0;
      if (pr < 28) input.style.paddingRight = "32px";
    }

    // Dropdown-Liste
    let list = container.querySelector(".autocomplete-list");
    if (!list) {
      list = document.createElement("div");
      list.className = "autocomplete-list list-group position-absolute";
      list.style.zIndex = "2000";
      list.style.display = "none";
      list.style.maxHeight = "280px";
      list.style.overflow = "auto";
      list.style.left = "0";
      list.style.top = "100%";
      list.style.marginTop = "6px";
      container.appendChild(list);
    }

    let timer = null;
    let searchGeneration = 0;

    async function runSearch(q) {
      const generation = ++searchGeneration;
      const statusCode = getStatusCode();
      const heightM = safeStr(elHeight(seat)?.value);
      const pricingModelId = trainingPricingModelId();
      const personId = safeStr(elPersonId(seat)?.value);
      const params = new URLSearchParams({ q: q || "" });
      if (statusCode) {
        params.set("status_code", statusCode);
        if (heightM) params.set("height_m", heightM);
        if (pricingModelId) params.set("pricing_model_id", pricingModelId);
      }
      const context = { generation, statusCode, heightM, pricingModelId, personId, q: safeStr(q) };
      try {
        const res = await fetch(`/loads/api/person/search?${params.toString()}`);
        if (!res.ok) return { ...context, state: "error", items: [] };
        const arr = await res.json();
        if (!Array.isArray(arr)) return { ...context, state: "error", items: [] };
        return { ...context, state: "ok", items: arr };
      } catch {
        return { ...context, state: "error", items: [] };
      }
    }

    function searchContextMatches(result) {
      return !!result && !(
        result.statusCode !== getStatusCode() ||
        result.heightM !== safeStr(elHeight(seat)?.value) ||
        result.pricingModelId !== trainingPricingModelId() ||
        result.personId !== safeStr(elPersonId(seat)?.value)
      );
    }

    function renderSearchState(message, className = "small text-muted") {
      list.innerHTML = "";
      const hint = document.createElement("div");
      hint.className = `list-group-item ${className}`;
      hint.textContent = message;
      list.appendChild(hint);
      openIfHasItems();
    }

    async function renderSearchResult(result) {
      if (!result || result.generation !== searchGeneration) return;
      // Eine Antwort darf nur in genau dem Kontext dargestellt werden, in
      // dem sie angefordert wurde (Status, Höhe, Periode und Person).
      if (!searchContextMatches(result)) {
        // Keine Treffer aus dem veralteten Kontext sichtbar stehen lassen.
        // Bei einer älteren Generation darf eine neuere gültige Liste nicht
        // gelöscht werden; daher steht diese Prüfung erst nach dem Generation-Check.
        list.innerHTML = "";
        return;
      }
      if (result.state === "error") {
        renderSearchState(
          "Personensuche derzeit nicht verfügbar. Bitte erneut versuchen.",
          "small text-danger"
        );
        return;
      }
      if (result.state !== "ok") return;

      let emptyMessage = "Keine passende Person gefunden.";
      const courseSelected = result.statusCode && result.statusCode !== "Schüler" &&
        STUDENT_STATUSES.includes(result.statusCode);
      if (courseSelected && result.items.length === 0) {
        if (!result.q) {
          emptyMessage = "Keine Person mit offenem Kontingent für diesen Kurs vorhanden.";
        } else {
          // Nur zur Unterscheidung zwischen fehlender Kursberechtigung und
          // fehlendem Namensmatch ist diese zusätzliche Basissuche nötig.
          renderSearchState("Personen werden gesucht …");
          const baseline = await runSearch("");
          if (baseline.generation !== searchGeneration || !searchContextMatches(baseline)) return;
          if (baseline.state === "error") {
            renderSearchState(
              "Personensuche derzeit nicht verfügbar. Bitte erneut versuchen.",
              "small text-danger"
            );
            return;
          }
          if (baseline.state === "ok" && baseline.items.length === 0) {
            emptyMessage = "Keine Person mit offenem Kontingent für diesen Kurs vorhanden.";
          }
        }
      }
      render(result.items, result.statusCode, emptyMessage);
    }

    async function performSearch(q) {
      renderSearchState("Personen werden gesucht …");
      const result = await runSearch(q);
      await renderSearchResult(result);
    }

    function close() {
      list.style.display = "none";
      list.innerHTML = "";
      list.classList.remove("open-up");
      list.style.top = "100%";
      list.style.bottom = "auto";
      list.style.marginTop = "6px";
      list.style.marginBottom = "0";
    }

    function placeDropdown() {
      const w = input.offsetWidth || input.getBoundingClientRect().width || 0;
      if (w) list.style.width = `${Math.round(w)}px`;

      const rect = input.getBoundingClientRect();
      const approx = 280;
      const spaceBelow = (window.innerHeight || document.documentElement.clientHeight) - rect.bottom;
      const spaceAbove = rect.top;

      if (spaceBelow < approx && spaceAbove > spaceBelow) {
        list.classList.add("open-up");
        list.style.top = "auto";
        list.style.bottom = "100%";
        list.style.marginTop = "0";
        list.style.marginBottom = "6px";
      } else {
        list.classList.remove("open-up");
        list.style.bottom = "auto";
        list.style.top = "100%";
        list.style.marginBottom = "0";
        list.style.marginTop = "6px";
      }
    }

    function openIfHasItems() {
      if (!list.innerHTML.trim()) return;
      placeDropdown();
      list.style.display = "";
    }

    function getStatusCode() {
      const sel = elStatus(seat);
      return sel ? safeStr(sel.value) : "";
    }

    function render(items, statusFilterCode, emptyMessage = "Keine passende Person gefunden.") {
      list.innerHTML = "";

      // --------------------------------------------------------
      // Freier Platz
      // --------------------------------------------------------
      const clearBtn = document.createElement("button");
      clearBtn.type = "button";
      clearBtn.className = "list-group-item list-group-item-action fw-bold text-muted";
      clearBtn.textContent = "freier Platz";
      clearBtn.addEventListener("click", async () => {
        const inputEl = elPersonInput(seat);
        const hid = elPersonId(seat);
        const stSel = elStatus(seat);
        const hSel = elHeight(seat);

        if (inputEl && inputEl.disabled) return;

        if (inputEl) inputEl.value = "";
        if (hid) hid.value = "";

        if (stSel && !stSel.disabled) {
          hardResetStatusSelect(stSel);
          populateStatusSelect(stSel, null);
          stSel.value = "";
          stSel.dataset.prevValue = "";
          stSel.dataset.userSelected = "";
        }
        const specialStatusId = elPricingSpecialStatusId(seat);
        if (specialStatusId) specialStatusId.value = "";

        if (hSel && !hSel.disabled && currentLoadHeight) {
          hSel.value = String(currentLoadHeight);
          hSel.dataset.userModified = "";
        }

        removeGearRentalUi(seat);
        clearInvalidPersonForSeat(seat);
        clearFieldError(inputEl);

        const hintBox = qs(`#seat_${seat}_validity_hints`);
        if (hintBox) hintBox.innerHTML = "";

        close();
        await afterSeatChange();
      });
      list.appendChild(clearBtn);

      if (!Array.isArray(items) || items.length === 0) {
        const hint = document.createElement("div");
        hint.className = "list-group-item small text-muted";
        hint.textContent = emptyMessage;
        list.appendChild(hint);
        openIfHasItems();
        return;
      }

      // --------------------------------------------------------
      // Personenliste
      // --------------------------------------------------------
      // Status -> Person: nur zum gewählten Status zulässige Personen anbieten.
      // Bei gesetztem Status KEIN Rückfall auf die ungefilterte Liste.
      const use = statusFilterCode
        ? items.filter((p) => isPersonAllowedForSelectedStatus(p, statusFilterCode))
        : items;

      use.slice(0, 50).forEach((p) => {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "list-group-item list-group-item-action";
        btn.textContent = safeStr(p.name);

        btn.addEventListener("click", async () => {
          input.value = safeStr(p.name);

          const hid = elPersonId(seat);
          const prevPid = safeStr(hid?.value);
          if (hid) hid.value = p.id;
          personCache[safeStr(p.id)] = p;

          if (safeStr(prevPid) !== safeStr(p.id)) {
            const sel = elStatus(seat);
            if (sel && !sel.disabled) hardResetStatusSelect(sel);
          }

          const trainingContext = (p.is_student || p.is_aff_student)
            ? captureTrainingPreselectionContext(seat)
            : null;
          await applyStatusFilterForSeat(seat, trainingContext);
          if (trainingContext && !trainingContextIsCurrent(trainingContext)) return;

          // ✅ Auto-Bestimmung exklusiver Status basierend auf Person-Flags
          const sel = elStatus(seat);
          const mayUseLegacyDefault = !trainingContext || (
            !trainingContext.handled && trainingContextIsCurrent(trainingContext)
          );
          if (mayUseLegacyDefault && sel && !sel.disabled && !sel.value) {
            const allowedStatuses = Array.from(sel.options)
              .map((opt) => safeStr(opt.value))
              .filter(Boolean);
            const defaultStatus = computeDefaultStatusForPerson(p, allowedStatuses);
            if (defaultStatus) {
              sel.value = defaultStatus;
              sel.dataset.userSelected = "1";
            }
          }

          // Schirmmiete sofort nach Person/Status-Änderung neu aufbauen,
          // damit sie ohne vorheriges Speichern bedienbar ist.
          hardResetSeatOnStatusChange(seat);
          renderGearRentalUi(seat);

          await renderSeatValidityHints(seat);

          const hsel = elHeight(seat);
          if (hsel && !hsel.disabled) {
            if (hsel.dataset.userModified !== "1") {
              const lh = normalizeHeightValue(currentLoadHeight);
              if (lh) hsel.value = String(lh);
            }
            enforceSeatHeightNotAboveLoad(hsel);
          }

          maybeTriggerFillHintFromPerson(input, seat);
          try { window.markInvalid(input, false); } catch {}
          clearFieldError(input);
          clearInvalidPersonForSeat(seat);

          close();
          await afterSeatChange({ immediateStatusRefresh: true });
        });

        list.appendChild(btn);
      });

      if (statusFilterCode && use.length === 0) {
        const hint = document.createElement("div");
        hint.className = "list-group-item small text-muted";
        hint.textContent = emptyMessage;
        list.appendChild(hint);
      }

      openIfHasItems();
    }

    input.addEventListener("input", () => {
      evalInvalidPersonForSeat(seat);
      const q = safeStr(input.value);
      if (timer) window.clearTimeout(timer);
      timer = window.setTimeout(async () => {
        await performSearch(q);
      }, 140);
    });

    input.addEventListener("blur", () => evalInvalidPersonForSeat(seat));

    input.addEventListener("focus", async () => {
      const q = safeStr(input.value);
      await performSearch(q);
    });

    if (arrow) {
      arrow.addEventListener("click", async (ev) => {
        ev.preventDefault();
        ev.stopPropagation();
        await performSearch("");
      });
    }

    document.addEventListener("click", (ev) => {
      if (ev.target === input || ev.target === arrow) return;
      if (list.contains(ev.target)) return;
      if (!container.contains(ev.target)) close();
    }, true);
  };
}


// ---------------------------------------------------------------------------
// 21) Clipboard Helpers
// ---------------------------------------------------------------------------
function saveClipboard(payload) {
  try {
    localStorage.setItem(CLIPBOARD_KEY, JSON.stringify(payload));
    return true;
  } catch (e) {
    console.warn("Clipboard speichern fehlgeschlagen:", e);
    return false;
  }
}

function loadClipboard() {
  try {
    const raw = localStorage.getItem(CLIPBOARD_KEY);
    if (!raw) return null;
    return JSON.parse(raw);
  } catch (e) {
    console.warn("Clipboard laden fehlgeschlagen:", e);
    return null;
  }
}

// ✅ Neu: Entry-Key-Varianten robust vereinheitlichen
function normalizeOneEntry(entry) {
  if (!entry || typeof entry !== "object") return null;

  // Person-ID (verschiedene Quellen)
  const personId =
    safeStr(entry.personId) ||
    safeStr(entry.person_id) ||
    safeStr(entry.personID) ||
    safeStr(entry.person);

  // Status (verschiedene Quellen)
  const status =
    safeStr(entry.status) ||
    safeStr(entry.status_code) ||
    safeStr(entry.statusCode);

  // Name optional (nur für UX)
  const personName =
    safeStr(entry.personName) ||
    safeStr(entry.name) ||
    safeStr(entry.full_name) ||
    safeStr(entry.fullName);

  const pricingSpecialStatusId =
    safeStr(entry.pricingSpecialStatusId) ||
    safeStr(entry.pricing_special_status_id) ||
    pricingSpecialStatusIdFromValue(status);

  if (!personId || !status) return null;

  return {
    personId,
    status,
    pricingSpecialStatusId,
    personName: personName || ""
  };
}

function normalizeEntryArray(payload) {
  if (!payload) return [];

  const arr = (
    Array.isArray(payload) ? payload :
    Array.isArray(payload.entries) ? payload.entries :
    Array.isArray(payload.items) ? payload.items :
    (payload.personId || payload.person_id || payload.status || payload.status_code) ? [payload] :
    []
  );

  const entries = arr.map(normalizeOneEntry);
  if (entries.some((entry) => !entry)) {
    alert("Person oder Status konnte nicht gelesen werden. Bitte Auswahl prüfen.");
    return [];
  }
  return entries;
}

// ---------------------------------------------------------------------------
// Clipboard: Person und Status aus dem Editor
// ---------------------------------------------------------------------------
function collectEntriesForClipboardFromEditor() {
  const entries = [];

  for (const row of qsa('tr.seat-row[data-seat]')) {
    const seat = safeInt(row.dataset.seat, 0);
    if (!seat) continue;

    const personId = safeStr(elPersonId(seat)?.value);
    const status = safeStr(elStatus(seat)?.value);
    const personName = safeStr(elPersonInput(seat)?.value);

    if (!personId || !status) continue;

    entries.push({
      personId,
      status,
      pricingSpecialStatusId: safeStr(elPricingSpecialStatusId(seat)?.value),
      personName
    });
  }

  return entries;
}

// Exporte für andere Skripte/Templates
window.getLoadEditorClipboardEntries = collectEntriesForClipboardFromEditor;

window.copyLoadEditorToClipboard = function copyLoadEditorToClipboard() {
  const entries = collectEntriesForClipboardFromEditor();
  if (!entries.length) {
    alert("Keine Einträge zum Kopieren vorhanden.");
    return false;
  }
  return saveClipboard({ v: 1, entries });
};

// ---------------------------------------------------------------------------
// 22) Paste / Drag Target: IMMER auf Standardsitze kürzen
// ---------------------------------------------------------------------------
function getStandardSeatRowsSorted() {
  const base = getBaseSeatCount();
  return qsa("tr.seat-row[data-seat]")
    .map((r) => safeInt(r.dataset.seat, 0))
    .filter((n) => Number.isFinite(n) && n > 0)
    .filter((n) => (base > 0 ? n <= base : true))
    .sort((a, b) => a - b);
}

function findFirstEditableFreeStandardSeat(seatRows) {
  for (const seat of seatRows) {
    const pid = safeStr(elPersonId(seat)?.value);
    const locked = !!elPersonInput(seat)?.disabled;
    if (!pid && !locked) return seat;
  }
  return seatRows[0] || 1;
}

async function setSeatFromEntry(seat, entry) {
  const input = elPersonInput(seat);
  if (input && input.disabled) return false;

  const pid = safeStr(entry?.personId);
  const status = safeStr(entry?.status);
  const specialId = safeStr(entry?.pricingSpecialStatusId);
  const specialStatus = specialId
    ? pricingSpecialStatusList.find((item) => String(item.id) === specialId)
    : null;
  const hsel = elHeight(seat);
  const sel = elStatus(seat);
  const hid = elPersonId(seat);
  const specialStatusId = elPricingSpecialStatusId(seat);
  const targetHeight = normalizeHeightValue(currentLoadHeight || elLoadHeight()?.value);

  if (!pid || !status) return false;
  if (!input || !hid || !sel || sel.disabled || !specialStatusId || !hsel || hsel.disabled || !targetHeight) return false;
  if (specialId && (!specialStatus || status !== pricingSpecialStatusValue(specialId))) return false;
  if (!specialId && pricingSpecialStatusIdFromValue(status)) return false;
  if (!specialId && !isOfficialStatusCode(status)) return false;

  // Person laden + Zulässigkeit prüfen (Enthaftung/Lehrerlizenz/Status)
  const p = await getPerson(pid);
  if (!p) return false;
  if (!specialId && !personAllowedForStatus(p, status)) return false;

  // Person setzen
  if (input) input.value = safeStr(p.name);
  hid.value = p.id;

  // Personwechsel -> Statusfilter neu
  hardResetSeatOnPersonChange(seat);
  await applyStatusFilterForSeat(seat);

  // Status setzen (wenn Option verfügbar)
  if (sel && !sel.disabled) {
    const exists = Array.from(sel.options).some((o) => o.value === status);
    if (!exists && status) {
      ensureStatusOption(sel, status, status);
    }
    sel.value = status || "";
    specialStatusId.value = specialStatus ? String(specialStatus.id) : "";
    populateStatusSelect(sel);

    // Statuswechsel -> Schirmmiete neu
    hardResetSeatOnStatusChange(seat);

    renderGearRentalUi(seat, { checked: false });

    sel.dataset.prevValue = safeStr(sel.value);
  }

  hsel.value = String(targetHeight);
  hsel.dataset.userModified = "";

  // UI-Validierung zurücksetzen
  try { window.markInvalid(input, false); } catch (_) {}
  clearFieldError(input);
  clearInvalidPersonForSeat(seat);

  // Ampel/Hint direkt aktualisieren
  await renderSeatValidityHints(seat);

  return true;
}

async function pasteEntriesSequentially(entries, startSeat = null) {
  const listRaw = (entries || []).filter(Boolean);
  if (!listRaw.length) return;

  const standardSeats = getStandardSeatRowsSorted();
  if (!standardSeats.length) return;

  // IMMER auf Standardsitze kürzen
  const list = listRaw.slice(0, standardSeats.length);

  let beginSeat = startSeat;
  if (beginSeat === null || beginSeat === undefined || !Number.isFinite(Number(beginSeat))) {
    beginSeat = findFirstEditableFreeStandardSeat(standardSeats);
  }

  let cursor = standardSeats.indexOf(Number(beginSeat));
  if (cursor < 0) cursor = 0;

  // Klare Kapazitaetspruefung: Keine Teil-Einfuegung, wenn Auswahl zu gross ist.
  const availableSeats = [];
  for (let i = cursor; i < standardSeats.length; i++) {
    const seat = standardSeats[i];
    const locked = !!elPersonInput(seat)?.disabled;
    const pid = safeStr(elPersonId(seat)?.value);
    if (!locked && !pid) availableSeats.push(seat);
  }

  if (listRaw.length > availableSeats.length) {
    const totalCapacity = getBaseSeatCount() || standardSeats.length;
    alert(
      `Zu viele Eintraege ausgewaehlt: ${listRaw.length}. ` +
      `Im Ziel-Load sind nur ${availableSeats.length} freie regulaere Sitze verfuegbar ` +
      `(Kapazitaet: ${totalCapacity}). Bitte Auswahl reduzieren oder Sitze freimachen.`
    );
    return;
  }

  let failedCount = 0;

  for (const entry of list) {
    // nächsten freien, nicht gesperrten Standardsitz suchen
    while (cursor < standardSeats.length) {
      const seat = standardSeats[cursor];
      const locked = !!elPersonInput(seat)?.disabled;
      const pid = safeStr(elPersonId(seat)?.value);
      if (!locked && !pid) break;
      cursor++;
    }
    if (cursor >= standardSeats.length) break;

    const seat = standardSeats[cursor];
    const ok = await setSeatFromEntry(seat, entry);
    if (!ok) {
      failedCount++;
      console.warn("Paste: konnte Eintrag nicht setzen:", entry);
    }
    cursor++;
  }

  if (failedCount > 0) {
    alert(`${failedCount} Eintrag/Einträge konnten nicht gesetzt werden (Person oder Status nicht zulässig, Sonderstatus inaktiv oder Sitz gesperrt). Bitte korrigieren.`);
  }

  // Nach Batch-Paste: Badges sauber nachziehen
  await renderAllSeatValidityHints();

  // ✅ zentraler Nachlauf: Payload/Warnungen/AutoHeight/Statusrefresh/Draft
          await afterSeatChange({ immediateStatusRefresh: true });
}

async function pasteClipboardIntoEditor() {
  const data = loadClipboard();
  const entries = normalizeEntryArray(data);

  if (!entries.length) {
    alert("Clipboard ist leer. Bitte zuerst in der Load-Liste/Detailansicht kopieren.");
    return;
  }

  await pasteEntriesSequentially(entries, null);
}

// ---------------------------------------------------------------------------
// 23) Drag&Drop: Drop-Ziele im Editor (+ Drag-Quelle + Ctrl+C/Ctrl+V)
// ---------------------------------------------------------------------------
function bindSeatDropTargets() {
  // Guard: doppelte Bindings vermeiden
  if (window.__manifestSeatDnDBound) return;
  window.__manifestSeatDnDBound = true;

  function seatFromEventTarget(target) {
    const el = target && target.closest ? target.closest("tr.seat-row[data-seat]") : null;
    return el ? safeInt(el.dataset.seat, 0) : 0;
  }

  function buildEntryFromSeat(seat) {
    const personId = safeStr(elPersonId(seat)?.value);
    const status = safeStr(elStatus(seat)?.value);
    if (!personId || !status) return null;

    return {
      personId,
      status,
      pricingSpecialStatusId: safeStr(elPricingSpecialStatusId(seat)?.value)
    };
  }

  function buildPayloadFromSeat(seat) {
    const entry = buildEntryFromSeat(seat);
    if (!entry) return null;
    return { v: 1, entries: [entry] };
  }

  function copySeatToClipboard(seat) {
    const payload = buildPayloadFromSeat(seat);
    if (!payload) return false;
    return saveClipboard(payload);
  }

  async function pasteClipboardToSeat(seat) {
    const data = loadClipboard();
    const entries = normalizeEntryArray(data);
    if (!entries.length) return;

    // pasteEntriesSequentially() enthält in deinem aufgeräumten BLOCK 22
    // bereits den zentralen Nachlauf (afterSeatChange). 
    await pasteEntriesSequentially(entries, seat);
  }

  // ---------------------------
  // A) Drag-Quelle im Editor
  // ---------------------------
  for (const row of qsa("tr.seat-row[data-seat]")) {
    const seat = safeInt(row.dataset.seat, 0);
    if (!seat) continue;

    if (row.dataset.dragSourceBound === "1") continue;
    row.dataset.dragSourceBound = "1";

    row.setAttribute("draggable", "true");

    row.addEventListener("dragstart", (ev) => {
      const s = safeInt(row.dataset.seat, 0);
      if (!s) return;

      const payload = buildPayloadFromSeat(s);
      if (!payload) {
        ev.preventDefault();
        return;
      }

      try {
        ev.dataTransfer.effectAllowed = "copy";
        const raw = JSON.stringify(payload);
        ev.dataTransfer.setData("application/json", raw);
        ev.dataTransfer.setData("text/plain", raw);
      } catch (_) {
        // ignore
      }
    });
  }

// ---------------------------
// B) Drop-Ziele im Editor (Mehrzeilen-Preview auf freie Sitze)
// ---------------------------
const rows = qsa(".seat-row");

// Preview-Helpers
function __clearDropPreview() {
  qsa(".seat-row.drag-over-ok, .seat-row.drag-over-warn, .seat-row.drag-over-limit")
    .forEach((r) => {
      r.classList.remove("drag-over-ok", "drag-over-warn", "drag-over-limit");
      try { r.removeAttribute("title"); } catch (_) {}
    });
}

function __getPreviewCountFromDataTransfer(dt) {
  // Default: 1 Zeile markieren
  let count = 1;
  if (!dt) return count;

  try {
    const raw = dt.getData("application/json") || dt.getData("text/plain") || "";
    if (!raw) return count;

    const payload = JSON.parse(raw);

    // Unterstützt:
    // - { entries:[...] } Paket
    // - { v:1, entries:[...] }
    // - Single (-> 1)
    if (Array.isArray(payload?.entries) && payload.entries.length) {
      count = payload.entries.length;
    }
  } catch (_) {
    // ignore -> count bleibt 1
  }

  // Sicherheitsgrenze (optional) – kann auch entfernt werden:
  count = Math.max(1, Math.min(12, count));
  return count;
}

function __isSeatFreeAndEditable(seatNo) {
  const input = elPersonInput(seatNo);
  const hid = elPersonId(seatNo);

  const locked = !!(input && input.disabled);
  const occupied = !!(hid && safeStr(hid.value));

  return !locked && !occupied;
}

/**
 * Markiert ab startSeat die nächsten freien/editierten Sitze.
 * Belegte / gesperrte Sitze werden übersprungen.
 */
function __applyDropPreviewFreeSeats(startSeat, count) {
  __clearDropPreview();

  const base = getBaseSeatCount();
  const maxSeat = Math.max(
    ...qsa("tr.seat-row[data-seat]").map(r => safeInt(r.dataset.seat, 0)),
    0
  );

  // Vorschau nur auf Standardsitze (bis base). Falls base==0, bis maxSeat.
  const upper = base > 0 ? Math.min(base, maxSeat) : maxSeat;

  let marked = 0;
  let available = 0;

  for (let s = startSeat; s <= upper; s++) {
    const r = qs(`tr.seat-row[data-seat="${s}"]`);
    if (!r) continue;
    if (r.hasAttribute("hidden") || r.style.display === "none") continue;
    if (__isSeatFreeAndEditable(s)) available++;
  }

  const enoughCapacity = available >= count;
  for (let s = startSeat; s <= upper && marked < count; s++) {
    const r = qs(`tr.seat-row[data-seat="${s}"]`);
    if (!r) continue;

    // Optional: versteckte Zeilen (Extrasitze) nicht markieren
    if (r.hasAttribute("hidden") || r.style.display === "none") continue;

    if (!__isSeatFreeAndEditable(s)) {
      // belegt/gesperrt -> überspringen
      continue;
    }

    r.classList.add(enoughCapacity ? "drag-over-ok" : "drag-over-warn");
    marked++;
  }

  return { marked, available, required: count, enoughCapacity };
}

rows.forEach((row) => {
  row.addEventListener("dragover", (ev) => {
    ev.preventDefault();
    try { ev.dataTransfer.dropEffect = "copy"; } catch (_) {}

    const seat = safeInt(row.dataset.seat, 0);
    if (!seat) return;

    const cnt = __getPreviewCountFromDataTransfer(ev.dataTransfer);
    const preview = __applyDropPreviewFreeSeats(seat, cnt);
    if (!preview) return;

    if (!preview.enoughCapacity) {
      row.classList.add("drag-over-limit");
      row.title = `Auswahl: ${preview.required}, freie Sitze ab hier: ${preview.available}`;
    }
  });

  // Kein sofortiges Clear bei dragleave (verhindert Flackern).
  // Preview wird beim nächsten dragover / drop / dragend entfernt.

  row.addEventListener("drop", async (ev) => {
    ev.preventDefault();
    __clearDropPreview();

    const seat = safeInt(row.dataset.seat, 0);
    if (!seat) return;

    const input = elPersonInput(seat);
    if (input && input.disabled) {
      alert("Dieser Sitz ist gesperrt und kann nicht geändert werden.");
      return;
    }

    let payload = null;
    try {
      const raw =
        ev.dataTransfer.getData("application/json") ||
        ev.dataTransfer.getData("text/plain");
      if (raw) payload = JSON.parse(raw);
    } catch (_) {
      payload = null;
    }

    const entries = normalizeEntryArray(payload);
    if (!entries.length) return;

    // Multi/Paket-Drop -> pasteEntriesSequentially nutzt freie Sitze (durch Cursor-Logik)
    // Hinweis: pasteEntriesSequentially startet bei "seat", überspringt aber dort keine belegten Sitze.
    // Wenn du auch beim Drop selbst belegte Sitze überspringen willst, sag Bescheid,
    // dann passen wir den Start-Seat an (erst freien Sitz suchen).
    if (entries.length > 1 || (payload && Array.isArray(payload.entries))) {
      const base = getBaseSeatCount();
      const start = (base && seat > base) ? null : seat;
      await pasteEntriesSequentially(entries, start);
      return;
    }

    // Single-Drop
    const single = entries[0];
    const ok = await setSeatFromEntry(seat, single);
    if (!ok) {
      alert("Eintrag konnte nicht gesetzt werden (Person oder Status nicht zulässig, Sonderstatus inaktiv oder Sitz gesperrt).");
      return;
    }

    await afterSeatChange();
  });
});

// Wenn Drag irgendwo endet (außerhalb Drop), Preview entfernen
document.addEventListener("dragend", () => __clearDropPreview(), true);
document.addEventListener("drop", () => __clearDropPreview(), true);


  // ---------------------------
  // C) Ctrl+C / Ctrl+V im Editor (Seat-basiert)
  // ---------------------------
  document.addEventListener("keydown", async (ev) => {
    const key = String(ev.key || "").toLowerCase();
    const isCopy = (key === "c" && (ev.ctrlKey || ev.metaKey));
    const isPaste = (key === "v" && (ev.ctrlKey || ev.metaKey));
    if (!isCopy && !isPaste) return;

    const seat = seatFromEventTarget(ev.target);
    if (!seat) return;

    // Nur wenn Fokus im Editor ist
    const table = document.getElementById("load-editor-table");
    if (table && !table.contains(ev.target)) return;

    if (isCopy) {
      const ok = copySeatToClipboard(seat);
      if (ok) ev.preventDefault();
      return;
    }

    if (isPaste) {
      ev.preventDefault();
      await pasteClipboardToSeat(seat);
      // Kein zusätzlicher afterSeatChange nötig:
      // pasteEntriesSequentially() enthält ihn bereits (BLOCK 22). 
    }
  }, true);
}


  function getAircraftHeightConfig(aircraftSelect) {
    try {
      const options = JSON.parse(aircraftSelect?.dataset.heightOptions || "{}");
      return options[safeStr(aircraftSelect?.value)] || null;
    } catch (_) {
      return null;
    }
  }

  function rebuildHeightSelectOptions(select, offeredHeights) {
    if (!select) return;
    const current = safeStr(select.value);
    const heights = new Set(
      (Array.isArray(offeredHeights) ? offeredHeights : [])
        .map((value) => safeInt(value, 0))
        .filter((value) => VALID_HEIGHTS.has(value))
    );

    select.innerHTML = "";
    Array.from(heights).sort((a, b) => b - a).forEach((height) => {
      const option = document.createElement("option");
      option.value = String(height);
      option.textContent = `${height} m`;
      select.appendChild(option);
    });
    if (current && Array.from(select.options).some((option) => option.value === current)) {
      select.value = current;
    }
  }

  function applyAircraftHeightChange(aircraftSelect) {
    const config = getAircraftHeightConfig(aircraftSelect);
    if (!config) return;
    const offered = Array.isArray(config.offered_heights) ? config.offered_heights : [];
    const defaultHeight = safeInt(config.default_height, 0);
    const offeredSet = new Set(
      offered.map((value) => safeInt(value, 0)).filter((value) => VALID_HEIGHTS.has(value))
    );
    if (!offeredSet.size || !offeredSet.has(defaultHeight)) return;

    const corrections = [];
    qsa("select.seat-height").forEach((select) => {
      const seat = seatFromId(select.id, "height_m");
      const pid = safeStr(elPersonId(seat)?.value);
      const oldHeight = safeInt(select.value, 0);
      if (seat && pid && oldHeight && !offeredSet.has(oldHeight)) {
        corrections.push({ select, seat, oldHeight });
      }
    });

    if (corrections.length) {
      const details = corrections
        .map((item) => `Sitz ${item.seat}: ${item.oldHeight} m → ${defaultHeight} m`)
        .join("\n");
      alert(
        "Für das ausgewählte Flugzeug nicht freigegebene Sitzhöhen werden angepasst:\n" +
        details
      );
    }

    rebuildHeightSelectOptions(elLoadHeight(), offered);
    qsa("select.seat-height").forEach((select) => {
      rebuildHeightSelectOptions(select, offered);
    });
    corrections.forEach((item) => {
      item.select.value = String(defaultHeight);
    });

    const editorConfig = document.getElementById("load-editor-config");
    if (editorConfig) {
      editorConfig.setAttribute("data-aircraft-heights", offered.join(","));
    }
    Object.keys(seatHeightListCache).forEach((key) => {
      delete seatHeightListCache[key];
    });

    // Die vorhandene Funktion meldet notwendige Sitzhöhenkorrekturen ausdrücklich.
    setLoadHeightValue(defaultHeight, {
      fromAuto: false,
      preserveOccupiedHeights: true,
    });

    // Kein globaler Filter-Refresh: dieser könnte bestehende Sitzhöhen still ersetzen.
    const hint = qs("#aircraft-height-change-hint");
    if (hint) hint.hidden = false;
  }

  // ---------------------------------------------------------------------------
  // 24) Aircraft-Wechsel: KEINE Extrasitze automatisch anzeigen
  // ---------------------------------------------------------------------------
  function bindAircraftSeatVisibility() {
    if (__aircraftVisibilityBound) return;
    __aircraftVisibilityBound = true;

    const aircraftSelect = qs('select[name="aircraft_id"]');
    if (!aircraftSelect) return;

    function parseSeatsFromOptionText(txt) {
      const m = String(txt || "").match(/\((\d+)\s*Sitze\)/i);
      return m ? safeInt(m[1], 0) : null;
    }

    function updateVisibility() {
      const opt = aircraftSelect.options[aircraftSelect.selectedIndex];
      const baseSeats = parseSeatsFromOptionText(opt ? opt.textContent : "");
      if (!baseSeats) return;

      const extraUi = syncExtraSeatsUiCount(baseSeats);
      const maxExtra = MAX_EXTRA_SEATS_PER_LOAD;

      const maxRendered = Math.max(...qsa('tr.seat-row[data-seat]').map((r) => safeInt(r.dataset.seat, 0)), 0);
      for (let s = 1; s <= maxRendered; s++) {
        const row = qs(`tr.seat-row[data-seat="${s}"]`);
        if (!row) continue;

        const isExtra = s > baseSeats && s <= baseSeats + maxExtra;
        if (!isExtra) {
          row.style.display = (s <= baseSeats) ? "" : "none";
          row.classList.remove("extra-seat");
          row.removeAttribute("hidden");
          continue;
        }

        const shouldShow = isSeatRowOccupied(s) || (s <= baseSeats + extraUi);
        row.classList.add("extra-seat");
        if (shouldShow) {
          row.style.display = "";
          row.removeAttribute("hidden");
        } else {
          row.style.display = "none";
          row.setAttribute("hidden", "hidden");
        }
      }
      updateExtraSeatButtonState(baseSeats);
      updateLiveLogic();
    }

    aircraftSelect.dataset.previousAircraftId = safeStr(aircraftSelect.value);
    aircraftSelect.addEventListener("change", async (ev) => {
      const previousAircraftId = safeStr(aircraftSelect.dataset.previousAircraftId);
      const currentAircraftId = safeStr(aircraftSelect.value);
      aircraftSelect.dataset.previousAircraftId = currentAircraftId;

      updateVisibility();
      if (ev.isTrusted && previousAircraftId !== currentAircraftId) {
        applyAircraftHeightChange(aircraftSelect);
      }
      await updatePayloadSum();
      updateLiveLogic();
      scheduleDraftSave();
    });

    updateVisibility();
  }

  // ---------------------------------------------------------------------------
  // 25) Live Update
  // ---------------------------------------------------------------------------
  function updateLiveLogic() {
    updateRuleValidationDirty();
    const entries = collectEntriesFromDom();
    applySeatBlockHighlights(entries);
    computeInstructionTwoTeacherWarning(entries);
    applyHeightRowHighlight(entries);
    applyDuplicatePersonHighlights();
    renderEditorFeedback(entries);
    scheduleRuleValidation(entries);
  }


// ---------------------------------------------------------------------------
// 26) Draft Save/Restore
// - erweitert um gear_rental
// - Restore ist eine "Reset/Rewrite"-Stelle: daher nach Restore Ampel/Hint neu rendern
// ---------------------------------------------------------------------------
function collectDraftSnapshot() {
  const loadId = getLoadIdFromFormAction();
  const form = getSaveForm();
  if (!loadId || !form) return null;

  const airfieldId = safeStr(qs('select[name="airfield_id"]')?.value);
  const aircraftId = safeStr(qs('select[name="aircraft_id"]')?.value);
  const actualDate = safeStr(qs('input[name="actual_date"]')?.value);
  const actualTime = safeStr(qs('input[name="actual_time_hm"]')?.value);
  const loadHeight = safeStr(elLoadHeight()?.value);

  const seats = [];
  for (const row of qsa('tr.seat-row[data-seat]')) {
    const seat = safeInt(row.dataset.seat, 0);
    if (!seat) continue;

    const pid = safeStr(elPersonId(seat)?.value);
    const pname = safeStr(elPersonInput(seat)?.value);
    const st = safeStr(elStatus(seat)?.value);
    const h = safeStr(elHeight(seat)?.value);
    const userMod = safeStr(elHeight(seat)?.dataset.userModified);

    // gear_rental (wenn Checkbox existiert)
    let gearRental = false;
    const cbName = getGearRentalInputName(seat);
    const cb = qs(`input[type="checkbox"][name="${CSS.escape(cbName)}"]`);
    if (cb) gearRental = !!cb.checked;

    seats.push({
      seat,
      personId: pid,
      personName: pname,
      status: st,
      pricingSpecialStatusId: safeStr(elPricingSpecialStatusId(seat)?.value),
      height: h,
      userModified: userMod,
      gearRental: gearRental ? "1" : "0",
    });
  }

  return {
    v: 1,
    loadId,
    loadCreatedAt: loadCreatedAtIdentity(),
    savedAt: nowMs(),
    airfieldId,
    aircraftId,
    actualDate,
    actualTime,
    loadHeight,
    extraSeatsUi: String(getExtraSeatsUiCount()),
    seats
  };
}

function saveDraftNow() {
  const loadId = getLoadIdFromFormAction();
  if (!loadId) return;
  const snap = collectDraftSnapshot();
  if (!snap) return;
  try {
    localStorage.setItem(draftKey(loadId), JSON.stringify(snap));
  } catch (e) {
    console.warn("Draft speichern fehlgeschlagen:", e);
  }
}

function scheduleDraftSave() {
  const loadId = getLoadIdFromFormAction();
  if (!loadId) return;
  if (__draftSaveTimer) window.clearTimeout(__draftSaveTimer);
  __draftSaveTimer = window.setTimeout(() => {
    __draftSaveTimer = null;
    saveDraftNow();
  }, DRAFT_SAVE_DEBOUNCE_MS);
}

function draftBelongsToCurrentLoad(loadId, draftObj) {
  const currentLoadId = getLoadIdFromFormAction();
  if (!currentLoadId || safeStr(currentLoadId) !== safeStr(loadId)) return false;
  if (!draftObj || safeStr(draftObj.loadId) !== safeStr(loadId)) return false;
  const identity = loadCreatedAtIdentity();
  const createdAt = loadCreatedAtMs();
  if (!identity || createdAt === null) return false;

  const draftIdentity = safeStr(draftObj.loadCreatedAt);
  if (draftIdentity) return draftIdentity === identity;

  // Legacy-Drafts besitzen keine Erstellungsidentität. Sie sind nur dann
  // zulässig, wenn ihr Zeitstempel eindeutig nach Entstehung dieses Loads liegt.
  const savedAt = Number(draftObj.savedAt);
  return Number.isFinite(savedAt) && savedAt > 0 &&
    savedAt >= createdAt && savedAt <= nowMs();
}

function loadDraft(loadId) {
  try {
    const raw = localStorage.getItem(draftKey(loadId));
    if (!raw) return null;
    const obj = JSON.parse(raw);
    return draftBelongsToCurrentLoad(loadId, obj) ? obj : null;
  } catch (_) {
    return null;
  }
}

function draftComparable(obj) {
  if (!obj) return null;
  const seats = (Array.isArray(obj.seats) ? obj.seats : [])
    .map((entry) => ({
      seat: safeInt(entry.seat, 0),
      personId: safeStr(entry.personId),
      status: safeStr(entry.status),
      height: safeStr(entry.height),
      pricingSpecialStatusId: safeStr(entry.pricingSpecialStatusId),
      gearRental: safeStr(entry.gearRental),
    }))
    .sort((a, b) => a.seat - b.seat);
  return {
    airfieldId: safeStr(obj.airfieldId),
    aircraftId: safeStr(obj.aircraftId),
    actualDate: safeStr(obj.actualDate),
    actualTime: safeStr(obj.actualTime),
    loadHeight: safeStr(obj.loadHeight),
    extraSeatsUi: safeStr(obj.extraSeatsUi),
    seats,
  };
}

function draftsEquivalent(a, b) {
  const ca = draftComparable(a);
  const cb = draftComparable(b);
  if (!ca || !cb) return false;
  return JSON.stringify(ca) === JSON.stringify(cb);
}

// Vollständiger Formularvergleich für den Abschluss. Die vorhandene
// Draft-Serialisierung bleibt davon unverändert und wird weiter verwendet.
function collectSaveStateSnapshot() {
  const form = getSaveForm();
  if (!form || !getLoadIdFromFormAction()) return null;
  let formData;
  __readingSaveState = true;
  try {
    formData = new FormData(form);
  } finally {
    __readingSaveState = false;
  }
  const entries = Array.from(formData.entries())
    .filter(([name]) => !SAVE_STATE_IGNORED_FIELDS.has(name))
    .map(([name, value]) => [name, typeof value === "string" ? value : ""])
    .sort((a, b) => a[0].localeCompare(b[0]) || a[1].localeCompare(b[1]));
  return JSON.stringify(entries);
}

function isLoadEditorDirty() {
  const loadId = getLoadIdFromFormAction();
  if (!loadId) return false;
  try {
    if (hasSavePending(loadId)) return true;
    const current = collectSaveStateSnapshot();
    return Boolean(
      current && __saveStateBaseline && current !== __saveStateBaseline
    );
  } catch (err) {
    // Im Zweifel keinen Abschluss mit unbekanntem Formularzustand zulassen.
    console.error("[load_editor] Save-State konnte nicht gelesen werden", err);
    return true;
  }
}

function guardLoadCompletionOpen() {
  if (!isLoadEditorDirty()) return true;
  window.alert(COMPLETION_DIRTY_MESSAGE);
  return false;
}
window.guardLoadCompletionOpen = guardLoadCompletionOpen;

function bindSaveStateTracking(form) {
  if (form && form.dataset.saveStateTrackingBound !== "1") {
    form.dataset.saveStateTrackingBound = "1";
    // formdata läuft nur bei einem tatsächlich abgesendeten Formular, auch
    // nach requestSubmit() aus den vorhandenen AFF-/Kursbestätigungen.
    form.addEventListener("formdata", () => {
      if (__readingSaveState) return;
      const loadId = getLoadIdFromFormAction();
      if (loadId) setSavePending(loadId);
    });
  }

  const completeForm = qs("#load-complete-form");
  if (!completeForm || completeForm.dataset.completionGuardBound === "1") return;
  completeForm.dataset.completionGuardBound = "1";
  completeForm.addEventListener("submit", (ev) => {
    if (isLoadEditorDirty()) {
      ev.preventDefault();
      window.alert(COMPLETION_DIRTY_MESSAGE);
      return;
    }
    const checkbox = qs(".complete-confirm-checkbox", completeForm);
    if (checkbox && !checkbox.checked) ev.preventDefault();
  }, { capture: true });
}

function discardDraft(loadId) {
  try { localStorage.removeItem(draftKey(loadId)); } catch (_) {}
  clearLastSubmit(loadId);
  removeDraftBar();
}

function ensureDraftBar(loadId, draftObj) {
  // nutzt vorhandene Validation-Styles (Draftbar CSS ist dort drin)
  ensureValidationStyles();
  const container = qs(".container") || qs(".container-fluid") || document.body;
  if (!container) return;
  if (qs("#load-editor-draftbar")) return;

  const bar = document.createElement("div");
  bar.id = "load-editor-draftbar";
  bar.className = "load-editor-draftbar";

  const dt = draftObj?.savedAt ? new Date(draftObj.savedAt) : null;
  const timeStr = dt ? dt.toLocaleString() : "unbekannt";

  bar.innerHTML = `
    <div class="msg"><strong>Entwurf gefunden.</strong> Zuletzt gespeichert: ${timeStr}</div>
    <div class="btns">
      <button type="button" class="btn btn-sm btn-outline-primary" id="draft-restore-btn">Wiederherstellen</button>
      <button type="button" class="btn btn-sm btn-outline-secondary" id="draft-discard-btn">Verwerfen</button>
    </div>
  `;
  container.prepend(bar);

  qs("#draft-restore-btn")?.addEventListener("click", async () => {
    await restoreDraft(loadId, draftObj);
  });

  qs("#draft-discard-btn")?.addEventListener("click", () => {
    if (confirm("Entwurf wirklich verwerfen?")) {
      clearSavePending(loadId);
      discardDraft(loadId);
    }
  });
}

function removeDraftBar() {
  const bar = qs("#load-editor-draftbar");
  if (bar) bar.remove();
}

function parseDraftGearRental(val) {
  const s = safeStr(val).toLowerCase();
  return s === "1" || s === "true" || s === "on" || s === "ja" || s === "yes";
}

async function restoreDraft(loadId, draftObj) {
  // Auch der manuelle Restore-Pfad darf keine fremde Load-Identität übernehmen.
  if (!draftBelongsToCurrentLoad(loadId, draftObj)) return;

  // Grunddaten
  if (draftObj.airfieldId) {
    const s = qs('select[name="airfield_id"]');
    if (s) s.value = draftObj.airfieldId;
  }
  if (draftObj.aircraftId) {
    const s = qs('select[name="aircraft_id"]');
    if (s) s.value = draftObj.aircraftId;
  }
  if (draftObj.actualDate != null) {
    const i = qs('input[name="actual_date"]');
    if (i) i.value = draftObj.actualDate;
  }
  if (draftObj.actualTime != null) {
    const i = qs('input[name="actual_time_hm"]');
    if (i) i.value = draftObj.actualTime;
  }

  // Extrasitze UI
  if (draftObj.extraSeatsUi != null) {
    setExtraSeatsUiCount(draftObj.extraSeatsUi);
  }

  // Load-Höhe vorbereiten, aber noch keine Auto-Anpassung auslösen:
  // Zuerst werden die Sitzhöhen aus dem Entwurf gesetzt, danach wird
  // einmalig geklammert (mit Warnung bei notwendiger Reduktion).
  const draftLoadHeight = normalizeHeightValue(draftObj.loadHeight);
  const loadHeightSelect = elLoadHeight();
  if (draftLoadHeight && loadHeightSelect) {
    loadHeightSelect.value = String(draftLoadHeight);
    currentLoadHeight = draftLoadHeight;
  }

  // Sitze anwenden
  const seats = Array.isArray(draftObj.seats) ? draftObj.seats : [];
  for (const e of seats) {
    const seat = safeInt(e.seat, 0);
    if (!seat) continue;

    const inp = elPersonInput(seat);
    const hid = elPersonId(seat);
    const stSel = elStatus(seat);
    const hSel = elHeight(seat);

    if (inp && !inp.disabled) inp.value = safeStr(e.personName);
    if (hid) hid.value = safeStr(e.personId);

    // invalid-person sofort neu bewerten
    evalInvalidPersonForSeat(seat);

    if (hSel && !hSel.disabled) {
      if (e.height) hSel.value = String(e.height);
      if (e.userModified) hSel.dataset.userModified = String(e.userModified);
    }

    // Personwechsel: Statusfilter neu (aber Draft soll Status wiederherstellen)
    hardResetSeatOnPersonChange(seat);
    await applyStatusFilterForSeat(seat);

    if (stSel && !stSel.disabled) {
      const want = safeStr(e.status);
      const exists = Array.from(stSel.options).some(o => o.value === want);
      stSel.value = exists ? want : "";
      const specialStatusId = elPricingSpecialStatusId(seat);
      if (specialStatusId) {
        specialStatusId.value = safeStr(e.pricingSpecialStatusId);
      }
      populateStatusSelect(stSel);
      stSel.dataset.prevValue = safeStr(stSel.value);
    }

    // gear_rental erst nach Status setzen
    hardResetSeatOnStatusChange(seat);
    const wantGear = parseDraftGearRental(e.gearRental);
    renderGearRentalUi(seat, { checked: wantGear });
  }

  // Nach allen Sitzwerten einmalig die zwingende Höhenreduktion anwenden.
  if (currentLoadHeight) {
    applyLoadHeightToSeatDefaults(currentLoadHeight, currentLoadHeight, {
      fromAuto: false,
    });
  }

  // Sichtbarkeit & Recalc
  qs('select[name="aircraft_id"]')?.dispatchEvent(new Event("change", { bubbles: true }));
  await updatePayloadSum();
  updateLiveLogic();

  // ✅ NEU: nach Restore Ampel/Hint für alle Sitze neu rendern
  await renderAllSeatValidityHints();

  autoAdjustLoadHeightToOccupiedMax({ force: false });

  removeDraftBar();
  clearLastSubmit(loadId);
  scheduleDraftSave();
}

async function maybeAutoRestoreDraft() {
  const loadId = getLoadIdFromFormAction();
  if (!loadId) return;

  // Nach erfolgreichem Speichern ist der Serverzustand maßgeblich; vorhandene
  // ältere Autosave-Daten dürfen ihn nicht überschreiben.
  const savedFlash = qsa(".alert-success").some(
    (el) => safeStr(el.textContent).includes("Load gespeichert")
  );
  if (savedFlash) {
    clearSavePending(loadId);
    discardDraft(loadId);
    return;
  }

  const draftObj = loadDraft(loadId);
  if (!draftObj) return;

  // Entwurf entspricht exakt dem zuletzt vom Server gelieferten Zustand:
  // keine ungespeicherten Änderungen -> verwerfen, keine Bar nötig.
  if (__serverDraftBaseline && draftsEquivalent(draftObj, __serverDraftBaseline)) {
    discardDraft(loadId);
    return;
  }

  ensureDraftBar(loadId, draftObj);

  // Nach einem Submit nie automatisch wiederherstellen: Der Serverzustand
  // (gespeichert oder abgelehnt) ist maßgeblich. Der Entwurf bleibt über die
  // Leiste manuell wiederherstellbar.
  if (getLastSubmitMs(loadId)) {
    return;
  }

  // Nur junge, tatsächlich ungespeicherte Entwürfe automatisch anwenden.
  const savedAt = Number(draftObj.savedAt || 0);
  const age = savedAt ? (nowMs() - savedAt) : Number.POSITIVE_INFINITY;
  if (age <= AUTO_RESTORE_WINDOW_MS) {
    await restoreDraft(loadId, draftObj);
  }
}


// ---------------------------------------------------------------------------
// 27) Init
// ---------------------------------------------------------------------------
async function initEditor() {
  __pageLoadedAt = nowMs();
  const form = getSaveForm();
  if (form) {
    form.addEventListener("input", updateRuleValidationDirty, true);
    form.addEventListener("change", updateRuleValidationDirty, true);
  }
  await loadStatusList();
  await loadPricingSpecialStatusList();
  bindExtraSeatButton();

  // ----------------------------
  // Load-Höhe
  // ----------------------------
  const loadHeightSelect = elLoadHeight();
  if (loadHeightSelect) {
    const parsed = normalizeHeightValue(loadHeightSelect.value);
    currentLoadHeight = parsed || null;

    loadHeightSelect.addEventListener("change", () => {
      const newH = normalizeHeightValue(loadHeightSelect.value);
      const oldH = currentLoadHeight;
      currentLoadHeight = newH || null;

      applyLoadHeightToSeatDefaults(oldH, currentLoadHeight, { fromAuto: false });
      updateLiveLogic();
      scheduleDraftSave();
    });
  }

  // ----------------------------
  // Status-Selects initialisieren
  // ----------------------------
  qsa(".status-select").forEach((select) => {
    populateStatusSelect(select);

    const match = String(select.id || "").match(/seat_(\d+)_status_code/);
    const seat = match ? safeInt(match[1], 0) : 0;

    if (seat) {
      select.dataset.prevValue = safeStr(select.value);
      applyStatusFilterForSeat(seat).catch(() => {});
      // Umkehrrichtung beim Laden: Höhen-Dropdown auf den gespeicherten Status beschränken.
      applyHeightFilterForSeat(seat).catch(() => {});
      renderGearRentalUi(seat);
      syncAffRepeatUi(seat, true).catch(() => {});
    }

    select.addEventListener("change", async () => {
      const match2 = String(select.id || "").match(/seat_(\d+)_status_code/);
      const seat2 = match2 ? safeInt(match2[1], 0) : 0;
      if (!seat2) return;

      clearFieldError(select);
      select.dataset.userSelected = "1";
      select.dataset.initialApplied = "1";
      try { delete select.dataset.initial; } catch (_) {}

      const pid = safeStr(elPersonId(seat2)?.value);
      const newVal = safeStr(select.value);
      const previousValue = safeStr(select.dataset.prevValue);
      await syncAffRepeatUi(seat2, previousValue === newVal);
      const specialStatusIdInput = elPricingSpecialStatusId(seat2);
      const previousSpecialStatusId = safeStr(specialStatusIdInput?.value);
      const selectedOption = select.options[select.selectedIndex];
      const selectedSpecialStatusId = safeStr(
        selectedOption?.dataset.pricingSpecialStatusId
      );

      if (selectedSpecialStatusId) {
        if (!setPricingSpecialStatusSelection(select, selectedSpecialStatusId)) {
          select.value = previousValue;
          if (previousSpecialStatusId) {
            setPricingSpecialStatusSelection(select, previousSpecialStatusId);
          }
          return;
        }
        select.dataset.prevValue = newVal;
        hardResetSeatOnStatusChange(seat2);
        await afterSeatChange({ immediateStatusRefresh: true });
        return;
      }

      if (specialStatusIdInput) specialStatusIdInput.value = "";

      hardResetSeatOnStatusChange(seat2);

      // Status muss zur Person passen (Frontend-UX)
      if (pid) {
        const p = await getPerson(pid);
        if (p) {
          // Höhe nur einbeziehen, wenn sie bewusst gewählt wurde (sonst blockiert
          // die Default-Höhe die Auswahl von Status für andere Höhen).
          const hselChk = elHeight(seat2);
          const heightChosenChk = !!(hselChk && hselChk.dataset.userModified === "1");
          const seatStatusList = await loadSeatStatusList(
            seat2, pid, p, heightChosenChk ? safeStr(hselChk?.value) : ""
          );
          const allowed = allowedStatusesForPerson(
            p,
            seatStatusList.length ? seatStatusList : statusList
          );
          if (newVal && !allowed.includes(newVal)) {
            select.value = previousValue;
            if (previousSpecialStatusId) {
              setPricingSpecialStatusSelection(select, previousSpecialStatusId);
            }
            alert("Status passt nicht zur Person.");
            renderGearRentalUi(seat2);
            return;
          }
        }
      }

      select.dataset.prevValue = safeStr(select.value);
      maybeTriggerFillHintFromStatus(select);
      renderGearRentalUi(seat2);

      await renderSeatValidityHints(seat2);

      // ✅ zentraler Nachlauf: Payload/Warnungen/AutoHeight/Statusrefresh/Draft
      await afterSeatChange({ immediateStatusRefresh: true });
    });
  });

  // ----------------------------
  // Person Inputs
  // ----------------------------
  qsa(".person-input").forEach((input) => {
    const seat = safeInt(input.dataset.seat, 0);
    if (seat) input.setAttribute("name", `seat_${seat}_person_name`);

    window.bindAutocomplete(input, seat);

    input.addEventListener("input", () => {
      evalInvalidPersonForSeat(seat);
      updateLiveLogic();
      scheduleDraftSave();
    }, true);

    input.addEventListener("change", () => {
      evalInvalidPersonForSeat(seat);
      updateLiveLogic();
      scheduleDraftSave();
    }, true);

    evalInvalidPersonForSeat(seat);
  });

  // Clear (X) Buttons
  qsa(".clear-seat").forEach((btn) => {
    window.bindClearButton(btn, btn.dataset.seat);
  });

  // Sitz-Höhen
  qsa(".seat-height").forEach((sel) => {
    sel.addEventListener("change", () => {
      sel.dataset.userModified = "1";
      enforceSeatHeightNotAboveLoad(sel);
      updateLiveLogic();
      autoAdjustLoadHeightToOccupiedMax({ force: false });
      scheduleDraftSave();
      // Statusauswahl für diese Höhe neu filtern (Preismatrix: zulässige Status).
      // Silent, damit ein bereits gespeicherter Status nicht verworfen wird.
      try {
        const seat = sel.closest(".seat-row")?.dataset?.seat;
        if (seat) {
          const trainingContext = captureTrainingPreselectionContext(seat);
          const prevSilent = window.__manifestSilentStatusRefresh;
          window.__manifestSilentStatusRefresh = true;
          Promise.resolve(applyStatusFilterForSeat(seat, trainingContext))
            .then(() => {
              if (
                trainingContext?.handled &&
                trainingContextIsCurrent(trainingContext) &&
                elStatus(seat)?.dataset.autoSelected === "1"
              ) {
                updateLiveLogic();
              }
              if (
                trainingContext?.handled &&
                trainingSeatEligibleForPreference(trainingContext) &&
                trainingContextIsCurrent(trainingContext)
              ) {
                scheduleDraftSave();
              }
            })
            .catch(() => {})
            .finally(() => { window.__manifestSilentStatusRefresh = prevSilent; });
        }
      } catch (_) {}
    });
  });

  // Guards & Styles
  window.bindSubmitGuard();
  window.bindAffRepeatConfirm();
  window.ensureAutocompleteScrollbarStyles();
  bindPayloadRefresh();

  // Clipboard: Paste
  const pasteBtn = qs("#paste_from_clipboard");
  if (pasteBtn) {
    pasteBtn.addEventListener("click", async () => {
      await pasteClipboardIntoEditor();
      await afterSeatChange();
    });
  }

  // Clipboard: Clear
  const clearBtn = qs("#clear_clipboard");
  if (clearBtn) {
    clearBtn.addEventListener("click", () => {
      try { localStorage.removeItem(CLIPBOARD_KEY); } catch (_) {}
      alert("Clipboard geleert.");
    });
  }

  // Copy / Drag&Drop aktivieren
  bindSeatDropTargets();

  // Aircraft seat visibility
  bindAircraftSeatVisibility();

  // Draft Auto-Restore (vor Initial-Recalc!)
  __ruleValidationBaseline = getRuleValidationSnapshot();
  if (__serverDraftBaseline === null) {
    __serverDraftBaseline = collectDraftSnapshot();
  }
  const saveStateBeforeDraftRestore = collectSaveStateSnapshot();
  await maybeAutoRestoreDraft();
  const draftChangedForm = saveStateBeforeDraftRestore !== collectSaveStateSnapshot();

  // Initial clamp + Recalc
  if (currentLoadHeight) {
    applyLoadHeightToSeatDefaults(currentLoadHeight, currentLoadHeight, { fromAuto: true });
  }

  // Initialer Recalc (einmal sauber)
  await updatePayloadSum();
  updateLiveLogic();
  await renderAllSeatValidityHints();
  autoAdjustLoadHeightToOccupiedMax({ force: false });

  // Ohne Restore gilt der normalisierte Serverzustand als sauber. Nach einem
  // Restore bleibt der Zustand vor der Übernahme die Vergleichsbasis.
  __saveStateBaseline = draftChangedForm
    ? saveStateBeforeDraftRestore
    : collectSaveStateSnapshot();
  bindSaveStateTracking(form);

  if (form) {
    form.addEventListener("input", () => scheduleDraftSave(), true);
    form.addEventListener("change", () => scheduleDraftSave(), true);
  }
}

  // ---------------------------------------------------------------------------
  // 28) Split-View / Re-Init Support (robust)
  // ---------------------------------------------------------------------------
  let __editorInitPromise = null;

  function initEditorOnce() {
    if (__editorInitPromise) return __editorInitPromise;

    const hasEditorTable = document.getElementById("load-editor-table");
    const hasSaveForm = document.getElementById("load-save-form");
    if (!hasEditorTable && !hasSaveForm) {
      return Promise.resolve();
    }

    __editorInitPromise = Promise.resolve()
      .then(() => initEditor())
      .catch((err) => {
        __editorInitPromise = null;
        console.error("[load_editor] initEditor failed:", err);
        throw err;
      });

    return __editorInitPromise;
  }

  window.initLoadEditor = initEditorOnce;

  document.addEventListener("DOMContentLoaded", () => {
    initEditorOnce();
  });

  if (document.readyState !== "loading") {
    initEditorOnce();
  }

})();
// === MANIFEST FILE END: app/static/load/load_editor.js ===
// EOF