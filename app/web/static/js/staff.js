import { api, submitOnce } from "./api.js";
import { assignmentDetail, assignmentKind } from "./assignments.js";
import { formatDate } from "./format.js";
import { el, field } from "./dom.js";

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
  title.textContent = user.role === "ADMIN" ? "Akun Superadmin" : "Akun Petugas";
  content.append(el("div", { className: "staff-toolbar" }, [
    user.role === "ADMIN" && !user.must_change_password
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
  ]));
  if (location.pathname === "/tugas-saya") return;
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
    const users = await api("/api/admin/users");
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
          el("small", { text: `${account.username} · ${account.active ? "Aktif" : "Nonaktif"}` })]),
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
    if (!users.length) list.append(el("li", { text: "Belum ada akun petugas." }));
  };
  content.append(section("Kelola Akun Petugas", form("Buat akun petugas", [
    input("name", "Nama petugas", "text", "off"),
    input("username", "Nama pengguna atau email", "text", "off"),
  ], async json => {
    const result = await api("/api/admin/users", { method: "POST", json });
    temporaryPassword(result.temporary_password);
    await updateList();
  }), list));
  await updateList();
}

async function showTasks(user) {
  showAccount(user);
  title.textContent = "Tugas Saya";
  const list = el("div");
  const paging = el("div", { className: "staff-toolbar" });
  content.append(section("", list, paging));

  const load = async page => {
    report("");
    try {
      const result = await api(`/api/assignments/mine?page=${page}`);
      list.replaceChildren(...result.items.map(task => {
        const heading = el("summary", { text: `${task.summary} · ${assignmentKind(task.kind)} · ${task.due_at ? formatDate(task.due_at) + " WIB" : "Tenggat belum ditentukan"}` });
        return el("details", { className: "staff-task" }, [heading, el("div", { className: "staff-task-detail" }, assignmentDetail(task))]);
      }));
      if (!result.items.length) list.append(el("p", { text: "Belum ada tugas pada halaman ini." }));
      paging.replaceChildren(
        ...(page > 1 ? [button("Sebelumnya", () => load(page - 1))] : []),
        ...(result.has_next ? [button("Selanjutnya", () => load(page + 1))] : []),
      );
    } catch (error) {
      report(error.message, true);
      paging.replaceChildren(button("Coba lagi", () => load(page)));
    }
  };
  await load(1);
}

try {
  if (loginPage) showLogin();
  else {
    const user = await api("/api/auth/me");
    if (location.pathname === "/tugas-saya") await showTasks(user);
    else showAccount(user);
    if (user.role === "ADMIN" && !user.must_change_password) await manageAccounts();
  }
} catch (error) {
  if (error.status === 401) location.replace("/login");
  else report(error.message, true);
} finally {
  content.removeAttribute("aria-busy");
}
