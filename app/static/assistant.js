/* Progressive enhancement for the assistant chat box.
   Without this file the box works as plain HTML forms; with it, asking a
   question stays on the current page without a reload. */
(function () {
  "use strict";

  var TIMEOUT_MS = 60000;
  var MAX_QUESTION = 500;
  var MAX_MESSAGES = 10;

  var box = document.querySelector("details.assistant");
  var messages = document.getElementById("assistant-messages");
  var form = document.querySelector("form.assistant-form");
  if (!box || !messages || !form) {
    return;
  }

  var input = form.querySelector('input[name="question"]');
  var button = form.querySelector('button[type="submit"]');
  var busy = false;

  function scrollBottom() {
    messages.scrollTop = messages.scrollHeight;
  }

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) {
      node.className = className;
    }
    if (text !== undefined && text !== null) {
      node.textContent = String(text);
    }
    return node;
  }

  function renderUser(text) {
    var p = el("p", "assistant-msg assistant-user");
    p.appendChild(el("span", "assistant-who", "You"));
    p.appendChild(document.createTextNode(text || ""));
    return p;
  }

  function renderBot(msg, extraClass) {
    var cls = "assistant-msg assistant-bot" + (extraClass ? " " + extraClass : "");
    var div = el("div", cls);
    div.appendChild(el("span", "assistant-who", "AI"));
    div.appendChild(document.createTextNode(msg.text || ""));

    if (msg.sql) {
      var details = el("details", "assistant-sql");
      details.appendChild(el("summary", null, "SQL and table"));
      details.appendChild(el("pre", null, msg.sql));

      if (msg.params && typeof msg.params === "object" && !Array.isArray(msg.params)) {
        var keys = Object.keys(msg.params);
        if (keys.length > 0) {
          var parts = keys.map(function (k) {
            return k + " = " + String(msg.params[k]);
          });
          details.appendChild(el("p", "assistant-meta", "Parameters: " + parts.join(", ")));
        }
      }

      if (Array.isArray(msg.columns) && msg.columns.length > 0 && Array.isArray(msg.rows) && msg.rows.length > 0) {
        var wrap = el("div", "assistant-table");
        var table = el("table");
        var thead = el("thead");
        var headRow = el("tr");
        msg.columns.forEach(function (col) {
          headRow.appendChild(el("th", null, col));
        });
        thead.appendChild(headRow);
        table.appendChild(thead);

        var tbody = el("tbody");
        msg.rows.forEach(function (row) {
          var tr = el("tr");
          row.forEach(function (cell) {
            tr.appendChild(el("td", null, cell === null || cell === undefined ? "" : cell));
          });
          tbody.appendChild(tr);
        });
        table.appendChild(tbody);
        wrap.appendChild(table);
        details.appendChild(wrap);
      }

      if (msg.attempts !== null && msg.attempts !== undefined) {
        var meta = "Attempts: " + msg.attempts;
        if (msg.seconds !== null && msg.seconds !== undefined) {
          meta += " \u00b7 " + msg.seconds + " s";
        }
        details.appendChild(el("p", "assistant-meta", meta));
      }

      div.appendChild(details);
    }

    return div;
  }

  function trimHistory() {
    var nodes = messages.querySelectorAll(".assistant-msg");
    for (var i = 0; i < nodes.length - MAX_MESSAGES; i += 1) {
      nodes[i].remove();
    }
  }

  function removeEmptyNotice() {
    var empty = messages.querySelector(".assistant-empty");
    if (empty) {
      empty.remove();
    }
  }

  if (box.open) {
    scrollBottom();
  }
  box.addEventListener("toggle", function () {
    if (box.open) {
      scrollBottom();
      if (input) {
        input.focus();
      }
    }
  });

  form.addEventListener("submit", function (event) {
    event.preventDefault();
    if (busy || !input) {
      return;
    }

    var raw = input.value.trim();
    var body = new URLSearchParams(new FormData(form));
    var shown = raw.length <= MAX_QUESTION ? raw : raw.slice(0, MAX_QUESTION) + "\u2026";

    busy = true;
    input.value = "";
    if (button) {
      button.disabled = true;
    }
    removeEmptyNotice();

    var tempUser = renderUser(shown);
    var thinking = renderBot({ text: "Thinking\u2026" }, "assistant-pending");
    messages.appendChild(tempUser);
    messages.appendChild(thinking);
    scrollBottom();

    var controller = new AbortController();
    var timer = window.setTimeout(function () {
      controller.abort();
    }, TIMEOUT_MS);

    fetch(form.action, {
      method: "POST",
      headers: { Accept: "application/json" },
      body: body,
      signal: controller.signal,
      credentials: "same-origin"
    })
      .then(function (res) {
        var contentType = res.headers.get("content-type") || "";
        if (!res.ok || contentType.indexOf("application/json") === -1) {
          if (res.url && res.url.indexOf("/login") !== -1) {
            throw new Error("SESSION_EXPIRED");
          }
          throw new Error("HTTP_" + res.status);
        }
        return res.json();
      })
      .then(function (data) {
        tempUser.remove();
        thinking.remove();
        if (data && data.user) {
          messages.appendChild(renderUser(data.user.text));
        }
        if (data && data.bot) {
          messages.appendChild(renderBot(data.bot));
        } else {
          messages.appendChild(renderBot({ text: "The assistant is not available right now." }));
        }
        trimHistory();
      })
      .catch(function (err) {
        thinking.remove();
        var text = "The assistant is not available right now.";
        if (err && err.name === "AbortError") {
          text = "The request took too long. Please try again.";
        } else if (err && err.message === "SESSION_EXPIRED") {
          text = "Your session expired. Please reload the page.";
        }
        messages.appendChild(renderBot({ text: text }));
        trimHistory();
      })
      .finally(function () {
        window.clearTimeout(timer);
        busy = false;
        if (button) {
          button.disabled = false;
        }
        scrollBottom();
        input.focus();
      });
  });
})();
