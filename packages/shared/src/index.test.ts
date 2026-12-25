import { describe, expect, it } from "vitest";

import { ERROR_CODES, hasRole, isApiErrorBody, READINESS_CHECK_LABELS } from "./index";

describe("isApiErrorBody", () => {
  it("accepts the API error envelope", () => {
    expect(
      isApiErrorBody({ error: { code: "NOT_FOUND", message: "Not found", request_id: "abc12345" } }),
    ).toBe(true);
    expect(
      isApiErrorBody({
        error: {
          code: "VALIDATION_ERROR",
          message: "Invalid",
          request_id: null,
          details: [{ field: "email", location: "body", message: "required" }],
        },
      }),
    ).toBe(true);
  });

  it.each([null, undefined, "error", 42, {}, { error: null }, { error: { code: 1, message: "x" } }, { detail: "x" }])(
    "rejects %j",
    (value) => {
      expect(isApiErrorBody(value)).toBe(false);
    },
  );
});

describe("constants", () => {
  it("lists unique error codes including the catch-all", () => {
    expect(new Set(ERROR_CODES).size).toBe(ERROR_CODES.length);
    expect(ERROR_CODES).toContain("INTERNAL_ERROR");
  });

  it("labels every readiness check", () => {
    expect(Object.keys(READINESS_CHECK_LABELS).sort()).toEqual(["database", "migrations", "pgvector"]);
  });
});

describe("hasRole", () => {
  it("ranks owner > admin > member", () => {
    expect(hasRole("owner", "admin")).toBe(true);
    expect(hasRole("admin", "admin")).toBe(true);
    expect(hasRole("member", "admin")).toBe(false);
    expect(hasRole("admin", "owner")).toBe(false);
    expect(hasRole("member", "member")).toBe(true);
  });
});
