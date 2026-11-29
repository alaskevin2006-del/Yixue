import { build } from "esbuild";
import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { spawnSync } from "node:child_process";
const cwd = fileURLToPath(new URL("../", import.meta.url));
const dir = await mkdtemp(join(tmpdir(), "yixue-api-test-"));
try {
  const outfile = join(dir, "api.test.mjs");
  await build({
    absWorkingDir: cwd,
    entryPoints: ["tests/api-transport.test.ts"],
    outfile,
    bundle: true,
    platform: "node",
    format: "esm",
    define: {
      "import.meta.env.DEV": "false",
      "import.meta.env.VITE_ENABLE_MOCKS": '"false"',
    },
  });
  const result = spawnSync(process.execPath, ["--test", outfile], {
    cwd,
    stdio: "inherit",
  });
  process.exitCode = result.status ?? 1;
} finally {
  await rm(dir, { recursive: true, force: true });
}
