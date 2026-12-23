(async () => {
  const readyDeadline = Date.now() + 10000;
  while (!window.__loadReference && Date.now() < readyDeadline) {
    await new Promise(resolve => setTimeout(resolve, 10));
  }
  if (!window.__loadReference) throw new Error("load_editor did not finish loading its block module");
  window.alert = () => {};
  const t = window.__loadReference;
  const results = {};
  const person = (extra = {}) => ({
    id: 1, is_teacher: false, is_student: false, is_aff_teacher: false,
    is_aff_student: false, is_tandem_guest: false, is_tandemmaster: false,
    is_video: false, is_member: false, is_partner_verein: false,
    teacher_license_valid: true, liability_waiver_valid: true, ...extra
  });
  const entries = [
    { seat: 1, personId: "1", status: "G-TD-Video" },
    { seat: 2, personId: "2", status: "TD" },
    { seat: 3, personId: "2", status: "Video" }
  ];
  results.tandem = t.computeTandemBlocks(entries);

  const instruction = [
    { seat: 1, personId: "1", status: "Schüler" },
    { seat: 2, personId: "2", status: "Lehrer" },
    { seat: 3, personId: "3", status: "Lehrer" },
    { seat: 4, personId: "4", status: "Lehrer" },
    { seat: 9, personId: "9", status: "Lehrer" },
    { seat: 10, personId: "10", status: "Schüler" }
  ];
  results.instruction = t.computeInstructionBlocks(instruction, new Set()).blocks;

  // AFF-Personenregeln (Parität zu load_rules.assign_aff_blocks)
  const affSharedTeacher = [
    { seat: 1, personId: "1", status: "Schueler-Aff-1" },
    { seat: 2, personId: "9", status: "Aff-Lehrer" },
    { seat: 3, personId: "2", status: "Schueler-Aff-1" },
    { seat: 4, personId: "9", status: "Aff-Lehrer" }
  ];
  results.affSharedTeacher = t.computeInstructionBlocks(affSharedTeacher, new Set()).blocks;
  const aff2SamePerson = [
    { seat: 1, personId: "1", status: "Schueler-Aff-2" },
    { seat: 2, personId: "9", status: "Aff-Lehrer" },
    { seat: 3, personId: "9", status: "Aff-Lehrer" }
  ];
  results.aff2SamePerson = t.computeInstructionBlocks(aff2SamePerson, new Set()).blocks;

  const statuses = ["Lehrer", "Schüler"].map(code => ({ code, label: code }));
  const both = person({ is_teacher: true, is_student: true });
  results.bothRoles = t.allowedStatusesForPerson(both, statuses);
  window.fetch = async (url) => {
    results.bothRolesStatusUrl = url;
    return { ok: true, json: async () => statuses };
  };
  await t.loadSeatStatusList(1, "123", both);
  const missingLicense = person({ is_teacher: true, teacher_license_valid: undefined });
  results.licenseMissing = {
    dropdown: t.allowedStatusesForPerson(missingLicense, statuses),
    paste: t.personAllowedForStatus(missingLicense, "Lehrer")
  };
  results.licenseExpired = t.allowedStatusesForPerson(
    person({ is_teacher: true, teacher_license_valid: false }), statuses
  );
  results.waiverMissing = t.personAllowedForStatus(
    person({ liability_waiver_valid: false }), "Gast"
  );
  results.deleted = t.allowedStatusesForPerson(person({ deleted_at: "2026-01-01" }), statuses);

  // Status -> Person: Personenliste muss dieselbe Fachregel wie die Validierung nutzen.
  const studentOnly = person({ is_student: true });
  const memberPerson = person({ is_member: true });
  const guestPerson = person();
  results.personStatusFilter = {
    studentGast: t.isPersonAllowedForSelectedStatus(studentOnly, "Gast"),
    studentEk1: t.isPersonAllowedForSelectedStatus(studentOnly, "Schüler Ek 1"),
    studentGk6: t.isPersonAllowedForSelectedStatus(studentOnly, "Schüler GK 6"),
    memberVerein: t.isPersonAllowedForSelectedStatus(memberPerson, "Verein"),
    memberGast: t.isPersonAllowedForSelectedStatus(memberPerson, "Gast"),
    guestGast: t.isPersonAllowedForSelectedStatus(guestPerson, "Gast"),
    noStatus: t.isPersonAllowedForSelectedStatus(studentOnly, ""),
    specialStatus: t.isPersonAllowedForSelectedStatus(
      studentOnly, "__pricing_special_status__:17"
    )
  };
  results.aff = [
    t.isAffStudentStatus("Schueler-Aff-1"),
    t.isAffStudentStatus("Schueler_AFF_1")
  ];
  results.affAliasesRejected = (
    !t.isAffStudentStatus("SCHUELER-AFF-1") &&
    !t.isAffTeacherStatus("AFF-LEHRER")
  );

  document.body.insertAdjacentHTML("beforeend", `
    <select name="aircraft_id"><option selected>Cessna (2 Sitze)</option></select>
    <input id="extra_seats_ui">
    <select id="load_height_m"><option value="3000">3000</option><option value="4000">4000</option></select>
    <table><tbody>
      <tr class="seat-row" data-seat="1">
        <input id="seat_1_person" value="1">
        <select id="seat_1_status_code" class="status-select"><option value="Lehrer" selected>Lehrer</option></select>
        <select id="seat_1_height_m" class="seat-height"><option value="3000">3000</option><option value="4000" selected>4000</option></select>
      </tr>
      <tr class="seat-row" data-seat="2">
        <input id="seat_2_person" value="2">
        <select id="seat_2_status_code" class="status-select"><option value="" selected></option></select>
      </tr>
    </tbody></table>
  `);
  results.gearRental = {};
  const gearStatuses = [
    "Video", "Lehrer", "Aff-Lehrer", "TD",
    "Schüler", "Schüler Ek 1", "Schüler Ek 2", "Schüler Ergänz 4",
    "Schüler GK 6", "Schueler-Aff-1", "Schueler-Aff-2",
    "G-TD", "G-TD-Video", "Mitflieger"
  ];
  gearStatuses.forEach((status, index) => {
    const seat = 20 + index;
    const statusSelect = document.createElement("select");
    statusSelect.id = `seat_${seat}_status_code`;
    statusSelect.innerHTML = `<option value="${status}" selected>${status}</option>`;
    document.body.appendChild(statusSelect);
    t.renderGearRentalUi(seat, { checked: true });
    const checkbox = document.querySelector(`#seat_${seat}_gear_rental_cb`);
    results.gearRental[status] = {
      forbidden: t.isStatusForbiddenForGearRental(status),
      present: !!checkbox,
      checked: !!checkbox?.checked,
      label: checkbox?.closest(".form-check")?.querySelector("label")?.textContent || ""
    };
    statusSelect.remove();
    document.querySelector(`.gear-rental-slot[data-seat="${seat}"]`)?.remove();
  });
  results.fillerIntermediate = t.isAuffuellerAllowedForSeat(2);
  results.capacity = t.getBaseSeatCount();
  t.setExtraSeatsUiCount(9);
  results.extraSeats = t.getExtraSeatsUiCount();
  t.setLoadHeightValue(3000);
  results.seatHeight = document.querySelector("#seat_1_height_m").value;

  const select = document.createElement("select");
  select.innerHTML = '<option value="Alter-Status" selected>Alter-Status</option>';
  t.populateStatusSelect(select, [], []);
  results.legacyStatus = select.value;
  const legacyTd = document.createElement("select");
  legacyTd.innerHTML = '<option value="TD-Vereins-Schirm" selected>TD-Vereins-Schirm</option>';
  t.populateStatusSelect(legacyTd, null, [{ code: "TD-Vereins-Schirm", label: "TD-Vereins-Schirm" }]);
  results.legacyTd = legacyTd.value;
  const ensuredStatus = document.createElement("select");
  results.ensureRetiredRejected = (
    t.ensureStatusOption(ensuredStatus, "Td-Vereins-Schirm") === false &&
    ensuredStatus.options.length === 0
  );
  results.ensureTdAllowed = (
    t.ensureStatusOption(ensuredStatus, "TD") === true &&
    ensuredStatus.options.length === 1 &&
    ensuredStatus.value === "TD"
  );
  const initialRetired = document.createElement("select");
  initialRetired.dataset.initial = "TD-Vereins-Schirm";
  t.populateStatusSelect(initialRetired, null, [{ code: "TD", label: "TD" }]);
  results.initialRetired = initialRetired.value;
  results.copiedRetired = await t.setSeatFromEntry(2, {
    personId: "2", status: "TD-Vereins-Schirm", heightM: 3000
  });

  const specialStatusSelect = document.createElement("select");
  specialStatusSelect.id = "seat_1_status_code";
  specialStatusSelect.innerHTML = '<option value="Verein" selected>Verein</option>';
  document.body.appendChild(specialStatusSelect);
  const specialStatusIdInput = document.createElement("input");
  specialStatusIdInput.id = "seat_1_pricing_special_status_id";
  document.body.appendChild(specialStatusIdInput);
  t.setPricingSpecialStatusList([{ id: 17, name: "Ju-52" }]);
  t.populateStatusSelect(
    specialStatusSelect,
    null,
    [{ code: "Verein", label: "Verein" }]
  );
  const specialOption = Array.from(specialStatusSelect.options).find(
    option => option.dataset.pricingSpecialStatusId === "17"
  );
  results.activeSpecialStatusInStatusSelect = !!specialOption && !specialOption.disabled;
  results.specialStatusUsesSingleDropdown = (
    t.setPricingSpecialStatusSelection(specialStatusSelect, "17") &&
    specialStatusSelect.value === "__pricing_special_status__:17" &&
    specialStatusIdInput.value === "17" &&
    specialStatusSelect.options[specialStatusSelect.selectedIndex].textContent === "Ju-52"
  );
  const noStatusSelect = document.createElement("select");
  noStatusSelect.id = "seat_2_status_code";
  const noStatusIdInput = document.createElement("input");
  noStatusIdInput.id = "seat_2_pricing_special_status_id";
  document.body.appendChild(noStatusIdInput);
  t.populateStatusSelect(noStatusSelect, null, [{ code: "Verein", label: "Verein" }]);
  const noStatusSpecialOption = Array.from(noStatusSelect.options).find(
    option => option.dataset.pricingSpecialStatusId === "17"
  );
  results.specialStatusSelectableWithoutPersonStatus = (
    !!noStatusSpecialOption &&
    !noStatusSpecialOption.disabled &&
    t.setPricingSpecialStatusSelection(noStatusSelect, "17") &&
    noStatusIdInput.value === "17" &&
    noStatusSelect.value === "__pricing_special_status__:17"
  );

  const inactiveStatusSelect = document.createElement("select");
  inactiveStatusSelect.id = "seat_3_status_code";
  inactiveStatusSelect.innerHTML = '<option value="Verein" selected>Verein</option>';
  const inactiveStatusIdInput = document.createElement("input");
  inactiveStatusIdInput.id = "seat_3_pricing_special_status_id";
  inactiveStatusIdInput.value = "18";
  document.body.appendChild(inactiveStatusSelect);
  document.body.appendChild(inactiveStatusIdInput);
  t.populateStatusSelect(
    inactiveStatusSelect,
    null,
    [{ code: "Verein", label: "Verein" }]
  );
  const inactiveOption = Array.from(inactiveStatusSelect.options).find(
    option => option.dataset.pricingSpecialStatusId === "18"
  );
  results.inactiveSpecialStatusHiddenFromSelect = (
    !inactiveOption &&
    inactiveStatusSelect.value === "Verein" &&
    inactiveStatusIdInput.value === "18"
  );

  const specialStatusCategories = [
    ["Verein", "Verein", { is_member: true }],
    ["Partner-Verein", "Partner-Verein", { is_partner_verein: true }],
    ["Partnerverein-Schüler", "Schüler", { is_partner_verein: true, is_student: true }],
    ["Gast", "Gast", {}],
    ["Lehrer", "Lehrer", { is_teacher: true }],
    ["Schüler", "Schüler", { is_student: true }],
    ["Schüler mit unzulässigem Personenstatus", "Verein", { is_student: true }, false],
    ["AFF-Schüler", "Schueler-Aff-1", { is_aff_student: true }],
    ["AFF-Lehrer", "Aff-Lehrer", { is_aff_teacher: true }],
    ["Mitflieger", "Mitflieger", { is_tandem_guest: true }],
    ["TD", "TD", { is_tandemmaster: true }],
    ["Video", "Video", { is_video: true }]
  ];
  const previousFetch = window.fetch;
  results.specialStatusSelectableByCategory = {};
  for (const [index, [category, baseStatus, personFlags, baseStatusShouldRemain = true]] of specialStatusCategories.entries()) {
    const seat = 40 + index;
    const personId = 1000 + index;
    const selectedPerson = person({ id: personId, ...personFlags });
    const categoryPersonId = document.createElement("input");
    categoryPersonId.id = `seat_${seat}_person`;
    categoryPersonId.value = String(personId);
    const categorySelect = document.createElement("select");
    categorySelect.id = `seat_${seat}_status_code`;
    categorySelect.innerHTML =
      `<option value="${baseStatus}" selected>${baseStatus}</option>`;
    const categorySpecialId = document.createElement("input");
    categorySpecialId.id = `seat_${seat}_pricing_special_status_id`;
    categorySpecialId.value = "";
    document.body.append(categoryPersonId, categorySelect, categorySpecialId);
    t.populateStatusSelect(
      categorySelect,
      null,
      [{ code: baseStatus, label: baseStatus }]
    );
    const selectableSpecial = Array.from(categorySelect.options).find(
      option => option.dataset.pricingSpecialStatusId === "17"
    );
    const selectedSpecial = (
      !!selectableSpecial &&
      !selectableSpecial.disabled &&
      t.setPricingSpecialStatusSelection(categorySelect, "17")
    );

    window.fetch = async (url) => {
      if (url.startsWith("/loads/api/person/")) {
        return { ok: true, json: async () => selectedPerson };
      }
      if (url.startsWith("/loads/api/status/list")) {
        return {
          ok: true,
          json: async () => [{ code: baseStatus, label: baseStatus }]
        };
      }
      throw new Error(`Unexpected fetch URL: ${url}`);
    };
    await t.applyStatusFilterForSeat(seat);
    const activeOption = Array.from(categorySelect.options).find(
      option => option.dataset.pricingSpecialStatusId === "17"
    );
    results.specialStatusSelectableByCategory[category] = (
      selectedSpecial &&
      !!activeOption &&
      !activeOption.disabled &&
      categorySelect.value === "__pricing_special_status__:17" &&
      Array.from(categorySelect.options).some(option => option.value === baseStatus) === baseStatusShouldRemain &&
      categorySpecialId.value === "17"
    );
  }
  window.fetch = previousFetch;

  t.setPayloadState(95, 50);
  results.payloadWarnings = t.computeWarnings([]);
  results.tandemWarnings = t.computeWarnings(entries);
  document.querySelector("#seat_2_person").value = "1";
  results.duplicateWarnings = t.computeWarnings([]);
  const rows = document.querySelector("tbody");
  for (let seat = 3; seat <= 6; seat++) {
    rows.insertAdjacentHTML("beforeend", `<tr class="seat-row" data-seat="${seat}"></tr>`);
  }
  document.querySelector('select[name="aircraft_id"] option').textContent = "Cessna";
  results.capacityFallback = t.getBaseSeatCount();

  const definitions = [
    [21, "G-TD"], [22, "Lehrer"], [23, "Verein"], [24, "TD"],
    [25, "Schüler"], [26, "Mitflieger"], [27, "G-TD-Video"],
    [28, "Video"], [29, "TD"], [30, "Lehrer"], [31, "Schüler"]
  ];
  const blockEntries = definitions.map(([seat, status]) => {
    const row = document.createElement("tr");
    row.className = "seat-row";
    row.dataset.seat = String(seat);
    rows.appendChild(row);
    return { seat, personId: String(seat), status, row };
  });
  const colorClasses = (row) => Array.from(row.classList)
    .filter((name) => /^(tandem|instruction)-seat-\d+$/.test(name));
  t.applySeatBlockHighlights([blockEntries[4]]);
  results.singleStudentColor = colorClasses(blockEntries[4].row);
  results.interruptedTandem = t.computeTandemBlocks(blockEntries);
  const tandemSeats = new Set(results.interruptedTandem.flat());
  results.interruptedInstruction = t.computeInstructionBlocks(blockEntries, tandemSeats).blocks;
  t.applySeatBlockHighlights(blockEntries);
  results.interruptedColors = Object.fromEntries(
    blockEntries.map(({ seat, row }) => [seat, colorClasses(row)])
  );

  const viewScope = document.createElement("div");
  viewScope.dataset.blockScope = "load";
  const viewEntries = [
    [1, "1", "Schueler-Aff-1"],
    [2, "9", "Aff-Lehrer"],
    [3, "2", "Schueler-Aff-1"],
    [4, "9", "Aff-Lehrer"]
  ].map(([seat, personId, status]) => {
    const el = document.createElement("div");
    el.dataset.blockEntry = "1";
    el.dataset.seat = seat;
    el.dataset.personId = personId;
    el.dataset.status = status;
    el.dataset.blockStatus = status;
    viewScope.appendChild(el);
    return { seat, el };
  });
  document.body.appendChild(viewScope);
  const specialViewScope = document.createElement("div");
  specialViewScope.dataset.blockScope = "load";
  const specialViewEntries = [
    [1, "11", "Lehrer"],
    [2, "12", "Schüler"],
    [3, "13", "G-TD"],
    [4, "14", "TD"]
  ].map(([seat, personId, status]) => {
    const el = document.createElement("div");
    el.dataset.blockEntry = "1";
    el.dataset.seat = seat;
    el.dataset.personId = personId;
    el.dataset.status = "";
    el.dataset.blockStatus = status;
    el.dataset.specialStatus = "1";
    specialViewScope.appendChild(el);
    return { seat, el };
  });
  document.body.appendChild(specialViewScope);
  window.addEventListener("error", event => {
    results.viewErrors = String(event.message || event.error || "window error");
  });
  window.addEventListener("unhandledrejection", event => {
    results.viewErrors = String(event.reason || "unhandled rejection");
  });
  window.requestAnimationFrame = callback => {
    callback(performance.now());
    return 0;
  };
  const viewScript = document.createElement("script");
  viewScript.src = "load_blocks_view.js";
  viewScript.onload = () => { results.viewScriptLoaded = true; };
  viewScript.onerror = () => { results.viewScriptError = "script failed to load"; };
  document.body.appendChild(viewScript);
  const viewDeadline = Date.now() + 10000;
  while (!viewEntries[0].el.classList.contains("instruction-seat-1") && Date.now() < viewDeadline) {
    await new Promise(resolve => setTimeout(resolve, 10));
  }
  results.viewSharedAffColors = Object.fromEntries(
    viewEntries.map(({ seat, el }) => [seat, colorClasses(el)])
  );
  results.viewSpecialStatusColors = Object.fromEntries(
    specialViewEntries.map(({ seat, el }) => [seat, colorClasses(el)])
  );
  results.viewScriptState = {
    loaded: results.viewScriptLoaded,
    error: results.viewScriptError || null,
    scopes: document.querySelectorAll("[data-block-scope='load']").length
  };

  const feedbackHost = document.createElement("div");
  feedbackHost.innerHTML = `
    <div id="feedback-banner" class="alert alert-warning d-none"></div>
    <table><tbody>
      ${[1, 2, 3, 4].map((seat) => `
        <tr class="seat-row" data-seat="${seat}">
          <td></td><td><input class="person-input"><div class="seat-validity-hints"></div></td>
        </tr>
      `).join("")}
    </tbody></table>
  `;
  document.body.appendChild(feedbackHost);
  const feedbackRows = Array.from(feedbackHost.querySelectorAll(".seat-row"));
  feedbackRows.forEach((row) => {
    const seat = Number(row.dataset.seat);
    row.scrollIntoView = () => { results.scrolledSeat = seat; };
    row.querySelector(".person-input").focus = () => { results.focusedSeat = seat; };
  });
  const feedbackEntries = [
    { seat: 1, personId: "101" },
    { seat: 2, personId: "102" },
    { seat: 3, personId: "103" },
    { seat: 4, personId: "104" }
  ];
  const errorFeedback = {
    severity: "ERROR", message: "Tandemzuordnung fehlerhaft.",
    seat_numbers: [1], person_ids: [102], block_ids: ["tandem:1-2"]
  };
  const feedbackItems = [
    errorFeedback,
    {
      severity: "WARNING", message: "Person mehrfach manifestiert.",
      seat_numbers: [1], person_ids: [101]
    },
    {
      severity: "WARNING", message: "Doppelmanifestierung zulässig.",
      seat_numbers: [3], person_ids: [103]
    },
    {
      severity: "INFO", message: "Nur zur Information.",
      seat_numbers: [4], person_ids: [104]
    }
  ];
  const feedbackBanner = feedbackHost.querySelector("#feedback-banner");
  const feedbackResult = t.renderLoadValidationFeedback({
    document,
    container: feedbackBanner,
    items: feedbackItems,
    entries: feedbackEntries
  });
  results.feedbackSeatMap = t.resolveAffectedSeats(errorFeedback, feedbackEntries);
  results.errorPlusWarningPriority = {
    error: feedbackRows[0].classList.contains("load-rule-error"),
    warning: feedbackRows[0].classList.contains("load-rule-warning"),
    tooltip: feedbackRows[0].querySelector(".load-rule-indicator").title
  };
  results.personIdTarget = feedbackRows[1].classList.contains("load-rule-error");
  results.duplicateWarning = feedbackRows[2].classList.contains("load-rule-warning");
  results.duplicateWarningIcon = feedbackRows[2].querySelector(".load-rule-indicator").textContent;
  results.information = feedbackRows[3].classList.contains("load-rule-info");
  results.blockIds = feedbackRows[0].dataset.loadRuleBlockIds;
  results.bannerFirstSeverity = feedbackBanner.classList.contains("alert-danger");
  feedbackBanner.querySelector("li button").click();
  results.navigationHighlight = feedbackRows[0].classList.contains("load-rule-navigation-highlight");
  await new Promise(resolve => setTimeout(resolve, 2050));
  results.navigationHighlightCleared = !feedbackRows[0].classList.contains("load-rule-navigation-highlight");
  results.feedbackBySeat = Array.from(feedbackResult.bySeat.keys());

  document.body.innerHTML = `
    <pre id="result"></pre>
    <table><tbody><tr>
      <td>
        <div class="person-block" draggable="true" data-block-entry="1"
          data-person-id="101" data-person-name="Normal" data-status="Gast"
          data-height="1500" data-gear-rental="1"></div>
        <div class="person-block" draggable="true" data-block-entry="1"
          data-person-id="102" data-person-name="Sonder" data-status=""
          data-pricing-special-status-id="17" data-height="1500"></div>
      </td>
      <td><button class="copy-load-btn" data-load-id="1"></button>
        <button class="copy-selected-btn" data-load-id="1"></button></td>
    </tr></tbody></table>
    <select name="aircraft_id"><option data-seats="3" data-max-payload="1200" selected>Test</option></select>
    <select id="load_height_m"><option value="4000" selected>4000</option></select>
    <div id="payload_sum_display"></div>
    <table id="load-editor-table"><tbody>
      ${[1, 2, 3].map(seat => `
        <tr class="seat-row" data-seat="${seat}">
          <td><input class="person-input" data-seat="${seat}">
            <input id="seat_${seat}_person"></td>
          <td><select id="seat_${seat}_status_code" class="status-select"></select>
            <input id="seat_${seat}_pricing_special_status_id"></td>
          <td><select id="seat_${seat}_height_m" class="seat-height">
            <option value="1500">1500</option><option value="4000">4000</option></select></td>
        </tr>`).join("")}
    </tbody></table>`;
  const listScript = document.createElement("script");
  listScript.src = "list_source.js";
  await new Promise((resolve, reject) => {
    listScript.onload = resolve;
    listScript.onerror = reject;
    document.body.appendChild(listScript);
  });
  const sourceRows = document.querySelectorAll(".person-block");
  sourceRows.forEach(row => row.click());
  document.querySelector(".copy-selected-btn").click();
  const clipboard = JSON.parse(localStorage.getItem("manifest_load_clipboard_v1"));
  results.transferClipboard = clipboard.entries;
  const dragData = {};
  const dragEvent = new Event("dragstart", { cancelable: true });
  Object.defineProperty(dragEvent, "dataTransfer", {
    value: { setData: (type, value) => { dragData[type] = value; } }
  });
  sourceRows[0].dispatchEvent(dragEvent);
  results.transferDrag = JSON.parse(dragData["application/json"]).entries;

  t.setTransferLoadHeight(4000);
  t.setPricingSpecialStatusList([{ id: 17, name: "Ju-52" }]);
  window.fetch = async (url) => {
    if (url.startsWith("/loads/api/person/")) {
      const id = Number(url.split("/").pop());
      return { ok: true, json: async () => person({
        id, name: id === 102 ? "Sonder" : "Normal", is_tandem_guest: id === 102, weight_kg: 80
      }) };
    }
    if (url.startsWith("/loads/api/status/list")) {
      return { ok: true, json: async () => [{ code: "Gast", label: "Gast" }] };
    }
    throw new Error(`Unexpected transfer fetch URL: ${url}`);
  };
  const entriesToPaste = t.normalizeEntryArray(clipboard);
  await t.pasteClipboardIntoEditor();
  results.transferPayload = document.querySelector("#payload_sum_display").textContent;
  results.transferNormalOk = document.querySelector("#seat_1_person").value === entriesToPaste[0].personId;
  results.transferSpecialOk = document.querySelector("#seat_2_person").value === entriesToPaste[1].personId;
  results.transferSeats = [1, 2].map(seat => ({
    person: document.querySelector(`#seat_${seat}_person`).value,
    status: document.querySelector(`#seat_${seat}_status_code`).value,
    special: document.querySelector(`#seat_${seat}_pricing_special_status_id`).value,
    height: document.querySelector(`#seat_${seat}_height_m`).value,
    gear: !!document.querySelector(`#seat_${seat}_gear_rental_cb`)?.checked
  }));
  results.transferInactiveOk = await t.setSeatFromEntry(3, {
    personId: "101", status: "__pricing_special_status__:18", pricingSpecialStatusId: "18"
  });
  results.transferInactiveSeat = document.querySelector("#seat_3_person").value;
  sourceRows.forEach(row => row.classList.remove("person-selected"));
  const singleDragData = {};
  const singleDrag = new Event("dragstart", { cancelable: true });
  Object.defineProperty(singleDrag, "dataTransfer", {
    value: { setData: (type, value) => { singleDragData[type] = value; } }
  });
  sourceRows[0].dispatchEvent(singleDrag);
  t.bindSeatDropTargets();
  const drop = new Event("drop", { cancelable: true });
  Object.defineProperty(drop, "dataTransfer", {
    value: { getData: type => singleDragData[type] || "" }
  });
  document.querySelector('tr.seat-row[data-seat="3"]').dispatchEvent(drop);
  const dropDeadline = Date.now() + 5000;
  while (document.querySelector("#seat_3_status_code").value !== "Gast" && Date.now() < dropDeadline) {
    await new Promise(resolve => setTimeout(resolve, 10));
  }
  results.transferSingleDrop = {
    person: document.querySelector("#seat_3_person").value,
    status: document.querySelector("#seat_3_status_code").value,
    height: document.querySelector("#seat_3_height_m").value
  };
  for (const seat of [1, 2]) {
    document.querySelector(`#seat_${seat}_person`).value = "";
    document.querySelector(`.person-input[data-seat="${seat}"]`).value = "";
    document.querySelector(`#seat_${seat}_status_code`).value = "";
    document.querySelector(`#seat_${seat}_pricing_special_status_id`).value = "";
  }
  const packageDrop = new Event("drop", { cancelable: true });
  Object.defineProperty(packageDrop, "dataTransfer", {
    value: { getData: type => dragData[type] || "" }
  });
  document.querySelector('tr.seat-row[data-seat="1"]').dispatchEvent(packageDrop);
  const packageDeadline = Date.now() + 5000;
  while (document.querySelector("#seat_2_status_code").value !== "__pricing_special_status__:17" &&
         Date.now() < packageDeadline) {
    await new Promise(resolve => setTimeout(resolve, 10));
  }
  results.transferPackageDrop = [1, 2].map(seat => ({
    person: document.querySelector(`#seat_${seat}_person`).value,
    status: document.querySelector(`#seat_${seat}_status_code`).value,
    height: document.querySelector(`#seat_${seat}_height_m`).value
  }));
  results.transferLegacyPayload = t.normalizeEntryArray({
    personId: "101", status: "Gast", height: 1500, gearRental: true
  });
  results.transferCapacity = t.getBaseSeatCount();

  const aircraftSelect = document.querySelector('select[name="aircraft_id"]');
  aircraftSelect.innerHTML = `
    <option value="1" data-seats="3" data-max-payload="1200">Alt (3 Sitze)</option>
    <option value="2" data-seats="3" data-max-payload="800">Neu (3 Sitze)</option>
    <option value="3" data-seats="3" data-max-payload="">Unbekannt (3 Sitze)</option>`;
  const display = document.querySelector("#payload_sum_display");
  const payloadState = () => [display.textContent, display.className];
  const seat1 = document.querySelector("#seat_1_person");
  const seat2 = document.querySelector("#seat_2_person");
  const seat3 = document.querySelector("#seat_3_person");
  seat1.value = "1001";
  seat2.value = "";
  seat3.value = "";
  document.querySelector("#seat_1_status_code").value = "";
  t.setCachedPerson("1001", person({ id: 1001, weight_kg: 785 }));
  const payload = results.payloadDisplay = {};
  await t.updatePayloadSum();
  payload.normal = payloadState();
  t.setCachedPerson("1001", person({ id: 1001, weight_kg: 1065 }));
  await t.updatePayloadSum();
  payload.ninety = payloadState();
  payload.ninetyWarnings = t.computeWarnings([]);
  t.setCachedPerson("1001", person({ id: 1001, weight_kg: 1185 }));
  await t.updatePayloadSum();
  payload.limit = payloadState();
  t.setCachedPerson("1001", person({ id: 1001, weight_kg: 1235 }));
  await t.updatePayloadSum();
  payload.overload = payloadState();
  payload.overloadWarnings = t.computeWarnings([]);
  t.setCachedPerson("1001", person({ id: 1001, weight_kg: null }));
  await t.updatePayloadSum();
  payload.missingWeight = payloadState();
  t.setCachedPerson("1001", person({ id: 1001, weight_kg: 785 }));
  aircraftSelect.value = "3";
  await t.updatePayloadSum();
  payload.missingLimit = payloadState();
  aircraftSelect.value = "1";
  seat3.value = "1002";
  t.setCachedPerson("1002", person({ id: 1002, weight_kg: 75 }));
  await t.afterSeatChange({ refreshStatuses: false });
  payload.extraSeat = payloadState();
  seat3.value = "";
  await t.afterSeatChange({ refreshStatuses: false });
  payload.removedSeat = payloadState();
  t.bindAircraftSeatVisibility();
  aircraftSelect.value = "2";
  aircraftSelect.dispatchEvent(new Event("change"));
  await new Promise(resolve => setTimeout(resolve, 0));
  payload.aircraftChanged = payloadState();
  window.fetch = async () => ({ ok: true, json: async () => [{ id: 1001, weight_kg: 900 }] });
  await t.refreshPayloadWeights();
  payload.refreshedWeight = payloadState();
  window.fetch = async () => ({ ok: false, status: 503 });
  await t.refreshPayloadWeights();
  payload.refreshFailure = payloadState();
  window.fetch = async () => ({ ok: true, json: async () => [{ id: 1001, weight_kg: 900 }] });
  await t.refreshPayloadWeights();
  payload.refreshRecovered = payloadState();
  let resolvePerson;
  window.fetch = () => new Promise(resolve => { resolvePerson = resolve; });
  seat1.value = "9999";
  const staleCalculation = t.updatePayloadSum();
  seat1.value = "1001";
  await t.updatePayloadSum();
  resolvePerson({ ok: true, json: async () => person({ id: 9999, weight_kg: 2000 }) });
  await staleCalculation;
  payload.race = payloadState();

  const payloadRows = document.querySelector("#load-editor-table tbody");
  for (let seat = 4; seat <= 12; seat++) {
    payloadRows.insertAdjacentHTML("beforeend",
      `<tr class="seat-row" data-seat="${seat}"><td><input id="seat_${seat}_person"></td></tr>`);
  }
  aircraftSelect.value = "1";
  for (let seat = 1; seat <= 12; seat++) {
    document.querySelector(`#seat_${seat}_person`).value = seat <= 8 ? String(2000 + seat) : "";
    t.setCachedPerson(String(2000 + seat), person({ id: 2000 + seat, weight_kg: 85 }));
  }
  await t.updatePayloadSum();
  payload.eightJumpers = payloadState();
  for (let seat = 1; seat <= 12; seat++) {
    document.querySelector(`#seat_${seat}_person`).value = String(2000 + seat);
    t.setCachedPerson(String(2000 + seat), person({ id: 2000 + seat, weight_kg: 75 }));
  }
  await t.updatePayloadSum();
  payload.twelveJumpers = payloadState();
  for (let seat = 1; seat <= 12; seat++) {
    document.querySelector(`#seat_${seat}_person`).value = seat <= 10 ? String(2000 + seat) : "";
    t.setCachedPerson(String(2000 + seat), person({ id: 2000 + seat, weight_kg: 110 }));
  }
  await t.updatePayloadSum();
  payload.tenJumpers = payloadState();

  display.dataset.payloadStatic = "1";
  display.textContent = "Archiv-Snapshot";
  display.className = "fw-bold payload-yellow";
  let archiveFetches = 0;
  window.fetch = async () => { archiveFetches++; throw new Error("Archiv darf nicht aktualisiert werden"); };
  await t.updatePayloadSum();
  await t.refreshPayloadWeights();
  payload.archive = [...payloadState(), archiveFetches];

  document.querySelector("#result").textContent = JSON.stringify(results);
})();
