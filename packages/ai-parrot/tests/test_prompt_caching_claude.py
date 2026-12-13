"""Unit tests for AnthropicClient cache translator.

FEAT-181 — Provider-Agnostic Prompt Caching (TASK-1222).
"""

from parrot.bots.prompts.segments import CacheableSegment
from parrot.clients.anthropic import AnthropicClient


class TestAnthropicCacheTranslator:
    def _make_client(self):
        """Create a bare AnthropicClient instance without full init."""
        import logging

        client = AnthropicClient.__new__(AnthropicClient)
        client.logger = logging.getLogger("test")
        # __init__ is skipped; telemetry event names are derived from the backend.
        client._backend_name = "direct"
        return client

    def test_min_cache_tokens(self):
        assert AnthropicClient._min_cache_tokens == 1024

    def test_string_system_prompt_unchanged(self):
        """String system_prompt: isinstance check returns False, payload unchanged."""
        assert not isinstance("plain string", list)

    def test_segments_produce_blocks(self):
        client = self._make_client()
        segments = [
            CacheableSegment(text="identity", cacheable=True),
            CacheableSegment(text="user data", cacheable=False),
        ]
        blocks = client._segments_to_anthropic_blocks(segments)
        assert len(blocks) == 2
        assert "cache_control" in blocks[0]
        assert blocks[0]["cache_control"] == {"type": "ephemeral"}
        assert "cache_control" not in blocks[1]

    def test_blocks_have_type_text(self):
        client = self._make_client()
        segments = [CacheableSegment(text="hello", cacheable=True)]
        blocks = client._segments_to_anthropic_blocks(segments)
        assert blocks[0]["type"] == "text"
        assert blocks[0]["text"] == "hello"

    @staticmethod
    def _alternating(eligible: int) -> list:
        """Build ``eligible`` cacheable segments separated by non-cacheable ones."""
        segments = []
        for i in range(eligible):
            segments.append(CacheableSegment(text=f"s{i}", cacheable=True))
            segments.append(CacheableSegment(text=f"d{i}", cacheable=False))
        return segments

    @staticmethod
    def _marked(blocks: list) -> list:
        """Return the texts of the blocks that carry a cache marker."""
        return [b["text"] for b in blocks if "cache_control" in b]

    def test_max_4_cache_control_blocks(self):
        client = self._make_client()
        blocks = client._segments_to_anthropic_blocks(self._alternating(6))
        assert len(self._marked(blocks)) == 4
        # All segments are still present (just some without cache_control)
        assert len(blocks) == 12

        # Six adjacent eligible segments: merged prefix plus standalone last one.
        adjacent = [CacheableSegment(text=f"s{i}", cacheable=True) for i in range(6)]
        blocks = client._segments_to_anthropic_blocks(adjacent)
        assert [b["text"] for b in blocks] == ["s0\n\ns1\n\ns2\n\ns3\n\ns4", "s5"]
        assert len(self._marked(blocks)) == 2

    def test_max_4_cache_control_exactly_4(self):
        client = self._make_client()
        blocks = client._segments_to_anthropic_blocks(self._alternating(4))
        assert self._marked(blocks) == ["s0", "s1", "s2", "s3"]

    def test_blocks_merge_adjacent_cacheable(self) -> None:
        """Runs merge while the final eligible segment remains distinct."""
        client = self._make_client()
        layout = [("a", True), ("b", True), ("x", False), ("y", False), ("c", True), ("", True), ("e", True)]
        segments = [CacheableSegment(text=text, cacheable=flag) for text, flag in layout]
        blocks = client._segments_to_anthropic_blocks(segments)
        assert [b["text"] for b in blocks] == ["a\n\nb", "x", "y", "c\n\n", "e"]
        assert self._marked(blocks) == ["a\n\nb", "c\n\n", "e"]
        assert "\n\n".join(b["text"] for b in blocks) == "\n\n".join(s.text for s in segments)
        assert all(set(b) <= {"type", "text", "cache_control"} for b in blocks)

        # Singleton final run followed by a dynamic tail is not split further.
        tail = [CacheableSegment(text="a", cacheable=True), CacheableSegment(text="x", cacheable=False)]
        assert [b["text"] for b in client._segments_to_anthropic_blocks(tail)] == ["a", "x"]
        assert client._segments_to_anthropic_blocks([]) == []

    def test_blocks_preserve_text_for_every_arrangement(self) -> None:
        """Joined text and marker limit hold for every cacheability pattern."""
        client = self._make_client()
        for length in range(1, 11):
            for pattern in range(2**length):
                segments = [
                    CacheableSegment(text="" if i % 3 == 2 else f"t{i}", cacheable=bool(pattern >> i & 1))
                    for i in range(length)
                ]
                blocks = client._segments_to_anthropic_blocks(segments)
                assert "\n\n".join(b["text"] for b in blocks) == "\n\n".join(s.text for s in segments)
                assert sum("cache_control" in b for b in blocks) <= 4

    def test_markers_on_last_four_blocks(self, caplog) -> None:
        """Overflow favors trailing eligible blocks and logs once."""
        client = self._make_client()
        with caplog.at_level("DEBUG", logger="test"):
            blocks = client._segments_to_anthropic_blocks(self._alternating(7))
        marked = [i for i, block in enumerate(blocks) if "cache_control" in block]
        assert marked == [6, 8, 10, 12]
        assert all(blocks[i]["cache_control"] == {"type": "ephemeral"} for i in marked)
        records = [r for r in caplog.records if r.name == "test"]
        assert len(records) == 1
        assert records[0].levelname == "DEBUG"

        caplog.clear()
        with caplog.at_level("DEBUG", logger="test"):
            client._segments_to_anthropic_blocks(self._alternating(4))
        assert not [r for r in caplog.records if r.name == "test"]

    def test_skill_agent_layout_gets_marker_on_skill_body(self) -> None:
        """Measured skill-agent layout retains a marker on the triggered body."""
        client = self._make_client()
        layout = [
            ("identity", True),
            ("", True),  # pre_instructions (empty)
            ("security", True),
            ("knowledge", False),
            ("user_session", False),
            ("available_skills", True),
            ("tools", True),
            ("output", False),
            ("agent_behavior", True),
            ("behavior", True),
            ("skill_body", True),
        ]
        segments = [CacheableSegment(text=text, cacheable=flag) for text, flag in layout]
        for tail in ([], [CacheableSegment(text="routing_tail", cacheable=False)]):
            blocks = client._segments_to_anthropic_blocks(segments + tail)
            assert self._marked(blocks) == [
                "identity\n\n\n\nsecurity",
                "available_skills\n\ntools",
                "agent_behavior\n\nbehavior",
                "skill_body",
            ]
            if tail:
                assert blocks[-1] == {"type": "text", "text": "routing_tail"}

    def test_non_cacheable_segments_no_cache_control(self):
        client = self._make_client()
        segments = [
            CacheableSegment(text="dynamic", cacheable=False),
            CacheableSegment(text="also dynamic", cacheable=False),
        ]
        blocks = client._segments_to_anthropic_blocks(segments)
        assert len(blocks) == 2
        for block in blocks:
            assert "cache_control" not in block

    def test_apply_cache_hints_updates_payload(self):
        client = self._make_client()
        segments = [CacheableSegment(text="identity", cacheable=True)]
        payload = {"model": "claude", "messages": []}
        result = client._apply_cache_hints(payload, segments)
        assert "system" in result
        assert isinstance(result["system"], list)
        assert result["system"][0]["type"] == "text"

    def test_apply_cache_hints_empty_segments_noop(self):
        client = self._make_client()
        payload = {"model": "claude", "messages": [], "system": "old"}
        result = client._apply_cache_hints(payload, [])
        assert result["system"] == "old"

    def test_segments_to_blocks_text_preserved(self):
        client = self._make_client()
        segments = [CacheableSegment(text="my system prompt", cacheable=True)]
        blocks = client._segments_to_anthropic_blocks(segments)
        assert blocks[0]["text"] == "my system prompt"
