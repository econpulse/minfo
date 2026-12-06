// Client-seitige Filter-Steuerung (Debouncing, Clear-Button, Kalender-Picker, Reset-Handler)
(function () {
  let searchTimer = null;

  const MONTH_NAMES = [
    "Januar",
    "Februar",
    "März",
    "April",
    "Mai",
    "Juni",
    "Juli",
    "August",
    "September",
    "Oktober",
    "November",
    "Dezember",
  ];
  const WEEKDAYS = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"];

  const calState = {
    dates: [],
    dateSet: new Set(),
    months: [],
    selected: "__all__",
    viewMonthIdx: 0,
    isOpen: false,
  };

  function setShinyInput(name, val, priorityEvent) {
    if (window.Shiny && window.Shiny.setInputValue) {
      if (priorityEvent) {
        window.Shiny.setInputValue(name, val, { priority: "event" });
      } else {
        window.Shiny.setInputValue(name, val);
      }
    }
  }

  function formatChDate(iso) {
    if (!iso || iso === "__all__") return "Alle";
    const parts = iso.split("-");
    if (parts.length !== 3) return iso;
    return parts[2] + "." + parts[1] + "." + parts[0];
  }

  function updateDateTriggerLabel() {
    const lbl = document.getElementById("filter_date_label");
    if (lbl) {
      lbl.textContent = formatChDate(calState.selected);
    }
  }

  function closeCalendar() {
    const pop = document.getElementById("filter_date_popover");
    const btn = document.getElementById("filter_date_btn");
    calState.isOpen = false;
    if (pop) pop.style.display = "none";
    if (btn) btn.setAttribute("aria-expanded", "false");
  }

  function openCalendar() {
    syncCalendarFromDom();
    const pop = document.getElementById("filter_date_popover");
    const btn = document.getElementById("filter_date_btn");
    if (!pop || !btn) return;

    if (calState.selected && calState.selected !== "__all__") {
      const m = calState.selected.slice(0, 7);
      const idx = calState.months.indexOf(m);
      if (idx !== -1) calState.viewMonthIdx = idx;
    } else if (calState.months.length > 0 && calState.viewMonthIdx >= calState.months.length) {
      calState.viewMonthIdx = calState.months.length - 1;
    }

    renderCalendar();
    calState.isOpen = true;
    pop.style.display = "block";
    btn.setAttribute("aria-expanded", "true");
  }

  function renderCalendar() {
    const pop = document.getElementById("filter_date_popover");
    if (!pop) return;

    if (calState.months.length === 0) {
      pop.innerHTML =
        '<div class="mi-cal-empty">Keine Ausgaben im gewählten Zeitraum.</div>' +
        '<div class="mi-cal-footer">' +
        '<button type="button" class="mi-cal-all-btn" data-action="all">Alle Daten</button>' +
        "</div>";
      bindPopoverEvents(pop);
      return;
    }

    const idx = Math.max(0, Math.min(calState.viewMonthIdx, calState.months.length - 1));
    calState.viewMonthIdx = idx;
    const ym = calState.months[idx];
    const [yearStr, monthStr] = ym.split("-");
    const year = parseInt(yearStr, 10);
    const month = parseInt(monthStr, 10); // 1-12
    const title = MONTH_NAMES[month - 1] + " " + year;

    const firstDay = new Date(year, month - 1, 1);
    const startOffset = (firstDay.getDay() + 6) % 7; // Monday = 0
    const daysInMonth = new Date(year, month, 0).getDate();

    let gridHtml = "";
    for (let i = 0; i < WEEKDAYS.length; i++) {
      gridHtml += '<div class="mi-cal-wd">' + WEEKDAYS[i] + "</div>";
    }
    for (let i = 0; i < startOffset; i++) {
      gridHtml += '<div class="mi-cal-pad"></div>';
    }
    for (let d = 1; d <= daysInMonth; d++) {
      const dd = d < 10 ? "0" + d : "" + d;
      const iso = ym + "-" + dd;
      const hasIssue = calState.dateSet.has(iso);
      const isSelected = iso === calState.selected;
      if (hasIssue) {
        const cls = isSelected ? "mi-cal-day is-available is-selected" : "mi-cal-day is-available";
        gridHtml +=
          '<button type="button" class="' +
          cls +
          '" data-date="' +
          iso +
          '" title="Morgeninfo vom ' +
          formatChDate(iso) +
          '">' +
          d +
          "</button>";
      } else {
        gridHtml +=
          '<button type="button" class="mi-cal-day is-disabled" disabled aria-disabled="true">' +
          d +
          "</button>";
      }
    }

    const prevDisabled = idx <= 0 ? " disabled" : "";
    const nextDisabled = idx >= calState.months.length - 1 ? " disabled" : "";
    const allCls = calState.selected === "__all__" ? "mi-cal-all-btn is-active" : "mi-cal-all-btn";

    pop.innerHTML =
      '<div class="mi-cal-header">' +
      '<button type="button" class="mi-cal-nav" data-dir="-1" title="Vorheriger Monat"' +
      prevDisabled +
      ">‹</button>" +
      '<span class="mi-cal-month-title">' +
      title +
      "</span>" +
      '<button type="button" class="mi-cal-nav" data-dir="1" title="Nächster Monat"' +
      nextDisabled +
      ">›</button>" +
      "</div>" +
      '<div class="mi-cal-grid">' +
      gridHtml +
      "</div>" +
      '<div class="mi-cal-footer">' +
      '<button type="button" class="' +
      allCls +
      '" data-action="all">Alle Daten</button>' +
      '<span class="mi-cal-legend"><span class="mi-cal-dot"></span> Ausgabe</span>' +
      "</div>";

    bindPopoverEvents(pop);
  }

  function bindPopoverEvents(pop) {
    pop.querySelectorAll(".mi-cal-nav").forEach(function (navBtn) {
      navBtn.addEventListener("click", function (e) {
        e.stopPropagation();
        const dir = parseInt(navBtn.getAttribute("data-dir") || "0", 10);
        const nextIdx = calState.viewMonthIdx + dir;
        if (nextIdx >= 0 && nextIdx < calState.months.length) {
          calState.viewMonthIdx = nextIdx;
          renderCalendar();
        }
      });
    });

    pop.querySelectorAll(".mi-cal-day.is-available").forEach(function (dayBtn) {
      dayBtn.addEventListener("click", function (e) {
        e.stopPropagation();
        const iso = dayBtn.getAttribute("data-date");
        if (!iso) return;
        calState.selected = iso;
        updateDateTriggerLabel();
        closeCalendar();
        setShinyInput("filter_date", iso, true);
      });
    });

    const allBtn = pop.querySelector('[data-action="all"]');
    if (allBtn) {
      allBtn.addEventListener("click", function (e) {
        e.stopPropagation();
        calState.selected = "__all__";
        updateDateTriggerLabel();
        closeCalendar();
        setShinyInput("filter_date", "__all__", true);
      });
    }
  }

  function updateCalendarDates(payload) {
    const dates = Array.isArray(payload && payload.dates) ? payload.dates : [];
    const selected = (payload && payload.selected) || "__all__";
    calState.dates = dates.slice();
    calState.dateSet = new Set(dates);

    const monthSet = new Set();
    for (let i = 0; i < dates.length; i++) {
      if (typeof dates[i] === "string" && dates[i].length >= 7) {
        monthSet.add(dates[i].slice(0, 7));
      }
    }
    calState.months = Array.from(monthSet).sort();
    calState.selected = selected;
    if (calState.months.length > 0) {
      if (selected !== "__all__" && calState.months.indexOf(selected.slice(0, 7)) !== -1) {
        calState.viewMonthIdx = calState.months.indexOf(selected.slice(0, 7));
      } else {
        calState.viewMonthIdx = calState.months.length - 1;
      }
    } else {
      calState.viewMonthIdx = 0;
    }

    updateDateTriggerLabel();
    if (calState.isOpen) {
      renderCalendar();
    }
  }

  function updateClearVisibility(val) {
    const clr = document.getElementById("filter_keyword_clear");
    if (clr) {
      clr.style.display = val ? "flex" : "none";
    }
  }

  function syncCalendarFromDom() {
    const dataEl = document.getElementById("mi-cal-data");
    if (dataEl) {
      const rawDates = dataEl.getAttribute("data-dates") || "[]";
      const sel = dataEl.getAttribute("data-selected") || "__all__";
      if (dataEl.dataset.synced === rawDates + "|" + sel) {
        return;
      }
      dataEl.dataset.synced = rawDates + "|" + sel;
      try {
        const parsed = JSON.parse(rawDates);
        updateCalendarDates({ dates: parsed, selected: sel });
        return;
      } catch (_err) {
        // fallback below
      }
    }
    const pop = document.getElementById("filter_date_popover");
    if (pop && !pop.dataset.initSynced) {
      const initRaw = (pop.getAttribute("data-init-dates") || "").trim();
      pop.dataset.initSynced = "1";
      if (initRaw) {
        const initDates = initRaw
          .split(",")
          .map(function (s) {
            return s.trim();
          })
          .filter(Boolean);
        if (initDates.length > 0 && calState.dates.length === 0) {
          updateCalendarDates({ dates: initDates, selected: calState.selected || "__all__" });
        }
      }
    }
  }

  const selectizePrevValues = {};

  function ensureSelectizeCloseRestore(id, s) {
    if (s._miCloseBound) return;
    s._miCloseBound = true;
    s.on("dropdown_open", function () {
      const cur = s.getValue();
      if (cur) {
        selectizePrevValues[id] = cur;
      }
    });
    s.on("dropdown_close", function () {
      if (s.items.length === 0 && selectizePrevValues[id]) {
        s.setValue(selectizePrevValues[id], true);
      }
    });
  }

  document.addEventListener(
    "keydown",
    function (e) {
      if (!e.key || e.key.length !== 1 || e.ctrlKey || e.metaKey || e.altKey) {
        return;
      }
      const target = e.target;
      if (!target || !target.closest) return;
      const ctrl = target.closest(".selectize-control");
      if (!ctrl) return;
      const container = ctrl.closest(".shiny-input-container");
      const selectEl = container && container.querySelector("select#filter_author, select#filter_company");
      const s = selectEl && selectEl.selectize;
      if (!s) return;

      ensureSelectizeCloseRestore(selectEl.id, s);

      if (s.items.length > 0) {
        e.preventDefault();
        e.stopPropagation();
        const cur = s.getValue();
        if (cur) {
          selectizePrevValues[selectEl.id] = cur;
        }
        s.clear(true);
        s.showInput();
        s.setTextboxValue(e.key);
        s.lastValue = e.key;
        s.onSearchChange(e.key);
        s.refreshOptions(true);
        s.trigger("type", e.key);
        if (s.$control_input && s.$control_input[0]) {
          s.$control_input[0].focus();
        }
      }
    },
    true
  );

  function restoreRatingTableScroll() {
    const wrap = document.querySelector(".mi-rating-table-wrap");
    if (!wrap || wrap.dataset.scrollRestored === "1") return;
    wrap.dataset.scrollRestored = "1";
    if (typeof window._miRatingScrollTop === "number" && window._miRatingScrollTop > 0) {
      wrap.scrollTop = window._miRatingScrollTop;
    }
    const selRow = wrap.querySelector("tr.is-selected-row");
    if (selRow) {
      const wrapRect = wrap.getBoundingClientRect();
      const rowRect = selRow.getBoundingClientRect();
      if (rowRect.top < wrapRect.top || rowRect.bottom > wrapRect.bottom) {
        selRow.scrollIntoView({ block: "nearest" });
      }
    }
  }

  function initMorgeninfoFilters() {
    syncCalendarFromDom();
    restoreRatingTableScroll();
    const inp = document.getElementById("filter_keyword");
    const clr = document.getElementById("filter_keyword_clear");
    const resetBtn = document.getElementById("filter_reset_btn");
    const dateBtn = document.getElementById("filter_date_btn");

    if (dateBtn && dateBtn.dataset.bound !== "1") {
      dateBtn.dataset.bound = "1";
      dateBtn.addEventListener("click", function (e) {
        e.stopPropagation();
        if (calState.isOpen) {
          closeCalendar();
        } else {
          openCalendar();
        }
      });
    }

    if (inp && inp.dataset.bound !== "1") {
      inp.dataset.bound = "1";

      inp.addEventListener("input", function () {
        clearTimeout(searchTimer);
        const val = inp.value;
        updateClearVisibility(val);
        searchTimer = setTimeout(function () {
          setShinyInput("filter_keyword", val, false);
        }, 280);
      });

      inp.addEventListener("keydown", function (e) {
        if (e.key === "Enter") {
          clearTimeout(searchTimer);
          setShinyInput("filter_keyword", inp.value, true);
        } else if (e.key === "Escape") {
          clearTimeout(searchTimer);
          inp.value = "";
          updateClearVisibility("");
          setShinyInput("filter_keyword", "", true);
        }
      });
    }

    if (clr && clr.dataset.bound !== "1") {
      clr.dataset.bound = "1";
      clr.addEventListener("click", function () {
        clearTimeout(searchTimer);
        if (inp) {
          inp.value = "";
          inp.focus();
        }
        updateClearVisibility("");
        setShinyInput("filter_keyword", "", true);
      });
    }

    if (resetBtn && resetBtn.dataset.bound !== "1") {
      resetBtn.dataset.bound = "1";
      resetBtn.addEventListener("click", function () {
        clearTimeout(searchTimer);
        if (inp) {
          inp.value = "";
        }
        updateClearVisibility("");
        calState.selected = "__all__";
        updateDateTriggerLabel();
        closeCalendar();
        setShinyInput("filter_keyword", "", false);
        setShinyInput("filter_date", "__all__", false);
        setShinyInput("reset_filters", Date.now(), true);
      });
    }
  }

  document.addEventListener("click", function (e) {
    if (!calState.isOpen) return;
    const wrapper = e.target && e.target.closest && e.target.closest(".mi-cal-wrapper");
    if (!wrapper) {
      closeCalendar();
    }
  });

  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && calState.isOpen) {
      closeCalendar();
    }
  });

  function registerShinyHandlers() {
    if (!window.Shiny || !window.Shiny.addCustomMessageHandler) return;
    if (window._miFilterHandlersBound) return;
    window._miFilterHandlersBound = true;

    window.Shiny.addCustomMessageHandler("mi-reset-keyword", function () {
      clearTimeout(searchTimer);
      const inp = document.getElementById("filter_keyword");
      if (inp) {
        inp.value = "";
      }
      updateClearVisibility("");
      calState.selected = "__all__";
      updateDateTriggerLabel();
      closeCalendar();
      setShinyInput("filter_keyword", "", false);
      setShinyInput("filter_date", "__all__", false);
    });

    window.Shiny.addCustomMessageHandler("mi-calendar-dates", function (payload) {
      updateCalendarDates(payload);
    });
  }

  document.addEventListener("DOMContentLoaded", initMorgeninfoFilters);
  document.addEventListener("shiny:connected", function () {
    initMorgeninfoFilters();
    registerShinyHandlers();
    const inp = document.getElementById("filter_keyword");
    setShinyInput("filter_keyword", inp ? inp.value : "", false);
    setShinyInput("filter_date", calState.selected || "__all__", false);
  });
  registerShinyHandlers();

  const observer = new MutationObserver(initMorgeninfoFilters);
  observer.observe(document.documentElement, { childList: true, subtree: true });
})();
