import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { changeLanguage } from "@/i18n";

const mocks = vi.hoisted(() => ({ upsert: vi.fn() }));
vi.mock("./use-job-mutations", () => ({
  useUpsertApplication: () => ({ mutate: mocks.upsert, isPending: false }),
}));
vi.mock("./ApplicationTimeline", () => ({
  ApplicationTimeline: ({ jobId }: { jobId: number }) => <div>timeline for {jobId}</div>,
}));

import { ApplicationEditor } from "./ApplicationEditor";

const application = {
  id: 7,
  jobId: 42,
  status: "interview",
  notes: "applied via referral",
  submittedAt: null,
  updatedAt: "2026-01-01T00:00:00Z",
};

describe("ApplicationEditor", () => {
  beforeEach(async () => {
    mocks.upsert.mockReset();
    await changeLanguage("en");
  });

  it("shows status as a header and notes as a textarea", () => {
    render(<ApplicationEditor jobId={42} application={application} />);
    expect(screen.getByText("Interview")).toBeInTheDocument();
    expect(screen.getByText("timeline for 42")).toBeInTheDocument();
    expect(screen.getByLabelText(/application notes/i).tagName).toBe("TEXTAREA");
  });

  it("reveals and saves a manual status override", async () => {
    const user = userEvent.setup();
    render(<ApplicationEditor jobId={42} application={application} />);
    expect(screen.queryByLabelText(/override status/i)).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /override/i }));
    await user.selectOptions(screen.getByLabelText(/override status/i), "rejected");
    await user.click(screen.getByRole("button", { name: /^save$/i }));
    expect(mocks.upsert.mock.calls[0][0]).toEqual({ status: "rejected" });
  });

  it("autosaves notes without sending an unsaved collapsed status override", async () => {
    const user = userEvent.setup();
    render(<ApplicationEditor jobId={42} application={application} />);

    await user.click(screen.getByRole("button", { name: /override/i }));
    await user.selectOptions(screen.getByLabelText(/override status/i), "rejected");
    await user.click(screen.getByRole("button", { name: /override/i }));

    const notes = screen.getByLabelText(/application notes/i);
    await user.clear(notes);
    await user.type(notes, "new referral context");
    await user.tab();

    expect(mocks.upsert.mock.calls[0][0]).toEqual({ notes: "new referral context" });
    await user.click(screen.getByRole("button", { name: /override/i }));
    expect(screen.getByLabelText(/override status/i)).toHaveValue("interview");
  });

  it("preserves a note draft across timeline refreshes and clears it between jobs", async () => {
    const user = userEvent.setup();
    const { rerender } = render(<ApplicationEditor jobId={42} application={application} />);
    const notes = screen.getByLabelText(/application notes/i);
    await user.clear(notes);
    await user.type(notes, "my draft");
    rerender(<ApplicationEditor jobId={42} application={{
      ...application, status: "offer", updatedAt: "2026-01-03T00:00:00Z",
    }} />);
    expect(screen.getByText("Offer")).toBeInTheDocument();
    expect(screen.getByLabelText(/application notes/i)).toHaveValue("my draft");
    rerender(<ApplicationEditor jobId={43} application={null} />);
    await user.type(screen.getByLabelText(/application notes/i), "new job");
    rerender(<ApplicationEditor jobId={44} application={null} />);
    expect(screen.getByLabelText(/application notes/i)).toHaveValue("");
  });

  it("represents an intentional clear as null", async () => {
    const user = userEvent.setup();
    render(<ApplicationEditor jobId={42} application={application} />);
    await user.clear(screen.getByLabelText(/application notes/i));
    await user.tab();
    expect(mocks.upsert.mock.calls[0][0]).toEqual({ notes: null });
  });

  it("keeps status payload values canonical when the interface is Chinese", async () => {
    await changeLanguage("zh-CN");
    const user = userEvent.setup();
    render(<ApplicationEditor jobId={42} application={application} />);

    expect(screen.getByText("面试中")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "手动更改" }));
    const status = screen.getByRole("combobox");
    expect(screen.getByRole("option", { name: "已拒绝" })).toHaveValue("rejected");
    await user.selectOptions(status, "rejected");
    await user.click(screen.getByRole("button", { name: "保存" }));

    expect(mocks.upsert.mock.calls[0][0]).toEqual({ status: "rejected" });
  });
});
