// Drag-and-Drop Brücke für die PDF-Dropzone auf das Shiny input_file Element
(function () {
  function initMorgeninfoDropzone() {
    const zone = document.getElementById("pdf-dropzone");
    const fileInput = document.getElementById("pdf_upload");
    if (!zone || !fileInput || zone.dataset.bound === "1") {
      return;
    }
    zone.dataset.bound = "1";

    zone.addEventListener("click", function (e) {
      if (e.target && e.target.closest("input, label, .btn")) {
        return;
      }
      fileInput.click();
    });

    ["dragenter", "dragover"].forEach(function (evtName) {
      zone.addEventListener(evtName, function (e) {
        e.preventDefault();
        e.stopPropagation();
        zone.classList.add("is-dragover");
      });
    });

    ["dragleave", "dragend"].forEach(function (evtName) {
      zone.addEventListener(evtName, function (e) {
        e.preventDefault();
        e.stopPropagation();
        zone.classList.remove("is-dragover");
      });
    });

    zone.addEventListener("drop", function (e) {
      e.preventDefault();
      e.stopPropagation();
      zone.classList.remove("is-dragover");

      const files = e.dataTransfer && e.dataTransfer.files;
      if (!files || files.length === 0) {
        return;
      }

      const dt = new DataTransfer();
      for (let i = 0; i < files.length; i++) {
        dt.items.add(files[i]);
      }
      fileInput.files = dt.files;
      fileInput.dispatchEvent(new Event("change", { bubbles: true }));
    });
  }

  document.addEventListener("DOMContentLoaded", initMorgeninfoDropzone);
  const observer = new MutationObserver(initMorgeninfoDropzone);
  observer.observe(document.documentElement, { childList: true, subtree: true });
})();
