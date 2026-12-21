(function () {
  "use strict";
  const frame = document.getElementById("preview-frame");
  const dims = document.getElementById("dims-label");
  let w = 390;
  let h = 844;
  function applySize() {
    frame.width = w;
    frame.height = h;
    dims.textContent = w + " \u00d7 " + h + " px";
  }
  document.querySelectorAll("[data-w]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      document.querySelectorAll("[data-w]").forEach(function (b) {
        b.classList.remove("active");
      });
      btn.classList.add("active");
      w = Number(btn.dataset.w);
      h = Number(btn.dataset.h);
      applySize();
    });
  });
  document.getElementById("rotate-btn")?.addEventListener("click", function () {
    const tmp = w;
    w = h;
    h = tmp;
    applySize();
  });
  document.getElementById("reload-btn")?.addEventListener("click", function () {
    frame.contentWindow.location.reload();
  });
})();
