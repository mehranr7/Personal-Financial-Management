import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";
import { ForecastCard } from "./ForecastCard";
import { readForecast } from "./forecast";

const row = {month: "2030-01", income: "0", fixed: "30.1234", amount: "10", variable: null,
  expenses: null, surplus: null};
const input = {version: 1, currency: "EUR", months: [row]};

it("keeps precise amounts and excludes private detail from the snapshot", () => {
  const snapshot = readForecast({...input, id: "private", months: [{...row, due: [{name: "private"}]}]});
  expect(snapshot).toEqual(input);
});

it("rejects unknown schemas, missing amounts, malformed months and duplicates", () => {
  for (const change of [{version: 2}, {currency: "USD"}, {months: []}, {months: [row, row]},
    ...[{fixed: "NaN"}, {month: "2030-13"}, {income: undefined}, {amount: 10}].map(m => ({months: [{...row, ...m}]}))]) {
    expect(() => readForecast({...input, ...change})).toThrow();
  }
});

it("distinguishes unknown from zero and navigates to a deficit offline", async () => {
  const next = {...row, month: "2030-02", variable: "0", expenses: "30.1234", surplus: "-30.1234"};
  const data = readForecast({...input, months: [row, next]});
  const onSelect = vi.fn();
  const card = (selected: string) => <ForecastCard {...data} selected={selected} onSelect={onSelect} />;
  const {rerender} = render(card(row.month));
  expect(screen.getAllByText("Unavailable")).toHaveLength(3);
  expect(screen.getByText(/^0,00/)).toBeVisible();
  expect(screen.getByRole("button", {name: /Previous/})).toBeDisabled();
  await userEvent.click(screen.getByRole("button", {name: /Next/}));
  expect(onSelect).toHaveBeenCalledWith(next.month);
  rerender(card(next.month));
  expect(screen.getByText(/^-30,12/)).toBeVisible();
  expect(screen.getByRole("button", {name: /Next/})).toBeDisabled();
});
