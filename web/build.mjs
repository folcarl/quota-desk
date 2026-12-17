import { build } from "esbuild"
import { mkdir, copyFile } from "node:fs/promises"

await mkdir("../static", {recursive: true})
await build({
  entryPoints: ["src/main.jsx"], outfile: "../static/app.js",
  bundle: true, minify: true, target: ["es2020"],
  legalComments: "eof", define: { "process.env.NODE_ENV": '"production"' },
  logLevel: "info"
})
await copyFile("index.html", "../static/index.html")
