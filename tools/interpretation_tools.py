"""自定义释义管理工具组（interpretation）。"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ..formatters import format_interpretations
from .base import MaiMemoBaseTool

if TYPE_CHECKING:
    from ..main import MaiMemoPlugin


class ListInterpretationsTool(MaiMemoBaseTool):
    """获取单词下自己创建的自定义释义。"""

    def __init__(self, plugin: MaiMemoPlugin) -> None:
        super().__init__(
            plugin,
            name="maimemo_list_interpretations",
            description="获取指定英文单词下你在墨墨中创建的全部自定义释义（含释义 ID、内容、状态和标签）。",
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
        interps = await self.plugin.client.list_interpretations(voc["id"])
        return format_interpretations(voc["spelling"], interps)


class CreateInterpretationTool(MaiMemoBaseTool):
    """为指定单词创建自定义释义。"""

    is_write_tool = True

    def __init__(self, plugin: MaiMemoPlugin) -> None:
        super().__init__(
            plugin,
            name="maimemo_create_interpretation",
            description=(
                "为指定英文单词在墨墨中创建一条自定义释义（如 'v. 放弃；遗弃'）。"
                "注意：tags 仅接受墨墨官方考试标签（如 考研、四级、六级、雅思、托福），不确定时请留空数组 []。"
            ),
            parameters={
                "type": "object",
                "properties": {
                    "word": {
                        "type": "string",
                        "description": "英文单词拼写（或 voc_id）",
                    },
                    "interpretation": {
                        "type": "string",
                        "description": "释义内容（如 'n. 苹果；v. 放弃'）",
                    },
                    "tags": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "可选：官方考试标签列表，默认 []",
                    },
                    "status": {
                        "type": "string",
                        "enum": ["UNPUBLISHED", "PUBLISHED"],
                        "description": "发布状态：UNPUBLISHED（仅自己可见，默认）或 PUBLISHED（公开）",
                        "default": "UNPUBLISHED",
                    },
                },
                "required": ["word", "interpretation"],
            },
        )

    async def execute(
        self,
        word: str = "",
        interpretation: str = "",
        tags: list[str] | None = None,
        status: str = "UNPUBLISHED",
        **_: Any,
    ) -> str:
        voc = await self.plugin.client.resolve_word(word)
        clean_status = (status or "").strip().upper() or "UNPUBLISHED"
        created = await self.plugin.client.create_interpretation(
            voc["id"],
            interpretation=interpretation,
            tags=tags if tags is not None else [],
            status=clean_status,
        )
        return (
            f"✅ 已为单词「{voc['spelling']}」创建自定义释义\n"
            f"- ID：{created.get('id', '-')}\n"
            f"- 释义：{created.get('interpretation', interpretation)}\n"
            f"- 状态：{created.get('status', clean_status)}"
        )


class UpdateInterpretationTool(MaiMemoBaseTool):
    """更新指定 ID 的自定义释义。"""

    is_write_tool = True

    def __init__(self, plugin: MaiMemoPlugin) -> None:
        super().__init__(
            plugin,
            name="maimemo_update_interpretation",
            description=(
                "更新已有自定义释义的内容、标签和状态。需传入释义 ID（可通过 maimemo_list_interpretations 获取）。"
            ),
            parameters={
                "type": "object",
                "properties": {
                    "interpretation_id": {
                        "type": "string",
                        "description": "要更新的释义 ID（intp- 开头）",
                    },
                    "interpretation": {
                        "type": "string",
                        "description": "新的释义内容",
                    },
                    "tags": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "可选：官方考试标签列表，默认 []",
                    },
                    "status": {
                        "type": "string",
                        "enum": ["UNPUBLISHED", "PUBLISHED"],
                        "description": "发布状态：UNPUBLISHED（私密，默认）或 PUBLISHED（公开）",
                        "default": "UNPUBLISHED",
                    },
                },
                "required": ["interpretation_id", "interpretation"],
            },
        )

    async def execute(
        self,
        interpretation_id: str = "",
        interpretation: str = "",
        tags: list[str] | None = None,
        status: str = "UNPUBLISHED",
        **_: Any,
    ) -> str:
        iid = (interpretation_id or "").strip()
        clean_status = (status or "").strip().upper() or "UNPUBLISHED"
        updated = await self.plugin.client.update_interpretation(
            iid,
            interpretation=interpretation,
            tags=tags if tags is not None else [],
            status=clean_status,
        )
        return (
            f"✅ 已更新自定义释义（ID: {updated.get('id', iid)}）\n"
            f"- 释义：{updated.get('interpretation', interpretation)}\n"
            f"- 状态：{updated.get('status', clean_status)}"
        )


class DeleteInterpretationTool(MaiMemoBaseTool):
    """删除指定 ID 的自定义释义。"""

    is_write_tool = True

    def __init__(self, plugin: MaiMemoPlugin) -> None:
        super().__init__(
            plugin,
            name="maimemo_delete_interpretation",
            description="删除指定 ID 的自建释义（可通过 maimemo_list_interpretations 查询 ID）。",
            parameters={
                "type": "object",
                "properties": {
                    "interpretation_id": {
                        "type": "string",
                        "description": "要删除的释义 ID",
                    },
                },
                "required": ["interpretation_id"],
            },
        )

    async def execute(self, interpretation_id: str = "", **_: Any) -> str:
        iid = (interpretation_id or "").strip()
        await self.plugin.client.delete_interpretation(iid)
        return f"🗑️ 已删除自定义释义（ID: {iid}）。"
