/* Opportunity Pilot dashboard: plain browser JavaScript, no libraries, no requests to anything but this dashboard.
   Text that comes from the server is written with textContent or as a form value, never as HTML. */
(function () {
  "use strict";

  var tokenMeta = document.querySelector('meta[name="oppilot-token"]');
  var TOKEN = tokenMeta ? tokenMeta.getAttribute("content") || "" : "";
  var PAGES = ["profile", "goals", "find", "applications", "schedule"];
  var PROFILE_TEXT_FIELDS = {
    name: "f-name", email: "f-email", phone: "f-phone", school: "f-school", degree: "f-degree",
    nationality: "f-nationality", github: "f-github", linkedin: "f-linkedin", availability: "f-availability"
  };
  var IDENTITY_KEYS = ["passport_number", "passport_expiry", "cin"];
  var STATUS_LABEL = {
    new: "New", shortlisted: "Shortlisted", drafted: "Draft ready", applied: "Applied", interview: "Interview",
    offer: "Offer", rejected: "Rejected", ignored: "Ignored", closed: "Closed"
  };
  var KIND_LABEL = {
    internship: "Internship", pfe: "PFE", job: "Job", graduate: "Graduate", masters: "Master's", phd: "PhD",
    scholarship: "Scholarship", volunteer: "Volunteer", other: "Other"
  };
  var EVENT_LABEL = {
    "new": "Found", status: "Status changed", drafted: "Draft written", gmail_draft: "Gmail draft saved",
    draft_warning: "Draft note", draft_error: "Draft problem"
  };
  var MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  var SOON_DAYS = 14;
  var DEPARTURE_COUNT = 3;
  var REVEAL_COUNT = 12;
  var POLL_MS = 2000;
  var MAX_CV_BYTES = 5 * 1024 * 1024;

  var meta = { statuses: [], kinds: [], languageLevels: [], locationSuggestions: [], gmailEnabled: false };
  var state = {
    chips: {}, cv: { uploaded: false }, profile: null, sourceKeys: [], langSeq: 0, rowSeq: 0,
    pollTimer: null, revealNext: false, toastTimer: null, lastFocus: null, debounceTimer: null
  };

  // ---- small helpers ---------------------------------------------------------------------------
  function $(id) { return document.getElementById(id); }

  function el(tag, options, children) {
    var node = document.createElement(tag);
    var o = options || {};
    if (o.className) { node.className = o.className; }
    if (o.text !== undefined && o.text !== null) { node.textContent = String(o.text); }
    if (o.attrs) {
      Object.keys(o.attrs).forEach(function (key) { node.setAttribute(key, String(o.attrs[key])); });
    }
    if (o.on) {
      Object.keys(o.on).forEach(function (type) { node.addEventListener(type, o.on[type]); });
    }
    (children || []).forEach(function (child) {
      if (child === null || child === undefined || child === false) { return; }
      node.appendChild(typeof child === "string" ? document.createTextNode(child) : child);
    });
    return node;
  }

  function clearNode(node) {
    while (node.firstChild) { node.removeChild(node.firstChild); }
  }

  function say(node, text, kind) {
    if (!node) { return; }
    node.textContent = text || "";
    node.className = "msg " + (kind || "");
    node.hidden = !text;
  }

  function failInto(node) {
    return function (err) {
      say(node, err && err.message ? err.message : "Something went wrong. Try again.", "error");
    };
  }

  var toastTimer = null;
  function toast(text) {
    var node = $("toast");
    node.textContent = text;
    node.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { node.hidden = true; }, 2600);
  }

  function inputValue(id) { return $(id).value; }
  function setInputValue(id, value) { $(id).value = value === null || value === undefined ? "" : String(value); }

  function setRail(key, text) {
    var node = $("state-" + key);
    if (node) { node.textContent = text; }
  }

  function safeUrl(value) {
    try {
      var url = new URL(String(value || ""));
      return url.protocol === "https:" || url.protocol === "http:" ? url.href : "";
    } catch (e) {
      return "";
    }
  }

  function formatWhen(ts) {
    if (!ts) { return ""; }
    return String(ts).replace("T", " ").slice(0, 16) + " UTC";
  }

  function shortDate(isoDay) {
    var m = /^(\d{4})-(\d{2})-(\d{2})/.exec(isoDay || "");
    if (!m) { return ""; }
    return Number(m[3]) + " " + MONTHS[Number(m[2]) - 1];
  }

  function dayDiff(isoDay) {
    var m = /^(\d{4})-(\d{2})-(\d{2})/.exec(isoDay || "");
    if (!m) { return null; }
    var due = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
    var now = new Date();
    var today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
    return Math.round((due - today) / 86400000);
  }

  function plural(n, word) { return n + " " + word + (n === 1 ? "" : "s"); }

  // ---- network ---------------------------------------------------------------------------------
  function failure(status, message) {
    var err = new Error(message || "Request failed (" + status + ").");
    err.status = status;
    return err;
  }

  function send(path, init) {
    var opts = init || {};
    opts.credentials = "same-origin";
    opts.cache = "no-store";
    opts.headers = opts.headers || {};
    opts.headers.Accept = "application/json";
    return fetch(path, opts).then(function (res) {
      return res.text().then(function (text) {
        var data = {};
        try { data = text ? JSON.parse(text) : {}; } catch (e) { data = {}; }
        if (!res.ok) { throw failure(res.status, data && data.error); }
        return data;
      });
    }, function () {
      throw new Error("The dashboard did not answer. Check that its terminal window is still open.");
    });
  }

  function api(method, path, body) {
    var init = { method: method, headers: {} };
    if (method !== "GET") {
      init.headers["X-Oppilot-Token"] = TOKEN;
      init.headers["Content-Type"] = "application/json";
      init.body = JSON.stringify(body || {});
    }
    return send(path, init);
  }

  // ---- copying text (works offline; the clipboard API needs this secure local address) ----------
  function legacyCopy(text) {
    return new Promise(function (resolve, reject) {
      var area = el("textarea", { className: "offscreen", attrs: { "aria-hidden": "true", tabindex: "-1" } });
      area.value = text;
      document.body.appendChild(area);
      area.select();
      var ok = false;
      try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
      document.body.removeChild(area);
      if (ok) { resolve(); } else { reject(new Error("Could not copy. Select the text and copy it by hand.")); }
    });
  }

  function copyText(text) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      return navigator.clipboard.writeText(text).catch(function () { return legacyCopy(text); });
    }
    return legacyCopy(text);
  }

  // ---- pages -----------------------------------------------------------------------------------
  function pageFromHash() {
    var name = (window.location.hash || "").replace("#", "");
    return PAGES.indexOf(name) >= 0 ? name : "profile";
  }

  function showPage(name) {
    PAGES.forEach(function (page) {
      var active = page === name;
      $("page-" + page).hidden = !active;
      var link = document.querySelector('a[data-page="' + page + '"]');
      if (link) {
        if (active) { link.setAttribute("aria-current", "page"); } else { link.removeAttribute("aria-current"); }
      }
    });
    if (window.location.hash !== "#" + name) {
      window.history.replaceState(null, "", "#" + name);
    }
  }

  var loaders = {};

  function openPage(name) {
    showPage(name);
    loaders[name]();
  }

  // ---- profile ---------------------------------------------------------------------------------
  function levelOptions() {
    var options = [el("option", { text: "Choose level", attrs: { value: "" } })];
    meta.languageLevels.forEach(function (level) {
      options.push(el("option", { text: level, attrs: { value: level } }));
    });
    return options;
  }

  function addLanguageRow(language, level) {
    state.langSeq += 1;
    var id = "lang-" + state.langSeq;
    var name = el("input", { className: "lang-name", attrs: { id: id + "-name", type: "text", maxlength: "60", autocomplete: "off", "aria-label": "Language" } });
    name.value = language || "";
    var select = el("select", { className: "lang-level", attrs: { id: id + "-level", "aria-label": "Level" } }, levelOptions());
    select.value = level || "";
    var row = el("div", { className: "lang-row" }, [
      name,
      select,
      el("button", { className: "btn", text: "Remove", attrs: { type: "button" }, on: { click: function () { row.parentNode.removeChild(row); } } })
    ]);
    $("lang-rows").appendChild(row);
    return row;
  }

  function readLanguageRows() {
    return Array.prototype.map.call($("lang-rows").querySelectorAll(".lang-row"), function (row) {
      return { language: row.querySelector(".lang-name").value, level: row.querySelector(".lang-level").value };
    });
  }

  function makeChips(prefix, options) {
    var list = $(prefix + "-chips");
    var input = $(prefix + "-input");
    var msg = $(prefix + "-msg");
    var items = [];

    function render() {
      clearNode(list);
      items.forEach(function (value, index) {
        list.appendChild(el("li", { className: "chip" }, [
          el("span", { text: value }),
          el("button", {
            className: "chip-remove", text: "×", attrs: { type: "button", "aria-label": "Remove " + value },
            on: { click: function () { items.splice(index, 1); render(); input.focus(); } }
          })
        ]));
      });
    }

    function add(raw) {
      var value = String(raw || "").replace(/\s+/g, " ").trim();
      if (!value) { return false; }
      if (value.length > options.maxLength) {
        say(msg, "Keep each entry under " + options.maxLength + " characters.", "error");
        return false;
      }
      if (items.some(function (item) { return item.toLowerCase() === value.toLowerCase(); })) {
        say(msg, value + " is already in the list.", "error");
        return false;
      }
      if (items.length >= options.max) {
        say(msg, "The list can hold up to " + options.max + " entries.", "error");
        return false;
      }
      items.push(value);
      say(msg, "", "");
      render();
      return true;
    }

    function addFromInput() {
      if (add(input.value)) { input.value = ""; }
      input.focus();
    }

    $(prefix + "-add").addEventListener("click", addFromInput);
    input.addEventListener("keydown", function (event) {
      if (event.key === "Enter") {
        event.preventDefault();
        addFromInput();
      }
    });
    render();
    return {
      get: function () { return items.slice(); },
      set: function (values) {
        items = [];
        say(msg, "", "");
        (values || []).forEach(function (value) { add(value); });
        render();
      },
      add: add
    };
  }

  function profileCompletion(profile, cvUploaded) {
    var checks = [
      profile.name, profile.email, profile.phone, profile.school, profile.degree, profile.graduation,
      profile.availability, profile.summary, profile.languages.length, profile.skills.length, cvUploaded
    ];
    var done = checks.filter(Boolean).length;
    return Math.round((100 * done) / checks.length);
  }

  function refreshProfileRail() {
    if (state.profile) {
      setRail("profile", profileCompletion(state.profile, state.cv.uploaded) + "% complete");
    }
  }

  function loadProfile() {
    return api("GET", "/api/profile").then(function (data) {
      var p = data.profile;
      state.profile = p;
      Object.keys(PROFILE_TEXT_FIELDS).forEach(function (key) { setInputValue(PROFILE_TEXT_FIELDS[key], p[key]); });
      setInputValue("f-graduation", p.graduation);
      setInputValue("f-summary", p.summary);
      setInputValue("f-gpa", p.gpa);
      setInputValue("f-gpa-scale", p.gpa_scale);
      clearNode($("lang-rows"));
      p.languages.forEach(function (row) { addLanguageRow(row.language, row.level); });
      state.chips.skills.set(p.skills);
      showCv(data.cv);
      refreshProfileRail();
    }).catch(failInto($("profile-msg")));
  }

  function profilePayload() {
    var payload = {};
    Object.keys(PROFILE_TEXT_FIELDS).forEach(function (key) { payload[key] = inputValue(PROFILE_TEXT_FIELDS[key]); });
    payload.graduation = inputValue("f-graduation");
    payload.summary = inputValue("f-summary");
    payload.gpa = inputValue("f-gpa");
    payload.gpa_scale = inputValue("f-gpa-scale");
    payload.languages = readLanguageRows();
    payload.skills = state.chips.skills.get();
    return payload;
  }

  function saveProfile(event) {
    event.preventDefault();
    var msg = $("profile-msg");
    say(msg, "", "");
    api("POST", "/api/profile", profilePayload()).then(function (data) {
      state.profile = data.profile;
      refreshProfileRail();
      toast("Saved");
    }).catch(failInto(msg));
  }

  function showCv(cv) {
    state.cv = cv;
    $("cv-status").textContent = cv.uploaded
      ? "A CV is saved on this computer (" + cv.size_kb + " KB)."
      : "No CV saved yet. Upload a PDF, up to 5 MB.";
    refreshProfileRail();
  }

  function uploadCv() {
    var msg = $("cv-msg");
    var file = $("cv-file").files[0];
    if (!file) { say(msg, "Choose a PDF file first.", "error"); return; }
    if (file.size > MAX_CV_BYTES) { say(msg, "The file is larger than 5 MB. Choose a smaller PDF.", "error"); return; }
    if (!/\.pdf$/i.test(file.name) && file.type !== "application/pdf") {
      say(msg, "Only PDF files can be uploaded.", "error");
      return;
    }
    say(msg, "", "");
    send("/api/cv", {
      method: "POST",
      headers: { "X-Oppilot-Token": TOKEN, "Content-Type": "application/pdf" },
      body: file
    }).then(function (data) {
      showCv(data.cv);
      toast("Saved");
    }).catch(failInto(msg));
  }

  function renderIdentity(data) {
    data.fields.forEach(function (field) {
      $("id-masked-" + field.key).textContent = field.set ? field.masked : "Not saved yet";
      $("id-copy-" + field.key).disabled = !field.set;
      $("id-clear-" + field.key).checked = false;
    });
    $("id-note").textContent = data.note;
  }

  function loadIdentity() {
    return api("GET", "/api/identity").then(renderIdentity).catch(failInto($("id-msg")));
  }

  function copyIdentity(key) {
    var msg = $("id-msg");
    say(msg, "", "");
    api("POST", "/api/identity/copy", { field: key }).then(function (data) {
      return copyText(data.value);
    }).then(function () {
      say(msg, "Copied. Paste it into the form. It is not kept on this page.", "ok");
      toast("Copied");
    }).catch(failInto(msg));
  }

  function saveIdentity(event) {
    event.preventDefault();
    var msg = $("id-msg");
    var sets = {};
    var clears = [];
    IDENTITY_KEYS.forEach(function (key) {
      var typed = inputValue("id-input-" + key).trim();
      if (typed) {
        sets[key] = typed;
      } else if ($("id-clear-" + key).checked) {
        clears.push(key);
      }
    });
    if (!Object.keys(sets).length && !clears.length) {
      say(msg, "Nothing to save. Type a new value, or tick Remove the saved value.", "error");
      return;
    }
    api("POST", "/api/identity", { set: sets, clear: clears }).then(function (data) {
      IDENTITY_KEYS.forEach(function (key) { setInputValue("id-input-" + key, ""); });
      renderIdentity(data.identity);
      say(msg, "", "");
      toast("Saved");
    }).catch(failInto(msg));
  }

  loaders.profile = function () {
    return Promise.all([loadProfile(), loadIdentity()]);
  };

  // ---- destination -----------------------------------------------------------------------------
  function radioValue(name) {
    var checked = document.querySelector('input[name="' + name + '"]:checked');
    return checked ? checked.value : "";
  }

  function setRadio(name, value) {
    document.querySelectorAll('input[name="' + name + '"]').forEach(function (box) {
      box.checked = box.value === value;
    });
  }

  function checkedValues(name) {
    return Array.prototype.map.call(document.querySelectorAll('input[name="' + name + '"]:checked'), function (box) {
      return box.value;
    });
  }

  function setChecks(name, values) {
    document.querySelectorAll('input[name="' + name + '"]').forEach(function (box) {
      box.checked = values.indexOf(box.value) >= 0;
    });
  }

  function updateEmployment() {
    $("employment-group").hidden = radioValue("goal") !== "job";
  }

  function renderSources(list) {
    var ul = $("sources-list");
    clearNode(ul);
    state.sourceKeys = [];
    list.forEach(function (source, index) {
      state.sourceKeys.push(source.key);
      var id = "src-" + index;
      var box = el("input", { attrs: { type: "checkbox", id: id } });
      box.checked = !!source.enabled;
      var homepage = safeUrl(source.homepage);
      ul.appendChild(el("li", { className: "source" }, [
        box,
        el("div", {}, [
          el("label", { text: source.title, attrs: { for: id } }),
          el("p", { className: "hint", text: source.domains.join(", ") }),
          homepage ? el("p", {}, [el("a", { text: homepage, attrs: { href: homepage, rel: "noopener noreferrer", target: "_blank" } })]) : null
        ])
      ]));
    });
  }

  function loadDestination() {
    return api("GET", "/api/search-settings").then(function (s) {
      setRadio("goal", s.goal);
      setChecks("employment", s.employment);
      state.chips.locations.set(s.locations);
      state.chips.include.set(s.keywords.include);
      state.chips.exclude.set(s.keywords.exclude);
      setInputValue("f-max-years", s.max_years_experience === null ? "" : s.max_years_experience);
      renderSources(s.sources);
      updateEmployment();
      setRail("goals", s.goal ? "Goal set" : "Not set yet");
    }).catch(failInto($("goals-msg")));
  }

  function saveDestination(event) {
    event.preventDefault();
    var msg = $("goals-msg");
    var goal = radioValue("goal");
    var sources = {};
    state.sourceKeys.forEach(function (key, index) { sources[key] = $("src-" + index).checked; });
    var payload = {
      goal: goal,
      employment: goal === "job" ? checkedValues("employment") : [],
      locations: state.chips.locations.get(),
      keywords: { include: state.chips.include.get(), exclude: state.chips.exclude.get() },
      max_years_experience: inputValue("f-max-years").trim(),
      sources: sources
    };
    say(msg, "", "");
    api("POST", "/api/search-settings", payload).then(function (data) {
      setRail("goals", data.settings.goal ? "Goal set" : "Not set yet");
      toast("Saved");
    }).catch(failInto(msg));
  }

  function renderSuggestions() {
    var list = $("loc-suggest");
    clearNode(list);
    meta.locationSuggestions.forEach(function (place) {
      list.appendChild(el("li", {}, [
        el("button", {
          className: "suggest-btn", text: "+ " + place, attrs: { type: "button", "aria-label": "Add " + place },
          on: { click: function () { state.chips.locations.add(place); } }
        })
      ]));
    });
  }

  loaders.goals = function () { return loadDestination(); };

  // ---- search and board ------------------------------------------------------------------------
  function filterQuery() {
    var q = new URLSearchParams();
    q.set("min_score", inputValue("flt-score"));
    if (inputValue("flt-kind")) { q.set("kind", inputValue("flt-kind")); }
    if (inputValue("flt-status")) { q.set("status", inputValue("flt-status")); }
    var text = inputValue("flt-text").trim();
    if (text) { q.set("q", text.slice(0, 100)); }
    q.set("hide_blocked", $("flt-hide-blocked").checked ? "1" : "0");
    q.set("new_only", $("flt-new").checked ? "1" : "0");
    q.set("limit", "500");
    return q.toString();
  }

  function filtersActive() {
    return Number(inputValue("flt-score")) > 0 || !!inputValue("flt-kind") || !!inputValue("flt-status") ||
      !!inputValue("flt-text").trim() || $("flt-new").checked || !$("flt-hide-blocked").checked;
  }

  function buildFilterOptions() {
    var kind = $("flt-kind");
    clearNode(kind);
    kind.appendChild(el("option", { text: "Any kind", attrs: { value: "" } }));
    meta.kinds.forEach(function (k) {
      kind.appendChild(el("option", { text: KIND_LABEL[k] || k, attrs: { value: k } }));
    });
    var status = $("flt-status");
    clearNode(status);
    status.appendChild(el("option", { text: "Any status", attrs: { value: "" } }));
    meta.statuses.forEach(function (s) {
      status.appendChild(el("option", { text: STATUS_LABEL[s] || s, attrs: { value: s } }));
    });
  }

  function isOpenMatch(item) {
    return (item.status === "new" || item.status === "shortlisted") && item.blockers.length === 0;
  }

  function destinationText(item) {
    var parts = [];
    if (item.location) { parts.push(item.location); }
    if (item.country && (!item.location || item.location.indexOf(item.country) < 0)) { parts.push(item.country); }
    return parts.join(", ") || "Not given";
  }

  function titleNode(item) {
    var href = safeUrl(item.url);
    if (href) {
      return el("a", { text: item.title, attrs: { href: href, rel: "noopener noreferrer", target: "_blank" } });
    }
    return el("span", { text: item.title });
  }

  function renderDepartures(items) {
    var list = $("dep-list");
    clearNode(list);
    var upcoming = items.filter(function (item) {
      var days = dayDiff(item.deadline);
      return isOpenMatch(item) && days !== null && days >= 0;
    }).sort(function (a, b) {
      return a.deadline < b.deadline ? -1 : (a.deadline > b.deadline ? 1 : 0);
    }).slice(0, DEPARTURE_COUNT);
    $("dep-empty").hidden = upcoming.length > 0;
    upcoming.forEach(function (item) {
      var days = dayDiff(item.deadline);
      var left = days === 0 ? "Due today" : (days === 1 ? "1 day left" : days + " days left");
      list.appendChild(el("li", { className: "dep" }, [
        el("span", { className: "dep-date", text: shortDate(item.deadline) }),
        el("span", { className: "dep-left", text: left }),
        el("span", { className: "dep-text" }, [
          el("span", { className: "dep-title" }, [titleNode(item)]),
          el("span", { className: "dep-org", text: [item.org, destinationText(item)].filter(Boolean).join(", ") })
        ])
      ]));
    });
  }

  function detailContent(item, cell) {
    var reasons = item.reasons.length
      ? item.reasons.map(function (r) { return el("li", { text: r }); })
      : [el("li", { text: "No details yet." })];
    var blockers = item.blockers.length
      ? item.blockers.map(function (b) { return el("li", { className: "blocker", text: b }); })
      : [el("li", { text: "None. This offer fits your settings." })];
    var info = [el("p", { text: "Found " + formatWhen(item.first_seen) })];
    if (item.org) { info.unshift(el("p", { text: "Organisation: " + item.org })); }
    if (item.note) { info.push(el("p", { text: "Note: " + item.note })); }
    cell.appendChild(el("div", { className: "detail-grid" }, [
      el("div", {}, [el("h4", { text: "Why this score" }), el("ul", {}, reasons)]),
      el("div", {}, [el("h4", { text: "Blockers" }), el("ul", {}, blockers)]),
      el("div", {}, [el("h4", { text: "About this offer" })].concat(info))
    ]));
    var buttons = [
      el("button", { className: "btn btn-primary", text: "Prepare application", attrs: { type: "button" },
        on: { click: function (event) { prepareApplication(item, event.currentTarget); } } }),
      el("button", { className: "btn", text: "Shortlist", attrs: { type: "button" },
        on: { click: function () { setStatus(item.uid, "shortlisted", "Shortlisted"); } } }),
      el("button", { className: "btn", text: "Mark applied", attrs: { type: "button" },
        on: { click: function () { setStatus(item.uid, "applied", "Marked applied"); } } }),
      el("button", { className: "btn", text: "Ignore", attrs: { type: "button" },
        on: { click: function () { setStatus(item.uid, "ignored", "Ignored"); } } })
    ];
    if (meta.gmailEnabled) {
      buttons.push(el("button", { className: "btn", text: "Gmail draft", attrs: { type: "button" },
        on: { click: function () { gmailDraft(item); } } }));
    }
    cell.appendChild(el("div", { className: "actions detail-actions" }, buttons));
  }

  function boardRows(item, reveal, index) {
    state.rowSeq += 1;
    var detailId = "detail-" + state.rowSeq;
    var blocked = item.blockers.length > 0;
    var days = dayDiff(item.deadline);
    var soon = days !== null && days >= 0 && days <= SOON_DAYS;
    var toggle = el("button", { className: "toggle", text: "Details", attrs: { type: "button", "aria-expanded": "false", "aria-controls": detailId } });
    var row = el("tr", { className: "board-row" + (reveal ? " reveal" : "") }, [
      el("td", { className: "score", attrs: { "data-label": "Score" }, text: String(item.score) }),
      el("td", { className: "title", attrs: { "data-label": "Opportunity" } }, [titleNode(item), el("span", { className: "org", text: item.org })]),
      el("td", { className: "dest", attrs: { "data-label": "Destination" }, text: destinationText(item) }),
      el("td", { className: "kind", attrs: { "data-label": "Kind" }, text: KIND_LABEL[item.kind] || item.kind }),
      el("td", { className: "deadline" + (soon ? " soon" : ""), attrs: { "data-label": "Deadline" }, text: shortDate(item.deadline) || "Not given" }),
      el("td", { className: "src", attrs: { "data-label": "Source" }, text: item.source }),
      el("td", { className: "state", attrs: { "data-label": "Status" } }, [
        el("span", { className: "status status-" + (blocked ? "blocked" : item.status), text: blocked ? "Blocked" : (STATUS_LABEL[item.status] || item.status) })
      ]),
      el("td", { className: "actions-cell" }, [toggle])
    ]);
    if (reveal) { row.style.setProperty("--delay", (index * 55) + "ms"); }
    var detail = el("tr", { className: "detail-row", attrs: { id: detailId } });
    var detailCell = el("td", { attrs: { colspan: "8" } });
    detail.appendChild(detailCell);
    detail.hidden = true;
    detailContent(item, detailCell);

    function setOpen(open) {
      detail.hidden = !open;
      toggle.setAttribute("aria-expanded", open ? "true" : "false");
      row.classList.toggle("is-open", open);
    }
    toggle.addEventListener("click", function () { setOpen(detail.hidden); });
    row.addEventListener("click", function (event) {
      if (event.target.closest && event.target.closest("a, button")) { return; }
      setOpen(detail.hidden);
    });
    return { row: row, detail: detail };
  }

  function renderBoard(items) {
    var body = $("board-body");
    clearNode(body);
    var reveal = state.revealNext;
    state.revealNext = false;
    $("board-wrap").hidden = items.length === 0;
    $("board-empty").hidden = items.length > 0;
    $("board-empty-text").textContent = filtersActive()
      ? "No offers match these filters. Clear a filter to see more."
      : "No matches yet. Fill in your destination, then run a search.";
    items.forEach(function (item, index) {
      var pair = boardRows(item, reveal && index < REVEAL_COUNT, index);
      body.appendChild(pair.row);
      body.appendChild(pair.detail);
    });
  }

  function loadBoard() {
    return api("GET", "/api/opportunities?" + filterQuery()).then(function (data) {
      renderBoard(data.items);
      var text = data.matches === data.shown
        ? plural(data.matches, "offer")
        : "Showing " + data.shown + " of " + plural(data.matches, "offer");
      $("results-count").textContent = text;
    }).catch(failInto($("find-msg")));
  }

  function loadDeadlines() {
    return api("GET", "/api/opportunities?hide_blocked=1&limit=1000").then(function (data) {
      renderDepartures(data.items);
      var open = data.items.filter(isOpenMatch).length;
      setRail("find", data.items.length === 0 ? "Not searched yet" : (open ? plural(open, "match") + " to review" : "Nothing to review"));
    }).catch(failInto($("find-msg")));
  }

  loaders.find = function () { return Promise.all([loadDeadlines(), loadBoard()]); };

  function setStatus(uid, status, doneText) {
    return api("POST", "/api/opportunities/status", { uid: uid, status: status }).then(function () {
      toast(doneText);
      return Promise.all([loadDeadlines(), loadBoard(), loadApplications()]);
    }).catch(failInto($("find-msg")));
  }

  function gmailDraft(item) {
    api("POST", "/api/opportunities/gmail-draft", { uid: item.uid }).then(function (data) {
      toast("Gmail draft saved");
      say($("find-msg"), data.message, "ok");
    }).catch(failInto($("find-msg")));
  }

  function prepareApplication(item, trigger) {
    api("POST", "/api/opportunities/draft", { uid: item.uid }).then(function (draft) {
      openDraft(draft, item, trigger);
    }).catch(failInto($("find-msg")));
  }

  function openDialog(dialog) {
    if (typeof dialog.showModal === "function") {
      if (!dialog.open) { dialog.showModal(); }
    } else {
      dialog.setAttribute("open", "");
    }
  }

  function openDraft(draft, item, trigger) {
    state.lastFocus = trigger || null;
    $("draft-org").textContent = item.org ? "For " + item.org + "." : "";
    $("draft-to").textContent = draft.to
      ? "Send it to: " + draft.to
      : "This offer does not print an email address. Apply through the official page.";
    setInputValue("draft-subject", draft.subject);
    setInputValue("draft-body", draft.body);
    $("draft-attach").textContent = draft.attachments.length
      ? "Attached: " + draft.attachments.join(", ") + "."
      : "No attachments.";
    var list = $("draft-warnings");
    clearNode(list);
    draft.warnings.forEach(function (w) { list.appendChild(el("li", { text: w })); });
    var link = $("draft-apply");
    var href = safeUrl(draft.apply_url || item.url);
    if (href) {
      link.setAttribute("href", href);
      link.hidden = false;
    } else {
      link.removeAttribute("href");
      link.hidden = true;
    }
    openDialog($("draft-dialog"));
  }

  function setBusy(busy) {
    $("search-now").disabled = busy;
  }

  function renderProgress(p) {
    var running = p.state === "running";
    $("search-progress").hidden = p.state === "idle";
    var bar = $("search-bar");
    if (p.total > 0) {
      bar.max = p.total;
      bar.value = Math.min(p.done, p.total);
    } else {
      bar.removeAttribute("value");
    }
    var text = "";
    if (running) {
      text = p.current
        ? "Searching " + p.current + ". " + p.done + " of " + p.total + " sources done."
        : "Starting the search.";
    } else if (p.state === "error") {
      text = "The search stopped. " + p.error;
    } else if (p.state === "done") {
      text = p.message || summarize(p.results);
    }
    $("search-text").textContent = text;
    var list = $("search-results");
    clearNode(list);
    p.results.forEach(function (r) { list.appendChild(el("li", { text: sourceLine(r) })); });
  }

  function sourceLine(r) {
    if (r.error) { return r.name + ": failed. " + r.error; }
    var line = r.name + ": " + plural(r.total, "offer") + ", " + r.new + " new, " + r.blocked + " blocked";
    return r.skipped ? line + ", " + r.skipped + " skipped" : line;
  }

  function summarize(results) {
    var total = 0, fresh = 0, failed = 0;
    results.forEach(function (r) {
      total += r.total;
      fresh += r.new;
      if (r.error) { failed += 1; }
    });
    var text = "Search finished. " + plural(total, "offer") + ", " + fresh + " new";
    return failed ? text + ", and " + plural(failed, "source") + " failed." : text + ".";
  }

  function stopPolling() {
    if (state.pollTimer) {
      clearInterval(state.pollTimer);
      state.pollTimer = null;
    }
  }

  function pollProgress() {
    return api("GET", "/api/search/progress").then(function (p) {
      renderProgress(p);
      if (p.state !== "running") {
        stopPolling();
        setBusy(false);
        if (p.state === "done") {
          state.revealNext = true;
          toast("Search finished");
        }
        if (p.state === "error") { say($("find-msg"), "The search stopped. " + p.error, "error"); }
        return loadDeadlines().then(loadBoard);
      }
      return null;
    }).catch(function (err) {
      stopPolling();
      setBusy(false);
      failInto($("find-msg"))(err);
    });
  }

  function startSearch() {
    say($("find-msg"), "", "");
    setBusy(true);
    api("POST", "/api/search", {}).then(function (p) {
      renderProgress(p);
      stopPolling();
      state.pollTimer = setInterval(pollProgress, POLL_MS);
      return pollProgress();
    }).catch(function (err) {
      setBusy(false);
      failInto($("find-msg"))(err);
    });
  }

  // ---- applications ----------------------------------------------------------------------------
  function renderFigures(counts) {
    var list = $("app-figures");
    clearNode(list);
    meta.statuses.forEach(function (status) {
      list.appendChild(el("li", { className: "figure" }, [
        el("span", { className: "figure-num", text: String(counts[status] || 0) }),
        el("span", { className: "figure-label", text: STATUS_LABEL[status] || status })
      ]));
    });
  }

  function eventText(ev) {
    var label = EVENT_LABEL[ev.event] || ev.event;
    var detail = (ev.detail || "").replace(" -> ", " to ");
    return formatWhen(ev.ts) + ". " + label + (detail ? ": " + detail : "");
  }

  function applicationItem(item) {
    var children = [
      el("h4", {}, [titleNode(item)]),
      el("p", { className: "meta hint", text: [item.org, "score " + item.score, "found " + formatWhen(item.first_seen)].filter(Boolean).join(", ") })
    ];
    if (item.note) { children.push(el("p", { className: "note", text: "Note: " + item.note })); }
    if (item.events && item.events.length) {
      children.push(el("details", { className: "history" }, [
        el("summary", { text: "History (" + item.events.length + ")" }),
        el("ol", {}, item.events.map(function (ev) { return el("li", { text: eventText(ev) }); }))
      ]));
    }
    return el("li", { className: "app-item" }, children);
  }

  function renderGroups(groups) {
    var root = $("app-groups");
    clearNode(root);
    groups.forEach(function (group) {
      var section = el("section", { className: "app-group" }, [
        el("h3", { text: (STATUS_LABEL[group.status] || group.status) + " (" + group.items.length + ")" }),
        el("ul", { className: "app-list" }, group.items.map(applicationItem))
      ]);
      root.appendChild(section);
    });
  }

  function loadApplications() {
    return api("GET", "/api/applications").then(function (data) {
      renderFigures(data.counts);
      renderGroups(data.groups);
      $("app-empty").hidden = data.groups.length > 0;
      var sent = (data.counts.applied || 0) + (data.counts.interview || 0) + (data.counts.offer || 0);
      setRail("applications", sent ? plural(sent, "application") : (data.groups.length ? "Shortlisted or closed" : "Nothing yet"));
    }).catch(failInto($("app-msg")));
  }

  loaders.applications = function () { return loadApplications(); };

  // ---- schedule --------------------------------------------------------------------------------
  function loadSchedule() {
    return api("GET", "/api/schedule").then(function (s) {
      $("sched-state").textContent = s.installed
        ? "A daily run is installed. It runs every day at " + s.time + "."
        : "No daily run is installed yet. Pick a time, then press Install daily run.";
      setInputValue("sched-time", s.time);
      $("sched-preview").textContent = s.preview || "";
      setRail("schedule", s.installed ? "Runs daily at " + s.time : "Not installed");
    }).catch(failInto($("sched-msg")));
  }

  function installSchedule() {
    say($("sched-msg"), "", "");
    api("POST", "/api/schedule/install", { time: inputValue("sched-time") }).then(function (data) {
      toast("Installed");
      say($("sched-msg"), data.message, "ok");
      return loadSchedule();
    }).catch(failInto($("sched-msg")));
  }

  function removeSchedule() {
    if (!window.confirm("Remove the daily run?")) { return; }
    say($("sched-msg"), "", "");
    api("POST", "/api/schedule/remove", {}).then(function (data) {
      toast("Removed");
      say($("sched-msg"), data.message, "ok");
      return loadSchedule();
    }).catch(failInto($("sched-msg")));
  }

  loaders.schedule = function () { return loadSchedule(); };

  // ---- wiring ----------------------------------------------------------------------------------
  function bindEvents() {
    document.querySelectorAll("a[data-page]").forEach(function (link) {
      link.addEventListener("click", function (event) {
        event.preventDefault();
        openPage(link.getAttribute("data-page"));
        $("main").focus();
      });
    });
    window.addEventListener("hashchange", function () { openPage(pageFromHash()); });

    $("profile-form").addEventListener("submit", saveProfile);
    $("lang-add").addEventListener("click", function () { addLanguageRow("", ""); });
    $("cv-upload").addEventListener("click", uploadCv);
    $("identity-form").addEventListener("submit", saveIdentity);
    ["passport_number", "passport_expiry", "cin"].forEach(function (key) {
      $("id-copy-" + key).addEventListener("click", function () { copyIdentity(key); });
    });

    $("goals-form").addEventListener("submit", saveDestination);
    document.querySelectorAll('input[name="goal"]').forEach(function (radio) {
      radio.addEventListener("change", updateEmployment);
    });

    $("search-now").addEventListener("click", startSearch);
    $("filters").addEventListener("submit", function (event) { event.preventDefault(); });
    $("flt-score").addEventListener("input", function () { $("flt-score-out").textContent = inputValue("flt-score"); });
    ["flt-score", "flt-kind", "flt-status", "flt-hide-blocked", "flt-new"].forEach(function (id) {
      $(id).addEventListener("change", function () { loadBoard(); });
    });
    $("flt-text").addEventListener("input", function () {
      clearTimeout(state.debounceTimer);
      state.debounceTimer = setTimeout(loadBoard, 300);
    });

    $("sched-install").addEventListener("click", installSchedule);
    $("sched-remove").addEventListener("click", removeSchedule);

    var dialog = $("draft-dialog");
    $("copy-subject").addEventListener("click", function () {
      copyText(inputValue("draft-subject")).then(function () { toast("Copied"); }).catch(function (err) { toast(err.message); });
    });
    $("copy-body").addEventListener("click", function () {
      copyText(inputValue("draft-body")).then(function () { toast("Copied"); }).catch(function (err) { toast(err.message); });
    });
    $("draft-close").addEventListener("click", function () { dialog.close(); });
    dialog.addEventListener("close", function () {
      if (state.lastFocus && document.body.contains(state.lastFocus)) { state.lastFocus.focus(); }
    });
  }

  function init() {
    state.chips.skills = makeChips("skills", { max: 60, maxLength: 40 });
    state.chips.locations = makeChips("loc", { max: 30, maxLength: 60 });
    state.chips.include = makeChips("kw-include", { max: 60, maxLength: 60 });
    state.chips.exclude = makeChips("kw-exclude", { max: 60, maxLength: 60 });
    bindEvents();
    showPage(pageFromHash());
    api("GET", "/api/meta").then(function (data) {
      meta.statuses = data.statuses || [];
      meta.kinds = data.kinds || [];
      meta.languageLevels = data.language_levels || [];
      meta.locationSuggestions = data.location_suggestions || [];
      meta.gmailEnabled = !!data.gmail_enabled;
      if (data.config_error) { say($("global-msg"), data.config_error, "error"); }
      buildFilterOptions();
      renderSuggestions();
      loaders.profile();
      loaders.goals();
      loaders.find();
      loaders.applications();
      loaders.schedule();
    }).catch(function (err) {
      say($("global-msg"), err.message, "error");
    });
  }

  init();
})();
