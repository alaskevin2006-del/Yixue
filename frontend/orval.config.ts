import { defineConfig } from "orval";

export default defineConfig({
  yixue: {
    input: { target: "../openapi.json", filters: { tags: ["v1"] } },
    output: {
      target: "./src/api/generated/api.ts",
      client: "fetch",
      mode: "single",
      clean: true,

      override: {
        mutator: { path: "./src/api/transport.ts", name: "apiFetch" },
        fetch: { includeHttpResponseReturnType: false },
        operations: {
          getFileContentByToken: {
            mutator: { path: "./src/api/transport.ts", name: "binaryFetch" },
          },
        },
      },
    },
  },
});
