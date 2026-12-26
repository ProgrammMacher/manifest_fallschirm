(async () => {
  const deadline = Date.now() + 10000;
  while (!window.__phase8 && Date.now() < deadline) {
    await new Promise((resolve) => setTimeout(resolve, 10));
  }
  if (!window.__phase8) throw new Error("Phase-8 hook did not load");
  const api = window.__phase8;
  // Ausschließlich künstliche IDs ohne Bezug zu Entwicklungs- oder Betriebsdaten.
  const TEST_PERSON_ID = 900001;
  const TEST_LOAD_ID = "900002";
  const TEST_PRICING_MODEL_ID = "900003";
  const TEST_OTHER_PRICING_MODEL_ID = "900004";
  const results = {};
  const $ = (id) => document.getElementById(id);
  const tick = () => new Promise((resolve) => setTimeout(resolve, 0));
  const response = (data) => ({ ok: true, json: async () => data });
  const statuses = [
    { code: "Schüler", label: "Schüler", sort_order: 30 },
    { code: "Schueler-Aff-1", label: "Schueler-Aff-1", sort_order: 100 },
    { code: "Schueler-Aff-2", label: "Schueler-Aff-2", sort_order: 100 },
    { code: "Schüler GK 6", label: "Schüler GK 6", sort_order: 33 },
    { code: "Schüler Ek 2", label: "Schüler Ek 2", sort_order: 32 },
  ];
  const person = (extra = {}) => ({
    id: TEST_PERSON_ID, name: "Test Person", deleted_at: null,
    is_student: true, is_aff_student: true,
    is_teacher: false, is_aff_teacher: false,
    is_tandem_guest: false, is_tandemmaster: false, is_video: false,
    is_member: false, is_partner_verein: false,
    liability_waiver_valid: true, teacher_license_valid: true,
    ...extra,
  });

  function setOptions(select, items = statuses) {
    select.innerHTML = "";
    const placeholder = document.createElement("option");
    placeholder.value = "";
    placeholder.textContent = "– auswählen –";
    select.appendChild(placeholder);
    for (const item of items) {
      const option = document.createElement("option");
      option.value = item.code;
      option.textContent = item.label || item.code;
      select.appendChild(option);
    }
  }

  function resetSeat(pid = TEST_PERSON_ID) {
    api.resetCaches();
    api.setStatusList(statuses);
    api.setPricingSpecialStatusList([]);
    api.setCurrentLoadHeight(4000);
    window.__manifestSilentStatusRefresh = false;
    document.querySelectorAll(".seat-row").forEach((row) => {
      const seat = row.dataset.seat;
      const input = row.querySelector(".person-input");
      const hidden = $(`seat_${seat}_person`);
      const select = $(`seat_${seat}_status_code`);
      const height = $(`seat_${seat}_height_m`);
      if (input) input.value = "";
      if (hidden) { hidden.value = ""; hidden.dataset.initial = ""; }
      if (select) {
        select.value = "";
        select.dataset.initial = "";
        select.dataset.savedStatus = "";
        select.dataset.userSelected = "";
        select.dataset.prevValue = "";
        delete select.dataset.autoSelected;
        delete select.dataset.trainingPreferredStatus;
        delete select.dataset.trainingPreferredKey;
        delete select.dataset.trainingPreselectionHint;
        setOptions(select);
      }
      if (height) {
        height.value = "4000";
        height.dataset.serverHeight = "";
        height.dataset.userModified = "";
      }
      const hints = $(`seat_${seat}_status_hints`);
      if (hints) hints.textContent = "";
    });
    const hidden = $("seat_1_person");
    hidden.value = String(pid);
    hidden.dataset.initial = "";
    $("person_input_1").value = "Test Person";
    document.querySelectorAll(".autocomplete-list").forEach((list) => { list.innerHTML = ""; });
  }

  function seatResult() {
    const select = $("seat_1_status_code");
    const options = Array.from(select.options).map((option) => option.value).filter(Boolean);
    return {
      value: select.value,
      firstStatus: options[0] || "",
      options,
      hint: $("seat_1_status_hints").textContent,
      repeatChecked: $("seat_1_is_aff_repeat").checked,
    };
  }

  function quotaResponse({ classic, allExhausted, openCodes }) {
    return {
      preselection_candidates: classic,
      quotas: classic.map((code) => ({
        status_code: code,
        status_label: code,
        remaining: code === "Schüler" ? 0 : 2,
        has_invoice: true,
      })),
      has_any_course: true,
      all_exhausted: allExhausted,
      open_codes: openCodes,
    };
  }

  function installAffFetch(options = {}) {
    const classic = options.classic || ["Schüler"];
    const allExhausted = options.allExhausted !== false;
    const openCodes = options.openCodes || [];
    const affNext = options.affNext || "Schueler-Aff-2";
    const total = options.total === undefined ? 5 : options.total;
    const violations = options.violations || [];
    const statusRows = options.statusRows || statuses;
    const requests = [];
    window.fetch = async (url, fetchOptions = {}) => {
      requests.push({ url, options: fetchOptions });
      if (url.startsWith("/loads/api/status/list")) return response(statusRows);
      if (url.startsWith("/loads/api/course/quota")) {
        return response(quotaResponse({ classic, allExhausted, openCodes }));
      }
      if (url.startsWith("/loads/api/aff/quota")) {
        return response({
          has_invoice: true,
          total_remaining: total,
          next_regular_status: affNext,
          regular_completed: false,
        });
      }
      if (url.includes("/rule-validation")) {
        const body = JSON.parse(fetchOptions.body || "{}");
        const isAff = (body.entries || []).some((entry) =>
          entry.status === "Schueler-Aff-1" || entry.status === "Schueler-Aff-2"
        );
        return response({ violations: isAff ? violations : [] });
      }
      throw new Error(`Unexpected fetch: ${url}`);
    };
    return requests;
  }

  async function runAff(name, options = {}) {
    const pid = options.pid || TEST_PERSON_ID;
    resetSeat(pid);
    const select = $("seat_1_status_code");
    if (options.manual) {
      select.value = "Schüler";
      select.dataset.userSelected = "1";
    }
    if (options.saved) {
      select.value = "Schüler";
      select.dataset.savedStatus = "Schüler";
      $("seat_1_person").dataset.initial = String(pid);
      $("seat_1_height_m").dataset.serverHeight = "4000";
    }
    const p = person({ id: pid, is_aff_student: options.aff === false ? false : true });
    api.setPerson(p.id, p);
    const requests = installAffFetch(options);
    const context = api.captureTrainingPreselectionContext(1);
    await api.applyTrainingStatusPreselection(1, context, p);
    if (options.refresh) api.populateStatusSelect(select, null, statuses);
    results[name] = { ...seatResult(), requests: requests.map((item) => item.url) };
  }

  async function runHeightContext(name, userModified) {
    resetSeat(TEST_PERSON_ID);
    const p = person({ is_aff_student: false });
    api.setPerson(p.id, p);
    $("seat_1_height_m").dataset.userModified = userModified ? "1" : "";
    const requests = [];
    const noCourseQuota = {
      preselection_candidates: ["Schüler"], quotas: [],
      has_any_course: false, all_exhausted: false, open_codes: [],
      warning_no_course: "Für diese Person sind keine Ausbildungskurse in der Anwendung dokumentiert. Bitte prüfen, ob die Auswahl als Schüler korrekt ist.",
    };
    window.fetch = async (url, options = {}) => {
      requests.push(url);
      if (url.startsWith("/loads/api/status/list")) {
        const filtered = new URL(url, "http://local").searchParams.has("height_m");
        return response(filtered
          ? statuses.filter((item) => item.code !== "Schüler")
          : statuses);
      }
      if (url.startsWith("/loads/api/course/quota")) return response(noCourseQuota);
      if (url.includes("/rule-validation")) return response({ violations: [] });
      throw new Error(`Unexpected height-context fetch: ${url}`);
    };
    const context = api.captureTrainingPreselectionContext(1);
    await api.applyStatusFilterForSeat(1, context);
    results[name] = { ...seatResult(), requests };
  }

  const shortage = [
    { code: "aff2_missing_teachers", message: "Schüler-AFF-2-Lehrer erfordert zwei AFF-Lehrer.", seat_numbers: [1] },
    { code: "aff_assignment_invalid", message: "AFF-Lehrer müssen eindeutig zugeordnet sein.", seat_numbers: [1] },
  ];
  await runAff("affMissingTeachers", { violations: shortage, refresh: true });
  await runAff("affHardViolation", {
    classic: ["Schüler Ek 2"], allExhausted: false, openCodes: ["course_ek2"],
    violations: [{ code: "aff_teachers_excess", message: "Zu viele AFF-Lehrer", seat_numbers: [2] }],
    refresh: true,
  });
  await runAff("affValid", { violations: [] });
  await runAff("affAssignmentHard", {
    violations: [{ code: "aff_assignment_invalid", message: "AFF-Zuordnung ungültig", seat_numbers: [1] }],
  });
  await runAff("affHeightBlocked", {
    statusRows: statuses.filter((item) => item.code !== "Schueler-Aff-2"),
    violations: [],
  });
  await runAff("affNextPhase", { affNext: "Schueler-Aff-1", total: 4, violations: [] });
  await runAff("affManual", { manual: true, violations: shortage, refresh: true });
  await runAff("affSaved", { saved: true, violations: shortage });
  await runAff("classicWithoutAff", { aff: false, violations: [] });

  resetSeat(TEST_PERSON_ID);
  const searchInput = $("person_input_1");
  const searchSelect = $("seat_1_status_code");
  api.bindAutocomplete(searchInput, 1);
  const autoList = searchInput.parentElement.querySelector(".autocomplete-list");
  const pending = [];
  window.fetch = (url) => {
    if (url.startsWith("/loads/api/person/search")) {
      return new Promise((resolve) => pending.push({ url, resolve }));
    }
    throw new Error(`Unexpected search fetch: ${url}`);
  };
  const focusSearch = () => searchInput.dispatchEvent(new Event("focus"));
  const settle = async () => { await tick(); await tick(); };

  searchSelect.value = "Schüler GK 6";
  focusSearch();
  await settle();
  const staleStatusRequest = pending.shift();
  autoList.innerHTML = "<div>Old Person</div>";
  searchSelect.value = "Schueler-Aff-2";
  staleStatusRequest.resolve(response([person({ id: 900101, name: "Stale Person" })]));
  await settle();
  results.staleStatusList = autoList.textContent;

  searchSelect.value = "Schüler GK 6";
  focusSearch();
  await settle();
  const freshRequest = pending.shift();
  results.searchQuery = Object.fromEntries(
    new URL(freshRequest.url, window.location.href).searchParams.entries()
  );
  freshRequest.resolve(response([
    person({ id: 900102, name: "Fresh Person" }),
    person({ id: 900105, name: "Wrong Role", is_student: false, is_aff_student: false }),
  ]));
  await settle();
  results.freshStatusList = autoList.textContent;

  autoList.innerHTML = "";
  focusSearch();
  await settle();
  focusSearch();
  await settle();
  const olderRequest = pending.shift();
  const newestRequest = pending.shift();
  newestRequest.resolve(response([person({ id: 900104, name: "Newest Person" })]));
  await settle();
  olderRequest.resolve(response([person({ id: 900103, name: "Older Person" })]));
  await settle();
  results.staleGenerationList = autoList.textContent;

  const settleSearch = async () => { for (let index = 0; index < 6; index += 1) await tick(); };
  const noQuotaMessage = "Keine Person mit offenem Kontingent für diesen Kurs vorhanden.";

  resetSeat(TEST_PERSON_ID);
  searchSelect.value = "Schüler Ek 2";
  searchInput.value = "";
  window.fetch = async () => response([
    person({ id: 900110, name: "Eligible Person", is_aff_student: false }),
  ]);
  focusSearch();
  await settleSearch();
  results.searchEligible = autoList.textContent;

  let resolveSearch;
  window.fetch = () => new Promise((resolve) => { resolveSearch = resolve; });
  focusSearch();
  results.searchLoading = autoList.textContent;
  resolveSearch(response([]));
  await settleSearch();
  results.searchNoEligible = autoList.textContent;

  searchInput.value = "Niemand";
  const searchUrls = [];
  window.fetch = async (url) => {
    searchUrls.push(url);
    const query = new URL(url, window.location.href).searchParams.get("q") || "";
    return response(query ? [] : [person({ id: 900111, name: "Baseline Eligible", is_aff_student: false })]);
  };
  focusSearch();
  await settleSearch();
  results.searchTermNoMatch = autoList.textContent;
  results.searchTermRequestCount = searchUrls.length;

  searchUrls.length = 0;
  window.fetch = async (url) => { searchUrls.push(url); return response([]); };
  focusSearch();
  await settleSearch();
  results.searchTermNoEligible = autoList.textContent;
  results.searchTermNoEligibleRequestCount = searchUrls.length;

  window.fetch = async () => ({ ok: false, json: async () => ({}) });
  focusSearch();
  await settleSearch();
  results.searchApiError = autoList.textContent;

  window.fetch = async () => { throw new Error("offline"); };
  focusSearch();
  await settleSearch();
  results.searchNetworkError = autoList.textContent;

  const classicHintQuota = {
    quotas: [
      { code: "course_ek1", name: "Einweisungskurs 1", status_code: "Schüler Ek 1", status_label: "Schüler Ek 1", entitlement: 1, consumed: 0, remaining: 1, has_invoice: true, height_allowed: true },
      { code: "course_ek2", name: "Einweisungskurs 2", status_code: "Schüler Ek 2", status_label: "Schüler Ek 2", entitlement: 2, consumed: 2, remaining: 0, has_invoice: true, height_allowed: true },
      { code: "course_ergaenz", name: "Ergänzungskurs 4", status_code: "Schüler Ergänz 4", status_label: "Schüler Ergänz 4", entitlement: 4, consumed: 2, remaining: 2, has_invoice: true, height_allowed: true },
      { code: "course_gk", name: "GK 6", status_code: "Schüler GK 6", status_label: "Schüler GK 6", entitlement: 6, consumed: 3, remaining: 3, has_invoice: true, height_allowed: true },
    ],
    has_any_course: true,
    all_exhausted: false,
    open_codes: ["course_ergaenz", "course_gk"],
    preselection_candidates: [],
  };
  const copyClassicHintQuota = () => JSON.parse(JSON.stringify(classicHintQuota));
  const hintStatuses = [
    ...statuses,
    { code: "Schüler Ek 1", label: "Schüler Ek 1", sort_order: 31 },
    { code: "Schüler Ergänz 4", label: "Schüler Ergänz 4", sort_order: 32 },
  ];

  resetSeat(TEST_PERSON_ID);
  setOptions(searchSelect, hintStatuses);
  window.fetch = async (url) => {
    if (url.startsWith("/loads/api/course/quota")) return response(copyClassicHintQuota());
    throw new Error(`Unexpected classic hint fetch: ${url}`);
  };
  for (const [key, status] of Object.entries({
    classicEk1: "Schüler Ek 1",
    classicEk2: "Schüler Ek 2",
    classicErgaenz: "Schüler Ergänz 4",
    classicGk: "Schüler GK 6",
  })) {
    searchSelect.value = status;
    await api.updateClassicStatusHints(1);
    results[key] = $("seat_1_status_hints").textContent;
  }

  api.resetCaches();
  const heightQuota = copyClassicHintQuota();
  heightQuota.quotas.find((item) => item.code === "course_ek1").height_allowed = false;
  heightQuota.quotas.find((item) => item.code === "course_ergaenz").height_allowed = false;
  window.fetch = async () => response(heightQuota);
  searchSelect.value = "Schüler Ergänz 4";
  await api.updateClassicStatusHints(1);
  results.classicHeightWarning = $("seat_1_status_hints").textContent;

  api.resetCaches();
  const nzQuota = copyClassicHintQuota();
  nzQuota.quotas.find((item) => item.code === "course_ergaenz").height_allowed = null;
  window.fetch = async () => response(nzQuota);
  await api.updateClassicStatusHints(1);
  results.classicNzWarning = $("seat_1_status_hints").textContent;

  api.resetCaches();
  window.fetch = async () => response(copyClassicHintQuota());
  searchSelect.dataset.trainingPreselectionHint = "Bestehender Regelhinweis";
  await api.updateClassicStatusHints(1);
  results.classicTrainingHint = $("seat_1_status_hints").textContent;
  delete searchSelect.dataset.trainingPreselectionHint;

  api.resetCaches();
  const aff2Quota = {
    has_invoice: true, entitlement: 7, regular_2: 2, regular_1: 0,
    phase2_capacity: 3, phase1_capacity: 4,
    phase2_remaining: 1, phase1_remaining: 4, total_remaining: 5,
    next_regular_status: "Schueler-Aff-2", regular_completed: false, repeat_allowed: false,
  };
  window.fetch = async (url) => {
    if (url.startsWith("/loads/api/aff/quota")) return response(aff2Quota);
    throw new Error(`Unexpected AFF-2 hint fetch: ${url}`);
  };
  searchSelect.value = "Schueler-Aff-2";
  const aff2StatusBefore = searchSelect.value;
  await api.updateClassicStatusHints(1);
  results.aff2Hint = $("seat_1_status_hints").textContent;
  results.aff2StatusUnchanged = searchSelect.value === aff2StatusBefore;

  api.resetCaches();
  const aff1Quota = {
    has_invoice: true, entitlement: 7, regular_2: 3, regular_1: 2,
    phase2_capacity: 3, phase1_capacity: 4,
    phase2_remaining: 0, phase1_remaining: 2, total_remaining: 2,
    next_regular_status: "Schueler-Aff-1", regular_completed: false, repeat_allowed: false,
  };
  window.fetch = async (url) => {
    if (url.startsWith("/loads/api/aff/quota")) return response(aff1Quota);
    throw new Error(`Unexpected AFF-1 hint fetch: ${url}`);
  };
  searchSelect.value = "Schueler-Aff-1";
  const aff1StatusBefore = searchSelect.value;
  await api.updateClassicStatusHints(1);
  results.aff1Hint = $("seat_1_status_hints").textContent;
  results.aff1StatusUnchanged = searchSelect.value === aff1StatusBefore;

  api.resetCaches();
  const paidInvariantQuota = {
    ...aff1Quota, repeat_2: 4, repeat_1: 3, single_2: 2, single_1: 1,
  };
  window.fetch = async (url) => {
    if (url.startsWith("/loads/api/aff/quota")) return response(paidInvariantQuota);
    throw new Error(`Unexpected paid AFF hint fetch: ${url}`);
  };
  searchSelect.value = "Schueler-Aff-1";
  await api.updateClassicStatusHints(1);
  results.affPaidHint = $("seat_1_status_hints").textContent;
  results.affPaidInvariant = results.affPaidHint === results.aff1Hint;

  api.resetCaches();
  const noAffCourseQuota = {
    has_invoice: false, entitlement: 0, regular_2: 0, regular_1: 0,
    phase2_capacity: 0, phase1_capacity: 0,
    phase2_remaining: 0, phase1_remaining: 0, total_remaining: 0,
    next_regular_status: null, regular_completed: false, repeat_allowed: false,
  };
  window.fetch = async (url) => {
    if (url.startsWith("/loads/api/aff/quota")) return response(noAffCourseQuota);
    throw new Error(`Unexpected missing AFF course fetch: ${url}`);
  };
  searchSelect.value = "Schueler-Aff-2";
  await api.updateClassicStatusHints(1);
  results.affNoCourseHint = $("seat_1_status_hints").textContent;

  api.resetCaches();
  searchSelect.dataset.trainingPreselectionHint = "Schüler-AFF-2-Lehrer erfordert zwei AFF-Lehrer. Bitte Lehrer ergänzen.";
  window.fetch = async (url) => {
    if (url.startsWith("/loads/api/aff/quota")) return response(aff2Quota);
    throw new Error(`Unexpected duplicate AFF-2 hint fetch: ${url}`);
  };
  searchSelect.value = "Schueler-Aff-2";
  await api.updateClassicStatusHints(1);
  results.aff2DuplicateHint = $("seat_1_status_hints").textContent;
  results.aff2TeacherMentionCount = (results.aff2DuplicateHint.match(/zwei AFF-Lehrer/g) || []).length;
  delete searchSelect.dataset.trainingPreselectionHint;

  api.resetCaches();
  searchSelect.dataset.trainingPreselectionHint = "Schüler-AFF-1-Lehrer erfordert genau einen AFF-Lehrer.";
  window.fetch = async (url) => {
    if (url.startsWith("/loads/api/aff/quota")) return response(aff1Quota);
    throw new Error(`Unexpected duplicate AFF-1 hint fetch: ${url}`);
  };
  searchSelect.value = "Schueler-Aff-1";
  await api.updateClassicStatusHints(1);
  results.aff1DuplicateHint = $("seat_1_status_hints").textContent;
  results.aff1TeacherMentionCount = (results.aff1DuplicateHint.match(/ein(?:en)? AFF-Lehrer/g) || []).length;
  delete searchSelect.dataset.trainingPreselectionHint;

  resetSeat(TEST_PERSON_ID);
  let courseCalls = 0;
  let resolveOldCourse;
  const oldCourseQuota = { ...copyClassicHintQuota(), marker: "old" };
  const freshCourseQuota = { ...copyClassicHintQuota(), marker: "new" };
  window.fetch = (url) => {
    if (!url.startsWith("/loads/api/course/quota")) throw new Error(`Unexpected course cache fetch: ${url}`);
    courseCalls += 1;
    if (courseCalls === 1) return new Promise((resolve) => { resolveOldCourse = resolve; });
    return Promise.resolve(response(freshCourseQuota));
  };
  const oldCoursePromise = api.fetchCourseQuotaDetail(TEST_PERSON_ID, "4000", TEST_PRICING_MODEL_ID);
  const oldSubmitVersion = api.currentSubmitVersion();
  api.setLastSubmitNow(TEST_LOAD_ID);
  const newSubmitVersion = api.currentSubmitVersion();
  const freshCourse = await api.fetchCourseQuotaDetail(TEST_PERSON_ID, "4000", TEST_PRICING_MODEL_ID);
  resolveOldCourse(response(oldCourseQuota));
  const oldCourse = await oldCoursePromise;
  const currentCourse = await api.fetchCourseQuotaDetail(TEST_PERSON_ID, "4000", TEST_PRICING_MODEL_ID);
  results.courseCache = {
    oldSubmitVersion, newSubmitVersion, calls: courseCalls,
    oldMarker: oldCourse.marker, freshMarker: freshCourse.marker, currentMarker: currentCourse.marker,
  };

  api.resetCaches();
  let affCalls = 0;
  window.fetch = async (url) => {
    if (!url.startsWith("/loads/api/aff/quota")) throw new Error(`Unexpected AFF cache fetch: ${url}`);
    affCalls += 1;
    return response({ ...aff2Quota, marker: affCalls });
  };
  const affFirst = await api.fetchAffQuota(TEST_PERSON_ID);
  const affCached = await api.fetchAffQuota(TEST_PERSON_ID);
  api.setLastSubmitNow(TEST_LOAD_ID);
  const affFresh = await api.fetchAffQuota(TEST_PERSON_ID);
  results.affCache = {
    calls: affCalls, firstMarker: affFirst.marker,
    cachedMarker: affCached.marker, freshMarker: affFresh.marker,
  };

  api.resetCaches();
  const editorConfig = document.getElementById("load-editor-config");
  editorConfig.setAttribute("data-pricing-model-id", TEST_PRICING_MODEL_ID);
  let statusCalls = 0;
  window.fetch = async (url) => {
    if (!url.startsWith("/loads/api/status/list")) throw new Error(`Unexpected status cache fetch: ${url}`);
    statusCalls += 1;
    return response([{ code: `Status ${statusCalls}`, label: `Status ${statusCalls}` }]);
  };
  const cachePerson = person({ id: TEST_PERSON_ID, is_aff_student: false });
  const statusFirst = await api.loadSeatStatusList(1, String(TEST_PERSON_ID), cachePerson, "4000");
  const statusCached = await api.loadSeatStatusList(1, String(TEST_PERSON_ID), cachePerson, "4000");
  editorConfig.setAttribute("data-pricing-model-id", TEST_OTHER_PRICING_MODEL_ID);
  const statusOtherPeriod = await api.loadSeatStatusList(1, String(TEST_PERSON_ID), cachePerson, "4000");
  api.setLastSubmitNow(TEST_LOAD_ID);
  const statusAfterSubmit = await api.loadSeatStatusList(1, String(TEST_PERSON_ID), cachePerson, "4000");
  results.statusCache = {
    calls: statusCalls,
    first: statusFirst[0].code, cached: statusCached[0].code,
    otherPeriod: statusOtherPeriod[0].code, afterSubmit: statusAfterSubmit[0].code,
  };

  api.resetCaches();
  editorConfig.setAttribute("data-pricing-model-id", TEST_PRICING_MODEL_ID);
  let heightCalls = 0;
  window.fetch = async (url) => {
    if (!url.startsWith("/loads/api/height/list")) throw new Error(`Unexpected height cache fetch: ${url}`);
    heightCalls += 1;
    return response([1500 + heightCalls]);
  };
  const heightFirst = await api.loadAllowedHeightsForStatus("Schüler Ek 2", "", TEST_PRICING_MODEL_ID);
  const heightCached = await api.loadAllowedHeightsForStatus("Schüler Ek 2", "", TEST_PRICING_MODEL_ID);
  api.setLastSubmitNow(TEST_LOAD_ID);
  const heightFresh = await api.loadAllowedHeightsForStatus("Schüler Ek 2", "", TEST_PRICING_MODEL_ID);
  results.heightCache = {
    calls: heightCalls, first: heightFirst, cached: heightCached, fresh: heightFresh,
  };

  await runHeightContext("heightDefaultNoFilter", false);
  await runHeightContext("heightExplicitNzFilter", true);

  async function runCourseConfirmChecks() {
    const form = $("load-save-form");
    const genericWarning = "Für diese Person sind keine Ausbildungskurse in der Anwendung dokumentiert. Bitte prüfen, ob die Auswahl als Schüler korrekt ist.";
    const outcome = { confirms: [], alerts: [], saves: 0, quotaCalls: 0, confirmResult: false };
    window.alert = (message) => outcome.alerts.push(String(message));
    window.confirm = (message) => {
      outcome.confirms.push(String(message));
      return outcome.confirmResult;
    };
    form.addEventListener("submit", (ev) => {
      if (ev.defaultPrevented) return;
      ev.preventDefault();
      outcome.saves += 1;
    });
    api.bindAffRepeatConfirm();

    const waitFor = async (predicate) => {
      const deadline = Date.now() + 2000;
      while (!predicate() && Date.now() < deadline) await tick();
      if (!predicate()) throw new Error("Course confirmation did not settle");
      await tick();
    };
    const setClassicSeat = (seat, pid, name, status = "Schüler") => {
      const hidden = $(`seat_${seat}_person`);
      hidden.value = String(pid);
      hidden.dataset.initial = "";
      $(`person_input_${seat}`).value = name;
      const select = $(`seat_${seat}_status_code`);
      select.value = status;
      select.dataset.savedStatus = "";
      select.dataset.userSelected = "1";
      $(`seat_${seat}_student_confirm`).value = "";
    };
    const installQuotaFetch = () => {
      window.fetch = async (url) => {
        if (url.startsWith("/loads/api/course/quota")) {
          outcome.quotaCalls += 1;
          return response({ has_any_course: false, warning_no_course: genericWarning });
        }
        if (url.startsWith("/loads/api/aff/quota")) {
          return response({ has_invoice: true, entitlement: 7 });
        }
        throw new Error(`Unexpected course confirm fetch: ${url}`);
      };
    };

    resetSeat(900201);
    setClassicSeat(1, 900201, "Anna Beispiel");
    installQuotaFetch();
    let savesBefore = outcome.saves;
    form.requestSubmit();
    await waitFor(() => outcome.confirms.length === 1);
    outcome.single = {
      message: outcome.confirms[0],
      saveDelta: outcome.saves - savesBefore,
      confirmValue: $("seat_1_student_confirm").value,
    };

    resetSeat(900201);
    setClassicSeat(1, 900201, "Anna Beispiel");
    setClassicSeat(2, 900202, "Lisa Muster");
    outcome.confirmResult = true;
    const confirmBefore = outcome.confirms.length;
    savesBefore = outcome.saves;
    form.requestSubmit();
    await waitFor(() => outcome.saves === savesBefore + 1);
    outcome.multiple = {
      message: outcome.confirms[confirmBefore],
      confirmDelta: outcome.confirms.length - confirmBefore,
      saveDelta: outcome.saves - savesBefore,
      seatConfirms: [$("seat_1_student_confirm").value, $("seat_2_student_confirm").value],
    };

    resetSeat(900203);
    setClassicSeat(1, 900203, "Kurs Person", "Schüler Ek 2");
    outcome.confirmResult = false;
    installQuotaFetch();
    const validConfirmBefore = outcome.confirms.length;
    const validQuotaBefore = outcome.quotaCalls;
    savesBefore = outcome.saves;
    form.requestSubmit();
    await waitFor(() => outcome.saves === savesBefore + 1);
    outcome.validCourse = {
      confirmDelta: outcome.confirms.length - validConfirmBefore,
      quotaDelta: outcome.quotaCalls - validQuotaBefore,
      saveDelta: outcome.saves - savesBefore,
    };
    results.courseConfirm = outcome;
  }

  await runCourseConfirmChecks();

  async function runCompletionChecks() {
    const saveForm = $("load-save-form");
    const completeForm = $("load-complete-form");
    const box = completeForm.querySelector(".complete-confirm-box");
    const checkbox = completeForm.querySelector(".complete-confirm-checkbox");
    const ok = completeForm.querySelector(".complete-ok-btn");
    const outcome = { alerts: [], posts: 0 };
    window.alert = (message) => outcome.alerts.push(String(message));
    completeForm.addEventListener("submit", (ev) => {
      if (ev.defaultPrevented) return;
      ev.preventDefault();
      outcome.posts += 1;
    });
    api.bindSaveStateTracking(saveForm);

    const reset = () => {
      box.style.display = "none";
      checkbox.checked = false;
      ok.disabled = true;
      $("load_height_m").value = "4000";
      api.clearSavePending(TEST_LOAD_ID);
      api.setSaveStateBaseline(api.collectSaveStateSnapshot());
      outcome.alerts.length = 0;
    };
    const snapshot = () => ({
      open: box.style.display === "block",
      posts: outcome.posts,
      alerts: outcome.alerts.slice(),
      checked: checkbox.checked,
      okDisabled: ok.disabled,
    });

    reset();
    $("load_height_m").value = "3000";
    $("complete-open").click();
    outcome.dirtyOpen = { ...snapshot(), dirty: api.isLoadEditorDirty() };

    reset();
    $("complete-open").click();
    outcome.cleanOpen = snapshot();

    completeForm.requestSubmit();
    outcome.uncheckedSubmit = snapshot();

    checkbox.checked = true;
    checkbox.dispatchEvent(new Event("change"));
    $("load_height_m").value = "3000";
    ok.click();
    outcome.dirtyAfterOpen = snapshot();

    // Baseline und Pending-Marker entsprechen dem Zustand nach erfolgreichem Speichern.
    api.setSaveStateBaseline(api.collectSaveStateSnapshot());
    api.clearSavePending(TEST_LOAD_ID);
    const postsBefore = outcome.posts;
    ok.click();
    outcome.cleanAfterSave = { ...snapshot(), postDelta: outcome.posts - postsBefore };
    results.completion = outcome;
  }

  await runCompletionChecks();

  // SEARCH_TESTS

  $("result").textContent = JSON.stringify(results);
})().catch((error) => {
  document.getElementById("result").textContent = JSON.stringify({ error: String(error), stack: error.stack });
});
