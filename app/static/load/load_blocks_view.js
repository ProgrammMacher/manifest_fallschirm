// C:\manifest_fallschirm\app\static\load\load_blocks_view.js
// READ-ONLY Block-Färbung für LISTE & DETAIL
// - Keine Requests, keine Datenänderung, keine Form-Interaktion
// - Setzt nur CSS-Klassen: tandem-seat(-n) und instruction-seat(-n)
// - Nutzt vorhandene data-Attribute (wird von Templates gesetzt)
(async () => {
  "use strict";
  const blockAlgorithms = await import("./load_block_algorithms.js");
  blockAlgorithms.configureStatusGroupsFromDocument();
  const TANDEM_PALETTE_SIZE = 10;
  // ✅ Konsistent zum Backend: 5 Gelbtöne rotierend für Instruction-Blöcke
  const INSTRUCTION_PALETTE_SIZE = 5;

  function clearBlockClasses(el) {
    if (!el || !el.classList) return;
    const rm = [];
    el.classList.forEach((c) => {
      if (
        c === "tandem-seat" ||
        c.startsWith("tandem-seat-") ||
        c === "instruction-seat" ||
        c.startsWith("instruction-seat-")
      ) rm.push(c);
    });
    rm.forEach((c) => el.classList.remove(c));
  }

  function hasAnyBlockClass(el, base) {
    if (!el || !el.classList) return false;
    if (el.classList.contains(base)) return true;
    for (const c of el.classList) {
      if (c.startsWith(base + "-")) return true;
    }
    return false;
  }

  function addBlockClasses(el, base, idx, { skipIfAlready = false } = {}) {
    if (!el || !el.classList) return;
    if (skipIfAlready && hasAnyBlockClass(el, base)) return;
    el.classList.add(base);
    el.classList.add(`${base}-${idx}`);
  }

  function parseEntries(scopeEl) {
    const nodes = scopeEl.querySelectorAll("[data-block-entry='1']");
    const out = [];
    nodes.forEach((el) => {
      const seat = parseInt(el.dataset.seat || "", 10);
      const status = (el.dataset.blockStatus || el.dataset.status || "").trim();
      const personId = (el.dataset.personId || "").trim();
      const height = parseInt(el.dataset.height || "0", 10);
      if (!Number.isFinite(seat) || !status) return;
      out.push({
        seat,
        status,
        personId,
        height,
        isSpecialStatus: el.dataset.specialStatus === "1",
        el,
      });
    });
    out.sort((a, b) => a.seat - b.seat);
    return out;
  }

  function applyForScope(scopeEl) {
    const entries = parseEntries(scopeEl);
    if (!entries.length) return;

    // Reset
    entries.forEach((e) => clearBlockClasses(e.el));
    const bySeat = new Map(entries.map((e) => [e.seat, e.el]));

    // Tandem anwenden
    const tandemBlocks = blockAlgorithms.computeTandemBlocks(entries);
    const tandemSeats = new Set();
    tandemBlocks.forEach((b) => b.forEach((s) => tandemSeats.add(s)));
    tandemBlocks.forEach((seats, i) => {
      const idx = (i % TANDEM_PALETTE_SIZE) + 1;
      seats.forEach((seat) => addBlockClasses(bySeat.get(seat), "tandem-seat", idx));
    });

    // Instruction anwenden (Schüler->Lehrer)
    const instr = blockAlgorithms.computeInstructionBlocks(entries, tandemSeats);
    let blockNo = 0;

    instr.blocks.forEach((seats) => {
      blockNo++;
      const idx = ((blockNo - 1) % INSTRUCTION_PALETTE_SIZE) + 1;
      seats.forEach((seat) =>
        addBlockClasses(bySeat.get(seat), "instruction-seat", idx, { skipIfAlready: true })
      );
    });

    // ✅ Schüler generell gelb darstellen, auch ohne erkannten Lehrer-Block
    instr.studentSeats.forEach((sSeat) => {
      const el = bySeat.get(sSeat);
      if (!el) return;
      if (hasAnyBlockClass(el, "tandem-seat")) return;
      if (!hasAnyBlockClass(el, "instruction-seat")) {
        addBlockClasses(el, "instruction-seat", 1);
      }
    });
  }

  function run() {
    const scopes = document.querySelectorAll("[data-block-scope='load']");
    if (!scopes.length) return;
    // defensive: niemals UI blockieren, keine Exceptions nach außen
    requestAnimationFrame(() => {
      scopes.forEach((scope) => {
        try {
          applyForScope(scope);
        } catch (e) {
          console.warn("load_blocks_view.js: Fehler bei Block-Färbung (ignoriert):", e);
        }
      });
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", run);
  } else {
    run();
  }
  
  
    // ------------------------------------------------------------
  // 🔄 Öffentliche Refresh-Funktion (Option B)
  // ------------------------------------------------------------
  // Diese Funktion erlaubt es, die Block-Färbung erneut auszuführen,
  // z.B. nach HTMX-Updates, AJAX-Reloads oder dynamischen DOM-Änderungen.
  //
  // Sie ist vollständig stabil:
  // - keine doppelten Klassen
  // - keine Nebenwirkungen
  // - keine Requests
  // - keine Abhängigkeiten vom Editor
  // - defensive Fehlerbehandlung
  //
  // Aufruf:
  //    refreshLoadBlockColors();              // gesamte Seite
  //    refreshLoadBlockColors(containerEl);   // nur bestimmter Bereich
  //
  window.refreshLoadBlockColors = function refreshLoadBlockColors(root) {
    try {
      const scopeRoot = root || document;
      const scopes = scopeRoot.querySelectorAll("[data-block-scope='load']");
      if (!scopes.length) return;

      requestAnimationFrame(() => {
        scopes.forEach((scope) => {
          try {
            applyForScope(scope);
          } catch (e) {
            console.warn("refreshLoadBlockColors: Fehler (ignoriert):", e);
          }
        });
      });
    } catch (e) {
      console.warn("refreshLoadBlockColors: globaler Fehler (ignoriert):", e);
    }
  };

  
  
})();
