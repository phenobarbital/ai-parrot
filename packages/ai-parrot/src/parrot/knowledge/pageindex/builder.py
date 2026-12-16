"""PageIndex tree builder — LLM-agnostic port of the page_index pipeline."""
from __future__ import annotations

import asyncio
import contextvars
import copy
import json
import logging
import re
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace as config
from typing import Any, Awaitable, Iterable, Optional

from .framing import DATA_FRAMING_INSTRUCTION, frame_text
from .llm_adapter import PageIndexLLMAdapter
from .pdf_to_markdown import build_node_markdown_map, extract_markdown_per_page
from .layout import (
    LayoutHeaders,
    LayoutProfile,
    NoTextLayerError,
    PDFStructureError,
    UnreadablePDFError,
    analyze_layout,
)
from .layout_structure import StructureReport, build_structure, page_structure, score_bookmarks, score_layout
from .segments import Segment, segment_pages
from .schemas import (
    PageIndexDetection,
    PhysicalIndexFix,
    TitleAppearanceCheck,
    TitleStartCheck,
    TocCompletionCheck,
    TocDetectionResult,
)
from .utils import (
    ConfigLoader,
    add_node_text,
    add_preface_if_needed,
    convert_page_to_int,
    convert_physical_index_to_int,
    extract_json,
    extract_matching_page_pairs,
    calculate_page_offset,
    add_page_offset_to_toc_json,
    get_json_content,
    get_page_tokens,
    get_pdf_name,
    page_list_to_group_text,
    post_processing,
    remove_page_number,
    remove_structure_text,
    structure_to_list,
    validate_and_truncate_physical_indices,
    write_node_id,
    create_clean_structure_for_description,
)

logger = logging.getLogger("parrot.knowledge.pageindex.builder")

_FRAME_SOURCE = "document"  # ``source`` of every <document_text> frame in the LLM structure pipeline (FEAT-845)


# ======================== Bounded LLM Concurrency ========================
# Direct LLM fan-out sites used unbounded ``asyncio.gather`` which on real
# Gemini endpoints triggers 429s and queueing once concurrent calls go above
# ~16. ``_LLM_SEMAPHORE`` is the shared per-ingest gate; it lives in a
# ContextVar so every helper transitively called from ``build_page_index`` sees
# the same semaphore without having to thread a parameter through every
# signature. Outside an ingest the helper degrades to plain ``gather``.

DEFAULT_LLM_CONCURRENCY = 16
TAGGED_PAGE_TOKEN_OVERHEAD = 32

_LLM_SEMAPHORE: contextvars.ContextVar[
    Optional[asyncio.Semaphore]
] = contextvars.ContextVar("pageindex_llm_semaphore", default=None)


async def _limited_gather(
    coros: Iterable[Awaitable[Any]],
    *,
    return_exceptions: bool = False,
) -> list[Any]:
    """``asyncio.gather`` with the active LLM semaphore applied per task.

    Reads the semaphore from :data:`_LLM_SEMAPHORE`; if unset, falls back
    to plain ``asyncio.gather`` so callers outside of ``build_page_index``
    are unaffected. Caps wall-time damage from 429 retries on flash-lite.
    """
    sem = _LLM_SEMAPHORE.get()
    coros = list(coros)
    if sem is None:
        return await asyncio.gather(*coros, return_exceptions=return_exceptions)

    async def _wrap(coro: Awaitable[Any]) -> Any:
        async with sem:
            return await coro

    return await asyncio.gather(
        *(_wrap(c) for c in coros),
        return_exceptions=return_exceptions,
    )


def _tagged_page_text_and_tokens(
    page_index: int,
    page: tuple[str, int],
) -> tuple[str, int]:
    """Return tagged page text and a conservative token estimate.

    ``get_page_tokens`` already tokenizes each raw page. The physical-index
    tags are short and predictable, so reuse the existing page token count
    with a fixed overhead instead of re-tokenizing full page text.
    """
    page_text, token_count = page
    tagged_text = (
        f"<physical_index_{page_index}>\n"
        f"{page_text}\n"
        f"<physical_index_{page_index}>\n\n"
    )
    return tagged_text, token_count + TAGGED_PAGE_TOKEN_OVERHEAD


# ======================== TOC Detection ========================


async def toc_detector_single_page(
    content: str,
    adapter: PageIndexLLMAdapter,
) -> str:
    """Detect if a page contains a table of contents."""
    prompt = f"""
    Your job is to detect if there is a table of content provided in the given text.

    Given text:
    {frame_text(content, source=_FRAME_SOURCE)}

    return the following JSON format:
    {{
        "thinking": <why do you think there is a table of content in the given text>
        "toc_detected": "<yes or no>",
    }}

    Directly return the final JSON structure. Do not output anything else.
    Please note: abstract,summary, notation list, figure list, table list, etc. are not table of contents."""

    result = await adapter.ask_structured(prompt, TocDetectionResult, system_prompt=DATA_FRAMING_INSTRUCTION)
    if isinstance(result, TocDetectionResult):
        return result.toc_detected
    return "no"


def _group_page_range(group_text: str) -> Optional[tuple[int, int]]:
    """Extract (min, max) physical-index span from a grouped page text.

    Group texts produced by :func:`page_list_to_group_text` are wrapped in
    ``<physical_index_N>`` tags; pulling them back out gives us a cheap
    progress indicator without changing the upstream helper's contract.
    """
    matches = re.findall(r"<physical_index_(\d+)>", group_text)
    if not matches:
        return None
    nums = [int(n) for n in matches]
    return min(nums), max(nums)


async def _probe_pages_for_toc(
    page_list: list[tuple[str, int]],
    indices: list[int],
    adapter: PageIndexLLMAdapter,
) -> dict[int, str]:
    """Run ``toc_detector_single_page`` on each given page index concurrently.

    Returns a mapping ``page_index -> "yes"|"no"`` using the active
    ``_LLM_SEMAPHORE`` so the fan-out shares the global concurrency budget.
    """
    if not indices:
        return {}

    coros = [toc_detector_single_page(page_list[idx][0], adapter) for idx in indices]
    results = await _limited_gather(coros, return_exceptions=True)

    detected: dict[int, str] = {}
    for idx, result in zip(indices, results, strict=False):
        if isinstance(result, Exception):
            logger.warning("TOC detector failed on page %d: %s", idx, result)
            detected[idx] = "no"
        else:
            detected[idx] = result
    return detected


async def find_toc_pages(
    start_page_index: int,
    page_list: list[tuple[str, int]],
    opt: config,
    adapter: PageIndexLLMAdapter,
    extension_size: int = 5,
) -> list[int]:
    """Find the contiguous page range that contains the table of contents.

    Probes the first ``toc_check_page_num`` pages concurrently (rather than
    serially) and then walks the result vector to find the first run of
    consecutive ``yes`` pages. If that run reaches the end of the initial
    window the scan is extended forward in batches of ``extension_size``
    so a TOC that straddles the boundary is still captured intact.

    LLM-call count is identical to the sequential implementation in the
    worst case; wall-time is dominated by the slowest single probe rather
    than the sum.
    """
    total_pages = len(page_list)
    # ``toc_check_page_num`` is an absolute page-index cap in the original
    # implementation: the scan never probes a page numbered >= that value
    # unless a TOC has already been detected (handled by the extension loop
    # below). Match that contract here.
    window_end = min(opt.toc_check_page_num, total_pages)
    if start_page_index >= window_end:
        logger.info("No TOC found")
        return []

    initial_window = list(range(start_page_index, window_end))
    logger.info(
        "TOC scan: probing pages %d-%d concurrently (%d pages)",
        start_page_index,
        window_end - 1,
        len(initial_window),
    )
    detected = await _probe_pages_for_toc(page_list, initial_window, adapter)

    first_yes: Optional[int] = None
    for idx in initial_window:
        if detected[idx] == "yes":
            first_yes = idx
            break

    if first_yes is None:
        logger.info("No TOC found in initial window of %d pages", len(initial_window))
        return []

    toc_page_list: list[int] = []
    cursor = first_yes
    end_of_run: Optional[int] = None
    while cursor < window_end:
        if detected[cursor] == "yes":
            toc_page_list.append(cursor)
            cursor += 1
        else:
            end_of_run = cursor - 1
            break

    # The yes-run touched the edge of the probed window: extend forward
    # in small batches until we hit either a "no" or the end of the doc.
    while end_of_run is None and cursor < total_pages:
        ext_end = min(cursor + extension_size, total_pages)
        ext_window = list(range(cursor, ext_end))
        logger.info(
            "TOC scan: extending probe to pages %d-%d",
            cursor,
            ext_end - 1,
        )
        ext_detected = await _probe_pages_for_toc(page_list, ext_window, adapter)
        for idx in ext_window:
            if ext_detected[idx] == "yes":
                toc_page_list.append(idx)
                cursor = idx + 1
            else:
                end_of_run = idx - 1
                break
        else:
            # whole extension was "yes" — keep going
            continue

    if toc_page_list:
        logger.info(
            "TOC found on pages %d-%d (%d pages)",
            toc_page_list[0],
            toc_page_list[-1],
            len(toc_page_list),
        )
    else:
        logger.info("No TOC found")

    return toc_page_list


# ======================== TOC Extraction ========================


async def detect_page_index(
    toc_content: str,
    adapter: PageIndexLLMAdapter,
) -> str:
    """Detect if page numbers/indices are present in the TOC."""
    prompt = f"""
    You will be given a table of contents.

    Your job is to detect if there are page numbers/indices given within the table of contents.

    Given text:
    {frame_text(toc_content, source=_FRAME_SOURCE)}

    Reply format:
    {{
        "thinking": <why do you think there are page numbers/indices given within the table of contents>
        "page_index_given_in_toc": "<yes or no>"
    }}
    Directly return the final JSON structure. Do not output anything else."""

    result = await adapter.ask_structured(prompt, PageIndexDetection, system_prompt=DATA_FRAMING_INSTRUCTION)
    if isinstance(result, PageIndexDetection):
        return result.page_index_given_in_toc
    return "no"


async def toc_extractor(
    page_list: list[tuple[str, int]],
    toc_page_list: list[int],
    adapter: PageIndexLLMAdapter,
) -> dict[str, Any]:
    """Extract TOC content and check for page indices."""

    def transform_dots_to_colon(text: str) -> str:
        text = re.sub(r"\.{5,}", ": ", text)
        text = re.sub(r"(?:\. ){5,}\.?", ": ", text)
        return text

    toc_content = ""
    for page_index in toc_page_list:
        toc_content += page_list[page_index][0]
    toc_content = transform_dots_to_colon(toc_content)
    has_page_index = await detect_page_index(toc_content, adapter)

    return {
        "toc_content": toc_content,
        "page_index_given_in_toc": has_page_index,
    }


async def check_if_toc_extraction_is_complete(
    content: str,
    toc: str,
    adapter: PageIndexLLMAdapter,
) -> str:
    """Check if a TOC extraction is complete."""
    prompt = f"""
    You are given a partial document and a table of contents.
    Your job is to check if the table of contents is complete, which it contains all the main sections in the partial document.

    Reply format:
    {{
        "thinking": <why do you think the table of contents is complete or not>
        "completed": "yes" or "no"
    }}
    Directly return the final JSON structure. Do not output anything else.

    Document:
    {frame_text(content, source=_FRAME_SOURCE)}

    Table of contents:
    {frame_text(toc, source=_FRAME_SOURCE)}"""

    result = await adapter.ask_structured(prompt, TocCompletionCheck, system_prompt=DATA_FRAMING_INSTRUCTION)
    if isinstance(result, TocCompletionCheck):
        return result.completed
    return "no"


async def check_if_toc_transformation_is_complete(
    content: str,
    toc: str,
    adapter: PageIndexLLMAdapter,
) -> str:
    """Check if a TOC transformation is complete."""
    prompt = f"""
    You are given a raw table of contents and a table of contents.
    Your job is to check if the table of contents is complete.

    Reply format:
    {{
        "thinking": <why do you think the cleaned table of contents is complete or not>
        "completed": "yes" or "no"
    }}
    Directly return the final JSON structure. Do not output anything else.

    Raw Table of contents:
    {frame_text(content, source=_FRAME_SOURCE)}

    Cleaned Table of contents:
    {frame_text(toc, source=_FRAME_SOURCE)}"""

    result = await adapter.ask_structured(prompt, TocCompletionCheck, system_prompt=DATA_FRAMING_INSTRUCTION)
    if isinstance(result, TocCompletionCheck):
        return result.completed
    return "no"


async def extract_toc_content(
    content: str,
    adapter: PageIndexLLMAdapter,
) -> str:
    """Extract full table of contents from raw text."""
    prompt = f"""
    Your job is to extract the full table of contents from the given text, replace ... with :

    Given text:
    {frame_text(content, source=_FRAME_SOURCE)}

    Directly return the full table of contents content. Do not output anything else."""

    response, finish_reason = await adapter.ask_with_finish_info(prompt, system_prompt=DATA_FRAMING_INSTRUCTION)
    if_complete = await check_if_toc_transformation_is_complete(
        content, response, adapter
    )

    if if_complete == "yes" and finish_reason == "finished":
        return response

    chat_history = [
        {"role": "user", "content": prompt},
        {"role": "assistant", "content": response},
    ]
    continuation_prompt = "please continue the generation of table of contents, directly output the remaining part of the structure"
    new_response, finish_reason = await adapter.ask_with_finish_info(
        continuation_prompt, chat_history=chat_history, system_prompt=DATA_FRAMING_INSTRUCTION
    )
    response = response + new_response
    if_complete = await check_if_toc_transformation_is_complete(
        content, response, adapter
    )

    retry_count = 0
    while not (if_complete == "yes" and finish_reason == "finished"):
        chat_history = [
            {"role": "user", "content": continuation_prompt},
            {"role": "assistant", "content": response},
        ]
        new_response, finish_reason = await adapter.ask_with_finish_info(
            continuation_prompt, chat_history=chat_history, system_prompt=DATA_FRAMING_INSTRUCTION
        )
        response = response + new_response
        if_complete = await check_if_toc_transformation_is_complete(
            content, response, adapter
        )
        retry_count += 1
        if retry_count > 5:
            raise RuntimeError(
                "Failed to complete table of contents after maximum retries"
            )

    return response


# ======================== TOC Transformation ========================


async def toc_transformer(
    toc_content: str,
    adapter: PageIndexLLMAdapter,
) -> list[dict]:
    """Transform raw TOC text into structured JSON."""
    init_prompt = f"""
    You are given a table of contents, You job is to transform the whole table of content into a JSON format included table_of_contents.

    structure is the numeric system which represents the index of the hierarchy section in the table of contents. For example, the first section has structure index 1, the first subsection has structure index 1.1, the second subsection has structure index 1.2, etc.

    The response should be in the following JSON format:
    {{
    table_of_contents: [
        {{
            "structure": <structure index, "x.x.x" or None> (string),
            "title": <title of the section>,
            "page": <page number or None>,
        }},
        ...
        ],
    }}
    You should transform the full table of contents in one go.
    Directly return the final JSON structure, do not output anything else.

    Given table of contents:
    {frame_text(toc_content, source=_FRAME_SOURCE)}"""

    last_complete, finish_reason = await adapter.ask_with_finish_info(
        init_prompt, system_prompt=DATA_FRAMING_INSTRUCTION
    )
    if_complete = await check_if_toc_transformation_is_complete(
        toc_content, last_complete, adapter
    )
    if if_complete == "yes" and finish_reason == "finished":
        parsed = extract_json(last_complete)
        if isinstance(parsed, dict) and "table_of_contents" in parsed:
            return convert_page_to_int(parsed["table_of_contents"])
        return convert_page_to_int(parsed) if isinstance(parsed, list) else []

    last_complete = get_json_content(last_complete)
    retry_count = 0
    while not (if_complete == "yes" and finish_reason == "finished"):
        position = last_complete.rfind("}")
        if position != -1:
            last_complete = last_complete[: position + 2]
        continuation = f"""
        Your task is to continue the table of contents json structure, directly output the remaining part of the json structure.

        The raw table of contents json structure is:
        {frame_text(toc_content, source=_FRAME_SOURCE)}

        The incomplete transformed table of contents json structure is:
        {frame_text(last_complete, source=_FRAME_SOURCE)}

        Please continue the json structure, directly output the remaining part of the json structure."""

        new_complete, finish_reason = await adapter.ask_with_finish_info(
            continuation, system_prompt=DATA_FRAMING_INSTRUCTION
        )

        if new_complete.startswith("```json"):
            new_complete = get_json_content(new_complete)
            last_complete = last_complete + new_complete

        if_complete = await check_if_toc_transformation_is_complete(
            toc_content, last_complete, adapter
        )
        retry_count += 1
        if retry_count > 5:
            break

    parsed = (
        json.loads(last_complete) if isinstance(last_complete, str) else last_complete
    )
    if isinstance(parsed, dict) and "table_of_contents" in parsed:
        return convert_page_to_int(parsed["table_of_contents"])
    return convert_page_to_int(parsed) if isinstance(parsed, list) else []


async def toc_index_extractor(
    toc: list[dict],
    content: str,
    adapter: PageIndexLLMAdapter,
) -> list[dict]:
    """Add physical_index to TOC items from tagged document content."""
    prompt = f"""
    You are given a table of contents in a json format and several pages of a document, your job is to add the physical_index to the table of contents in the json format.

    The provided pages contains tags like <physical_index_X> and <physical_index_X> to indicate the physical location of the page X.

    The structure variable is the numeric system which represents the index of the hierarchy section in the table of contents.

    The response should be in the following JSON format:
    [
        {{
            "structure": <structure index, "x.x.x" or None> (string),
            "title": <title of the section>,
            "physical_index": "<physical_index_X>" (keep the format)
        }},
        ...
    ]

    Only add the physical_index to the sections that are in the provided pages.
    Directly return the final JSON structure. Do not output anything else.

    Table of contents:
    {frame_text(json.dumps(toc), source=_FRAME_SOURCE)}

    Document pages:
    {frame_text(content, source=_FRAME_SOURCE)}"""

    return await adapter.ask_json(prompt, system_prompt=DATA_FRAMING_INSTRUCTION)


# ======================== Page Number Mapping ========================


async def add_page_number_to_toc(
    part: str | list[str],
    structure: list[dict] | dict,
    adapter: PageIndexLLMAdapter,
) -> list[dict]:
    """Map section titles to physical indices in a document part."""
    if isinstance(part, list):
        part = "".join(part)
    if isinstance(structure, dict):
        structure = [structure]

    prompt = f"""
    You are given an JSON structure of a document and a partial part of the document. Your task is to check if the title that is described in the structure is started in the partial given document.

    The provided text contains tags like <physical_index_X> and <physical_index_X> to indicate the physical location of the page X.

    If the full target section starts in the partial given document, insert the given JSON structure with the "start": "yes", and "start_index": "<physical_index_X>".

    If the full target section does not start in the partial given document, insert "start": "no", "start_index": None.

    The response should be in the following format.
        [
            {{
                "structure": <structure index, "x.x.x" or None> (string),
                "title": <title of the section>,
                "start": "<yes or no>",
                "physical_index": "<physical_index_X> (keep the format)" or None
            }},
            ...
        ]
    The given structure contains the result of the previous part, you need to fill the result of the current part, do not change the previous result.
    Directly return the final JSON structure. Do not output anything else.

    Current Partial Document:
    {frame_text(part, source=_FRAME_SOURCE)}

    Given Structure:
    {frame_text(json.dumps(structure, indent=2), source=_FRAME_SOURCE)}"""

    json_result = await adapter.ask_json(prompt, system_prompt=DATA_FRAMING_INSTRUCTION)

    if isinstance(json_result, list):
        for item in json_result:
            if isinstance(item, dict) and "start" in item:
                del item["start"]
    return json_result


# ======================== Title Verification ========================


async def check_title_appearance(
    item: dict,
    page_list: list[tuple[str, int]],
    start_index: int = 1,
    adapter: PageIndexLLMAdapter = None,
) -> dict:
    """Check if a section title appears on its assigned page."""
    title = item["title"]
    if "physical_index" not in item or item["physical_index"] is None:
        return {
            "list_index": item.get("list_index"),
            "answer": "no",
            "title": title,
            "page_number": None,
        }

    page_number = item["physical_index"]
    list_idx = page_number - start_index
    if list_idx < 0 or list_idx >= len(page_list):
        return {
            "list_index": item.get("list_index"),
            "answer": "no",
            "title": title,
            "page_number": page_number,
        }
    page_text = page_list[list_idx][0]

    prompt = f"""
    Your job is to check if the given section appears or starts in the given page_text.

    Note: do fuzzy matching, ignore any space inconsistency in the page_text.

    The given section title is:
    {frame_text(title, source=_FRAME_SOURCE)}
    The given page_text is:
    {frame_text(page_text, source=_FRAME_SOURCE)}

    Reply format:
    {{
        "thinking": <why do you think the section appears or starts in the page_text>
        "answer": "yes or no" (yes if the section appears or starts in the page_text, no otherwise)
    }}
    Directly return the final JSON structure. Do not output anything else."""

    result = await adapter.ask_structured(prompt, TitleAppearanceCheck, system_prompt=DATA_FRAMING_INSTRUCTION)
    answer = result.answer if isinstance(result, TitleAppearanceCheck) else "no"
    return {
        "list_index": item.get("list_index"),
        "answer": answer,
        "title": title,
        "page_number": page_number,
    }


async def check_title_appearance_in_start(
    title: str,
    page_text: str,
    adapter: PageIndexLLMAdapter,
) -> str:
    """Check if a section starts at the beginning of a page."""
    prompt = f"""
    You will be given the current section title and the current page_text.
    Your job is to check if the current section starts in the beginning of the given page_text.
    If there are other contents before the current section title, then the current section does not start in the beginning of the given page_text.

    Note: do fuzzy matching, ignore any space inconsistency in the page_text.

    The given section title is:
    {frame_text(title, source=_FRAME_SOURCE)}
    The given page_text is:
    {frame_text(page_text, source=_FRAME_SOURCE)}

    reply format:
    {{
        "thinking": <why do you think the section appears or starts in the page_text>
        "start_begin": "yes or no" (yes if the section starts in the beginning of the page_text, no otherwise)
    }}
    Directly return the final JSON structure. Do not output anything else."""

    result = await adapter.ask_structured(prompt, TitleStartCheck, system_prompt=DATA_FRAMING_INSTRUCTION)
    return result.start_begin if isinstance(result, TitleStartCheck) else "no"


async def check_title_appearance_in_start_concurrent(
    structure: list[dict],
    page_list: list[tuple[str, int]],
    adapter: PageIndexLLMAdapter,
) -> list[dict]:
    """Concurrently check title starts for all items."""
    for item in structure:
        if item.get("physical_index") is None:
            item["appear_start"] = "no"

    tasks = []
    valid_items = []
    for item in structure:
        if item.get("physical_index") is not None:
            idx = item["physical_index"] - 1
            if 0 <= idx < len(page_list):
                page_text = page_list[idx][0]
                tasks.append(
                    check_title_appearance_in_start(item["title"], page_text, adapter)
                )
                valid_items.append(item)
            else:
                item["appear_start"] = "no"

    results = await _limited_gather(tasks, return_exceptions=True)
    for item, result in zip(valid_items, results, strict=False):
        if isinstance(result, Exception):
            logger.error("Error checking start for %s: %s", item["title"], result)
            item["appear_start"] = "no"
        else:
            item["appear_start"] = result

    return structure


# ======================== TOC Fixing ========================


async def single_toc_item_index_fixer(
    section_title: str,
    content: str,
    adapter: PageIndexLLMAdapter,
) -> int | None:
    """Find the correct physical index for a misaligned section."""
    prompt = f"""
    You are given a section title and several pages of a document, your job is to find the physical index of the start page of the section in the partial document.

    The provided pages contains tags like <physical_index_X> and <physical_index_X> to indicate the physical location of the page X.

    Reply in a JSON format:
    {{
        "thinking": <explain which page, started and closed by <physical_index_X>, contains the start of this section>,
        "physical_index": "<physical_index_X>" (keep the format)
    }}
    Directly return the final JSON structure. Do not output anything else.

    Section Title:
    {frame_text(section_title, source=_FRAME_SOURCE)}

    Document pages:
    {frame_text(content, source=_FRAME_SOURCE)}"""

    result = await adapter.ask_structured(prompt, PhysicalIndexFix, system_prompt=DATA_FRAMING_INSTRUCTION)
    if isinstance(result, PhysicalIndexFix):
        return convert_physical_index_to_int(result.physical_index)
    return None


async def fix_incorrect_toc(
    toc_with_page_number: list[dict],
    page_list: list[tuple[str, int]],
    incorrect_results: list[dict],
    start_index: int = 1,
    adapter: PageIndexLLMAdapter = None,
) -> tuple[list[dict], list[dict]]:
    """Fix incorrect TOC entries by re-searching nearby pages."""
    incorrect_indices = {result["list_index"] for result in incorrect_results}
    end_index = len(page_list) + start_index - 1

    async def process_and_check_item(incorrect_item: dict) -> dict:
        list_index = incorrect_item["list_index"]

        if list_index < 0 or list_index >= len(toc_with_page_number):
            return {
                "list_index": list_index,
                "title": incorrect_item["title"],
                "physical_index": incorrect_item.get("physical_index"),
                "is_valid": False,
            }

        # Find previous correct item
        prev_correct = start_index - 1
        for i in range(list_index - 1, -1, -1):
            if i not in incorrect_indices and 0 <= i < len(toc_with_page_number):
                pi = toc_with_page_number[i].get("physical_index")
                if pi is not None:
                    prev_correct = pi
                    break

        # Find next correct item
        next_correct = end_index
        for i in range(list_index + 1, len(toc_with_page_number)):
            if i not in incorrect_indices and 0 <= i < len(toc_with_page_number):
                pi = toc_with_page_number[i].get("physical_index")
                if pi is not None:
                    next_correct = pi
                    break

        page_contents = []
        for page_index in range(prev_correct, next_correct + 1):
            li = page_index - start_index
            if 0 <= li < len(page_list):
                page_text = (
                    f"<physical_index_{page_index}>\n"
                    f"{page_list[li][0]}\n"
                    f"<physical_index_{page_index}>\n\n"
                )
                page_contents.append(page_text)

        content_range = "".join(page_contents)
        physical_index_int = await single_toc_item_index_fixer(
            incorrect_item["title"], content_range, adapter
        )

        check_item = incorrect_item.copy()
        check_item["physical_index"] = physical_index_int
        check_result = await check_title_appearance(
            check_item, page_list, start_index, adapter
        )

        return {
            "list_index": list_index,
            "title": incorrect_item["title"],
            "physical_index": physical_index_int,
            "is_valid": check_result["answer"] == "yes",
        }

    tasks = [process_and_check_item(item) for item in incorrect_results]
    results = await _limited_gather(tasks, return_exceptions=True)
    results = [r for r in results if not isinstance(r, Exception)]

    invalid_results: list[dict] = []
    for result in results:
        if result["is_valid"]:
            idx = result["list_index"]
            if 0 <= idx < len(toc_with_page_number):
                toc_with_page_number[idx]["physical_index"] = result["physical_index"]
            else:
                invalid_results.append(result)
        else:
            invalid_results.append(result)

    return toc_with_page_number, invalid_results


async def fix_incorrect_toc_with_retries(
    toc_with_page_number: list[dict],
    page_list: list[tuple[str, int]],
    incorrect_results: list[dict],
    start_index: int = 1,
    max_attempts: int = 3,
    adapter: PageIndexLLMAdapter = None,
) -> tuple[list[dict], list[dict]]:
    """Fix incorrect TOC entries with retries."""
    fix_attempt = 0
    current_toc = toc_with_page_number
    current_incorrect = incorrect_results

    while current_incorrect:
        logger.info(
            "Fixing %d incorrect results (attempt %d)",
            len(current_incorrect),
            fix_attempt + 1,
        )
        current_toc, current_incorrect = await fix_incorrect_toc(
            current_toc, page_list, current_incorrect, start_index, adapter
        )
        fix_attempt += 1
        if fix_attempt >= max_attempts:
            logger.info("Maximum fix attempts reached")
            break

    return current_toc, current_incorrect


# ======================== TOC Verification ========================


async def verify_toc(
    page_list: list[tuple[str, int]],
    list_result: list[dict],
    start_index: int = 1,
    adapter: PageIndexLLMAdapter = None,
    sample_size: int = 20,
) -> tuple[float, list[dict]]:
    """Verify TOC accuracy by checking title appearances.

    Checks a random sample of indexed TOC items rather than every entry —
    for long documents (e.g. 100+ TOC items) the full sweep was costing
    one LLM call per section. ``sample_size`` caps the population; when
    the list has fewer indexed items, every item is checked.
    """
    import random

    last_physical_index = None
    for item in reversed(list_result):
        if item.get("physical_index") is not None:
            last_physical_index = item["physical_index"]
            break

    if last_physical_index is None or last_physical_index < len(page_list) / 2:
        return 0, []

    indexed_items: list[dict] = []
    for idx, item in enumerate(list_result):
        if item.get("physical_index") is not None:
            entry = item.copy()
            entry["list_index"] = idx
            indexed_items.append(entry)

    if not indexed_items:
        return 0, []

    if len(indexed_items) > sample_size:
        indexed_sample_list = random.sample(indexed_items, k=sample_size)
        logger.info(
            "TOC verification: sampling %d of %d indexed items",
            sample_size,
            len(indexed_items),
        )
    else:
        indexed_sample_list = indexed_items
        logger.info(
            "TOC verification: checking all %d indexed items",
            len(indexed_items),
        )

    tasks = [
        check_title_appearance(item, page_list, start_index, adapter)
        for item in indexed_sample_list
    ]
    results = await _limited_gather(tasks)

    correct_count = 0
    incorrect_results: list[dict] = []
    for result in results:
        if result["answer"] == "yes":
            correct_count += 1
        else:
            incorrect_results.append(result)

    checked_count = len(results)
    accuracy = correct_count / checked_count if checked_count > 0 else 0
    logger.info("TOC verification accuracy: %.2f%%", accuracy * 100)
    return accuracy, incorrect_results


# ======================== No-TOC Processing ========================


async def generate_toc_init(
    part: str,
    adapter: PageIndexLLMAdapter,
) -> list[dict]:
    """Generate initial TOC from document content when no TOC exists."""
    prompt = f"""
    You are an expert in extracting hierarchical tree structure, your task is to generate the tree structure of the document.

    The structure variable is the numeric system which represents the index of the hierarchy section in the table of contents.

    For the title, you need to extract the original title from the text, only fix the space inconsistency.

    The provided text contains tags like <physical_index_X> and <physical_index_X> to indicate the start and end of page X.

    For the physical_index, you need to extract the physical index of the start of the section from the text. Keep the <physical_index_X> format.

    The response should be in the following format.
        [
            {{
                "structure": <structure index, "x.x.x"> (string),
                "title": <title of the section, keep the original title>,
                "physical_index": "<physical_index_X> (keep the format)"
            }},
        ],

    Directly return the final JSON structure. Do not output anything else.

    Given text:
    {frame_text(part, source=_FRAME_SOURCE)}"""

    response, finish_reason = await adapter.ask_with_finish_info(prompt, system_prompt=DATA_FRAMING_INSTRUCTION)
    if finish_reason == "finished":
        return extract_json(response)
    raise RuntimeError(f"Unexpected finish reason: {finish_reason}")


async def generate_toc_continue(
    toc_content: list[dict],
    part: str,
    adapter: PageIndexLLMAdapter,
) -> list[dict]:
    """Continue TOC generation for the next document part."""
    prompt = f"""
    You are an expert in extracting hierarchical tree structure.
    You are given a tree structure of the previous part and the text of the current part.
    Your task is to continue the tree structure from the previous part to include the current part.

    The structure variable is the numeric system which represents the index of the hierarchy section in the table of contents.

    For the title, you need to extract the original title from the text, only fix the space inconsistency.

    The provided text contains tags like <physical_index_X> and <physical_index_X> to indicate the start and end of page X.

    For the physical_index, you need to extract the physical index of the start of the section from the text. Keep the <physical_index_X> format.

    The response should be in the following format.
        [
            {{
                "structure": <structure index, "x.x.x"> (string),
                "title": <title of the section, keep the original title>,
                "physical_index": "<physical_index_X> (keep the format)"
            }},
            ...
        ]

    Directly return the additional part of the final JSON structure. Do not output anything else.

    Given text:
    {frame_text(part, source=_FRAME_SOURCE)}

    Previous tree structure:
    {frame_text(json.dumps(toc_content, indent=2), source=_FRAME_SOURCE)}"""

    response, finish_reason = await adapter.ask_with_finish_info(prompt, system_prompt=DATA_FRAMING_INSTRUCTION)
    if finish_reason == "finished":
        return extract_json(response)
    raise RuntimeError(f"Unexpected finish reason: {finish_reason}")


async def process_no_toc(
    page_list: list[tuple[str, int]],
    start_index: int = 1,
    adapter: PageIndexLLMAdapter = None,
) -> list[dict]:
    """Process document without existing TOC."""
    page_contents = []
    token_lengths = []
    for offset, page in enumerate(page_list):
        page_index = start_index + offset
        page_text, token_length = _tagged_page_text_and_tokens(page_index, page)
        page_contents.append(page_text)
        token_lengths.append(token_length)

    group_texts = page_list_to_group_text(page_contents, token_lengths)
    total = len(group_texts)
    total_pages = len(page_list)
    logger.info(
        "No-TOC processing: %d text groups across pages %d-%d (%d pages)",
        total,
        start_index,
        start_index + total_pages - 1,
        total_pages,
    )

    def _log_group(idx: int, group_text: str) -> None:
        span = _group_page_range(group_text)
        pages = f"pages {span[0]}-{span[1]}" if span else "pages ?"
        pct = (idx / total) * 100 if total else 100.0
        logger.info(
            "No-TOC group %d/%d (%s) — %.1f%% of doc",
            idx,
            total,
            pages,
            pct,
        )

    _log_group(1, group_texts[0])
    toc_with_page_number = await generate_toc_init(group_texts[0], adapter)
    for offset, group_text in enumerate(group_texts[1:], start=2):
        _log_group(offset, group_text)
        additional = await generate_toc_continue(
            toc_with_page_number, group_text, adapter
        )
        toc_with_page_number.extend(additional)

    toc_with_page_number = convert_physical_index_to_int(toc_with_page_number)
    return toc_with_page_number


# ======================== TOC with/without Page Numbers ========================


async def process_toc_no_page_numbers(
    toc_content: str,
    toc_page_list: list[int],
    page_list: list[tuple[str, int]],
    start_index: int = 1,
    adapter: PageIndexLLMAdapter = None,
) -> list[dict]:
    """Process TOC that exists but lacks page numbers."""
    toc_items = await toc_transformer(toc_content, adapter)
    logger.info("TOC transformed: %d items", len(toc_items))

    page_contents = []
    token_lengths = []
    for offset, page in enumerate(page_list):
        page_index = start_index + offset
        page_text, token_length = _tagged_page_text_and_tokens(page_index, page)
        page_contents.append(page_text)
        token_lengths.append(token_length)

    group_texts = page_list_to_group_text(page_contents, token_lengths)
    total = len(group_texts)
    logger.info(
        "TOC-without-page-numbers: %d text groups across %d pages",
        total,
        len(page_list),
    )

    toc_with_page_number = copy.deepcopy(toc_items)
    for idx, group_text in enumerate(group_texts, start=1):
        span = _group_page_range(group_text)
        pages = f"pages {span[0]}-{span[1]}" if span else "pages ?"
        pct = (idx / total) * 100 if total else 100.0
        logger.info(
            "TOC-page-fill group %d/%d (%s) — %.1f%% of doc",
            idx,
            total,
            pages,
            pct,
        )
        toc_with_page_number = await add_page_number_to_toc(
            group_text, toc_with_page_number, adapter
        )

    toc_with_page_number = convert_physical_index_to_int(toc_with_page_number)
    return toc_with_page_number


async def process_none_page_numbers(
    toc_items: list[dict],
    page_list: list[tuple[str, int]],
    start_index: int = 1,
    adapter: PageIndexLLMAdapter = None,
) -> list[dict]:
    """Fill in missing physical indices for items that lack them."""
    for i, item in enumerate(toc_items):
        if "physical_index" not in item:
            prev_physical_index = 0
            for j in range(i - 1, -1, -1):
                if toc_items[j].get("physical_index") is not None:
                    prev_physical_index = toc_items[j]["physical_index"]
                    break

            next_physical_index = -1
            for j in range(i + 1, len(toc_items)):
                if toc_items[j].get("physical_index") is not None:
                    next_physical_index = toc_items[j]["physical_index"]
                    break

            page_contents = []
            for page_index in range(prev_physical_index, next_physical_index + 1):
                list_index = page_index - start_index
                if 0 <= list_index < len(page_list):
                    page_text = (
                        f"<physical_index_{page_index}>\n"
                        f"{page_list[list_index][0]}\n"
                        f"<physical_index_{page_index}>\n\n"
                    )
                    page_contents.append(page_text)

            item_copy = copy.deepcopy(item)
            item_copy.pop("page", None)
            result = await add_page_number_to_toc(page_contents, item_copy, adapter)
            if (
                isinstance(result, list)
                and result
                and isinstance(result[0].get("physical_index"), str)
                and result[0]["physical_index"].startswith("<physical_index")
            ):
                item["physical_index"] = int(
                    result[0]["physical_index"].split("_")[-1].rstrip(">").strip()
                )
                item.pop("page", None)

    return toc_items


async def process_toc_with_page_numbers(
    toc_content: str,
    toc_page_list: list[int],
    page_list: list[tuple[str, int]],
    toc_check_page_num: int = 20,
    adapter: PageIndexLLMAdapter = None,
) -> list[dict]:
    """Process TOC that has page numbers."""
    toc_with_page_number = await toc_transformer(toc_content, adapter)

    toc_no_page = remove_page_number(copy.deepcopy(toc_with_page_number))

    start_page_index = toc_page_list[-1] + 1
    main_content = ""
    for page_index in range(
        start_page_index,
        min(start_page_index + toc_check_page_num, len(page_list)),
    ):
        main_content += (
            f"<physical_index_{page_index+1}>\n"
            f"{page_list[page_index][0]}\n"
            f"<physical_index_{page_index+1}>\n\n"
        )

    toc_with_physical_index = await toc_index_extractor(
        toc_no_page, main_content, adapter
    )
    toc_with_physical_index = convert_physical_index_to_int(toc_with_physical_index)

    matching_pairs = extract_matching_page_pairs(
        toc_with_page_number, toc_with_physical_index, start_page_index
    )
    offset = calculate_page_offset(matching_pairs)

    if offset is not None:
        toc_with_page_number = add_page_offset_to_toc_json(toc_with_page_number, offset)

    toc_with_page_number = await process_none_page_numbers(
        toc_with_page_number, page_list, adapter=adapter
    )

    return toc_with_page_number


# ======================== TOC Check ========================


async def check_toc(
    page_list: list[tuple[str, int]],
    opt: config,
    adapter: PageIndexLLMAdapter,
    light_adapter: Optional[PageIndexLLMAdapter] = None,
) -> dict[str, Any]:
    """Check for TOC presence and extract if found."""
    light = light_adapter or adapter
    toc_page_list = await find_toc_pages(0, page_list, opt, light)
    if not toc_page_list:
        logger.info("No TOC found")
        return {
            "toc_content": None,
            "toc_page_list": [],
            "page_index_given_in_toc": "no",
        }

    logger.info("TOC found on pages: %s", toc_page_list)
    toc_json = await toc_extractor(page_list, toc_page_list, adapter)

    if toc_json["page_index_given_in_toc"] == "yes":
        return {
            "toc_content": toc_json["toc_content"],
            "toc_page_list": toc_page_list,
            "page_index_given_in_toc": "yes",
        }

    current_start_index = toc_page_list[-1] + 1
    while (
        toc_json["page_index_given_in_toc"] == "no"
        and current_start_index < len(page_list)
        and current_start_index < opt.toc_check_page_num
    ):
        additional_toc_pages = await find_toc_pages(
            current_start_index, page_list, opt, light
        )
        if not additional_toc_pages:
            break
        additional_toc_json = await toc_extractor(
            page_list, additional_toc_pages, adapter
        )
        if additional_toc_json["page_index_given_in_toc"] == "yes":
            return {
                "toc_content": additional_toc_json["toc_content"],
                "toc_page_list": additional_toc_pages,
                "page_index_given_in_toc": "yes",
            }
        current_start_index = additional_toc_pages[-1] + 1

    return {
        "toc_content": toc_json["toc_content"],
        "toc_page_list": toc_page_list,
        "page_index_given_in_toc": "no",
    }


# ======================== Main Pipeline ========================


async def meta_processor(
    page_list: list[tuple[str, int]],
    mode: str | None = None,
    toc_content: str | None = None,
    toc_page_list: list[int] | None = None,
    start_index: int = 1,
    opt: config | None = None,
    adapter: PageIndexLLMAdapter = None,
    light_adapter: Optional[PageIndexLLMAdapter] = None,
) -> list[dict]:
    """Main processing orchestrator for different TOC modes."""
    light = light_adapter or adapter
    logger.info(
        "meta_processor mode=%s, start_index=%d, pages=%d",
        mode,
        start_index,
        len(page_list),
    )

    if mode == "process_toc_with_page_numbers":
        toc_with_page_number = await process_toc_with_page_numbers(
            toc_content,
            toc_page_list,
            page_list,
            toc_check_page_num=opt.toc_check_page_num,
            adapter=adapter,
        )
    elif mode == "process_toc_no_page_numbers":
        toc_with_page_number = await process_toc_no_page_numbers(
            toc_content,
            toc_page_list,
            page_list,
            adapter=adapter,
        )
    else:
        toc_with_page_number = await process_no_toc(
            page_list,
            start_index=start_index,
            adapter=adapter,
        )

    toc_with_page_number = [
        item for item in toc_with_page_number if item.get("physical_index") is not None
    ]
    toc_with_page_number = validate_and_truncate_physical_indices(
        toc_with_page_number, len(page_list), start_index=start_index
    )

    accuracy, incorrect_results = await verify_toc(
        page_list, toc_with_page_number, start_index=start_index, adapter=light
    )

    if accuracy == 1.0 and len(incorrect_results) == 0:
        return toc_with_page_number
    if accuracy > 0.6 and incorrect_results:
        toc_with_page_number, _ = await fix_incorrect_toc_with_retries(
            toc_with_page_number,
            page_list,
            incorrect_results,
            start_index=start_index,
            max_attempts=3,
            adapter=adapter,
        )
        return toc_with_page_number
    else:
        if mode == "process_toc_with_page_numbers":
            return await meta_processor(
                page_list,
                mode="process_toc_no_page_numbers",
                toc_content=toc_content,
                toc_page_list=toc_page_list,
                start_index=start_index,
                opt=opt,
                adapter=adapter,
                light_adapter=light,
            )
        elif mode == "process_toc_no_page_numbers":
            return await meta_processor(
                page_list,
                mode="process_no_toc",
                start_index=start_index,
                opt=opt,
                adapter=adapter,
                light_adapter=light,
            )
        else:
            raise RuntimeError("Processing failed")


async def process_large_node_recursively(
    node: dict,
    page_list: list[tuple[str, int]],
    opt: config,
    adapter: PageIndexLLMAdapter,
    light_adapter: Optional[PageIndexLLMAdapter] = None,
) -> dict:
    """Recursively split large nodes into sub-trees."""
    light = light_adapter or adapter
    node_page_list = page_list[node["start_index"] - 1 : node["end_index"]]
    token_num = sum(page[1] for page in node_page_list)

    if (
        node["end_index"] - node["start_index"] > opt.max_page_num_each_node
        and token_num >= opt.max_token_num_each_node
    ):
        logger.info(
            "Large node: %s (%d-%d, %d tokens) — splitting",
            node["title"],
            node["start_index"],
            node["end_index"],
            token_num,
        )

        node_toc_tree = await meta_processor(
            node_page_list,
            mode="process_no_toc",
            start_index=node["start_index"],
            opt=opt,
            adapter=adapter,
            light_adapter=light,
        )
        node_toc_tree = await check_title_appearance_in_start_concurrent(
            node_toc_tree, page_list, light
        )

        valid_items = [
            item for item in node_toc_tree if item.get("physical_index") is not None
        ]

        if valid_items and node["title"].strip() == valid_items[0]["title"].strip():
            node["nodes"] = post_processing(valid_items[1:], node["end_index"])
            node["end_index"] = (
                valid_items[1]["start_index"]
                if len(valid_items) > 1
                else node["end_index"]
            )
        else:
            node["nodes"] = post_processing(valid_items, node["end_index"])
            node["end_index"] = (
                valid_items[0]["start_index"] if valid_items else node["end_index"]
            )

    if "nodes" in node and node["nodes"]:
        logger.info(
            "Recursing into %d children of %r",
            len(node["nodes"]),
            node.get("title", ""),
        )
        tasks = [
            process_large_node_recursively(
                child, page_list, opt, adapter, light_adapter=light
            )
            for child in node["nodes"]
        ]
        await asyncio.gather(*tasks)

    return node


async def tree_parser(
    page_list: list[tuple[str, int]],
    opt: config,
    adapter: PageIndexLLMAdapter,
    light_adapter: Optional[PageIndexLLMAdapter] = None,
) -> list[dict]:
    """Parse page list into a hierarchical tree."""
    light = light_adapter or adapter
    check_toc_result = await check_toc(page_list, opt, adapter, light_adapter=light)

    if (
        check_toc_result.get("toc_content")
        and check_toc_result["toc_content"].strip()
        and check_toc_result["page_index_given_in_toc"] == "yes"
    ):
        toc_with_page_number = await meta_processor(
            page_list,
            mode="process_toc_with_page_numbers",
            start_index=1,
            toc_content=check_toc_result["toc_content"],
            toc_page_list=check_toc_result["toc_page_list"],
            opt=opt,
            adapter=adapter,
            light_adapter=light,
        )
    else:
        toc_with_page_number = await meta_processor(
            page_list,
            mode="process_no_toc",
            start_index=1,
            opt=opt,
            adapter=adapter,
            light_adapter=light,
        )

    toc_with_page_number = add_preface_if_needed(toc_with_page_number)
    toc_with_page_number = await check_title_appearance_in_start_concurrent(
        toc_with_page_number, page_list, light
    )

    valid_toc_items = [
        item for item in toc_with_page_number if item.get("physical_index") is not None
    ]

    toc_tree = post_processing(valid_toc_items, len(page_list))
    logger.info("Tree-parser: recursing into %d top-level nodes", len(toc_tree))
    tasks = [
        process_large_node_recursively(
            node, page_list, opt, adapter, light_adapter=light
        )
        for node in toc_tree
    ]
    await asyncio.gather(*tasks)

    return toc_tree


# ======================== Summary Generation ========================


async def generate_node_summary(
    node: dict,
    adapter: PageIndexLLMAdapter,
) -> str:
    """Generate a summary for a single node."""
    prompt = f"""You are given a part of a document, your task is to generate a description of the partial document about what are main points covered in the partial document.

    Partial Document Text: {node['text']}

    Directly return the description, do not include any other text."""

    return await adapter.ask(prompt)


async def generate_summaries_for_structure(
    structure: Any,
    adapter: PageIndexLLMAdapter,
) -> Any:
    """Generate summaries for all nodes in a tree structure."""
    from .utils import structure_to_list

    nodes = structure_to_list(structure)
    tasks = [generate_node_summary(node, adapter) for node in nodes]
    logger.info("Generating summaries for %d nodes", len(tasks))
    summaries = await _limited_gather(tasks)

    for node, summary in zip(nodes, summaries, strict=False):
        node["summary"] = summary
    return structure


async def generate_doc_description(
    structure: Any,
    adapter: PageIndexLLMAdapter,
) -> str:
    """Generate a one-sentence document description."""
    prompt = f"""Your are an expert in generating descriptions for a document.
    You are given a structure of a document. Your task is to generate a one-sentence description for the document, which makes it easy to distinguish the document from other documents.

    Document Structure: {json.dumps(structure) if not isinstance(structure, str) else structure}

    Directly return the description, do not include any other text."""

    return await adapter.ask(prompt)


# ======================== Public API ========================


async def build_page_index(
    doc: str | BytesIO,
    adapter: Optional[PageIndexLLMAdapter] = None,
    options: dict | config | None = None,
    light_adapter: Optional[PageIndexLLMAdapter] = None,
    llm_concurrency: int = DEFAULT_LLM_CONCURRENCY,
) -> dict:
    """Build a PageIndex tree from a PDF using layout candidates before LLM fallback."""
    opt = ConfigLoader().load(options)
    mode = getattr(opt, "structure_mode", "auto")
    min_confidence = float(getattr(opt, "structure_min_confidence", 0.6))
    extraction = opt.extraction_mode
    if extraction not in {"layout", "text", "auto"}:
        raise ValueError(f"Unknown extraction_mode {extraction!r}; expected layout, text or auto")
    if mode not in _STRUCTURE_MODES:
        raise ValueError(f"Unknown structure_mode {mode!r}; expected one of {sorted(_STRUCTURE_MODES)}")
    if mode == "llm" and adapter is None:
        raise ValueError("structure_mode='llm' needs an LLM adapter")

    page_list = await _read_page_tokens(doc)
    # Dense address tables can make geometric/table analysis prohibitively slow.
    # Reuse the text layer already read; no layout worker is launched in this path.
    if extraction == "auto":
        extraction = "text" if any(len(text) >= 50_000 for text, _ in page_list) else "layout"
    light = light_adapter or adapter

    logger.info(
        "Total pages: %d, Total tokens: %d, structure_mode=%s",
        len(page_list),
        sum(p[1] for p in page_list),
        mode,
    )
    if light_adapter is not None and light_adapter is not adapter:
        logger.info(
            "Light adapter active for verify/summaries/title-checks: model=%s",
            getattr(light_adapter, "model", "?"),
        )
    logger.info("LLM fan-out concurrency cap: %d", llm_concurrency)

    sem_token = _LLM_SEMAPHORE.set(asyncio.Semaphore(max(1, llm_concurrency)))
    try:
        profile: Optional[LayoutProfile] = None
        pages: list[tuple[int, str]] = []
        segments: list[Segment] = []
        if extraction == "text":
            pages = [(i, text) for i, (text, _) in enumerate(page_list, 1)]
            segments = await _layout_stage("text segmentation", _doc_label(doc), segment_pages, pages)
        elif isinstance(doc, str):
            try:
                profile, pages, segments = await _layout_pages(doc)
            except PDFStructureError:
                if opt.extraction_mode != "auto":
                    raise
                logger.warning("Layout extraction failed for %s; retaining its text layer", _doc_label(doc))
                extraction = "text"
                pages = [(i, text) for i, (text, _) in enumerate(page_list, 1)]
                segments = await _layout_stage("text segmentation", _doc_label(doc), segment_pages, pages)
        structure, report = await _choose_structure(
            doc,
            page_list,
            profile,
            segments,
            mode=mode,
            min_confidence=min_confidence,
            opt=opt,
            adapter=adapter,
            light=light,
        )

        if opt.if_add_node_id == "yes":
            write_node_id(structure)
        for node in structure_to_list(structure):
            node["structure_source"] = report.source
            node["extraction_method"] = extraction
        if opt.if_add_node_text == "yes":
            add_node_text(structure, page_list)
        result: dict[str, Any] = {
            "doc_name": get_pdf_name(doc),
            "structure": structure,
            "structure_source": report.source,
            "extraction_method": extraction,
            "structure_report": report.model_dump(),
            "_node_markdown": build_node_markdown_map(structure, pages) if pages else {},
            "_pages": pages,
            "_segments": segments,
        }
        if adapter is None:
            logger.info("No LLM adapter: skipping node summaries and the document description")
        elif opt.if_add_node_summary == "yes":
            if opt.if_add_node_text == "no":
                add_node_text(structure, page_list)
            await generate_summaries_for_structure(structure, light)
            if opt.if_add_node_text == "no":
                remove_structure_text(structure)
            if opt.if_add_doc_description == "yes":
                clean_struct = create_clean_structure_for_description(structure)
                result["doc_description"] = await generate_doc_description(clean_struct, light)
        return result
    finally:
        _LLM_SEMAPHORE.reset(sem_token)


_STRUCTURE_MODES = frozenset({"auto", "layout", "llm"})


def _doc_label(doc: str | BytesIO) -> str:
    """Return a safe document label without opening a stream."""
    return Path(doc).name if isinstance(doc, str) else "PDF stream"


async def _read_page_tokens(doc: str | BytesIO) -> list[tuple[str, int]]:
    """Read page text in a worker thread and normalize PDF-open failures."""
    name = _doc_label(doc)
    try:
        page_list = await asyncio.to_thread(get_page_tokens, doc)
    except (RuntimeError, ValueError) as exc:
        raise UnreadablePDFError(f"Cannot open {name}: {exc}") from exc
    if not any(text.strip() for text, _ in page_list):
        raise NoTextLayerError(f"{name} has no text layer; OCR is not supported")
    return page_list


async def _layout_stage(stage: str, name: str, func: Any, *args: Any, **kwargs: Any) -> Any:
    """Run one layout stage in a worker thread with the public error contract."""
    try:
        return await asyncio.to_thread(func, *args, **kwargs)
    except PDFStructureError:
        raise
    except Exception as exc:  # any pymupdf/pymupdf4llm failure is a structure error
        raise PDFStructureError(f"PDF layout {stage} failed for {name}: {exc}") from exc


async def _layout_pages(doc: str) -> tuple[LayoutProfile, list[tuple[int, str]], list[Segment]]:
    """Analyze, extract, and segment a PDF without blocking the event loop."""
    name = _doc_label(doc)
    profile = await _layout_stage("analysis", name, analyze_layout, doc)
    pages = await _layout_stage("extraction", name, extract_markdown_per_page, doc, hdr_info=LayoutHeaders(profile))
    segments = await _layout_stage("segmentation", name, segment_pages, pages)
    if not any(segment.text.strip() for segment in segments):
        raise PDFStructureError(f"PDF layout extraction produced no text for {name}")
    logger.info(
        "Layout: body=%s heading_sizes=%s running=%d bookmarks=%d segments=%d",
        profile.body_size,
        profile.heading_sizes,
        len(profile.running),
        len(profile.bookmarks),
        len(segments),
    )
    return profile, pages, segments


def _candidate_scores(profile: Optional[LayoutProfile], segments: list[Segment], mode: str) -> list:
    """Return deterministic scores retained when no candidate was selected."""
    if profile is None or mode == "llm":
        return []
    return [score_bookmarks(profile, segments)[0], score_layout(profile, segments)[0]]


async def _choose_structure(
    doc: str | BytesIO,
    page_list: list[tuple[str, int]],
    profile: Optional[LayoutProfile],
    segments: list[Segment],
    *,
    mode: str,
    min_confidence: float,
    opt: config,
    adapter: Optional[PageIndexLLMAdapter],
    light: Optional[PageIndexLLMAdapter],
) -> tuple[list[dict], StructureReport]:
    """Choose deterministic structure, then LLM fallback, then pages."""
    if profile is not None and mode != "llm":
        chosen = build_structure(profile, segments, mode=mode, min_confidence=min_confidence)
        if chosen is not None:
            return chosen.structure, chosen.report
    report = StructureReport(
        source="pages",
        mode=mode,
        min_confidence=min_confidence,
        candidates=_candidate_scores(profile, segments, mode),
        body_size=profile.body_size if profile is not None else None,
        running_lines=len(profile.running) if profile is not None else 0,
    )
    if adapter is not None and mode in ("auto", "llm"):
        report.llm_used = True
        try:
            structure = await tree_parser(page_list, opt, adapter, light_adapter=light)
        except Exception as exc:
            logger.warning("LLM structure pipeline failed for %s: %s", _doc_label(doc), exc)
            report.llm_error = str(exc) or type(exc).__name__
        else:
            report.source = "llm"
            return structure, report
    page_count = profile.page_count if profile is not None else len(page_list)
    return page_structure(page_count, get_pdf_name(doc)), report
