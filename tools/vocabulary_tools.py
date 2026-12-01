"""词汇查询工具组（vocabulary）。"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ..client import parse_words_input
from .base import MaiMemoBaseTool

if TYPE_CHECKING:
    from ..main import MaiMemoPlugin


class LookupWordTool(MaiMemoBaseTool):
    """查询单个单词的墨墨词条信息（可选附带学习记录、自建释义、助记和例句）。"""

    def __init__(self, plugin: MaiMemoPlugin) -> None:
        super().__init__(
            plugin,
            name="maimemo_lookup_word",
            description=(
                "查询单个英文单词是否在墨墨背单词词库中，返回其标准拼写和内部 voc_id。"
                "设置 include_details=true 时，会同时返回该单词的学习记录以及你自建的释义、助记和例句。"
            ),
            parameters={
                "type": "object",
                "properties": {
                    "word": {
                        "type": "string",
                        "description": "要查询的英文单词或短语（如 abandon、give up）",
                    },
                    "include_details": {
                        "type": "boolean",
                        "description": "是否同时查询该词的学习记录、自建释义、助记和例句，默认 true",
                        "default": True,
                    },
                },
                "required": ["word"],
            },
        )

    async def execute(self, word: str = "", include_details: bool = True, **_: Any) -> str:
        show_details = True if include_details is None else bool(include_details)
        return await self.plugin.lookup_word_detail(
            word,
            include_details=show_details,
            empty_hint="请提供要查询的英文单词。",
        )


class BatchLookupWordsTool(MaiMemoBaseTool):
    """批量查询单词（最多 1000 个）。"""

    def __init__(self, plugin: MaiMemoPlugin) -> None:
        super().__init__(
            plugin,
            name="maimemo_batch_lookup_words",
            description=(
                "批量查询多个英文单词（或 voc_id）是否在墨墨词库中（单次最多 1000 个），"
                "返回匹配到的标准拼写与 voc_id，并列出未收录的词。"
            ),
            parameters={
                "type": "object",
                "properties": {
                    "words": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "要批量查询的单词拼写或 voc_id 列表",
                    },
                },
                "required": ["words"],
            },
        )

    async def execute(self, words: list[str] | str | None = None, **_: Any) -> str:
        parsed = parse_words_input(words or [])
        if not parsed:
            return "请提供至少一个要查询的单词。"

        found, not_found = await self.plugin.client.resolve_words(parsed)
        lines = [f"🔍 批量查词结果：命中 {len(found)} 个，未收录 {len(not_found)} 个"]
        if found:
            lines.append("已收录：")
            for idx, item in enumerate(found[:100], start=1):
                lines.append(f"{idx}. {item['spelling']} ({item['id']})")
            if len(found) > 100:
                lines.append(f"... 其余 {len(found) - 100} 条已省略")
        if not_found:
            lines.append(f"未收录（词库中不存在）：{', '.join(not_found)}")
        return "\n".join(lines)
