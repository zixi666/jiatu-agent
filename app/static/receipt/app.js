(function () {
  "use strict";

  var token = window.location.pathname.split("/").filter(Boolean).pop() || "";
  var loading = document.getElementById("loading");
  var content = document.getElementById("content");
  var title = document.getElementById("title");
  var subtitle = document.getElementById("subtitle");
  var dateEl = document.getElementById("date");
  var timeEl = document.getElementById("time");
  var studentEl = document.getElementById("student");
  var coachEl = document.getElementById("coach");
  var addressEl = document.getElementById("address");
  var statusEl = document.getElementById("status");
  var actions = document.getElementById("actions");
  var confirmBtn = document.getElementById("confirmBtn");
  var declineBtn = document.getElementById("declineBtn");
  var result = document.getElementById("result");
  var errorBox = document.getElementById("error");

  function formatDate(value) {
    if (!value) return "—";
    var parts = value.split("-");
    return Number(parts[1]) + "月" + Number(parts[2]) + "日";
  }

  function showError(message) {
    errorBox.textContent = message;
    errorBox.hidden = false;
  }

  function clearError() {
    errorBox.hidden = true;
    errorBox.textContent = "";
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

  function render(data) {
    var lesson = data.lesson || {};
    var receipt = data.receipt_status;
    var delivery = data.delivery_status;

    dateEl.textContent = formatDate(lesson.date);
    timeEl.textContent = (lesson.start || "—") + "–" + (lesson.end || "—");
    studentEl.textContent = lesson.student_name || "—";
    coachEl.textContent = data.coach_name || "—";
    addressEl.textContent = lesson.address || "—";

    if (receipt === "confirmed") {
      statusEl.textContent = "已确认";
      title.textContent = "已确认，教练会按时到达。";
      subtitle.textContent = "课程状态已同步给教练。";
      actions.hidden = true;
      result.hidden = false;
      result.classList.remove("is-declined");
      result.textContent = "你已确认这节课。如需改期，请直接联系教练。";
    } else if (receipt === "declined") {
      statusEl.textContent = "已取消";
      title.textContent = "已取消，教练会收到通知。";
      subtitle.textContent = "如有需要，可以联系教练重新安排。";
      actions.hidden = true;
      result.hidden = false;
      result.classList.add("is-declined");
      result.textContent = "你已取消这节课，课程不会再出现在教练的当日课表里。";
    } else if (delivery === "failed") {
      statusEl.textContent = "短信未送达";
      title.textContent = "这条通知没有送达。";
      subtitle.textContent = "渠道返回错误，请联系教练重新发送。";
      actions.hidden = true;
      result.hidden = true;
    } else if (lesson.status === "cancelled" || lesson.status === "completed") {
      statusEl.textContent = lesson.status === "cancelled" ? "课程已取消" : "课程已完成";
      title.textContent = lesson.status === "cancelled" ? "这节课已经取消了。" : "这节课已经完成了。";
      subtitle.textContent = "如有疑问，请直接联系教练。";
      actions.hidden = true;
      result.hidden = true;
    } else {
      statusEl.textContent = "待回执";
      title.textContent = "这节陪练课，确认吗？";
      subtitle.textContent = "请确认时间与地点。确认后课程状态会同步给教练。";
      actions.hidden = false;
      result.hidden = true;
    }
  }

  async function load() {
    if (!token) {
      loading.hidden = true;
      content.hidden = false;
      title.textContent = "链接无效";
      subtitle.textContent = "回执链接缺少必要参数。";
      actions.hidden = true;
      showError("请向教练重新索取回执链接。");
      return;
    }
    try {
      var response = await fetch("/api/notifications/" + encodeURIComponent(token));
      if (!response.ok) throw new Error(await readError(response));
      var data = await response.json();
      loading.hidden = true;
      content.hidden = false;
      render(data);
    } catch (error) {
      loading.hidden = true;
      content.hidden = false;
      title.textContent = "链接无效";
      subtitle.textContent = "通知不存在或链接已失效。";
      actions.hidden = true;
      showError(error.message || "读取失败");
    }
  }

  async function submit(action) {
    clearError();
    confirmBtn.disabled = true;
    declineBtn.disabled = true;
    var originalConfirm = confirmBtn.textContent;
    var originalDecline = declineBtn.textContent;
    confirmBtn.textContent = "提交中…";
    declineBtn.textContent = "提交中…";

    try {
      var response = await fetch(
        "/api/notifications/" + encodeURIComponent(token) + "/receipt",
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ action: action })
        }
      );
      if (!response.ok) throw new Error(await readError(response));
      var data = await response.json();
      render(data);
    } catch (error) {
      showError(error.message || "提交失败");
      confirmBtn.disabled = false;
      declineBtn.disabled = false;
      confirmBtn.textContent = originalConfirm;
      declineBtn.textContent = originalDecline;
    }
  }

  confirmBtn.addEventListener("click", function () {
    submit("confirm");
  });
  declineBtn.addEventListener("click", function () {
    submit("decline");
  });

  load();
})();
