import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

// D-7 / BR-01: nothing in the UI may read as advice to act on a price. A grep, so it runs on every
// build rather than waiting for a reviewer to notice. Whole-word matches only ("between" is fine).
const FORBIDDEN = /\b(opportunit\w*|profit\w*|bet|bets|betting|wager\w*|stake|stakes|staking|arbitrage|arb|sure[- ]thing|guaranteed|place an? order|buy|sell)\b/i;

function sourceFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return name === "test" ? [] : sourceFiles(path);
    return /\.(tsx?|css)$/.test(name) && !/\.test\./.test(name) ? [path] : [];
  });
}

describe("neutral, analytical language (BR-01)", () => {
  it("uses no wording that suggests acting on a price", () => {
    const offenders: string[] = [];
    for (const file of sourceFiles(join(__dirname, ".."))) {
      readFileSync(file, "utf8")
        .split("\n")
        .forEach((line, i) => {
          if (line.trim().startsWith("//") || line.trim().startsWith("*")) return; // comments explain the rule
          const hit = line.match(FORBIDDEN);
          if (hit) offenders.push(`${file}:${i + 1}: ${hit[0]}`);
        });
    }
    expect(offenders).toEqual([]);
  });

  // C-10 and B10-2 (WAVE-04): no claim of calibrated significance or final accuracy, and no
  // multiple-agent compliance claim, until the evidence exists. Saying it is NOT calibrated is fine.
  const CLAIMS = /\b(statistically significant|significant at|calibrated (?:significance|threshold)|validated accuracy|multi[- ]?agent)\b/i; // a class: this file never spells the phrase

  it("makes no significance, accuracy or agent-pipeline claim (C-10, B10-2)", () => {
    const offenders: string[] = [];
    for (const file of sourceFiles(join(__dirname, ".."))) {
      readFileSync(file, "utf8")
        .split("\n")
        .forEach((line, i) => {
          if (line.trim().startsWith("//") || line.trim().startsWith("*")) return;
          if (/\bno calibrated significance\b|\bnot (?:been )?calibrated\b/i.test(line)) return; // the disclaimer itself
          const hit = line.match(CLAIMS);
          if (hit) offenders.push(`${file}:${i + 1}: ${hit[0]}`);
        });
    }
    expect(offenders).toEqual([]);
    expect("a statistically significant gap").toMatch(CLAIMS);
  });

  it("flags the words it is meant to (the check itself works)", () => {
    for (const phrase of ["a profit opportunity", "place a bet", "stake 10", "guaranteed arbitrage", "buy now"]) {
      expect(phrase).toMatch(FORBIDDEN);
    }
    expect("the gap between the venues").not.toMatch(FORBIDDEN);
  });
});
