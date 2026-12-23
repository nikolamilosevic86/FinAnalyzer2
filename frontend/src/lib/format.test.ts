/**
 * Unit tests for display formatting helpers (design §5.1.5).
 */
import { describe, expect, it } from "vitest";
import { formatIsoDate } from "./format";

describe("formatIsoDate", () => {
  it("formats a date-only ISO string as that calendar day regardless of the machine time zone", () => {
    expect(formatIsoDate("2026-12-22", { dateStyle: "medium" })).toBe(
      "Dec 22, 2026",
    );
  });

  it("keeps the calendar day for short month/day axis labels", () => {
    expect(
      formatIsoDate("2026-01-01", { month: "short", day: "numeric" }),
    ).toBe("Jan 1");
  });
});
