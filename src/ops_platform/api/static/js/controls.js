import { h } from "./dom.js";
import { LANGUAGES, languageInfo, language, onLanguageChange, setLanguage, t } from "./i18n.js";
import { theme, toggleTheme } from "./theme.js";

function flag(code, cls = "flag") {
  return h("img", { class: cls, src: `/ui/flags/${languageInfo(code).flag}.svg`, alt: "" });
}

/** Selector de idioma con bandera. Se alimenta de LANGUAGES: añadir un idioma no requiere cambios. */
export function languageSelector() {
  const button = h("button", {
    type: "button",
    class: "btn btn-ghost lang-button",
    "aria-haspopup": "listbox",
    "aria-expanded": "false",
  });
  const menu = h("ul", { class: "lang-menu", role: "listbox", hidden: true });
  const root = h("div", { class: "lang" }, button, menu);

  const close = () => {
    menu.hidden = true;
    button.setAttribute("aria-expanded", "false");
  };
  const render = () => {
    const info = languageInfo();
    button.replaceChildren(flag(language()), h("span", {}, info.code.toUpperCase()));
    button.setAttribute("title", t("lang.label"));
    button.setAttribute("aria-label", t("lang.label"));
    menu.replaceChildren(
      ...LANGUAGES.map((l) =>
        h(
          "li",
          { role: "option", "aria-selected": String(l.code === language()) },
          h(
            "button",
            {
              type: "button",
              class: "lang-option",
              onClick: async () => {
                close();
                await setLanguage(l.code);
              },
            },
            flag(l.code),
            h("span", {}, l.name),
          ),
        ),
      ),
    );
  };
  button.addEventListener("click", (event) => {
    event.stopPropagation();
    menu.hidden = !menu.hidden;
    button.setAttribute("aria-expanded", String(!menu.hidden));
  });
  document.addEventListener("click", close);
  document.addEventListener("keydown", (event) => event.key === "Escape" && close());
  onLanguageChange(render);
  render();
  return root;
}

const SUN =
  "M12 4V2m0 20v-2m8-8h2M2 12h2m13.66-5.66 1.41-1.41M4.93 19.07l1.41-1.41m0-11.32L4.93 4.93m14.14 14.14-1.41-1.41M12 7a5 5 0 1 0 0 10 5 5 0 0 0 0-10Z";
const MOON = "M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8Z";

function icon(path) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("class", "icon");
  svg.setAttribute("aria-hidden", "true");
  const p = document.createElementNS("http://www.w3.org/2000/svg", "path");
  p.setAttribute("d", path);
  svg.append(p);
  return svg;
}

export function themeToggle() {
  const button = h("button", { type: "button", class: "btn btn-ghost btn-icon" });
  const render = () => {
    const dark = theme() === "dark";
    button.replaceChildren(icon(dark ? SUN : MOON));
    const label = dark ? t("theme.light") : t("theme.dark");
    button.setAttribute("title", label);
    button.setAttribute("aria-label", label);
  };
  button.addEventListener("click", () => {
    toggleTheme();
    render();
  });
  onLanguageChange(render);
  render();
  return button;
}