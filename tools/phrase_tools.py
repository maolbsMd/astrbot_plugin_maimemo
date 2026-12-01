"""例句管理工具组（phrase）。"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ..formatters import format_phrases
from .base import MaiMemoBaseTool

if TYPE_CHECKING:
    from ..main import MaiMemoPlugin


class ListPhrasesTool(MaiMemoBaseTool):
    """获取单词下自己创建的例句。"""

    def __init__(self, plugin: MaiMemoPlugin) -> None:
        super().__init__(
            plugin,
            name="maimemo_list_phrases",
            description="获取指定英文单词下你在墨墨中创建的全部自定义例句（含例句 ID、中英文、来源和标签）。",
            parameters={
                "type": "object",
                "properties": {
                    "word": {
                        "type": "string",
                        "description": "英文单词拼写（或 voc_id）",
                    },
                },
                "required": ["word"],
            },
        )

    async def execute(self, word: str = "", **_: Any) -> str:
        voc = await self.plugin.client.resolve_word(word)
        phrases = await self.plugin.client.list_phrases(voc["id"])
        return format_phrases(voc["spelling"], phrases)


class CreatePhraseTool(MaiMemoBaseTool):
    """为指定单词创建自定义例句。"""

    is_write_tool = True

    def __init__(self, plugin: MaiMemoPlugin) -> None:
        super().__init__(
            plugin,
            name="maimemo_create_phrase",
            description=(
                "为指定英文单词在墨墨中创建一条自定义例句（需包含英文例句和中文翻译）。"
                "注意：tags 仅接受墨墨官方考试标签（如 考研、四级、六级、雅思、托福、GRE），不确定时请留空数组 []。"
            ),
            parameters={
                "type": "object",
                "properties": {
                    "word": {
                        "type": "string",
                        "description": "英文单词拼写（或 voc_id）",
                    },
                    "phrase": {
                        "type": "string",
                        "description": "英文例句正文（建议包含目标单词）",
                    },
                    "interpretation": {
                        "type": "string",
                        "description": "例句中文翻译",
                    },
                    "origin": {
                        "type": "string",
                        "description": "例句来源说明，默认「自建」",
                        "default": "自建",
                    },
                    "tags": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "可选：官方考试标签（如 ['考研']），自定义随意标签会被墨墨拒收，默认 []",
                    },
                },
                "required": ["word", "phrase", "interpretation"],
            },
        )

    async def execute(
        self,
        word: str = "",
        phrase: str = "",
        interpretation: str = "",
        origin: str = "自建",
        tags: list[str] | None = None,
        **_: Any,
    ) -> str:
        voc = await self.plugin.client.resolve_word(word)
        clean_origin = (origin or "").strip() or "自建"
        created = await self.plugin.client.create_phrase(
            voc["id"],
            phrase=phrase,
            interpretation=interpretation,
            origin=clean_origin,
            tags=tags if tags is not None else [],
        )
        return (
            f"✅ 已为单词「{voc['spelling']}」创建例句\n"
            f"- ID：{created.get('id', '-')}\n"
            f"- 英文：{created.get('phrase', phrase)}\n"
            f"- 翻译：{created.get('interpretation', interpretation)}"
        )


class UpdatePhraseTool(MaiMemoBaseTool):
    """更新指定 ID 的自定义例句。"""

    is_write_tool = True

    def __init__(self, plugin: MaiMemoPlugin) -> None:
        super().__init__(
            plugin,
            name="maimemo_update_phrase",
            description=(
                "更新已有自定义例句的英文正文、中文翻译、来源和标签。"
                "需传入例句 ID（可通过 maimemo_list_phrases 获取）。tags 仅接受墨墨官方考试标签，默认 []。"
            ),
            parameters={
                "type": "object",
                "properties": {
                    "phrase_id": {
                        "type": "string",
                        "description": "要更新的例句 ID（ph- 开头）",
                    },
                    "phrase": {
                        "type": "string",
                        "description": "新的英文例句",
                    },
                    "interpretation": {
                        "type": "string",
                        "description": "新的中文翻译",
                    },
                    "origin": {
                        "type": "string",
                        "description": "例句来源，默认「自建」",
                        "default": "自建",
                    },
                    "tags": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "可选：官方考试标签列表，默认 []",
                    },
                },
                "required": ["phrase_id", "phrase", "interpretation"],
            },
        )

    async def execute(
        self,
        phrase_id: str = "",
        phrase: str = "",
        interpretation: str = "",
        origin: str = "自建",
        tags: list[str] | None = None,
        **_: Any,
    ) -> str:
        pid = (phrase_id or "").strip()
        clean_origin = (origin or "").strip() or "自建"
        updated = await self.plugin.client.update_phrase(
            pid,
            phrase=phrase,
            interpretation=interpretation,
            origin=clean_origin,
            tags=tags if tags is not None else [],
        )
        return (
            f"✅ 已更新例句（ID: {updated.get('id', pid)}）\n"
            f"- 英文：{updated.get('phrase', phrase)}\n"
            f"- 翻译：{updated.get('interpretation', interpretation)}"
        )


class DeletePhraseTool(MaiMemoBaseTool):
    """删除指定 ID 的例句。"""

    is_write_tool = True

    def __init__(self, plugin: MaiMemoPlugin) -> None:
        super().__init__(
            plugin,
            name="maimemo_delete_phrase",
            description="删除指定 ID 的自建例句（可通过 maimemo_list_phrases 查询 ID）。",
            parameters={
                "type": "object",
                "properties": {
                    "phrase_id": {
                        "type": "string",
                        "description": "要删除的例句 ID",
                    },
                },
                "required": ["phrase_id"],
            },
        )

    async def execute(self, phrase_id: str = "", **_: Any) -> str:
        pid = (phrase_id or "").strip()
        await self.plugin.client.delete_phrase(pid)
        return f"🗑️ 已删除例句（ID: {pid}）。"
