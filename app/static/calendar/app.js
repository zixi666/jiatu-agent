(function () {
  "use strict";

  var state = {
    date: null,
    data: null,
    range: null,
    loading: false,
    lesson: null
  };

  var WEEKDAYS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"];
  var STATUS_LABELS = {
    pending: "待确认",
    confirmed: "已确认",
    completed: "已完成",
    cancelled: "已取消"
  };

  var dayNumber = document.getElementById("dayNumber");
  var dayMeta = document.getElementById("dayMeta");
  var daySummary = document.getElementById("daySummary");
  var datePicker = document.getElementById("datePicker");
  var prevDay = document.getElementById("prevDay");
  var nextDay = document.getElementById("nextDay");
  var todayBtn = document.getElementById("todayBtn");
  var calendarShell = document.getElementById("calendarShell");
  var calendarLoading = document.getElementById("calendarLoading");
  var calendarError = document.getElementById("calendarError");
  var timeLabels = document.getElementById("timeLabels");
  var hourLines = document.getElementById("hourLines");
  var lessonsLayer = document.getElementById("lessonsLayer");
  var nowLine = document.getElementById("nowLine");
  var nowLabel = document.getElementById("nowLabel");
  var emptyOverlay = document.getElementById("emptyOverlay");
  var agenda = document.getElementById("agenda");
  var sideTotal = document.getElementById("sideTotal");
  var sideMinutes = document.getElementById("sideMinutes");
  var sideFirst = document.getElementById("sideFirst");
  var sideLast = document.getElementById("sideLast");
  var statusCounts = document.getElementById("statusCounts");
  var nextLesson = document.getElementById("nextLesson");
  var lessonModal = document.getElementById("lessonModal");
  var lessonModalBackdrop = document.getElementById("lessonModalBackdrop");
  var lessonModalClose = document.getElementById("lessonModalClose");
  var lessonModalTitle = document.getElementById("lessonModalTitle");
  var lessonModalMeta = document.getElementById("lessonModalMeta");
  var lessonModalAddress = document.getElementById("lessonModalAddress");
  var lessonModalStatus = document.getElementById("lessonModalStatus");
  var lessonModalError = document.getElementById("lessonModalError");
  var completeBtn = document.getElementById("completeBtn");
  var uncompleteBtn = document.getElementById("uncompleteBtn");
  var deleteBtn = document.getElementById("deleteBtn");

  function pad(value) {
    return String(value).padStart(2, "0");
  }

  function toIso(date) {
    return date.getFullYear() + "-" + pad(date.getMonth() + 1) + "-" + pad(date.getDate());
  }

  function parseIso(value) {
    var parts = value.split("-").map(Number);
    return new Date(parts[0], parts[1] - 1, parts[2]);
  }

  function todayIso() {
    var now = new Date();
    return toIso(new Date(now.getFullYear(), now.getMonth(), now.getDate()));
  }

  function toMinutes(value) {
    var parts = value.split(":").map(Number);
    return parts[0] * 60 + parts[1];
  }

  function formatMinutes(value) {
    return pad(Math.floor(value / 60)) + ":" + pad(value % 60);
  }

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text != null) node.textContent = text;
    return node;
  }

  function showError(message) {
    calendarError.textContent = message;
    calendarError.hidden = false;
  }

  function clearError() {
    calendarError.hidden = true;
    calendarError.textContent = "";
  }

  function setLoading(loading) {
    state.loading = loading;
    calendarLoading.hidden = !loading;
    prevDay.disabled = loading;
    nextDay.disabled = loading;
    todayBtn.disabled = loading;
  }

  function renderDayHead(data) {
    var date = parseIso(data.date);
    dayNumber.textContent = date.getMonth() + 1 + "月" + date.getDate() + "日";
    dayMeta.textContent = WEEKDAYS[data.weekday] + " · " + data.date;
    var summaryText =
      data.summary.total + " 节课 · " + data.summary.total_minutes + " 分钟";
    if (data.summary.event_count) {
      summaryText += " · " + data.summary.event_count + " 个行程";
    }
    daySummary.textContent = summaryText;
  }

  function renderSide(data) {
    var summary = data.summary;
    sideTotal.textContent = String(summary.total);
    sideMinutes.textContent = String(summary.total_minutes);
    sideFirst.textContent = summary.first_start || "—";
    sideLast.textContent = summary.last_end || "—";
    statusCounts.textContent =
      "待确认 " +
      summary.pending +
      " · 已确认 " +
      summary.confirmed +
      " · 已完成 " +
      summary.completed +
      (summary.event_count ? " · 行程 " + summary.event_count + " 个" : "");

    if (!data.lessons.length) {
      nextLesson.textContent = "当日无课";
      return;
    }
    if (data.date === todayIso()) {
      var nowMinutes = new Date().getHours() * 60 + new Date().getMinutes();
      var next = data.lessons.find(function (lesson) {
        return toMinutes(lesson.start) >= nowMinutes;
      });
      nextLesson.textContent = next
        ? next.start + " · " + next.student_name
        : "今日课程已结束";
    } else {
      nextLesson.textContent = data.lessons[0].start + " · " + data.lessons[0].student_name;
    }
  }

  function renderGrid(data) {
    timeLabels.innerHTML = "";
    hourLines.innerHTML = "";
    lessonsLayer.innerHTML = "";

    var startMin = 8 * 60;
    var endMin = 20 * 60;
    data.lessons.forEach(function (lesson) {
      var lessonStart = toMinutes(lesson.start);
      var lessonEnd = lesson.end ? toMinutes(lesson.end) : lessonStart + lesson.duration_minutes;
      startMin = Math.min(startMin, lessonStart);
      endMin = Math.max(endMin, lessonEnd);
    });
    startMin = Math.floor(startMin / 60) * 60;
    endMin = Math.ceil(endMin / 60) * 60;
    if (endMin - startMin < 60) endMin = startMin + 60;
    state.range = { start: startMin, end: endMin };

    for (var minute = startMin; minute <= endMin; minute += 60) {
      var percent = ((minute - startMin) / (endMin - startMin)) * 100;
      var label = el("div", "time-label", formatMinutes(minute));
      label.style.top = percent + "%";
      timeLabels.appendChild(label);

      var line = el("div", "hour-line");
      line.style.top = percent + "%";
      hourLines.appendChild(line);

      if (minute < endMin) {
        var half = el("div", "hour-line half");
        half.style.top = ((minute + 30 - startMin) / (endMin - startMin)) * 100 + "%";
        hourLines.appendChild(half);
      }
    }

    data.lessons.forEach(function (lesson) {
      var lessonStart = toMinutes(lesson.start);
      var lessonEnd = lesson.end ? toMinutes(lesson.end) : lessonStart + lesson.duration_minutes;
      var top = ((lessonStart - startMin) / (endMin - startMin)) * 100;
      var height = ((lessonEnd - lessonStart) / (endMin - startMin)) * 100;

      var isEvent = lesson.type === "event";
      var block = el(
        "div",
        "lesson-block " + lesson.status + (isEvent ? " event" : "")
      );
      block.style.top = top + "%";
      block.style.height = height + "%";
      block.title = lesson.address || "";
      block.tabIndex = 0;
      block.addEventListener("click", function () {
        openLesson(lesson);
      });
      block.addEventListener("keydown", function (event) {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          openLesson(lesson);
        }
      });
      block.appendChild(el("span", "lesson-time", lesson.start + "–" + lesson.end));
      block.appendChild(
        el(
          "span",
          "lesson-name",
          isEvent ? lesson.title || "个人行程" : lesson.student_name
        )
      );
      block.appendChild(
        el(
          "span",
          "lesson-meta",
          isEvent
            ? "个人行程 · " + lesson.duration_minutes + " 分钟"
            : lesson.duration_minutes +
              " 分钟 · " +
              (STATUS_LABELS[lesson.status] || lesson.status)
        )
      );
      lessonsLayer.appendChild(block);
    });

    emptyOverlay.hidden = data.lessons.length > 0;
    renderNowLine();
  }

  function renderNowLine() {
    if (!state.data || !state.range || state.data.date !== todayIso()) {
      nowLine.hidden = true;
      return;
    }
    var now = new Date();
    var current = now.getHours() * 60 + now.getMinutes();
    if (current < state.range.start || current > state.range.end) {
      nowLine.hidden = true;
      return;
    }
    var top = ((current - state.range.start) / (state.range.end - state.range.start)) * 100;
    nowLine.style.top = top + "%";
    nowLabel.textContent = "现在 " + formatMinutes(current);
    nowLine.hidden = false;
  }

  function renderAgenda(data) {
    agenda.innerHTML = "";
    if (!data.lessons.length) {
      var empty = el("p", "agenda-empty", "这一天还没有课。");
      var link = el("a", null, "去排课 →");
      link.href = "/schedule";
      empty.appendChild(link);
      agenda.appendChild(empty);
      return;
    }

    data.lessons.forEach(function (lesson) {
      var isEvent = lesson.type === "event";
      var card = el(
        "div",
        "agenda-card " + lesson.status + (isEvent ? " event" : "")
      );
      card.tabIndex = 0;
      card.addEventListener("click", function () {
        openLesson(lesson);
      });
      card.addEventListener("keydown", function (event) {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          openLesson(lesson);
        }
      });
      var time = el("div", "agenda-time", lesson.start + "–" + lesson.end);
      var body = el("div");
      body.appendChild(
        el(
          "div",
          "agenda-name",
          isEvent ? lesson.title || "个人行程" : lesson.student_name
        )
      );
      body.appendChild(
        el(
          "div",
          "agenda-meta",
          isEvent
            ? "个人行程 · " + lesson.duration_minutes + " 分钟"
            : lesson.duration_minutes +
              " 分钟 · " +
              (STATUS_LABELS[lesson.status] || lesson.status)
        )
      );
      if (lesson.address) {
        body.appendChild(el("div", "agenda-address", lesson.address));
      }
      card.appendChild(time);
      card.appendChild(body);
      agenda.appendChild(card);
    });
  }

  function openLesson(lesson) {
    var isEvent = lesson.type === "event";
    var isCompleted = lesson.status === "completed";

    state.lesson = lesson;
    lessonModal.hidden = false;
    lessonModalTitle.textContent = isEvent
      ? lesson.title || "个人行程"
      : lesson.student_name || "课程";
    lessonModalMeta.textContent =
      (state.date || "") +
      " " +
      lesson.start +
      "–" +
      lesson.end +
      " · " +
      lesson.duration_minutes +
      " 分钟";
    lessonModalAddress.textContent = isEvent
      ? "个人时间，不参与教学与通知"
      : lesson.address || "未填写地址";
    lessonModalStatus.textContent = isEvent
      ? "类型：个人行程（不占教学课时）"
      : "状态：" + (STATUS_LABELS[lesson.status] || lesson.status);
    lessonModalError.hidden = true;

    completeBtn.hidden = isEvent || isCompleted;
    uncompleteBtn.hidden = !isCompleted || isEvent;
    var isConfirmedLesson = !isEvent && lesson.status === "confirmed";
    deleteBtn.hidden = isCompleted || isConfirmedLesson;
    deleteBtn.dataset.confirming = "";
    completeBtn.disabled = false;
    uncompleteBtn.disabled = false;
    deleteBtn.disabled = false;
    completeBtn.textContent = "完成课程并累计课时";
    uncompleteBtn.textContent = "撤销完成";
    deleteBtn.textContent = isEvent ? "删除行程" : "删除课程";
  }

  function closeLesson() {
    lessonModal.hidden = true;
    state.lesson = null;
  }

  async function deleteCurrentLesson() {
    if (!state.lesson) return;

    // 两段式确认，避免误删：第一次点击只切换文案
    if (deleteBtn.dataset.confirming !== "1") {
      deleteBtn.dataset.confirming = "1";
      deleteBtn.textContent = "再点一次确认删除";
      window.setTimeout(function () {
        if (!state.lesson || deleteBtn.dataset.confirming !== "1") return;
        deleteBtn.dataset.confirming = "";
        deleteBtn.textContent =
          state.lesson.type === "event" ? "删除行程" : "删除课程";
      }, 3000);
      return;
    }

    var original = deleteBtn.textContent;
    deleteBtn.dataset.confirming = "";
    deleteBtn.disabled = true;
    deleteBtn.textContent = "删除中…";
    lessonModalError.hidden = true;

    try {
      var response = await fetch("/api/lessons/" + state.lesson.id, {
        method: "DELETE"
      });
      if (!response.ok) throw new Error(await readError(response));
      closeLesson();
      await loadDay(state.date);
    } catch (error) {
      lessonModalError.textContent = error.message || "删除失败";
      lessonModalError.hidden = false;
      deleteBtn.disabled = false;
      deleteBtn.textContent = original;
    }
  }

  async function updateLesson(action) {
    if (!state.lesson) return;
    var button = action === "complete" ? completeBtn : uncompleteBtn;
    var original = button.textContent;
    button.disabled = true;
    button.textContent = "提交中…";
    lessonModalError.hidden = true;

    try {
      var response = await fetch(
        "/api/lessons/" + state.lesson.id + "/" + action,
        { method: "POST" }
      );
      if (!response.ok) throw new Error(await readError(response));

      var data = await response.json();
      var lesson = state.lesson;
      lesson.status = data.lesson.status;
      openLesson(lesson);

      if (data.student) {
        lessonModalStatus.textContent =
          (action === "complete" ? "已完成" : "已撤销完成") +
          " · 累计 " +
          data.student.accumulated_minutes +
          " 分钟 · 剩余 " +
          data.student.remaining_minutes +
          " 分钟";
      }

      await loadDay(state.date);
    } catch (error) {
      lessonModalError.textContent = error.message || "操作失败";
      lessonModalError.hidden = false;
      button.disabled = false;
      button.textContent = original;
    }
  }

  function render(data) {
    renderDayHead(data);
    renderSide(data);
    renderGrid(data);
    renderAgenda(data);
  }

  async function loadDay(dateValue) {
    if (!dateValue) return;
    clearError();
    state.date = dateValue;
    datePicker.value = dateValue;
    setLoading(true);

    try {
      var response = await fetch("/api/calendar?date=" + encodeURIComponent(dateValue));
      if (!response.ok) throw new Error(await readError(response));
      var data = await response.json();
      state.data = data;
      render(data);
      var url = new URL(window.location.href);
      url.searchParams.set("date", data.date);
      window.history.replaceState(null, "", url.toString());
    } catch (error) {
      showError("读取课表失败：" + (error.message || "未知错误"));
    } finally {
      setLoading(false);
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

  function shiftDay(delta) {
    var base = state.date ? parseIso(state.date) : parseIso(todayIso());
    base.setDate(base.getDate() + delta);
    loadDay(toIso(base));
  }

  function bind() {
    prevDay.addEventListener("click", function () {
      shiftDay(-1);
    });
    nextDay.addEventListener("click", function () {
      shiftDay(1);
    });
    todayBtn.addEventListener("click", function () {
      loadDay(todayIso());
    });
    datePicker.addEventListener("change", function () {
      loadDay(datePicker.value);
    });

    completeBtn.addEventListener("click", function () {
      updateLesson("complete");
    });
    uncompleteBtn.addEventListener("click", function () {
      updateLesson("uncomplete");
    });
    deleteBtn.addEventListener("click", deleteCurrentLesson);
    lessonModalClose.addEventListener("click", closeLesson);
    lessonModalBackdrop.addEventListener("click", closeLesson);
    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape" && !lessonModal.hidden) closeLesson();
    });

    // 每分钟更新一次“现在”线，不重建整个网格
    window.setInterval(renderNowLine, 60000);
  }

  var params = new URLSearchParams(window.location.search);
  var initialDate = params.get("date");
  if (!initialDate || !/^\d{4}-\d{2}-\d{2}$/.test(initialDate)) {
    initialDate = todayIso();
  }
  bind();
  loadDay(initialDate);
})();
