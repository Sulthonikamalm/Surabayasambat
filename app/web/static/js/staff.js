import { api, submitOnce } from "./api.js";
import { showAssignments } from "./assignment-progress.js";
import { showOfficerWorkspace } from "./officer-workspace.js";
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

function showLogin() {
  content.dataset.mode = "login";
  title.textContent = "Masuk";
  content.append(section("", form("Masuk", [
    input("username", "Nama pengguna atau email", "text", "username"),
    input("password", "Kata sandi", "password", "current-password"),
  ], async json => {
    const user = await api("/api/auth/login", { method: "POST", json });
    location.replace(user.must_change_password ? "/account" : "/");
  })));
}

function showAccount(user) {
  title.textContent = { ADMIN: "Akun Superadmin", OPERATOR: "Akun Operator", FIELD_OFFICER: "Akun Petugas" }[user.role];
  const toolbar = el("div", { className: "staff-toolbar" }, [
    ["ADMIN", "OPERATOR"].includes(user.role) && !user.must_change_password
      ? el("a", { href: "/", className: "button button-secondary", text: "Kembali ke dashboard" }) : null,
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
    if (user.must_change_password) location.replace("/");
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
