(function () {
  "use strict";

  var form = document.getElementById("loginForm");
  var phoneInput = document.getElementById("phone");
  var codeInput = document.getElementById("code");
  var sendBtn = document.getElementById("sendCode");
  var loginBtn = document.getElementById("loginBtn");
  var debugCode = document.getElementById("debugCode");
  var errorBox = document.getElementById("loginError");

  var countdown = 0;
  var timer = null;

  var params = new URLSearchParams(window.location.search);
  var nextPath = params.get("next") || "/chat";
  if (!nextPath.startsWith("/") || nextPath.startsWith("//")) {
    nextPath = "/chat";
  }

  function showError(message) {
    errorBox.textContent = message;
    errorBox.hidden = false;
  }

  function clearError() {
    errorBox.hidden = true;
    errorBox.textContent = "";
  }

  function setSending(sending) {
    sendBtn.disabled = sending || countdown > 0;
    sendBtn.textContent = sending ? "发送中…" : countdown > 0 ? countdown + "s 后重发" : "获取验证码";
  }

  function startCountdown(seconds) {
    countdown = seconds;
    setSending(false);
    window.clearInterval(timer);
    timer = window.setInterval(function () {
      countdown -= 1;
      if (countdown <= 0) {
        countdown = 0;
        window.clearInterval(timer);
        timer = null;
      }
      setSending(false);
    }, 1000);
  }

  async function readError(response) {
    var data = null;
    try {
      data = await response.json();
    } catch (error) {
      data = null;
    }
    if (data && data.detail) {
      if (typeof data.detail === "string") return data.detail;
      if (data.detail.message) return data.detail.message;
    }
    return "HTTP " + response.status;
  }

  async function sendCode() {
    if (countdown > 0) return;
    clearError();
    var phone = phoneInput.value.trim();
    if (!/^1[3-9]\d{9}$/.test(phone)) {
      showError("请输入 11 位大陆手机号");
      phoneInput.focus();
      return;
    }

    setSending(true);
    try {
      var response = await fetch("/api/auth/send-code", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ phone: phone })
      });
      if (!response.ok) throw new Error(await readError(response));
      var data = await response.json();
      startCountdown(60);

      if (data.debug_code) {
        debugCode.hidden = false;
        debugCode.textContent = "开发模式验证码：" + data.debug_code + "（已自动填入）";
        codeInput.value = data.debug_code;
      }
      codeInput.focus();
    } catch (error) {
      showError(error.message || "验证码发送失败");
      setSending(false);
    }
  }

  async function login(event) {
    event.preventDefault();
    clearError();
    var phone = phoneInput.value.trim();
    var code = codeInput.value.trim();
    if (!/^1[3-9]\d{9}$/.test(phone)) {
      showError("请输入 11 位大陆手机号");
      phoneInput.focus();
      return;
    }
    if (!/^\d{6}$/.test(code)) {
      showError("请输入 6 位验证码");
      codeInput.focus();
      return;
    }

    loginBtn.disabled = true;
    loginBtn.textContent = "登录中…";
    try {
      var response = await fetch("/api/auth/verify", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ phone: phone, code: code })
      });
      if (!response.ok) throw new Error(await readError(response));
      window.location.href = nextPath;
    } catch (error) {
      showError(error.message || "登录失败");
      loginBtn.disabled = false;
      loginBtn.innerHTML = '登录 <span aria-hidden="true">→</span>';
    }
  }

  function digitsOnly(input) {
    input.addEventListener("input", function () {
      input.value = input.value.replace(/\D/g, "").slice(0, input.maxLength);
    });
  }

  digitsOnly(phoneInput);
  digitsOnly(codeInput);

  sendBtn.addEventListener("click", sendCode);
  form.addEventListener("submit", login);

  phoneInput.addEventListener("keydown", function (event) {
    if (event.key === "Enter" && !codeInput.value.trim()) {
      event.preventDefault();
      sendCode();
    }
  });

  phoneInput.focus();
})();
