"use client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useState, useEffect } from "react";
import { usePathname } from "next/navigation";
import Link from "next/link";
import { ShoppingBag, MapPin, Sparkles } from "lucide-react";
import { MotionConfig, motion } from "motion/react";
import { useData } from "@/hooks/api";
import { useCity } from "@/stores/shop";
import { cities } from "@/lib/constants";
import type { Profile, Cart } from "@/types/shop";
import Discover from "./discover";
import { Auth, Preferences } from "./account";
import Genie from "./genie";
import { Basket, History } from "./orders";
export default function Shop() {
  const [client] = useState(() => new QueryClient());
  return (
    <QueryClientProvider client={client}>
      <MotionConfig reducedMotion="user">
        <Shell />
      </MotionConfig>
    </QueryClientProvider>
  );
}
function Shell() {
  const path = usePathname();
  useEffect(() => {
    if (window.location.hash.startsWith("#join="))
      sessionStorage.setItem("join", window.location.hash.slice(6));
  }, []);
  const [, page, id] = path.split("/");
  const { city, set } = useCity();
  const { data: p, isLoading, error } = useData<Profile>("/session");
  const { data: cart } = useData<Cart>("/cart", !!p);
  const count = cart?.items.reduce((s, x) => s + x.quantity, 0) || 0;
  const location = p?.city || city;
  return (
    <>
      <header>
        <nav className="shell">
          <Link href="/" className="brand">
            <svg aria-hidden width="42" height="42" viewBox="0 0 48 48">
              <rect width="48" height="48" rx="16" fill="#e75113" />
              <path
                d="M8 23h32q-2 15-16 15T8 23M24 5q1 9 9 10-8 1-9 8-1-7-9-8 8-1 9-10"
                fill="#fff6d9"
              />
              <path
                d="M19 29q5 6 10 0"
                stroke="#da4913"
                strokeWidth="2"
                fill="none"
              />
            </svg>
            <span>
              Twiggy <b>Genie</b>
            </span>
          </Link>
          <div className="flex items-center gap-1 mr-auto">
            <MapPin color="#c7430b" size={18} />
            {p ? (
              <Link href="/profile">{location}</Link>
            ) : (
              <select
                aria-label="City"
                value={city}
                onChange={(e) => set(e.target.value)}
              >
                {cities.map((c) => (
                  <option key={c}>{c}</option>
                ))}
              </select>
            )}
          </div>
          <Link href="/genie" className="flex items-center gap-1">
            <Sparkles size={16} />
            Genie
          </Link>
          {p && <Link href="/orders">Orders</Link>}
          <Link href={p ? "/profile" : "/login"}>
            {p ? "Profile" : "Sign in"}
          </Link>
          <Link
            href="/cart"
            className="flex items-center gap-2 bg-stone-900 text-white py-2 px-4 rounded-full"
          >
            <ShoppingBag size={17} />
            Cart · {count}
          </Link>
        </nav>
      </header>
      <motion.main
        key={path + location}
        initial={{ opacity: 0.8, y: 4 }}
        animate={{ opacity: 1, y: 0 }}
        className="shell"
      >
        {error && <p role="alert">{error.message}</p>}
        {isLoading ? (
          <p className="my-12">Checking session…</p>
        ) : page === "login" || page === "register" ? (
          <Auth register={page === "register"} city={location} />
        ) : page === "genie" ? (
          <Genie key={p?.id} cart={cart} profile={p} />
        ) : !page || page === "restaurants" || page === "search" ? (
          <Discover id={id} city={location} profile={p} cart={cart} />
        ) : !p ? (
          <Auth city={location} />
        ) : page === "profile" || page === "onboarding" ? (
          <Preferences p={p} />
        ) : page === "orders" ? (
          <History id={id} />
        ) : page === "checkout" || page === "cart" ? (
          <Basket checkout={page === "checkout"} cart={cart} />
        ) : (
          <Link href="/">Back to discovery</Link>
        )}
      </motion.main>
    </>
  );
}
