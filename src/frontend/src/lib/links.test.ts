import { safeHref } from "./links";

describe("safeHref", () => {
  it("allows http and https", () => {
    expect(safeHref("https://example.test/a?b=1")).toBe("https://example.test/a?b=1");
    expect(safeHref("http://example.test")).toBe("http://example.test");
  });

  it("refuses every scheme that executes when clicked", () => {
    for (const url of [
      "javascript:alert(1)",
      "JavaScript:alert(1)",
      " javascript:alert(1)",
      "data:text/html,<script>alert(1)</script>",
      "vbscript:msgbox(1)",
      "file:///etc/passwd",
    ]) {
      expect(safeHref(url)).toBeNull();
    }
  });

  it("refuses what is not a URL, and nothing at all", () => {
    for (const url of ["", "   ", "/relative", "//example.test", "example.test", null, undefined]) {
      expect(safeHref(url)).toBeNull();
    }
  });
});
