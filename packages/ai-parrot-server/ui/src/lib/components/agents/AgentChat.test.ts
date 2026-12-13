// ai-parrot (FEAT-476 TASK-2594): AgentChat.svelte tests — streaming,
// non-stream fallback, error bubble + retry, the policy-denial 401
// special case, and the "compact" variant's layout-store guard.
//
// The redirect-to-login mechanics of a *non-policy* 401 (clear storage,
// navigate with `?next=`) are `authStore.handle401()`'s job — already
// covered by `src/lib/stores/auth.test.ts` and wired through the shared
// axios interceptor in `src/lib/api/http.ts` (not reimplemented here).
// This suite only exercises the AgentChat-owned branch: policy-denial
// 401s (`/policy/i` in the error message) render a distinct "Access
// denied" bubble and are never persisted for a brand-new conversation;
// every other error (including an already-redirected plain 401) falls
// through to the generic error bubble with Retry.
import { fireEvent, render, screen, waitFor } from "@testing-library/svelte";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { AgentConversation, AgentMessage } from "$lib/types/agent";

const { chatService, wsService, streamChatWithAgent, streamChatWithBot, chatWithAgent } =
  vi.hoisted(() => ({
    chatService: {
      getConversations: vi.fn(async (): Promise<AgentConversation[]> => []),
      getMessages: vi.fn(async (): Promise<AgentMessage[]> => []),
      saveMessage: vi.fn(async (_message: AgentMessage) => {}),
      createConversation: vi.fn(async () => ({ id: "c1" })),
      updateConversationTitle: vi.fn(async () => {}),
      deleteConversation: vi.fn(async () => {}),
    },
    wsService: {
      connect: vi.fn(async () => {}),
      disconnect: vi.fn(),
      subscribe: vi.fn(),
      unsubscribe: vi.fn(),
      onMessage: vi.fn(() => () => {}),
    },
    streamChatWithAgent: vi.fn(),
    streamChatWithBot: vi.fn(),
    chatWithAgent: vi.fn(),
  }));

vi.mock("$lib/services/chat-db", () => ({ ChatService: chatService }));

vi.mock("$lib/services/websocket-service", () => ({ wsService }));

vi.mock("$lib/api/stream", () => ({ streamChatWithAgent, streamChatWithBot }));

vi.mock("$lib/api/agent", () => ({
  chatWithAgent,
  callAgentMethod: vi.fn(),
  sendVoiceNote: vi.fn(),
  checkVoiceSupport: vi.fn(async () => false),
}));

vi.mock("$lib/api/botChat", () => ({ chatWithBot: vi.fn() }));

vi.mock("$lib/stores/prompt-library.svelte", () => ({
  loadPrompts: vi.fn(async () => {}),
  getPrompts: () => [],
  getPublicPrompts: () => [],
  getUserPrompts: () => [],
  getStarterPrompts: () => [],
  isLoadingPrompts: () => false,
  getError: () => null,
  getCanAddMore: () => true,
  getPromptCount: () => 0,
  getCurrentAgentId: () => null,
  getChatbotId: () => null,
}));

vi.mock("$lib/stores/toast.svelte", () => ({
  toastStore: { success: vi.fn(), error: vi.fn(), info: vi.fn() },
}));

vi.mock("$lib/stores/notifications.svelte", () => ({
  notificationStore: { add: vi.fn(), remove: vi.fn() },
}));

vi.mock("$lib/stores/connections.svelte", () => ({
  connectionsStore: {
    items: [], loading: false, live: false, error: null,
    start: vi.fn(), stop: vi.fn(), refresh: vi.fn(async () => {}),
    onEvent: vi.fn(() => () => {}),
  },
}));

vi.mock("$lib/api/agents", () => ({ getAgent: vi.fn(async () => ({ name: "bot", source: "database", can_override_llm: false })) }));
import { getAgent } from "$lib/api/agents";
import { chatWithBot } from "$lib/api/botChat";
import AgentChat from "./AgentChat.svelte";
import * as chatLayout from "$lib/stores/agentchat-layout.svelte";
import { toastStore } from "$lib/stores/toast.svelte";

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(getAgent).mockResolvedValue({ name: "bot", source: "database", can_override_llm: false });
  localStorage.clear();
  chatService.getConversations.mockResolvedValue([]);
  chatService.getMessages.mockResolvedValue([]);
  chatService.createConversation.mockResolvedValue({ id: "c1" });
});

// AgentChat's stream toggle is internal state (not a prop) hydrated from
// `localStorage["stream_enabled_<agentId>"]` on mount (spec §2).
function enableStreamingFor(agentId: string) {
  localStorage.setItem(`stream_enabled_${agentId}`, "true");
}

async function sendMessage(text: string) {
  const textarea = screen.getByRole("textbox");
  await fireEvent.input(textarea, { target: { value: text } });
  await fireEvent.click(screen.getByTitle("Send message (Shift+Enter)"));
}

describe("AgentChat — streaming", () => {
  it("streams chunks and finalizes the assistant message", async () => {
    enableStreamingFor("bot-1");
    streamChatWithAgent.mockImplementation(async function* () {
      yield { type: "chunk", text: "Hel" };
      yield { type: "chunk", text: "lo" };
      yield {
        type: "done",
        message: {
          output: "Hello",
          metadata: { session_id: "s1", turn_id: "t1" },
          sources: [],
          tool_calls: [],
        },
      };
    });

    render(AgentChat, { agentId: "bot-1", variant: "compact" });
    await sendMessage("hi");

    await waitFor(() => expect(screen.getByText("Hello")).toBeInTheDocument());
  });
});

describe("AgentChat — non-streaming fallback", () => {
  it("renders the assistant reply from the non-stream response", async () => {
    chatWithAgent.mockResolvedValue({
      response: "Non-stream reply",
      metadata: { session_id: "s1", turn_id: "t1" },
      sources: [],
      tool_calls: [],
    });

    render(AgentChat, { agentId: "bot-1", variant: "compact" });
    await sendMessage("hi");

    await waitFor(() =>
      expect(screen.getByText("Non-stream reply")).toBeInTheDocument(),
    );
  });
});

describe("AgentChat — server echoes the client turn ID", () => {
  it.each([
    { userId: "legacy-turn", storedTurnId: "", expectedTurnId: "legacy-turn" },
    { userId: "u_backend-user-message", storedTurnId: "durable-turn", expectedTurnId: "durable-turn" },
  ])("retries stored user message $userId with its raw turn ID", async ({ userId, storedTurnId, expectedTurnId }) => {
    localStorage.setItem("navigator:agentchat:lastSession:bot-1", "s1");
    chatService.getConversations.mockResolvedValue([{
      id: "s1", agent_name: "bot-1", title: "Existing", created_at: new Date(), updated_at: new Date(),
    }]);
    const metadata = { session_id: "s1", model: "system", provider: "", turn_id: storedTurnId, response_time: 0 };
    chatService.getMessages.mockResolvedValue([
      { id: userId, role: "user", content: "retry this question", timestamp: new Date(), metadata },
      { id: "failed", role: "assistant", content: "**Error:** failed", timestamp: new Date(), metadata },
    ]);
    chatWithAgent.mockImplementation(async (_agent, request) => ({
      response: "Retried successfully",
      metadata: { ...metadata, turn_id: request.message_id },
    }));

    const { container } = render(AgentChat, { agentId: "bot-1", variant: "compact" });
    await fireEvent.click(await screen.findByTitle("Retry request"));
    expect(await screen.findByText("Retried successfully")).toBeInTheDocument();
    const bubbleId = userId === expectedTurnId ? `u_${userId}` : userId;
    expect(container.querySelectorAll(`[data-msg-id="${bubbleId}"]`)).toHaveLength(1);
    expect(container.querySelector(`[data-msg-id="${bubbleId}"]`)).toHaveTextContent("retry this question");
    expect(chatWithAgent.mock.calls[0][1].message_id).toBe(expectedTurnId);
  });

  it.each([false, true])("keeps both messages when streaming=%s", async (streaming) => {
    if (streaming) enableStreamingFor("bot-1");
    const reply = (request: { session_id: string; message_id: string }) => ({
      response: "I can triage CVEs.",
      output: "I can triage CVEs.",
      metadata: { session_id: request.session_id, turn_id: request.message_id },
      sources: [],
      tool_calls: [],
    });
    chatWithAgent.mockImplementation(async (_agent, request) => reply(request));
    streamChatWithAgent.mockImplementation(async function* (_agent, request) {
      yield { type: "done", message: reply(request) };
    });

    render(AgentChat, { agentId: "bot-1", variant: "compact" });
    await sendMessage("what are you able to do?");

    await screen.findByText("I can triage CVEs.");
    expect(screen.getByText("what are you able to do?")).toBeInTheDocument();
    await waitFor(() => expect(chatService.updateConversationTitle).toHaveBeenCalled());
    const saved = chatService.saveMessage.mock.calls.map(([message]) => message);
    const user = saved.find((message) => message.role === "user");
    const assistant = saved.find((message) => message.role === "assistant");
    expect(user?.id).not.toBe(assistant?.id);
    expect(user?.metadata?.turn_id).toBe(assistant?.metadata?.turn_id);

    // Regeneration reuses the turn ID too; it must replace the answer.
    const api = streaming ? streamChatWithAgent : chatWithAgent;
    const originalTurnId = api.mock.calls[0][1].message_id;
    await fireEvent.click(screen.getByTitle("More actions"));
    await fireEvent.click(screen.getByRole("menuitem", { name: "Regenerate Response" }));
    await fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(api).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(chatService.updateConversationTitle).toHaveBeenCalledTimes(2));
    expect(api.mock.calls[1][1].message_id).toBe(originalTurnId);
    expect(screen.getAllByText("I can triage CVEs.")).toHaveLength(1);
    expect(screen.getAllByText("what are you able to do?")).toHaveLength(1);
  });
});

describe("AgentChat — error handling", () => {
  it("shows a generic error bubble with Retry on a non-policy failure", async () => {
    chatWithAgent.mockRejectedValue(
      Object.assign(new Error("Unauthorized"), { status: 401 }),
    );

    render(AgentChat, { agentId: "bot-1", variant: "compact" });
    await sendMessage("hi");

    await waitFor(() =>
      expect(screen.getByText(/Failed to get response from agent/)).toBeInTheDocument(),
    );
    expect(screen.getByTitle("Retry request")).toBeInTheDocument();
    // Not the special policy-denial copy.
    expect(screen.queryByText(/Access denied/)).toBeNull();
  });

  it("shows the policy-denial bubble (no Retry, conversation dropped) on a 401 with a policy message", async () => {
    chatWithAgent.mockRejectedValue(
      Object.assign(new Error("Blocked by policy engine"), { status: 401 }),
    );

    render(AgentChat, { agentId: "bot-1", variant: "compact" });
    await sendMessage("hi");

    await waitFor(() =>
      expect(screen.getByText(/Access denied/)).toBeInTheDocument(),
    );
    // Policy denials are never persisted, and this was a brand-new
    // conversation, so it's dropped rather than saved. `createConversation`
    // is called with a client-generated session id (its own return value —
    // `{ id: "c1" }` — is unused by AgentChat), so assert the *same* id
    // flows through to `deleteConversation`.
    const [, newSessionId] = chatService.createConversation.mock.calls[0];
    expect(chatService.deleteConversation).toHaveBeenCalledWith(newSessionId);
    expect(chatService.saveMessage).not.toHaveBeenCalledWith(
      expect.objectContaining({ metadata: expect.objectContaining({ is_error: true }) }),
    );
  });
});

describe("AgentChat — compact variant", () => {
  it("hides the history pane (ConversationList) and never touches the global layout store", async () => {
    const collapseSpy = vi.spyOn(chatLayout, "collapseGlobalNav");
    const restoreSpy = vi.spyOn(chatLayout, "restoreGlobalNav");

    const { unmount } = render(AgentChat, { agentId: "bot-1", variant: "compact" });
    await waitFor(() => expect(wsService.connect).toHaveBeenCalled());

    // The history-pane toggle (and its <aside>/<ConversationList>) only
    // exist in the default variant.
    expect(screen.queryByTitle("Open history")).toBeNull();
    expect(collapseSpy).not.toHaveBeenCalled();

    unmount();
    expect(restoreSpy).not.toHaveBeenCalled();
  });

  it("shows the history-pane toggle in the default (non-compact) variant", async () => {
    render(AgentChat, { agentId: "bot-1" });
    await waitFor(() => expect(wsService.connect).toHaveBeenCalled());
    expect(screen.getByTitle("Open history")).toBeInTheDocument();
  });
});

describe("AgentChat — suggestion chips", () => {
  const presentationChip = {
    label: "View as table",
    prompt: "Show the previous answer as a table",
    output_mode: "structured_table",
    kind: "presentation",
    source: "provider",
    action: null,
  };
  const explainChip = {
    label: "Explain this",
    prompt: "Explain this answer",
    output_mode: null,
    kind: "action",
    source: "provider",
    action: "explain",
  };
  const rows = [{ month: "Sep", sales: 10 }];

  it("a presentation chip sends an ordinary chat turn carrying its output_mode", async () => {
    enableStreamingFor("bot-1");
    // Distinct turn id per streamed turn: AgentChat keys its message list by turn id.
    streamChatWithAgent.mockImplementation(async function* () {
      const turn = `t${streamChatWithAgent.mock.calls.length}`;
      yield { type: "chunk", text: "Answer" };
      yield {
        type: "done",
        message: {
          output: "Answer",
          metadata: { session_id: "s1", turn_id: turn },
          sources: [],
          tool_calls: [],
          suggestions: [presentationChip],
        },
      };
    });

    render(AgentChat, { agentId: "bot-1", variant: "compact" });
    await sendMessage("hi");

    const chip = await screen.findByTestId("suggestion-chip");
    expect(chip.textContent?.trim()).toBe("View as table");
    await fireEvent.click(chip);

    await waitFor(() => expect(streamChatWithAgent).toHaveBeenCalledTimes(2));
    const payload = streamChatWithAgent.mock.calls[1][1];
    expect(payload.query).toBe("Show the previous answer as a table");
    expect(payload.output_mode).toBe("structured_table");
  });

  it("an explain chip reuses the explain flow with turn_id and data (no chat turn)", async () => {
    chatWithAgent.mockResolvedValueOnce({
      response: "Answer",
      data: rows,
      metadata: { session_id: "s1", turn_id: "t1" },
      sources: [],
      tool_calls: [],
      suggestions: [explainChip],
    });
    chatWithAgent.mockResolvedValue({ response: "Because...", metadata: {}, sources: [], tool_calls: [] });

    render(AgentChat, { agentId: "bot-1", variant: "compact" });
    await sendMessage("hi");

    const chip = await screen.findByTestId("suggestion-chip");
    expect(chip.getAttribute("data-kind")).toBe("action");
    await fireEvent.click(chip);

    await waitFor(() => expect(chatWithAgent).toHaveBeenCalledTimes(2));
    const payload = chatWithAgent.mock.calls[1][1];
    expect(payload.turn_id).toBe("t1");
    expect(payload.data).toEqual(rows);
    expect(streamChatWithAgent).not.toHaveBeenCalled();
  });

  it("an unknown action chip is ignored and never sent as a chat turn", async () => {
    chatWithAgent.mockResolvedValueOnce({
      response: "Answer",
      metadata: { session_id: "s1", turn_id: "t1" },
      sources: [],
      tool_calls: [],
      suggestions: [{ ...explainChip, label: "Mystery", action: "teleport" }],
    });

    render(AgentChat, { agentId: "bot-1", variant: "compact" });
    await sendMessage("hi");

    const chip = await screen.findByTestId("suggestion-chip");
    await fireEvent.click(chip);
    await new Promise((r) => setTimeout(r, 50));
    expect(chatWithAgent).toHaveBeenCalledTimes(1);
    expect(streamChatWithAgent).not.toHaveBeenCalled();
  });

  it("renders no chips when the response carries none", async () => {
    chatWithAgent.mockResolvedValue({
      response: "Plain reply",
      metadata: { session_id: "s1", turn_id: "t1" },
      sources: [],
      tool_calls: [],
    });

    render(AgentChat, { agentId: "bot-1", variant: "compact" });
    await sendMessage("hi");

    await waitFor(() => expect(screen.getByText("Plain reply")).toBeInTheDocument());
    expect(screen.queryByTestId("suggestion-chips")).toBeNull();
  });
});

describe("AgentChat — suggestions trailer (stream)", () => {
  const chip = {
    label: "View as table",
    prompt: "Show the previous answer as a table",
    output_mode: "structured_table",
    kind: "presentation",
    source: "provider",
    action: null,
  };

  function doneEvent(turnId = "t1") {
    return {
      type: "done",
      message: {
        output: "Final answer",
        metadata: { session_id: "s1", turn_id: turnId },
        sources: [],
        tool_calls: [],
      },
    };
  }

  it("opts the agent stream in to the trailer", async () => {
    enableStreamingFor("bot-1");
    streamChatWithAgent.mockImplementation(async function* () {
      yield { type: "chunk", text: "Final answer" };
      yield doneEvent();
    });

    render(AgentChat, { agentId: "bot-1", variant: "compact" });
    await sendMessage("hi");

    await waitFor(() => expect(streamChatWithAgent).toHaveBeenCalledTimes(1));
    expect(streamChatWithAgent.mock.calls[0][1].suggestions_trailer).toBe(true);
  });

  it("does not opt the bot-chat stream in", async () => {
    enableStreamingFor("bot-1");
    streamChatWithBot.mockImplementation(async function* () {
      yield { type: "chunk", text: "Hi" };
      yield {
        type: "done",
        message: { response: "Hi", turn_id: "b1", documents: [], model: "m", provider: "p" },
      };
    });

    render(AgentChat, { agentId: "bot-1", variant: "compact", botMode: true });
    await sendMessage("hi");

    await waitFor(() => expect(streamChatWithBot).toHaveBeenCalledTimes(1));
    expect("suggestions_trailer" in streamChatWithBot.mock.calls[0][1]).toBe(false);
  });

  it("finishes the bubble on done and shows the chips when the trailer arrives later", async () => {
    enableStreamingFor("bot-1");
    let releaseTrailer!: () => void;
    const gate = new Promise<void>((resolve) => {
      releaseTrailer = resolve;
    });
    streamChatWithAgent.mockImplementation(async function* () {
      yield { type: "chunk", text: "Final answer" };
      yield doneEvent();
      await gate; // the trailing chips frame is still being computed server side
      yield { type: "suggestions", suggestions: [chip], turn_id: "t1" };
    });

    render(AgentChat, { agentId: "bot-1", variant: "compact" });
    await sendMessage("hi");

    // The answer is complete (and not duplicated) while the chips are still pending.
    await waitFor(() => expect(screen.getAllByText("Final answer")).toHaveLength(1));
    expect(screen.queryByTestId("suggestion-chips")).toBeNull();

    releaseTrailer();
    const chipButton = await screen.findByTestId("suggestion-chip");
    expect(chipButton.textContent?.trim()).toBe("View as table");
    expect(screen.getAllByText("Final answer")).toHaveLength(1);

    // The after-loop save includes the chips (live-turn only: they are not reloaded from storage).
    await waitFor(() => expect(chatService.saveMessage).toHaveBeenCalled());
    const saved = chatService.saveMessage.mock.calls.map((c) => c[0] as any).find((m) => m.role === "assistant");
    expect(saved.suggestions).toEqual([chip]);
  });

  it("renders the finished answer normally when no trailer follows", async () => {
    enableStreamingFor("bot-1");
    streamChatWithAgent.mockImplementation(async function* () {
      yield { type: "chunk", text: "Final answer" };
      yield doneEvent();
    });

    render(AgentChat, { agentId: "bot-1", variant: "compact" });
    await sendMessage("hi");

    await waitFor(() => expect(screen.getAllByText("Final answer")).toHaveLength(1));
    expect(screen.queryByTestId("suggestion-chips")).toBeNull();
    await waitFor(() => expect(chatService.saveMessage).toHaveBeenCalled());
  });
});

describe("AgentChat — long-running skill notification", () => {
  it("notifies the user while a slash-command skill is running and clears on completion", async () => {
    let resolveReply!: (value: any) => void;
    chatWithAgent.mockImplementation(
      () =>
        new Promise((resolve) => {
          resolveReply = resolve;
        }),
    );

    render(AgentChat, { agentId: "pokemon_finance", variant: "compact" });
    await sendMessage("/pnl_summary");

    const notice = await screen.findByTestId("skill-long-running-notice");
    expect(notice).toHaveTextContent("/pnl_summary");
    expect(notice).toHaveTextContent(/long-running/i);
    expect(toastStore.info).toHaveBeenCalledWith(
      expect.stringContaining("/pnl_summary"),
      8000,
    );

    resolveReply({
      response: "Summary complete",
      metadata: { session_id: "s1", turn_id: "t1" },
      sources: [],
      tool_calls: [],
    });

    await screen.findByText("Summary complete");
    await waitFor(() =>
      expect(screen.queryByTestId("skill-long-running-notice")).toBeNull(),
    );
  });

  it("does not show the skill notice for ordinary non-slash prompts", async () => {
    let resolveReply!: (value: any) => void;
    chatWithAgent.mockImplementation(
      () =>
        new Promise((resolve) => {
          resolveReply = resolve;
        }),
    );

    render(AgentChat, { agentId: "pokemon_finance", variant: "compact" });
    await sendMessage("What is staffing revenue this month?");

    await waitFor(() => expect(chatWithAgent).toHaveBeenCalledTimes(1));
    expect(screen.queryByTestId("skill-long-running-notice")).toBeNull();

    resolveReply({
      response: "Staffing revenue is $1,200,000.00.",
      metadata: { session_id: "s1", turn_id: "t2" },
      sources: [],
      tool_calls: [],
    });
    await screen.findByText("Staffing revenue is $1,200,000.00.");
  });

  it.each(["/skills", "/help"])("does not show the long-running notice for built-in %s command", async (cmd) => {
    let resolveReply!: (value: any) => void;
    chatWithAgent.mockImplementation(
      () =>
        new Promise((resolve) => {
          resolveReply = resolve;
        }),
    );

    render(AgentChat, { agentId: "pokemon_finance", variant: "compact" });
    await sendMessage(cmd);

    await waitFor(() => expect(chatWithAgent).toHaveBeenCalledTimes(1));
    expect(screen.queryByTestId("skill-long-running-notice")).toBeNull();
    expect(toastStore.info).not.toHaveBeenCalled();

    resolveReply({
      response: "Available skills:\n- /pnl_summary: Monthly P&L summary.",
      metadata: { session_id: "s1", turn_id: "t3" },
      sources: [],
      tool_calls: [],
    });
    await screen.findByText(/Available skills/);
  });
});


describe("effective model permission", () => {
  it("loads server permission for embedded chat and uses normal HTTP for model retries", async () => {
    vi.mocked(getAgent).mockResolvedValue({ name: "bot", source: "database", can_override_llm: true });
    enableStreamingFor("bot-1");
    streamChatWithAgent.mockImplementation(async function* () {
      yield { type: "done", message: { output: "Initial answer", metadata: { session_id: "s1", turn_id: "t1" }, sources: [], tool_calls: [] } };
    });
    chatWithAgent.mockResolvedValue({ response: "Model answer", metadata: {}, sources: [], tool_calls: [] });
    render(AgentChat, { agentId: "bot-1", variant: "default", enableCanvas: false });
    await waitFor(() => expect(getAgent).toHaveBeenCalledWith("bot-1", undefined));
    await sendMessage("hi");
    await screen.findByText("Initial answer");
    await fireEvent.click(screen.getByTitle("More actions"));
    await fireEvent.click(screen.getByText("Regenerate Response"));
    await fireEvent.click(screen.getByText("Model", { selector: "span" }));
    const modelButton = screen.getAllByText("Google", { exact: false })[0].closest("button");
    expect(modelButton).toBeTruthy();
    await fireEvent.click(modelButton!);
    await waitFor(() => expect(chatWithAgent).toHaveBeenCalledTimes(1));
    expect(chatWithAgent.mock.calls[0][1].llm).toBeTruthy();
    expect(streamChatWithAgent).toHaveBeenCalledTimes(1);
  });

  it("keeps controls closed after a failed permission lookup", async () => {
    vi.mocked(getAgent).mockRejectedValue(new Error("unavailable"));
    chatWithAgent.mockResolvedValue({ response: "Ordinary answer", metadata: { turn_id: "denied-turn" }, sources: [], tool_calls: [] });
    render(AgentChat, { agentId: "bot-1", variant: "default", enableCanvas: false });
    await sendMessage("hi");
    await screen.findByText("Ordinary answer");
    await fireEvent.click(screen.getByTitle("More actions"));
    await fireEvent.click(screen.getByText("Regenerate Response"));
    expect(screen.queryByText("Model", { selector: "span" })).toBeNull();
    expect(screen.getByText("Try again")).toBeTruthy();
  });
});


it("forwards selected models in bot mode using the non-streaming route", async () => {
  vi.mocked(getAgent).mockResolvedValue({ name: "bot", source: "database", can_override_llm: true });
  vi.mocked(chatWithBot).mockResolvedValue({ response: "Bot model answer", turn_id: "bot-turn", session_id: "s1" } as never);
  enableStreamingFor("bot-1");
  render(AgentChat, { agentId: "bot-1", botMode: true, variant: "compact" });
  const select = await screen.findByTitle("Select AI Model — choose which language model powers this conversation");
  const selectedModel = (select as HTMLSelectElement).options[1].value;
  await fireEvent.change(select, { target: { value: selectedModel } });
  await sendMessage("hi");
  await waitFor(() => expect(chatWithBot).toHaveBeenCalledTimes(1));
  expect(vi.mocked(chatWithBot).mock.calls[0][1].llm).toBe(selectedModel);
  expect(streamChatWithBot).not.toHaveBeenCalled();
});
