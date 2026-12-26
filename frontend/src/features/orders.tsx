import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { useQuery, useQueryClient, useMutation } from "@tanstack/react-query";
import Link from "next/link";

import { Button } from "@/components/ui/button";
import { api } from "@/services/api";
import { useAction, useData } from "@/hooks/api";
import type { Cart } from "@/types/shop";
export function Breakdown({ cart }: { cart: Cart }) {
  return (
    <div className="stack">
      <h3>{cart.restaurant_name}</h3>
      {cart.items.map((x) => (
        <div className="row justify-between" key={x.id}>
          <span>
            {x.quantity} × {x.name}
          </span>
          <b>₹{x.quantity * x.price}</b>
        </div>
      ))}
      <hr />
      <p>Delivery & fees · ₹{cart.charges}</p>
      <h3>Total ₹{cart.total}</h3>
      <p>
        {cart.eta} min · {cart.address}
      </p>
      {cart.over_budget && (
        <p className="warn">Above your ₹{cart.budget} default budget.</p>
      )}
    </div>
  );
}
export function Basket({ checkout, cart }: { checkout: boolean; cart?: Cart }) {
  const action = useAction();
  const router = useRouter();
  const [key] = useState(() =>
    typeof window === "undefined" ? "" : crypto.randomUUID(),
  );
  const [extra, setExtra] = useState(false);
  const [override, setOverride] = useState(false);

  const review = useMutation({
    mutationFn: () => api<Cart>("/orders/preview", "POST", {}),
    onSuccess: () => {
      setExtra(false);
      setOverride(false);
    },
  });
  const snap = review.data;
  if (!cart)
    return (
      <p className="my-8">Cart unavailable or loading. Refresh to retry.</p>
    );
  if (!cart.items.length)
    return (
      <div className="compact panel stack">
        <h2>Your cart is empty</h2>
        <Link href="/">Explore nearby restaurants →</Link>
      </div>
    );
  return (
    <section className="compact panel stack">
      <h2>{checkout ? "Review your order" : "Your cart"}</h2>
      {!checkout && !cart.group &&
        cart.items.map((x) => (
          <div className="row" key={x.id}>
            <b className="mr-auto">{x.name}</b>
            {[-1, 1].map((delta) => (
              <Button
                key={delta}
                variant="outline"
                aria-label={delta === 1 ? "Increase" : "Decrease"}
                disabled={action.isPending || x.quantity + delta < 1}
                onClick={() =>
                  action.mutate({
                    path: "/cart/items/" + x.id,
                    method: "PATCH",
                    data: { quantity: x.quantity + delta },
                  })
                }
              >
                {delta === 1 ? "+" : "−"}
              </Button>
            ))}
            <button
              disabled={action.isPending}
              onClick={() =>
                action.mutate({ path: "/cart/items/" + x.id, method: "DELETE" })
              }
            >
              Remove
            </button>
          </div>
        ))}
      <Breakdown cart={checkout && snap ? snap : cart} />
      {!checkout && (
        <Button
          variant="outline"
          disabled={action.isPending}
          onClick={() =>
            action.mutate({ path: "/cart/clear", method: "DELETE" })
          }
        >
          Clear cart
        </Button>
      )}
      {!checkout ? (
        <Button asChild>
          <Link href="/checkout">Checkout</Link>
        </Button>
      ) : (
        <>
          <Link href="/profile">Edit delivery details →</Link>
          <Button
            variant="outline"
            disabled={review.isPending}
            onClick={() => review.mutate()}
          >
            {snap ? "Refresh preview" : "Generate secure preview"}
          </Button>
          {snap && (
            <>
              <p>
                Preview valid until{" "}
                {new Date(snap.expires_at).toLocaleTimeString()}
              </p>
              {snap.over_budget && (
                <label className="row">
                  <input
                    type="checkbox"
                    checked={override}
                    onChange={(e) => setOverride(e.target.checked)}
                  />
                  Approve budget override for this order
                </label>
              )}
              {snap.high_value && (
                <label className="row">
                  <input
                    type="checkbox"
                    checked={extra}
                    onChange={(e) => setExtra(e.target.checked)}
                  />
                  I approve this order above ₹2,000
                </label>
              )}
              <Button
                disabled={
                  action.isPending ||
                  review.isPending ||
                  (snap.over_budget && !override) ||
                  (snap.high_value && !extra)
                }
                onClick={() =>
                  action.mutate(
                    {
                      path: "/orders/place",
                      data: {
                        confirmation_id: snap.confirmation_id,
                        idempotency_key: key,
                        confirm: true,
                        approve_budget: override,
                        approve_high_value: extra,
                      },
                    },
                    {
                      onSuccess: (r) =>
                        router.push("/orders/" + (r as Cart).id),
                    },
                  )
                }
              >
                Confirm & place order · ₹{snap.total}
              </Button>
            </>
          )}
        </>
      )}
      {(action.error || review.error) && (
        <p role="alert">{(action.error || review.error)?.message}</p>
      )}
    </section>
  );
}
export function History({ id }: { id?: string }) {
  const client = useQueryClient();
  const orders = useData<Cart[]>("/orders", !id);
  const path = "/orders/" + id;
  const { data: o, error } = useQuery({
    queryKey: [path],
    queryFn: () => api<Cart>(path),
    enabled: !!id,
    retry: false,
    // Some proxies delay stream events. Keep tracking until a terminal state.
    refetchInterval: ({ state }) =>
      state.data && !["DELIVERED", "CANCELLED"].includes(state.data.status)
        ? 6000
        : false,
    structuralSharing: (previous, next) => {
      const before = previous as Cart | undefined;
      const after = next as Cart;
      // An older event or HTTP response can arrive after a newer one.
      return (before?.history?.length ?? 0) > (after.history?.length ?? 0)
        ? before
        : after;
    },
  });
  const finished = o?.status === "DELIVERED" || o?.status === "CANCELLED";
  const action = useAction();
  const router = useRouter();
  const [offline, set] = useState(false);
  useEffect(() => {
    if (!id || finished) return;
    const es = new EventSource("/api" + path + "/stream");
    es.onmessage = (e) => {
      const order: Cart = JSON.parse(e.data);
      client.setQueryData([path], order);
      set(false);
      if (["DELIVERED", "CANCELLED"].includes(order.status)) es.close();
    };
    es.onerror = () => set(true);
    return () => es.close();
  }, [client, id, path, finished]);
  return (
    <div className="compact stack">
      <h2>{id ? "Track order" : "Order history"}</h2>
      {offline && !finished && <p>Reconnecting to live updates…</p>}
      {(error || orders.error || action.error) && (
        <p role="alert">{(error || orders.error || action.error)?.message}</p>
      )}
      {orders.data?.length === 0 && <p>No orders yet.</p>}
      {orders.data?.map((x) => (
        <Link href={"/orders/" + x.id} className="panel stack" key={x.id}>
          <b>
            {x.restaurant_name} · ₹{x.total}
          </b>
          <p>{new Date(x.created_at).toLocaleString()}</p>
          <span className="tag">{x.status}</span>
        </Link>
      ))}
      {o && (
        <section className="panel stack">
          <span className="tag">{o.status}</span>
          <Breakdown cart={o} />
          <hr />
          {o.history?.map((h) => (
            <p key={h.status}>
              ● {h.status.replaceAll("_", " ")} ·{" "}
              {new Date(h.created_at).toLocaleTimeString()}
            </p>
          ))}
          {["PLACED", "ACCEPTED"].includes(o.status) && (
            <Button
              variant="outline"
              disabled={action.isPending}
              onClick={() => action.mutate({ path: path + "/cancel" })}
            >
              Cancel order
            </Button>
          )}
          <Button
            disabled={action.isPending}
            onClick={() =>
              action.mutate(
                { path: path + "/reorder" },
                { onSuccess: () => router.push("/cart") },
              )
            }
          >
            Reorder into cart
          </Button>
        </section>
      )}
    </div>
  );
}
