(function () {
  "use strict";

  var state = {
    students: [],
    preview: null,
    loading: false,
    applying: false,
    startedAt: 0,
    timer: null,
    progressText: "",
    appliedLessonIds: [],
    notifications: []
  };

  var form = document.getElementById("scheduleForm");
  var dateFrom = document.getElementById("dateFrom");
  var dateTo = document.getElementById("dateTo");
  var lunchStart = document.getElementById("lunchStart");
  var lunchEnd = document.getElementById("lunchEnd");
  var studentList = document.getElementById("studentList");
  var previewBtn = document.getElementById("previewBtn");
  var formHint = document.getElementById("formHint");
  var formError = document.getElementById("formError");
  var resultEmpty = document.getElementById("resultEmpty");
  var resultLoading = document.getElementById("resultLoading");
  var resultContent = document.getElementById("resultContent");
  var loadingElapsed = document.getElementById("loadingElapsed");
  var resultTitle = document.getElementById("resultTitle");
  var resultMessage = document.getElementById("resultMessage");
  var scheduleId = document.getElementById("scheduleId");
  var metricLessons = document.getElementById("metricLessons");
  var metricCommute = document.getElementById("metricCommute");
  var metricElapsed = document.getElementById("metricElapsed");
  var daysList = document.getElementById("daysList");
  var blockedList = document.getElementById("blockedList");
  var resultActions = document.getElementById("resultActions");
  var applyBtn = document.getElementById("applyBtn");
  var applyNote = document.getElementById("applyNote");
  var applyError = document.getElementById("applyError");
  var applySuccess = document.getElementById("applySuccess");
  var notifyPanel = document.getElementById("notifyPanel");
  var notifyBtn = document.getElementById("notifyBtn");
  var notifyList = document.getElementById("notifyList");
  var notifyError = document.getElementById("notifyError");
  var rangeLabel = document.getElementById("rangeLabel");
  var sideSelected = document.getElementById("sideSelected");
  var sideRange = document.getElementById("sideRange");
  var toast = document.getElementById("toast");
  var toastTimer = null;

  var WEEKDAYS = ["周日", "周一", "周二", "周三", "周四", "周五", "周六"];

  function pad(value) {
    return String(value).padStart(2, "0");
  }

  function toIso(date) {
    return date.getFullYear() + "-" + pad(date.getMonth() + 1) + "-" + pad(date.getDate());
  }

  function addDays(date, days) {
    var copy = new Date(date.getTime());
    copy.setDate(copy.getDate() + days);
    return copy;
  }

  function today() {
    var now = new Date();
    return new Date(now.getFullYear(), now.getMonth(), now.getDate());
  }

  function formatDate(iso) {
    var date = new Date(iso + "T00:00:00");
    return {
      short: iso.slice(5),
      weekday: WEEKDAYS[date.getDay()]
    };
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

  function showFormError(message) {
    formError.textContent = message;
    formError.hidden = false;
  }

  function clearFormError() {
    formError.hidden = true;
    formError.textContent = "";
  }

  function setRange(days) {
    var from = addDays(today(), 1);
    dateFrom.value = toIso(from);
    dateTo.value = toIso(addDays(from, days - 1));
    updateRange();
  }

  function updateRange() {
    var from = dateFrom.value;
    var to = dateTo.value;
    if (!from || !to) {
      rangeLabel.textContent = "未选择周期";
      sideRange.textContent = "未选择周期";
      return;
    }
    rangeLabel.textContent = from + " → " + to;
    sideRange.textContent = from + " → " + to;
  }

  function updateSummary() {
    var selected = document.querySelectorAll(".student-row.is-on");
    var count = selected.length;
    if (count === 0) {
      formHint.textContent = "至少选择 1 位学员";
    } else {
      var total = 0;
      selected.forEach(function (row) {
        var input = row.querySelector(".freq");
        total += Number(input.value) || 0;
      });
      formHint.textContent = "已选 " + count + " 位 · 每周 " + total + " 次";
    }
    sideSelected.textContent = count + " 位学员";
  }

  function renderStudents() {
    studentList.innerHTML = "";
    if (!state.students.length) {
      studentList.appendChild(
        document.createTextNode("没有可排课的 active 学员，请先在对话里建档。")
      );
      studentList.className = "student-list student-state";
      return;
    }
    studentList.className = "student-list";

    state.students.forEach(function (student) {
      var row = document.createElement("div");
      row.className = "student-row";
      row.dataset.id = student.id;

      var check = document.createElement("input");
      check.type = "checkbox";
      check.className = "student-check";
      check.disabled = student.remaining_minutes <= 0;
      if (student.remaining_minutes <= 0) row.title = "剩余课时不足，不能排课";

      var main = document.createElement("div");
      main.className = "student-main";
      var name = document.createElement("b");
      name.textContent = student.name;
      var meta = document.createElement("small");
      meta.textContent = (student.phone || "未填手机号") + " · 剩余 " + student.remaining_minutes + " 分钟";
      main.appendChild(name);
      main.appendChild(meta);

      var durationField = document.createElement("label");
      durationField.className = "mini-field";
      var duration = document.createElement("select");
      duration.className = "duration";
      duration.title = "课程时长";
      duration.disabled = true;
      [60, 90, 120].forEach(function (value) {
        var option = document.createElement("option");
        option.value = String(value);
        option.textContent = value + "′";
        duration.appendChild(option);
      });
      durationField.appendChild(duration);

      var freqField = document.createElement("label");
      freqField.className = "mini-field";
      var freq = document.createElement("input");
      freq.type = "number";
      freq.className = "freq";
      freq.title = "每周次数";
      freq.min = "1";
      freq.max = "7";
      freq.value = "1";
      freq.disabled = true;
      freq.addEventListener("input", updateSummary);
      freqField.appendChild(freq);

      check.addEventListener("change", function () {
        row.classList.toggle("is-on", check.checked);
        duration.disabled = !check.checked;
        freq.disabled = !check.checked;
        updateSummary();
        clearFormError();
      });

      row.appendChild(check);
      row.appendChild(main);
      row.appendChild(durationField);
      row.appendChild(freqField);
      studentList.appendChild(row);
    });
    updateSummary();
  }

  async function loadStudents() {
    try {
      var response = await fetch("/api/students");
      if (!response.ok) throw new Error(await readError(response));
      state.students = await response.json();
      renderStudents();
    } catch (error) {
      studentList.className = "student-list student-state";
      studentList.textContent = "读取学员失败：" + (error.message || "未知错误");
    }
  }

  function collectPayload() {
    clearFormError();
    var plans = [];
    document.querySelectorAll(".student-row.is-on").forEach(function (row) {
      var duration = Number(row.querySelector(".duration").value);
      var freq = Number(row.querySelector(".freq").value);
      if ([60, 90, 120].indexOf(duration) === -1) {
        throw new Error("课程时长只能是 60、90 或 120 分钟");
      }
      if (!freq || freq < 1 || freq > 7) {
        throw new Error("每周次数需要在 1 到 7 之间");
      }
      plans.push({
        student_id: Number(row.dataset.id),
        duration_minutes: duration,
        sessions_per_week: freq
      });
    });

    if (!plans.length) throw new Error("至少选择 1 位学员");
    if (!dateFrom.value || !dateTo.value) throw new Error("请选择开始和结束日期");
    if (dateFrom.value > dateTo.value) throw new Error("结束日期不能早于开始日期");
    if (dateFrom.value < toIso(today())) throw new Error("开始日期不能早于今天");

    var days = Math.round(
      (new Date(dateTo.value + "T00:00:00") - new Date(dateFrom.value + "T00:00:00")) /
        86400000
    );
    if (days + 1 > 31) throw new Error("一次最多排 31 天");

    var hasLunchStart = !!lunchStart.value;
    var hasLunchEnd = !!lunchEnd.value;
    if (hasLunchStart !== hasLunchEnd) {
      throw new Error("午休开始和结束时间需要同时填写");
    }
    if (hasLunchStart && lunchStart.value >= lunchEnd.value) {
      throw new Error("午休开始时间必须早于结束时间");
    }

    return {
      date_from: dateFrom.value,
      date_to: dateTo.value,
      plans: plans,
      lunch_start: hasLunchStart ? lunchStart.value : null,
      lunch_end: hasLunchEnd ? lunchEnd.value : null
    };
  }

  function startLoading() {
    resultEmpty.hidden = true;
    resultContent.hidden = true;
    resultLoading.hidden = false;
    previewBtn.disabled = true;
    state.startedAt = Date.now();
    state.progressText = "";
    loadingElapsed.textContent = "0s";
    window.clearInterval(state.timer);
    state.timer = window.setInterval(function () {
      var seconds = Math.floor((Date.now() - state.startedAt) / 1000) + "s";
      loadingElapsed.textContent = state.progressText || seconds;
    }, 500);
  }

  function stopLoading() {
    window.clearInterval(state.timer);
    state.timer = null;
    resultLoading.hidden = true;
    previewBtn.disabled = false;
  }

  function renderResult(data) {
    resultEmpty.hidden = true;
    resultLoading.hidden = true;
    resultContent.hidden = false;
    applyError.hidden = true;
    applySuccess.hidden = true;
    applyBtn.textContent = "确认并落库";
    applyBtn.disabled = !data.solved;

    state.appliedLessonIds = [];
    state.notifications = [];
    notifyPanel.hidden = true;
    notifyList.innerHTML = "";
    notifyError.hidden = true;
    notifyBtn.disabled = false;
    notifyBtn.textContent = "发送通知";

    resultTitle.textContent = data.solved ? "可行方案" : "无法排完";
    resultMessage.textContent = data.message || "";
    scheduleId.textContent = data.schedule_id ? "TASK #" + data.schedule_id : "";
    metricLessons.textContent = String(data.total_lessons || 0);
    metricCommute.textContent = String(data.total_commute_minutes || 0);
    metricElapsed.textContent = (data.elapsed_seconds || 0) + "s";

    daysList.innerHTML = "";
    (data.days || []).forEach(function (day) {
      var date = formatDate(day.date);
      var row = document.createElement("div");
      row.className = "day-row";

      var left = document.createElement("div");
      left.className = "day-date";
      var dayNumber = document.createElement("b");
      dayNumber.textContent = date.short;
      var weekday = document.createElement("span");
      weekday.textContent = date.weekday;
      var commute = document.createElement("small");
      commute.textContent = "通勤 " + day.commute_minutes + " 分钟";
      left.appendChild(dayNumber);
      left.appendChild(weekday);
      left.appendChild(commute);

      var lessons = document.createElement("div");
      lessons.className = "day-lessons";
      (day.lessons || []).forEach(function (item) {
        var card = document.createElement("div");
        card.className = "lesson";
        var time = document.createElement("span");
        time.className = "lesson-time";
        time.textContent = item.start + "–" + item.end;
        var student = document.createElement("b");
        student.className = "lesson-name";
        student.textContent = item.student_name;
        var duration = document.createElement("span");
        duration.className = "lesson-meta";
        duration.textContent = item.duration_minutes + " 分钟";
        var address = document.createElement("p");
        address.className = "lesson-address";
        address.textContent = item.address;
        card.appendChild(time);
        card.appendChild(student);
        card.appendChild(duration);
        card.appendChild(address);
        lessons.appendChild(card);
      });

      row.appendChild(left);
      row.appendChild(lessons);
      daysList.appendChild(row);
    });

    blockedList.innerHTML = "";
    if (!data.solved) {
      resultActions.hidden = true;
      blockedList.hidden = false;
      var title = document.createElement("h3");
      title.textContent = "排不进的学员";
      blockedList.appendChild(title);
      var text = document.createElement("p");
      var names = (data.blocked_students || [])
        .map(function (item) {
          return item.student_name + "（" + (item.reason || "无可用时间") + "）";
        })
        .join("；");
      text.textContent = names || "请减少节数、缩短周期或调整时间窗。";
      blockedList.appendChild(text);
    } else {
      resultActions.hidden = false;
      blockedList.hidden = true;
      applyNote.textContent = "确认后写入 lessons，状态为 pending。";
      applyBtn.disabled = false;
    }
  }

  function renderProgress(data) {
    var progress = typeof data.progress === "number" ? data.progress : 0;
    var elapsed = Math.floor(Number(data.elapsed_seconds) || 0);
    state.progressText = progress + "% · " + elapsed + "s";
    loadingElapsed.textContent = state.progressText;
  }

  function wait(ms) {
    return new Promise(function (resolve) {
      window.setTimeout(resolve, ms);
    });
  }

  async function waitForSchedule(initial) {
    var data = initial;
    var deadline = Date.now() + 60000;
    while (data.status === "queued" || data.status === "running") {
      renderProgress(data);
      if (Date.now() >= deadline) {
        throw new Error("求解超时，请稍后重新查看任务 #" + data.schedule_id);
      }
      await wait(1000);
      var response = await fetch("/api/schedules/" + data.schedule_id);
      if (!response.ok) throw new Error(await readError(response));
      data = await response.json();
      state.preview = data;
    }
    renderResult(data);
  }

  async function previewSchedule() {
    if (state.loading) return;
    var payload;
    try {
      payload = collectPayload();
    } catch (error) {
      showFormError(error.message);
      return;
    }

    state.loading = true;
    startLoading();

    try {
      var response = await fetch("/api/schedules/preview", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      });
      if (!response.ok) throw new Error(await readError(response));
      var data = await response.json();
      state.preview = data;
      if (data.status === "queued" || data.status === "running") {
        await waitForSchedule(data);
      } else {
        renderResult(data);
      }
    } catch (error) {
      showFormError("求解失败：" + (error.message || "未知错误"));
      if (!state.preview) {
        resultEmpty.hidden = false;
      } else {
        resultContent.hidden = false;
      }
    } finally {
      state.loading = false;
      stopLoading();
    }
  }

  async function applyPlan() {
    if (!state.preview || !state.preview.solved || state.applying) return;
    state.applying = true;
    applyBtn.disabled = true;
    applyBtn.textContent = "正在落库…";
    applyError.hidden = true;
    applySuccess.hidden = true;

    try {
      var response = await fetch(
        "/api/schedules/" + state.preview.schedule_id + "/apply",
        { method: "POST" }
      );
      if (!response.ok) throw new Error(await readError(response));
      var data = await response.json();

      applySuccess.hidden = false;
      applySuccess.textContent = "";
      var badge = document.createElement("b");
      badge.textContent = "已落库";
      applySuccess.appendChild(badge);
      applySuccess.appendChild(
        document.createTextNode(
          " 共 " +
            data.applied_lessons +
            " 节课（排课任务 #" +
            data.schedule_id +
            "），状态为 pending。"
        )
      );
      applyNote.textContent = "本方案已落库，继续排课请重新求解。";
      applyBtn.textContent = "已落库";
      applyBtn.disabled = true;

      state.appliedLessonIds = data.lesson_ids || [];
      state.notifications = data.notifications || [];
      notifyPanel.hidden = state.appliedLessonIds.length === 0;
      notifyList.innerHTML = "";
      notifyError.hidden = true;
      if (state.notifications.length) {
        renderNotifications(state.notifications);
        notifyBtn.textContent = "已自动发送";
        notifyBtn.disabled = true;
      } else {
        notifyBtn.disabled = false;
        notifyBtn.textContent = "发送通知";
        if (data.notification_error) {
          notifyError.textContent = "自动发送失败：" + data.notification_error;
          notifyError.hidden = false;
        }
      }
    } catch (error) {
      applyError.textContent = "落库失败：" + (error.message || "未知错误");
      applyError.hidden = false;
      applyBtn.textContent = "确认并落库";
      applyBtn.disabled = false;
    } finally {
      state.applying = false;
    }
  }

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text != null) node.textContent = text;
    return node;
  }

  function notifyBadge(text, tone) {
    return el("span", "notify-badge" + (tone ? " is-" + tone : ""), text);
  }

  function renderNotifications(items) {
    notifyList.innerHTML = "";
    items.forEach(function (item) {
      var lesson = item.lesson || {};
      var card = el("div", "notify-card");
      var head = el("div", "notify-card-head");
      head.appendChild(
        el(
          "span",
          "notify-lesson",
          (lesson.date || "—") +
            " " +
            (lesson.start || "") +
            "–" +
            (lesson.end || "") +
            " · " +
            (lesson.student_name || "学员")
        )
      );
      var badges = el("div", "notify-badges");
      var deliveryTone =
        item.delivery_status === "sent"
          ? "ok"
          : item.delivery_status === "failed"
            ? "bad"
            : "warn";
      var deliveryText =
        item.delivery_status === "sent"
          ? "已发送"
          : item.delivery_status === "failed"
            ? "发送失败"
            : "待发送";
      badges.appendChild(notifyBadge(deliveryText, deliveryTone));
      var receiptText =
        item.receipt_status === "confirmed"
          ? "已确认"
          : item.receipt_status === "declined"
            ? "已取消"
            : "待回执";
      var receiptTone =
        item.receipt_status === "confirmed"
          ? "ok"
          : item.receipt_status === "declined"
            ? "bad"
            : "";
      badges.appendChild(notifyBadge(receiptText, receiptTone));
      head.appendChild(badges);
      card.appendChild(head);
      card.appendChild(
        el(
          "p",
          "notify-meta",
          "收件人：" + (item.student_phone || "未填写手机号")
        )
      );
      card.appendChild(el("p", "notify-content", item.content || item.error || ""));

      var actions = el("div", "notify-actions");
      var link = el("a", null, "打开回执页");
      link.href = item.receipt_path;
      link.target = "_blank";
      link.rel = "noopener";
      actions.appendChild(link);

      if (item.delivery_status === "failed") {
        var retryBtn = el("button", null, "重试发送");
        retryBtn.type = "button";
        retryBtn.addEventListener("click", function () {
          retryNotification(item);
        });
        actions.appendChild(retryBtn);
      }

      if (item.delivery_status === "sent" && item.receipt_status === "none") {
        var confirm = el("button", null, "模拟确认");
        confirm.type = "button";
        confirm.addEventListener("click", function () {
          simulateReceipt(item, "confirm");
        });
        var decline = el("button", null, "模拟取消");
        decline.type = "button";
        decline.addEventListener("click", function () {
          simulateReceipt(item, "decline");
        });
        actions.appendChild(confirm);
        actions.appendChild(decline);
      }
      card.appendChild(actions);
      notifyList.appendChild(card);
    });
  }

  async function sendNotifications() {
    if (!state.appliedLessonIds.length) return;
    notifyError.hidden = true;
    notifyBtn.disabled = true;
    notifyBtn.textContent = "发送中…";

    try {
      var response = await fetch("/api/notifications", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ lesson_ids: state.appliedLessonIds })
      });
      if (!response.ok) throw new Error(await readError(response));
      var data = await response.json();
      state.notifications = data.notifications || [];
      renderNotifications(state.notifications);
      notifyBtn.textContent = "重新发送";
    } catch (error) {
      notifyError.textContent = "发送失败：" + (error.message || "未知错误");
      notifyError.hidden = false;
      notifyBtn.textContent = "发送通知";
    } finally {
      notifyBtn.disabled = false;
    }
  }

  async function simulateReceipt(item, action) {
    notifyError.hidden = true;
    try {
      var response = await fetch(
        "/api/notifications/" + encodeURIComponent(item.token) + "/receipt",
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ action: action })
        }
      );
      if (!response.ok) throw new Error(await readError(response));
      var updated = await response.json();
      state.notifications = state.notifications.map(function (notification) {
        return notification.id === updated.id ? updated : notification;
      });
      renderNotifications(state.notifications);
    } catch (error) {
      notifyError.textContent = "回执失败：" + (error.message || "未知错误");
      notifyError.hidden = false;
    }
  }

  async function retryNotification(item) {
    notifyError.hidden = true;
    try {
      var response = await fetch(
        "/api/notifications/" + item.id + "/retry",
        { method: "POST" }
      );
      if (!response.ok) throw new Error(await readError(response));

      var updated = await response.json();
      state.notifications = state.notifications.map(function (notification) {
        return notification.id === updated.id ? updated : notification;
      });
      renderNotifications(state.notifications);
    } catch (error) {
      notifyError.textContent = "重试失败：" + (error.message || "未知错误");
      notifyError.hidden = false;
    }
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

  async function loadSchedule(scheduleIdValue) {
    startLoading();
    try {
      var response = await fetch("/api/schedules/" + scheduleIdValue);
      if (!response.ok) throw new Error(await readError(response));
      var data = await response.json();
      state.preview = data;
      if (data.status === "queued" || data.status === "running") {
        await waitForSchedule(data);
        data = state.preview;
      } else {
        renderResult(data);
      }
      if (data.status === "applied") {
        resultActions.hidden = true;
        applySuccess.hidden = false;
        applySuccess.textContent = "";
        var badge = document.createElement("b");
        badge.textContent = "已落库";
        applySuccess.appendChild(badge);
        applySuccess.appendChild(
          document.createTextNode(" 该排课任务已经落库，可回到对话或日历查看。")
        );
      }
    } catch (error) {
      showFormError("读取排课结果失败：" + (error.message || "未知错误"));
      resultEmpty.hidden = false;
    } finally {
      stopLoading();
    }
  }

  function bind() {
    form.addEventListener("submit", function (event) {
      event.preventDefault();
      previewSchedule();
    });

    document.querySelectorAll(".presets button").forEach(function (button) {
      button.addEventListener("click", function () {
        setRange(Number(button.getAttribute("data-days")) || 7);
      });
    });

    [dateFrom, dateTo].forEach(function (input) {
      input.addEventListener("change", function () {
        updateRange();
        clearFormError();
      });
    });

    [lunchStart, lunchEnd].forEach(function (input) {
      input.addEventListener("change", clearFormError);
    });

    applyBtn.addEventListener("click", applyPlan);
    notifyBtn.addEventListener("click", sendNotifications);

    document.querySelectorAll("[data-soon]").forEach(function (button) {
      button.addEventListener("click", function () {
        showToast(button.getAttribute("data-soon") || "稍后接入");
      });
    });
  }

  var minDate = toIso(today());
  dateFrom.min = minDate;
  dateTo.min = minDate;
  setRange(7);
  updateSummary();
  bind();
  loadStudents();

  var params = new URLSearchParams(window.location.search);
  var scheduleIdParam = params.get("schedule_id");
  if (scheduleIdParam) {
    loadSchedule(scheduleIdParam);
  }
})();
