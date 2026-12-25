// @vitest-environment jsdom
import { expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { createElement } from "react";
import { Breakdown } from "../src/features/orders";
import type { Cart } from "../src/types/shop";
it("shows server totals and budget warning", () => {
  const cart = {
    items: [{ id: "x", quantity: 2, price: 343, name: "Dosa" }],
    total: 686,
    charges: 0,
    over_budget: true,
    budget: 500,
  } as Cart;
  render(createElement(Breakdown, { cart }));
  expect(screen.getByText("Total ₹686")).toBeTruthy();
  expect(screen.getByText(/Above your ₹500/)).toBeTruthy();
});
