import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { AuthLayout } from "./AuthLayout";

describe("AuthLayout", () => {
  it("renders one main landmark and keeps the workflow canvas decorative", () => {
    const { container } = render(
      <AuthLayout title="Sign in" description="Welcome back">
        <p>Form</p>
      </AuthLayout>,
    );
    expect(screen.getAllByRole("main")).toHaveLength(1);
    expect(screen.getByRole("heading", { name: "Sign in" })).toBeInTheDocument();
    expect(container.querySelector("[data-slot='auth-brand']")).toHaveAttribute(
      "aria-hidden",
      "true",
    );
    const story = container.querySelector("[data-slot='auth-brand-story']");
    const visual = container.querySelector("[data-slot='auth-brand-visual']");
    const copy = container.querySelector("[data-slot='auth-brand-copy']");
    expect(story).toBeInTheDocument();
    expect(visual).toHaveAttribute("aria-hidden", "true");
    expect(story).toContainElement(visual as SVGElement);
    expect(copy).toBeInTheDocument();
    expect(story).toContainElement(copy as HTMLElement);
    expect(container.querySelector("[data-slot='auth-brand'] img")).toBeNull();
    expect(screen.queryByText("Secure workspace")).not.toBeInTheDocument();
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
    expect(screen.getByRole("region", { name: "AI uses the facts you share" })).toBeInTheDocument();
    expect(container.querySelector("[data-slot='auth-brand']")).not.toContainElement(screen.getByRole("main"));
  });
});
