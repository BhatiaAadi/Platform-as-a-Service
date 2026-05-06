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
const componentList = $("#componentList");
const podTopo = $("#podTopo");
const appUrl = $("#appUrl");
const workerPool = $("#workerPool");
const orchestratePanel = $("#orchestratePanel");
const orchBody = $("#orchBody");
const btnOrchestrate = $("#btnOrchestrate");
const orchMsg = $("#orchMsg");
const orchResult = $("#orchResult");
const deployTable = $("#deployTable");
const noDeploy = $("#noDeploy");
const eventsBox = $("#eventsBox");
const instancesBox = $("#instancesBox");
const workersStatus = $("#workersStatus");
const containersOverview = $("#containersOverview");
const containersStatus = $("#containersStatus");
const logsBox = $("#logsBox");
const deployDetails = $("#deployDetails");
const deployMeta = $("#deployMeta");
const deployComponents = $("#deployComponents");
const deployPodTopo = $("#deployPodTopo");
const deployLogs = $("#deployLogs");
const serviceScale = $("#serviceScale");
const scaleMsg = $("#scaleMsg");
const deployLbMetrics = $("#deployLbMetrics");
const lbMetricsStatus = $("#lbMetricsStatus");

// --- State ---
let currentDeployment = null;
let currentBuild = null;
let currentComponents = [];
let selectedBuildId = null;
let selectedDeployment = null;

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
    if (btn.dataset.tab === "mongodb") loadMongoDB();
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

let currentOrchUrl = null;

function setAppUrl(url) {
  if (!url) {
    appUrl.textContent = "n/a";
    appUrl.classList.add("text-muted");
    orchestratePanel.style.display = "none";
    currentOrchUrl = null;
    return;
  }
  appUrl.innerHTML = `<code style="user-select:all;cursor:text">${url}</code> <span class="badge badge-muted" style="cursor:pointer" onclick="navigator.clipboard.writeText('${url}')">copy</span>`;
  appUrl.classList.remove("text-muted");
  orchestratePanel.style.display = "block";
  currentOrchUrl = url;
}

function renderWorkers(workers) {
  if (!workers || !workers.length) return "<div class=\"text-muted\">No workers available.</div>";
  let html = "<div class=\"table-wrap\"><table><thead><tr><th>VM / Worker</th><th>Tenant</th><th>Container</th><th>Components</th><th>Replicas</th><th>Status</th></tr></thead><tbody>";
  workers.forEach((w) => {
    const nodeId = w.node_id || "unknown";
    const tenants = w.tenants || {};
    const tenantIds = Object.keys(tenants);
    if (!tenantIds.length) {
      html += `<tr>
        <td class="mono-link">${nodeId}</td>
        <td class="text-muted">—</td>
        <td class="text-muted">—</td>
        <td class="text-muted">—</td>
        <td class="text-muted">0</td>
        <td><span class="badge badge-muted">idle</span></td>
      </tr>`;
      return;
    }
    tenantIds.forEach((tid) => {
      const tenant = tenants[tid];
      const components = tenant.components || {};
      const compIds = Object.keys(components);
      const totalReplicas = compIds.reduce((sum, cid) => sum + (Array.isArray(components[cid]) ? components[cid].length : 0), 0);
      const ctrId = tenant.container_id || "";
      const ctrName = tenant.container_name || "";
      const ctrDisplay = ctrId ? `<span class="badge badge-grn" title="${ctrName}">${ctrId}</span>` : `<span class="badge badge-amber">in-process</span>`;
      html += `<tr>
        <td class="mono-link">${nodeId}</td>
        <td class="mono-link">${tid}</td>
        <td>${ctrDisplay}</td>
        <td>${compIds.length > 0 ? compIds.map(c => `<span class="badge badge-muted" style="margin:1px">${c}</span>`).join(" ") : "—"}</td>
        <td class="mono-link">${totalReplicas}</td>
        <td><span class="badge badge-grn">running</span></td>
      </tr>`;
    });
  });
  html += "</tbody></table></div>";
  return html;
}

function renderContainers(containers, dockerAvailable) {
  if (!dockerAvailable) return "<div class=\"text-muted\">Docker not available — VMs run in-process.</div>";
  if (!containers || !containers.length) return "<div class=\"text-muted\">No VM containers running. Deploy an app to spawn VMs.</div>";
  let html = "<div class=\"table-wrap\"><table><thead><tr><th>Container ID</th><th>Name</th><th>Image</th><th>Status</th></tr></thead><tbody>";
  containers.forEach((c) => {
    const statusLower = (c.status || "").toLowerCase();
    const isUp = statusLower.startsWith("up");
    const badge = isUp
      ? `<span class="badge badge-grn">${c.status}</span>`
      : `<span class="badge badge-amber">${c.status}</span>`;
    html += `<tr>
      <td class="mono-link">${c.container_id || ""}</td>
      <td class="mono-link">${c.name || ""}</td>
      <td class="mono-link">${c.image || ""}</td>
      <td>${badge}</td>
    </tr>`;
  });
  html += "</tbody></table></div>";
  return html;
}

function buildPodReplicaRows(podAssignments) {
  const replicaCursor = {};
  const rows = [];
  (podAssignments || []).forEach((pod) => {
    const podId = pod.id || `pod-${(pod.index || 0) + 1}`;
    const services = Array.isArray(pod.services) ? pod.services : [];
    if (!services.length) {
      rows.push({
        podId,
        componentId: "(empty)",
        replicaLabel: "-",
        serviceName: podId,
        status: "pending",
      });
      return;
    }
    services.forEach((svc) => {
      const componentId = String(svc.component_id || "unknown");
      replicaCursor[componentId] = (replicaCursor[componentId] || 0) + 1;
      rows.push({
        podId,
        componentId,
        replicaLabel: `${componentId} #${replicaCursor[componentId]}`,
        serviceName: String(svc.service_name || podId),
        status: String(svc.status || "pending"),
      });
    });
  });
  return rows;
}

function renderPodTopologyTable(podAssignments) {
  const rows = buildPodReplicaRows(podAssignments);
  if (!rows.length) return "<div class=\"text-muted\">No pod assignments available.</div>";
  let html = "<div class=\"table-wrap\"><table><thead><tr><th>Pod</th><th>Component</th><th>Replica</th><th>Container</th><th>Status</th></tr></thead><tbody>";
  rows.forEach((row) => {
    const isRunning = row.status.toLowerCase().startsWith("running");
    const badge = isRunning
      ? `<span class=\"badge badge-grn\">${row.status}</span>`
      : `<span class=\"badge badge-amber\">${row.status}</span>`;
    html += `<tr>
      <td class=\"mono-link\">${row.podId}</td>
      <td class=\"mono-link\">${row.componentId}</td>
      <td class=\"mono-link\">${row.replicaLabel}</td>
      <td class=\"mono-link\">${row.serviceName}</td>
      <td>${badge}</td>
    </tr>`;
  });
  html += "</tbody></table></div>";
  return html;
}

function renderLbMetricsTable(lbMetrics) {
  const rows = (lbMetrics && lbMetrics.instances) ? lbMetrics.instances : [];
  if (!rows.length) return "<div class=\"text-muted\">No LB instances registered.</div>";
  let html = "<div class=\"table-wrap\"><table><thead><tr><th>Target</th><th>Instance</th><th>Pod</th><th>RPS(1s)</th><th>Last Seen (s)</th></tr></thead><tbody>";
  rows.forEach((row) => {
    html += `<tr>
      <td class=\"mono-link\">${row.target || `${row.target_kind}.${row.target_name}`}</td>
      <td class=\"mono-link\">${row.instance_id || ""}</td>
      <td class=\"mono-link\">${row.pod_id || ""}</td>
      <td class=\"mono-link\">${row.rps_1s ?? 0}</td>
      <td class=\"mono-link\">${row.last_seen_age_s ?? ""}</td>
    </tr>`;
  });
  html += "</tbody></table></div>";
  return html;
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
  } finally {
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
  } finally {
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
    setAppUrl(data.orchestrator_api || data.main_url || "");
    updatePodTopology();
    loadWorkers();
    loadStatus();
  } catch (err) {
    showMsg(deployMsg, `Deploy failed: ${err.message}`, "red");
  } finally {
    btnDeployNew.disabled = false;
    btnDeployNew.textContent = "Deploy";
  }
});


// --- Orchestrate ---
btnOrchestrate.addEventListener("click", async () => {
  if (!currentOrchUrl) return;
  btnOrchestrate.disabled = true;
  btnOrchestrate.textContent = "Sending...";
  orchResult.style.display = "none";
  showMsg(orchMsg, "Sending request...");
  try {
    let body;
    try { body = JSON.parse(orchBody.value); } catch (e) { throw new Error("Invalid JSON in request body"); }
    const res = await fetch(currentOrchUrl, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (!res.ok) throw new Error(await res.text());
    const data = await res.json();
    orchResult.textContent = JSON.stringify(data, null, 2);
    orchResult.style.display = "block";
    showMsg(orchMsg, "Response received!", "grn");
  } catch (err) {
    showMsg(orchMsg, `Request failed: ${err.message}`, "red");
  } finally {
    btnOrchestrate.disabled = false;
    btnOrchestrate.textContent = "Send Request";
  }
});

// --- Pod Topology ---
function updatePodTopology() {
  if (!currentComponents.length) return;
  const podCount = Math.max(1, parseInt(podCountInput.value, 10) || 1);
  const pods = Array.from({ length: podCount }, () => []);

  currentComponents.forEach((c) => {
    let target = 0;
    let min = pods[0].length;
    for (let i = 1; i < pods.length; i++) {
      if (pods[i].length < min) {
        min = pods[i].length;
        target = i;
      }
    }
    pods[target].push(c.id);
  });

  let html = "";
  pods.forEach((items, index) => {
    html += `<div class="pod-card"><div class="pod-name">pod-${index + 1}</div>`;
    if (!items.length) {
      html += `<div class="pod-svc"><span class="pod-svc-l">(empty)</span><span class="pod-rows">pod-${index + 1}</span></div>`;
    } else {
      items.forEach((id) => {
        html += `<div class="pod-svc"><span class="pod-svc-l">${id}</span><span class="pod-rows">pod-${index + 1}</span></div>`;
      });
    }
    html += `</div>`;
  });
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

    deployTable.querySelectorAll("tr.deploy-row").forEach((row, index) => {
      row.dataset.buildId = items[index].build_id;
      row.addEventListener("click", () => {
        const buildId = row.dataset.buildId;
        if (buildId) loadDeploymentDetails(buildId);
      });
    });

    // Wire up buttons
    deployTable.querySelectorAll("[data-select]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        selectedBuildId = btn.dataset.select;
        btn.outerHTML = `<span class="badge badge-grn">selected</span>`;
        if (selectedBuildId) loadDeploymentDetails(selectedBuildId);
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

async function loadDeploymentDetails(buildId) {
  if (!buildId) return;
  selectedDeployment = buildId;
  deployMeta.textContent = "Loading deployment details...";
  deployComponents.innerHTML = "";
  deployPodTopo.innerHTML = "";
  serviceScale.innerHTML = "";
  if (deployLbMetrics) deployLbMetrics.innerHTML = "";
  deployLogs.textContent = "Loading logs...";

  try {
    const res = await fetch(`${API}/api/deployments/${buildId}`);
    if (!res.ok) throw new Error(await res.text());
    const data = await res.json();
    const isActive = Boolean(data.active);

    deployMeta.textContent = `${data.app_id} • ${data.build_id.slice(0, 12)} • ${isActive ? "Active" : "Built"}`;

    const comps = data.components || [];
    if (!comps.length) {
      deployComponents.innerHTML = "<div class=\"text-muted\">No component metadata available.</div>";
    } else {
      deployComponents.innerHTML = comps.map((c) => {
        return `<div class="pod-svc">
          <span class="pod-svc-l">${c.id}</span>
          <span class="pod-rows">pod container</span>
          <span class="badge badge-muted">single per pod</span>
        </div>`;
      }).join("") + "<div class=\"text-muted\" style=\"margin-top:6px\">Per-component scaling is managed across pods.</div>";
    }

    if (!isActive) {
      serviceScale.innerHTML = "<div class=\"text-muted\">Service scaling is available only for the active deployment.</div>";
      deployPodTopo.innerHTML = "<div class=\"text-muted\">Pod topology is available only for the active deployment.</div>";
      if (deployLbMetrics) deployLbMetrics.innerHTML = "<div class=\"text-muted\">LB metrics are available only for the active deployment.</div>";
    } else {
      const statusRes = await fetch(`${API}/api/status`);
      const statusData = statusRes.ok ? await statusRes.json() : {};
      const podAssignments = statusData.pod_assignments || [];
      const counts = {};
      podAssignments.forEach((pod) => {
        (pod.services || []).forEach((svc) => {
          const id = svc.component_id;
          if (!id) return;
          counts[id] = (counts[id] || 0) + 1;
        });
      });

      deployPodTopo.innerHTML = renderPodTopologyTable(podAssignments);
      if (deployLbMetrics) deployLbMetrics.innerHTML = renderLbMetricsTable(statusData.lb_metrics || {});

      serviceScale.innerHTML = comps.map((c) => {
        const count = counts[c.id] || 0;
        const scalable = !c.expose_http;
        const canRemove = count > 0;
        const btn = scalable
          ? `<div class=\"btns\">
              <button class=\"btn btn-sm btn-sm-g\" data-scale=\"${c.id}\" data-count=\"${count}\" data-dir=\"up\">+ Add</button>
              <button class=\"btn btn-sm btn-sm-r\" data-scale=\"${c.id}\" data-count=\"${count}\" data-dir=\"down\" ${canRemove ? "" : "disabled"}>- Remove</button>
            </div>`
          : `<span class=\"badge badge-muted\">fixed</span>`;
        return `<div class=\"pod-svc\">
          <span class=\"pod-svc-l\">${c.id}</span>
          <span class=\"pod-rows\">instances: ${count}</span>
          ${btn}
        </div>`;
      }).join("");

      serviceScale.querySelectorAll("[data-scale]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const componentId = btn.dataset.scale;
          const current = parseInt(btn.dataset.count, 10) || 0;
          const direction = btn.dataset.dir || "up";
          const target = direction === "down" ? Math.max(0, current - 1) : current + 1;
          btn.disabled = true;
          showMsg(scaleMsg, `Scaling ${componentId} to ${target}...`);
          try {
            const res = await fetch(`${API}/api/scale`, {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ component_id: componentId, replicas: target }),
            });
            if (!res.ok) throw new Error(await res.text());
            const payload = await res.json();
            const lastEvent = (payload.events || [])[payload.events.length - 1];
            const suffix = lastEvent && lastEvent.pod ? ` on ${lastEvent.pod}` : "";
            showMsg(scaleMsg, `Scaled ${componentId} to ${target}${suffix}.`, "grn");
            loadDeploymentDetails(buildId);
            loadStatus();
          } catch (err) {
            showMsg(scaleMsg, `Scale failed: ${err.message}`, "red");
            btn.disabled = false;
          }
        });
      });
    }
  } catch (err) {
    deployMeta.textContent = "Failed to load deployment details.";
    deployLogs.textContent = "";
  }
}

// --- Workers ---
async function loadWorkers() {
  try {
    const res = await fetch(`${API}/api/status`);
    if (!res.ok) return;
    const data = await res.json();
    const workers = data.workers || [];
    if (workerPool) workerPool.innerHTML = renderWorkers(workers);
    const containers = data.containers || [];
    const dockerOk = Boolean(data.docker_available);
    if (containersOverview) containersOverview.innerHTML = renderContainers(containers, dockerOk);
  } catch (err) {
    console.error("Failed to load workers:", err);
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

    // Workers / VMs
    const workers = data.workers || [];
    if (workersStatus) workersStatus.innerHTML = renderWorkers(workers);
    if (workerPool) workerPool.innerHTML = renderWorkers(workers);

    // Docker Containers
    const containers = data.containers || [];
    const dockerOk = Boolean(data.docker_available);
    if (containersStatus) containersStatus.innerHTML = renderContainers(containers, dockerOk);
    if (containersOverview) containersOverview.innerHTML = renderContainers(containers, dockerOk);

    // Pod Assignments
    const podAssignments = data.pod_assignments || [];
    const instances = data.instances || [];
    let podHtml = "";
    if (podAssignments.length) {
      podHtml = renderPodTopologyTable(podAssignments);
      instancesBox.innerHTML = podHtml;
    } else if (instances.length) {
      let instHtml = "<div class=\"table-wrap\"><table><thead><tr><th>ID</th><th>Label</th><th>Group</th><th>Service</th><th>Status</th><th>Replicas</th></tr></thead><tbody>";
      instances.forEach((i) => {
        const statusText = String(i.status || "unknown");
        const statusBadge = statusText.toLowerCase().startsWith("running")
          ? `<span class="badge badge-grn">${statusText}</span>`
          : `<span class="badge badge-red">${statusText}</span>`;
        instHtml += `<tr>
          <td class="mono-link">${i.id}</td>
          <td>${i.label || ""}</td>
          <td>${i.group || ""}</td>
          <td class="mono-link">${i.service}</td>
          <td>${statusBadge}</td>
          <td>${i.running_replicas}/${i.replicas}</td>
        </tr>`;
      });
      instHtml += "</tbody></table></div>";
      instancesBox.innerHTML = instHtml;
    } else {
      instancesBox.innerHTML = "Deploy an app to see instances.";
    }
    if (lbMetricsStatus) {
      lbMetricsStatus.innerHTML = renderLbMetricsTable(data.lb_metrics || {});
    }

    // URLs (only set if not already set from deploy)
    if (!currentOrchUrl) {
      if (data.orchestrator_api) setAppUrl(data.orchestrator_api);
      else if (data.main_url) setAppUrl(data.main_url);
    }

    // Logs
    const logRes = await fetch(`${API}/api/logs`);
    if (logRes.ok) {
      const logData = await logRes.json();
      logsBox.textContent = logData.lines.join("\n") || "No logs yet.";
    }
  } catch (err) {
    console.error("Failed to load status:", err);
  }
}

// --- MongoDB ---
const mongoStatus = $("#mongoStatus");
const mongoBuilds = $("#mongoBuilds");
const mongoSnapshots = $("#mongoSnapshots");
const mongoEvents = $("#mongoEvents");

async function loadMongoDB() {
  if (mongoStatus) mongoStatus.textContent = "Checking MongoDB registry...";
  if (mongoBuilds) mongoBuilds.innerHTML = "Loading builds...";
  if (mongoSnapshots) mongoSnapshots.innerHTML = "Loading snapshots...";
  if (mongoEvents) mongoEvents.innerHTML = "Loading events...";

  // 1. Connection status
  try {
    const statusRes = await fetch(`${API}/api/registry/status`);
    const statusData = await statusRes.json();
    if (mongoStatus) {
      if (statusData.connected) {
        const cols = statusData.collections || {};
        mongoStatus.innerHTML = `<span style="color:var(--grn)">Connected</span> to <code>${statusData.database}</code> at <code>${statusData.uri}</code><br>`
          + `<span class="text-muted" style="font-size:12px">`
          + `${cols.deployment_snapshots || 0} snapshots · ${cols.build_artifacts || 0} builds · ${cols.platform_events || 0} events</span>`;
      } else {
        mongoStatus.innerHTML = `<span style="color:var(--red)">Disconnected</span> — ${statusData.error || "unknown error"}<br>`
          + `<span class="text-muted" style="font-size:12px">URI: ${statusData.uri}</span>`;
      }
    }
  } catch (err) {
    if (mongoStatus) {
      mongoStatus.innerHTML = `<span style="color:var(--red)">Error</span>: ${err.message}`;
    }
  }

  // 2. Build artifacts
  try {
    const buildRes = await fetch(`${API}/api/registry/builds`);
    if (buildRes.ok) {
      const buildData = await buildRes.json();
      const builds = buildData.builds || [];
      if (!builds.length) {
        if (mongoBuilds) mongoBuilds.innerHTML = `<div class="text-muted">No builds yet. Upload and build an app to populate this.</div>`;
      } else {
        let html = `<div class="table-wrap"><table><thead><tr><th>Build ID</th><th>App ID</th><th>Entrypoint</th><th>Components</th><th>Broker</th><th>Created</th></tr></thead><tbody>`;
        builds.forEach((b) => {
          const comps = (b.components || []).map(c => c.component_id || c).join(", ");
          html += `<tr>
            <td class="mono-link">${b.build_id || "—"}</td>
            <td class="mono-link">${b.app_id || "—"}</td>
            <td class="mono-link">${b.entrypoint || "—"}</td>
            <td style="font-size:12px">${comps || "—"}</td>
            <td class="mono-link">${b.broker_mode || "—"}</td>
            <td class="mono-link">${b.created_at ? b.created_at.replace("T", " ").slice(0, 19) : "—"}</td>
          </tr>`;
        });
        html += `</tbody></table></div>`;
        if (mongoBuilds) mongoBuilds.innerHTML = html;
      }
    } else {
      if (mongoBuilds) mongoBuilds.innerHTML = `<div class="text-muted">Could not load builds (${buildRes.status}).</div>`;
    }
  } catch (err) {
    if (mongoBuilds) mongoBuilds.innerHTML = `<div class="text-muted">Error loading builds: ${err.message}</div>`;
  }

  // 3. Deployment snapshots
  try {
    const snapRes = await fetch(`${API}/api/registry/deployments`);
    if (snapRes.ok) {
      const snapData = await snapRes.json();
      const snapshots = snapData.snapshots || [];
      if (!snapshots.length) {
        if (mongoSnapshots) mongoSnapshots.innerHTML = `<div class="text-muted">No deployment snapshots yet. Deploy an app to see snapshots here.</div>`;
      } else {
        let html = `<div class="table-wrap"><table><thead><tr><th>Tenant</th><th>App ID</th><th>Build ID</th><th>Entrypoint</th><th>Instances</th><th>Pods</th><th>Updated</th></tr></thead><tbody>`;
        snapshots.forEach((s) => {
          const instances = s.instances || {};
          const placements = s.placements || [];
          const instStr = Object.entries(instances).map(([k, v]) => `${k}: ${v}`).join(", ") || "—";
          const podCount = placements.filter(p => (p.services || []).length > 0).length;
          const updated = s.updated_at ? s.updated_at.replace("T", " ").slice(0, 19) : "—";
          html += `<tr>
            <td class="mono-link">${s.tenant_id || "—"}</td>
            <td class="mono-link">${s.app_id || "—"}</td>
            <td class="mono-link">${(s.build_id || "").slice(0, 12)}</td>
            <td class="mono-link">${s.entrypoint || "—"}</td>
            <td style="font-size:12px">${instStr}</td>
            <td class="mono-link">${podCount}</td>
            <td class="mono-link">${updated}</td>
          </tr>`;
        });
        html += `</tbody></table></div>`;

        snapshots.forEach((s, idx) => {
          html += `<details style="margin-top:12px;border:1px solid var(--border);border-radius:8px;padding:10px">`;
          html += `<summary style="cursor:pointer;font-weight:500;font-size:13px">${s.tenant_id || "snapshot-" + idx} — ${s.app_id || "?"}</summary>`;
          if (s.instances_yaml) html += `<div style="margin-top:8px"><div class="comp-group-title">instances.yaml</div><pre class="scroll-box" style="max-height:150px;white-space:pre;word-break:normal">${s.instances_yaml}</pre></div>`;
          if (s.pod_yaml) html += `<div style="margin-top:8px"><div class="comp-group-title">pod.yaml</div><pre class="scroll-box" style="max-height:200px;white-space:pre;word-break:normal">${s.pod_yaml}</pre></div>`;
          if (s.deployment_json) html += `<div style="margin-top:8px"><div class="comp-group-title">deployment.json</div><pre class="scroll-box" style="max-height:250px;white-space:pre;word-break:normal">${s.deployment_json}</pre></div>`;
          html += `</details>`;
        });
        if (mongoSnapshots) mongoSnapshots.innerHTML = html;
      }
    } else {
      if (mongoSnapshots) mongoSnapshots.innerHTML = `<div class="text-muted">Could not load snapshots (${snapRes.status}).</div>`;
    }
  } catch (err) {
    if (mongoSnapshots) mongoSnapshots.innerHTML = `<div class="text-muted">Error: ${err.message}</div>`;
  }

  // 4. Event log
  try {
    const evtRes = await fetch(`${API}/api/registry/events`);
    if (evtRes.ok) {
      const evtData = await evtRes.json();
      const events = evtData.events || [];
      if (!events.length) {
        if (mongoEvents) mongoEvents.innerHTML = `<div class="text-muted">No events yet. Build, deploy, or scale an app to generate events.</div>`;
      } else {
        let html = `<div class="table-wrap"><table><thead><tr><th>Timestamp</th><th>Event</th><th>Tenant</th><th>Details</th></tr></thead><tbody>`;
        events.forEach((e) => {
          const ts = e.timestamp ? e.timestamp.replace("T", " ").slice(0, 19) : "—";
          const evtBadge = e.event_type === "deploy"
            ? `<span class="badge badge-grn">${e.event_type}</span>`
            : e.event_type === "scale"
            ? `<span class="badge badge-amber">${e.event_type}</span>`
            : `<span class="badge badge-muted">${e.event_type}</span>`;
          const detail = e.detail || {};
          const detailStr = Object.entries(detail).map(([k, v]) => `${k}: ${typeof v === "object" ? JSON.stringify(v) : v}`).join(", ") || "—";
          html += `<tr>
            <td class="mono-link">${ts}</td>
            <td>${evtBadge}</td>
            <td class="mono-link">${e.tenant_id || "—"}</td>
            <td style="font-size:12px">${detailStr}</td>
          </tr>`;
        });
        html += `</tbody></table></div>`;
        if (mongoEvents) mongoEvents.innerHTML = html;
      }
    } else {
      if (mongoEvents) mongoEvents.innerHTML = `<div class="text-muted">Could not load events (${evtRes.status}).</div>`;
    }
  } catch (err) {
    if (mongoEvents) mongoEvents.innerHTML = `<div class="text-muted">Error: ${err.message}</div>`;
  }
}

// --- Polling ---
setInterval(() => {
  const activeTab = document.querySelector(".tab.active");
  if (activeTab?.id === "tab-status") {
    loadStatus();
  }
}, 5000);
