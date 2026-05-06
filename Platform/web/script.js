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
const btnDownloadTemplate = $("#btnDownloadTemplate");
const deployMsg = $("#deployMsg");
const componentList = $("#componentList");
const appUrl = $("#appUrl");
const deployTable = $("#deployTable");
const noDeploy = $("#noDeploy");
const eventsBox = $("#eventsBox");
const instancesBox = $("#instancesBox");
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
const mongoStatusCard = $("#mongoStatusCard");
const mongoSnapshots = $("#mongoSnapshots");

// --- State ---
let currentDeployment = null;
let currentBuild = null;
let currentComponents = [];
let selectedBuildId = null;
let selectedDeployment = null;

// --- Tabs ---
function activateTab(tabName) {
  tabBtns.forEach((b) => b.classList.toggle("active", b.dataset.tab === tabName));
  tabs.forEach((t) => t.classList.remove("active"));
  const target = document.getElementById("tab-" + tabName);
  if (target) target.classList.add("active");
}

tabBtns.forEach((btn) => {
  btn.addEventListener("click", () => {
    activateTab(btn.dataset.tab);
    if (btn.dataset.tab === "deployments") loadDeployments();
    if (btn.dataset.tab === "status") loadStatus();
    if (btn.dataset.tab === "mongo") loadMongoRegistry();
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

async function readErrorMessage(res) {
  const text = await res.text();
  try {
    const parsed = JSON.parse(text);
    if (parsed && typeof parsed.detail === "string" && parsed.detail.trim()) {
      return parsed.detail;
    }
    if (parsed && typeof parsed.error === "string" && parsed.error.trim()) {
      return parsed.error;
    }
  } catch (_) {
    // Fall back to plain text when the response body is not JSON.
  }
  return text || `Request failed with status ${res.status}`;
}

function setAppUrl(url) {
  if (!url) {
    appUrl.textContent = "n/a";
    appUrl.classList.add("text-muted");
    return;
  }
  appUrl.innerHTML = `<a href="${url}" target="_blank" rel="noreferrer">${url}</a>`;
  appUrl.classList.remove("text-muted");
}

function buildPodReplicaRows(podAssignments) {
  const replicaCursor = {};
  const rows = [];
  (podAssignments || []).forEach((pod) => {
    const podId = pod.pod_id || pod.node_id || pod.id || `pod-${(pod.index || rows.length) + 1}`;
    const services = Array.isArray(pod.services) ? pod.services : [];
    if (!services.length) {
      rows.push({
        podId,
        nodeId: String(pod.node_id || ""),
        componentId: "(empty)",
        replicaLabel: "-",
        imageRef: String(pod.image_ref || ""),
        artifactId: String(pod.artifact_id || ""),
        status: "pending",
      });
      return;
    }
    services.forEach((svc) => {
      const componentId = String(svc.component_id || "unknown");
      replicaCursor[componentId] = (replicaCursor[componentId] || 0) + 1;
      rows.push({
        podId,
        nodeId: String(pod.node_id || ""),
        componentId,
        replicaLabel: `${componentId} #${String(svc.replica_index || replicaCursor[componentId])}`,
        imageRef: String(svc.image_ref || pod.image_ref || ""),
        artifactId: String(svc.artifact_id || pod.artifact_id || ""),
        status: String(svc.status || "pending"),
      });
    });
  });
  return rows;
}

function renderPodTopologyTable(podAssignments) {
  const rows = buildPodReplicaRows(podAssignments);
  if (!rows.length) return "<div class=\"text-muted\">No pod assignments available.</div>";
  let html = "<table><thead><tr><th>Pod</th><th>VM</th><th>Component</th><th>Replica</th><th>Image</th><th>Artifact</th><th>Status</th></tr></thead><tbody>";
  rows.forEach((row) => {
    const isRunning = row.status.toLowerCase().startsWith("running");
    const badge = isRunning
      ? `<span class=\"badge badge-grn\">${row.status}</span>`
      : `<span class=\"badge badge-amber\">${row.status}</span>`;
    html += `<tr>
      <td class=\"mono-link\">${row.podId}</td>
      <td class=\"mono-link\">${row.nodeId || ""}</td>
      <td class=\"mono-link\">${row.componentId}</td>
      <td class=\"mono-link\">${row.replicaLabel}</td>
      <td class=\"mono-link\">${row.imageRef || ""}</td>
      <td class=\"mono-link\">${row.artifactId || ""}</td>
      <td>${badge}</td>
    </tr>`;
  });
  html += "</tbody></table>";
  return html;
}

function renderLbMetricsTable(lbMetrics) {
  const rows = (lbMetrics && lbMetrics.instances) ? lbMetrics.instances : [];
  if (!rows.length) return "<div class=\"text-muted\">No LB instances registered.</div>";
  let html = "<table><thead><tr><th>Target</th><th>Instance</th><th>Pod</th><th>RPS(1s)</th><th>Last Seen (s)</th></tr></thead><tbody>";
  rows.forEach((row) => {
    const rps = row.rps_1s != null ? row.rps_1s : 0;
    const lastSeen = row.last_seen_age_s != null ? row.last_seen_age_s : "";
    html += `<tr>
      <td class=\"mono-link\">${row.target || `${row.target_kind}.${row.target_name}`}</td>
      <td class=\"mono-link\">${row.instance_id || ""}</td>
      <td class=\"mono-link\">${row.pod_id || ""}</td>
      <td class=\"mono-link\">${rps}</td>
      <td class=\"mono-link\">${lastSeen}</td>
    </tr>`;
  });
  html += "</tbody></table>";
  return html;
}

function renderInstanceEditor(components, counts) {
  if (!components.length) {
    return "<div class=\"text-muted\">No components available.</div>";
  }
  return components.map((c) => {
    const count = counts[c.id] != null ? counts[c.id] : 0;
    const fixed = Boolean(c.expose_http);
    const control = fixed
      ? `<span class=\"badge badge-muted\">fixed entrypoint</span>`
      : `<div class=\"scale-controls\">
          <button class=\"btn btn-sm\" data-step=\"${c.id}\" data-dir=\"down\">-</button>
          <input class=\"input instance-input\" type=\"number\" min=\"0\" max=\"50\" value=\"${count}\" data-instance=\"${c.id}\"/>
          <button class=\"btn btn-sm\" data-step=\"${c.id}\" data-dir=\"up\">+</button>
          <button class=\"btn btn-sm btn-sm-g\" data-apply-instance=\"${c.id}\">Apply</button>
        </div>`;
    return `<div class=\"pod-svc instance-row\">
      <span class=\"pod-svc-l\">${c.id}</span>
      <span class=\"pod-rows\">${c.group || "component"}</span>
      ${control}
    </div>`;
  }).join("");
}

function renderMongoStatus(status, error = "") {
  if (!status) {
    return "<div class=\"text-muted\">MongoDB status is unavailable.</div>";
  }
  const badge = status.ok
    ? `<span class="badge badge-grn">connected</span>`
    : `<span class="badge badge-amber">unavailable</span>`;
  const extra = error ? `<div class="text-muted" style="margin-top:8px">${error}</div>` : "";
  return `<div class="mongo-status">
    <div class="pod-svc">
      <span class="pod-svc-l">Connection</span>
      ${badge}
    </div>
    <div class="pod-svc">
      <span class="pod-svc-l">URI</span>
      <span class="pod-rows">${status.uri || "n/a"}</span>
    </div>
    <div class="pod-svc">
      <span class="pod-svc-l">Database</span>
      <span class="pod-rows">${status.database || "n/a"}</span>
    </div>
    <div class="pod-svc">
      <span class="pod-svc-l">Collection</span>
      <span class="pod-rows">${status.collection || "deployment_snapshots"}</span>
    </div>
    <div class="pod-svc">
      <span class="pod-svc-l">Snapshots</span>
      <span class="pod-rows">${status.snapshot_count != null ? status.snapshot_count : "unknown"}</span>
    </div>
    <div class="text-muted" style="margin-top:8px">${status.message || "No status message."}</div>
    ${extra}
  </div>`;
}

function renderMongoSnapshots(snapshots) {
  if (!snapshots.length) {
    return "<div class=\"text-muted\">No deployment snapshots have been persisted yet.</div>";
  }
  return snapshots.map((snap) => {
    const instances = snap.instances_yaml || JSON.stringify({ instances: snap.instances || {} }, null, 2);
    const placements = snap.pod_yaml || JSON.stringify({ placements: snap.placements || [] }, null, 2);
    const deploymentJson = snap.deployment_json || JSON.stringify(snap, null, 2);
    return `<div class="mongo-snapshot">
      <div class="pod-svc">
        <span class="pod-svc-l">${snap.tenant_id || "tenant"}</span>
        <span class="pod-rows">${snap.app_id || "app"} • ${(snap.build_id || "").slice(0, 12)}</span>
      </div>
      <div class="snapshot-grid">
        <div>
          <div class="comp-group-title">instances.yaml</div>
          <div class="scroll-box light snapshot-box">${instances}</div>
        </div>
        <div>
          <div class="comp-group-title">pod.yaml</div>
          <div class="scroll-box light snapshot-box">${placements}</div>
        </div>
        <div>
          <div class="comp-group-title">deployment.json</div>
          <div class="scroll-box light snapshot-box">${deploymentJson}</div>
        </div>
      </div>
    </div>`;
  }).join("");
}

async function loadMongoRegistry() {
  if (mongoStatusCard) {
    mongoStatusCard.innerHTML = "<div class=\"text-muted\">Checking MongoDB registry...</div>";
  }
  if (mongoSnapshots) {
    mongoSnapshots.innerHTML = "<div class=\"text-muted\">Loading snapshots...</div>";
  }

  try {
    const res = await fetch(`${API}/api/registry/deployments`);
    if (!res.ok) throw new Error(await readErrorMessage(res));
    const data = await res.json();
    if (mongoStatusCard) {
      mongoStatusCard.innerHTML = renderMongoStatus(data.status, data.error || "");
    }
    if (mongoSnapshots) {
      mongoSnapshots.innerHTML = renderMongoSnapshots(data.snapshots || []);
    }
  } catch (err) {
    if (mongoStatusCard) {
      mongoStatusCard.innerHTML = renderMongoStatus(null, `Failed to load registry: ${err.message}`);
    }
    if (mongoSnapshots) {
      mongoSnapshots.innerHTML = "<div class=\"text-muted\">Could not load deployment snapshots.</div>";
    }
  }
}

// --- Download Template ---
if (btnDownloadTemplate) {
  btnDownloadTemplate.addEventListener("click", async () => {
    try {
      btnDownloadTemplate.disabled = true;
      btnDownloadTemplate.textContent = "Downloading...";
      const res = await fetch(`${API}/api/template-zip`);
      if (!res.ok) throw new Error("Failed to download template");
      
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "template_app.zip";
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
      
      showMsg(deployMsg, "Template downloaded successfully", "grn");
    } catch (err) {
      showMsg(deployMsg, `Download failed: ${err.message}`, "red");
    } finally {
      btnDownloadTemplate.disabled = false;
      btnDownloadTemplate.textContent = "Download Template";
    }
  });
}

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
    if (!res.ok) throw new Error(await readErrorMessage(res));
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
      const instances = `<span class="badge badge-muted">${c.instances || 1}x</span>`;
      const port = c.host_port ? `:${c.host_port}` : "";
      html += `<div class="comp-item">
        <span class="comp-item-name">${c.id}</span>
        <span class="comp-item-label">${c.label || ""}</span>
        ${instances}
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

  const payload = {
    deployment_id: currentDeployment.deployment_id,
  };

  try {
    const res = await fetch(`${API}/api/build`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!res.ok) throw new Error(await readErrorMessage(res));
    const data = await res.json();
    currentBuild = data;
    showMsg(deployMsg, `Build ${data.build_id} complete (${data.image_ref || "platform image"})`, "grn");
    btnDeployNew.disabled = false;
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

  const payload = {
    build_id: currentBuild.build_id,
    deployment_id: currentDeployment.deployment_id,
  };

  try {
    const res = await fetch(`${API}/api/deploy`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!res.ok) throw new Error(await readErrorMessage(res));
    const data = await res.json();
    showMsg(deployMsg, `Deployed! App ID: ${data.app_id}`, "grn");
    setAppUrl(data.orchestrator_api || data.main_url || "");
    activateTab("deployments");
    await loadDeployments();
    await loadDeploymentDetails(data.build_id);
    loadStatus();
  } catch (err) {
    showMsg(deployMsg, `Deploy failed: ${err.message}`, "red");
  } finally {
    btnDeployNew.disabled = false;
    btnDeployNew.textContent = "Deploy";
  }
});

// --- Deployments ---
async function loadDeployments() {
  try {
    const res = await fetch(`${API}/api/deployments`);
    if (!res.ok) throw new Error(await readErrorMessage(res));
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
        : `<span class="badge badge-muted">Deployed</span>`;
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
    if (!res.ok) throw new Error(await readErrorMessage(res));
    const data = await res.json();
    const isActive = Boolean(data.active);

    deployMeta.textContent = `${data.app_id} • ${data.build_id.slice(0, 12)} • ${isActive ? "Active" : "Built"}`;

    const comps = data.components || [];
    if (!comps.length) {
      deployComponents.innerHTML = "<div class=\"text-muted\">No component metadata available.</div>";
    } else {
      deployComponents.innerHTML = comps.map((c) => {
        const fixed = c.expose_http ? `<span class="badge badge-muted">entrypoint</span>` : "";
        return `<div class="pod-svc">
          <span class="pod-svc-l">${c.id}</span>
          <span class="pod-rows">${c.group || "component"}</span>
          ${fixed}
        </div>`;
      }).join("") + "<div class=\"text-muted\" style=\"margin-top:6px\">Placement is managed by the platform.</div>";
    }

    if (!isActive) {
      serviceScale.innerHTML = "<div class=\"text-muted\">Instance changes are available only for the active deployment.</div>";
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

      serviceScale.innerHTML = renderInstanceEditor(comps, counts);

      serviceScale.querySelectorAll("[data-step]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const componentId = btn.dataset.step;
          const input = serviceScale.querySelector(`[data-instance="${componentId}"]`);
          if (!input) return;
          const current = parseInt(input.value, 10) || 0;
          const next = btn.dataset.dir === "down" ? Math.max(0, current - 1) : Math.min(50, current + 1);
          input.value = String(next);
        });
      });

      serviceScale.querySelectorAll("[data-apply-instance]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const componentId = btn.dataset.applyInstance;
          const input = serviceScale.querySelector(`[data-instance="${componentId}"]`);
          const rawValue = input ? input.value : "0";
          const target = Math.max(0, parseInt(rawValue || "0", 10) || 0);
          btn.disabled = true;
          showMsg(scaleMsg, `Setting ${componentId} to ${target} instances...`);
          try {
            const res = await fetch(`${API}/api/scale`, {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ component_id: componentId, replicas: target }),
            });
            if (!res.ok) throw new Error(await readErrorMessage(res));
            await res.json();
            showMsg(scaleMsg, `${componentId} is now set to ${target} instances.`, "grn");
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

// --- Status ---
async function loadStatus() {
  try {
    const res = await fetch(`${API}/api/status`);
    if (!res.ok) throw new Error(await readErrorMessage(res));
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
      podHtml = renderPodTopologyTable(podAssignments);
      instancesBox.innerHTML = podHtml;
    } else if (instances.length) {
      // Fallback: show instances table if no pod assignments
      let instHtml = "<table><thead><tr><th>ID</th><th>Label</th><th>Group</th><th>Service</th><th>Status</th><th>Replicas</th></tr></thead><tbody>";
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
      instHtml += "</tbody></table>";
      instancesBox.innerHTML = instHtml;
    } else {
      instancesBox.innerHTML = "Deploy an app to see instances.";
    }
    if (lbMetricsStatus) {
      lbMetricsStatus.innerHTML = renderLbMetricsTable(data.lb_metrics || {});
    }

    // URLs
    if (data.orchestrator_api) setAppUrl(data.orchestrator_api);
    else if (data.main_url) setAppUrl(data.main_url);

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
  const activeTab = document.querySelector(".tab.active");
  if (activeTab && activeTab.id === "tab-status") {
    loadStatus();
  }
}, 5000);
