import { describe, expect, it } from "vitest";

import vercel from "../../../vercel.json";
import headers from "../security-headers.json";

describe("hosting configuration", () => {
  it("sends the same security headers in production as in the end-to-end tests", () => {
    const pages = vercel.headers.find((h) => h.source === "/((?!api/).*)");
    const sent = Object.fromEntries((pages?.headers ?? []).map(({ key, value }) => [key, value]));
    expect(sent).toMatchObject(headers);
    expect(sent["Strict-Transport-Security"]).toContain("max-age=");
  });

  it("forwards the API before falling back to the app, so cookies stay on one origin", () => {
    expect(vercel.rewrites[0]?.source).toBe("/api/:path*");
    expect(vercel.rewrites[0]?.destination).toMatch(/^https:\/\/.+\/api\/:path\*$/);
    expect(vercel.rewrites[1]?.destination).toBe("/index.html");
  });
});
