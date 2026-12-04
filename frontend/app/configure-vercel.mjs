import { cp, mkdir, readFile, readdir, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL(".", import.meta.url));
const output = join(root, "dist");
const backend = new URL(process.env.KNN_API_BASE ?? "https://knn-orbit.duckdns.org");
if (backend.protocol !== "https:" || backend.username || backend.password ||
    backend.pathname !== "/" || backend.search || backend.hash) {
  throw new Error("KNN_API_BASE must be an HTTPS origin, e.g. https://api.example.com");
}

await mkdir(output, { recursive: true });
for (const name of await readdir(root)) {
  if (/\.(js|css|svg)$/.test(name)) await cp(join(root, name), join(output, name));
}
const html = await readFile(join(root, "index.html"), "utf8");
const marker = '<meta name="knn-api-base" content="" />';
if (!html.includes(marker)) throw new Error("Missing knn-api-base meta tag");
await writeFile(join(output, "index.html"), html.replace(marker,
  () => `<meta name="knn-api-base" content="${backend.origin}" />`));
