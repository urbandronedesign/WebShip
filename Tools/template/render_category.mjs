// Renders Tools/template/category.svg to Plugins/WebShip/Templates/Media/WebShip_2x.png (the Project Browser tile).
// Uses sharp from Tools/three/node_modules (setup-pc.ps1 installs it). Run: node Tools/template/render_category.mjs
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
import path from "node:path";

const here = path.dirname(fileURLToPath(import.meta.url));
const require = createRequire(path.join(here, "..", "three", "package.json"));
const sharp = require("sharp");
const out = path.join(here, "..", "..", "Plugins", "WebShip", "Templates", "Media", "WebShip_2x.png");
await sharp(path.join(here, "category.svg")).resize(600, 200).png({ compressionLevel: 9 }).toFile(out);
console.log("wrote " + out);
