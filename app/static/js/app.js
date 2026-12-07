/* Claims Tracker - progressive enhancement.
 *
 * Nothing here is required for the app to work. Every feature is layered on
 * top of markup that already functions: the status filter is a set of real
 * links, the status changes are real form posts, and the table is a real
 * table. With JavaScript switched off the page loses search, sorting and the
 * theme toggle, and keeps everything else.
 *
 * No framework and no build step, deliberately. The whole file is served as
 * one static asset by the same container that serves the pages.
 */
(function () {
  "use strict";

  /* ------------------------------------------------------------- helpers */

  var $ = function (sel, root) {
    return (root || document).querySelector(sel);
  };
  var $$ = function (sel, root) {
    return Array.prototype.slice.call((root || document).querySelectorAll(sel));
  };

  // Reveal controls that only make sense with this file loaded.
  $$(".js-only").forEach(function (el) {
    el.classList.remove("js-only");
  });

  /* --------------------------------------------------------------- theme */

  // The stylesheet reads [data-theme] off <html>. Stored so the choice
  // survives a reload; absent, the OS setting wins.
  var THEME_KEY = "claims-theme";

  function store(key, value) {
    try {
      if (value === null) {
        window.localStorage.removeItem(key);
      } else {
        window.localStorage.setItem(key, value);
      }
    } catch (err) {
      /* Private browsing can refuse storage. The toggle still works for
         this page view, it just will not be remembered. */
    }
  }

  function readStore(key) {
    try {
      return window.localStorage.getItem(key);
    } catch (err) {
      return null;
    }
  }

  function applyTheme(theme) {
    if (theme === "light" || theme === "dark") {
      document.documentElement.setAttribute("data-theme", theme);
    } else {
      document.documentElement.removeAttribute("data-theme");
    }
    var button = $("[data-theme-toggle]");
    if (!button) return;
    var effective = theme || osTheme();
    button.setAttribute(
      "aria-label",
      "Switch to " + (effective === "dark" ? "light" : "dark") + " theme"
    );
    $$("[data-theme-icon]", button).forEach(function (icon) {
      icon.hidden = icon.getAttribute("data-theme-icon") !== effective;
    });
  }

  function osTheme() {
    return window.matchMedia &&
      window.matchMedia("(prefers-color-scheme: dark)").matches
      ? "dark"
      : "light";
  }

  var toggle = $("[data-theme-toggle]");
  if (toggle) {
    toggle.addEventListener("click", function () {
      // Flip away from whatever is on screen now, then remember it.
      var next = (document.documentElement.getAttribute("data-theme") ||
        osTheme()) === "dark"
        ? "light"
        : "dark";
      store(THEME_KEY, next);
      applyTheme(next);
    });
  }
  applyTheme(readStore(THEME_KEY));

  /* -------------------------------------------------------------- search */

  var table = $("[data-claims-table]");

  if (table) {
    var tbody = $("tbody", table);
    var rows = $$("tbody tr", table);
    var search = $("[data-search]");
    var countOut = $("[data-result-count]");
    var noMatches = $("[data-no-matches]");
    var total = rows.length;

    // Built once rather than read from the DOM on every keystroke.
    var haystacks = rows.map(function (row) {
      return (row.getAttribute("data-search-text") || row.textContent)
        .toLowerCase()
        .replace(/\s+/g, " ");
    });

    function describe(shown) {
      if (!countOut) return;
      countOut.textContent =
        shown === total
          ? total + (total === 1 ? " claim" : " claims")
          : shown + " of " + total + " shown";
    }

    function filter(term) {
      var needle = term.trim().toLowerCase();
      var shown = 0;
      for (var i = 0; i < rows.length; i++) {
        var hit = !needle || haystacks[i].indexOf(needle) !== -1;
        rows[i].hidden = !hit;
        if (hit) shown++;
      }
      if (noMatches) noMatches.hidden = shown !== 0;
      describe(shown);
    }

    if (search) {
      // Rows are hidden with the `hidden` attribute, so no layout is thrown
      // away and nothing needs re-fetching. A few hundred rows filter inside
      // one frame; past that this would move to the server.
      search.addEventListener("input", function () {
        filter(search.value);
      });

      search.addEventListener("keydown", function (event) {
        if (event.key === "Escape" && search.value !== "") {
          search.value = "";
          filter("");
        }
      });

      // Press "/" anywhere to jump into the box, unless already typing.
      document.addEventListener("keydown", function (event) {
        var tag = (event.target.tagName || "").toLowerCase();
        if (event.key === "/" && tag !== "input" && tag !== "textarea") {
          event.preventDefault();
          search.focus();
          search.select();
        }
      });
    }

    describe(total);

    /* ---------------------------------------------------------- sorting */

    // Rows carry machine-readable values in data-sort-* attributes, so the
    // comparison never has to parse "1,250.00" or a formatted date back out
    // of the rendered text.
    var sortState = { key: null, dir: 1 };

    function cellValue(row, key) {
      var cell = $('[data-sort-key="' + key + '"]', row);
      if (!cell) return "";
      var raw = cell.getAttribute("data-sort-value");
      return raw === null ? cell.textContent.trim() : raw;
    }

    function sortBy(key, numeric) {
      sortState.dir = sortState.key === key ? -sortState.dir : 1;
      sortState.key = key;

      var ordered = rows.slice().sort(function (a, b) {
        var av = cellValue(a, key);
        var bv = cellValue(b, key);
        var cmp;
        if (numeric) {
          cmp = parseFloat(av || 0) - parseFloat(bv || 0);
        } else {
          cmp = av.localeCompare(bv, undefined, { sensitivity: "base" });
        }
        return cmp * sortState.dir;
      });

      // One reflow for the whole reorder instead of one per row.
      var frag = document.createDocumentFragment();
      ordered.forEach(function (row) {
        frag.appendChild(row);
      });
      tbody.appendChild(frag);

      $$("th[data-sort-col]", table).forEach(function (th) {
        var active = th.getAttribute("data-sort-col") === key;
        if (active) {
          th.setAttribute("aria-sort", sortState.dir === 1 ? "ascending" : "descending");
        } else {
          th.removeAttribute("aria-sort");
        }
        var arrow = $(".arrow", th);
        if (arrow) {
          arrow.textContent = active ? (sortState.dir === 1 ? "▲" : "▼") : "▴";
        }
      });
    }

    // Headers are plain text in the HTML and become buttons here, so a
    // no-JavaScript page never shows a control that cannot be clicked.
    $$("th[data-sort-col]", table).forEach(function (th) {
      var key = th.getAttribute("data-sort-col");
      var numeric = th.hasAttribute("data-sort-numeric");
      var text = th.textContent.trim();

      th.textContent = "";
      th.classList.add("sortable");

      var button = document.createElement("button");
      button.type = "button";
      button.innerHTML =
        '<span></span><span class="arrow" aria-hidden="true">▴</span>';
      $("span", button).textContent = text;
      button.addEventListener("click", function () {
        sortBy(key, numeric);
      });
      th.appendChild(button);
    });
  }

  /* ------------------------------------------------- status change posts */

  // A status change is a real POST. The only thing added here is stopping the
  // same button being pressed twice while the request is in flight, which
  // would otherwise send a second POST that the server has to reject.
  $$("form[data-move]").forEach(function (form) {
    form.addEventListener("submit", function () {
      var row = form.closest("tr");
      $$("button", row || form).forEach(function (button) {
        button.disabled = true;
      });
      var pressed = $("button", form);
      if (pressed) pressed.textContent = "…";
    });
  });

  /* ----------------------------------------------------- new claim form */

  var form = $("[data-claim-form]");

  if (form) {
    var amount = $('input[name="amount_kes"]', form);

    // Mirrors the server's rules in app.py. The server stays the authority:
    // this only saves a round trip for an obvious mistake.
    var RULES = {
      facility: { max: 120, label: "Facility" },
      insurer: { max: 80, label: "Insurer" },
      member_number: { max: 30, label: "Member number" },
    };

    function setError(input, message) {
      var field = input.closest(".field");
      var slot = field && $(".field-error", field);
      if (message) {
        input.setAttribute("aria-invalid", "true");
        if (slot) slot.textContent = message;
      } else {
        input.removeAttribute("aria-invalid");
        if (slot) slot.textContent = "";
      }
      return !message;
    }

    function checkText(input) {
      var rule = RULES[input.name];
      var value = input.value.trim();
      if (!value) return setError(input, rule.label + " is required.");
      if (value.length > rule.max) {
        return setError(input, rule.label + " must be " + rule.max + " characters or fewer.");
      }
      return setError(input, "");
    }

    function checkAmount() {
      var value = amount.value.trim().replace(/,/g, "");
      if (!value) return setError(amount, "Amount is required.");
      if (!/^\d*(\.\d*)?$/.test(value)) return setError(amount, "Amount must be a number.");
      var n = parseFloat(value);
      if (!isFinite(n) || n <= 0) return setError(amount, "Amount must be greater than zero.");
      var parts = value.split(".");
      if (parts[1] && parts[1].length > 2) {
        return setError(amount, "Amount can have at most two decimal places.");
      }
      if (n >= 1e10) return setError(amount, "Amount is too large.");
      return setError(amount, "");
    }

    Object.keys(RULES).forEach(function (name) {
      var input = $('input[name="' + name + '"]', form);
      if (!input) return;
      // Validate on the way out of a field, not on every keystroke: telling
      // someone a value is wrong while they are still typing it is noise.
      input.addEventListener("blur", function () {
        checkText(input);
      });
      input.addEventListener("input", function () {
        if (input.getAttribute("aria-invalid") === "true") checkText(input);
      });
    });

    if (amount) {
      amount.addEventListener("blur", function () {
        if (checkAmount() && amount.value.trim() !== "") {
          // Tidy 1250 into 1250.00 so the figure matches the table.
          var n = parseFloat(amount.value.trim().replace(/,/g, ""));
          if (isFinite(n)) amount.value = n.toFixed(2);
        }
      });
      amount.addEventListener("input", function () {
        if (amount.getAttribute("aria-invalid") === "true") checkAmount();
      });
    }

    form.addEventListener("submit", function (event) {
      var ok = true;
      Object.keys(RULES).forEach(function (name) {
        var input = $('input[name="' + name + '"]', form);
        if (input && !checkText(input)) ok = false;
      });
      if (amount && !checkAmount()) ok = false;

      if (!ok) {
        event.preventDefault();
        var firstBad = $('[aria-invalid="true"]', form);
        if (firstBad) firstBad.focus();
        return;
      }

      // Stops a second submit creating a duplicate claim while the first
      // request is still open.
      var submit = $('button[type="submit"]', form);
      if (submit) {
        submit.disabled = true;
        submit.textContent = "Saving…";
      }
    });
  }
})();
