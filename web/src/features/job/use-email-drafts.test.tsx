import { renderHook } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, expect, it, vi } from "vitest";

import { server } from "@/test/server";
import { withQueryClient } from "@/test/utils";
import { useSaveEmailDraft } from "./use-email-drafts";

afterEach(() => vi.restoreAllMocks());

it.each([true, false])("resumes a draft save only with approval (%s)", async (allow) => {
  const approval = { requestState: "synthetic", tool: "create_draft" };
  const requests: string[] = [];
  const confirm = vi.spyOn(window, "confirm").mockReturnValue(allow);
  server.use(http.post("/api/email-drafts/5/save", async ({ request }) => {
    requests.push(await request.text());
    if (requests.length === 1) {
      return HttpResponse.json({ error: {
        code: "GMAIL_APPROVAL_REQUIRED", message: "Synthetic preview", details: approval,
      } }, { status: 409 });
    }
    return HttpResponse.json({ id: 5, state: "saved" });
  }));
  const { result } = renderHook(() => useSaveEmailDraft(1), { wrapper: withQueryClient });
  const saved = await result.current.mutateAsync(5);
  expect(confirm).toHaveBeenCalledWith("Synthetic preview");
  expect(requests).toHaveLength(allow ? 2 : 1);
  if (allow) {
    expect(JSON.parse(requests[1])).toEqual(approval);
    expect(saved?.id).toBe(5);
  } else {
    expect(saved).toBeNull();
  }
});
