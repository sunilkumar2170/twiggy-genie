import { NextRequest, NextResponse } from "next/server";
const production =
  process.env.NODE_ENV === "production" || !!process.env.VERCEL;
const base =
  process.env.INTERNAL_API_URL || (production ? "" : "http://127.0.0.1:8000");
function publicOrigin(value?: string) {
  if (!value || !URL.canParse(value)) return false;
  const url = new URL(value);
  return (
    url.protocol === "https:" &&
    url.origin === value &&
    /^[a-z0-9.-]+\.[a-z]{2,}$/.test(url.hostname) &&
    !/\.(local|localhost)$/.test(url.hostname)
  );
}
async function handle(req: NextRequest) {
  if (
    !base ||
    (production &&
      (process.env.VERCEL || process.env.TWIGGY_LOCAL !== "1") &&
      (!publicOrigin(base) || !publicOrigin(process.env.SITE_ORIGIN)))
  )
    return NextResponse.json(
      { detail: "Server configuration unavailable" },
      { status: 503 },
    );
  const sessionCheck =
    req.method === "GET" && req.nextUrl.pathname === "/api/session";
  const path = sessionCheck ? "/api/profile" : req.nextUrl.pathname;
  if (!/^\/api\/[a-zA-Z0-9/-]+$/.test(path))
    return new NextResponse(null, { status: 400 });
  if (
    req.method !== "GET" &&
    process.env.VERCEL &&
    req.headers.get("origin") !== process.env.SITE_ORIGIN
  )
    return NextResponse.json({ detail: "Invalid origin" }, { status: 403 });
  if (
    req.method !== "GET" &&
    req.headers.get("origin") !== req.nextUrl.origin &&
    req.headers.get("origin") !== process.env.SITE_ORIGIN
  )
    return NextResponse.json({ detail: "Invalid origin" }, { status: 403 });
  const logout = path === "/api/auth/logout";
  const login = [
    "/api/auth/login",
    "/api/auth/register",
    "/api/eval/token",
  ].includes(path);
  const token = req.cookies.get("tg")?.value;
  const refresh = req.cookies.get("tg-refresh")?.value;
  function signedOut() {
    const response = NextResponse.json(logout ? { ok: true } : null, {
      headers: { "Cache-Control": "no-store" },
    });
    response.cookies.delete("tg");
    response.cookies.delete("tg-refresh");
    return response;
  }
  if (sessionCheck && !token && !refresh)
    return NextResponse.json(null, {
      headers: { "Cache-Control": "no-store" },
    });
  if (logout && !refresh) return signedOut();
  const opts = {
    httpOnly: true,
    sameSite: "lax" as const,
    secure: !!process.env.VERCEL || req.nextUrl.protocol === "https:",
    path: "/",
  };
  const body = req.method === "GET" ? undefined : await req.text();
  async function send(access?: string) {
    return fetch(base + path + req.nextUrl.search, {
      body,
      method: req.method,
      cache: "no-store",
      signal: req.signal,
      headers: {
        "Content-Type": "application/json",
        ...(access ? { Authorization: "Bearer " + access } : {}),
      },
    });
  }
  try {
    let res =
      !login && !token && refresh
        ? undefined
        : await send(login ? undefined : token);
    let session;
    if (!login && refresh && (!res || res.status === 401)) {
      const r = await fetch(base + "/api/auth/refresh", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ refresh_token: refresh }),
      });
      if (r.ok) {
        session = await r.json();
        res = await send(session.access_token);
      } else if (r.status === 401) {
        if (sessionCheck || logout) return signedOut();
        res = await send();
      } else res = r;
    }
    if (!res) throw new Error("No upstream response");
    if (sessionCheck && res.status === 401) return signedOut();
    if (login && res.ok) session = await res.json();
    const response = logout
      ? res.ok
        ? signedOut()
        : NextResponse.json(
            { detail: "Signed out locally. Provider sign-out failed." },
            { status: res.status },
          )
      : login && res.ok
        ? NextResponse.json({
            signedIn: Boolean(session.token || session.access_token),
            confirmationRequired: Boolean(session.confirmation_required),
          })
        : new NextResponse(res.body, {
            status: res.status,
            headers: {
              "content-type":
                res.headers.get("content-type") || "application/json",
              "cache-control": "no-store",
            },
          });
    if (logout) {
      response.cookies.delete("tg");
      response.cookies.delete("tg-refresh");
    } else if (session && (session.token || session.access_token)) {
      response.cookies.set("tg", session.token || session.access_token, {
        ...opts,
        maxAge: session.expires_in || 3600,
      });
      if (session.refresh_token)
        response.cookies.set("tg-refresh", session.refresh_token, {
          ...opts,
          maxAge: 604800,
        });
      else response.cookies.delete("tg-refresh");
    }
    if (response.headers.get("content-type")?.startsWith("text/event-stream")) {
      response.headers.set("Cache-Control", "no-store, no-transform");
      response.headers.set("X-Accel-Buffering", "no");
    } else {
      response.headers.set("Cache-Control", "no-store");
    }
    return response;
  } catch {
    const failed = NextResponse.json(
      { detail: "Service unavailable. Please retry." },
      { status: 503 },
    );
    if (logout) {
      failed.cookies.delete("tg");
      failed.cookies.delete("tg-refresh");
    }
    return failed;
  }
}
export {
  handle as GET,
  handle as POST,
  handle as PUT,
  handle as PATCH,
  handle as DELETE,
};
