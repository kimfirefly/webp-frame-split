import test from "node:test";
import assert from "node:assert/strict";
import { spawn, spawnSync } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));
const WRAPPER = join(HERE, "..", "webp-frame-split.mjs");
const PYTHON = process.env.WEBP_FRAME_SPLIT_PYTHON || "python";

const root = mkdtempSync(join(tmpdir(), "wfs node "));

test.after(() => {
  rmSync(root, { recursive: true, force: true });
});

const fixtureScript = [
  "import os, sys",
  "from PIL import Image",
  "root = sys.argv[1]",
  "colors = [(255,0,0,255), (0,200,0,128), (0,0,255,64)]",
  "frames = [Image.new('RGBA', (32, 24), c) for c in colors]",
  "frames[0].save(os.path.join(root, 'anim.webp'), 'WEBP', save_all=True, append_images=frames[1:], duration=[100,200,300], loop=0, lossless=True)",
  "Image.new('RGBA', (10, 8), (1,2,3,128)).save(os.path.join(root, 'still.png'), 'PNG')",
  "open(os.path.join(root, 'corrupt.webp'), 'wb').write(bytes(range(256)) * 3)",
  "sub = os.path.join(root, '中文 目录')",
  "os.makedirs(sub, exist_ok=True)",
  "frames[0].save(os.path.join(sub, '动图 测试.webp'), 'WEBP', save_all=True, append_images=frames[1:], duration=[100,200,300], loop=0, lossless=True)",
].join("\n");

const made = spawnSync(PYTHON, ["-B", "-c", fixtureScript, root], {
  encoding: "utf-8",
  timeout: 60_000,
});
assert.equal(made.status, 0, `fixture generation failed: ${made.stderr}`);

function runNode(args, options = {}) {
  return spawnSync(process.execPath, [WRAPPER, ...args], {
    encoding: "utf-8",
    timeout: 60_000,
    ...options,
  });
}

test("--help exits 0 and prints usage", () => {
  const r = runNode(["--help"]);
  assert.equal(r.status, 0, r.stderr);
  assert.match(r.stdout, /--python/);
  assert.match(r.stdout, /--mcp/);
});

test("probe returns JSON with accurate durations and loop=0 (relative input path)", () => {
  const r = runNode(["--python", PYTHON, "probe", "anim.webp"], { cwd: root });
  assert.equal(r.status, 0, r.stderr);
  const info = JSON.parse(r.stdout);
  assert.equal(info.frames, 3);
  assert.deepEqual(info.durations, [100, 200, 300]);
  assert.equal(info.total_duration, 600);
  assert.equal(info.loop, 0);
});

test("split exports frames and manifest, then protects conflicts until --overwrite", () => {
  const outDir = join(root, "node out");
  const first = runNode(["--python", PYTHON, "split", "anim.webp", outDir], { cwd: root });
  assert.equal(first.status, 0, first.stderr);
  const info = JSON.parse(first.stdout);
  assert.equal(info.frames, 3);
  assert.deepEqual(info.durations, [100, 200, 300]);
  for (const name of info.files) {
    assert.ok(existsSync(join(outDir, name)), `missing ${name}`);
  }
  assert.ok(existsSync(join(outDir, "manifest.json")));

  writeFileSync(join(outDir, "unrelated.txt"), "keep", "utf8");
  const blocked = runNode(["--python", PYTHON, "split", "anim.webp", outDir], { cwd: root });
  assert.notEqual(blocked.status, 0);
  assert.match(blocked.stderr, /already exist/);

  const overwritten = runNode(
    ["--python", PYTHON, "split", "anim.webp", outDir, "--overwrite"],
    { cwd: root },
  );
  assert.equal(overwritten.status, 0, overwritten.stderr);
  assert.equal(readFileSync(join(outDir, "unrelated.txt"), "utf8"), "keep");
});

test("static image splits into one frame via wrapper", () => {
  const outDir = join(root, "still out");
  const r = runNode(["--python", PYTHON, "split", "still.png", outDir, "--format", "jpg"], { cwd: root });
  assert.equal(r.status, 0, r.stderr);
  const info = JSON.parse(r.stdout);
  assert.equal(info.frames, 1);
  assert.equal(info.is_animated, false);
  assert.ok(existsSync(join(outDir, "frame_000.jpg")));
});

test("corrupted input and invalid format exit non-zero with clean stderr", () => {
  const bad = runNode(["--python", PYTHON, "probe", "corrupt.webp"], { cwd: root });
  assert.notEqual(bad.status, 0);
  assert.equal(bad.stdout, "");
  assert.match(bad.stderr, /error:/);

  const badFmt = runNode(
    ["--python", PYTHON, "split", "anim.webp", join(root, "badfmt"), "--format", "bmp"],
    { cwd: root },
  );
  assert.notEqual(badFmt.status, 0);
  assert.equal(existsSync(join(root, "badfmt")), false);
});

test("unicode and space path works through Node wrapper", () => {
  const input = join(root, "中文 目录", "动图 测试.webp");
  const outDir = join(root, "中文 输出");
  const r = runNode(["--python", PYTHON, "split", input, outDir, "--start", "2"], { cwd: root });
  assert.equal(r.status, 0, r.stderr);
  const info = JSON.parse(r.stdout);
  assert.equal(info.frames, 1);
  assert.deepEqual(info.files, ["frame_002.png"]);
});

test("--python overrides bogus env var; WEBP_FRAME_SPLIT_PYTHON works without flag", () => {
  const bogus = join(root, "definitely-missing-python-bin");
  const overridden = runNode(["--python", PYTHON, "probe", "anim.webp"], {
    cwd: root,
    env: { ...process.env, WEBP_FRAME_SPLIT_PYTHON: bogus },
  });
  assert.equal(overridden.status, 0, overridden.stderr);

  const fromEnv = runNode(["probe", "anim.webp"], {
    cwd: root,
    env: { ...process.env, WEBP_FRAME_SPLIT_PYTHON: PYTHON },
  });
  assert.equal(fromEnv.status, 0, fromEnv.stderr);
  assert.equal(JSON.parse(fromEnv.stdout).frames, 3);

  const failedSpawn = runNode(["--python", bogus, "probe", "anim.webp"], {
    cwd: root,
  });
  assert.notEqual(failedSpawn.status, 0);
  assert.match(failedSpawn.stderr, /failed to start Python interpreter/);
});

test("missing input file fails cleanly", () => {
  const r = runNode(["--python", PYTHON, "probe", join(root, "no such file.webp")]);
  assert.notEqual(r.status, 0);
  assert.equal(r.stdout, "");
  assert.match(r.stderr, /does not exist/);
});

test("--mcp stdio JSON-RPC handles initialize, tools/list, probe, split errors, unknown tool", async () => {
  const child = spawn(process.execPath, [WRAPPER, "--python", PYTHON, "--mcp"], {
    cwd: root,
    stdio: ["pipe", "pipe", "pipe"],
  });

  const messages = new Map();
  let buffer = "";
  child.stdout.setEncoding("utf8");
  child.stdout.on("data", (chunk) => {
    buffer += chunk;
    let idx;
    while ((idx = buffer.indexOf("\n")) >= 0) {
      const line = buffer.slice(0, idx).trim();
      buffer = buffer.slice(idx + 1);
      if (!line) continue;
      const msg = JSON.parse(line);
      if (msg.id !== undefined) messages.set(msg.id, msg);
    }
  });

  const expectedIds = [1, 2, 3, 4, 5, 6];
  const requests = [
    { jsonrpc: "2.0", id: 1, method: "initialize", params: { protocolVersion: "2024-11-05" } },
    { jsonrpc: "2.0", method: "notifications/initialized" },
    { jsonrpc: "2.0", id: 2, method: "tools/list" },
    {
      jsonrpc: "2.0",
      id: 3,
      method: "tools/call",
      params: { name: "probe_frames", arguments: { path: join(root, "anim.webp") } },
    },
    {
      jsonrpc: "2.0",
      id: 4,
      method: "tools/call",
      params: {
        name: "split_frames",
        arguments: { path: join(root, "anim.webp"), out_dir: join(root, "mcp out") },
      },
    },
    {
      jsonrpc: "2.0",
      id: 5,
      method: "tools/call",
      params: { name: "split_frames", arguments: { path: join(root, "missing.webp") } },
    },
    {
      jsonrpc: "2.0",
      id: 6,
      method: "tools/call",
      params: { name: "nonexistent_tool", arguments: {} },
    },
  ];
  child.stdin.end(requests.map((r) => JSON.stringify(r)).join("\n") + "\n");

  const deadline = Date.now() + 60_000;
  while (expectedIds.some((id) => !messages.has(id))) {
    if (Date.now() > deadline) {
      child.kill();
      assert.fail(`timed out waiting for MCP replies; got ids ${[...messages.keys()]}`);
    }
    await new Promise((r) => setTimeout(r, 50));
  }

  await new Promise((resolvePromise) => {
    if (child.exitCode !== null) resolvePromise();
    else child.on("close", resolvePromise);
  });

  assert.equal(messages.get(1).result.serverInfo.name, "webp-frame-split");
  assert.equal(messages.get(2).result.tools.length, 2);
  const probePayload = JSON.parse(messages.get(3).result.content[0].text);
  assert.equal(probePayload.frames, 3);
  assert.equal(probePayload.loop, 0);

  assert.equal(messages.get(4).result.isError, false);
  const splitPayload = JSON.parse(messages.get(4).result.content[0].text);
  assert.equal(splitPayload.frames, 3);
  assert.deepEqual(splitPayload.durations, [100, 200, 300]);

  assert.equal(messages.get(5).result.isError, true);
  assert.match(messages.get(5).result.content[0].text, /does not exist/);

  assert.ok(messages.get(6).error || messages.get(6).result?.isError);
});
