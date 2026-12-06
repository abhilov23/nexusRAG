import { describe, it } from "node:test";
import assert from "node:assert/strict";

import { deriveThreadTitle } from "../lib/chat/title.js";

describe("deriveThreadTitle", () => {
  it("normalizes whitespace and keeps short questions intact", () => {
    assert.equal(deriveThreadTitle("  Where is   auth handled? \n"), "Where is auth handled?");
    assert.equal(deriveThreadTitle("   "), "New chat");
  });

  it("truncates long questions cleanly at 80 characters", () => {
    const longQuestion = "a".repeat(120);
    const title = deriveThreadTitle(longQuestion);
    assert.equal(title.length, 80);
    assert.ok(title.endsWith("…"));
  });
});
