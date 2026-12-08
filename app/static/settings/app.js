(function () {
  "use strict";

  var profileForm = document.getElementById("profileForm");
  var nameInput = document.getElementById("profileName");
  var phoneInput = document.getElementById("profilePhone");
  var addressInput = document.getElementById("profileAddress");
  var coordsLabel = document.getElementById("profileCoords");
  var workStart = document.getElementById("profileWorkStart");
  var workEnd = document.getElementById("profileWorkEnd");
  var dailyMinutes = document.getElementById("profileDailyMinutes");
  var saveProfile = document.getElementById("saveProfile");
  var profileStatus = document.getElementById("profileStatus");
  var profileError = document.getElementById("profileError");

  var toast = document.getElementById("toast");
  var toastTimer = null;

  function showToast(message) {
    toast.textContent = message;
    toast.hidden = false;
    window.clearTimeout(toastTimer);
    requestAnimationFrame(function () {
      toast.classList.add("is-visible");
    });
    toastTimer = window.setTimeout(function () {
      toast.classList.remove("is-visible");
      window.setTimeout(function () {
        toast.hidden = true;
      }, 180);
    }, 2200);
  }

  function showError(box, message) {
    box.textContent = message;
    box.hidden = false;
  }

  function clearError(box) {
    box.hidden = true;
    box.textContent = "";
  }

  function setStatus(el, text, tone) {
    el.textContent = text;
    el.classList.remove("is-ok", "is-bad");
    if (tone) el.classList.add(tone);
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

  function renderCoords(profile) {
    if (profile.depart_lng == null || profile.depart_lat == null) {
      coordsLabel.textContent = "COORDINATES / 未解析";
      return;
    }
    coordsLabel.textContent =
      "COORDINATES / " +
      Number(profile.depart_lng).toFixed(6) +
      ", " +
      Number(profile.depart_lat).toFixed(6);
  }

  function fillProfile(profile) {
    nameInput.value = profile.name || "";
    phoneInput.value = profile.phone || "";
    addressInput.value = profile.depart_address || "";
    workStart.value = profile.work_start || "08:00";
    workEnd.value = profile.work_end || "20:00";
    dailyMinutes.value = String(profile.max_daily_minutes || 480);
    renderCoords(profile);
    document.getElementById("profileMeta").textContent =
      "PROFILE / " + (profile.name || "未命名");
  }

  async function loadProfile() {
    try {
      var response = await fetch("/api/profile");
      if (!response.ok) throw new Error(await readError(response));
      fillProfile(await response.json());
    } catch (error) {
      showError(profileError, "读取档案失败：" + (error.message || "未知错误"));
      setStatus(profileStatus, "读取失败", "is-bad");
    }
  }

  async function submitProfile(event) {
    event.preventDefault();
    clearError(profileError);

    var name = nameInput.value.trim();
    if (!name) {
      showError(profileError, "请输入姓名");
      nameInput.focus();
      return;
    }
    var phone = phoneInput.value.trim();
    if (!/^1[3-9]\d{9}$/.test(phone)) {
      showError(profileError, "请输入 11 位大陆手机号");
      phoneInput.focus();
      return;
    }
    var address = addressInput.value.trim();
    if (!address) {
      showError(profileError, "请输入出发点详细地址");
      addressInput.focus();
      return;
    }
    if (workEnd.value <= workStart.value) {
      showError(profileError, "下班时间必须晚于上班时间");
      return;
    }

    saveProfile.disabled = true;
    saveProfile.textContent = "保存中…";
    setStatus(profileStatus, "正在解析地址…");

    try {
      var response = await fetch("/api/profile", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: name,
          phone: phone,
          depart_address: address,
          work_start: workStart.value,
          work_end: workEnd.value,
          max_daily_minutes: Number(dailyMinutes.value)
        })
      });
      if (!response.ok) throw new Error(await readError(response));
      fillProfile(await response.json());
      setStatus(profileStatus, "已保存", "is-ok");
      showToast("教练档案已保存");
    } catch (error) {
      showError(profileError, error.message || "保存失败");
      setStatus(profileStatus, "保存失败", "is-bad");
    } finally {
      saveProfile.disabled = false;
      saveProfile.textContent = "保存资料";
    }
  }

  profileForm.addEventListener("submit", submitProfile);

  phoneInput.addEventListener("input", function () {
    phoneInput.value = phoneInput.value.replace(/\D/g, "").slice(0, 11);
  });

  loadProfile();
})();
