(function () {
  "use strict";

  var STORAGE_KEY = "jtp_chat_v1";
  var state = {
    threadId: null,
    messages: [],
    loading: false,
    ttsEnabled: false
  };
  var TTS_KEY = "jtp_tts_enabled";

  var stream = document.getElementById("stream");
  var messagesEl = document.getElementById("messages");
  var emptyEl = document.getElementById("empty");
  var input = document.getElementById("input");
  var sendBtn = document.getElementById("send");
  var composer = document.getElementById("composer");
  var newChatBtn = document.getElementById("newChat");
  var imageBtn = document.getElementById("imageBtn");
  var imageInput = document.getElementById("imageInput");
  var voiceBtn = document.getElementById("voiceBtn");
  var ttsToggle = document.getElementById("ttsToggle");
  var threadLabel = document.getElementById("threadLabel");
  var toast = document.getElementById("toast");
  var toastTimer = null;

  var KIND_LABELS = {
    create_student: "建档",
    create_lesson: "加课",
    update_lesson: "改课",
    cancel_lesson: "取消课",
    apply_schedule: "排课"
  };

  function now() {
    return new Date().toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" });
  }

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text != null) node.textContent = text;
    return node;
  }

  // 把纯文本里的 http(s) 地址变成可点链接，新窗口打开
  // 遇到中文标点或汉字就截断，避免把「…abc123，请点开」整段吞进 href
  var URL_RE = /https?:\/\/[^\s<>"'，。；：、（）【】「」！？\u4e00-\u9fff]+/gi;
  var TRAILING = /[，。；：、）】」』！？,.;:)\]!?]+$/;

  function appendRichText(container, text, linkClass) {
    var source = text || "";
    if (!source) return;
    var last = 0;
    var match;
    URL_RE.lastIndex = 0;
    while ((match = URL_RE.exec(source)) !== null) {
      var url = match[0].replace(TRAILING, "");
      if (match.index > last) {
        container.appendChild(document.createTextNode(source.slice(last, match.index)));
      }
      var link = el("a", linkClass, url);
      link.href = url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      container.appendChild(link);
      last = match.index + url.length;
      URL_RE.lastIndex = last;
    }
    if (last < source.length) {
      container.appendChild(document.createTextNode(source.slice(last)));
    }
  }

  function save() {
    try {
      // 图片 data URL 体积大，不写入 sessionStorage，刷新后只保留文字记录
      var messages = state.messages.map(function (message) {
        if (!message.image) return message;
        var copy = {};
        Object.keys(message).forEach(function (key) {
          if (key !== "image") copy[key] = message[key];
        });
        return copy;
      });
      sessionStorage.setItem(
        STORAGE_KEY,
        JSON.stringify({ threadId: state.threadId, messages: messages })
      );
    } catch (error) {
      // 隐私模式或存储满时忽略，不影响对话
    }
  }

  function restore() {
    try {
      var raw = sessionStorage.getItem(STORAGE_KEY);
      if (!raw) return;
      var data = JSON.parse(raw);
      if (data && Array.isArray(data.messages)) {
        state.threadId = data.threadId || null;
        state.messages = data.messages.map(function (message) {
          // 刷新时不要保留“提交中”的中间态，避免按钮永久禁用
          if (message.cardStatus === "提交中…") message.cardStatus = "";
          message.cardBusy = false;
          return message;
        });
      }
    } catch (error) {
      state.messages = [];
    }
  }

  function updateThreadLabel() {
    if (!threadLabel) return;
    threadLabel.textContent = state.threadId
      ? "#" + state.threadId.slice(0, 8).toUpperCase()
      : "NEW THREAD";
  }

  function showToast(text) {
    if (!toast) return;
    toast.textContent = text;
    toast.hidden = false;
    window.requestAnimationFrame(function () {
      toast.classList.add("is-visible");
    });
    window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(function () {
      toast.classList.remove("is-visible");
      window.setTimeout(function () {
        toast.hidden = true;
      }, 220);
    }, 2200);
  }

  var currentTtsAudio = null;
  var ttsMode = null;

  function cleanForSpeech(text) {
    return (text || "")
      .replace(/\|/g, "，")
      .replace(/-{3,}/g, " ")
      .replace(/[#*_`>]/g, "")
      .replace(/\s+/g, " ")
      .trim();
  }

  function speak(text, force) {
    if (!force && !state.ttsEnabled) return;
    var content = cleanForSpeech(text);
    if (!content) return;
    if (content.length > 300) content = content.slice(0, 300);

    fetchTtsMode().then(function (mode) {
      if (mode === "local") speakLocal(content);
      else speakBrowser(content);
    });
  }

  function fetchTtsMode() {
    if (ttsMode) return Promise.resolve(ttsMode);
    return fetch("/api/tts/config")
      .then(function (resp) { return resp.json(); })
      .then(function (data) {
        ttsMode = (data && data.provider) || "browser";
        return ttsMode;
      })
      .catch(function () {
        ttsMode = "browser";
        return ttsMode;
      });
  }

  function stopAudio() {
    if (!currentTtsAudio) return;
    try { currentTtsAudio.pause(); } catch (error) { /* 已停止 */ }
    if (currentTtsAudio.src) URL.revokeObjectURL(currentTtsAudio.src);
    currentTtsAudio = null;
  }

  // 手机浏览器会拦截“非用户手势”触发的自动播放：在手势里先放一段静音解锁
  function unlockAudio() {
    try {
      var audio = new Audio("data:audio/wav;base64,UklGRiQAAABXQVZFZm10IBAAAAABAAEAgD4AAAB9AAACABAAZGF0YQAAAAA=");
      audio.volume = 0;
      audio.play().catch(function () { /* 忽略即可 */ });
    } catch (error) {
      // 老浏览器不支持 data 音频，退回浏览器朗读
    }
  }

  function speakLocal(content) {
    stopAudio();
    fetch("/api/tts", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: content })
    })
      .then(function (resp) {
        if (!resp.ok) throw new Error("tts " + resp.status);
        return resp.blob();
      })
      .then(function (blob) {
        var url = URL.createObjectURL(blob);
        var audio = new Audio(url);
        currentTtsAudio = audio;
        audio.onended = function () {
          URL.revokeObjectURL(url);
          if (currentTtsAudio === audio) currentTtsAudio = null;
        };
        return audio.play().catch(function () {
          // 浏览器拦截自动播放时静默，不打断对话
          URL.revokeObjectURL(url);
          if (currentTtsAudio === audio) currentTtsAudio = null;
        });
      })
      .catch(function () {
        // 服务端合成失败，退回浏览器朗读
        speakBrowser(content);
      });
  }

  function speakBrowser(content) {
    if (!window.speechSynthesis || !window.SpeechSynthesisUtterance) return;

    window.speechSynthesis.cancel();
    var utterance = new SpeechSynthesisUtterance(content);
    utterance.lang = "zh-CN";
    utterance.rate = 1;
    utterance.pitch = 1;
    var voices = window.speechSynthesis.getVoices
      ? window.speechSynthesis.getVoices()
      : [];
    var chineseVoice = voices.find(function (voice) {
      return voice.lang && voice.lang.toLowerCase().indexOf("zh") === 0;
    });
    if (chineseVoice) utterance.voice = chineseVoice;
    window.speechSynthesis.speak(utterance);
  }

  function updateTtsButton() {
    if (!ttsToggle) return;
    ttsToggle.textContent = "语音播报：" + (state.ttsEnabled ? "开" : "关");
    ttsToggle.setAttribute("aria-pressed", state.ttsEnabled ? "true" : "false");
    ttsToggle.classList.toggle("is-on", state.ttsEnabled);
  }

  function initTts() {
    try {
      state.ttsEnabled = localStorage.getItem(TTS_KEY) === "1";
    } catch (error) {
      state.ttsEnabled = false;
    }
    updateTtsButton();
  }

  function toggleTts() {
    state.ttsEnabled = !state.ttsEnabled;
    try {
      localStorage.setItem(TTS_KEY, state.ttsEnabled ? "1" : "0");
    } catch (error) {
      // 隐私模式忽略
    }
    if (!state.ttsEnabled) {
      stopAudio();
      if (window.speechSynthesis) window.speechSynthesis.cancel();
    }
    updateTtsButton();
    if (state.ttsEnabled) unlockAudio();
    showToast(state.ttsEnabled ? "已开启语音播报" : "已关闭语音播报");
  }

  function scrollToBottom() {
    window.requestAnimationFrame(function () {
      stream.scrollTop = stream.scrollHeight;
    });
  }

  function renderTyping() {
    var wrap = el("div", "msg assistant");
    wrap.appendChild(el("div", "msg-meta", "JTP / ASSISTANT"));
    var typing = el("div", "typing");
    typing.appendChild(el("span"));
    typing.appendChild(el("span"));
    typing.appendChild(el("span"));
    wrap.appendChild(typing);
    return wrap;
  }

  function renderCard(message) {
    var card = el("div", "confirm-card");
    if (message.cardDone) card.classList.add("is-done");

    var head = el("div", "confirm-head");
    head.appendChild(el("span", "mono", "PENDING / 待确认"));
    head.appendChild(
      el(
        "span",
        "confirm-kind",
        KIND_LABELS[message.pending && message.pending.type] || "写操作"
      )
    );
    card.appendChild(head);

    card.appendChild(
      el("p", "confirm-summary", (message.pending && message.pending.summary) || "待确认操作")
    );

    var actions = el("div", "confirm-actions");
    (message.options || []).forEach(function (option) {
      var button = el("button", "choice choice-" + String(option.key || "").toLowerCase());
      button.type = "button";
      button.appendChild(el("b", null, option.key));
      button.appendChild(document.createTextNode(option.label));
      if (message.cardBusy || message.cardDone) button.disabled = true;

      button.addEventListener("click", function () {
        if (message.cardBusy || message.cardDone) return;
        if (option.value === "edit") {
          var box = card.querySelector(".edit-box");
          if (!box) return;
          box.hidden = false;
          var textarea = box.querySelector("textarea");
          if (textarea) textarea.focus();
          return;
        }

        var statusText = option.value === "confirm" ? "已提交确认" : "已取消";
        message.cardBusy = true;
        message.cardStatus = "提交中…";
        save();
        render();

        sendPayload(option.key, option.key + " · " + option.label, false, {
          onSuccess: function () {
            message.cardBusy = false;
            message.cardDone = true;
            message.cardStatus = statusText;
            save();
            render();
          },
          onError: function () {
            message.cardBusy = false;
            message.cardStatus = "提交失败，请重试";
            save();
            render();
          }
        });
      });

      actions.appendChild(button);
    });
    card.appendChild(actions);

    var box = el("div", "edit-box");
    box.hidden = true;
    var textarea = document.createElement("textarea");
    textarea.placeholder = "例如：改成下午 3 点，或者换成李娜";
    box.appendChild(textarea);
    var row = el("div", "edit-row");
    var cancelEdit = el("button", "choice", "收起");
    cancelEdit.type = "button";
    cancelEdit.addEventListener("click", function () {
      box.hidden = true;
    });
    var submitEdit = el("button", "choice choice-a", "提交修改");
    submitEdit.type = "button";
    submitEdit.addEventListener("click", function () {
      var text = textarea.value.trim();
      if (!text || message.cardBusy || message.cardDone) return;
      message.cardBusy = true;
      message.cardStatus = "提交中…";
      save();
      render();
      sendPayload(text, text, true, {
        onSuccess: function () {
          message.cardBusy = false;
          message.cardDone = true;
          message.cardStatus = "已提交修改";
          save();
          render();
        },
        onError: function () {
          message.cardBusy = false;
          message.cardStatus = "提交失败，请重试";
          save();
          render();
        }
      });
    });
    row.appendChild(cancelEdit);
    row.appendChild(submitEdit);
    box.appendChild(row);
    card.appendChild(box);

    if (message.cardStatus) {
      card.appendChild(el("div", "confirm-status", message.cardStatus));
    }
    return card;
  }

  function renderMessage(message) {
    var wrap = el("div", "msg " + message.role);
    var meta = el(
      "div",
      "msg-meta",
      (message.role === "user" ? "COACH" : "JTP / ASSISTANT") + " / " + (message.time || "")
    );
    if (
      message.role === "assistant" &&
      message.text &&
      window.speechSynthesis &&
      window.SpeechSynthesisUtterance
    ) {
      var replay = el("button", "tts-replay", "朗读");
      replay.type = "button";
      replay.addEventListener("click", function () {
        speak(message.text, true);
      });
      meta.appendChild(replay);
    }
    wrap.appendChild(meta);

    if (message.image) {
      var image = document.createElement("img");
      image.className = "msg-image";
      image.src = message.image;
      image.alt = "上传的地址截图";
      wrap.appendChild(image);
    }

    var bubble = el("div", "bubble");
    appendRichText(bubble, message.text, "bubble-link");
    wrap.appendChild(bubble);

    if (message.role === "assistant" && message.pending && message.options && message.options.length) {
      wrap.appendChild(renderCard(message));
    }
    if (
      message.role === "assistant" &&
      message.notifications &&
      message.notifications.length
    ) {
      wrap.appendChild(renderSmsCards(message.notifications));
    }
    return wrap;
  }

  function renderSmsCards(items) {
    var wrap = el("div", "sms-cards");
    var head = el("div", "sms-head");
    head.appendChild(el("span", "mono", "MOCK SMS / 已发送通知"));
    head.appendChild(el("span", "sms-count", items.length + " 条"));
    wrap.appendChild(head);

    items.forEach(function (item) {
      var card = el("div", "sms-card");
      var meta = el("div", "sms-meta");
      meta.appendChild(
        el("span", "sms-to", "收件人 " + (item.student_phone || "未填写手机号"))
      );
      var status = item.delivery_status;
      var tone = status === "sent" ? "ok" : status === "failed" ? "bad" : "warn";
      var text = status === "sent" ? "已发送" : status === "failed" ? "发送失败" : "待发送";
      meta.appendChild(el("span", "sms-badge is-" + tone, text));
      card.appendChild(meta);

      var content = el("p", "sms-content");
      appendRichText(content, item.content || item.error || "", "sms-url");
      card.appendChild(content);

      if (item.receipt_path) {
        var link = el("a", "sms-link", "打开回执页 →");
        link.href = item.receipt_path;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        card.appendChild(link);
      }
      wrap.appendChild(card);
    });
    return wrap;
  }

  function render() {
    if (!messagesEl || !emptyEl) return;
    messagesEl.innerHTML = "";

    var hasMessages = state.messages.length > 0;
    emptyEl.hidden = hasMessages;
    messagesEl.hidden = !hasMessages;

    state.messages.forEach(function (message) {
      messagesEl.appendChild(renderMessage(message));
    });

    if (state.loading) {
      messagesEl.appendChild(renderTyping());
    }

    if (sendBtn) sendBtn.disabled = state.loading;
    updateThreadLabel();
    scrollToBottom();
  }

  async function sendPayload(text, displayText, edit, callbacks) {
    if (state.loading || !text) return;
    callbacks = callbacks || {};

    state.messages.push({
      role: "user",
      text: displayText || text,
      time: now()
    });
    state.loading = true;
    save();
    render();

    try {
      var response = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          message: text,
          thread_id: state.threadId,
          edit: !!edit
        })
      });

      if (!response.ok) {
        var detail = null;
        try {
          detail = await response.json();
        } catch (error) {
          detail = null;
        }
        throw new Error((detail && detail.detail) || "HTTP " + response.status);
      }

      var data = await response.json();
      state.threadId = data.thread_id;
      state.loading = false;
      state.messages.push({
        role: "assistant",
        text: data.reply || "",
        time: now(),
        pending: data.pending_action || null,
        options: data.options || [],
        // 排课落库后自动发送的 Mock 短信：正文、收件人与回执链接
        notifications: data.notifications || []
      });
      save();
      render();
      if (state.ttsEnabled) speak(data.reply || "", true);
      if (callbacks.onSuccess) callbacks.onSuccess();
    } catch (error) {
      state.loading = false;
      state.messages.push({
        role: "assistant",
        text: "请求失败：" + (error && error.message ? error.message : "未知错误") + "\n请稍后重试。",
        time: now(),
        isError: true
      });
      save();
      render();
      if (callbacks.onError) callbacks.onError(error);
    }
  }

  function readFileAsDataUrl(file) {
    return new Promise(function (resolve, reject) {
      var reader = new FileReader();
      reader.onload = function () {
        resolve(reader.result);
      };
      reader.onerror = reject;
      reader.readAsDataURL(file);
    });
  }

  async function readError(response) {
    try {
      var data = await response.json();
      if (data && data.detail) {
        if (typeof data.detail === "string") return data.detail;
        if (data.detail.message) return data.detail.message;
      }
    } catch (error) {
      // 非 JSON 响应
    }
    return "HTTP " + response.status;
  }

  async function uploadImage(file) {
    if (!file || state.loading) return;
    if (!/^image\//.test(file.type || "")) {
      showToast("请选择图片文件");
      return;
    }
    if (file.size > 5 * 1024 * 1024) {
      showToast("图片不能超过 5MB");
      return;
    }

    var imageData = null;
    try {
      imageData = await readFileAsDataUrl(file);
    } catch (error) {
      imageData = null;
    }

    state.messages.push({
      role: "user",
      text: "上传图片：" + file.name,
      image: imageData,
      time: now()
    });
    state.loading = true;
    save();
    render();

    var form = new FormData();
    form.append("file", file);

    try {
      var response = await fetch("/api/chat/image", { method: "POST", body: form });
      if (response.status === 401) {
        window.location.href = "/login?next=/chat";
        return;
      }
      if (!response.ok) throw new Error(await readError(response));

      var data = await response.json();
      state.loading = false;

      var lines = [];
      var fillText = "";

      if (data.scene === "student") {
        var profile = data.profile || {};
        var missingLabels = {
          name: "姓名",
          phone: "手机号",
          address: "地址",
          purchased_minutes: "购买课时"
        };

        lines.push("识别到学员资料：");
        lines.push("姓名：" + (profile.name || "未识别"));
        lines.push("手机号：" + (profile.phone || "未识别"));
        lines.push("地址：" + (profile.address || "未识别"));
        lines.push(
          "购买课时：" +
            (profile.purchased_minutes
              ? profile.purchased_minutes + " 分钟"
              : "未识别")
        );
        if (profile.time_preference) {
          lines.push("时间偏好：" + profile.time_preference);
        }
        if (data.lng != null && data.lat != null) {
          lines.push(
            "坐标已解析：" +
              Number(data.lng).toFixed(6) +
              ", " +
              Number(data.lat).toFixed(6)
          );
        }
        if (data.note) lines.push(data.note);
        if (data.missing && data.missing.length) {
          lines.push(
            "还需要补充：" +
              data.missing
                .map(function (key) {
                  return missingLabels[key] || key;
                })
                .join("、")
          );
        }

        if (profile.name && profile.phone) {
          var parts = ["给" + profile.name + "建档"];
          parts.push("手机号 " + profile.phone);
          if (profile.address) parts.push("地址 " + profile.address);
          if (profile.purchased_minutes) {
            parts.push("购买课时 " + profile.purchased_minutes + " 分钟");
          }
          if (profile.time_preference) {
            parts.push("时间偏好 " + profile.time_preference);
          }
          fillText = parts.join("，") + "。";
        }
      } else {
        lines.push("已识别地址：" + data.address);
        if (data.lng != null && data.lat != null) {
          lines.push(
            "坐标已解析：" +
              Number(data.lng).toFixed(6) +
              ", " +
              Number(data.lat).toFixed(6)
          );
        }
        if (data.note) lines.push(data.note);
        if (data.address) fillText = "地址：" + data.address + "\n";
      }

      state.messages.push({
        role: "assistant",
        text: lines.join("\n"),
        time: now(),
        imageAddress: data.address
      });
      save();
      render();

      // 识别结果自动带回输入框，教练确认/补全后发送即可
      if (input && fillText && !input.value.trim()) {
        input.value = fillText;
        autoResize();
        input.focus();
      }
      showToast(
        data.scene === "student"
          ? "识别到学员资料，请确认后发送"
          : "地址已识别，可继续补充学员信息"
      );
    } catch (error) {
      state.loading = false;
      state.messages.push({
        role: "assistant",
        text: "图片识别失败：" + (error && error.message ? error.message : "未知错误"),
        time: now(),
        isError: true
      });
      save();
      render();
    }
  }

  var recorder = {
    active: false,
    context: null,
    stream: null,
    source: null,
    processor: null,
    chunks: [],
    sampleRate: 0,
    startedAt: 0,
    timer: null
  };

  function mergeChunks(chunks) {
    var total = chunks.reduce(function (sum, chunk) {
      return sum + chunk.length;
    }, 0);
    var merged = new Float32Array(total);
    var offset = 0;
    chunks.forEach(function (chunk) {
      merged.set(chunk, offset);
      offset += chunk.length;
    });
    return merged;
  }

  function downsample(samples, inputRate, outputRate) {
    if (inputRate === outputRate) return samples;
    var ratio = inputRate / outputRate;
    var length = Math.floor(samples.length / ratio);
    var result = new Float32Array(length);
    for (var i = 0; i < length; i += 1) {
      var start = Math.floor(i * ratio);
      var end = Math.min(Math.floor((i + 1) * ratio), samples.length);
      var sum = 0;
      for (var j = start; j < end; j += 1) sum += samples[j];
      result[i] = sum / Math.max(1, end - start);
    }
    return result;
  }

  function encodePcm16(samples) {
    var buffer = new ArrayBuffer(samples.length * 2);
    var view = new DataView(buffer);
    for (var i = 0; i < samples.length; i += 1) {
      var value = Math.max(-1, Math.min(1, samples[i]));
      view.setInt16(i * 2, value < 0 ? value * 0x8000 : value * 0x7fff, true);
    }
    return buffer;
  }

  function arrayBufferToBase64(buffer) {
    var bytes = new Uint8Array(buffer);
    var binary = "";
    var size = 0x8000;
    for (var i = 0; i < bytes.length; i += size) {
      binary += String.fromCharCode.apply(null, bytes.subarray(i, i + size));
    }
    return window.btoa(binary);
  }

  async function startRecording() {
    if (window.speechSynthesis) window.speechSynthesis.cancel();
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      showToast("当前浏览器不支持录音");
      return;
    }
    if (recorder.active) return;
    if (state.loading) {
      showToast("请等当前回复完成后再录音");
      return;
    }

    try {
      var stream = await navigator.mediaDevices.getUserMedia({
        audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true }
      });
      var Ctx = window.AudioContext || window.webkitAudioContext;
      var context = new Ctx();
      if (context.state === "suspended") await context.resume();

      var source = context.createMediaStreamSource(stream);
      var processor = context.createScriptProcessor(4096, 1, 1);
      recorder = {
        active: true,
        context: context,
        stream: stream,
        source: source,
        processor: processor,
        chunks: [],
        sampleRate: context.sampleRate,
        startedAt: Date.now(),
        timer: null
      };

      processor.onaudioprocess = function (event) {
        if (!recorder.active) return;
        recorder.chunks.push(new Float32Array(event.inputBuffer.getChannelData(0)));
      };
      source.connect(processor);
      processor.connect(context.destination);

      voiceBtn.classList.add("is-recording");
      showToast("正在录音，再点一次结束（最长 60 秒）");
      recorder.timer = window.setInterval(function () {
        if (recorder.active && Date.now() - recorder.startedAt >= 60000) {
          stopRecording();
        }
      }, 500);
    } catch (error) {
      showToast("无法使用麦克风：" + (error.message || "权限被拒绝"));
    }
  }

  async function stopRecording() {
    if (!recorder.active) return;
    var duration = Date.now() - recorder.startedAt;
    recorder.active = false;
    voiceBtn.classList.remove("is-recording");
    window.clearInterval(recorder.timer);

    try { recorder.processor.disconnect(); } catch (error) { /* 已断开 */ }
    try { recorder.source.disconnect(); } catch (error) { /* 已断开 */ }
    try {
      recorder.stream.getTracks().forEach(function (track) {
        track.stop();
      });
    } catch (error) { /* 已释放 */ }
    try { recorder.context.close(); } catch (error) { /* 已关闭 */ }

    if (duration < 500) {
      showToast("录音太短，请再说一次");
      return;
    }

    var samples = mergeChunks(recorder.chunks);
    if (!samples.length) {
      showToast("没有录到声音");
      return;
    }
    // 手机/微信里麦克风被静音或权限异常时音频接近全零，模型会幻觉成“我”
    var peak = 0;
    for (var p = 0; p < samples.length; p += 8) {
      var level = Math.abs(samples[p]);
      if (level > peak) peak = level;
    }
    if (peak < 0.02) {
      showToast("没录到声音：请检查麦克风权限，靠近手机再说一次");
      return;
    }
    var target = downsample(samples, recorder.sampleRate, 16000);
    await uploadVoice(encodePcm16(target), 16000);
  }

  async function uploadVoice(pcmBuffer, sampleRate) {
    if (state.loading) return;
    voiceBtn.disabled = true;
    showToast("正在识别语音…");

    var payload = JSON.stringify({
      audio_data: arrayBufferToBase64(pcmBuffer),
      sample_rate: sampleRate
    });
    // 网络层失败（含服务重启、信号切换）自动重试一次；业务错误不重试
    var response = null;
    var lastError = null;
    for (var attempt = 1; attempt <= 2; attempt += 1) {
      var controller = window.AbortController ? new AbortController() : null;
      var timer = controller
        ? window.setTimeout(function () { controller.abort(); }, 60000)
        : null;
      try {
        response = await fetch("/api/chat/voice", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: payload,
          signal: controller ? controller.signal : undefined
        });
      } catch (error) {
        response = null;
        lastError = error && error.name === "AbortError"
          ? new Error("识别等待超过 60 秒")
          : new Error("网络中断（Failed to fetch）");
        if (attempt === 1) showToast("网络不稳定，正在重试…");
      } finally {
        if (timer) window.clearTimeout(timer);
      }
      if (response) break;
    }

    try {
      if (!response) throw lastError || new Error("网络异常");
      if (response.status === 401) {
        window.location.href = "/login?next=/chat";
        return;
      }
      if (!response.ok) throw new Error(await readError(response));

      var data = await response.json();
      var text = (data.text || "").trim();
      if (!text) throw new Error("没有识别到语音内容");
      sendPayload(text, "语音：" + text, false);
    } catch (error) {
      var message = error && error.message ? error.message : "未知错误";
      if (/Failed to fetch|NetworkError|Load failed/i.test(message)) {
        message = "网络中断，服务连不上（可能刚重启或信号不稳），请重试一次";
      }
      state.messages.push({
        role: "assistant",
        text: "语音识别失败：" + message,
        time: now(),
        isError: true
      });
      save();
      render();
    } finally {
      voiceBtn.disabled = false;
    }
  }

  function submitInput() {
    var text = input.value.trim();
    if (!text || state.loading) return;
    unlockAudio();
    input.value = "";
    autoResize();
    sendPayload(text, text, false);
  }

  function autoResize() {
    input.style.height = "auto";
    input.style.height = Math.min(input.scrollHeight, 150) + "px";
  }

  function resetChat() {
    if (state.loading) return;
    if (window.speechSynthesis) window.speechSynthesis.cancel();
    state.threadId = null;
    state.messages = [];
    state.loading = false;
    try {
      sessionStorage.removeItem(STORAGE_KEY);
    } catch (error) {
      // 忽略存储异常
    }
    render();
    input.focus();
  }

  function bind() {
    composer.addEventListener("submit", function (event) {
      event.preventDefault();
      submitInput();
    });

    input.addEventListener("input", autoResize);
    input.addEventListener("keydown", function (event) {
      if (event.key === "Enter" && !event.shiftKey) {
        event.preventDefault();
        submitInput();
      }
    });

    newChatBtn.addEventListener("click", resetChat);

    if (ttsToggle) {
      ttsToggle.addEventListener("click", toggleTts);
    }

    if (voiceBtn) {
      voiceBtn.addEventListener("click", function () {
        if (recorder.active) stopRecording();
        else startRecording();
      });
    }

    if (imageBtn && imageInput) {
      imageBtn.addEventListener("click", function () {
        if (state.loading) return;
        imageInput.click();
      });
      imageInput.addEventListener("change", function () {
        var file = imageInput.files && imageInput.files[0];
        imageInput.value = "";
        if (file) uploadImage(file);
      });
    }

    document.querySelectorAll("[data-prompt]").forEach(function (chip) {
      chip.addEventListener("click", function () {
        if (state.loading) return;
        var prompt = chip.getAttribute("data-prompt");
        sendPayload(prompt, prompt, false);
      });
    });

    document.querySelectorAll("[data-soon]").forEach(function (button) {
      button.addEventListener("click", function () {
        showToast(button.getAttribute("data-soon") || "稍后接入");
      });
    });
  }

  restore();
  initTts();
  bind();
  render();
  input.focus();
})();
