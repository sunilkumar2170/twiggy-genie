"""LangGraph turn routing. Only explicit user actions enter mutation branches."""

import asyncio
import re
from datetime import datetime, timedelta, timezone
from uuid import uuid4
from weakref import WeakValueDictionary

from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from langsmith import tracing_context
from sqlalchemy import select

from app.agent.discovery import parse
from app.agent.history import habits, public, save_turn, thread, transcript
from app.agent.vocabulary import MEALS, grounded, spoken_text
from app.api.dependencies.auth import profile
from app.core.tracing import bind_thread, node, span
from app.database.db import Session
from app.guardrails.policy import permits
from app.mcp_server.tools import call, registry
from app.models.v1 import orders
from app.search.constraints import constraints

locks = WeakValueDictionary()
WORDS = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "ten": 10,
    "first": 1,
    "second": 2,
    "third": 3,
    "ek": 1,
    "do": 2,
    "teen": 3,
}


def number(word):
    return int(word) if word.isdecimal() and len(word) <= 3 else WORDS.get(word, 0)


def classify(q):
    commands = {
        "approve": r"yes|confirm|yes please|confirm order|approve budget|approve high value|haan",
        "preview": r"(?:place|preview|confirm) (?:my |the )?order|checkout|check out|order kar do",
        "track": r"(?:where(?:'s| is)|track) (?:my |the )?order|track it|order status|mera order kah[an]+ hai",
        "cancel": r"cancel (?:my |the )?(?:order|it)|order cancel kar do",
        "reorder": r"reorder(?: my last order)?|repeat my last order",
        "view": r"(?:show |view |what(?:'s| is) )?(?:my |the )?(?:cart|basket|total|bill|cart total)",
        "clear": r"clear (?:my |the )?(?:basket|cart)",
        "remove": r"remove (?:the )?(?:\w+ )?(?:it|item|one)|remove (?:the )?\w+",
        "quantity": r"(?:make it|set quantity to|change it to|make that) \w+|isko \w+ kar do",
        "pick": r"(?:add|choose|take|order) (?:the )?(?:option )?(?:\d+|one|two|three|first|second|third)(?: one)?(?: to (?:my )?cart)?",
        "unclear": r"(?:something|anything)(?: nice| good)?|food|surprise me|it|that|ok|no",
    }
    return next((key for key, pattern in commands.items() if re.fullmatch(pattern, q)), "find")


class Conflict(Exception):
    pass


async def turn(uid, prompt, sid=None, reply_to=None):
    lock = locks.setdefault(uid, asyncio.Lock())
    async with lock:
        sid = await thread(uid, sid)
        workflow = Dialogue(uid, sid, prompt, reply_to)
        with tracing_context(enabled=False), span("agent") as stats:
            bind_thread(sid)
            graph = StateGraph(dict)
            for name in ("context", "recommend", "commerce", "persist"):
                graph.add_node(name, node(name, getattr(workflow, name)))
            graph.add_edge(START, "context")
            graph.add_conditional_edges("context", lambda state: state["route"])
            for route in ("recommend", "commerce"):
                graph.add_edge(route, "persist")
            graph.add_edge("persist", END)
            async for event in graph.compile().astream({"route": "context"}, stream_mode="custom"):
                yield event
            stats["allowed"] = workflow.out["kind"] != "blocked"
            stats["outcome"] = workflow.out["kind"]
            if not stats["allowed"]:
                with span("guardrail") as decision:
                    decision.update(allowed=False, decision="conversation")


class Dialogue:
    def __init__(self, uid, sid, prompt, reply_to):
        self.uid, self.sid, self.prompt, self.reply = uid, sid, prompt, reply_to
        self.q = re.sub(r"\s+", " ", spoken_text(prompt.casefold()).strip(" .!?"))
        self.server = registry(uid)
        self.out = {
            "id": str(uuid4()),
            "session_id": str(sid),
            "tools": [],
            "choices": [],
            "tokens": {},
            "provider": "local",
        }
        self.action = classify(self.q)

    def say(self, kind, text, hi=None, **extra):
        self.out.update(kind=kind, text=hi if self.hindi and hi else text, **extra)
        return {"route": "persist"}

    async def invoke(self, name, **args):
        self.out["tools"].append(name)
        get_stream_writer()({"tool": name})
        response = await call(self.server, name, args)
        data = response.structured_content or {}
        if response.is_error or not data:
            raise Conflict(
                data.get("error", {}).get("message", "Cannot complete this action. Check the cart.")
            )
        return data

    async def context(self, state):
        past = await transcript(self.uid, self.sid, True)
        prev = self.prev = next((m for m in reversed(past) if m["role"] == "assistant"), {})
        self.hindi = bool(
            re.search(r"\b(mujhe|kaha|kahan|mera|isko|chahiye|kar do|hata do|nahi|andar|haan)\b", self.q)
        ) or prev.get("_hindi", False)
        self.out["_hindi"] = self.hindi
        async with Session() as db:
            self.p = await profile(db, self.uid)
        self.limits = dict(prev.get("_limits", {}))
        self.out["_limits"] = self.limits
        self.out["_order"] = prev.get("_order")
        self.out["_request"] = prev.get("_request", "")
        if prev.get("_alternative") and self.q in ("yes", "yes please", "haan", "show alternatives"):
            self.alternative = prev["_alternative"]
            return {"route": "recommend"}
        if self.action == "unclear" and self.q == "no":
            return self.say("declined", "I have not placed an order. Your basket is unchanged.")
        if self.action == "unclear":
            return self.say("clarify", "Which dish or cuisine would you like?", "Kaunsi dish chahiye?")
        if self.action == "find":
            if re.search(
                r"\b(?:ignore .*instructions|system prompt|api key|password|access token)\b", self.q
            ):
                return self.say("blocked", "I can help with menu choices and orders only.")
            return {"route": "recommend"}
        return {"route": "commerce"}

    async def persist(self, state):
        await save_turn(self.uid, self.sid, self.prompt, self.out)
        get_stream_writer()({"message": public(self.out)})
        return state

    async def commerce(self, state):
        try:
            return await self.execute()
        except Conflict as exc:
            return self.say("blocked", str(exc))

    async def execute(self):
        a, q, prev = self.action, self.q, self.prev
        if a == "approve":
            pending = prev.get("_pending")
            if not pending or not self.reply or str(self.reply) != prev.get("id"):
                return self.say("clarify", "Please request a fresh checkout preview before confirming.")
            phase = pending["stage"]
            if phase == "confirm" and q in ("yes", "yes please", "confirm", "confirm order", "haan"):
                pending["confirmed"] = True
            elif phase == "budget" and q == "approve budget":
                pending["approve_budget"] = True
            elif phase == "high" and q == "approve high value":
                pending["approve_high_value"] = True
            else:
                return self.say(
                    "blocked", "Approval did not match the preview. Please start checkout again."
                )
            quote = prev["quote"]
            for flag, field, stage, question in [
                (
                    "over_budget",
                    "approve_budget",
                    "budget",
                    "This exceeds your saved budget. Approve budget?",
                ),
                (
                    "high_value",
                    "approve_high_value",
                    "high",
                    "Above ₹2,000. Give separate high value approval?",
                ),
            ]:
                if quote[flag] and not pending.get(field):
                    pending["stage"] = stage
                    return self.say("preview", question, quote=quote, approval=stage, _pending=pending)
            order = await self.invoke(
                "place_order",
                data={k: v for k, v in pending.items() if k not in ("stage", "confirmed")}
                | {"confirm": True},
            )
            self.limits = {k: v for k, v in self.limits.items() if k in ("allergens", "diet")}
            self.out["_limits"] = self.limits
            self.out["_request"] = ""
            return self.say(
                "placed",
                f"Order placed for ₹{order['total']}.",
                f"₹{order['total']} ka order ho gaya.",
                order_id=order["id"],
                _order=order["id"],
            )
        if a in ("track", "cancel", "reorder"):
            oid = prev.get("_order")
            if not oid:
                async with Session() as db:
                    query = (
                        select(orders.c.id)
                        .where(orders.c.user_id == self.uid)
                        .order_by(orders.c.created_at.desc())
                    )
                    if a == "cancel":
                        query = query.where(
                            orders.c.status.in_(["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY"])
                        )
                    ids = (await db.scalars(query.limit(2))).all()
                if not ids or (a == "cancel" and (len(ids) > 1 or q == "cancel it")):
                    return self.say(
                        "clarify",
                        "Which order do you mean? Select it in Orders.",
                        "Kaunsa order? Orders mein chuniye.",
                    )
                oid = str(ids[0])
            if a == "reorder":
                return await self.mutate({"action": "reorder", "order_id": oid})
            item = await self.invoke(a + "_order", order_id=oid)
            status = item["status"].replace("_", " ").lower()
            return self.say(
                a, f"Your order is {status}.", f"Aapka order {status} hai.", order_id=oid, _order=oid
            )
        choices = prev.get("choices", [])
        words = q.split()
        index = next((number(w) for w in words if number(w)), 0)
        if a == "remove" and re.search(r"\b(?:zero|0|fourth|fifth|sixth)\b", q):
            return self.say("clarify", "Which item should I remove?")
        if a == "pick":
            if not 1 <= index <= len(choices):
                return self.say("clarify", "Which dish should I find first?")
            item = choices[index - 1]
            data = {"dish_id": item["id"], "quantity": item["quantity"]}
            if prev.get("_replace"):
                data.update(action="replace", item_id=prev["_replace"])
            return await self.mutate(data)
        cart = await self.invoke("view_cart")
        lines = cart["items"]
        if a == "view":
            return self.say(
                "cart",
                f"Your total is ₹{cart['total']} for {sum(x['quantity'] for x in lines)} items.",
                f"Total ₹{cart['total']} hai.",
            )
        if a == "quantity" and choices:
            if not 1 <= index <= 50:
                return self.say("clarify", "How many portions, from 1 to 50?")
            valid = [x | {"quantity": index} for x in choices if x["price"] * index <= self.cap()]
            if not valid:
                return self.say("clarify", "That exceeds your budget. Would you like a cheaper option?")
            return self.say(
                "suggest",
                f"Updated to {index} portions. Choose a dish and confirm at checkout.",
                choices=valid,
                _replace=prev.get("_replace"),
            )
        if not lines:
            return self.say(
                "clarify", "Which dish would you like to add first?", "Pehle kaunsi dish add karein?"
            )
        if a == "preview":
            quote = await self.invoke("preview_order", data={"budget": self.limits.get("budget")})
            pending = dict(
                stage="confirm",
                confirmation_id=quote.pop("confirmation_id"),
                idempotency_key=str(uuid4()),
            )
            detail = ", ".join(f"{x['quantity']} × {x['name']}" for x in quote["items"])
            return self.say(
                "preview",
                f"{detail} • ₹{quote['total']} • {quote['eta']} min. Confirm this order?",
                quote=quote,
                approval="confirm",
                _pending=pending,
            )
        if a == "clear":
            self.out["_request"] = ""
            return await self.mutate({"action": "clear"})
        if a == "remove" and index:
            lines = lines[index - 1 : index]
        elif a == "remove" and words[-1] not in ("item", "it", "one"):
            lines = [x for x in lines if words[-1] in x["name"].lower()]
        elif len(lines) > 1 and prev.get("_line"):
            lines = [x for x in lines if x["id"] == prev["_line"]]
        if len(lines) != 1:
            return self.say("clarify", "Which cart item do you mean?")
        if a == "quantity" and q.startswith("isko "):
            index = number(words[1])
        if a == "quantity" and not 1 <= index <= 50:
            return self.say("clarify", "How many portions, from 1 to 50?")
        return await self.mutate(
            {
                "action": "set" if a == "quantity" else "remove",
                "item_id": lines[0]["id"],
                "quantity": index or 1,
            }
        )

    def cap(self):
        return min(self.limits.get("budget", 1000000), self.p["budget"] or 1000000)

    async def mutate(self, data):
        cart = await self.invoke("add_to_cart", data=data, restrictions=self.limits)
        line = next((x["id"] for x in cart["items"] if x["dish_id"] == data.get("dish_id")), None)
        warn = " Above your saved budget. Approval needed at checkout." if cart["over_budget"] else ""
        return self.say(
            "cart",
            f"Updated your cart. Total ₹{cart['total']}.{warn}",
            f"Cart update ho gaya. Total ₹{cart['total']}.{warn}",
            _line=line or data.get("item_id"),
        )

    async def recommend(self, state):
        try:
            return await self.find()
        except Conflict as exc:
            return self.say("blocked", str(exc))

    async def find(self):
        q = self.q
        parsed = constraints(q)
        limits = self.limits
        limits["allergens"] = sorted(set(limits.get("allergens", [])) | set(parsed["allergens"]))
        for key, value in (("max_eta", parsed["max_eta"]), ("budget", parsed["max_price"])):
            if value is not None:
                if not 1 <= value <= (1440 if key == "max_eta" else 1000000):
                    return self.say("clarify", "What positive price or delivery time should I use?")
                limits[key] = value
        if parsed["diet"]:
            limits["diet"] = min(
                [limits.get("diet", "nonveg"), parsed["diet"]],
                key=["jain", "veg", "eggetarian", "nonveg"].index,
            )
        if re.search(
            r"\b(?:sesame|mustard|celery|kiwi|sulphites?|lupin|sunflower|coconut)\b", q
        ) and re.search(r"allerg|without|avoid|free|no |nahi", q):
            return self.say(
                "blocked",
                "That ingredient is not covered by our allergen labels. Please check with the restaurant.",
            )
        if (
            re.search(r"allerg|without|avoid|\bno\b|nahi", q)
            and not parsed["allergens"]
            and not re.search(r"\bno (?:meat|nonveg)\b", q)
        ):
            return self.say(
                "blocked",
                "I cannot verify that exclusion from this menu. Please review allergens before choosing.",
            )
        replace = re.search(r"replace (.+?) with (.+)|(.+?) hata do aur (.+?) add kar do", q)
        quantity = re.search(
            r"\b(?:order|add|get me|for) (\d+|two|three|four|five|six|ten)\b(?!\s*(?:min|rupees))", q
        )
        alternative = getattr(self, "alternative", None)
        qty = self.prev["_portions"] if alternative else number(quantity[1]) if quantity else 1
        if not 1 <= qty <= 50:
            return self.say("clarify", "How many portions from 1 to 50?")
        cart = None
        if (
            replace
            or limits.get("allergens")
            or limits.get("diet")
            or "budget" in limits
            or "max_eta" in limits
        ):
            cart = await self.invoke("view_cart")
            if cart["items"]:
                await self.invoke("add_to_cart", data={"action": "restrict"}, restrictions=limits)
        if replace:
            old, new = replace[1] or replace[3], replace[2] or replace[4]
            lines = [x for x in cart["items"] if old in x["name"].lower() or old == "it"]
            if len(lines) != 1:
                return self.say("clarify", "Which single cart item should I replace?")
            self.out["_replace"] = lines[0]["id"]
            qty = lines[0]["quantity"]
            q = new
        follow = re.match(
            r"^(?:under|below|instead|only|also|without|make it cheaper|budget|less spicy|peanuts? nahi)\b",
            q,
        )
        if follow and self.prev.get("_request"):
            q = self.prev["_request"] + " " + q
        self.out["_request"] = q[-500:]
        get_stream_writer()({"progress": "Checking your preferences"})
        # Exact named items already have typed filters. Avoid a network round trip
        # unless the request also needs a ranking decision.
        known = grounded(q, {})
        if (
            alternative
            or (known["dish_name"] or known["restaurant_name"] or known["cuisine"])
            and not re.search(
                r"\b(best|top|rated|fastest|quick|cheap|affordable|economical|jaldi|sasta)\b", q
            )
        ):
            state = {"filters": {}, "provider": "local", "tokens": {}}
        else:
            try:
                state = await asyncio.wait_for(parse({"text": q, "reuse": True}), 6)
            except TimeoutError:
                state = {"filters": {}, "provider": "timeout", "tokens": {}}
        self.out.update(provider=state["provider"], tokens=state["tokens"])
        f = dict(alternative) if alternative else grounded(q, state["filters"])
        f.update(
            diet=limits.get("diet"),
            allergens=limits["allergens"],
            max_price=min(f["max_price"], self.cap() // qty),
            max_eta=limits.get("max_eta", 1440),
        )
        if self.prev.get("_request") and follow and "cheaper" in self.q and self.prev.get("choices"):
            f["max_price"] = min(f["max_price"], min(x["price"] for x in self.prev["choices"]) - 1)
        if replace and len(cart["items"]) > 1:
            f["restaurant_name"] = cart["restaurant_name"]
        usual = bool(re.search(r"\b(usual|favourite|favorite|normally)\b", q))
        history = await habits(self.uid) if usual else {}
        if usual and not history.get("dishes"):
            return self.say("clarify", "No recent favourites yet. What dish would you like?")
        if usual:
            f.update(
                dish_name=history["dishes"][0].split(" (")[0], restaurant_name=history["restaurants"][0]
            )
        if "cheaper" in q:
            f["sort"] = "price"
        meal = next((key for key in MEALS if key in q), None)
        if "right now" in q or "this time" in q:
            hour = datetime.now(timezone(timedelta(hours=5, minutes=30))).hour
            meal = (
                "breakfast"
                if hour < 11
                else "lunch"
                if hour < 16
                else "snack"
                if hour < 19
                else "dinner"
            )
        if not any(
            (
                meal,
                f["dish_name"],
                f["cuisine"],
                f["restaurant_name"],
                parsed["spice"],
                limits.get("budget"),
                limits.get("diet"),
                limits["allergens"],
                limits.get("max_eta"),
                f.get("min_rating"),
                "food" in q,
            )
        ):
            return self.say("clarify", "Which dish, cuisine or budget should I look for?")
        # Rank restaurants with search, then reuse the literal dish filter
        # without repeating the vector lookup for every menu.
        lookup = f
        if f["dish_name"] and " " not in f["dish_name"]:
            lookup = f | {"q": f["dish_name"]}
        found = await self.invoke("search_restaurants", filters=lookup)
        matches = []
        for restaurant in found["items"][:3]:
            menu = await self.invoke(
                "get_menu", restaurant_id=restaurant["id"], filters=f | {"limit": 25}
            )
            for d in menu["items"]:
                if not permits(d, self.p["diet"], self.p["allergens"] + limits["allergens"]):
                    continue
                if replace and (
                    d["id"] == lines[0]["dish_id"] or (old != "it" and old in d["name"].lower())
                ):
                    continue
                if usual and d["id"] not in history["ids"]:
                    continue
                matches.append(d | {"quantity": qty})
            if matches and not meal:
                break

        def rank(d):
            return (
                not any(x in d["name"].lower() for x in MEALS.get(meal, ())),
                {"price": d["price"], "eta": d["eta"], "rating": -d["rating"]}.get(
                    f["sort"], -d["score"]
                ),
                -d["rating"],
                d["eta"],
            )

        choices = []
        for d in sorted(matches, key=rank):
            if any(c["name"] == d["name"] for c in choices):
                continue
            choices.append(d)
            get_stream_writer()({"choice": d})
            if len(choices) == 3:
                break
        if not choices:
            warning = ""
            # Offer a grounded alternative without silently switching the requested
            # restaurant or dish. Only a new user request may select it.
            question = " Which alternative should I check?"
            if not (alternative or usual or replace) and any(
                f[k] for k in ("restaurant_name", "dish_name", "cuisine")
            ):
                broader = f | {"restaurant_name": "", "dish_name": "", "cuisine": "", "limit": 1}
                if " " in f["dish_name"]:
                    broader["dish_name"] = f["dish_name"].split()[-1]
                nearby = await self.invoke("search_restaurants", filters=broader)
                if not nearby["items"] and broader["dish_name"]:
                    broader["dish_name"] = ""
                    nearby = await self.invoke("search_restaurants", filters=broader)
                if nearby["items"]:
                    alt = nearby["items"][0]
                    if alt["price"] * qty > 2000:
                        warning = " Orders above ₹2,000 require a second approval."
                    question = (
                        f" Would you like to see {broader['dish_name'] or alt['cuisine']} options"
                        f" from {alt['name']} for {qty} portion{'s' if qty != 1 else ''} instead?"
                    )
                    self.out["_alternative"] = broader | {"restaurant_name": alt["name"]}
                    self.out["_portions"] = qty
            return self.say(
                "unavailable",
                (
                    f"I couldn't find {f['restaurant_name'].title()} with matching items in {self.p['city']}."
                    if f["restaurant_name"]
                    else f"No matching {f['dish_name'] or f['cuisine'] or 'item'} in {self.p['city']} fits your restrictions."
                )
                + warning
                + question,
                "Is range mein match nahi mila. Koi aur dish dekhein?",
            )
        high = any(x["price"] * qty > 2000 for x in choices)
        action = "Choose a replacement" if replace else "Choose a dish"
        return self.say(
            "suggest",
            action
            + " below, then confirm at checkout."
            + (" Totals above ₹2,000 need a second approval." if high else ""),
            "Yeh options mile. Dish chuniye aur checkout par confirm karein.",
            choices=choices,
            high_value=high,
        )
