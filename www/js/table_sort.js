// Client-seitige Spaltensortierung für Evaluationstabellen (per Event-Delegation)
(function () {
  function getCellSortValue(row, colIndex) {
    var cell = row.children[colIndex];
    if (!cell) return "";
    var attr = cell.getAttribute("data-sort");
    return attr !== null ? attr : (cell.textContent || "").trim();
  }

  document.addEventListener("click", function (ev) {
    var th = ev.target && ev.target.closest ? ev.target.closest("table.mi-sortable-table thead th[data-sort-type]") : null;
    if (!th) return;

    var table = th.closest("table.mi-sortable-table");
    if (!table) return;
    var tbody = table.querySelector("tbody");
    if (!tbody) return;

    var headers = Array.prototype.slice.call(th.parentElement.children);
    var colIndex = headers.indexOf(th);
    if (colIndex < 0) return;

    var sortType = th.getAttribute("data-sort-type") || "text";
    var curDir = th.getAttribute("data-sort-dir") || "";
    var nextDir = curDir === "asc" ? "desc" : "asc";

    headers.forEach(function (h) {
      if (h !== th) h.removeAttribute("data-sort-dir");
    });
    th.setAttribute("data-sort-dir", nextDir);

    var rows = Array.prototype.slice.call(tbody.querySelectorAll("tr"));
    // Hinweis-Zeile (colspan) nicht sortieren
    if (rows.length === 1 && rows[0].children.length === 1 && rows[0].children[0].hasAttribute("colspan")) {
      return;
    }

    rows.sort(function (a, b) {
      var va = getCellSortValue(a, colIndex);
      var vb = getCellSortValue(b, colIndex);

      if (sortType === "num") {
        var na = va === "" ? NaN : Number(va);
        var nb = vb === "" ? NaN : Number(vb);
        var aValid = Number.isFinite(na);
        var bValid = Number.isFinite(nb);
        if (!aValid && !bValid) return 0;
        if (!aValid) return 1;
        if (!bValid) return -1;
        return nextDir === "asc" ? na - nb : nb - na;
      }

      var cmp = String(va).localeCompare(String(vb), "de", { sensitivity: "base" });
      return nextDir === "asc" ? cmp : -cmp;
    });

    rows.forEach(function (r) {
      tbody.appendChild(r);
    });
  });
})();
