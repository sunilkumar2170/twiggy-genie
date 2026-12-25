import type { Cart, Dish } from "@/types/shop";
export type Entry = {
  role: "user" | "assistant";
  text: string;
  id?: string;
  session_id?: string;
  order_id?: string;
  choices?: (Dish & { quantity: number })[];
  quote?: Cart;
  approval?: "confirm" | "budget" | "high";
  kind?: string;
  tools?: string[];
};
export const activities: Record<string, string> = {
  search_restaurants: "Searching nearby restaurants",
  get_menu: "Checking dishes and allergens",
  view_cart: "Checking your cart",
  add_to_cart: "Updating your cart",
  preview_order: "Preparing order preview",
  place_order: "Placing your order",
  track_order: "Tracking delivery",
  cancel_order: "Checking cancellation",
};
type Event = {
  message?: Entry;
  progress?: string;
  tool?: string;
  error?: string;
};
export async function sendTurn(
  text: string,
  session_id: string | undefined,
  reply_to: string | undefined,
  progress: (s: string) => void,
) {
  const response = await fetch("/api/agent/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text, session_id, reply_to }),
    signal: AbortSignal.timeout(75000),
  });
  if (!response.ok || !response.body)
    throw new Error(
      (await response.json().catch(() => null))?.detail ||
        "Genie is unavailable. Check the cart before trying again.",
    );
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let pending = "",
    answer: Entry | undefined;
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    const events = (pending + value).split("\n\n");
    pending = events.pop() || "";
    for (const event of events) {
      if (!event.startsWith("data: ")) continue;
      const x = JSON.parse(event.slice(6)) as Event;
      if (x.error) throw new Error(x.error);
      if (x.tool) progress(activities[x.tool] || "Checking the menu");
      if (x.progress) progress(x.progress);
      if (x.message) answer = x.message;
    }
  }
  if (!answer)
    throw new Error(
      "Connection interrupted. Check orders and cart before retrying.",
    );
  return answer;
}
