/* Shared client utilities for AgriConnect AI */

function getCookie(name) {
  const value = `; ${document.cookie}`;
  const parts = value.split(`; ${name}=`);
  if (parts.length === 2) return parts.pop().split(";").shift();
  return "";
}

async function apiFetch(url, options = {}) {
  const opts = { credentials: "same-origin", ...options };
  opts.headers = opts.headers ? { ...options.headers } : {};

  if (!(opts.body instanceof FormData)) {
    if (opts.body && typeof opts.body === "object") {
      opts.body = JSON.stringify(opts.body);
      opts.headers["Content-Type"] = "application/json";
    }
  }
  const csrf = getCookie("csrftoken");
  if (csrf) {
    opts.headers["X-CSRFToken"] = csrf;
  }

  const res = await fetch(url, opts);
  let data = {};
  try {
    data = await res.json();
  } catch (e) {
    data = {};
  }
  if (!res.ok) {
    throw new Error(data.error || `Request failed (${res.status})`);
  }
  return data;
}

function showToast(message, type = "info") {
  let container = document.getElementById("toastContainer");
  if (!container) {
    container = document.createElement("div");
    container.id = "toastContainer";
    container.className = "toast-container";
    document.body.appendChild(container);
  }
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  el.textContent = message;
  container.appendChild(el);
  setTimeout(() => {
    el.remove();
  }, 4200);
}

function formatINR(val) {
  const num = Number(val || 0);
  return "₹" + num.toLocaleString("en-IN", { maximumFractionDigits: 2 });
}

function escapeHtml(str) {
  return String(str || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function connectLiveStream(handlers = {}) {
  if (!window.EventSource) return null;
  const es = new EventSource("/api/events/stream/");
  Object.entries(handlers).forEach(([eventName, fn]) => {
    es.addEventListener(eventName, (ev) => {
      try {
        const data = JSON.parse(ev.data);
        fn(data);
      } catch (err) {
        console.warn("SSE parse error", err);
      }
    });
  });
  return es;
}

async function logoutUser(redirectUrl = "/") {
  await apiFetch("/api/auth/logout/", { method: "POST" });
  window.location.href = redirectUrl;
}

/* SVG Line Chart for Market Intelligence */
function renderMarketChart(containerEl, series) {
  if (!containerEl) return;
  if (!series || series.length === 0) {
    containerEl.innerHTML = "<p style='color:var(--muted)'>No historical data available.</p>";
    return;
  }
  const w = 640;
  const h = 210;
  const pad = 36;
  const vals = series.map((s) => Number(s.modal_price));
  const minV = Math.min(...vals) * 0.95;
  const maxV = Math.max(...vals) * 1.05 || 100;
  const range = maxV - minV || 1;

  const pts = series.map((s, idx) => {
    const x = pad + (idx / Math.max(1, series.length - 1)) * (w - pad * 2);
    const y = h - pad - ((Number(s.modal_price) - minV) / range) * (h - pad * 2);
    return { x, y, label: s.date.slice(5), val: s.modal_price, mandi: s.mandi };
  });

  const polyline = pts.map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(" ");
  const area = `${pts[0].x},${h - pad} ${polyline} ${pts[pts.length - 1].x},${h - pad}`;

  containerEl.innerHTML = `
    <svg viewBox="0 0 ${w} ${h}" style="width:100%;height:auto;display:block;">
      <defs>
        <linearGradient id="agriGrad" x1="0" x2="0" y1="0" y2="1">
          <stop offset="0%" stop-color="#16a34a" stop-opacity="0.28"/>
          <stop offset="100%" stop-color="#16a34a" stop-opacity="0.02"/>
        </linearGradient>
      </defs>
      <line x1="${pad}" y1="${h - pad}" x2="${w - pad}" y2="${h - pad}" stroke="rgba(148,163,184,0.35)"/>
      <polygon points="${area}" fill="url(#agriGrad)"/>
      <polyline points="${polyline}" fill="none" stroke="#4ade80" stroke-width="3" stroke-linecap="round"/>
      ${pts
        .map(
          (p) => `
        <circle cx="${p.x}" cy="${p.y}" r="4.5" fill="#4ade80" stroke="#052e16" stroke-width="1.5">
          <title>${p.label} (${escapeHtml(p.mandi)}): ₹${p.val}</title>
        </circle>
        <text x="${p.x}" y="${h - 12}" text-anchor="middle" font-size="10" fill="#cbd5e1">${p.label}</text>
      `
        )
        .join("")}
      <text x="${pad}" y="16" font-size="11" fill="#86efac" font-weight="700">Max: ₹${Math.round(maxV)}</text>
      <text x="${pad + 110}" y="16" font-size="11" fill="#cbd5e1">Min: ₹${Math.round(minV)}</text>
    </svg>
  `;
}

function renderMandiBars(containerEl, mandis) {
  if (!containerEl) return;
  if (!mandis || mandis.length === 0) {
    containerEl.innerHTML = "<p style='color:var(--muted)'>No mandi comparisons available.</p>";
    return;
  }
  const top = Math.max(...mandis.map((m) => m.avg_modal), 1);
  containerEl.innerHTML = mandis
    .map((m) => {
      const pct = Math.max(12, Math.round((m.avg_modal / top) * 100));
      return `
      <div style="margin-bottom:10px;">
        <div style="display:flex;justify-content:space-between;font-size:0.86rem;font-weight:600;color:var(--text);">
          <span>${escapeHtml(m.mandi_name)} (${escapeHtml(m.state)})</span>
          <span style="color:#86efac;">${formatINR(m.avg_modal)} / qtl</span>
        </div>
        <div style="background:rgba(255,255,255,0.12);border-radius:999px;height:10px;margin-top:4px;overflow:hidden;">
          <div style="width:${pct}%;height:100%;background:linear-gradient(90deg,#16a34a,#4ade80);"></div>
        </div>
      </div>`;
    })
    .join("");
}

function stopVoicePlayback() {
  if ("speechSynthesis" in window) {
    try {
      window.speechSynthesis.cancel();
    } catch (err) {
      console.warn("Unable to stop speech synthesis", err);
    }
  }
}

function speakOutLoud(text, speechCode = "en-IN") {
  if (!text || !("speechSynthesis" in window)) return;
  try {
    window.speechSynthesis.cancel();
    const utter = new SpeechSynthesisUtterance(text);
    utter.lang = speechCode || "en-IN";
    window.speechSynthesis.speak(utter);
  } catch (err) {
    console.warn("TTS unavailable", err);
  }
}

function startVoiceCapture({ langCode = "en", languages = [], onStart, onResult, onError, onEnd }) {
  const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SpeechRecognition) {
    showToast("Speech recognition is not supported in this browser; please type or use quick voice buttons.", "error");
    if (onError) onError(new Error("SpeechRecognition unsupported"));
    return null;
  }
  const selected = (languages || []).find((l) => l.code === langCode);
  const rec = new SpeechRecognition();
  rec.lang = selected ? selected.speech_code : "en-IN";
  rec.interimResults = false;
  if (onStart) onStart();
  rec.onresult = (event) => {
    const transcript = event.results[0][0].transcript;
    if (onResult) onResult(transcript);
  };
  rec.onerror = (err) => {
    showToast("Could not capture voice input. Try typing or check mic permissions.", "error");
    if (onError) onError(err);
  };
  rec.onend = () => {
    if (onEnd) onEnd();
  };
  rec.start();
  return rec;
}

/* Multilingual AI + Voice Assistant Widget */
function initAIAssistantWidget(prefix, languages, onAction = null) {
  const langSelect = document.getElementById(`${prefix}Lang`);
  const chatLog = document.getElementById(`${prefix}ChatLog`);
  const input = document.getElementById(`${prefix}Input`);
  const sendBtn = document.getElementById(`${prefix}SendBtn`);
  const micBtn = document.getElementById(`${prefix}MicBtn`);
  const stopSpeakBtn = document.getElementById(`${prefix}StopSpeakBtn`);
  const speakToggle = document.getElementById(`${prefix}SpeakToggle`);
  if (!langSelect || !chatLog || !input || !sendBtn) return;

  function appendMsg(text, who) {
    const div = document.createElement("div");
    div.className = `chat-msg ${who}`;
    div.textContent = text;
    chatLog.appendChild(div);
    chatLog.scrollTop = chatLog.scrollHeight;
  }

  function speakText(text, speechCode) {
    if (!speakToggle || !speakToggle.checked) return;
    speakOutLoud(text, speechCode);
  }

  if (stopSpeakBtn) {
    stopSpeakBtn.addEventListener("click", () => {
      stopVoicePlayback();
      showToast("Speaker stopped.", "info");
    });
  }

  if (speakToggle) {
    speakToggle.addEventListener("change", () => {
      if (!speakToggle.checked) {
        stopVoicePlayback();
      }
    });
  }

  async function askAI(msgText, silent = false, actionHint = "") {
    const lang = langSelect.value || "en";
    if (msgText) appendMsg(msgText, "user");
    try {
      const data = await apiFetch("/api/ai/chat/", {
        method: "POST",
        body: { message: msgText, language: lang, action: actionHint },
      });
      appendMsg(data.reply, "bot");
      if (!silent) {
        speakText(data.reply, data.language?.speech_code);
      }
      if (onAction && data.ui_action) {
        onAction(data);
      }
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  sendBtn.addEventListener("click", () => {
    const val = input.value.trim();
    if (!val) return;
    input.value = "";
    askAI(val);
  });

  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      sendBtn.click();
    }
  });

  document.querySelectorAll(`[data-ai-prompt-${prefix}]`).forEach((btn) => {
    btn.addEventListener("click", () => {
      askAI(btn.getAttribute(`data-ai-prompt-${prefix}`));
    });
  });

  if (micBtn) {
    const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRecognition) {
      micBtn.title = "Browser speech input unsupported; type your query.";
    }
    micBtn.addEventListener("click", () => {
      startVoiceCapture({
        langCode: langSelect.value,
        languages,
        onStart: () => {
          micBtn.textContent = "Listening...";
        },
        onResult: (transcript) => {
          input.value = transcript;
          askAI(transcript);
        },
        onEnd: () => {
          micBtn.textContent = "Voice Mic";
        },
      });
    });
  }

  // Initial localized greeting (silent on page load until user interacts)
  askAI("", true);
}

/* Helper to generate a clean test payment screenshot PNG in-browser for quick hackathon demos */
function generateDemoReceiptPngFile(utrText, amountText) {
  return new Promise((resolve) => {
    const canvas = document.createElement("canvas");
    canvas.width = 520;
    canvas.height = 300;
    const ctx = canvas.getContext("2d");
    ctx.fillStyle = "#f0fdf4";
    ctx.fillRect(0, 0, 520, 300);
    ctx.strokeStyle = "#15803d";
    ctx.lineWidth = 4;
    ctx.strokeRect(10, 10, 500, 280);
    ctx.fillStyle = "#14532d";
    ctx.font = "bold 22px sans-serif";
    ctx.fillText("UPI PAYMENT SUCCESSFUL", 30, 55);
    ctx.fillStyle = "#152218";
    ctx.font = "16px sans-serif";
    ctx.fillText(`Amount Paid: ${amountText}`, 30, 110);
    ctx.fillText(`UTR Reference: ${utrText}`, 30, 150);
    ctx.fillText("Paid To: AI-KrishiSeva Direct Escrow", 30, 190);
    ctx.fillText(`Timestamp: ${new Date().toLocaleString()}`, 30, 230);
    canvas.toBlob((blob) => {
      resolve(new File([blob], `payment_${utrText}.png`, { type: "image/png" }));
    }, "image/png");
  });
}
