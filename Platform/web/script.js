const API = "";

// --- DOM refs ---
const $ = (s) => document.querySelector(s);
const $$ = (s) => document.querySelectorAll(s);

const tabBtns = $$(".nav-tab");
const tabs = $$(".tab");
const fileDrop = $("#fileDrop");
const zipFileInput = $("#zipFile");
const fileName = $("#fileName");
const btnInspect = $("#btnInspect");
const btnBuild = $("#btnBuild");
const btnDeployNew = $("#btnDeployNew");
const btnPodMinus = $("#btnPodMinus");
const btnPodPlus = $("#btnPodPlus");
const podCountInput = $("#podCount");
const deployMsg = $("#deployMsg");
const quickMsg = $("#quickMsg");
const componentList = $("#componentList");
const podTopo = $("#podTopo");
const btnQuickDeploy = $("#btnQuickDeploy");
const appUrl = $("#appUrl");
const deployTable = $("#deployTable");
const noDeploy = $("#noDeploy");
const eventsBox = $("#eventsBox");
const instancesBox = $("#instancesBox");
const logsBox = $("#logsBox");

// --- State ---
let currentDeployment = null;
let currentBuild = null;
let currentComponents = [];
let selectedBuildId = null;

// --- Tabs ---
tabBtns.forEach((btn) => {
  btn.addEventListener("click", () => {
    tabBtns.forEach((b) => b.classList.remove("active"));
    tabs.forEach((t) => t.classList.remove("active"));
    btn.classList.add("active");
    const tabId = "tab-" + btn.dataset.tab;
    const target = document.getElementById(tabId);
    if (target) target.classList.add("active");
    if (btn.dataset.tab === "deployments") loadDeployments();
    if (btn.dataset.tab === "status") loadStatus();
  });
});

// --- File Drop ---
fileDrop.addEventListener("click", () => zipFileInput.click());
fileDrop.addEventListener("dragover", (e) => {
  e.preventDefault();
  fileDrop.style.borderColor = "var(--accent)";
  fileDrop.style.background = "rgba(29,161,242,.06)";
});
fileDrop.addEventListener("dragleave", () => {
  fileDrop.style.borderColor = "";
  fileDrop.style.background = "";
});
fileDrop.addEventListener("drop", (e) => {
  e.preventDefault();
  fileDrop.style.borderColor = "";
  fileDrop.style.background = "";
  if (e.dataTransfer.files.length) handleFile(e.dataTransfer.files[0]);
});
zipFileInput.addEventListener("change", () => {
  if (zipFileInput.files.length) handleFile(zipFileInput.files[0]);
});

function handleFile(file) {
  if (!file.name.endsWith(".zip")) {
    showMsg(deployMsg, "Please upload a .zip file", "red");
    return;
  }
  fileName.innerHTML = `<span class="file-name">${file.name}</span> <span style="color:var(--grn)">(ready)</span>`;
  fileDrop._file = file;
  btnInspect.disabled = false;
}

function showMsg(el, text, color = "") {
  el.textContent = text;
  el.style.color = color ? `var(--${color})` : "var(--text-d)";
  setTimeout(() => { el.textContent = ""; el.style.color = "var(--text-d)"; }, 8000);
}

// --- Pod Count ---
btnPodMinus.addEventListener("click", () => {
  const v = parseInt(podCountInput.value) || 1;
  if (v > 1) podCountInput.value = v - 1;
});
btnPodPlus.addEventListener("click", () => {
  const v = parseInt(podCountInput.value) || 1;
  if (v < 20) podCountInput.value = v + 1;
});

// --- Inspect ---
btnInspect.addEventListener("click", async () => {
  if (!fileDrop._file) return;
  btnInspect.disabled = true;
  btnInspect.textContent = "Inspecting...";
  showMsg(deployMsg, "Inspecting zip file...");

  try {
    const fd = new FormData();
    fd.append("file", fileDrop._file);
    const res = await fetch(`${API}/api/inspect`, { method: "POST", body: fd });
    if (!res.ok) throw new Error(await res.text());
    const data = await res.json();
    currentDeployment = data;
    currentComponents = data.components || [];

    renderComponents(data.components);
    showMsg(deployMsg, `Found ${data.components.length} components`, "grn");
    btnBuild.disabled = false;
  } catch (err) {
    showMsg(deployMsg, `Inspect failed: ${err.message}`, "red");
    btnInspect.disabled = false;
    btnInspect.textContent = "Inspect";
  }
});

function renderComponents(components) {
  const groups = {};
  components.forEach((c) => {
    const g = c.group || "other";
    if (!groups[g]) groups[g] = [];
    groups[g].push(c);
  });

  let html = `<div class="comp-group"><div class="comp-group-title">Components (${components.length})</div>`;
  for (const [group, comps] of Object.entries(groups)) {
    comps.forEach((c) => {
      const http = c.expose_http ? `<span class="badge badge-grn">HTTP</span>` : "";
      const port = c.host_port ? `:${c.host_port}` : "";
      html += `<div class="comp-item">
        <span class="comp-item-name">${c.id}</span>
        <span class="comp-item-label">${c.label || ""}</span>
        ${http}
        ${port ? `<span class="badge badge-muted">${port}</span>` : ""}
      </div>`;
    });
    html += `<hr class="comp-divider">`;
  }
  html += `</div>`;
  componentList.innerHTML = html;
}

// --- Build ---
btnBuild.addEventListener("click", async () => {
  if (!currentDeployment) return;
  btnBuild.disabled = true;
  btnBuild.textContent = "Building...";
  showMsg(deployMsg, "Building images...");

  const podCount = parseInt(podCountInput.value) || 1;
  const payload = {
    deployment_id: currentDeployment.deployment_id,
    pod_count: podCount,
  };

  try {
    const res = await fetch(`${API}/api/build`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!res.ok) throw new Error(await res.text());
    const data = await res.json();
    currentBuild = data;
    showMsg(deployMsg, `Build ${data.build_id} complete (${data.image_count} images)`, "grn");
    btnDeployNew.disabled = false;
    updatePodTopology();
  } catch (err) {
    showMsg(deployMsg, `Build failed: ${err.message}`, "red");
    btnBuild.disabled = false;
    btnBuild.textContent = "Build";
  }
});

// --- Deploy ---
btnDeployNew.addEventListener("click", async () => {
  if (!currentBuild || !currentDeployment) return;
  btnDeployNew.disabled = true;
  btnDeployNew.textContent = "Deploying...";
  showMsg(deployMsg, "Deploying...");

  const podCount = parseInt(podCountInput.value) || 1;
  const payload = {
    build_id: currentBuild.build_id,
    deployment_id: currentDeployment.deployment_id,
    pod_count: podCount,
    machine_count: podCount,
  };

  try {
    const res = await fetch(`${API}/api/deploy`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!res.ok) throw new Error(await res.text());
    const data = await res.json();
    showMsg(deployMsg, `Deployed! App ID: ${data.app_id}`, "grn");
    appUrl.textContent = data.orchestrator_api || data.main_url || "n/a";
    appUrl.style.color = "var(--accent)";
    updatePodTopology();
    loadStatus();
  } catch (err) {
    showMsg(deployMsg, `Deploy failed: ${err.message}`, "red");
    btnDeployNew.disabled = false;
    btnDeployNew.textContent = "Deploy";
  }
});

// --- Quick Deploy ---
btnQuickDeploy.addEventListener("click", async () => {
  if (!selectedBuildId) return;
  btnQuickDeploy.disabled = true;
  btnQuickDeploy.textContent = "Deploying...";
  showMsg(quickMsg, "Deploying selected build...");

  try {
    const res = await fetch(`${API}/api/deploy`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ build_id: selectedBuildId, pod_count: 1, machine_count: 1 }),
    });
    if (!res.ok) throw new Error(await res.text());
    const data = await res.json();
    showMsg(quickMsg, `Deployed! App ID: ${data.app_id}`, "grn");
    appUrl.textContent = data.orchestrator_api || data.main_url || "n/a";
    appUrl.style.color = "var(--accent)";
  } catch (err) {
    showMsg(quickMsg, `Deploy failed: ${err.message}`, "red");
    btnQuickDeploy.disabled = false;
    btnQuickDeploy.textContent = "Deploy Selected Build";
  }
});

// --- Pod Topology ---
function updatePodTopology() {
  if (!currentComponents.length) return;
  const podCount = parseInt(podCountInput.value) || 1;

  let html = "";
  for (let i = 0; i < podCount; i++) {
    html += `<div class="pod-card"><div class="pod-name">pod-${i + 1}</div>`;
    currentComponents.forEach((c) => {
      const svc = c.service_name || c.id;
      const podSvc = podCount > 1 ? `${svc}-pod${i + 1}` : svc;
      html += `<div class="pod-svc"><span class="pod-svc-l">${c.id}</span><span class="pod-rows">${podSvc}</span></div>`;
    });
    html += `</div>`;
  }
  podTopo.innerHTML = html;
}

// --- Deployments ---
async function loadDeployments() {
  try {
    const res = await fetch(`${API}/api/deployments`);
    if (!res.ok) throw new Error(await res.text());
    const data = await res.json();
    const items = data.deployments || [];

    if (!items.length) {
      deployTable.innerHTML = "";
      noDeploy.style.display = "block";
      return;
    }
    noDeploy.style.display = "none";

    deployTable.innerHTML = items.map((d) => {
      const statusBadge = d.active
        ? `<span class="badge badge-grn">Active</span>`
        : `<span class="badge badge-muted">Built</span>`;
      const selectBtn = d.active
        ? `<span class="badge badge-grn">selected</span>`
        : `<button class="btn btn-sm btn-sm-g" data-select="${d.build_id}">Select</button>`;
      return `<tr class="deploy-row">
        <td>${selectBtn}</td>
        <td>${d.app_id || "n/a"}</td>
        <td class="mono-link">${(d.build_id || "").slice(0, 12)}</td>
        <td>${statusBadge}</td>
        <td>${d.created_at ? new Date(d.created_at * 1000).toLocaleString() : "—"}</td>
        <td><button class="btn btn-sm btn-sm-r" data-deploy="${d.build_id}">Delete</button></td>
      </tr>`;
    }).join("");

    // Wire up buttons
    deployTable.querySelectorAll("[data-select]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        selectedBuildId = btn.dataset.select;
        btn.parentElement.querySelector("button").textContent = "selected";
        btn.parentElement.querySelector("button").className = "badge badge-grn";
        btnQuickDeploy.disabled = false;
      });
    });
    deployTable.querySelectorAll("[data-deploy]").forEach((btn) => {
      btn.addEventListener("click", async (e) => {
        e.stopPropagation();
        // Delete not implemented in API, just visual
      });
    });
  } catch (err) {
    console.error("Failed to load deployments:", err);
  }
}

// --- Status ---
async function loadStatus() {
  try {
    const res = await fetch(`${API}/api/status`);
    if (!res.ok) throw new Error(await res.text());
    const data = await res.json();

    // Events
    const events = data.events || [];
    eventsBox.innerHTML = events.length
      ? events.map((e) => {
          const step = e.step || "event";
          const detail = e.detail ? ` — ${e.detail}` : "";
          return `<div><span style="color:var(--text-dd)">${step}</span>${detail}</div>`;
        }).join("")
      : "No events yet.";

    // Pod Assignments
    const podAssignments = data.pod_assignments || [];
    const instances = data.instances || [];
    let podHtml = "";
    if (podAssignments.length) {
      podHtml = "<div class='pod-assignments'>";
      podAssignments.forEach((pod) => {
        podHtml += `<div class='pod-card'><div class='pod-name'>${pod.id}</div>`;
        pod.services.forEach((svc) => {
          const statusBadge = svc.status === "running"
            ? `<span class="badge badge-grn">${svc.status}</span>`
            : `<span class="badge badge-amber">${svc.status || "pending"}</span>`;
          podHtml += `<div class='pod-svc'><span class='pod-svc-l'>${svc.component_id}</span><span class='pod-rows'>${svc.service_name}</span>${statusBadge}</div>`;
        });
        podHtml += `</div>`;
      });
      podHtml += "</div>";
      instancesBox.innerHTML = podHtml;
    } else if (instances.length) {
      // Fallback: show instances table if no pod assignments
      let instHtml = "<table><thead><tr><th>ID</th><th>Label</th><th>Group</th><th>Service</th><th>Status</th><th>Replicas</th></tr></thead><tbody>";
      instances.forEach((i) => {
        const statusBadge = i.status === "running"
          ? `<span class="badge badge-grn">${i.status}</span>`
          : `<span class="badge badge-red">${i.status || "unknown"}</span>`;
        instHtml += `<tr>
          <td class="mono-link">${i.id}</td>
          <td>${i.label || ""}</td>
          <td>${i.group || ""}</td>
          <td class="mono-link">${i.service}</td>
          <td>${statusBadge}</td>
          <td>${i.running_replicas}/${i.replicas}</td>
        </tr>`;
      });
      instHtml += "</tbody></table>";
      instancesBox.innerHTML = instHtml;
    } else {
      instancesBox.innerHTML = "Deploy an app to see instances.";
    }

    // URLs
    if (data.main_url) appUrl.textContent = data.main_url;
    if (data.orchestrator_api) appUrl.textContent = data.orchestrator_api;

    // Logs
    if (data.current) {
      const logRes = await fetch(`${API}/api/logs`);
      if (logRes.ok) {
        const logData = await logRes.json();
        logsBox.textContent = logData.lines.join("\n") || "No logs yet.";
      }
    }
  } catch (err) {
    console.error("Failed to load status:", err);
  }
}

// --- Polling ---
setInterval(() => {
  const activeTab = $(".tab.active");
  if (activeTab && activeTab.id === "tab-status") loadStatus();
}, 5000);
