/* What the person signed in watched of a video in a site's frame.

   While the video plays, this tells the portal every few seconds where the
   player is and which stretch it played since it last spoke; again when the
   person pauses, drags the bar, reaches the end or leaves the page. A jump
   is not a stretch: only what was really played is sent.

   The portal does the counting and decides when the video is completed
   (apps/integrations/progress.py): it takes none of this on trust, and what
   it counts keeps pace with its own clock, at twice the time that passed at
   the most. So stretches that could not be sent (the connection dropped, the
   portal asked to slow down) wait here and go out one by one, each when the
   portal's clock will take it whole: sent in a hurry, all but the first
   would be cut short and the person would lose what they watched.

   What the portal answers goes on to the site's page as messages, which its
   script (/embed/sdk.js) turns into events on the element:

     {type: "qqplay:progress",  video, position, seconds, duration, percent, completed}
     {type: "qqplay:completed", video, seconds, duration, percent, completed_at}

   They are for the page to show: anyone can make a browser say them. What a
   school gives a certificate for is the webhook or the API.

   They go only to the page the person signed in through, when the frame
   knows its origin: the caller's ``tell`` decides where, and embed-comments.js
   sends them to the origin that handed the token (tellHost). Where no origin
   is known, they go to "*", as the frame's other messages always have.

   The video page (embed-comments.js) starts this with QQplayProgress.boot
   once someone is signed in. Nobody signed in: nothing is sent. */
(function () {
  "use strict";

  /* Seconds between two timeupdate events that still are playing, at the
     normal speed: more than that was a jump. */
  var STEP = 2;
  /* A stretch shorter than this is the crumb a drag of the bar leaves. */
  var CRUMB = 0.25;
  /* Stretches kept while they cannot be sent; past it the oldest go. */
  var KEPT = 60;
  /* Milliseconds before trying again after a request that did not get there. */
  var RETRY = 5000;
  var EVENTS = ["playing", "timeupdate", "pause", "ended", "seeking", "seeked", "emptied"];

  function boot(options) {
    var root = options.root;
    var url = root.getAttribute("data-progress-url") || "";
    var uid = root.getAttribute("data-media-uid") || "";
    var every = (Number(root.getAttribute("data-progress-every")) || 10) * 1000;
    var span = Number(root.getAttribute("data-progress-span")) || 30;
    var rate = Number(root.getAttribute("data-progress-rate")) || 2;
    var media = null;      // the element listened to
    var from = null;       // where the stretch being played began...
    var to = null;         // ...and how far it got
    var queue = [];        // stretches played, not yet taken by the portal
    var active = false;    // someone is signed in
    var who = "";          // ...and who: the key the portal gives for them
    var turn = 0;          // goes up when someone else signs in
    var opened = false;    // the portal's clock was started for this visit
    var sending = false;
    var due = 0;           // when the stretch being played is next told
    var holdUntil = 0;     // nothing is sent before this (the portal said so)
    var failures = 0;
    var timer = 0;         // the next stretch, waiting for its moment
    /* Where the portal's clock stands for this person, as far as this page
       can tell: the moment up to which what it sent is paid for. A stretch
       of twenty seconds moves it ten forward (progress.py, paced_until). */
    var paid = 0;
    var duration = 0;      // the video's length as the portal knows it
    var completed = false;

    function clamp(value) {
      value = Math.max(0, Number(value) || 0);
      return duration > 0 ? Math.min(value, duration) : value;
    }

    function round(value) {
      return Math.round(clamp(value) * 100) / 100;
    }

    /* The stretch being played ends here. */
    function close() {
      if (from !== null && to - from >= CRUMB) {
        queue.push([from, to]);
        if (queue.length > KEPT) queue.shift();
      }
      from = to = null;
    }

    function open() {
      if (!media || media.paused || media.seeking || media.ended) return;
      from = to = media.currentTime;
      due = Date.now() + every;
    }

    /* The next stretch to send: the oldest, with the ones that carry on
       from it while one notice can hold them; and how many it is made of. */
    function head() {
      if (!queue.length) return null;
      var piece = [queue[0][0], queue[0][1]];
      var count = 1;
      while (count < queue.length && Math.abs(queue[count][0] - piece[1]) < 0.05 && queue[count][1] - piece[0] <= span) {
        piece[1] = queue[count][1];
        count += 1;
      }
      return { piece: piece, count: count };
    }

    /* Milliseconds until the portal's clock takes this stretch whole. In
       step with the playing it is none; after a gap, the stretches kept go
       out as far apart as they are long, halved. */
    function wait(piece) {
      var now = Date.now();
      var held = Math.max(0, holdUntil - now);
      if (!piece) return held;
      var base = Math.max(paid, now - span / rate * 1000);
      return Math.max(held, base + (piece[1] - piece[0]) / rate * 1000 - now, 0);
    }

    function show(state) {
      if (!state || typeof state.seconds !== "number") return;
      // The furthest point played in this lesson, for a player kept from passing it (see player.js).
      if (options.onState) options.onState(state);
      duration = Number(state.duration) || duration;
      // Where these go is the caller's to say (options.tell): the page that
      // signed the person in, when it is known (embed-comments.js, tellHost).
      options.tell({
        type: "qqplay:progress",
        video: uid,
        position: state.position,
        seconds: state.seconds,
        duration: state.duration,
        percent: state.percent,
        completed: !!state.completed,
      });
      if (state.completed && !completed) {
        completed = true;
        options.tell({
          type: "qqplay:completed",
          video: uid,
          seconds: state.seconds,
          duration: state.duration,
          percent: state.percent,
          completed_at: state.completed_at || null,
        });
      }
    }

    /* One notice: where the player is and, with ``next``, the stretch.
       ``leaving``: the page is going away, so nothing waits for the answer. */
    function post(next, leaving) {
      var piece = next ? next.piece : null;
      if (next) queue.splice(0, next.count);
      var body = { position: round(media.currentTime) };
      if (piece) {
        body.from = round(piece[0]);
        body.to = round(piece[1]);
      }
      var now = Date.now();
      var before = paid;
      var mine = turn;
      if (!opened) paid = now; // the portal's clock for this visit starts here
      if (piece) paid = Math.max(paid, now - span / rate * 1000) + (piece[1] - piece[0]) / rate * 1000;
      opened = true;
      if (!leaving) sending = true;
      due = now + every;
      var kept = false;
      fetch(url, {
        method: "POST",
        credentials: "omit",
        // Every notice outlives the page: one on its way when the tab closes
        // still gets there.
        keepalive: true,
        headers: options.headers(true),
        body: JSON.stringify(body),
      })
        .then(function (response) {
          // Someone else signed in meanwhile: this was the one before's, and
          // nothing of it is the new person's to keep, show or send again.
          if (mine !== turn) return null;
          if (options.onResponse) options.onResponse(response);
          if (response.status === 429 || response.status >= 500) {
            // Too many notices, or the portal stumbled: keep the stretch
            // and say it when the portal says it may be said.
            kept = true;
            holdUntil = Date.now() + (Number(response.headers.get("Retry-After")) || 10) * 1000;
            return null;
          }
          if (response.status === 403 || response.status === 404) {
            // Not signed in any more: the stretch waits for them to be back.
            kept = true;
            active = false;
            return null;
          }
          if (response.status === 409) {
            // Nothing here to count.
            active = false;
            queue = [];
            return null;
          }
          failures = 0;
          // A stretch the portal refuses (400) would be refused again.
          return response.ok ? response.json() : null;
        })
        .then(show)
        .catch(function () {
          if (mine !== turn) return;
          // The connection blinked: try again in a while, not at once.
          kept = true;
          failures += 1;
          holdUntil = Date.now() + Math.min(60000, RETRY * failures);
        })
        .then(function () {
          if (!leaving) sending = false;
          if (mine !== turn) {
            pump();
            return;
          }
          if (kept) {
            // Not taken: it is first in line again, and was not paid for.
            if (piece) queue.unshift(piece);
            else opened = false;
            paid = before;
          }
          pump();
        });
    }

    /* Send what waits: now if the portal will take it whole, or when it
       will. One request at a time; the rest stays in line behind it. */
    function pump() {
      window.clearTimeout(timer);
      timer = 0;
      if (!active || !url || !media || sending) return;
      var next = head();
      if (!next && opened) return;
      var delay = wait(next ? next.piece : null);
      // A stretch is never more than one notice carries, so its moment is
      // never further off than half of that: the line always moves.
      if (delay > 0) timer = window.setTimeout(pump, delay);
      else post(next, false);
    }

    function flush() {
      var playing = from !== null;
      close();
      if (playing) open();
      pump();
    }

    function handle(event) {
      if (!active) return;
      var now = media.currentTime;
      if (event.type === "playing") {
        if (from === null) open();
        if (!opened) pump();
      } else if (event.type === "timeupdate") {
        if (media.seeking || media.paused) return;
        if (from === null) {
          open();
          return;
        }
        var step = now - to;
        if (step < 0 || step > STEP * Math.max(1, media.playbackRate || 1)) {
          // A jump the browser did not announce: what came before it counts.
          close();
          open();
          pump();
        } else {
          to = now;
          if (to - from >= span - 5 || Date.now() >= due) flush();
        }
      } else if (event.type === "seeking" || event.type === "emptied") {
        close();
        pump();
      } else if (event.type === "seeked") {
        if (from === null) open();
      } else {
        // pause, ended
        if (from !== null && now >= to && now - to <= STEP * Math.max(1, media.playbackRate || 1)) to = now;
        close();
        pump();
      }
    }

    /* The tab was put away (it may come back): tell what was played, in
       line like any other notice. A request on its way is not overtaken. */
    function away() {
      if (active && media && (from !== null || queue.length)) flush();
    }

    /* The page is going: there is no later. The next stretch leaves now,
       whatever is on its way; the portal takes the two in turn, and its
       count does not depend on which one gets there first. */
    function gone() {
      if (!active || !media) return;
      var playing = from !== null;
      close();
      if (playing) open();
      window.clearTimeout(timer);
      timer = 0;
      var next = head();
      if (next) post(next, true);
    }

    /* Listen to the player there is now (a private video's is made after the
       sign-in). */
    function bind() {
      var found = root.querySelector("video");
      if (found === media) return;
      if (media) EVENTS.forEach(function (name) { media.removeEventListener(name, handle); });
      media = found;
      from = to = null;
      if (media) EVENTS.forEach(function (name) { media.addEventListener(name, handle); });
    }

    window.addEventListener("pagehide", gone);
    document.addEventListener("visibilitychange", function () {
      if (document.hidden) away();
    });

    return {
      /* Someone is signed in (``user``: who, as the portal's sign-in answers;
         its ``id`` is their key): say where they left this video, and count.
         Called again for the person already there (the site sent a new
         token), it changes nothing: the stretch being played goes on, and
         what waits keeps waiting. A name is not who someone is: two people
         are called the same, so only the key says it is the same person, and
         with no key nobody is taken for the one before. */
      start: function (user) {
        if (!url) return;
        var key = String((user && user.id) || "");
        var same = key !== "" && key === who;
        if (active && same) return;
        if (!same) {
          // Someone else: what the one before played is not theirs. It is
          // dropped here, the stretch being played with it, and never sent
          // with the new person's session.
          turn += 1;
          queue = [];
          from = to = null;
          opened = false;
          completed = false;
          paid = 0;
        }
        who = key;
        active = true;
        holdUntil = 0;
        failures = 0;
        bind();
        var mine = turn;
        fetch(url, { credentials: "omit", headers: options.headers(false), cache: "no-store" })
          .then(function (response) {
            if (mine !== turn) return null;
            if (options.onResponse) options.onResponse(response);
            return response.ok ? response.json() : null;
          })
          .then(show)
          .catch(function () { /* the first notice says it too */ });
        // Nothing is said before something plays: opening the page is not
        // watching. What waits from before their session ended goes now.
        if (media && !media.paused && !media.ended) {
          if (from === null) open();
          pump();
        } else if (queue.length) {
          pump();
        }
      },
      /* Their session is over: nothing is sent until they are back. What
         they played and could not be sent waits for them. */
      stop: function () {
        if (active) close();
        active = false;
        opened = false;
        window.clearTimeout(timer);
        timer = 0;
      },
    };
  }

  window.QQplayProgress = { boot: boot };
})();
