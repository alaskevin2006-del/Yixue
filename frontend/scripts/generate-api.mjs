import { readFile, writeFile, rm, readdir } from "node:fs/promises";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { join } from "node:path";
const cwd = fileURLToPath(new URL("../", import.meta.url));
const directory = join(cwd, "src/api/generated");
const check = process.argv.includes("--check");
async function snapshot() {
  const files = await readdir(directory).catch(() => []);
  return new Map(
    await Promise.all(
      files
        .sort()
        .map(async (name) => [name, await readFile(join(directory, name))]),
    ),
  );
}
const before = check ? await snapshot() : undefined;
function run(script, args) {
  const result = spawnSync(process.execPath, [join(cwd, script), ...args], {
    cwd,
    stdio: "inherit",
  });
  if (result.status !== 0)
    throw new Error("Contract generation command failed");
}
try {
  run("node_modules/orval/dist/bin/orval.mjs", ["--config", "orval.config.ts"]);
  run("node_modules/prettier/bin/prettier.cjs", [
    "--write",
    "src/api/generated/api.ts",
  ]);
  if (check) {
    const after = await snapshot();
    if (
      after.size !== before.size ||
      [...after].some(([name, bytes]) => !before.get(name)?.equals(bytes))
    )
      throw new Error(
        "Generated API drift: run npm run api:generate and review the diff.",
      );
    console.log(
      "Generated API reproducibility: PASS (checked against committed/worktree bytes)",
    );
  }
} finally {
  if (before) {
    for (const name of await readdir(directory))
      await rm(join(directory, name));
    for (const [name, bytes] of before)
      await writeFile(join(directory, name), bytes);
  }
}
