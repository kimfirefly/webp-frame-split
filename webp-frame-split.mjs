#!/usr/bin/env node
// Zero-dependency Node wrapper for webp_frame_split.py.
// Modes:
//   node webp-frame-split.mjs [--python <exe>] probe <input>
//   node webp-frame-split.mjs [--python <exe>] split <input> [out_dir] [options]
//   node webp-frame-split.mjs [--python <exe>] --mcp
// Python interpreter lookup order:
//   --python <exe>  >  WEBP_FRAME_SPLIT_PYTHON  >  PYTHON  >  python3 (POSIX) / python (Windows)

import { spawn } from "node:child_process";
import { existsSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));
const SCRIPT_PATH = join(HERE, "webp_frame_split.py");
const PROBE_TIMEOUT_MS = 120_000;
const SPLIT_TIMEOUT_MS = 300_000;

function usage() {
  return [
    "Usage:",
    "  node webp-frame-split.mjs [--python <exe>] probe <input>",
    "  node webp-frame-split.mjs [--python <exe>] split <input> [out_dir] [options]",
    "  node webp-frame-split.mjs [--python <exe>] --mcp",
    "",
    "Options (CLI mode are passed straight to webp_frame_split.py):",
    "  --python <exe>   Python interpreter with Pillow installed",
    "                   (env: WEBP_FRAME_SPLIT_PYTHON, then PYTHON)",
    "  --mcp            run a newline-delimited JSON-RPC stdio MCP server",
    "  --help           show this help",
    "",
    "Split options: --format png|jpg|jpeg|webp --quality 1-100 --start N --max N",
    "               --prefix TEXT --overwrite --no-manifest",
    "",
  ].join("\n");
}

export function extractNodeOptions(argv) {
  const defaultPython =
    process.env.WEBP_FRAME_SPLIT_PYTHON ||
    process.env.PYTHON ||
    (process.platform === "win32" ? "python" : "python3");
  let pythonBin = defaultPython;
  let mcp = false;
  let help = false;
  const rest = [];

  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg === "--python") {
      if (i + 1 >= argv.length || !argv[i + 1]) {
        throw new Error("--python requires an interpreter command or path");
      }
      pythonBin = argv[i + 1];
      i += 1;
    } else if (arg.startsWith("--python=")) {
      pythonBin = arg.slice("--python=".length);
      if (!pythonBin) throw new Error("--python requires an interpreter command or path");
    } else if (arg === "--mcp") {
      mcp = true;
    } else if (arg === "--help" || arg === "-h") {
      help = true;
    } else {
      rest.push(arg);
    }
  }
  return { pythonBin, mcp, help, rest };
}

export function runPython(pythonBin, pyArgs, timeoutMs = PROBE_TIMEOUT_MS) {
  return new Promise((resolvePromise) => {
    let settled = false;
    let child;
    let timer = null;
    const finish = (result) => {
      if (settled) return;
      settled = true;
      if (timer) clearTimeout(timer);
      resolvePromise(result);
    };

    try {
      child = spawn(pythonBin, [SCRIPT_PATH, ...pyArgs], {
        windowsHide: true,
        stdio: ["ignore", "pipe", "pipe"],
      });
    } catch (err) {
      finish({ code: -1, stdout: "", stderr: "", error: String(err?.message || err) });
      return;
    }

    let stdout = "";
    let stderr = "";
    timer = setTimeout(() => {
      try {
        child.kill("SIGKILL");
      } catch {}
      finish({
        code: -1,
        stdout,
        stderr,
        error: `Python process timed out after ${timeoutMs} ms`,
      });
    }, timeoutMs);

    child.stdout.on("data", (chunk) => {
      stdout += chunk.toString("utf8");
    });
    child.stderr.on("data", (chunk) => {
      stderr += chunk.toString("utf8");
    });
    child.on("error", (err) => {
      finish({
        code: -1,
        stdout,
        stderr,
        error: `failed to start Python interpreter ${JSON.stringify(pythonBin)}: ${err.message}`,
      });
    });
    child.on("close", (code) => {
      finish({ code: code ?? -1, stdout, stderr, error: null });
    });
  });
}

function formatFailure(r) {
  if (r.error) return r.error;
  const lines = r.stderr.trim().split(/\n/).filter(Boolean);
  return lines.length ? lines.slice(-3).join(" | ") : `Python exited with code ${r.code}`;
}

function buildSplitArgs(a) {
  const args = [String(a.path)];
  if (a.out_dir !== undefined && a.out_dir !== null) args.push(String(a.out_dir));
  if (a.format !== undefined) args.push("--format", String(a.format));
  if (a.quality !== undefined) args.push("--quality", String(a.quality));
  if (a.max_frames !== undefined) args.push("--max", String(a.max_frames));
  if (a.start !== undefined) args.push("--start", String(a.start));
  if (a.prefix !== undefined) args.push("--prefix", String(a.prefix));
  if (a.overwrite) args.push("--overwrite");
  if (a.no_manifest) args.push("--no-manifest");
  return args;
}

const MCP_TOOLS = [
  {
    name: "probe_frames",
    description:
      "Inspect an animated WebP, GIF, APNG, or static image and return JSON metadata including frame count, per-frame durations in ms, loop count (0 = infinite), and dimensions. Writes no files.",
    inputSchema: {
      type: "object",
      properties: {
        path: { type: "string", description: "Path to the input image file" },
      },
      required: ["path"],
    },
  },
  {
    name: "split_frames",
    description:
      "Export frames from an animated WebP, GIF, APNG (or single frame from a static image) to an output directory. Returns JSON with output file names and durations. Never deletes unrelated files; existing target files are only replaced when overwrite is true.",
    inputSchema: {
      type: "object",
      properties: {
        path: { type: "string", description: "Path to the input image file" },
        out_dir: {
          type: "string",
          description: "Output directory (default: <input_stem>_frames next to the input file)",
        },
        format: { type: "string", enum: ["png", "jpg", "jpeg", "webp"], description: "Output format, default png" },
        quality: { type: "number", description: "JPEG/WebP quality 1-100, default 90" },
        start: { type: "number", description: "0-based first frame index, default 0" },
        max_frames: { type: "number", description: "Maximum frames to export from start; 0 = all" },
        prefix: { type: "string", description: "File-name prefix, default frame" },
        overwrite: {
          type: "boolean",
          description: "Overwrite colliding output files (never deletes other files in the directory). Default false",
        },
        no_manifest: { type: "boolean", description: "Skip writing manifest.json. Default false" },
      },
      required: ["path"],
    },
  },
];

async function callMcpTool(name, args, pythonBin) {
  if (name === "probe_frames") {
    if (!args || typeof args.path !== "string" || !args.path) {
      return { isError: true, text: "path is required and must be a non-empty string" };
    }
    const r = await runPython(pythonBin, ["probe", args.path], PROBE_TIMEOUT_MS);
    if (r.code !== 0) return { isError: true, text: formatFailure(r) };
    return { isError: false, text: r.stdout.trim() };
  }
  if (name === "split_frames") {
    if (!args || typeof args.path !== "string" || !args.path) {
      return { isError: true, text: "path is required and must be a non-empty string" };
    }
    const r = await runPython(pythonBin, ["split", ...buildSplitArgs(args)], SPLIT_TIMEOUT_MS);
    if (r.code !== 0) return { isError: true, text: formatFailure(r) };
    return { isError: false, text: r.stdout.trim() };
  }
  return { isError: true, text: `unknown tool: ${String(name)}`, protocolError: true };
}

export async function runMcpServer(pythonBin, inputStream = process.stdin, outputStream = process.stdout) {
  let buffer = "";
  const pending = new Set();

  const send = (message) => {
    outputStream.write(JSON.stringify(message) + "\n");
  };

  const handleLine = async (line) => {
    let req;
    try {
      req = JSON.parse(line);
    } catch {
      return;
    }
    if (!req || typeof req !== "object") return;
    const { id, method, params } = req;
    const hasId = id !== undefined && id !== null;

    if (method === "initialize") {
      send({
        jsonrpc: "2.0",
        id: hasId ? id : null,
        result: {
          protocolVersion: params?.protocolVersion || "2024-11-05",
          capabilities: { tools: {} },
          serverInfo: { name: "webp-frame-split", version: "1.0.0" },
        },
      });
      return;
    }
    if (method === "ping" && hasId) {
      send({ jsonrpc: "2.0", id, result: {} });
      return;
    }
    if (method === "tools/list" && hasId) {
      send({ jsonrpc: "2.0", id, result: { tools: MCP_TOOLS } });
      return;
    }
    if (method === "tools/call" && hasId) {
      const result = await callMcpTool(params?.name, params?.arguments || {}, pythonBin);
      if (result.protocolError) {
        send({ jsonrpc: "2.0", id, error: { code: -32602, message: result.text } });
      } else {
        send({
          jsonrpc: "2.0",
          id,
          result: { content: [{ type: "text", text: result.text }], isError: result.isError },
        });
      }
      return;
    }
    if (hasId) {
      send({ jsonrpc: "2.0", id, error: { code: -32601, message: `method not found: ${String(method)}` } });
    }
  };

  inputStream.setEncoding("utf8");
  inputStream.on("data", (chunk) => {
    buffer += chunk;
    let idx;
    while ((idx = buffer.indexOf("\n")) >= 0) {
      const line = buffer.slice(0, idx).trim();
      buffer = buffer.slice(idx + 1);
      if (line) {
        const task = handleLine(line);
        pending.add(task);
        task.finally(() => pending.delete(task));
      }
    }
  });

  await new Promise((resolvePromise) => inputStream.on("end", resolvePromise));
  while (pending.size) {
    await Promise.all([...pending]);
  }
}

export async function main(argv = process.argv.slice(2)) {
  if (!existsSync(SCRIPT_PATH)) {
    process.stderr.write(`error: Python script not found next to wrapper: ${SCRIPT_PATH}\n`);
    return 1;
  }

  let opts;
  try {
    opts = extractNodeOptions(argv);
  } catch (err) {
    process.stderr.write(`error: ${err.message}\n`);
    return 2;
  }

  if (opts.mcp) {
    await runMcpServer(opts.pythonBin);
    return 0;
  }
  if (opts.help) {
    process.stdout.write(usage());
    return 0;
  }
  if (opts.rest.length === 0) {
    process.stderr.write(usage());
    return 2;
  }

  const cmd = opts.rest[0];
  const timeoutMs = cmd === "split" ? SPLIT_TIMEOUT_MS : PROBE_TIMEOUT_MS;
  const r = await runPython(opts.pythonBin, opts.rest, timeoutMs);
  if (r.stdout) process.stdout.write(r.stdout);
  if (r.stderr) process.stderr.write(r.stderr);
  if (r.error) {
    process.stderr.write(`error: ${r.error}\n`);
    return 1;
  }
  return r.code === 0 ? 0 : r.code;
}

if (process.argv[1] && pathToFileURL(resolve(process.argv[1])).href === import.meta.url) {
  main().then((code) => {
    process.exitCode = code;
  });
}
