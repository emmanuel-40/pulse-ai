import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: [
      // @ricky0123/vad-web pulls in the full ONNX runtime (the WebGPU/JSEP
      // build: ~417KB of JS plus a 29MB wasm). Silero VAD only needs plain
      // CPU inference, so the "wasm" build (77KB + 15MB wasm) is plenty.
      { find: /^onnxruntime-web$/, replacement: "onnxruntime-web/wasm" },
    ],
  },
  worker: {
    // The voice-trim worker is loaded with `type: "module"`.
    format: "es",
  },
  server: {
    port: 5173,
  },
});
