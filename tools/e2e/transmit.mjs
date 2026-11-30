// End-to-end test of a school's page transmitting a live from the browser, in a
// real browser against a real ingest server, with Chromium's fake camera and
// microphone standing in for a facilitator's.
//
// A page plays the school: it frames the transmit page, answers its "ready" with
// a token (claim "broadcast", for the live's class) and the facilitator goes on
// air, the server confirms the live is on air, the facilitator ends it from the
// page, and the server confirms it ended. A second token, without the right to
// transmit, must be refused at the start. The page is also checked at phone width
// (no sideways scroll). Text selectors follow the default interface language,
// Brazilian Portuguese.
//
// Needs the portal with its LIVE_* settings pointing at the ingest server
// (docker/live), the ingest server running, ffmpeg on PATH, and a school
// integration whose origin is E2E_PARENT_ORIGIN, with a live of class
// E2E_LIVE_CLASS (its "groups", e.g. ev-smoke):
//
//   BASE_URL=http://127.0.0.1:8050 E2E_SCHOOL_KEY=<key> E2E_SCHOOL_SECRET=<secret> \
//   E2E_LIVE_UID=<uid> E2E_LIVE_CLASS=ev-smoke node tools/e2e/transmit.mjs
//
// Optional: E2E_SHOTS=<dir> for screenshots. Install once: npm i -D playwright &&
// npx playwright install chromium.
import { createHmac } from "node:crypto";
import { createServer } from "node:http";
import { mkdirSync } from "node:fs";
import { createRequire } from "node:module";
import { join } from "node:path";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");

const BASE = (process.env.BASE_URL || "http://127.0.0.1:8050").replace(/\/$/, "");
const PARENT = (process.env.E2E_PARENT_ORIGIN || "http://127.0.0.1:8955").replace(/\/$/, "");
const KEY = process.env.E2E_SCHOOL_KEY || "";
const SECRET = process.env.E2E_SCHOOL_SECRET || "";
const UID = process.env.E2E_LIVE_UID || "";
const CLASS = process.env.E2E_LIVE_CLASS || "";
const SHOTS = process.env.E2E_SHOTS || "";
const LONG = 60_000;
// One token of each kind for the whole run: the transmitter's, and a viewer's (the
// same person, without the broadcast claim).
let transmitterToken = "";
let viewerToken = "";

if (!KEY || !SECRET || !UID || !CLASS) {
  console.error("Set E2E_SCHOOL_KEY, E2E_SCHOOL_SECRET, E2E_LIVE_UID and E2E_LIVE_CLASS (see the header).");
  process.exit(2);
}

let step = 0;
function say(text) {
  step += 1;
  console.log(`[${String(step).padStart(2, "0")}] ${text}`);
}

function fail(text) {
  console.error(`FAILED: ${text}`);
  process.exit(1);
}

function check(condition, text) {
  if (!condition) fail(text);
  console.log(`      ok: ${text}`);
}

/* A token as the school's server signs it (contract, section 6). */
function token({ broadcast = true } = {}) {
  const encode = (value) => Buffer.from(JSON.stringify(value)).toString("base64url");
  const now = Math.floor(Date.now() / 1000);
  const head = encode({ alg: "HS256", typ: "JWT", kid: KEY });
  const claims = { sub: "smoke-facilitadora", name: "Facilitadora de teste", iat: now, exp: now + 600, groups: [CLASS] };
  if (broadcast) claims.broadcast = true;
  const body = encode(claims);
  const signature = createHmac("sha256", SECRET).update(`${head}.${body}`).digest("base64url");
  return `${head}.${body}.${signature}`;
}

/* The page the school would show: it frames the transmit page and gives it a token. */
function schoolPage(withToken) {
  const frame = `${BASE}/embed/live/${UID}/transmitir/?school=${KEY}&lang=pt-br`;
  return `<!doctype html><meta charset="utf-8"><title>Escola</title>
<body style="margin:0;background:#111">
<iframe id="quadro" title="Transmitir" src="${frame}" width="100%" height="900"
        style="border:0" allow="camera; microphone; display-capture"></iframe>
<script>
  const TOKEN = ${JSON.stringify(withToken)};
  const FRAME = ${JSON.stringify(BASE)};
  window.addEventListener("message", (event) => {
    if (event.source !== document.getElementById("quadro").contentWindow) return;
    if (event.data && event.data.type === "qqplay:ready") {
      document.getElementById("quadro").contentWindow.postMessage({ type: "qqplay:token", token: TOKEN }, FRAME);
    }
    (window.messages = window.messages || []).push(event.data);
  });
</script></body>`;
}

async function until(read, ok, ms = LONG) {
  const started = Date.now();
  let value;
  while (Date.now() - started < ms) {
    value = await read();
    if (ok(value)) return value;
    await new Promise((done) => setTimeout(done, 1000));
  }
  return value;
}

/* A server session for a token, signed once and reused: the server limits how
   often a person may sign in, so polling must not sign in each time. */
const sessions = new Map();
async function sessionFor(withToken) {
  if (!sessions.has(withToken)) {
    const response = await fetch(`${BASE}/embed/api/session/`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token: withToken, origin: PARENT, direct: false }),
    });
    if (!response.ok) fail(`the school's token was refused for the check (HTTP ${response.status})`);
    sessions.set(withToken, (await response.json()).session);
  }
  return sessions.get(withToken);
}

/* What the server says of the live, asked the way the page asks. */
async function serverState(withToken) {
  const state = await fetch(`${BASE}/embed/api/live/${UID}/state/`, {
    headers: { Authorization: `Bearer ${await sessionFor(withToken)}` },
  });
  return state.json();
}

// The school's page is served from a real local address, as a school's site is:
// Chromium's local network checks would block a framed page answered by the test itself.
const parent = new URL(PARENT);
const school = createServer((request, response) => {
  if (request.url !== "/com-direito" && request.url !== "/sem-direito") {
    response.writeHead(404).end();
    return;
  }
  response.writeHead(200, { "Content-Type": "text/html; charset=utf-8" });
  response.end(schoolPage(token({ broadcast: request.url === "/com-direito" })));
});
await new Promise((listening) => school.listen(Number(parent.port), parent.hostname, listening));

const browser = await chromium.launch({
  headless: true,
  args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", "--autoplay-policy=no-user-gesture-required"],
});
const context = await browser.newContext({ viewport: { width: 1280, height: 900 }, locale: "pt-BR" });
await context.grantPermissions(["camera", "microphone"], { origin: BASE });
const page = await context.newPage();
// Uncaught exceptions only: a refusal shows up as a failed request, which is expected here.
const errors = [];
page.on("pageerror", (error) => errors.push(error.message));

transmitterToken = token();
viewerToken = token({ broadcast: false });

try {
  say("Um token sem o direito de transmitir é recusado no início, com a explicação na tela");
  const refused = await context.newPage();
  refused.on("pageerror", (error) => errors.push(error.message));
  await refused.goto(`${PARENT}/sem-direito`);
  const refusedFrame = refused.frameLocator("#quadro");
  await refusedFrame.locator(".transmit-state.is-ready").waitFor({ timeout: LONG });
  await refusedFrame.locator("[data-cast-start]").click();
  await refusedFrame.locator(".transmit-state.is-error").waitFor({ timeout: LONG });
  const refusal = await refusedFrame.locator("[data-cast-status]").textContent();
  check(refusal.trim() !== "", `o quadro explica a recusa: "${refusal.trim()}"`);
  check((await serverState(viewerToken)).on_air === false,
    "nada foi ao ar com o token sem o direito");
  await refused.close();

  say("A escola abre o quadro de transmissão e entrega o token com o direito");
  await page.goto(`${PARENT}/com-direito`);
  const quadro = page.frameLocator("#quadro");
  await quadro.locator(".transmit-state.is-ready").waitFor({ timeout: LONG });
  check(!(await quadro.locator("[data-cast-start]").isDisabled()), "o botão Iniciar transmissão fica disponível");

  say("A facilitadora entra no ar com a câmera (falsa) do navegador");
  await quadro.locator("[data-cast-start]").click();
  await quadro.locator(".transmit-state.is-live").waitFor({ timeout: LONG });
  const onAir = await until(async () => (await serverState(transmitterToken)).status, (status) => status === "live");
  check(onAir === "live", "o servidor confirma a live no ar (status live)");
  check(await quadro.locator("[data-cast-status]").evaluate((node) => node.classList.contains("is-live")),
    "a linha de situação da transmissão mostra que está no ar");
  if (SHOTS) {
    mkdirSync(SHOTS, { recursive: true });
    await page.screenshot({ path: join(SHOTS, "transmitir-no-ar.png") });
  }

  say("Uma sessão de espectador da mesma pessoa, em outra aba, não derruba a transmissão");
  // The same person, signed in as a viewer (a token without the broadcast claim).
  await serverState(viewerToken);
  await new Promise((done) => setTimeout(done, 3000));
  check((await quadro.locator(".transmit-state.is-live").count()) === 1,
    "a transmissão continua no ar depois de a sessão de espectador entrar");
  check((await quadro.locator(".transmit-state.is-error").count()) === 0,
    "o quadro não mostra erro depois de a sessão de espectador entrar");

  say("A facilitadora encerra a live pelo quadro, com confirmação");
  await quadro.locator("[data-transmit-end-open]").click();
  await quadro.locator("[data-transmit-confirm]").waitFor({ timeout: LONG });
  await quadro.locator("[data-transmit-end-confirm]").click();
  await quadro.locator(".transmit-state.is-ended").waitFor({ timeout: LONG });
  const ended = await until(async () => (await serverState(transmitterToken)).status, (status) => status === "ended");
  check(ended === "ended", "o servidor confirma a live encerrada");

  say("A tela cabe no celular, sem rolagem lateral");
  await page.setViewportSize({ width: 390, height: 844 });
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  check(overflow <= 0, `a página não tem rolagem lateral no celular (excesso: ${overflow}px)`);
  if (SHOTS) await page.screenshot({ path: join(SHOTS, "transmitir-encerrada-celular.png") });

  check(errors.length === 0, `nenhum erro de JavaScript (${errors.length}: ${errors.slice(0, 3).join(" | ")})`);
  console.log("\nOK: a Escola transmitiu uma live pelo quadro, ela foi ao ar e foi encerrada.");
} finally {
  await browser.close();
  school.close();
}
