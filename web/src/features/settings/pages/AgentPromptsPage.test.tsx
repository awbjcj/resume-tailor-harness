import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { changeLanguage } from "@/i18n";
import { withQueryClient } from "@/test/utils";
import { AgentPromptsPage } from "./AgentPromptsPage";

const save = vi.fn();
const queryState = vi.hoisted(() => ({ failed: false }));
const items = [
  {
    key: "tailor-writer",
    title: "Resume writer",
    stage: "tailoring",
    description: "Writes a targeted resume under the profile fact-lock.",
    instructions: ["Rule one.", "Rule two."],
    guidance: null,
    editable: true,
  },
  {
    key: "reviewer-fact-check",
    title: "Fact-check reviewer",
    stage: "review",
    description: "Checks claims against profile evidence. Blocks unsupported claims by default.",
    instructions: ["Verify every claim."],
    guidance: "Check each claim against cited facts.",
    editable: true,
  },
  {
    key: "tailor-reviser",
    title: "Resume reviser",
    stage: "tailoring",
    description: "Revises drafts against reviewer feedback.",
    instructions: ["Revise carefully."],
    guidance: "Existing guidance text.",
    editable: true,
  },
  {
    key: "email-writer",
    title: "Email writer",
    stage: "email",
    description: "Drafts fact-grounded job-search emails.",
    instructions: [..."Draft a thoughtful email.", "Additional quality rules."],
    guidance: null,
    editable: true,
  },
];

vi.mock("../use-prompts", () => ({
  PROMPTS_KEY: ["agent-prompts"],
  usePrompts: () => ({ data: items, isPending: false, isError: queryState.failed, error: queryState.failed ? new Error("Refresh failed") : null }),
  useSaveGuidance: () => ({ mutate: save, isPending: false }),
}));

describe("AgentPromptsPage", () => {
  beforeEach(() => { save.mockClear(); queryState.failed = false; });
  afterEach(async () => { await changeLanguage("en"); });

  it("groups agents and reveals immutable base instructions", async () => {
    render(<AgentPromptsPage />, { wrapper: withQueryClient });
    expect(screen.getByRole("heading", { name: "Tailoring" })).toBeInTheDocument();
    await userEvent.click(screen.getByText("Resume writer"));
    expect(screen.getByText("Rule one.")).toBeInTheDocument();
  });

  it("localizes built-in labels while showing the original instructions and guidance", async () => {
    await changeLanguage("zh-CN");
    render(<AgentPromptsPage />, { wrapper: withQueryClient });

    expect(screen.getByText("内置指令以原文显示。")).toBeInTheDocument();
    expect(screen.getByText("依据个人资料中的事实撰写针对职位的简历。")).toBeInTheDocument();
    expect(screen.getByText("事实核查评审员")).toBeInTheDocument();
    await userEvent.click(screen.getByText("简历写作助手"));
    expect(screen.getByText("Rule one.")).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: /简历写作助手/ })).toHaveValue("");
  });

  it("displays character-split email instructions as readable text", async () => {
    render(<AgentPromptsPage />, { wrapper: withQueryClient });
    await userEvent.click(screen.getByText("Email writer"));

    expect(screen.getByText("Draft a thoughtful email.")).toBeInTheDocument();
    expect(screen.getByText("Additional quality rules.")).toBeInTheDocument();
  });

  it("keeps draft guidance when prompt search hides and reveals the editor", async () => {
    const user = userEvent.setup();
    render(<AgentPromptsPage />, { wrapper: withQueryClient });
    await user.click(screen.getByText("Resume writer"));
    await user.type(screen.getByLabelText("Your guidance for Resume writer"), "Keep examples short.");
    await user.type(screen.getByRole("textbox", { name: "Search agent prompts" }), "email writer");
    expect(screen.queryByRole("heading", { name: "Tailoring" })).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Email" })).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Clear search" }));
    expect(screen.getByLabelText("Your guidance for Resume writer")).toHaveValue("Keep examples short.");
  });

  it("saves guidance for writers", async () => {
    render(<AgentPromptsPage />, { wrapper: withQueryClient });
    await userEvent.click(screen.getByText("Resume writer"));
    await userEvent.type(screen.getByLabelText("Your guidance for Resume writer"), "Punchy verbs.");
    await userEvent.click(screen.getByRole("button", { name: "Save guidance" }));
    expect(save).toHaveBeenCalledWith({
      key: "tailor-writer",
      guidance: "Punchy verbs.",
    }, expect.objectContaining({ onSuccess: expect.any(Function) }));
  });

  it("keeps unsaved guidance when a background refresh fails", async () => {
    const user = userEvent.setup();
    const view = render(<AgentPromptsPage />, { wrapper: withQueryClient });
    await user.click(screen.getByText("Resume writer"));
    await user.type(screen.getByLabelText("Your guidance for Resume writer"), "Keep this draft.");
    queryState.failed = true;
    view.rerender(<AgentPromptsPage />);
    expect(screen.getByRole("alert")).toHaveTextContent("Refresh failed");
    expect(screen.getByLabelText("Your guidance for Resume writer")).toHaveValue("Keep this draft.");
  });

  it("saves the fact-check procedure while showing its evidence rules", async () => {
    render(<AgentPromptsPage />, { wrapper: withQueryClient });
    await userEvent.click(screen.getByText("Fact-check reviewer"));
    expect(screen.getByText("Verify every claim.")).toBeInTheDocument();
    const guidance = screen.getByLabelText("Your guidance for Fact-check reviewer");
    await userEvent.clear(guidance);
    await userEvent.type(guidance, "Check metrics first.");
    await userEvent.click(screen.getByRole("button", { name: "Save guidance" }));
    expect(save).toHaveBeenLastCalledWith({
      key: "reviewer-fact-check",
      guidance: "Check metrics first.",
    }, expect.objectContaining({ onSuccess: expect.any(Function) }));
  });

  it("resetting one agent clears just its guidance", async () => {
    const user = userEvent.setup();
    render(<AgentPromptsPage />, { wrapper: withQueryClient });

    await user.click(screen.getByText("Resume reviser"));
    await user.click(screen.getByRole("button", { name: /reset this agent/i }));

    await waitFor(() =>
      expect(save).toHaveBeenCalledWith({ key: "tailor-reviser", guidance: "" }, expect.objectContaining({ onSuccess: expect.any(Function) })),
    );
  });

  it("resets the fact-check procedure guidance", async () => {
    const user = userEvent.setup();
    render(<AgentPromptsPage />, { wrapper: withQueryClient });

    await user.click(screen.getByText("Fact-check reviewer"));
    await user.click(screen.getByRole("button", { name: /reset this agent/i }));
    expect(save).toHaveBeenCalledWith({ key: "reviewer-fact-check", guidance: "" }, expect.objectContaining({ onSuccess: expect.any(Function) }));
  });
});
