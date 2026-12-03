import { api, submitOnce } from "./api.js";
import { showAssignments } from "./assignment-progress.js?v=20261202-24";
import { showOfficerWorkspace } from "./officer-workspace.js?v=20261202-24";
import { el, field } from "./dom.js";

document.body.dataset.staffView = ({
  "/login": "login",
  "/account": "account",
  "/tugas-saya": "tasks",
  "/penugasan": "assignments",
})[location.pathname] || "account";

const content = document.getElementById("staff-content");
const feedback = document.getElementById("staff-feedback");
const title = document.getElementById("staff-title");
const loginPage = location.pathname === "/login";

function report(message, error = false) {
  feedback.textContent = message;
  feedback.classList.toggle("staff-feedback-error", error);
}

function button(text, onClick) {
  return el("button", { type: "button", className: "button button-secondary", text, onClick });
}

function section(heading, ...children) {
  return el("section", { className: "surface staff-section" }, [
    heading ? el("h2", { text: heading }) : null,
    children,
  ]);
}

function input(id, label, type, autocomplete) {
  const wrapper = field({ id, label, name: id, type, required: true });
  wrapper.querySelector("input").autocomplete = autocomplete;
  return wrapper;
}

function form(label, fields, handler) {
  const submit = el("button", { className: "button button-primary", type: "submit", text: label });
  const node = el("form", { className: "staff-form" }, [fields, submit]);
  node.addEventListener("submit", event => {
    event.preventDefault();
    report("");
    submitOnce(submit, async () => {
      try {
        await handler(Object.fromEntries(new FormData(node)));
        node.reset();
      } catch (error) {
        report(error.message, true);
      }
    });
  });
  return node;
}

function temporaryPassword(value) {
  const secret = el("input", { className: "staff-secret", value, readOnly: true, ariaLabel: "Kata sandi sementara" });
  const dialog = el("dialog", { ariaLabel: "Kata sandi sementara" }, [
    section("Kata sandi sementara", el("p", { text: "Salin dan sampaikan secara pribadi kepada petugas. Kata sandi hanya ditampilkan kali ini." }),
      secret, button("Tutup", () => dialog.close())),
  ]);
  dialog.addEventListener("close", () => {
    secret.value = "";
    dialog.remove();
  }, { once: true });
  document.body.append(dialog);
  dialog.showModal();
  secret.select();
}

function svgIcon(paths) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("width", "19");
  svg.setAttribute("height", "19");
  svg.setAttribute("fill", "none");
  svg.setAttribute("stroke", "currentColor");
  svg.setAttribute("stroke-width", "1.9");
  svg.setAttribute("stroke-linecap", "round");
  svg.setAttribute("stroke-linejoin", "round");
  svg.setAttribute("aria-hidden", "true");
  for (const [tag, attrs] of paths) {
    const node = document.createElementNS(ns, tag);
    for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
    svg.append(node);
  }
  return svg;
}

function eyeIcon(visible) {
  if (visible) {
    return svgIcon([
      ["path", { d: "M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94" }],
      ["path", { d: "M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19" }],
      ["line", { x1: "1", y1: "1", x2: "23", y2: "23" }],
    ]);
  }
  return svgIcon([
    ["path", { d: "M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z" }],
    ["circle", { cx: "12", cy: "12", r: "3" }],
  ]);
}

function poweredLockup(variant) {
  return el("div", { className: `login-powered login-powered--${variant}` }, [
    variant === "desktop" ? el("span", { className: "login-powered-label", text: "Dibuat oleh" }) : null,
    el("span", { className: "login-powered-brand" }, [
      el("span", { className: "login-powered-mark", "aria-hidden": "true" }, [
        el("img", { src: "/static/brand/surabayasambat.webp", alt: "", width: "640", height: "640" }),
      ]),
      el("strong", { className: "login-powered-name" }, ["Surabaya", el("span", { text: "Sambat" })]),
    ]),
  ]);
}

function showLogin() {
  document.title = "Masuk — SurabayaSambat";
  document.documentElement.dataset.staffView = "login";
  content.dataset.mode = "login";

  const heading = content.querySelector(".staff-heading");
  const accessControl = document.querySelector(".access-menu") || document.getElementById("theme-toggle");
  title.className = "login-form-title";
  title.textContent = "SurabayaSambat";
  feedback.classList.add("login-feedback");

  const bokeh = el("div", { className: "login-bokeh", "aria-hidden": "true" },
    Array.from({ length: 20 }, () => el("span")));

  const hero = el("section", { className: "login-hero", ariaLabel: "Selamat datang di SurabayaSambat" }, [
    bokeh,
    el("div", { className: "login-hero-content" }, [
      el("img", {
        className: "login-hero-art",
        src: "/static/brand/login-sura-baya.webp?v=20261130-20",
        alt: "",
        width: "466",
        height: "640",
      }),
      el("p", { className: "login-hero-welcome", text: "Selamat Datang di" }),
      el("p", { className: "login-hero-title", text: "SurabayaSambat" }),
      el("p", { className: "login-hero-org", text: "Pemerintah Kota Surabaya" }),
      poweredLockup("desktop"),
    ]),
  ]);

  const usernameError = el("p", { id: "username-error", className: "login-field-error", role: "alert", hidden: true });
  const passwordError = el("p", { id: "password-error", className: "login-field-error", role: "alert", hidden: true });

  const usernameInput = el("input", {
    id: "username",
    name: "username",
    type: "text",
    className: "login-input",
    placeholder: "Nama pengguna atau email",
    autocomplete: "username",
    required: true,
    "aria-describedby": "username-error",
  });
  const passwordInput = el("input", {
    id: "password",
    name: "password",
    type: "password",
    className: "login-input login-input--password",
    placeholder: "Kata sandi",
    autocomplete: "current-password",
    required: true,
    "aria-describedby": "password-error",
  });

  const pwdToggle = el("button", {
    id: "toggle-password",
    type: "button",
    className: "login-pwd-toggle",
    ariaLabel: "Tampilkan kata sandi",
    ariaPressed: "false",
  }, [eyeIcon(false)]);

  pwdToggle.addEventListener("click", () => {
    const visible = passwordInput.type === "password";
    passwordInput.type = visible ? "text" : "password";
    pwdToggle.setAttribute("aria-pressed", String(visible));
    pwdToggle.setAttribute("aria-label", visible ? "Sembunyikan kata sandi" : "Tampilkan kata sandi");
    pwdToggle.replaceChildren(eyeIcon(visible));
    passwordInput.focus();
  });

  const usernameGroup = el("div", { className: "login-field" }, [
    el("label", { htmlFor: "username", className: "sr-only", text: "Nama pengguna atau email" }),
    el("div", { className: "login-input-wrap" }, [
      usernameInput,
      el("span", { className: "login-field-bar", "aria-hidden": "true" }),
    ]),
    usernameError,
  ]);

  const passwordGroup = el("div", { className: "login-field login-field--password" }, [
    el("label", { htmlFor: "password", className: "sr-only", text: "Kata sandi" }),
    el("div", { className: "login-input-wrap" }, [
      passwordInput,
      pwdToggle,
      el("span", { className: "login-field-bar", "aria-hidden": "true" }),
    ]),
    passwordError,
  ]);

  const submit = el("button", {
    id: "login-submit",
    className: "login-submit",
    type: "submit",
    text: "Masuk",
    dataset: { ready: "false" },
  });

  const syncReady = () => {
    const ready = Boolean(usernameInput.value.trim() && passwordInput.value);
    submit.dataset.ready = String(ready);
  };

  const validateField = (inputNode, groupNode, errorNode, message) => {
    const empty = inputNode === usernameInput ? !inputNode.value.trim() : !inputNode.value;
    groupNode.classList.toggle("is-invalid", empty);
    inputNode.setAttribute("aria-invalid", String(empty));
    errorNode.textContent = empty ? message : "";
    errorNode.hidden = !empty;
    return !empty;
  };

  usernameInput.addEventListener("input", () => {
    syncReady();
    if (usernameGroup.classList.contains("is-invalid")) {
      validateField(usernameInput, usernameGroup, usernameError, "Masukkan nama pengguna atau email.");
    }
  });
  usernameInput.addEventListener("blur", () => {
    validateField(usernameInput, usernameGroup, usernameError, "Masukkan nama pengguna atau email.");
  });

  passwordInput.addEventListener("input", () => {
    syncReady();
    if (passwordGroup.classList.contains("is-invalid")) {
      validateField(passwordInput, passwordGroup, passwordError, "Masukkan kata sandi.");
    }
  });
  passwordInput.addEventListener("blur", () => {
    validateField(passwordInput, passwordGroup, passwordError, "Masukkan kata sandi.");
  });

  const loginForm = el("form", { className: "login-form", novalidate: "true" }, [
    usernameGroup,
    passwordGroup,
    submit,
  ]);

  loginForm.addEventListener("submit", event => {
    event.preventDefault();
    report("");
    const validUser = validateField(usernameInput, usernameGroup, usernameError, "Masukkan nama pengguna atau email.");
    const validPass = validateField(passwordInput, passwordGroup, passwordError, "Masukkan kata sandi.");
    if (!validUser || !validPass) {
      (!validUser ? usernameInput : passwordInput).focus();
      return;
    }
    submitOnce(submit, async () => {
      try {
        const user = await api("/api/auth/login", {
          method: "POST",
          json: { username: usernameInput.value.trim(), password: passwordInput.value },
        });
        location.replace(homeFor(user));
      } catch (error) {
        report(error.message, true);
      }
    });
  });

  const panelTools = el("div", { className: "login-panel-tools" }, accessControl ? [accessControl] : []);
  const mobileFooter = el("div", { className: "login-mobile-footer" }, [
    el("div", { className: "login-separator" }, [el("span", { text: "Dibuat oleh" })]),
    poweredLockup("mobile"),
  ]);

  const ns = "http://www.w3.org/2000/svg";
  const curveSvg = document.createElementNS(ns, "svg");
  curveSvg.setAttribute("class", "login-panel-curve");
  curveSvg.setAttribute("viewBox", "0 0 180 900");
  curveSvg.setAttribute("preserveAspectRatio", "none");
  curveSvg.setAttribute("aria-hidden", "true");
  const curvePath = document.createElementNS(ns, "path");
  curvePath.setAttribute("d", "M 84 0 C 204 220, 200 600, 0 900 L 180 900 L 180 0 Z");
  curveSvg.append(curvePath);

  const panel = el("section", { className: "login-panel", ariaLabel: "Formulir masuk staf" }, [
    curveSvg,
    panelTools,
    el("div", { className: "login-form-wrap" }, [
      el("img", {
        className: "login-mobile-art",
        src: "/static/brand/login-sura-baya.webp?v=20261130-20",
        alt: "",
        width: "466",
        height: "640",
      }),
      title,
      el("p", { className: "login-form-subtitle", text: "Portal Masuk Akun Staf Terpadu" }),
      feedback,
      loginForm,
      mobileFooter,
    ]),
  ]);

  if (heading) heading.remove();
  content.append(el("div", { className: "login-shell" }, [hero, panel]));
  syncReady();
}

function homeFor(user) {
  if (user.must_change_password) return "/account";
  if (user.role === "FIELD_OFFICER") return "/tugas-saya";
  return "/dashboard";
}

function showAccount(user) {
  title.textContent = { ADMIN: "Akun Superadmin", OPERATOR: "Akun Operator", FIELD_OFFICER: "Akun Petugas" }[user.role];
  const toolbar = el("div", { className: "staff-toolbar" }, [
    ["ADMIN", "OPERATOR"].includes(user.role) && !user.must_change_password
      ? el("a", { href: "/dashboard", className: "button button-secondary", text: "Kembali ke dashboard" }) : null,
    user.role === "FIELD_OFFICER" && !user.must_change_password
      ? el("a", { href: location.pathname === "/tugas-saya" ? "/account" : "/tugas-saya", className: "button button-secondary",
        text: location.pathname === "/tugas-saya" ? "Pengaturan akun" : "Tugas Saya" }) : null,
    button("Keluar", async () => {
      try {
        await api("/api/auth/logout", { method: "POST" });
        location.replace("/login");
      } catch (error) {
        if (error.status === 401) location.replace("/login");
        else report(error.message, true);
      }
    }),
  ]);
  if (location.pathname === "/tugas-saya") {
    toolbar.classList.add("officer-header-links");
    content.querySelector(".staff-heading").append(toolbar);
    return;
  }
  content.append(toolbar);
  if (location.pathname !== "/account") return;
  if (user.must_change_password) report("Ganti kata sandi sementara untuk melanjutkan.");
  content.append(section(user.name, form("Simpan kata sandi", [
    input("current_password", "Kata sandi saat ini", "password", "current-password"),
    input("new_password", "Kata sandi baru (minimal 12 karakter)", "password", "new-password"),
  ], async json => {
    await api("/api/auth/change-password", { method: "POST", json });
    if (user.must_change_password) location.replace(user.role === "FIELD_OFFICER" ? "/tugas-saya" : "/dashboard");
    else report("Kata sandi diperbarui.");
  })));
}

async function manageAccounts() {
  const list = el("ul", { className: "staff-list" });
  const updateList = async () => {
    const users = await api("/api/admin/users?role=ALL");
    list.replaceChildren(...users.map(account => {
      const path = `/api/admin/users/${encodeURIComponent(account.id)}`;
      const action = (label, requiresConfirmation, handler) => button(label, event => {
        const buttonNode = event.currentTarget;
        if (requiresConfirmation && !window.confirm(`${label} untuk ${account.name}?`)) return;
        submitOnce(buttonNode, async () => {
          try { await handler(); } catch (error) { report(error.message, true); }
        });
      });
      return el("li", {}, [
        el("div", {}, [el("strong", { text: account.name }),
          el("small", { text: `${account.username} · ${account.role === "OPERATOR" ? "Operator" : "Petugas"} · ${account.active ? "Aktif" : "Nonaktif"}` })]),
        el("div", { className: "staff-toolbar" }, [
          action("Reset kata sandi", true, async () => {
            const result = await api(`${path}/reset-password`, { method: "POST" });
            temporaryPassword(result.temporary_password);
          }),
          action(account.active ? "Nonaktifkan" : "Aktifkan", account.active, async () => {
            await api(path, { method: "PATCH", json: { active: !account.active } });
            await updateList();
          }),
        ]),
      ]);
    }));
    if (!users.length) list.append(el("li", { text: "Belum ada akun staf." }));
  };
  content.append(section("Kelola Akun Staf", form("Buat akun staf", [
    input("name", "Nama staf", "text", "off"),
    field({ id: "role", label: "Peran", options: [{ value: "FIELD_OFFICER", label: "Petugas" },
      { value: "OPERATOR", label: "Operator" }], value: "FIELD_OFFICER" }),
    input("username", "Nama pengguna atau email", "text", "off"),
  ], async json => {
    const result = await api("/api/admin/users", { method: "POST", json });
    temporaryPassword(result.temporary_password);
    await updateList();
  }), list));
  await updateList();
}


try {
  if (loginPage) showLogin();
  else {
    const user = await api("/api/auth/me");
    showAccount(user);
    if (location.pathname === "/account") {
      if (user.role === "ADMIN" && !user.must_change_password) await manageAccounts();
    } else if (location.pathname === "/tugas-saya" && user.role === "FIELD_OFFICER") {
      await showOfficerWorkspace({ user, title, content });
    } else {
      await showAssignments({ user, title, content, report, section, button });
    }
  }
} catch (error) {
  if (error.status === 401) location.replace("/login");
  else report(error.message, true);
} finally {
  content.removeAttribute("aria-busy");
}
