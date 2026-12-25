import { useRouter } from "next/navigation";
import { useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import { Button } from "@/components/ui/button";
import { api } from "@/services/api";
import { cities, diets } from "@/lib/constants";
import type { Profile } from "@/types/shop";
const credentials = z.object({
  email: z.email(),
  password: z.string().min(8).max(128),
});
export function Auth({
  register = false,
  city,
}: {
  register?: boolean;
  city: string;
}) {
  const [message, set] = useState("");
  const [busy, wait] = useState(false);
  const [logoutWarning] = useState(
    () =>
      typeof window !== "undefined" &&
      new URLSearchParams(window.location.search).has("logout"),
  );
  const form = useForm({ resolver: zodResolver(credentials) });
  async function submit(data?: z.infer<typeof credentials>) {
    wait(true);
    try {
      const r = await api<{ signedIn: boolean; confirmationRequired: boolean }>(
        data ? (register ? "/auth/register" : "/auth/login") : "/eval/token",
        "POST",
        data || { city, diet: "veg", allergens: [] },
      );
      if (r.signedIn)
        location.assign(
          sessionStorage.getItem("join")
            ? "/genie"
            : register || !data
              ? "/onboarding"
              : "/",
        );
      else if (r.confirmationRequired)
        set("Check your email to verify your account, then sign in.");
      else set("No session returned. Please sign in again.");
    } catch (e) {
      set((e as Error).message);
    } finally {
      wait(false);
    }
  }
  return (
    <form className="panel compact stack" onSubmit={form.handleSubmit(submit)}>
      <h2>{register ? "Create your account" : "Welcome to Twiggy"}</h2>
      {logoutWarning && (
        <p role="alert">
          We could not verify sign-out with the provider. Check your connection
          and session.
        </p>
      )}
      <label>
        Email
        <input type="email" autoComplete="email" {...form.register("email")} />
      </label>
      <label>
        Password
        <input
          type="password"
          autoComplete={register ? "new-password" : "current-password"}
          {...form.register("password")}
        />
      </label>
      {Object.values(form.formState.errors).map((e) => (
        <p role="alert" key={e.message}>
          {e.message}
        </p>
      ))}
      {message && <p role="alert">{message}</p>}
      <Button disabled={busy}>
        {busy ? "Please wait…" : register ? "Register" : "Sign in"}
      </Button>
      <Link href={register ? "/login" : "/register"}>
        {register ? "Already registered? Sign in" : "Create an account →"}
      </Link>
      <hr />
      <Button
        type="button"
        variant="outline"
        disabled={busy}
        onClick={() => submit()}
      >
        Try a one-hour demo
      </Button>
      <p>Starts a fresh, isolated evaluation account. Use a sample address.</p>
    </form>
  );
}
export function Preferences({ p }: { p: Profile }) {
  const router = useRouter();
  const cache = useQueryClient();
  const [error, set] = useState("");
  const {
    register,
    handleSubmit,
    formState: { isSubmitting },
  } = useForm({
    defaultValues: {
      full_name: p.full_name,
      address: p.address,
      city: p.city,
      diet: p.diet,
      lat: p.lat ?? "",
      lng: p.lng ?? "",
      allergens: p.allergens.join(", "),
      preferred_cuisines: p.preferred_cuisines.join(", "),
      budget: p.budget ?? "",
      spice_preference: p.spice_preference ?? "",
    },
  });
  const list = (s: string) =>
    s
      .split(",")
      .map((x) => x.trim())
      .filter(Boolean);
  const num = (x: string | number) => (x === "" ? null : Number(x));
  return (
    <form
      className="panel compact stack"
      onSubmit={handleSubmit(async (d) => {
        try {
          await api("/profile", "PUT", {
            ...d,
            lat: num(d.lat),
            lng: num(d.lng),
            budget: num(d.budget),
            spice_preference: num(d.spice_preference),
            allergens: list(d.allergens),
            preferred_cuisines: list(d.preferred_cuisines),
          });
          await cache.invalidateQueries();
          router.push("/");
          router.refresh();
        } catch (e) {
          set((e as Error).message);
        }
      })}
    >
      <h2>Your food preferences</h2>
      <p>{p.email || "Evaluation profile"}</p>
      <label>
        Full name
        <input {...register("full_name")} />
      </label>
      <label>
        Delivery address
        <input {...register("address")} required={p.provider !== "eval"} />
      </label>
      <div className="row">
        <label>
          City
          <select {...register("city")}>
            {cities.map((c) => (
              <option key={c}>{c}</option>
            ))}
          </select>
        </label>
        <label>
          Diet
          <select {...register("diet")}>
            {diets.map((c) => (
              <option key={c}>{c}</option>
            ))}
          </select>
        </label>
      </div>
      <div className="grid grid-cols-2 gap-2">
        {(["lat", "lng"] as const).map((k) => (
          <label key={k}>
            {k === "lat" ? "Latitude" : "Longitude"}
            <input type="number" step="any" {...register(k)} />
          </label>
        ))}
      </div>
      <p>Leave both blank to estimate from the city centre.</p>
      <label>
        Allergens, comma separated
        <input
          placeholder="peanut, milk, tree nuts"
          {...register("allergens")}
        />
      </label>
      <p>
        Menu labels cover peanut, tree nuts, soy, shellfish, egg, dairy and
        gluten. They cannot rule out cross-contact.
      </p>
      <label>
        Default budget (₹)
        <input type="number" min="1" {...register("budget")} />
      </label>
      <label>
        Preferred cuisines
        <input {...register("preferred_cuisines")} />
      </label>
      <label>
        Spice level (0–5)
        <input
          type="number"
          min="0"
          max="5"
          {...register("spice_preference")}
        />
      </label>
      {error && <p role="alert">{error}</p>}
      <Button disabled={isSubmitting}>Save preferences</Button>
      <Button
        type="button"
        variant="outline"
        onClick={async () => {
          try {
            sessionStorage.removeItem("room");
            sessionStorage.removeItem("join");
            await api("/auth/logout", "POST");
            cache.clear();
            location.replace("/");
          } catch {
            cache.clear();
            location.replace("/login?logout=unverified");
          }
        }}
      >
        Sign out
      </Button>
    </form>
  );
}
