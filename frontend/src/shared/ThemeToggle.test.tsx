// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import ThemeToggle from "./ThemeToggle";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  delete document.documentElement.dataset.appearance;
  localStorage.removeItem("dsAppearance");
  document.cookie = "dsAppearance=; Path=/; Max-Age=0";
});

it("keeps the selected appearance between setup and Studio and can restore light mode", () => {
  render(<ThemeToggle />);
  fireEvent.click(screen.getByRole("button", { name: "Dark mode" }));
  expect(localStorage.getItem("dsAppearance")).toBe("dark");
  expect(document.cookie).toContain("dsAppearance=dark");
  cleanup();
  render(<ThemeToggle />);
  fireEvent.click(screen.getByRole("button", { name: "Light mode" }));
  expect(document.documentElement.dataset.appearance).toBe("light");
  expect(document.cookie).toContain("dsAppearance=light");
});

it("can still toggle when the browser blocks storage", () => {
  document.documentElement.dataset.appearance = "dark";
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("disabled"); });
  render(<ThemeToggle />);
  fireEvent.click(screen.getByRole("button", { name: "Light mode" }));
  expect(document.documentElement.dataset.appearance).toBe("light");
});
