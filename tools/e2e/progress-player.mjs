// What the player of a site's frame sends to the portal while a video plays
// (static/js/embed-progress.js), run here with no browser: a video element, a
// clock and a network of our own, so a dropped connection or a portal asking
// to slow down take milliseconds and happen exactly when we say.
//
//   node tools/e2e/progress-player.mjs [path/to/embed-progress.js]
//
// It prints, as JSON, the notices that reached the portal in each scenario,
// with the moment each one got there, and the "problems" it saw by itself
// (two requests at once, a request sent while the portal had asked to wait).
// It exits with 1 if there is any. apps/integrations/test_progress.py runs it
// and gives the notices to the portal's own count (progress.report), which is
// what says whether an honest student ends up with everything they watched.
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import vm from "node:vm";

const here = dirname(fileURLToPath(import.meta.url));
const source = readFileSync(process.argv[2] || join(here, "..", "..", "static", "js", "embed-progress.js"), "utf8");
const STEP = 250; // milliseconds between two timeupdate events
const DURATION = 600;

/* One page with the script in it: its clock, its player and its network. */
function page({ latency = 80, network = () => 200 } = {}) {
  let clock = 1_000_000;
  const start = clock;
  let timers = [];
  let inFlight = 0;
  let session = ""; // whose requests these are: the frame sends it in a header
  const seen = { requests: [], delivered: [], messages: [], most: 0 };
  const listeners = { window: {}, document: {}, video: {} };
  const on = (bucket) => (type, fn) => { (bucket[type] ||= []).push(fn); };
  const off = (bucket) => (type, fn) => { bucket[type] = (bucket[type] || []).filter((item) => item !== fn); };
  const later = (fn, ms) => {
    const timer = { at: clock + Math.max(0, ms || 0), fn };
    timers.push(timer);
    return timer;
  };
  const seconds = () => Math.round(clock - start) / 1000;

  const video = {
    currentTime: 0, paused: true, seeking: false, ended: false, playbackRate: 1,
    addEventListener: on(listeners.video), removeEventListener: off(listeners.video),
  };
  const fire = (bucket, type) => (bucket[type] || []).slice().forEach((fn) => fn({ type, target: video }));
  const attributes = {
    "data-progress-url": "/embed/api/media/abc/progress/", "data-media-uid": "abc",
    "data-progress-every": "10", "data-progress-span": "30", "data-progress-rate": "2",
  };
  const root = { getAttribute: (name) => attributes[name] || null, querySelector: () => video };

  function fetch(url, init = {}) {
    const method = init.method || "GET";
    const request = {
      at: seconds(), method, body: init.body ? JSON.parse(init.body) : null, keepalive: !!init.keepalive,
      session: (init.headers && init.headers.Authorization) || "",
    };
    seen.requests.push(request);
    if (method === "POST") {
      inFlight += 1;
      seen.most = Math.max(seen.most, inFlight);
      request.beside = inFlight - 1; // others still on their way when this one left
    }
    return new Promise((resolve, reject) => {
      later(() => {
        if (method === "POST") inFlight -= 1;
        const answer = network(seconds(), request);
        request.answer = answer;
        request.arrived = seconds();
        if (answer === "down") return reject(new TypeError("Failed to fetch"));
        if (answer === 200 && method === "POST") seen.delivered.push({ at: seconds(), session: request.session, ...request.body });
        const state = { seconds: 0, duration: DURATION, percent: 0, position: 0, completed: false, completed_at: null };
        resolve({
          status: answer, ok: answer === 200,
          headers: { get: (name) => (name === "Retry-After" && answer !== 200 ? String(network.retryAfter || 10) : null) },
          json: () => Promise.resolve(state),
        });
      }, latency);
    });
  }

  const document = { hidden: false, addEventListener: on(listeners.document) };
  const window = {
    addEventListener: on(listeners.window),
    setTimeout: (fn, ms) => later(fn, ms),
    clearTimeout: (timer) => { timers = timers.filter((item) => item !== timer); },
  };
  vm.runInNewContext(source, { window, document, fetch, Date: { now: () => clock }, Math, Number, JSON, String, Array });
  const tracker = window.QQplayProgress.boot({
    root, headers: () => ({ Authorization: session }), onResponse: () => {},
    tell: (message) => seen.messages.push(message),
  });

  const settle = async () => { for (let turn = 0; turn < 6; turn += 1) await new Promise((resolve) => setImmediate(resolve)); };
  async function runTimers() {
    for (;;) {
      const ready = timers.filter((timer) => timer.at <= clock).sort((a, b) => a.at - b.at)[0];
      if (!ready) break;
      timers = timers.filter((timer) => timer !== ready);
      ready.fn();
      await settle();
    }
  }

  return {
    seen, video, tracker, seconds,
    /* Let ``time`` seconds go by, the video playing or not. */
    async run(time) {
      const until = clock + time * 1000;
      while (clock < until) {
        clock += STEP;
        if (!video.paused) {
          video.currentTime = Math.min(DURATION, video.currentTime + (STEP / 1000) * video.playbackRate);
          fire(listeners.video, "timeupdate");
        }
        await settle();
        await runTimers();
      }
    },
    /* The portal's sign-in answered: a session, and who it is for. */
    async signIn(id = "k-ana", name = "Ana Lima") {
      session = `session-of-${id}`;
      tracker.start({ id, name });
      await settle();
    },
    async play() { video.paused = false; fire(listeners.video, "playing"); await settle(); },
    async pause() { video.paused = true; fire(listeners.video, "pause"); await settle(); },
    async hide() { document.hidden = true; fire(listeners.document, "visibilitychange"); await settle(); },
    async close() { fire(listeners.window, "pagehide"); await settle(); },
  };
}

const scenarios = {};
const problems = [];
const check = (condition, message) => { if (!condition) problems.push(message); };

/* The connection drops for three quarters of a minute while the video plays
   on; everything played has to be in what reaches the portal, and far enough
   apart for the portal's clock to take each stretch whole. */
{
  const down = (at) => (at > 30 && at < 75 ? "down" : 200);
  const p = page({ network: down });
  await p.signIn();
  await p.play();
  await p.run(150);
  await p.pause();
  await p.run(60);
  scenarios.outage = { watched: 150, notices: p.seen.delivered };
}

/* The portal asks to slow down for half a minute (429 with Retry-After). */
{
  const busy = (at) => (at > 30 && at < 60 ? 429 : 200);
  busy.retryAfter = 20;
  const p = page({ network: busy });
  await p.signIn();
  await p.play();
  await p.run(120);
  await p.pause();
  await p.run(60);
  const refused = p.seen.requests.filter((request) => request.answer === 429);
  for (const request of refused) {
    const next = p.seen.requests.find((other) => other.method === "POST" && other.at > request.at);
    check(!next || next.at >= request.arrived + 20 - 0.3,
      `throttled: a notice left ${next && (next.at - request.arrived).toFixed(1)} s after the portal asked for 20`);
  }
  check(refused.length >= 1, "throttled: the scenario never met the busy portal");
  scenarios.throttled = { watched: 120, notices: p.seen.delivered };
}

/* The site sends a new token for the student already there, in the middle
   of a stretch: the stretch goes on. */
{
  const p = page();
  await p.signIn("k-ana", "Ana Lima");
  await p.play();
  await p.run(7.25);
  await p.signIn("k-ana", "Ana Lima");
  await p.run(12.75);
  await p.pause();
  await p.run(5);
  scenarios.tokenAgain = { watched: 20, notices: p.seen.delivered };
}

/* ...and it does not undo the wait the portal asked for. */
{
  const busy = (at) => (at > 9 && at < 11 ? 429 : 200);
  busy.retryAfter = 30;
  const p = page({ network: busy });
  await p.signIn("k-ana", "Ana Lima");
  await p.play();
  await p.run(12);
  const refused = p.seen.requests.find((request) => request.answer === 429);
  check(Boolean(refused), "tokenAgainWhileHeld: the scenario never met the busy portal");
  await p.signIn("k-ana", "Ana Lima");
  await p.run(40);
  await p.pause();
  await p.run(30);
  const early = p.seen.requests.filter((request) => request.method === "POST" && refused
    && request.at > refused.arrived && request.at < refused.arrived + 30 - 0.3);
  check(early.length === 0, `tokenAgainWhileHeld: ${early.length} notice(s) left before the 30 s the portal asked for`);
  scenarios.tokenAgainWhileHeld = { watched: 52, notices: p.seen.delivered };
}

/* The tab is put away while a notice is on its way: the next one waits its
   turn. Closing the page is another matter: there is no later, so what is
   left goes at once, and survives the page. */
{
  const p = page({ latency: 3000 });
  await p.signIn();
  await p.play();
  await p.run(11); // the notice of the tenth second is still on its way
  await p.hide();
  await p.run(4);
  check(p.seen.most <= 1, `tabAway: ${p.seen.most} notices on their way at once when the tab was put away`);
  await p.run(6.5); // the next one left at about the twentieth second
  const before = p.seen.requests.length;
  await p.close();
  const last = p.seen.requests[p.seen.requests.length - 1];
  check(p.seen.requests.length === before + 1 && last.keepalive && last.body && last.body.to > 21,
    "tabAway: closing the page did not send what was left, in a request that outlives it");
  check(p.seen.requests.filter((request) => request.method === "POST").every((request) => request.keepalive),
    "tabAway: a notice on its way would not survive the page being closed");
  await p.run(10);
  scenarios.tabAway = { watched: 21.5, notices: p.seen.delivered };
}

/* What a session carried: no stretch of the one before may leave with the
   session of whoever signed in after them, at ``since`` seconds. */
function onlyTheirOwn(p, name, session, since) {
  const posts = p.seen.requests.filter((request) => request.method === "POST" && request.session === session);
  const borrowed = posts.filter((request) => request.body && typeof request.body.from === "number"
    && request.body.from < since - 0.5);
  check(posts.length > 0, `${name}: the person who signed in second never had anything sent`);
  check(borrowed.length === 0,
    `${name}: ${borrowed.length} stretch(es) the person before played left with the next one's session`
    + (borrowed[0] ? ` (from ${borrowed[0].body.from} s, sent at ${borrowed[0].at} s)` : ""));
}

/* Someone else signs in on the same frame, with the very same name: a name
   is not who someone is. What the one before played is dropped, the stretch
   being played with it. */
{
  const p = page();
  await p.signIn("k-ana", "Ana Lima");
  await p.play();
  await p.run(6);
  await p.signIn("k-namesake", "Ana Lima");
  await p.run(20);
  await p.pause();
  await p.run(5);
  onlyTheirOwn(p, "namesake", "session-of-k-namesake", 6);
  const hers = p.seen.requests.filter((request) => request.session === "session-of-k-ana" && request.at > 6.1);
  check(hers.length === 0, "namesake: something was still sent for the person before after she was gone");
}

/* ...also when a notice of the one before was on its way and never got
   there: it is not put back in line for the next person to send. */
{
  const lost = (at, request) => (request.session === "session-of-k-ana" && request.at > 9 ? "down" : 200);
  const p = page({ latency: 3000, network: lost });
  await p.signIn("k-ana", "Ana Lima");
  await p.play();
  await p.run(11); // her notice of the tenth second is on its way, and will fail
  await p.signIn("k-rui", "Rui Souza");
  await p.run(30);
  await p.pause();
  await p.run(20);
  onlyTheirOwn(p, "onItsWay", "session-of-k-rui", 11);
}

/* ...and with no key at all (a session kept from before the portal gave
   one), nobody is taken for the one before. */
{
  const p = page();
  p.tracker.start({ name: "Ana Lima" });
  await p.play();
  await p.run(6);
  p.tracker.start({ name: "Ana Lima" });
  await p.run(12);
  await p.pause();
  await p.run(5);
  const first = p.seen.delivered.find((notice) => typeof notice.from === "number");
  check(Boolean(first) && first.from >= 5.5, "noKey: with no key to tell them apart, a stretch was handed on");
}

/* Opening the page is not watching: nothing is said until something plays. */
{
  const p = page();
  await p.signIn();
  await p.run(30);
  check(p.seen.requests.every((request) => request.method === "GET"), "idle: a notice was sent with nothing played");
}

console.log(JSON.stringify({ problems, scenarios }));
if (problems.length) {
  for (const problem of problems) console.error(`✗ ${problem}`);
  process.exit(1);
}
