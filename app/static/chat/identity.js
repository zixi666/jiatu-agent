(function () {
  "use strict";

  fetch("/api/auth/me")
    .then(function (response) {
      if (!response.ok) return null;
      return response.json();
    })
    .then(function (data) {
      if (!data || !data.name) return;
      var label = document.getElementById("coachLabel");
      if (!label) return;
      label.textContent = "COACH / " + data.name;
      label.title = data.phone || "";
    })
    .catch(function () {
      // 身份只是辅助信息，失败不影响页面
    });
})();
