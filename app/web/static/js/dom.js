const PROPERTY_KEYS = new Set([
  "checked", "disabled", "hidden", "open", "selected", "value", "max", "min",
  "indeterminate", "readOnly", "required", "multiple",
]);

export function el(tag, props = {}, children = []) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value === undefined || value === null || value === false) continue;
    if (key === "className") node.className = String(value);
    else if (key === "text") node.textContent = String(value);
    else if (key === "htmlFor") node.htmlFor = String(value);
    else if (key === "ariaLabel") node.setAttribute("aria-label", String(value));
    else if (key === "ariaPressed") node.setAttribute("aria-pressed", String(value));
    else if (key === "dataset") Object.assign(node.dataset, value);
    else if (PROPERTY_KEYS.has(key)) node[key] = value === true ? true : value;
    else if (key.startsWith("on") && typeof value === "function") {
      node.addEventListener(key.slice(2).toLowerCase(), value);
    } else node.setAttribute(key, String(value));
  }
  const items = Array.isArray(children) ? children : [children];
  for (const child of items.flat(Infinity)) {
    if (child === undefined || child === null || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

export function clear(node, ...children) {
  node.replaceChildren(...children.flat(Infinity).filter(child => child !== null && child !== undefined && child !== false));
  return node;
}

export function fragment(...children) {
  const result = document.createDocumentFragment();
  result.append(...children.flat(Infinity).filter(Boolean));
  return result;
}

export function field({
  id,
  label,
  name = id,
  type = "text",
  value = "",
  options = null,
  placeholder = "",
  help = "",
  required = false,
  min = undefined,
  max = undefined,
  className = "field",
}) {
  let control;
  if (options) {
    control = el("select", { id, name, required });
    for (const raw of options) {
      const option = typeof raw === "string" ? { value: raw, label: raw } : raw;
      control.append(el("option", {
        value: option.value,
        text: option.label,
        selected: String(option.value) === String(value),
      }));
    }
  } else if (type === "textarea") {
    control = el("textarea", { id, name, placeholder, required, text: value });
  } else {
    control = el("input", { id, name, type, value, placeholder, required, min, max });
  }
  return el("div", { className }, [
    el("label", { htmlFor: id, text: label }),
    control,
    help ? el("span", { className: "field-help", text: help }) : null,
  ]);
}

export function pageHeading(variant, title, description) {
  return el("header", { className: `page-heading city-heading city-heading--${variant}` }, [
    el("div", { className: "city-heading-copy" }, [
      el("h1", { text: title }),
      el("p", { text: description }),
    ]),
  ]);
}

export function dataTable(headers, body, label) {
  body.setAttribute("role", "rowgroup");
  for (const row of body.rows) {
    row.setAttribute("role", "row");
    for (const [index, cell] of [...row.cells].entries()) {
      cell.setAttribute("role", "cell");
      if (cell.colSpan > 1) continue;
      const heading = el("span", { className: "table-mobile-label", text: headers[index] });
      heading.setAttribute("aria-hidden", "true");
      const content = el("div", { className: "table-cell-content" });
      content.append(...cell.childNodes);
      cell.append(heading, content);
    }
  }
  return el("div", { className: "table-wrap" }, [
    el("table", { className: "data-table", role: "table", ariaLabel: label }, [
      el("thead", { role: "rowgroup" }, el("tr", { role: "row" },
        headers.map(header => el("th", { role: "columnheader", scope: "col", text: header })))),
      body,
    ]),
  ]);
}

export function surfaceHeader(title, subtitle = "", actions = []) {
  return el("header", { className: "surface-header" }, [
    el("div", {}, [
      el("h2", { className: "section-heading", text: title }),
      subtitle ? el("p", { className: "section-subtitle", text: subtitle }) : null,
    ]),
    actions.length ? el("div", { className: "button-row" }, actions) : null,
  ]);
}

export function loading(message = "Memuat data…") {
  return el("section", { className: "surface loading-state", role: "status" }, [
    el("p", {}, [el("span", { className: "busy-dot", "aria-hidden": "true" }), message]),
  ]);
}

export function empty(title, message, action = null) {
  return el("div", { className: "empty-state" }, [
    el("div", {}, [
      el("h2", { text: title }),
      el("p", { text: message }),
      action ? el("div", { className: "button-row section-gap" }, [action]) : null,
    ]),
  ]);
}

export function errorState(message, retry = null) {
  return el("section", { className: "surface error-state", role: "alert" }, [
    el("div", {}, [
      el("h2", { text: "Data belum dapat dimuat" }),
      el("p", { text: message || "Terjadi kendala. Coba lagi." }),
      retry ? el("button", { className: "button button-secondary section-gap", type: "button", text: "Coba lagi", onClick: retry }) : null,
    ]),
  ]);
}

export function tableEmpty(colspan, message) {
  return el("tr", {}, [el("td", { className: "table-empty", colspan, text: message })]);
}

export function badge(label, tone = "") {
  return el("span", { className: `badge${tone ? ` badge-${tone}` : ""}`, text: label });
}

export function detailValue(label, value) {
  return el("div", { className: "detail-value" }, [
    el("span", { text: label }),
    el("strong", { text: value || "—" }),
  ]);
}

export function safeHttpUrl(value) {
  if (!value) return null;
  try {
    const url = new URL(String(value), window.location.origin);
    return ["http:", "https:"].includes(url.protocol) ? url.href : null;
  } catch (_) {
    return null;
  }
}
