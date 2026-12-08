import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { expect, it } from "vitest";

import { server } from "@/test/server";
import { withQueryClient } from "@/test/utils";

import { GmailSyncApproval } from "./GmailSyncApproval";

it("displays Google's approval and sends only the choice made by the user", async () => {
  const user = userEvent.setup();
  const path = "*/api/gmail/sync/gmail-run/approval";
  const decisions: unknown[] = [];
  const prompt = {
    id: "prompt-a", title: "Open this thread?", tool: "get_thread",
    message: "Read a **recruiting thread**. ![External image](https://example.test/pixel)",
    choices: [
      { value: "ALLOW_ONCE", label: "Allow once" },
      { value: "ALLOW_TOOL_ALWAYS", label: "Always allow this tool" },
      { value: "DENY_ONCE", label: "Don't allow" },
    ],
  };
  server.use(
    http.get(path, () => HttpResponse.json(decisions.length ? null : prompt)),
    http.post(path, async ({ request }) => {
      decisions.push(await request.json());
      return new HttpResponse(null, { status: 204 });
    }),
  );
  render(<GmailSyncApproval runId="gmail-run" />, { wrapper: withQueryClient });

  expect(await screen.findByRole("dialog", { name: "Gmail needs your approval" })).toBeInTheDocument();
  expect(screen.getByText("recruiting thread")).toBeInTheDocument();
  expect(screen.queryByRole("img")).not.toBeInTheDocument();
  expect(decisions).toEqual([]);
  await user.click(screen.getByRole("button", { name: "Allow once" }));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  expect(decisions).toEqual([{ approvalId: "prompt-a", choice: "ALLOW_ONCE" }]);
});
