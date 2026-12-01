// The player's settings button, in a real browser: it is shown only while the
// settings menu has something to offer, and it goes away when a school takes
// the last thing off (AkonPlayer.restrict). Nothing is served by the portal: a
// page of our own, the real player script, and a clip made by ffmpeg for the run.
//
//   node tools/e2e/player-menu.mjs
//
// Needs Playwright's Chromium and ffmpeg on PATH. E2E_PLAYER_JS=<file> runs the
// same scenarios against another copy of player.js (the old one, to see them fail).
// Exits with 1 when a scenario does not behave as stated.
import { execFileSync } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");

const REPO = join(dirname(fileURLToPath(import.meta.url)), "..", "..");
const PLAYER = process.env.E2E_PLAYER_JS || join(REPO, "static", "js", "player.js");
const ORIGIN = "http://qqplay.test";
const work = mkdtempSync(join(tmpdir(), "qqplay-menu-"));

const failures = [];
function check(condition, text) {
  console.log(`      ${condition ? "ok" : "FALHOU"}: ${text}`);
  if (!condition) failures.push(text);
}

// A clip for the run, and the captions of a second one.
execFileSync("ffmpeg", ["-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=640x360:rate=25",
  "-f", "lavfi", "-i", "sine=frequency=440", "-t", "4", "-c:v", "libvpx", "-b:v", "400k",
  "-c:a", "libopus", join(work, "clip.webm")]);
const CUES = "WEBVTT\n\n00:00:00.000 --> 00:00:03.000\nTexto de teste\n";

// Two renditions in one HLS master: the quality menu needs more than one level.
mkdirSync(join(work, "hls", "hi"), { recursive: true });
mkdirSync(join(work, "hls", "lo"), { recursive: true });
for (const [name, size, bitrate] of [["hi", "640x360", "400k"], ["lo", "320x180", "150k"]]) {
  execFileSync("ffmpeg", ["-v", "error", "-y", "-i", join(work, "clip.webm"), "-c:v", "libx264", "-preset",
    "veryfast", "-s", size, "-b:v", bitrate, "-c:a", "aac", "-f", "hls", "-hls_time", "1", "-hls_list_size", "0",
    "-hls_segment_filename", join(work, "hls", name, "seg%03d.ts"), join(work, "hls", name, "index.m3u8")]);
}
writeFileSync(join(work, "hls", "master.m3u8"), "#EXTM3U\n" +
  "#EXT-X-STREAM-INF:BANDWIDTH=500000,RESOLUTION=640x360\nhi/index.m3u8\n" +
  "#EXT-X-STREAM-INF:BANDWIDTH=200000,RESOLUTION=320x180\nlo/index.m3u8\n");

// The same renditions as a live stream: the playlists have no end list, so the
// player takes them as live without any attribute saying so.
mkdirSync(join(work, "hls", "live"), { recursive: true });
for (const name of ["hi", "lo"]) {
  const vod = readFileSync(join(work, "hls", name, "index.m3u8"), "utf8");
  const live = vod.replace("#EXT-X-ENDLIST\n", "").split("\n")
    .map((line) => (line && !line.startsWith("#") ? `../${name}/${line}` : line)).join("\n");
  writeFileSync(join(work, "hls", "live", `${name}.m3u8`), live);
}
writeFileSync(join(work, "hls", "live", "master.m3u8"), "#EXTM3U\n" +
  "#EXT-X-STREAM-INF:BANDWIDTH=500000,RESOLUTION=640x360\nhi.m3u8\n" +
  "#EXT-X-STREAM-INF:BANDWIDTH=200000,RESOLUTION=320x180\nlo.m3u8\n");

/* The page: one player, its options as the school sets them ("0" takes one off),
   a caption track when asked for, and the HLS master when hls=1. */
function page(query) {
  const options = (name) => (query.get(name) === null ? "" : `data-${name}="${query.get(name)}"`);
  const track = query.get("track") === "1"
    ? '<track kind="captions" src="/media/cues.vtt" srclang="pt" label="Português" default>' : "";
  const hls = query.get("hls") === "1";
  const source = hls ? `data-hls="/media/hls/${query.get("live") === "1" ? "live/" : ""}master.m3u8"` : "";
  return `<!doctype html><html lang="pt-BR"><head><meta charset="utf-8">
<link rel="stylesheet" href="/static/css/player.css"></head>
<body style="margin:0;background:#000">
<div class="player" data-player ${source} ${["speed", "stats", "quality", "captions"].map(options).join(" ")}
     style="width:640px;height:360px">
  <video ${hls ? "" : 'src="/media/clip.webm"'} muted preload="auto">${track}</video>
</div>
<script src="/static/js/player.js" data-hls-lib="/static/vendor/hls.min.js"></script>
</body></html>`;
}

const browser = await chromium.launch({ headless: true, args: ["--autoplay-policy=no-user-gesture-required"] });
const context = await browser.newContext({ viewport: { width: 1000, height: 700 }, locale: "pt-BR" });
await context.route(`${ORIGIN}/**`, (route) => {
  const url = new URL(route.request().url());
  const send = (body, type) => route.fulfill({ contentType: type, body });
  if (url.pathname === "/page") return send(page(url.searchParams), "text/html; charset=utf-8");
  if (url.pathname === "/static/js/player.js") return send(readFileSync(PLAYER, "utf8"), "text/javascript");
  if (url.pathname === "/media/clip.webm") return send(readFileSync(join(work, "clip.webm")), "video/webm");
  if (url.pathname === "/media/cues.vtt") return send(CUES, "text/vtt");
  if (url.pathname.startsWith("/media/hls/")) {
    const file = join(work, "hls", url.pathname.slice("/media/hls/".length));
    if (file.endsWith(".ts")) return send(readFileSync(file), "video/mp2t");
    if (file.endsWith(".m3u8")) return send(readFileSync(file), "application/vnd.apple.mpegurl");
    return route.fulfill({ status: 404 });
  }
  if (url.pathname.startsWith("/static/")) {
    const file = join(REPO, decodeURIComponent(url.pathname));
    const type = file.endsWith(".css") ? "text/css" : "text/javascript";
    try {
      return send(readFileSync(file), type);
    } catch {
      return route.fulfill({ status: 404 });
    }
  }
  return route.fulfill({ status: 404 });
});

async function open(query) {
  const page = await context.newPage();
  const problems = [];
  page.on("pageerror", (error) => problems.push(error.message));
  await page.goto(`${ORIGIN}/page?${new URLSearchParams(query)}`);
  await page.waitForFunction(() => document.querySelector(".player")?.classList.contains("pl-ready"));
  return { page, problems };
}

const gearShown = (page) => page.locator(".pl-gear").isVisible();
// Whether an element reaches the state within a few seconds (a change the player makes on its own).
const settles = (locator, state) => locator.waitFor({ state, timeout: 10000 }).then(() => true, () => false);

const scenes = [
  {
    name: "tudo desligado pela Escola: sem botão de configurações",
    query: { speed: "0", stats: "0", quality: "0", captions: "0", track: "1" },
    shown: false,
  },
  {
    name: "só velocidade ligada: o botão aparece",
    query: { speed: "1", stats: "0", quality: "0", captions: "0" },
    shown: true,
  },
  {
    name: "só estatísticas ligadas: o botão aparece",
    query: { speed: "0", stats: "1", quality: "0", captions: "0" },
    shown: true,
  },
  {
    name: "só legendas, com trilha: o botão aparece",
    query: { speed: "0", stats: "0", quality: "0", captions: "1", track: "1" },
    shown: true,
  },
  {
    name: "legendas ligadas sem trilha: o botão não aparece",
    query: { speed: "0", stats: "0", quality: "0", captions: "1", track: "0" },
    shown: false,
  },
  {
    // Quality is known once the HLS master is read: the scene waits for its levels.
    name: "qualidade ligada, dois níveis (HLS): o botão aparece",
    query: { speed: "0", stats: "0", quality: "1", captions: "0", hls: "1" },
    shown: true,
    waitForLevels: true,
  },
  {
    name: "qualidade desligada pela Escola, dois níveis (HLS): o botão não aparece",
    query: { speed: "0", stats: "0", quality: "0", captions: "0", hls: "1" },
    shown: false,
    waitForLevels: true,
  },
  {
    // The only thing the school left on is speed, and the stream is live: speed is
    // not offered in a live, so the button stays hidden before and after playing.
    name: "live pela playlist (sem data-live), só velocidade ligada: o botão fica oculto",
    query: { speed: "1", stats: "0", quality: "0", captions: "0", hls: "1", live: "1" },
    shown: false,
    waitForLive: true,
    playAfter: true,
  },
  {
    name: "VOD, só velocidade ligada: o botão aparece",
    query: { speed: "1", stats: "0", quality: "0", captions: "0", hls: "1" },
    shown: true,
    waitForLevels: true,
  },
];

try {
  for (const scene of scenes) {
    console.log(`\n[${scene.name}]`);
    const { page, problems } = await open(scene.query);
    if (scene.waitForLevels) {
      await page.waitForFunction(() => window.AkonPlayer.players[0].levels().length > 1, null, { timeout: 30000 });
    }
    if (scene.waitForLive) {
      await page.waitForFunction(() => {
        const player = window.AkonPlayer.players[0];
        return player.levels().length > 1 && player.live === true;
      }, null, { timeout: 30000 });
    }
    check((await gearShown(page)) === scene.shown, `botão de configurações ${scene.shown ? "visível" : "oculto"}`);
    if (scene.playAfter) {
      await page.evaluate(() => document.querySelector("video").play());
      await page.waitForFunction(() => document.querySelector("video").currentTime > 0.5, null, { timeout: 30000 });
      check(await page.evaluate(() => window.AkonPlayer.players[0].live === true), "a live continua detectada ao tocar");
      check((await gearShown(page)) === scene.shown, "ao tocar, o botão continua oculto");
    }
    if (scene.shown) {
      // Open it: the menu must have an item, never be empty.
      await page.locator(".pl-gear").click();
      const items = await page.locator(".pl-menu .pl-mi").count();
      check(items > 0, `o menu tem ${items} item(ns)`);
      await page.keyboard.press("Escape");
    }
    check(problems.length === 0, `sem erro de JavaScript${problems.length ? `: ${problems[0]}` : ""}`);
    await page.close();
  }

  console.log("\n[a Escola tira a última opção com o player já aberto]");
  const { page, problems } = await open({ speed: "1", stats: "0", quality: "0", captions: "1", track: "1" });
  check(await gearShown(page), "com velocidade e legendas: botão visível");
  await page.evaluate(() => window.AkonPlayer.restrict(document.querySelector(".player"), { speed: false }));
  check(await gearShown(page), "sem velocidade, ainda há legendas: botão continua visível");
  await page.evaluate(() => window.AkonPlayer.restrict(document.querySelector(".player"), { captions: false }));
  check(!(await gearShown(page)), "sem nenhuma opção: o botão some");
  check(problems.length === 0, "sem erro de JavaScript");
  await page.close();

  console.log("\n[a legenda chega depois da montagem, e depois sai]");
  const late = await open({ speed: "0", stats: "0", quality: "0", captions: "1", track: "0" });
  check(!(await gearShown(late.page)), "sem trilha no início: botão oculto");
  await late.page.evaluate(() => {
    const track = document.createElement("track");
    track.kind = "captions";
    track.src = "/media/cues.vtt";
    track.srclang = "pt";
    track.label = "Português";
    track.default = true;
    document.querySelector("video").appendChild(track);
  });
  check(await settles(late.page.locator(".pl-gear"), "visible"), "a trilha chegou: o botão aparece");
  await late.page.evaluate(() => document.querySelector("video track").remove());
  check(await settles(late.page.locator(".pl-gear"), "hidden"), "a trilha saiu: o botão some de novo");
  check(late.problems.length === 0, "sem erro de JavaScript");
  await late.page.close();
} finally {
  await browser.close();
}

if (failures.length) {
  console.error(`\nFALHOU: ${failures.length} verificação(ões).`);
  process.exit(1);
}
console.log("\nOK: o botão de configurações aparece só quando o menu tem algo.");
