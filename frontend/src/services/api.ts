export async function api<T>(
  path: string,
  method = "GET",
  data?: unknown,
): Promise<T> {
  const res = await fetch("/api" + path, {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
    cache: "no-store",
  });
  const body = await res.json().catch(() => {
    throw new Error("Unexpected response from the shop. Please retry.");
  });
  if (!res.ok) throw new Error(body.detail || "Request failed");
  return body;
}
