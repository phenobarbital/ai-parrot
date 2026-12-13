// jsdom ships no IndexedDB implementation — Dexie needs a real (or faked)
// one to open. Polyfilled per-file (not globally) so only this suite pays
// the cost.
import "fake-indexeddb/auto";

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as chatInteraction from "$lib/api/chatInteraction";
import type { AgentMessage } from "$lib/types/agent";

import { ChatService, db } from "./chat-db";

describe("ChatService (Dexie local store)", () => {
  beforeEach(() => {
    vi.spyOn(chatInteraction, "listConversations").mockResolvedValue([]);
    vi.spyOn(chatInteraction, "loadMessages").mockResolvedValue([]);
    vi.spyOn(chatInteraction, "createConversationRemote").mockResolvedValue(true);
    vi.spyOn(chatInteraction, "updateConversationTitleRemote").mockResolvedValue(true);
    vi.spyOn(chatInteraction, "deleteConversationRemote").mockResolvedValue(true);
    vi.spyOn(chatInteraction, "deleteMessageRemote").mockResolvedValue(true);
  });

  afterEach(async () => {
    vi.restoreAllMocks();
    await db.messages.clear();
    await db.conversations.clear();
  });

  it("saves, gets and deletes a conversation + its messages per agent", async () => {
    const sessionId = "session-1";
    await ChatService.createConversation("agent-a", sessionId, "Test conversation");

    const message: AgentMessage = {
      id: "msg-1",
      role: "user",
      content: "hello",
      timestamp: new Date(),
      metadata: { session_id: sessionId, model: "", provider: "", turn_id: "t1" } as any,
    };
    await ChatService.saveMessage(message);

    const messages = await ChatService.getMessages(sessionId, "agent-a");
    expect(messages).toHaveLength(1);
    expect(messages[0].content).toBe("hello");

    const conversations = await ChatService.getConversations("agent-a");
    expect(conversations.map((c) => c.id)).toContain(sessionId);

    await ChatService.deleteConversation(sessionId, "agent-a");
    const afterDelete = await db.conversations.get(sessionId);
    expect(afterDelete).toBeUndefined();
    const messagesAfterDelete = await db.messages
      .where("metadata.session_id")
      .equals(sessionId)
      .toArray();
    expect(messagesAfterDelete).toHaveLength(0);
  });

  it("syncConversationsFromBackend merges server conversations into the local store", async () => {
    vi.spyOn(chatInteraction, "listConversations").mockResolvedValue([
      {
        session_id: "server-session",
        user_id: "u1",
        agent_id: "agent-a",
        title: "From server",
        created_at: new Date().toISOString(),
        updated_at: new Date().toISOString(),
      },
    ]);

    await ChatService.syncConversationsFromBackend("agent-a");

    const stored = await db.conversations.get("server-session");
    expect(stored?.title).toBe("From server");
    expect(stored?.agent_name).toBe("agent-a");
  });

  it("preserves both live messages when hydration returns their shared turn ID", async () => {
    await ChatService.createConversation("agent-a", "s1");
    const metadata = { session_id: "s1", model: "", provider: "", turn_id: "t1", response_time: 0 };
    const user: AgentMessage = {
      id: "u_t1", role: "user", content: "What can you do?", timestamp: new Date(), metadata,
    };
    const assistant: AgentMessage = {
      id: "t1", role: "assistant", content: "Triage CVEs.", timestamp: new Date(), metadata,
    };
    await ChatService.saveMessage(user);
    await ChatService.saveMessage(assistant);
    expect(await ChatService.getMessages("s1", "agent-a")).toHaveLength(2);

    vi.mocked(chatInteraction.loadMessages).mockResolvedValue([user, assistant].map((message) => ({
      message_id: "t1", turn_id: "t1", session_id: "s1", user_id: "u1", agent_id: "agent-a",
      role: message.role, content: message.content, timestamp: message.timestamp.toISOString(),
    })));
    const hydrated = await ChatService.getMessages("s1", "agent-a");
    expect(hydrated).toHaveLength(2);
    expect(hydrated.find((message) => message.role === "user")?.id).toBe("u_t1");
    expect(hydrated.find((message) => message.role === "assistant")?.id).toBe("t1");
  });

  it("degrades to an empty result when the local IndexedDB read fails", async () => {
    const spy = vi
      .spyOn(db.conversations, "orderBy")
      .mockImplementation(() => {
        throw new Error("IndexedDB unavailable");
      });

    const result = await ChatService._getLocalConversations();
    expect(result).toEqual([]);

    spy.mockRestore();
  });
});
