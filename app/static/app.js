const state = {
  botId: localStorage.getItem("sia.botId") || "",
  meetingUrl: localStorage.getItem("sia.meetingUrl") || "",
  accessToken: localStorage.getItem("sia.accessToken") || "",
  pollTimer: null,
};

const els = {
  joinForm: document.querySelector("#joinForm"),
  meetingUrl: document.querySelector("#meetingUrl"),
  accessToken: document.querySelector("#accessToken"),
  joinButton: document.querySelector("#joinButton"),
  removeButton: document.querySelector("#removeButton"),
  refreshButton: document.querySelector("#refreshButton"),
  clearLogButton: document.querySelector("#clearLogButton"),
  connectionStatus: document.querySelector("#connectionStatus"),
  botId: document.querySelector("#botId"),
  botStatus: document.querySelector("#botStatus"),
  meetingLabel: document.querySelector("#meetingLabel"),
  activityLog: document.querySelector("#activityLog"),
};

function headers() {
  const result = { "Content-Type": "application/json" };
  const token = els.accessToken.value.trim();
  if (token) {
    result["X-Access-Token"] = token;
  }
  return result;
}

async function request(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: {
      ...headers(),
      ...(options.headers || {}),
    },
  });

  const text = await response.text();
  const body = text ? JSON.parse(text) : {};

  if (!response.ok) {
    const detail = Array.isArray(body.detail)
      ? body.detail.map((item) => item.msg || item.detail || JSON.stringify(item)).join("; ")
      : body.detail || body.message || `HTTP ${response.status}`;
    throw new Error(detail);
  }

  return body;
}

function setBusy(isBusy) {
  els.joinButton.disabled = isBusy;
  els.refreshButton.disabled = isBusy || !state.botId;
  els.removeButton.disabled = isBusy || !state.botId;
  els.connectionStatus.textContent = isBusy ? "Working" : "Ready";
}

function render() {
  els.meetingUrl.value = state.meetingUrl;
  els.accessToken.value = state.accessToken;
  els.botId.textContent = state.botId || "None";
  els.meetingLabel.textContent = state.meetingUrl || "Not joined";
  els.removeButton.disabled = !state.botId;
  els.refreshButton.disabled = !state.botId;
}

function remember() {
  if (state.botId) {
    localStorage.setItem("sia.botId", state.botId);
  } else {
    localStorage.removeItem("sia.botId");
  }
  if (state.meetingUrl) {
    localStorage.setItem("sia.meetingUrl", state.meetingUrl);
  } else {
    localStorage.removeItem("sia.meetingUrl");
  }
  if (state.accessToken) {
    localStorage.setItem("sia.accessToken", state.accessToken);
  } else {
    localStorage.removeItem("sia.accessToken");
  }
}

function log(message, kind = "info") {
  const item = document.createElement("li");
  const time = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  item.innerHTML = `<strong>${time}</strong> ${message}`;
  item.dataset.kind = kind;
  els.activityLog.prepend(item);
}

async function joinMeeting(event) {
  event.preventDefault();
  const meetingUrl = els.meetingUrl.value.trim();
  state.accessToken = els.accessToken.value.trim();

  setBusy(true);
  try {
    const data = await request("/api/v1/meetings/join", {
      method: "POST",
      body: JSON.stringify({ meeting_url: meetingUrl }),
    });

    state.botId = data.bot_id;
    state.meetingUrl = data.meeting_url;
    els.botStatus.textContent = data.status || "Created";
    remember();
    render();
    log(`Join requested for ${state.meetingUrl}.`);
    startPolling();
  } catch (error) {
    log(error.message, "error");
  } finally {
    setBusy(false);
  }
}

async function refreshStatus() {
  if (!state.botId) {
    return;
  }

  state.accessToken = els.accessToken.value.trim();
  remember();

  try {
    const data = await request(`/api/v1/meetings/${encodeURIComponent(state.botId)}/status`);
    els.botStatus.textContent = data.bot.status;
    state.meetingUrl = data.bot.meeting_url || state.meetingUrl;
    remember();
    render();
  } catch (error) {
    log(error.message, "error");
  }
}

async function removeBot() {
  if (!state.botId) {
    return;
  }

  const botId = state.botId;
  state.accessToken = els.accessToken.value.trim();
  setBusy(true);

  try {
    const data = await request(`/api/v1/meetings/${encodeURIComponent(botId)}`, {
      method: "DELETE",
    });
    stopPolling();
    state.botId = "";
    els.botStatus.textContent = data.status || "Removed";
    log(`Remove requested for bot ${botId}.`);
    remember();
    render();
  } catch (error) {
    log(error.message, "error");
  } finally {
    setBusy(false);
  }
}

function startPolling() {
  stopPolling();
  if (!state.botId) {
    return;
  }
  state.pollTimer = window.setInterval(refreshStatus, 5000);
}

function stopPolling() {
  if (state.pollTimer) {
    window.clearInterval(state.pollTimer);
    state.pollTimer = null;
  }
}

els.joinForm.addEventListener("submit", joinMeeting);
els.refreshButton.addEventListener("click", refreshStatus);
els.removeButton.addEventListener("click", removeBot);
els.clearLogButton.addEventListener("click", () => {
  els.activityLog.textContent = "";
});

render();
if (state.botId) {
  startPolling();
  refreshStatus();
}
