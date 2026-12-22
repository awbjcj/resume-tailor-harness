import { useState } from "react";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { changeLanguage } from "@/i18n";
import { ModelPicker, ModelTuningControls } from "./ModelPicker";
import type { ProviderModelCatalog } from "./use-model-catalog";

const KNOWN_MODEL = "openai:gpt-5.5";
const CATALOG: ProviderModelCatalog[] = [
  {
    provider: "openai",
    label: "OpenAI",
    hasKey: true,
    models: [
      {
        id: KNOWN_MODEL,
        label: "GPT-5.5",
        available: true,
        supportsReasoning: true,
        supportsNativeSearch: true,
        reasoningEfforts: ["none", "low", "medium", "high", "xhigh"],
        tiers: ["mid"],
      },
    ],
  },
];

function Harness() {
  const [value, setValue] = useState(KNOWN_MODEL);
  return (
    <>
      <ModelPicker value={value} onChange={setValue} catalog={CATALOG} />
      <button type="button" onClick={() => setValue(KNOWN_MODEL)}>Discard</button>
    </>
  );
}

describe("ModelPicker", () => {
  it("enables only models with access when a provider is partially available", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    const model = CATALOG[0].models[0];
    const catalog: ProviderModelCatalog[] = [{
      ...CATALOG[0],
      models: [
        { ...model, available: false },
        { ...model, id: "openai:gpt-6-luna", label: "GPT-6 Luna", available: true },
      ],
    }];
    render(<ModelPicker value="" onChange={onChange} catalog={catalog} />);
    await user.click(screen.getByRole("combobox"));
    const unavailable = await screen.findByRole("option", { name: /GPT-5.5/ });
    expect(unavailable).toHaveAttribute("aria-disabled", "true");
    await user.click(unavailable);
    expect(onChange).not.toHaveBeenCalled();
    await user.click(screen.getByRole("option", { name: /GPT-6 Luna/ }));
    expect(onChange).toHaveBeenCalledWith("openai:gpt-6-luna");
  });

  it("lists only the provider's model for the selected tier", async () => {
    const user = userEvent.setup();
    const catalog: ProviderModelCatalog[] = CATALOG.map((provider) => ({
      ...provider,
      models: [...provider.models, {
        ...provider.models[0],
        id: "openai:gpt-6-luna",
        label: "GPT-6 Luna",
        tiers: ["cheap"],
      }],
    }));
    render(<ModelPicker tier="cheap" value="" onChange={vi.fn()} catalog={catalog} />);

    await user.click(screen.getByRole("combobox"));
    expect(await screen.findByRole("option", { name: /GPT-6 Luna/ })).toBeInTheDocument();
    expect(screen.queryByRole("option", { name: /GPT-5.5/ })).toBeNull();
  });

  it("leaves custom mode when the parent restores a catalog value", async () => {
    const user = userEvent.setup();
    render(<Harness />);

    await user.click(screen.getByRole("combobox"));
    await user.click(await screen.findByRole("option", { name: "Custom model ID…" }));
    const input = screen.getByPlaceholderText(/provider:model-id/);
    await user.clear(input);
    await user.type(input, "openai:custom-model");

    await user.click(screen.getByRole("button", { name: "Discard" }));

    expect(screen.queryByPlaceholderText(/provider:model-id/)).not.toBeInTheDocument();
    expect(screen.getByRole("combobox")).toHaveTextContent("GPT-5.5");
  });

  describe("DeepSeek pricing badge", () => {
    beforeEach(() => {
      // Freeze the pricing clock while leaving interaction timers live.
      vi.useFakeTimers({ toFake: ["Date"] });
      vi.setSystemTime(new Date("2026-08-17T02:00:00Z")); // a peak-hour moment
    });

    afterEach(() => {
      vi.useRealTimers();
    });

    it("shows live peak/off-peak status only in the DeepSeek group", async () => {
      const catalog: ProviderModelCatalog[] = [
        ...CATALOG,
        {
          provider: "deepseek",
          label: "DeepSeek",
          hasKey: true,
          models: [
            {
              id: "deepseek:deepseek-v4-flash",
              label: "DeepSeek V4 Flash",
              available: true,
              supportsReasoning: false,
              supportsNativeSearch: false,
              reasoningEfforts: ["none", "low", "high", "max"],
              tiers: ["cheap"],
            },
          ],
        },
      ];
      const user = userEvent.setup();
      render(<ModelPicker value={KNOWN_MODEL} onChange={vi.fn()} catalog={catalog} />);

      await user.tab();
      await user.keyboard("{Enter}");

      const openaiGroup = await screen.findByRole("group", { name: /OpenAI/ });
      expect(within(openaiGroup).queryByText("Peak")).not.toBeInTheDocument();
      const deepseekGroup = screen.getByRole("group", { name: /DeepSeek/ });
      expect(within(deepseekGroup).getByText("Peak")).toBeInTheDocument();
    });
  });

  it("lets the user pick a reasoning effort level", async () => {
    const user = userEvent.setup();
    const onEffort = vi.fn();
    render(
      <ModelTuningControls
        modelId={KNOWN_MODEL}
        reasoningEffort={null}
        catalog={CATALOG}
        onReasoningEffortChange={onEffort}
      />,
    );

    const effortGroup = screen.getByRole("group", { name: "Effort" });
    await user.click(within(effortGroup).getByRole("button", { name: "Extra high" }));
    expect(onEffort).toHaveBeenCalledWith("xhigh");
  });

  it("localizes model capability and reasoning labels without changing their values", async () => {
    await changeLanguage("zh-CN");
    const user = userEvent.setup();
    const onEffort = vi.fn();
    render(
      <>
        <ModelPicker value={KNOWN_MODEL} onChange={vi.fn()} catalog={CATALOG} />
        <ModelTuningControls
          modelId={KNOWN_MODEL}
          reasoningEffort={null}
          catalog={CATALOG}
          onReasoningEffortChange={onEffort}
        />
      </>,
    );

    await user.click(screen.getByRole("combobox"));
    expect(await screen.findByText("推理")).toBeInTheDocument();
    expect(screen.getByText("搜索")).toBeInTheDocument();

    const effortGroup = screen.getByRole("group", { name: "推理强度" });
    await user.click(within(effortGroup).getByRole("button", { name: "极高" }));
    expect(onEffort).toHaveBeenCalledWith("xhigh");
  });

  it("renders nothing when the selected model has no reasoning effort levels", () => {
    const onEffort = vi.fn();
    const { container } = render(
      <ModelTuningControls
        modelId="openai:no-reasoning"
        reasoningEffort={null}
        catalog={[
          {
            provider: "openai",
            label: "OpenAI",
            hasKey: true,
            models: [
              {
                id: "openai:no-reasoning",
                label: "No Reasoning",
                available: true,
                supportsReasoning: false,
                supportsNativeSearch: false,
                reasoningEfforts: [],
                tiers: ["cheap"],
              },
            ],
          },
        ]}
        onReasoningEffortChange={onEffort}
      />,
    );

    expect(container).toBeEmptyDOMElement();
  });
});
