(function () {
  "use strict";

  var config = window.MAP_CONFIG || {};
  var CACHE_KEY = "jtp:map:points:v2";
  var CACHE_TTL = 5 * 60 * 1000;

  var state = {
    data: null,
    map: null,
    markers: [],
    markerIndex: {},
    infoWindow: null,
    activeKey: "",
    polylines: [],
    legs: {},
    driving: null,
    routeToken: 0,
    routeGeometry: []
  };

  var canvas = document.getElementById("mapCanvas");
  var loading = document.getElementById("mapLoading");
  var fallback = document.getElementById("mapFallback");
  var fallbackText = document.getElementById("fallbackText");
  var coachName = document.getElementById("coachName");
  var coachAddress = document.getElementById("coachAddress");
  var studentCount = document.getElementById("studentCount");
  var missingCount = document.getElementById("missingCount");
  var pointList = document.getElementById("pointList");
  var panelEmpty = document.getElementById("panelEmpty");
  var panelError = document.getElementById("panelError");
  var routePanel = document.getElementById("routePanel");
  var routeSummary = document.getElementById("routeSummary");
  var routeList = document.getElementById("routeList");

  function readError(response) {
    return response
      .json()
      .then(function (data) {
        return (data && data.detail) || response.statusText;
      })
      .catch(function () {
        return response.statusText;
      });
  }

  function readCache() {
    try {
      var raw = sessionStorage.getItem(CACHE_KEY);
      if (!raw) return null;
      var cached = JSON.parse(raw);
      if (!cached || !cached.at || Date.now() - cached.at > CACHE_TTL) return null;
      return cached.data;
    } catch (error) {
      return null;
    }
  }

  function writeCache(data) {
    try {
      sessionStorage.setItem(CACHE_KEY, JSON.stringify({ at: Date.now(), data: data }));
    } catch (error) {
      /* 隐私模式下 sessionStorage 可能不可用，忽略即可 */
    }
  }

  function showFallback(text) {
    loading.hidden = true;
    fallback.hidden = false;
    if (text) fallbackText.textContent = text;
  }

  function makePin(label, kind) {
    var pin = document.createElement("div");
    pin.className = "map-pin is-" + kind;
    pin.textContent = label;
    return pin;
  }

  function escapeHtml(text) {
    return String(text == null ? "" : text).replace(/[&<>"']/g, function (ch) {
      return {
        "&": "&amp;",
        "<": "&lt;",
        ">": "&gt;",
        '"': "&quot;",
        "'": "&#39;"
      }[ch];
    });
  }

  function formatKm(meters) {
    if (meters == null) return "—";
    if (meters < 1000) return meters + " 米";
    return (meters / 1000).toFixed(1) + " 公里";
  }

  function formatMinutes(seconds) {
    if (seconds == null) return "—";
    return Math.max(1, Math.round(seconds / 60)) + " 分钟";
  }

  function formatLeg(leg) {
    // 同一栋楼/同一地址时高德会给几十米的路程，写成公里没意义
    if (leg.distance < 100) return "同址 · 无需通勤";
    return formatKm(leg.distance) + " · 约 " + formatMinutes(leg.time);
  }

  function todaySlot(item) {
    var slots = item.today_lessons || [];
    return slots.length ? slots[0] : null;
  }

  function legKeyForStudent(item) {
    var slot = todaySlot(item);
    return slot ? "l" + slot.id : "";
  }

  function infoContent(item, isCoach, legKey) {
    var box = document.createElement("div");
    box.className = "map-info";

    var name = document.createElement("b");
    name.textContent = item.name;
    box.appendChild(name);

    var address = document.createElement("small");
    address.textContent = item.address || "未填写地址";
    box.appendChild(address);

    var meta = document.createElement("span");
    meta.className = "mono";
    meta.textContent = isCoach
      ? "START POINT / 出发点"
      : "剩余 " + item.remaining_minutes + " 分钟";
    box.appendChild(meta);

    var slot = todaySlot(item);
    if (!isCoach && slot) {
      var today = document.createElement("span");
      today.className = "mono is-today";
      today.textContent =
        "今天 " + slot.start_time + "–" + slot.end_time + " · " + statusLabel(slot.status);
      box.appendChild(today);
    }

    var leg = legKey ? state.legs[legKey] : null;
    if (!isCoach && leg && leg.ok) {
      var legLine = document.createElement("span");
      legLine.className = "mono is-route";
      legLine.textContent = "距上一站 " + formatLeg(leg);
      box.appendChild(legLine);
    }

    return box;
  }

  function statusLabel(status) {
    return (
      { pending: "待确认", confirmed: "已确认", completed: "已完成" }[status] || status
    );
  }

  function clearMarkers() {
    if (!state.map) return;
    if (state.markers.length) state.map.remove(state.markers);
    state.markers = [];
    state.markerIndex = {};
  }

  function addMarker(item, isCoach, label, key, isToday) {
    var kind = isCoach ? "coach" : isToday ? "today" : "student";
    var pin = makePin(label, kind);
    var labelText = isCoach ? (item.name || "出发点") + " · 出发点" : item.name;
    var labelHtml =
      '<div class="map-label' + (isCoach ? " is-coach" : isToday ? " is-today" : "") +
      '" data-key="' + key + '">' + escapeHtml(labelText) + "</div>";

    var marker = new AMap.Marker({
      position: [item.lng, item.lat],
      content: pin,
      offset: new AMap.Pixel(isCoach ? -19 : -15, isCoach ? -19 : -15),
      title: item.name,
      zIndex: isCoach ? 130 : isToday ? 120 : 110,
      // 高德 label.content 只接受 HTML 字符串，传 DOM 会显示 [object HTMLDivElement]
      label: {
        content: labelHtml,
        direction: "right",
        offset: new AMap.Pixel(4, 0)
      }
    });

    marker.on("click", function () {
      locate(item, isCoach, key, legKeyForStudent(item));
    });

    state.map.add(marker);
    state.markers.push(marker);
    state.markerIndex[key] = { marker: marker, pin: pin };
  }

  function clearRoutes() {
    state.routeToken += 1;
    if (state.map && state.polylines.length) state.map.remove(state.polylines);
    state.polylines = [];
    state.legs = {};
    state.routeGeometry = [];
  }

  function renderMarkers(data) {
    if (!state.map || !data) return;
    clearMarkers();

    var coach = data.coach || {};
    if (coach.lng != null && coach.lat != null) {
      addMarker(coach, true, "起", "coach", false);
    }

    var stops = data.route_stops || [];
    var todayStudentIds = {};
    stops.forEach(function (stop) {
      todayStudentIds[stop.student_id] = true;
    });

    (data.students || []).forEach(function (student, index) {
      addMarker(
        student,
        false,
        String(index + 1),
        "s" + student.id,
        Boolean(todayStudentIds[student.id])
      );
    });

    if (state.markers.length) {
      state.map.setFitView(state.markers, false, [90, 90, 90, 90]);
    }
  }

  function setActive(key) {
    state.activeKey = key;

    Array.prototype.forEach.call(pointList.querySelectorAll(".point-item"), function (row) {
      row.classList.toggle("is-active", row.dataset.key === key);
    });

    Array.prototype.forEach.call(
      routeList ? routeList.querySelectorAll(".route-item") : [],
      function (row) {
        row.classList.toggle("is-active", row.dataset.key === key);
      }
    );

    Object.keys(state.markerIndex).forEach(function (markerKey) {
      var entry = state.markerIndex[markerKey];
      entry.pin.classList.toggle("is-active", markerKey === key);

      var labelEl = state.map
        ? state.map
            .getContainer()
            .querySelector('.map-label[data-key="' + markerKey + '"]')
        : null;
      if (labelEl) labelEl.classList.toggle("is-active", markerKey === key);
    });
  }

  function openInfo(item, isCoach, legKey) {
    if (!state.infoWindow) {
      state.infoWindow = new AMap.InfoWindow({ offset: new AMap.Pixel(0, -22) });
    }
    state.infoWindow.setContent(infoContent(item, isCoach, legKey));
    state.infoWindow.open(state.map, [item.lng, item.lat]);
  }

  function locate(item, isCoach, key, legKey) {
    setActive(key);
    if (!state.map || item.lng == null || item.lat == null) return;
    state.map.setZoomAndCenter(15, [item.lng, item.lat]);
    openInfo(item, isCoach, legKey || legKeyForStudent(item));
  }

  function pointRow(item, isCoach, label, key, located) {
    var row = document.createElement("button");
    row.type = "button";
    row.className = "point-item" + (isCoach ? " is-coach" : "");
    row.dataset.key = key;

    var index = document.createElement("span");
    index.className = "point-index";
    index.textContent = label;

    var main = document.createElement("div");
    main.className = "point-main";

    var name = document.createElement("b");
    name.textContent = item.name;
    main.appendChild(name);

    var address = document.createElement("small");
    address.textContent = item.address || "未填写地址";
    main.appendChild(address);

    var note = document.createElement("em");
    note.textContent = located
      ? isCoach
        ? "START POINT / 出发点"
        : "剩余 " + item.remaining_minutes + " 分钟"
      : "坐标待补全";
    main.appendChild(note);

    var slot = located && !isCoach ? todaySlot(item) : null;
    if (slot) {
      var badge = document.createElement("em");
      badge.className = "is-today";
      badge.textContent = "今天 " + slot.start_time + "–" + slot.end_time;
      main.appendChild(badge);
    }

    var leg = located && !isCoach ? state.legs[legKeyForStudent(item)] : null;
    if (leg && leg.ok) {
      var routeNote = document.createElement("em");
      routeNote.className = "is-route";
      routeNote.textContent = formatLeg(leg);
      main.appendChild(routeNote);
    }

    row.appendChild(index);
    row.appendChild(main);

    if (located) {
      row.addEventListener("click", function () {
        locate(item, isCoach, key);
      });
    } else {
      row.disabled = true;
      row.style.opacity = "0.55";
    }

    return row;
  }

  function renderPanel(data) {
    var coach = data.coach || {};
    coachName.textContent = coach.name || "—";
    coachAddress.textContent = coach.address || "—";

    var students = data.students || [];
    var missing = data.missing || [];
    var total = students.length + missing.length;

    studentCount.textContent = total + " 位学员";
    missingCount.hidden = missing.length === 0;
    missingCount.textContent = missing.length + " 位待定位";

    pointList.innerHTML = "";
    panelEmpty.hidden = total > 0;

    if (coach.lng != null && coach.lat != null) {
      pointList.appendChild(pointRow(coach, true, "起", "coach", true));
    } else {
      pointList.appendChild(pointRow(coach, true, "起", "coach", false));
    }

    students.forEach(function (student, index) {
      var key = "s" + student.id;
      var label = String(index + 1);
      var located = student.lng != null && student.lat != null;
      pointList.appendChild(pointRow(student, false, label, key, located));
    });

    missing.forEach(function (student) {
      pointList.appendChild(pointRow(student, false, "—", "m" + student.id, false));
    });
  }

  function renderRoutePanel(data) {
    if (!routePanel) return;
    var stops = data.route_stops || [];
    var routeMissing = data.route_missing || [];

    if (!stops.length && !routeMissing.length) {
      routePanel.hidden = true;
      return;
    }

    routePanel.hidden = false;
    routeList.innerHTML = "";

    var totalMeters = 0;
    var totalSeconds = 0;
    var loaded = 0;

    stops.forEach(function (stop) {
      var key = "s" + stop.student_id;
      var leg = state.legs["l" + stop.lesson_id];
      if (leg && leg.ok) {
        totalMeters += leg.distance || 0;
        totalSeconds += leg.time || 0;
        loaded += 1;
      }

      var row = document.createElement("button");
      row.type = "button";
      row.className = "route-item";
      row.dataset.key = key;

      var time = document.createElement("span");
      time.className = "route-time mono";
      time.textContent = stop.start_time;

      var body = document.createElement("div");
      body.className = "route-body";

      var name = document.createElement("b");
      name.textContent = stop.name;
      body.appendChild(name);

      var note = document.createElement("em");
      note.textContent = leg && leg.failed
        ? "算路失败，重试请刷新"
        : leg && leg.ok
          ? formatLeg(leg)
          : "正在算路…";
      body.appendChild(note);

      row.appendChild(time);
      row.appendChild(body);
      var stopLegKey = "l" + stop.lesson_id;
      row.addEventListener("click", function () {
        locate(stop, false, key, stopLegKey);
      });
      routeList.appendChild(row);
    });

    if (loaded) {
      routeSummary.textContent =
        stops.length +
        " 站 · 共 " +
        formatKm(totalMeters) +
        " · 约 " +
        formatMinutes(totalSeconds);
    } else {
      routeSummary.textContent = stops.length + " 站 · 正在计算路线";
    }

    if (routeMissing.length) {
      var hint = document.createElement("p");
      hint.className = "route-hint";
      hint.textContent =
        "另有 " + routeMissing.length + " 节课坐标缺失，未能画入路线：" +
        routeMissing.map(function (stop) {
          return stop.start_time + " " + stop.name;
        }).join("、");
      routeList.appendChild(hint);
    }
  }

  function drawLeg(token, origin, dest, key) {
    return new Promise(function (resolve) {
      state.legs[key] = { ok: false, failed: false, distance: 0, time: 0 };
      state.driving.search(
        [origin[0], origin[1]],
        [dest[0], dest[1]],
        function (status, result) {
          if (token !== state.routeToken) return resolve(null);
          var route =
            status === "complete" && result && result.routes && result.routes[0];
          if (!route) {
            state.legs[key] = { ok: false, failed: true, distance: 0, time: 0 };
            return resolve(null);
          }

          state.legs[key] = {
            ok: true,
            failed: false,
            distance: route.distance || 0,
            time: route.time || 0
          };

          var path = [];
          (route.steps || []).forEach(function (step) {
            (step.path || []).forEach(function (point) {
              path.push(point);
            });
          });

          if (path.length > 1) {
            var line = new AMap.Polyline({
              path: path,
              strokeColor: "#143E9E",
              strokeWeight: 5,
              strokeOpacity: 0.78,
              lineJoin: "round",
              lineCap: "round",
              showDir: true,
              zIndex: 90,
              map: state.map
            });
            state.polylines.push(line);
            state.routeGeometry = state.routeGeometry.concat(path);
          }

          resolve(state.legs[key]);
        }
      );
    });
  }

  function drawRoutes(data) {
    clearRoutes();
    if (!state.map) return;

    var coach = data.coach || {};
    var stops = data.route_stops || [];

    if (!stops.length) {
      renderRoutePanel(data);
      return;
    }

    if (coach.lng == null || coach.lat == null) {
      renderRoutePanel(data);
      return;
    }

    if (!state.driving) {
      if (!window.AMap || !AMap.Driving) {
        renderRoutePanel(data);
        return;
      }
      state.driving = new AMap.Driving({
        hideMarkers: true,
        policy: (AMap.DrivingPolicy && AMap.DrivingPolicy.LEAST_TIME) || 0
      });
    }

    var token = state.routeToken;
    var origin = [coach.lng, coach.lat];
    var chain = Promise.resolve();

    stops.forEach(function (stop) {
      var dest = [stop.lng, stop.lat];
      var legKey = "l" + stop.lesson_id;
      var from = origin;
      chain = chain.then(function () {
        if (token !== state.routeToken) return null;
        return drawLeg(token, from, dest, legKey);
      });
      origin = dest;
    });

    chain.then(function () {
      if (token !== state.routeToken) return;
      renderRoutePanel(data);
      renderPanel(data);
      if (state.activeKey) setActive(state.activeKey);
      if (state.polylines.length) {
        state.map.setFitView(state.polylines, false, [90, 90, 90, 90]);
      }
    });
  }

  function renderData(data) {
    state.data = data;
    renderPanel(data);
    renderMarkers(data);
    drawRoutes(data);
    if (state.activeKey) setActive(state.activeKey);
  }

  function showPanelError(message) {
    panelError.textContent = message;
    panelError.hidden = false;
  }

  function loadPoints() {
    var cached = readCache();
    if (cached) renderData(cached);

    fetch("/api/map/points")
      .then(function (response) {
        if (response.status === 401) {
          window.location.href = "/login?next=/map";
          throw new Error("登录已失效");
        }
        if (!response.ok) {
          return readError(response).then(function (message) {
            throw new Error(message);
          });
        }
        return response.json();
      })
      .then(function (data) {
        renderData(data);
        writeCache(data);
      })
      .catch(function (error) {
        if (cached) return;
        panelError.hidden = false;
        showPanelError("读取点位失败：" + (error.message || "未知错误"));
      });
  }

  function initMap() {
    var data = state.data || { coach: {}, students: [] };
    var coach = data.coach || {};
    var center =
      coach.lng != null && coach.lat != null ? [coach.lng, coach.lat] : null;

    if (!center && (data.students || []).length) {
      center = [data.students[0].lng, data.students[0].lat];
    }

    state.map = new AMap.Map("mapCanvas", {
      zoom: 12,
      center: center || [116.397428, 39.90923],
      viewMode: "2D",
      dragEnable: true,
      zoomEnable: true,
      doubleClickZoom: true,
      resizeEnable: true
    });

    loading.hidden = true;

    if (state.data) renderData(state.data);
  }

  function loadAmap() {
    var key = (config.key || "").trim();
    if (!key) {
      showFallback(
        "请在 .env 中配置 AMAP_JS_API_KEY（高德 Web端 JS API Key）后刷新页面。"
      );
      return;
    }

    if (config.securityCode) {
      window._AMapSecurityConfig = { securityJsCode: config.securityCode };
    }

    var script = document.createElement("script");
    // plugin=AMap.Driving：当天行程需要路径规划，随主脚本一起加载，避免二次请求
    script.src =
      "https://webapi.amap.com/maps?v=2.0&key=" +
      encodeURIComponent(key) +
      "&plugin=AMap.Driving";
    script.async = true;
    script.onload = function () {
      if (!window.AMap) {
        showFallback("地图 SDK 加载失败，请检查 Key 是否为 Web端(JS API) 类型。");
        return;
      }
      initMap();
    };
    script.onerror = function () {
      showFallback("地图脚本加载失败，请检查网络连接后刷新页面。");
    };
    document.head.appendChild(script);
  }

  loadPoints();
  loadAmap();
})();