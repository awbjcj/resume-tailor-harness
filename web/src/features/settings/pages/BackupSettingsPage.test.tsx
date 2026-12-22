import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { server } from "@/test/server";
import { withQueryClient } from "@/test/utils";
import { BackupSettingsPage } from "./BackupSettingsPage";

function holdRequest() {
  let release!: () => void;
  const pending = new Promise<void>((resolve) => { release = resolve; });
  return { pending, release };
}

beforeEach(() => {
  server.use(
    http.get("*/api/settings/sections", () =>
      HttpResponse.json({
        sections: [
          { id: "sources", label: "Company sources", customized: true },
          { id: "prune", label: "Pruning", customized: false },
        ],
      }),
    ),
    http.post("*/api/settings/bundle/preview", () =>
      HttpResponse.json({
        version: 1,
        exportedAt: "2026-07-23T00:00:00+00:00",
        sections: [{ id: "sources", label: "Company sources", customized: true }],
        unknownSections: [],
      }),
    ),
  );
});

describe("BackupSettingsPage", () => {
  it("lists every section with its customized state and reset control", async () => {
    render(<BackupSettingsPage />, { wrapper: withQueryClient });
    expect(await screen.findByText("Company sources")).toBeInTheDocument();
    expect(screen.getByText("Pruning")).toBeInTheDocument();
    expect(screen.getByText("Customized")).toBeInTheDocument();
    expect(screen.getByText("Default")).toBeInTheDocument();
    expect(
      screen.getAllByRole("button", { name: /reset to defaults/i }),
    ).toHaveLength(2);
  });

  it("keeps the previewed bundle selected during application and allows reusing it afterwards", async () => {
    const applied = vi.fn();
    const applying = holdRequest();
    server.use(http.post("*/api/settings/bundle", async () => {
      applied();
      await applying.pending;
      return HttpResponse.json({ applied: ["sources"] });
    }));
    const user = userEvent.setup();
    render(<BackupSettingsPage />, { wrapper: withQueryClient });
    await screen.findByText("Company sources");

    const file = new File(["x"], "bundle.tar.gz", { type: "application/gzip" });
    const input = screen.getByLabelText(/bundle file/i);
    await user.upload(input, file);

    expect(
      await screen.findByText(/this bundle will replace/i),
    ).toBeInTheDocument();
    expect(applied).not.toHaveBeenCalled();

    await user.click(screen.getByRole("button", { name: /apply bundle/i }));
    await waitFor(() => expect(applied).toHaveBeenCalled());
    try {
      expect(input).toBeDisabled();
    } finally {
      applying.release();
    }
    await waitFor(() => expect(input).toHaveValue(""));
    await waitFor(() => expect(input).toBeEnabled());
    await user.upload(input, file);
    expect(await screen.findByText(/this bundle will replace/i)).toBeInTheDocument();
  });

  it("stops loading when the file is cleared during a preview", async () => {
    const preview = holdRequest();
    server.use(http.post("*/api/settings/bundle/preview", async () => {
      await preview.pending;
      return HttpResponse.json({ sections: [], unknownSections: [] });
    }));
    const user = userEvent.setup();
    render(<BackupSettingsPage />, { wrapper: withQueryClient });
    const input = screen.getByLabelText(/bundle file/i);
    await user.upload(input, new File(["x"], "bundle.tgz", { type: "application/gzip" }));
    await screen.findByText(/reading settings bundle/i);
    fireEvent.change(input, { target: { files: [] } });
    preview.release();
    expect(screen.queryByText(/reading settings bundle/i)).not.toBeInTheDocument();
  });

  it("keeps the newest preview when requests resolve out of order", async () => {
    const first = holdRequest();
    let previewRequests = 0;
    let firstReturned = false;
    server.use(
      http.post("*/api/settings/bundle/preview", async () => {
        previewRequests += 1;
        const requestNumber = previewRequests;
        if (requestNumber === 1) {
          await first.pending;
          firstReturned = true;
        }
        return HttpResponse.json({
          version: 1,
          exportedAt: "2026-07-23T00:00:00+00:00",
          sections: [{
            id: String(requestNumber),
            label: requestNumber === 1 ? "Preview A" : "Preview B",
            customized: true,
          }],
          unknownSections: [],
        });
      }),
    );
    const user = userEvent.setup();
    render(<BackupSettingsPage />, { wrapper: withQueryClient });
    const input = screen.getByLabelText(/bundle file/i);

    await user.upload(
      input,
      new File(["a"], "first.tar.gz", { type: "application/gzip" }),
    );
    await waitFor(() => expect(previewRequests).toBe(1));
    await user.upload(
      input,
      new File(["b"], "second.tar.gz", { type: "application/gzip" }),
    );

    const summary = (await screen.findByText(/this bundle will replace/i)).closest(
      "p",
    );
    expect(summary).not.toBeNull();
    expect(summary).toHaveTextContent("Preview B");
    first.release();
    await waitFor(() => expect(firstReturned).toBe(true));
    expect(summary).toHaveTextContent("Preview B");
  });
});
