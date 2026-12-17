const sidebar = document.querySelector(".sidebar");
const mainArea = document.querySelector(".main-area");
const sidebarMenuToggle = document.querySelector(".sidebar-menu-toggle");
const topbarMenuToggle = document.querySelector(".topbar-menu-toggle");
const mobileNavigation = window.matchMedia("(max-width: 992px)");

function updateMenuExpanded() {
  if (!sidebar) return;
  const isExpanded = mobileNavigation.matches
    ? sidebar.classList.contains("open")
    : !sidebar.classList.contains("collapsed");
  [sidebarMenuToggle, topbarMenuToggle].forEach((button) => {
    button?.setAttribute("aria-expanded", String(isExpanded));
  });
}

function toggleNavigationMenu() {
  if (!sidebar || !mainArea) return;
  if (mobileNavigation.matches) {
    sidebar.classList.toggle("open");
  } else {
    sidebar.classList.toggle("collapsed");
    mainArea.classList.toggle("sidebar-collapsed");
  }
  updateMenuExpanded();
}

sidebarMenuToggle?.addEventListener("click", toggleNavigationMenu);
topbarMenuToggle?.addEventListener("click", toggleNavigationMenu);

mobileNavigation.addEventListener("change", () => {
  if (!sidebar || !mainArea) return;
  sidebar.classList.remove("open", "collapsed");
  mainArea.classList.remove("sidebar-collapsed");
  updateMenuExpanded();
});
updateMenuExpanded();

function updateThemeButtons(theme) {
  document.querySelectorAll("[data-theme-toggle]").forEach((button) => {
    const dark = theme === "dark";
    button.setAttribute("aria-label", `Switch to ${dark ? "light" : "dark"} theme`);
    button.innerHTML = `<i class="bi ${dark ? "bi-sun-fill" : "bi-moon-stars-fill"}" aria-hidden="true"></i><span>${dark ? "Light" : "Dark"} theme</span>`;
  });
}

document.querySelectorAll("[data-theme-toggle]").forEach((button) => {
  button.addEventListener("click", () => {
    const theme = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = theme;
    try {
      localStorage.setItem("bloodbridge-theme", theme);
    } catch (error) {
      // The selected theme remains active for this page when storage is unavailable.
    }
    updateThemeButtons(theme);
    window.dispatchEvent(new Event("bloodbridge-theme-change"));
  });
});
updateThemeButtons(document.documentElement.dataset.theme || "dark");

const markNotifBtn = document.getElementById("markNotificationsRead");
markNotifBtn?.addEventListener("click", async () => {
  try {
    await fetch("/api/notifications/read", {
      method: "POST",
      headers: { "X-CSRFToken": markNotifBtn.dataset.csrf || "" },
    });
    markNotifBtn.textContent = "All read";
    markNotifBtn.disabled = true;
    document.getElementById("notifUnreadBadge")?.remove();
    document.querySelectorAll("#notifList .notif-item.unread").forEach((el) => el.classList.remove("unread"));
  } catch (error) {
    // Ignore transient network errors
  }
});

document.querySelectorAll("[data-toggle-password]").forEach((button) => {
  button.addEventListener("click", () => {
    const input = document.getElementById(button.dataset.togglePassword);
    if (!input) return;
    const showPassword = input.type === "password";
    input.type = showPassword ? "text" : "password";
    button.setAttribute("aria-label", showPassword ? "Hide password" : "Show password");
    button.setAttribute("aria-pressed", String(showPassword));
    button.querySelector("i").className = `bi ${showPassword ? "bi-eye-slash" : "bi-eye"}`;
  });
});

const healthChat = document.getElementById("healthChat");
const healthChatToggle = document.getElementById("healthChatToggle");
const healthChatClose = document.getElementById("healthChatClose");
const healthChatForm = document.getElementById("healthChatForm");
const healthChatInput = document.getElementById("healthChatInput");
const healthChatMessages = document.getElementById("healthChatMessages");

function setHealthChatOpen(open) {
  if (!healthChat || !healthChatToggle) return;
  healthChat.hidden = !open;
  healthChatToggle.setAttribute("aria-expanded", String(open));
  if (open) healthChatInput?.focus();
}

healthChatToggle?.addEventListener("click", () => {
  setHealthChatOpen(healthChat.hidden);
});
healthChatClose?.addEventListener("click", () => setHealthChatOpen(false));

healthChatForm?.addEventListener("submit", async (event) => {
  event.preventDefault();
  const message = healthChatInput.value.trim();
  if (!message) return;

  const userMessage = document.createElement("div");
  userMessage.className = "chat-message user";
  userMessage.textContent = message;
  healthChatMessages.appendChild(userMessage);
  healthChatInput.value = "";
  healthChatInput.disabled = true;

  const typing = document.createElement("div");
  typing.className = "chat-message assistant";
  typing.textContent = "Thinking...";
  healthChatMessages.appendChild(typing);
  healthChatMessages.scrollTop = healthChatMessages.scrollHeight;

  try {
    const csrfToken = healthChatForm.querySelector("[name='csrf_token']").value;
    const response = await fetch("/health-assistant", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": csrfToken,
      },
      body: JSON.stringify({ message }),
    });
    const data = await response.json();
    typing.textContent = data.reply || "Please consult a qualified healthcare professional.";
  } catch (error) {
    typing.textContent = "The assistant is unavailable. For urgent concerns, contact a qualified healthcare professional.";
  } finally {
    healthChatInput.disabled = false;
    healthChatInput.focus();
    healthChatMessages.scrollTop = healthChatMessages.scrollHeight;
  }
});

function readJson(id) {
  const node = document.getElementById(id);
  return node ? JSON.parse(node.textContent) : null;
}

function drawBar(id, data, color) {
  const canvas = document.getElementById(id);
  if (!canvas || !window.Chart || !data) return;
  const dark = document.documentElement.dataset.theme === "dark";
  const chart = new Chart(canvas, {
    type: "bar",
    data: {
      labels: data.labels,
      datasets: [{data: data.values, backgroundColor: color, borderRadius: 6, maxBarThickness: 34}]
    },
    options: {responsive:true, color:dark ? "#e2e8f0" : "#1e293b", plugins:{legend:{display:false}}, scales:{y:{beginAtZero:true,grid:{color:dark ? "rgba(148, 163, 184, 0.14)" : "#f1f5f9"},ticks:{color:dark ? "#94a3b8" : "#64748b"}}, x:{grid:{display:false},ticks:{color:dark ? "#94a3b8" : "#64748b"}}}}
  });
  canvas._bloodBridgeChart = chart;
}

drawBar("inventoryChart", readJson("inventory-data"), "#FF304F");
drawBar("reportInventory", readJson("report-inventory-data"), "#FF304F");
drawBar("reportDonations", readJson("report-donation-data"), "#38BDF8");

function drawStackedInventory(id, data) {
  const canvas = document.getElementById(id);
  if (!canvas || !window.Chart || !data) return;
  const dark = document.documentElement.dataset.theme === "dark";
  const chart = new Chart(canvas, {
    type: "bar",
    data: {
      labels: data.labels,
      datasets: [
        { label: "Available", data: data.available, backgroundColor: "#10B981", borderRadius: 5 },
        { label: "Reserved", data: data.reserved, backgroundColor: "#F59E0B", borderRadius: 5 },
        { label: "Expired", data: data.expired, backgroundColor: "#FF304F", borderRadius: 5 },
      ],
    },
    options: {
      responsive: true,
      color: dark ? "#E2E8F0" : "#1E293B",
      scales: {
        x: { stacked: true, grid: { display: false }, ticks: { color: dark ? "#AAB3C5" : "#64748B" } },
        y: { stacked: true, beginAtZero: true, grid: { color: dark ? "rgba(170,179,197,0.14)" : "#F1F5F9" }, ticks: { color: dark ? "#AAB3C5" : "#64748B" } },
      },
    },
  });
  canvas._bloodBridgeChart = chart;
}

drawStackedInventory("inventoryBreakdownChart", readJson("inventory-breakdown-data"));

window.addEventListener("bloodbridge-theme-change", () => {
  const dark = document.documentElement.dataset.theme === "dark";
  document.querySelectorAll("canvas").forEach((canvas) => {
    const chart = canvas._bloodBridgeChart;
    if (!chart) return;
    chart.options.color = dark ? "#e2e8f0" : "#1e293b";
    chart.options.scales.y.grid.color = dark ? "rgba(148, 163, 184, 0.14)" : "#f1f5f9";
    chart.options.scales.y.ticks.color = dark ? "#94a3b8" : "#64748b";
    if (chart.options.scales.x?.ticks) {
      chart.options.scales.x.ticks.color = dark ? "#94a3b8" : "#64748b";
    }
    chart.update();
  });
});
