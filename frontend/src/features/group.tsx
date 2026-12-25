import { useState, useEffect } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useData } from "@/hooks/api";
import { api } from "@/services/api";
import { Button } from "@/components/ui/button";
import type { Results, Restaurant, Dish } from "@/types/shop";

type Room = {
  id: string;
  organizer: boolean;
  restaurant: string;
  expires: string;
  people: {
    mine: boolean;
    label: string;
    total: number;
    items: { id: string; name: string; quantity: number }[];
  }[];
};
type Created = { id: string; invite?: string };
export function Group() {
  const [id, setId] = useState(() => sessionStorage.getItem("room") || "");
  const [token, setToken] = useState(() =>
    location.hash.slice(1).startsWith("join=")
      ? location.hash.slice(6)
      : sessionStorage.getItem("join") || "",
  );
  const [invite, setInvite] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [rid, setRid] = useState("");
  const cache = useQueryClient();
  useEffect(() => {
    if (token) {
      sessionStorage.setItem("join", token);
      window.history.replaceState(null, "", location.pathname);
    }
  }, [token]);
  const room = useQuery({
    queryKey: ["group", id],
    queryFn: () => api<Room>("/groups/" + id),
    enabled: !!id,
    refetchInterval: (q) => (q.state.error ? false : 6000),
    retry: false,
  });
  const restaurants = useData<Results<Restaurant>>(
    "/restaurants?is_open=true&limit=100",
    !!id,
  );
  const selected = room.data?.restaurant || rid;
  const menu = useData<Results<Dish>>(
    "/restaurants/" + selected + "/menu?limit=25",
    !!selected,
  );
  function leave() {
    setInvite("");
    setId("");
    setRid("");
    setError("");
    sessionStorage.removeItem("room");
  }
  async function run(path: string, method = "POST", data: unknown = {}) {
    setError("");
    setBusy(true);
    try {
      const r = await api<Created>("/groups" + path, method, data);
      if (path.endsWith("/finalize")) {
        leave();
        await cache.invalidateQueries({ queryKey: ["/cart"] });
        return;
      }
      if (path === "" || path === "/join") {
        setId(r.id);
        sessionStorage.setItem("room", r.id);
        setToken("");
        sessionStorage.removeItem("join");
        if (r.invite) setInvite(location.origin + "/genie#join=" + r.invite);
      } else await room.refetch();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <details className="group" open={!!id || !!token}>
      <summary>Group order</summary>
      {!id ? (
        <>
          <p>Invite friends for 45 minutes. The host reviews and pays.</p>
          {token ? (
            <Button
              disabled={busy}
              onClick={() => run("/join", "POST", { invite: token })}
            >
              Join shared basket
            </Button>
          ) : (
            <Button disabled={busy} variant="outline" onClick={() => run("")}>
              Start a group
            </Button>
          )}
        </>
      ) : (
        <>
          {invite && (
            <label>
              Copy invitation link
              <input
                readOnly
                value={invite}
                onFocus={(e) => e.target.select()}
              />
            </label>
          )}
          {room.data && (
            <>
              <small>
                Ends {new Date(room.data.expires).toLocaleTimeString()}
              </small>
              <select
                aria-label="Group restaurant"
                value={selected}
                onChange={(e) => setRid(e.target.value)}
                disabled={!!room.data.restaurant}
              >
                <option value="">Choose restaurant</option>
                {restaurants.data?.items.map((x) => (
                  <option value={x.id} key={x.id}>
                    {x.name}
                  </option>
                ))}
              </select>
              {selected && (
                <select
                  aria-label="Group dish"
                  value=""
                  disabled={busy}
                  onChange={(e) => {
                    const dish_id = e.target.value;
                    const current = room.data?.people
                      .find((p) => p.mine)
                      ?.items.find((x) => x.id === dish_id);
                    void run("/" + id + "/items", "PUT", {
                      dish_id,
                      quantity: (current?.quantity || 0) + 1,
                    });
                  }}
                >
                  <option value="">Add a dish</option>
                  {menu.data?.items.map((x) => (
                    <option value={x.id} key={x.id}>
                      {x.name} · ₹{x.price}
                    </option>
                  ))}
                </select>
              )}
              {room.data.people.map((p) => (
                <div key={p.label}>
                  <b>
                    {p.label}
                    {p.mine ? " (you)" : ""} · ₹{p.total}
                  </b>
                  {p.items.map((x) => (
                    <p key={x.id}>
                      {x.quantity} × {x.name}
                      {p.mine && (
                        <button
                          disabled={busy}
                          onClick={() =>
                            run("/" + id + "/items", "PUT", {
                              dish_id: x.id,
                              quantity: 0,
                            })
                          }
                        >
                          Remove
                        </button>
                      )}
                    </p>
                  ))}
                </div>
              ))}
              {room.data.organizer && (
                <Button
                  disabled={busy}
                  onClick={() => run("/" + id + "/finalize")}
                >
                  Move to checkout
                </Button>
              )}
            </>
          )}
          <button disabled={busy} onClick={leave}>
            Close group view
          </button>
        </>
      )}
      {(error || room.error || menu.error || restaurants.error) && (
        <p role="alert">
          {error ||
            room.error?.message ||
            menu.error?.message ||
            restaurants.error?.message}
        </p>
      )}
    </details>
  );
}
