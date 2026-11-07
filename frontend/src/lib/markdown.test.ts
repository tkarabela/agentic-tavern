import { describe, expect, test } from "vitest";

import { escapeHtml, markdown } from "./markdown";

describe("markdown", () => {
  test("escapes HTML before adding its own tags", () => {
    expect(markdown("<script>alert(1)</script>")).toBe("<p>&lt;script&gt;alert(1)&lt;/script&gt;</p>");
    expect(escapeHtml(`a & "b"`)).toBe("a &amp; &quot;b&quot;");
  });

  test("bold, italic and speech", () => {
    expect(markdown("**Stop.** She *leans* in, _quiet_.")).toBe(
      "<p><strong>Stop.</strong> She <em>leans</em> in, <em>quiet</em>.</p>",
    );
    expect(markdown(`He says "hello" and “bye”.`)).toBe(
      '<p>He says <span class="speech">&quot;hello&quot;</span> and <span class="speech">“bye”</span>.</p>',
    );
  });

  test("paragraphs and line breaks", () => {
    expect(markdown("one\ntwo\n\n\nthree\r\n")).toBe("<p>one<br>two</p><p>three</p>");
    expect(markdown("")).toBe("");
    expect(markdown(null)).toBe("");
  });

  test("does not italicize across words or inside identifiers", () => {
    expect(markdown("snake_case_name and 2 * 3 * 4")).toBe("<p>snake_case_name and 2 * 3 * 4</p>");
  });

  test("speech does not run across paragraphs", () => {
    expect(markdown(`"Wait\n\nthere"`)).toBe("<p>&quot;Wait</p><p>there&quot;</p>");
  });
});
