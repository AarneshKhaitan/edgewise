import "@testing-library/jest-dom/vitest";
import { configure } from "@testing-library/react";
import { afterEach, vi } from "vitest";

// The default 1 s wait for findBy/waitFor failed a different evaluation test on each run when
// the suite shared the machine with the API, worker and dev server; 5 s still fails fast on a
// genuinely missing element.
configure({ asyncUtilTimeout: 5000 });

afterEach(() => {
  vi.unstubAllGlobals(); // each test installs its own fetch; never leak one into the next
});
