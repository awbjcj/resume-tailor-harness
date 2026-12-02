import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { expect, it } from "vitest";

import { server } from "@/test/server";
import { withQueryClient } from "@/test/utils";
import { EmailDraftPreview } from "./EmailDraftPreview";

it.each([true, false])("resumes a draft save only with approval (%s)", async (allow) => {
  const user = userEvent.setup();
  const approval = { requestState: "synthetic", tool: "create_draft" };
  const requests: string[] = [];
  const draft = { jobId: 1, id: 5, state: "generated", draftType: "follow_up", toAddr: "team@example.test", subject: "Follow-up", body: "Thank you", createdAt: "" };
  server.use(http.post("/api/email-drafts/5/save", async ({ request }) => {
    requests.push(await request.text());
    if (requests.length === 1) {
      return HttpResponse.json({ error: {
        code: "GMAIL_APPROVAL_REQUIRED", message: "Synthetic preview", details: approval,
      } }, { status: 409 });
    }
    return HttpResponse.json({ ...draft, state: "saved" });
  }));
  render(<EmailDraftPreview draft={draft} jobId={1} />, { wrapper: withQueryClient });
  const save = screen.getByRole("button", { name: "Save to Gmail drafts" });
  await user.click(save);
  const dialog = await screen.findByRole("alertdialog", { name: "Allow Gmail to save this draft?" });
  expect(within(dialog).getByText("Synthetic preview")).toBeVisible();
  expect(requests).toEqual([""]);
  await user.click(within(dialog).getByRole("button", { name: allow ? "Allow once" : "Cancel" }));
  await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
  if (allow) {
    await waitFor(() => expect(requests).toHaveLength(2));
    expect(JSON.parse(requests[1])).toEqual(approval);
  } else {
    expect(requests).toHaveLength(1);
  }
});
