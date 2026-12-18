import { defineConfig } from "vitest/config";

// Só testes unitários em ambiente Node (sem testes de componente no navegador).
export default defineConfig({
  resolve: { tsconfigPaths: true },
  test: {
    environment: "node",
    unstubGlobals: true,
  },
});
