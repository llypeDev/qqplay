// The school's "seek" choice in a real browser: with seek off, a person may go
// back and watch again, but not pass the furthest point they have played in this
// lesson. That is held for every way of seeking: the progress bar (drag and click),
// the keys, the console (currentTime, fastSeek), and the point the server counts.
// Playing on moves the point; a jump never does. With seek on, nothing is held, and
// in a live there is nothing to pass.
//
//   node tools/e2e/player-seek.mjs
//
// Needs Playwright's Chromium and ffmpeg on PATH. E2E_PLAYER_JS=<file> runs the same
// scenarios against another copy of player.js (the old one, to see them fail).
// Exits with 1 when a scenario does not behave as stated.
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");

const REPO = join(dirname(fileURLToPath(import.meta.url)), "..", "..");
const PLAYER = process.env.E2E_PLAYER_JS || join(REPO, "static", "js", "player.js");
const ORIGIN = "http://qqplay.test";
const work = mkdtempSync(join(tmpdir(), "qqplay-seek-"));
const SLACK = 0.35; // seconds: what the player may still be at after a seek settles

const failures = [];
function check(condition, text) {
  console.log(`      ${condition ? "ok" : "FALHOU"}: ${text}`);
  if (!condition) failures.push(text);
}

// A ten-second clip: long enough to play, short enough to finish in a minute.
execFileSync("ffmpeg", ["-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=640x360:rate=25",
  "-f", "lavfi", "-i", "sine=frequency=440", "-t", "10", "-c:v", "libvpx", "-b:v", "300k",
  "-c:a", "libopus", join(work, "clip.webm")]);

/* One page with the player: the school's choice as data attributes, what the
   server counts as reached, and a live flag when asked for. */
function page(query) {
  const attr = (name, key) => (query.get(key) === null ? "" : `data-${name}="${query.get(key)}"`);
  return `<!doctype html><html lang="pt-BR"><head><meta charset="utf-8">
<link rel="stylesheet" href="/static/css/player.css"></head>
<body style="margin:0;background:#000">
<div class="player" data-player ${attr("seek", "seek")} ${attr("reached", "reached")} ${attr("live", "live")}
     style="width:640px;height:360px">
  <video src="/media/clip.webm" muted preload="auto"></video>
</div>
<script src="/static/js/player.js"></script>
</body></html>`;
}

const browser = await chromium.launch({ headless: true, args: ["--autoplay-policy=no-user-gesture-required"] });
const context = await browser.newContext({ viewport: { width: 1000, height: 700 }, locale: "pt-BR" });
await context.route(`${ORIGIN}/**`, (route) => {
  const url = new URL(route.request().url());
  const send = (body, type) => route.fulfill({ contentType: type, body });
  if (url.pathname === "/page") return send(page(url.searchParams), "text/html; charset=utf-8");
  if (url.pathname === "/static/js/player.js") return send(readFileSync(PLAYER, "utf8"), "text/javascript");
  if (url.pathname === "/media/clip.webm") {
    // Byte ranges, as a server with media serves them: without them the browser cannot seek a webm.
    const data = readFileSync(join(work, "clip.webm"));
    const range = route.request().headers().range;
    const head = { "Accept-Ranges": "bytes", "Content-Type": "video/webm" };
    if (!range) return route.fulfill({ status: 200, headers: head, body: data });
    const match = /bytes=(\d+)-(\d*)/.exec(range);
    const start = Number(match[1]);
    const end = match[2] ? Number(match[2]) : data.length - 1;
    return route.fulfill({
      status: 206,
      headers: { ...head, "Content-Range": `bytes ${start}-${end}/${data.length}` },
      body: data.subarray(start, end + 1),
    });
  }
  if (url.pathname.startsWith("/static/")) {
    const file = join(REPO, decodeURIComponent(url.pathname));
    try {
      return send(readFileSync(file), file.endsWith(".css") ? "text/css" : "text/javascript");
    } catch {
      return route.fulfill({ status: 404 });
    }
  }
  return route.fulfill({ status: 404 });
});

async function open(query = {}) {
  const page = await context.newPage();
  const problems = [];
  page.on("pageerror", (error) => problems.push(error.message));
  await page.goto(`${ORIGIN}/page?${new URLSearchParams(query)}`);
  await page.waitForFunction(() => document.querySelector(".player")?.classList.contains("pl-ready"));
  // A seek set before the metadata is read is not a seek yet: wait for the clip to know its length.
  await page.waitForFunction(() => document.querySelector("video").readyState >= 1, null, { timeout: 30000 });
  return { page, problems };
}

const at = (page) => page.evaluate(() => document.querySelector("video").currentTime);
// Where the player counts the furthest point played (0 where this player does not count it at all).
const reached = (page) => page.evaluate(() => window.AkonPlayer.players[0].reached ?? 0);
async function settle(page) {
  await page.waitForFunction(() => !document.querySelector("video").seeking, null, { timeout: 10000 });
  await page.waitForTimeout(150);
}
async function seekTo(page, seconds) {
  await page.evaluate((t) => { document.querySelector("video").currentTime = t; }, seconds);
  await settle(page);
}
// Plays until the clip is past `seconds` of its own time, then pauses.
async function playUntil(page, seconds) {
  await page.evaluate(() => document.querySelector("video").play());
  await page.waitForFunction((t) => document.querySelector("video").currentTime >= t, seconds, { timeout: 30000 });
  await page.evaluate(() => document.querySelector("video").pause());
  await settle(page);
}

try {
  console.log("\n[seek desligado: pular além do ponto mais distante volta ao limite]");
  {
    const { page, problems } = await open({ seek: "0" });
    await seekTo(page, 6);
    check((await at(page)) <= SLACK, `pelo console (currentTime = 6): ficou em ${(await at(page)).toFixed(2)} s`);
    check(await page.evaluate(() => document.querySelector(".player").classList.contains("pl-seek-refused")),
      "a recusa aparece no aviso");
    const note = page.locator(".pl-seek-note");
    const live = (await note.count()) > 0
      && (await note.getAttribute("aria-live")) === "polite"
      && (await note.getAttribute("role")) === "status"
      && ((await note.textContent()) || "").trim() !== "";
    check(live, "o aviso é uma região aria-live (role status) com o texto");
    // fastSeek is gone from current Chromium: where the browser has it, it must be held too.
    if (await page.evaluate(() => typeof document.querySelector("video").fastSeek === "function")) {
      await page.evaluate(() => document.querySelector("video").fastSeek(6));
      await settle(page);
      check((await at(page)) <= SLACK, `pelo fastSeek(6): ficou em ${(await at(page)).toFixed(2)} s`);
    } else {
      console.log("      (sem fastSeek neste navegador: nada a verificar)");
    }
    check(problems.length === 0, "sem erro de JavaScript");
    await page.close();
  }

  console.log("\n[seek desligado: arrastar e clicar na barra além do limite]");
  {
    const { page, problems } = await open({ seek: "0" });
    const bar = page.locator(".pl-progress");
    const box = await bar.boundingBox();
    await page.mouse.click(box.x + box.width * 0.6, box.y + box.height / 2);
    await settle(page);
    check((await at(page)) <= SLACK, `clique a 60% da barra: ficou em ${(await at(page)).toFixed(2)} s`);
    await page.mouse.move(box.x + box.width * 0.2, box.y + box.height / 2);
    await page.mouse.down();
    await page.mouse.move(box.x + box.width * 0.9, box.y + box.height / 2, { steps: 8 });
    await page.mouse.up();
    await settle(page);
    check((await at(page)) <= SLACK, `arrasto até 90%: ficou em ${(await at(page)).toFixed(2)} s`);
    check(problems.length === 0, "sem erro de JavaScript");
    await page.close();
  }

  console.log("\n[seek desligado: teclas de avanço]");
  {
    const { page, problems } = await open({ seek: "0" });
    for (const key of ["ArrowRight", "End", "5", "l"]) {
      await page.keyboard.press(key);
      await settle(page);
      check((await at(page)) <= SLACK, `tecla ${key}: ficou em ${(await at(page)).toFixed(2)} s`);
    }
    check(problems.length === 0, "sem erro de JavaScript");
    await page.close();
  }

  console.log("\n[seek desligado: voltar e rever]");
  {
    const { page, problems } = await open({ seek: "0" });
    await playUntil(page, 2.5);
    const point = await reached(page);
    check(point >= 2.4, `tocando normalmente, o ponto mais distante cresce: ${point.toFixed(2)} s`);
    await seekTo(page, 0.5);
    check(Math.abs((await at(page)) - 0.5) <= 0.2, `voltar a 0,5 s: ficou em ${(await at(page)).toFixed(2)} s`);
    check(problems.length === 0, "sem erro de JavaScript");
    await page.close();
  }

  console.log("\n[seek desligado: um salto logo além do ponto mais distante não passa]");
  {
    const { page, problems } = await open({ seek: "0" });
    await playUntil(page, 2);
    const point = await reached(page);
    await seekTo(page, point + 1);
    check((await at(page)) <= point + SLACK, `um segundo além de ${point.toFixed(2)} s: ficou em ${(await at(page)).toFixed(2)} s`);
    check(problems.length === 0, "sem erro de JavaScript");
    await page.close();
  }

  console.log("\n[seek desligado: o limite cresce com a reprodução e o servidor adianta o ponto]");
  {
    const { page, problems } = await open({ seek: "0", reached: "5" });
    await seekTo(page, 4);
    check(Math.abs((await at(page)) - 4) <= 0.2, `dentro do que o servidor já contou (5 s): ficou em ${(await at(page)).toFixed(2)} s`);
    await seekTo(page, 7);
    check((await at(page)) <= 5 + SLACK, `além do que o servidor contou: ficou em ${(await at(page)).toFixed(2)} s`);
    await page.evaluate(() => window.AkonPlayer.reached(document.querySelector(".player"), 6));
    await seekTo(page, 5.5);
    check(Math.abs((await at(page)) - 5.5) <= 0.2, `depois que o servidor avança a 6 s: 5,5 s é permitido, ficou em ${(await at(page)).toFixed(2)} s`);
    await seekTo(page, 9);
    check((await at(page)) <= 6 + SLACK, `9 s continua proibido: ficou em ${(await at(page)).toFixed(2)} s`);
    check(problems.length === 0, "sem erro de JavaScript");
    await page.close();
  }

  console.log("\n[seek ligado: tudo livre]");
  {
    const { page, problems } = await open({ seek: "1" });
    await seekTo(page, 8);
    check(Math.abs((await at(page)) - 8) <= 0.2, `pelo console, 8 s: ficou em ${(await at(page)).toFixed(2)} s`);
    const bar = page.locator(".pl-progress");
    const box = await bar.boundingBox();
    await page.mouse.click(box.x + box.width * 0.3, box.y + box.height / 2);
    await settle(page);
    check(Math.abs((await at(page)) - 3) <= 0.5, `pela barra, 30%: ficou em ${(await at(page)).toFixed(2)} s`);
    check(problems.length === 0, "sem erro de JavaScript");
    await page.close();
  }

  console.log("\n[seek desligado depois, com o player aberto: a Escola só tira]");
  {
    const { page, problems } = await open({ seek: "1" });
    await page.evaluate(() => window.AkonPlayer.restrict(document.querySelector(".player"), { seek: false }));
    await seekTo(page, 8);
    check((await at(page)) <= SLACK, `restrict tirou o avanço: ficou em ${(await at(page)).toFixed(2)} s`);
    await page.evaluate(() => window.AkonPlayer.restrict(document.querySelector(".player"), { seek: true }));
    await seekTo(page, 8);
    check((await at(page)) <= SLACK, `restrict não devolve o avanço: ficou em ${(await at(page)).toFixed(2)} s`);
    check(problems.length === 0, "sem erro de JavaScript");
    await page.close();
  }

  console.log("\n[live: não se aplica]");
  {
    const { page, problems } = await open({ seek: "0", live: "1" });
    await seekTo(page, 8);
    check(Math.abs((await at(page)) - 8) <= 0.2, `numa live, 8 s não é recusado: ficou em ${(await at(page)).toFixed(2)} s`);
    check(problems.length === 0, "sem erro de JavaScript");
    await page.close();
  }
} finally {
  await browser.close();
}

if (failures.length) {
  console.error(`\nFALHOU: ${failures.length} verificação(ões).`);
  process.exit(1);
}
console.log("\nOK: o avanço segue o ponto mais distante quando a Escola não permite pular.");
