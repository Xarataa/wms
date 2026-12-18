/**
 * BR-97: the damage photo is a live frame, never a file. Doc 05 §2.8.
 *
 * **This tests an absence**, which is the only shape this rule has. BR-29 could
 * require a photo; it could not require the photo to be of the thing in front
 * of the picker. What guarantees that now is that no file input exists on the
 * path — so the only way to produce an image is to point the camera and press
 * the shutter.
 *
 * An absence is exactly the kind of rule that comes back by accident. Somebody
 * adding "let them upload one, just for the office" would be making a business
 * decision, and this is where it fails so that it has to be made on purpose.
 * Doc 06 §1 lists `BR-84` as the other rule of this shape — no sound on a
 * scan — and notes that what actually guarantees it is that nothing in this app
 * constructs an `Audio`. Same reasoning, made checkable.
 *
 * Source text rather than a rendered component: the picker suite runs in Node
 * with no DOM (`vitest.config.ts`), and the property is about what the file
 * contains, not about what a render happens to produce for one set of props.
 */

import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

const HERE = dirname(fileURLToPath(import.meta.url));

/** Every file a damage photo passes through on its way to the server. */
const PHOTO_PATH = [
  join(HERE, "PhotoCapture.tsx"),
  join(HERE, "..", "app", "returns", "page.tsx"),
];

function source(path: string): string {
  return readFileSync(path, "utf8");
}

/**
 * Comments discuss the input that used to be here, and that prose is the most
 * valuable part of the change — so the check reads code with the comments
 * stripped rather than the raw text. The same trade `eslint-design-rules.mjs`
 * makes in the other direction, and for the same reason.
 */
function code(path: string): string {
  return source(path)
    .replace(/\/\*[\s\S]*?\*\//g, "")
    .replace(/^\s*\/\/.*$/gm, "");
}

describe("BR-97: the photo is taken, not chosen", () => {
  it.each(PHOTO_PATH)("has no file input in %s", (path) => {
    const body = code(path);

    expect(body).not.toMatch(/type\s*=\s*["']file["']/);
    // `capture` was the old hint, and a hint is what failed: a browser is free
    // to ignore it and offer the gallery anyway.
    expect(body).not.toMatch(/\bcapture\s*=/);
    // `accept="image/*"` only ever appears on a file picker.
    expect(body).not.toMatch(/accept\s*=\s*["']image/);
  });

  it("draws the photo from a live video frame", () => {
    const body = code(join(HERE, "PhotoCapture.tsx"));

    // The three that together mean "this image came from the camera, now":
    // a stream was requested, a frame was drawn, and bytes came out of the
    // canvas rather than off the disk.
    expect(body).toContain("getUserMedia");
    expect(body).toContain("drawImage");
    expect(body).toContain("toBlob");
  });

  it("releases the camera once the photo is taken", () => {
    /**
     * Not only battery. The `<video>` element and the camera are shared
     * resources and this app has four defects on record from holding them too
     * long (doc 06 §5) — a camera left running behind a form is the same
     * mistake with a longer fuse.
     */
    const body = code(join(HERE, "PhotoCapture.tsx"));

    expect(body).toContain("track.stop()");
    // The camera is wanted only while there is no photo, which is what makes
    // the release automatic rather than something a caller has to remember.
    expect(body).toContain("const wanted = photo === null");
  });
});
