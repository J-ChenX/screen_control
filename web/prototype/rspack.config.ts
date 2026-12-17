import path from "node:path";
import { fileURLToPath } from "node:url";
import { rspack, type Compiler, type Configuration } from "@rspack/core";

const root = path.dirname(fileURLToPath(import.meta.url));
export default {
  context: root,
  mode: "production",
  entry: "./src/pages/index.page.tsx",
  output: {
    path: process.env.IRISE_BUILD_OUTPUT_DIR || path.join(root, "dist"),
    filename: "app.js",
  },
  plugins: [
    {
      apply(compiler: Compiler) {
        compiler.hooks.thisCompilation.tap(
          "StandalonePreview",
          (compilation) => {
            compilation.hooks.processAssets.tap(
              {
                name: "StandalonePreview",
                stage: rspack.Compilation.PROCESS_ASSETS_STAGE_REPORT,
              },
              () => {
                function asset(name: string) {
                  const output = compilation.getAsset(name);
                  if (!output)
                    throw new Error(`Missing preview asset: ${name}`);
                  return output.source;
                }
                const image = asset("assets/desktop-wallpaper.webp")
                  .buffer()
                  .toString("base64");
                const css = String(asset("style.css").source()).replace(
                  /url\(\s*["']?assets\/desktop-wallpaper\.webp["']?\s*\)/g,
                  "var(--preview-wallpaper)",
                );
                const style = `<style>:root{--preview-wallpaper:url(data:image/webp;base64,${image})}
${css}</style>`;
                // Classic inline scripts execute immediately, so install them after the markup.
                const scripts: string[] = [];
                const html = String(asset("index.html").source())
                  .replace(
                    /<link rel="stylesheet" href="style\.css"\s*\/?>/,
                    () => style,
                  )
                  .replace(
                    /<script defer src="([^"]+)"><\/script>/g,
                    (_, name: string) => {
                      const code = String(asset(name).source()).replace(
                        /<\/script/gi,
                        "<\\/script",
                      );
                      scripts.push(`<script>${code}</script>`);
                      return "";
                    },
                  )
                  .replace(
                    "</body>",
                    () => `${scripts.join("\n")}
<!-- ${asset("assets/CREDITS.txt").source()} -->
</body>`,
                  );
                compilation.updateAsset(
                  "index.html",
                  new rspack.sources.RawSource(html),
                );
              },
            );
          },
        );
      },
    },
    new rspack.CopyRspackPlugin({
      patterns: [
        { from: "index.html" },
        { from: "style.css" },
        { from: "diagnostics.js" },
        { from: "assets", to: "assets" },
        { from: "src/data", to: "data" },
        { from: "delivery/artifacts/theme.json", to: "data/theme.json" },
      ],
    }),
  ],
} satisfies Configuration;
