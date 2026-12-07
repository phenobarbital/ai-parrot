import { fireEvent, render } from "@testing-library/svelte";
import { describe, expect, it } from "vitest";
import { AgentFormState } from "$lib/stores/agent-form.svelte";
import TabsAI from "./TabsAI.svelte";

const catalog = { knowledge_bases: [], llm_providers: ["google"], memory_types: ["memory"], operation_modes: ["adaptive"] };

describe("custom model opt-in", () => {
  it("starts disabled and persists a user toggle", async () => {
    const state = new AgentFormState();
    const { getByTestId } = render(TabsAI, { state, catalog });
    expect(state.values.allow_custom_llm).toBe(false);
    await fireEvent.click(getByTestId("field-allow_custom_llm"));
    expect(state.payload().allow_custom_llm).toBe(true);
  });

  it("can turn a saved opt-in off without persisting the caller capability", async () => {
    const state = new AgentFormState();
    state.load({ name: "bot", source: "database", allow_custom_llm: true, can_override_llm: true });
    const { getByTestId } = render(TabsAI, { state, catalog });
    await fireEvent.click(getByTestId("field-allow_custom_llm"));
    expect(state.payload().allow_custom_llm).toBe(false);
    expect(state.payload()).not.toHaveProperty("can_override_llm");
  });
});
