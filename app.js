// =========================================================
// EJE GLOBAL — Script ligero para sitio multipágina estático
// =========================================================

// 1. Tema claro / oscuro persistente
(function initTheme() {
  const root = document.documentElement;
  const saved = localStorage.getItem("eje-theme") || "light";
  root.setAttribute("data-theme", saved);

  const btn = document.getElementById("theme-toggle");
  if (!btn) return;

  const updateLabel = (theme) => {
    btn.textContent = theme === "dark" ? "☀ Modo Claro" : "☾ Modo Oscuro";
  };
  updateLabel(saved);

  btn.addEventListener("click", () => {
    const next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
    root.setAttribute("data-theme", next);
    localStorage.setItem("eje-theme", next);
    updateLabel(next);
  });
})();

// 2. Menú móvil
(function initMobileMenu() {
  const toggle = document.getElementById("menu-toggle");
  const nav = document.getElementById("main-nav");
  if (!toggle || !nav) return;

  toggle.addEventListener("click", () => {
    const open = nav.classList.toggle("open");
    toggle.setAttribute("aria-expanded", String(open));
  });
})();

// 3. Selector interactivo de Puntos Críticos (en puntos-criticos.html)
(function initChokepoints() {
  const panel = document.getElementById("choke-panel");
  const buttons = document.querySelectorAll(".choke-btn");
  if (!panel || !buttons.length) return;

  const DATA = {
    malaca: {
      code: "NODO 01 · SUDESTE ASIÁTICO",
      title: "Estrecho de Malaca",
      summary: "Paso de ~800 km entre la península Malaya y Sumatra. Es la vía marítima más corta entre el océano Índico y el Pacífico.",
      flow: "~30% del comercio marítimo global y >20M barriles/día",
      risk: "Congestión extrema, piratería y tensiones navales en Asia Oriental",
      actors: "Singapur, Malasia, Indonesia, China, EE. UU., Japón, India"
    },
    ormuz: {
      code: "NODO 02 · GOLFO PÉRSICO",
      title: "Estrecho de Ormuz",
      summary: "Conecta el golfo Pérsico con el golfo de Omán. En su punto más estrecho mide apenas unos 39 kilómetros.",
      flow: "~20% del petróleo mundial y gran parte del GNL catarí",
      risk: "Cierres parciales, minas navales y escaladas regionales",
      actors: "Irán, Omán, Arabia Saudita, EAU, Catar"
    },
    suez: {
      code: "NODO 03 · EGIPTO / MAR ROJO",
      title: "Canal de Suez y Bab el-Mandeb",
      summary: "Eje marítimo que une el Mediterráneo con el océano Índico, evitando rodear África por el Cabo de Buena Esperanza.",
      flow: "~12% del comercio mundial y ~30% del tráfico de contenedores",
      risk: "Inseguridad en el Mar Rojo y desvíos de +10 a 14 días",
      actors: "Egipto, Yemen, Arabia Saudita, Unión Europea"
    },
    panama: {
      code: "NODO 04 · CENTROAMÉRICA",
      title: "Canal de Panamá",
      summary: "Vía interoceánica de 82 km que conecta el Atlántico con el Pacífico mediante esclusas alimentadas por agua dulce.",
      flow: "~5% del comercio marítimo global",
      risk: "Sequías asociadas a El Niño que reducen el calado disponible",
      actors: "Panamá, Estados Unidos, China, economías de Asia y Sudamérica"
    }
  };

  function render(key) {
    const item = DATA[key];
    if (!item) return;
    panel.innerHTML = `
      <span class="kicker">${item.code}</span>
      <h3>${item.title}</h3>
      <p>${item.summary}</p>
      <div class="choke-stats">
        <div>
          <span class="kicker">FLUJO ESTRATÉGICO</span>
          <p><strong>${item.flow}</strong></p>
        </div>
        <div>
          <span class="kicker">VECTOR DE RIESGO</span>
          <p><strong>${item.risk}</strong></p>
        </div>
      </div>
      <p class="meta-line">ACTORES CLAVE: ${item.actors}</p>
    `;
  }

  buttons.forEach((btn) => {
    btn.addEventListener("click", () => {
      buttons.forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      render(btn.dataset.choke);
    });
  });

  render("malaca");
})();

// 4. Boletín estático
(function initNewsletter() {
  const form = document.getElementById("newsletter-form");
  const email = document.getElementById("email-input");
  const feedback = document.getElementById("form-feedback");
  if (!form || !email || !feedback) return;

  form.addEventListener("submit", (e) => {
    e.preventDefault();
    const val = email.value.trim();
    if (!val) return;
    feedback.textContent = `Registro simulado para ${val}. Conecta Formspree o Buttondown para envíos reales en GitHub Pages.`;
    form.reset();
  });
})();

// 5. Filtro instantáneo por texto e idioma en secciones regionales y Agenda Global
(function initRegionFilter() {
  const grid = document.getElementById("region-articles-grid");
  const input = document.getElementById("region-search");
  if (!grid || !input) return;

  const cards = Array.from(grid.querySelectorAll(".editorial-card"));
  const pills = Array.from(document.querySelectorAll(".filter-pill"));
  const counter = document.getElementById("region-count");
  const emptyMsg = document.getElementById("region-filter-empty");
  let activeLang = "all";

  const applyFilter = () => {
    const q = input.value.trim().toLowerCase();
    let visible = 0;
    cards.forEach((card) => {
      const text = card.dataset.search || "";
      const lang = card.dataset.lang || "es";
      const langCode = card.dataset.langCode || lang;
      const matchText = !q || text.includes(q);
      const matchLang =
        activeLang === "all" ||
        activeLang === lang ||
        activeLang === langCode;
      const show = matchText && matchLang;
      card.hidden = !show;
      if (show) visible += 1;
    });
    if (counter) {
      counter.textContent = `${visible} ${visible === 1 ? "análisis" : "análisis"}`;
    }
    if (emptyMsg) {
      emptyMsg.hidden = visible > 0;
    }
  };

  input.addEventListener("input", applyFilter);
  pills.forEach((pill) => {
    pill.addEventListener("click", () => {
      pills.forEach((p) => p.classList.remove("active"));
      pill.classList.add("active");
      activeLang = pill.dataset.langFilter || "all";
      applyFilter();
    });
  });
})();
