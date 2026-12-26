import { afterEach, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";
import { GET, POST } from "../src/app/api/[...path]/route";

const origin = "http://localhost:3000";
afterEach(() => {
  vi.unstubAllGlobals();
});

it("does not query FastAPI for guests", async () => {
  const send = vi.fn();
  vi.stubGlobal("fetch", send);
  const response = await GET(new NextRequest(origin + "/api/session"));
  expect(await response.json()).toBeNull();
  expect(send).not.toHaveBeenCalled();
});

it("rotates cookies before retrying an expired session", async () => {
  const send = vi
    .fn()
    .mockResolvedValueOnce(Response.json({}, { status: 401 }))
    .mockResolvedValueOnce(
      Response.json({
        access_token: "fresh",
        refresh_token: "rotated",
        expires_in: 60,
      }),
    )
    .mockResolvedValueOnce(Response.json({ city: "Pune" }));
  vi.stubGlobal("fetch", send);
  const response = await GET(
    new NextRequest(origin + "/api/session", {
      headers: { cookie: "tg=old; tg-refresh=renew" },
    }),
  );
  expect(await response.json()).toEqual({ city: "Pune" });
  expect(send.mock.calls[1][0]).toMatch(/\/api\/auth\/refresh$/);
  expect(send.mock.calls[2][1].headers.Authorization).toBe("Bearer fresh");
  expect(response.cookies.get("tg")?.httpOnly).toBe(true);
  expect(response.cookies.get("tg-refresh")?.value).toBe("rotated");
});

it("does not issue a session before email verification", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue(Response.json({ confirmation_required: true })),
  );
  const response = await POST(
    new NextRequest(origin + "/api/auth/register", {
      method: "POST",
      headers: { origin },
      body: "{}",
    }),
  );
  expect(await response.json()).toEqual({
    signedIn: false,
    confirmationRequired: true,
  });
  expect(response.cookies.getAll()).toHaveLength(0);
});

it("clears the local demo without revoking a provider session", async () => {
  const send = vi.fn();
  vi.stubGlobal("fetch", send);
  const response = await POST(
    new NextRequest(origin + "/api/auth/logout", {
      method: "POST",
      headers: { origin, cookie: "tg=demo" },
    }),
  );
  expect(response.cookies.get("tg")?.value).toBe("");
  expect(send).not.toHaveBeenCalled();
});

it("blocks cross-origin writes", async () => {
  const response = await POST(
    new NextRequest(origin + "/api/cart/add", {
      method: "POST",
      headers: { origin: "https://example.invalid" },
    }),
  );
  expect(response.status).toBe(403);
});

it("forwards order events without proxy buffering or transformation", async () => {
  const body = 'data: {"status":"ACCEPTED"}\n\n';
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue(
      new Response(body, { headers: { "Content-Type": "text/event-stream" } }),
    ),
  );
  const response = await GET(new NextRequest(origin + "/api/orders/1/stream"));
  expect(response.headers.get("Cache-Control")).toBe("no-store, no-transform");
  expect(response.headers.get("X-Accel-Buffering")).toBe("no");
  expect(await response.text()).toBe(body);
});
