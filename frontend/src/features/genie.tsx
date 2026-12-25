"use client";
import { useState, useEffect, useRef } from "react";
import { useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { motion } from "motion/react";
import {
  Plus,
  Minus,
  History,
  SlidersHorizontal,
  ShoppingBag,
  MessagesSquare,
  Sparkles,
  Star,
  ArrowUpRight,
  Clock3,
  X,
  Trash2,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import Plate from "@/components/plate";
import { useData, useAction } from "@/hooks/api";
import { api } from "@/services/api";
import { sendTurn, activities, type Entry } from "@/services/chat";
import type { Cart, Profile } from "@/types/shop";
import { Voice } from "./voice";
import { Group } from "./group";
import "./genie.css";

type Session = { id: string; title: string };
const prompts = [
  "Spicy veg under ₹300",
  "What should I eat right now?",
  "Show me my usual",
  "A mild dinner without peanuts",
];
const approve = {
  confirm: ["Yes", "Confirm this order"],
  budget: ["Approve budget", "Approve budget override"],
  high: ["Approve high value", "Approve above ₹2,000"],
};

function LiveCart({ cart, disabled }: { cart?: Cart; disabled: boolean }) {
  const action = useAction();
  if (!cart) return <p>Checking your cart…</p>;
  const budget = cart.explicit_budget || cart.budget;
  return (
    <>
      <h3>
        <ShoppingBag size={18} /> Your basket
      </h3>
      {!cart.items.length ? (
        <div className="empty">
          <Plate type="Healthy" />
          <b>Ready when you are</b>
          <p>
            Add a dish from the chat or <Link href="/">browse restaurants</Link>
            .
          </p>
        </div>
      ) : (
        <>
          <b>{cart.restaurant_name}</b>
          {cart.items.map((x) => (
            <div key={x.id} className="basket-line">
              <div>
                <b>{x.name}</b> <span>₹{x.quantity * x.price}</span>
              </div>
              <div className="stepper">
                {[-1, 1].map((n) => (
                  <button
                    key={n}
                    aria-label={(n === 1 ? "Increase " : "Decrease ") + x.name}
                    disabled={
                      cart.group ||
                      disabled ||
                      action.isPending ||
                      (n === 1 && x.quantity === 50)
                    }
                    onClick={() =>
                      action.mutate({
                        path: "/cart/items/" + x.id,
                        method: x.quantity + n ? "PATCH" : "DELETE",
                        data:
                          x.quantity + n
                            ? { quantity: x.quantity + n }
                            : undefined,
                      })
                    }
                  >
                    {n === 1 ? (
                      <Plus size={15} />
                    ) : x.quantity === 1 ? (
                      <Trash2 size={15} />
                    ) : (
                      <Minus size={15} />
                    )}
                  </button>
                ))}
                <strong>{x.quantity}</strong>
              </div>
            </div>
          ))}
          <div className="totals">
            <p>
              Delivery & fees <b>₹{cart.charges}</b>
            </p>
            <p>
              Estimated arrival <b>{cart.eta} min</b>
            </p>
            <div>
              Total <strong>₹{cart.total}</strong>
            </div>
          </div>
          {budget && (
            <>
              <progress value={cart.total} max={budget} />
              <small>
                ₹{cart.total} of ₹{budget} budget
              </small>
            </>
          )}
          {action.error && <p role="alert">{action.error.message}</p>}
          <Button asChild>
            <Link href="/checkout">
              Checkout <ArrowUpRight size={17} />
            </Link>
          </Button>
        </>
      )}
      {cart.group && (
        <Button
          variant="outline"
          onClick={() =>
            action.mutate({ path: "/cart/clear", method: "DELETE" })
          }
        >
          Clear group basket
        </Button>
      )}
      <Group />
    </>
  );
}

export default function Genie({
  cart,
  profile,
}: {
  cart?: Cart;
  profile?: Profile;
}) {
  const cache = useQueryClient();
  const sessions = useData<Session[]>("/agent/sessions", !!profile);
  const memory = useData<{
    dishes: string[];
    cuisines: string[];
    average_total: number;
  }>("/agent/memory", !!profile);
  const reset = useAction();
  const [selected, setSelected] = useState("");
  const sid = selected || sessions.data?.[0]?.id;
  const key = "/agent/chat?session_id=" + sid;
  const history = useData<Entry[]>(key, !!profile && !!sid);
  const entries = history.data || [];
  const last = entries.at(-1);
  const [draft, setDraft] = useState("");
  const [spoken, setSpoken] = useState(false);
  const [sending, setSending] = useState("");
  const [activity, setActivity] = useState("");
  const [error, setError] = useState("");
  const [panel, setPanel] = useState("");
  const bottom = useRef<HTMLDivElement>(null);
  const busy = !!sending || history.isLoading || sessions.isLoading;
  useEffect(() => {
    const stream = bottom.current?.parentElement;
    if (stream) stream.scrollTop = stream.scrollHeight;
  }, [entries.length, activity, sending]);
  useEffect(() => {
    function close(e: KeyboardEvent) {
      if (e.key === "Escape") setPanel("");
    }
    window.addEventListener("keydown", close);
    return () => window.removeEventListener("keydown", close);
  }, []);
  function select(id: string) {
    setSelected(id);
    setError("");
    setPanel("");
    setDraft("");
    setSpoken(false);
  }
  async function start() {
    try {
      const s = await api<Session>("/agent/sessions", "POST", {});
      select(s.id);
      await sessions.refetch();
    } catch (e) {
      setError((e as Error).message);
    }
  }
  async function ask(input: string, button = false) {
    const text = input.trim();
    if (!text || busy) return;
    if (spoken && !button && /^(yes|haan|confirm|approve|cancel)/i.test(text)) {
      setError("Use the confirmation button or type your decision.");
      return;
    }
    setSending(text);
    setActivity("Reading your message");
    setError("");
    setDraft("");
    setSpoken(false);
    try {
      const result = await sendTurn(
        text,
        sid,
        spoken && !button ? undefined : last?.id,
        setActivity,
      );
      const next = result.session_id!;
      cache.setQueryData(
        ["/agent/chat?session_id=" + next],
        [...entries, { role: "user", text }, { ...result, role: "assistant" }],
      );
      setSelected(next);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      await Promise.all(
        ["/cart", "/orders", "/agent/sessions", "/agent/memory", key].map(
          (path) => cache.invalidateQueries({ queryKey: [path] }),
        ),
      );
      setSending("");
      setActivity("");
    }
  }
  if (!profile)
    return (
      <section className="compact panel stack">
        <Sparkles />
        <h2>Meet your food Genie</h2>
        <p>
          Sign in to get recommendations that fit your tastes, city and budget.
        </p>
        <Button asChild>
          <Link href="/login">Sign in or try a demo</Link>
        </Button>
      </section>
    );
  return (
    <div className="studio">
      <div className="mobile-bar">
        <button onClick={() => setPanel("past")}>
          <History size={17} /> Chats
        </button>
        <button onClick={() => setPanel("bag")}>
          <ShoppingBag size={17} /> Basket · ₹{cart?.total || 0}
        </button>
      </div>
      {panel && (
        <button
          className="veil"
          aria-label="Close panel"
          onClick={() => setPanel("")}
        />
      )}
      <aside className={"past " + (panel === "past" ? "opened" : "")}>
        <button
          className="dismiss"
          aria-label="Close chats"
          onClick={() => setPanel("")}
        >
          <X />
        </button>
        <Button variant="secondary" onClick={start} disabled={busy}>
          <Plus size={16} /> New conversation
        </Button>
        <h4>Conversations</h4>
        <div className="threads">
          {sessions.data?.map((s) => (
            <button
              className={s.id === sid ? "chosen" : ""}
              key={s.id}
              disabled={busy}
              onClick={() => select(s.id)}
            >
              <MessagesSquare size={15} />
              <span>{s.title}</span>
            </button>
          ))}
        </div>
        <Link href="/orders">
          <History size={16} /> Previous orders
        </Link>
        <Link href="/profile">
          <SlidersHorizontal size={16} /> Profile settings
        </Link>
        <div className="saved">
          <h4>Saved preferences</h4>
          <b>
            {profile.diet} · {profile.city}
          </b>
          <p>
            {profile.allergens.length
              ? "Avoid " + profile.allergens.join(", ")
              : "No listed allergens"}
          </p>
          {memory.data?.dishes.length ? (
            <>
              <p>Frequent picks · {memory.data.dishes.join(", ")}</p>
              <p>
                {memory.data.cuisines.join(", ")} · ₹{memory.data.average_total}{" "}
                average
              </p>
              <button
                disabled={reset.isPending}
                onClick={() =>
                  reset.mutate({ path: "/agent/memory", method: "DELETE" })
                }
              >
                Clear order memory
              </button>
            </>
          ) : null}
          {reset.error && <p role="alert">{reset.error.message}</p>}
        </div>
      </aside>
      <section className="dialog">
        <div className="stream" role="log" aria-label="Conversation">
          {!entries.length && !sending && (
            <div className="intro">
              <div className="chef">
                <Sparkles size={21} /> GENIE KITCHEN
              </div>
              <h2>
                What are you
                <br /> <em>craving today?</em>
              </h2>
              <p>Give me a dish, a budget or a few ingredients to avoid.</p>
              <div className="ideas">
                {prompts.map((x) => (
                  <button key={x} disabled={busy} onClick={() => ask(x, true)}>
                    {x}
                    <ArrowUpRight size={16} />
                  </button>
                ))}
              </div>
            </div>
          )}
          {entries.map((x, i) => {
            const current = i === entries.length - 1 && !sending;
            return (
              <motion.div
                initial={{ opacity: 0, y: 4 }}
                animate={{ opacity: 1, y: 0 }}
                key={x.id || i}
                className={"bubble " + x.role}
              >
                {x.role === "assistant" && (
                  <small>
                    <Sparkles size={14} /> Genie
                  </small>
                )}
                {x.text}
                {!!x.tools?.length && (
                  <details>
                    <summary>{x.tools.length} tool calls</summary>
                    {x.tools.map((t, j) => (
                      <p key={j}>{activities[t]}</p>
                    ))}
                  </details>
                )}
                {x.choices?.map((d, j) => (
                  <article className="pick" key={d.id}>
                    <Plate type={d.cuisine} />
                    <div>
                      <small>
                        {d.veg_type} · {d.restaurant_name}
                      </small>
                      <b>
                        {d.quantity} × {d.name}
                      </b>
                      <p>
                        <Star size={12} />
                        {d.rating} · <Clock3 size={12} />
                        {d.eta} min · Spice {d.spice_level}/5
                      </p>
                      <small>
                        Allergens · {d.allergens.join(", ") || "None listed"}
                      </small>
                    </div>
                    <div>
                      <strong>₹{d.price * d.quantity}</strong>
                      {current && (
                        <Button
                          variant="outline"
                          onClick={() => ask("Add " + (j + 1), true)}
                        >
                          Select {j + 1}
                        </Button>
                      )}
                    </div>
                  </article>
                ))}
                {x.quote && (
                  <div className="slip">
                    <b>{x.quote.restaurant_name}</b>
                    {x.quote.items.map((line) => (
                      <p key={line.id}>
                        {line.quantity} × {line.name} · ₹
                        {line.price * line.quantity}
                      </p>
                    ))}
                    <p>
                      Fees ₹{x.quote.charges} · Total ₹{x.quote.total}
                    </p>
                    <small>
                      {x.quote.eta} min · Expires{" "}
                      {new Date(x.quote.expires_at).toLocaleTimeString()}
                    </small>
                    {current && x.approval && (
                      <Button
                        onClick={() => ask(approve[x.approval!][0], true)}
                      >
                        {approve[x.approval][1]}
                      </Button>
                    )}
                  </div>
                )}
                {x.order_id && (
                  <Link className="track" href={"/orders/" + x.order_id}>
                    Open order →
                  </Link>
                )}
              </motion.div>
            );
          })}
          {sending && entries.at(-2)?.text !== sending && (
            <>
              <div className="bubble user">{sending}</div>
              <p className="typing" role="status">
                <Sparkles size={16} /> {activity}…
              </p>
            </>
          )}
          <div ref={bottom} />
        </div>
        {(error || history.error || sessions.error) && (
          <p role="alert">
            {error || history.error?.message || sessions.error?.message}
          </p>
        )}
        <form
          className="compose"
          onSubmit={(e) => {
            e.preventDefault();
            void ask(draft);
          }}
        >
          <div>
            <input
              maxLength={1000}
              placeholder="Ask for a dish or change your cart…"
              aria-label="Draft message"
              value={draft}
              onChange={(e) => {
                setDraft(e.target.value);
                if (!e.target.value) setSpoken(false);
              }}
            />
            <Button disabled={busy || !draft.trim()}>Ask Genie</Button>
          </div>
          <Voice
            latest={last?.role === "assistant" ? last.text : ""}
            onDraft={(value) => {
              setSpoken(true);
              setDraft(value);
            }}
          />
        </form>
      </section>
      <aside className={"bag " + (panel === "bag" ? "opened" : "")}>
        <button
          className="dismiss"
          aria-label="Close basket"
          onClick={() => setPanel("")}
        >
          <X />
        </button>
        <LiveCart cart={cart} disabled={busy} />
      </aside>
    </div>
  );
}
