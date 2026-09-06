/**
 * Turns the seven supplied IFlowCRM keyframes into the web-optimised WebP
 * layers the landing page composites.
 *
 * The renders share one studio background, so every export is feathered into
 * transparency: the page then supplies its own white / mist ground and the
 * artwork floats on it instead of sitting in a visible rectangle.
 *
 * Run: node scripts/build-landing-assets.mjs
 */
import { mkdir, writeFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import sharp from "sharp";

const here = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(here, "..");
const SRC = path.resolve(ROOT, "../image");
const OUT = path.resolve(ROOT, "public/iflow");

/** Alpha ramp that keeps the centre solid and dissolves the studio edges. */
const radialMask = (size, solid = 0.74) =>
  Buffer.from(
    `<svg xmlns="http://www.w3.org/2000/svg" width="${size}" height="${size}">
       <defs><radialGradient id="g">
         <stop offset="${solid}" stop-color="#fff" stop-opacity="1"/>
         <stop offset="0.93" stop-color="#fff" stop-opacity="0.35"/>
         <stop offset="1" stop-color="#fff" stop-opacity="0"/>
       </radialGradient></defs>
       <rect width="${size}" height="${size}" fill="url(#g)"/>
     </svg>`,
  );

/** Soft rectangular vignette — blurs the frame edge away over `feather` px. */
const featherMask = (w, h, feather) =>
  Buffer.from(
    `<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}">
       <defs><filter id="b" x="-20%" y="-20%" width="140%" height="140%">
         <feGaussianBlur stdDeviation="${feather / 2.5}"/>
       </filter></defs>
       <rect x="${feather}" y="${feather}" width="${w - feather * 2}" height="${h - feather * 2}" fill="#fff" filter="url(#b)"/>
     </svg>`,
  );

async function emit(name, pipeline, quality = 74) {
  const file = path.join(OUT, `${name}.webp`);
  const buf = await pipeline.webp({ quality, effort: 6, alphaQuality: 90 }).toBuffer();
  await writeFile(file, buf);
  const { width, height } = await sharp(buf).metadata();
  console.log(`${name}.webp  ${width}x${height}  ${(buf.length / 1024).toFixed(0)} KB`);
  return { name, width, height };
}

/** Square cut around a point in the 2752x1536 source, faded to a soft disc. */
function disc(src, cx, cy, half, size, solid) {
  return sharp(path.join(SRC, src))
    .extract({ left: cx - half, top: cy - half, width: half * 2, height: half * 2 })
    .resize(size, size)
    .ensureAlpha()
    .composite([{ input: radialMask(size, solid), blend: "dest-in" }]);
}

/** Rectangular cut with its frame edge dissolved. */
function panel(src, region, width) {
  const height = Math.round((region.height / region.width) * width);
  return sharp(path.join(SRC, src))
    .extract(region)
    .resize(width, height)
    .ensureAlpha()
    .composite([{ input: featherMask(width, height, Math.round(width * 0.05)), blend: "dest-in" }]);
}

const FULL = { left: 0, top: 0, width: 2752, height: 1536 };

await mkdir(OUT, { recursive: true });

// 01 — the spark. Small, so it stays a tight disc.
await emit("spark", disc("1.jpg", 1376, 768, 620, 620, 0.5), 78);

// 02 — the AI core itself. Displayed at ~340 CSS px, so 760 covers 2x; the
// small pair serves the CRM hub at ~220.
await emit("core", disc("2.jpg", 1369, 764, 570, 760, 0.72), 78);
await emit("core-sm", disc("2.jpg", 1369, 764, 570, 420, 0.72), 76);

// 03, 05, 06 — the ecosystem keyframes. These sit behind live geometry at
// 20-26% opacity, so they are texture: a lower budget is invisible here.
await emit("network", panel("3.jpg", FULL, 1180), 58);
await emit("knowledge", panel("5.jpg", FULL, 1180), 58);
await emit("ecosystem", panel("6.jpg", FULL, 1180), 58);

// 07 — final hero composition. Cropped to the ecosystem so the headline owns
// the left half of the viewport rather than overlapping the artwork.
await emit("hero", panel("7.jpg", { left: 940, top: 0, width: 1812, height: 1536 }, 1360), 76);
await emit("hero-sm", panel("7.jpg", { left: 940, top: 0, width: 1812, height: 1536 }, 720), 72);

// Social card — opaque, since OG renderers ignore alpha.
await sharp(path.join(SRC, "7.jpg"))
  .resize(1200, 630, { fit: "cover", position: "right" })
  .jpeg({ quality: 82, mozjpeg: true })
  .toFile(path.join(OUT, "og.jpg"));
console.log("og.jpg   1200x630");
