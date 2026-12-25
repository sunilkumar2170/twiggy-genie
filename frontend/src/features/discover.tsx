import { useEffect, useState } from "react";
import Link from "next/link";
import { Search, Star, Clock3, Sparkles } from "lucide-react";
import { useAction, useData } from "@/hooks/api";
import { Button } from "@/components/ui/button";
import Plate from "@/components/plate";
import { cuisines, diets } from "@/lib/constants";
import type { Cart, Dish, Results, Profile, Restaurant } from "@/types/shop";
export default function Discover({
  id,
  city,
  profile,
  cart,
}: {
  id?: string;
  city: string;
  profile?: Profile;
  cart?: Cart;
}) {
  const [filters, set] = useState<Record<string, string>>({});
  const [page, go] = useState(1);
  const action = useAction();
  const change = (k: string, value: string) => {
    go(1);
    set((old) => ({ ...old, [k]: value }));
  };
  const searching = !!filters.q;
  const params = new URLSearchParams({
    city,
    page: String(page),
    ...Object.fromEntries(Object.entries(filters).filter(([, v]) => v)),
  });
  const { data, isLoading, error } = useData<Results<Dish>>(
    (id
      ? "/restaurants/" + id + "/menu"
      : searching
        ? "/search"
        : "/restaurants") +
      "?" +
      params,
  );
  const restaurant = useData<Restaurant>("/restaurants/" + id, !!id);
  const [query, update] = useState("");
  const [term, suggest] = useState("");
  useEffect(() => {
    const timer = setTimeout(() => suggest(query.trim()), 350);
    return () => clearTimeout(timer);
  }, [query]);
  const suggestions = useData<Results<Dish>>(
    "/search/suggestions?" + new URLSearchParams({ q: term, city, limit: "5" }),
    !id && term.length >= 3 && term !== filters.q,
  );
  return (
    <>
      {!id ? (
        <>
          <section className="hero">
            <div>
              <div className="kicker">
                <Sparkles size={16} /> Fresh finds in {city}
              </div>
              <h1>
                Your cravings,
                <br />
                <em>served.</em>
              </h1>
              <p className="mt-4 text-lg">
                Discover local kitchens and dishes that fit your tastes.
              </p>
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  change("q", query.trim());
                  document.getElementById("results")?.scrollIntoView();
                }}
              >
                <Search size={22} />
                <input
                  aria-label="Search dishes"
                  list="dishes"
                  maxLength={200}
                  placeholder="Try “spicy vegetarian lunch”"
                  value={query}
                  onChange={(e) => update(e.target.value)}
                />
                <datalist id="dishes">
                  {suggestions.data?.items.map((d) => (
                    <option key={d.id} value={d.name} />
                  ))}
                </datalist>
                <Button>Search</Button>
              </form>
            </div>
            <Plate type={filters.cuisine || "North Indian"} />
          </section>
          <h2>What are you craving?</h2>
          <div className="categories">
            {cuisines.map((c) => (
              <button
                key={c}
                aria-pressed={filters.cuisine === c}
                onClick={() =>
                  change("cuisine", filters.cuisine === c ? "" : c)
                }
              >
                <Plate type={c} />
                {c}
              </button>
            ))}
          </div>
        </>
      ) : (
        <div className="mt-8">
          <Link href="/">← Explore restaurants</Link>
          <h2>{restaurant.data?.name || "Menu"}</h2>
          <p>
            {restaurant.data?.cuisine} · {restaurant.data?.open_hours} · {city}
          </p>
          {restaurant.error && <p role="alert">{restaurant.error.message}</p>}
        </div>
      )}
      <div className="row justify-between" id="results">
        <h2>
          {id ? "Menu" : searching ? "Matching dishes" : "Restaurants near you"}
        </h2>
        {data && (
          <p>
            {data.total} results{" "}
            {searching ? "· " + data.mode.replace("_", " ") : ""}
          </p>
        )}
      </div>
      <div className="row">
        {(
          [
            ["sort", "Sort by", ["rating", "eta", "price", "name"]],
            ["diet", "Diet", diets],
            ["min_rating", "Rating", ["3.5", "4", "4.5"]],
            ["max_price", "Under ₹", ["150", "250", "300", "500"]],
            ["max_eta", "Minutes", ["20", "30", "45", "60"]],
            ["is_open", "Availability", ["true", "false"]],
          ] as [string, string, string[]][]
        ).map(([k, title, options]) => (
          <select
            key={k}
            aria-label={title}
            value={filters[k] || ""}
            onChange={(e) => change(k, e.target.value)}
          >
            <option value="">{title}</option>
            {options.map((o) => (
              <option key={o} value={o}>
                {o === "true"
                  ? "Open"
                  : o === "false"
                    ? "Closed"
                    : title + " · " + o}
              </option>
            ))}
          </select>
        ))}
        <input
          aria-label="Filter by name"
          placeholder={id || searching ? "Dish name" : "Restaurant name"}
          value={
            filters[id || searching ? "dish_name" : "restaurant_name"] || ""
          }
          onChange={(e) =>
            change(
              id || searching ? "dish_name" : "restaurant_name",
              e.target.value,
            )
          }
        />
        <button
          onClick={() => {
            set({});
            go(1);
            update("");
          }}
        >
          Reset
        </button>
      </div>
      {isLoading && <p className="my-6">Looking through menus…</p>}
      {(error || action.error) && (
        <p role="alert">{(error || action.error)?.message}</p>
      )}
      {data && !data.total && (
        <p className="panel my-6">
          No matches. Try fewer filters or a shorter search.
        </p>
      )}
      <div className="cards">
        {data?.items.map((x) => {
          const line = cart?.items.find((i) => i.dish_id === x.id);
          const info = (
            <>
              <div
                className="cover"
                style={{
                  background: ["#fae4c4", "#e1ead2", "#ffdfc5", "#f4d5c6"][
                    cuisines.indexOf(x.cuisine) % 4
                  ],
                }}
              >
                <Plate type={x.cuisine} />
                <span className="absolute left-4 top-4 rounded-full bg-white px-3 py-1 text-sm font-semibold">
                  {x.is_open ? "Open" : "Closed"}
                </span>
              </div>
              <div className="p-5">
                <div className="row justify-between">
                  <span className="tag">
                    <Star size={13} fill="currentColor" />
                    {x.rating}
                  </span>
                  <span className="flex items-center gap-1 text-sm">
                    <Clock3 size={15} />
                    {x.eta} min
                  </span>
                </div>
                <h3>{x.name}</h3>
                <p>
                  {x.cuisine} · {x.veg_type ? "" : "From "}₹{x.price}
                </p>
              </div>
            </>
          );
          return x.veg_type ? (
            <article className="card" key={x.id}>
              {info}
              <div className="px-5 pb-5 stack">
                <Link href={"/restaurants/" + x.restaurant_id}>
                  {x.restaurant_name} →
                </Link>
                <div>
                  <span className={x.veg_type === "veg" ? "tag" : "font-bold"}>
                    {x.veg_type}
                    {x.jain_friendly ? " · Jain" : ""}
                  </span>{" "}
                  · Spice {x.spice_level}/5
                </div>
                <p>Allergens: {x.allergens.join(", ") || "None listed"}</p>
                {!profile ? (
                  <Button asChild>
                    <Link href="/login">Sign in to add</Link>
                  </Button>
                ) : line ? (
                  <div className="row">
                    <Button
                      aria-label="Decrease"
                      disabled={action.isPending}
                      onClick={() =>
                        action.mutate({
                          path: "/cart/items/" + line.id,
                          method: line.quantity === 1 ? "DELETE" : "PATCH",
                          data:
                            line.quantity === 1
                              ? undefined
                              : { quantity: line.quantity - 1 },
                        })
                      }
                    >
                      −
                    </Button>
                    {line.quantity}
                    <Button
                      aria-label="Increase"
                      disabled={action.isPending || !x.is_open}
                      onClick={() =>
                        action.mutate({
                          path: "/cart/add",
                          data: { dish_id: x.id, quantity: 1 },
                        })
                      }
                    >
                      +
                    </Button>
                  </div>
                ) : (
                  <Button
                    disabled={action.isPending || !x.is_open}
                    onClick={() =>
                      action.mutate({
                        path: "/cart/add",
                        data: { dish_id: x.id, quantity: 1 },
                      })
                    }
                  >
                    Add to cart
                  </Button>
                )}
              </div>
            </article>
          ) : (
            <Link className="card" key={x.id} href={"/restaurants/" + x.id}>
              {info}
            </Link>
          );
        })}
      </div>
      {data && data.total > data.limit && (
        <div className="row justify-center">
          <Button
            variant="outline"
            disabled={page === 1}
            onClick={() => go(page - 1)}
          >
            Previous
          </Button>
          {page} / {Math.ceil(data.total / data.limit)}
          <Button
            disabled={page * data.limit >= data.total}
            onClick={() => go(page + 1)}
          >
            Next
          </Button>
        </div>
      )}
    </>
  );
}
