/* QQplay: the page a school shows in its frame to transmit a live from the browser
 * (apps/live/views.py, transmit). The school's script signs the person in with a
 * token (qqplay:token); the page trades it for a session, kept in memory only:
 * never in storage, never in the address. cast.js does the camera, the microphone
 * and the screen, and sends the session in the Authorization header, since a
 * frame has no cookie.
 *
 * The right to transmit lasts as long as the token that gave it, so the page asks
 * the school for a new one a minute before that one runs out. Ending the live is
 * confirmed on the page, and the page says where it stands in words (aria-live):
 * "Ready", "On air", "Ended".
 */
(function () {
  "use strict";

  var root = document.querySelector("[data-transmit]");
  if (!root) return;

  var texts = {};
  try {
    var node = document.getElementById("transmit-texts");
    texts = JSON.parse(node ? node.textContent : "{}") || {};
  } catch (e) { texts = {}; }
  var gettext = window.gettext || function (text) { return text; };
  var framed = window.parent !== window;
  var sessionUrl = root.getAttribute("data-session-url");
  var stateUrl = root.getAttribute("data-state-url");
  var endUrl = root.getAttribute("data-end-url");
  var session = "";
  var ended = false;
  var failed = false;
  var askedAgain = false;
  var renewal = 0;
  var polling = 0;
  var cast = null;

  var state = root.querySelector("[data-transmit-state]");
  var endOpen = root.querySelector("[data-transmit-end-open]");
  var endBox = root.querySelector("[data-transmit-confirm]");
  var endQuestion = root.querySelector("[data-transmit-confirm-text]");
  var endConfirm = root.querySelector("[data-transmit-end-confirm]");
  var endCancel = root.querySelector("[data-transmit-end-cancel]");
  var heading = root.querySelector("[data-transmit-heading]");

  function tellParent(message) {
    // Never anything secret: the message only says what the page is waiting for.
    if (framed) window.parent.postMessage(message, "*");
  }

  function show(text, kind) {
    state.textContent = text || "";
    state.className = "transmit-state" + (kind ? " is-" + kind : "");
  }

  function setSession(value) {
    session = value || "";
    cast.root.__castSession = session;
    if (cast.startBtn) cast.startBtn.disabled = !session || ended;
  }

  function sessionHeaders() {
    return { Accept: "application/json", Authorization: "Bearer " + session };
  }

  /* The expiry of a token, in milliseconds. The page only reads it to know when to
     ask again; the server checks the signature. */
  function tokenExpiry(token) {
    try {
      var part = String(token).split(".")[1].replace(/-/g, "+").replace(/_/g, "/");
      while (part.length % 4) part += "=";
      return Number(JSON.parse(window.atob(part)).exp) * 1000 || 0;
    } catch (e) {
      return 0;
    }
  }

  function askForToken() {
    tellParent({ type: "qqplay:token-needed" });
  }

  function scheduleRenewal(token) {
    window.clearTimeout(renewal);
    var expires = tokenExpiry(token);
    if (!expires) return;
    renewal = window.setTimeout(askForToken, Math.max(0, expires - Date.now() - 60000));
  }

  function signIn(token, origin) {
    show(texts.signingIn, "");
    fetch(sessionUrl, {
      method: "POST",
      credentials: "omit",
      headers: { Accept: "application/json", "Content-Type": "application/json" },
      body: JSON.stringify({ token: token, origin: origin, direct: false }),
    }).then(function (response) {
      return response.json().catch(function () { return {}; }).then(function (payload) {
        if (!response.ok) {
          var error = new Error(payload.detail || texts.failed);
          error.code = payload.code || "network";
          throw error;
        }
        return payload;
      });
    }).then(function (payload) {
      failed = false;
      askedAgain = false;
      setSession(payload.session);
      scheduleRenewal(token);
      if (!cast.streaming) show(texts.ready, "ready");
      poll();
    }).catch(function (error) {
      // A connection that blinked, or a class arriving at once, does not end a
      // session that is still good (a renewal may come in during a stream).
      var refused = error.code && error.code !== "rate";
      if (refused) setSession("");
      show(error.message, "error");
      tellParent({ type: "qqplay:error", message: error.message, code: error.code || "network" });
      // A token the school gave that is refused: asked for again once, not in a loop.
      if (error.code === "token" && !askedAgain) {
        askedAgain = true;
        askForToken();
      }
    });
  }

  /* Whether the live is still going: the page learns of an end from its own
     state, so a live ended from the studio shows as ended here too. */
  function poll() {
    window.clearTimeout(polling);
    if (!session || ended) return;
    fetch(stateUrl, { credentials: "omit", headers: sessionHeaders() }).then(function (response) {
      if (response.status === 401 || response.headers.get("X-QQplay-Session") === "expired") {
        expired();
        return null;
      }
      return response.ok ? response.json() : null;
    }).then(function (live) {
      if (live && live.status === "ended") markEnded();
      else if (session && !ended) polling = window.setTimeout(poll, 10000);
    }, function () {
      if (session && !ended) polling = window.setTimeout(poll, 10000);
    });
  }

  /* The session ended (its secret was replaced, or the person was blocked, or it
     simply ran out): the page asks the school for a new token. */
  function expired() {
    setSession("");
    show(texts.signInAgain, "error");
    askForToken();
  }

  function markEnded() {
    if (ended) return;
    ended = true;
    window.clearTimeout(renewal);
    window.clearTimeout(polling);
    if (cast.streaming) cast.stop(texts.ended, "");
    show(texts.ended, "ended");
    cast.startBtn.disabled = true;
    openConfirm(false);
    endOpen.hidden = true;
    if (heading) heading.focus();
  }

  function openConfirm(open) {
    endBox.hidden = !open;
    endOpen.hidden = open;
    if (open) endQuestion.focus();
    else if (!ended) endOpen.focus();
  }

  function endLive() {
    endConfirm.disabled = true;
    endCancel.disabled = true;
    // The stream from this browser stops first, so its last chunks do not reach
    // a live that is already over (and do not show as an error to whoever ended it).
    var stopping = cast.streaming ? cast.stop() : Promise.resolve();
    stopping.then(function () {
      return fetch(endUrl, { method: "POST", credentials: "omit", headers: sessionHeaders() });
    }).then(function (response) {
      return response.json().catch(function () { return {}; }).then(function (payload) {
        return { status: response.status, payload: payload };
      });
    }).then(function (result) {
      if (result.status === 200 || result.status === 409) {
        // 409: it had already ended; the page shows the same as after its own end.
        markEnded();
        return;
      }
      if (result.status === 401) return expired();
      show(result.payload.detail || texts.failed, "error");
      openConfirm(true);
    }, function () {
      show(texts.failed, "error");
      openConfirm(true);
    }).then(function () {
      endConfirm.disabled = false;
      endCancel.disabled = false;
    });
  }

  function init() {
    cast = root.querySelector("[data-cast]").__caster;
    if (!cast) return;
    if (!framed) {
      show(texts.notFramed, "error");
      cast.startBtn.disabled = true;
      endOpen.hidden = true;
      return;
    }
    cast.startBtn.disabled = true;
    show(texts.waiting, "");
    tellParent({ type: "qqplay:ready" });
    window.addEventListener("message", function (event) {
      if (event.source !== window.parent || !event.data) return;
      if (event.data.type === "qqplay:token" && !ended) {
        signIn(String(event.data.token || ""), event.origin);
      }
    });

    // The caster announces on its own root (cast.js, announce): the events do not bubble up.
    cast.root.addEventListener("cast:streaming", function (event) {
      if (ended) return;
      if (event.detail.on) {
        failed = false;
        show(texts.onAir, "live");
      } else if (session && !failed) {
        show(texts.ready, "ready");
      }
    });
    cast.root.addEventListener("cast:failed", function (event) {
      var status = event.detail.status;
      if (status === 401) {
        failed = true;
        expired();
      } else if (status === 403) {
        failed = true;
        show(texts.forbidden, "error");
      }
    });

    endOpen.addEventListener("click", function () { openConfirm(true); });
    endCancel.addEventListener("click", function () { openConfirm(false); });
    endConfirm.addEventListener("click", endLive);
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
