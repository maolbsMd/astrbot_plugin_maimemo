"""助记管理工具组（note）。"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ..formatters import format_notes
from .base import MaiMemoBaseTool

if TYPE_CHECKING:
    from ..main import MaiMemoPlugin


class ListNotesTool(MaiMemoBaseTool):
    """获取单词下自己创建的助记。"""

    def __init__(self, plugin: MaiMemoPlugin) -> None:
        super().__init__(
            plugin,
            name="maimemo_list_notes",
            description="获取指定英文单词下你在墨墨中创建的全部助记（含助记 ID、类型和内容）。",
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
        notes = await self.plugin.client.list_notes(voc["id"])
        return format_notes(voc["spelling"], notes)


class CreateNoteTool(MaiMemoBaseTool):
    """为指定单词创建助记。"""

    is_write_tool = True

    def __init__(self, plugin: MaiMemoPlugin) -> None:
        super().__init__(
            plugin,
            name="maimemo_create_note",
            description="为指定英文单词在墨墨中创建一条新助记（例如词根词缀、谐音、联想记忆法等）。",
            parameters={
                "type": "object",
                "properties": {
                    "word": {
                        "type": "string",
                        "description": "英文单词拼写（或 voc_id）",
                    },
                    "note": {
                        "type": "string",
                        "description": "助记正文内容",
                    },
                    "note_type": {
                        "type": "string",
                        "description": "助记类型，例如：词根词缀、谐音、联想、对比、自建（默认「自建」）",
                        "default": "自建",
                    },
                },
                "required": ["word", "note"],
            },
        )

    async def execute(
        self,
        word: str = "",
        note: str = "",
        note_type: str = "自建",
        **_: Any,
    ) -> str:
        voc = await self.plugin.client.resolve_word(word)
        clean_type = (note_type or "").strip() or "自建"
        created = await self.plugin.client.create_note(
            voc["id"],
            note_type=clean_type,
            note=note,
        )
        return (
            f"✅ 已为单词「{voc['spelling']}」创建助记\n"
            f"- ID：{created.get('id', '-')}\n"
            f"- 类型：{created.get('note_type', clean_type)}\n"
            f"- 内容：{created.get('note', note)}"
        )


class UpdateNoteTool(MaiMemoBaseTool):
    """更新指定 ID 的助记。"""

    is_write_tool = True

    def __init__(self, plugin: MaiMemoPlugin) -> None:
        super().__init__(
            plugin,
            name="maimemo_update_note",
            description="更新已有墨墨助记的内容和类型。需传入助记 ID（可通过 maimemo_list_notes 获取）。",
            parameters={
                "type": "object",
                "properties": {
                    "note_id": {
                        "type": "string",
                        "description": "要更新的助记 ID（nt- 开头）",
                    },
                    "note": {
                        "type": "string",
                        "description": "新的助记正文内容",
                    },
                    "note_type": {
                        "type": "string",
                        "description": "新的助记类型（默认「自建」）",
                        "default": "自建",
                    },
                },
                "required": ["note_id", "note"],
            },
        )

    async def execute(
        self,
        note_id: str = "",
        note: str = "",
        note_type: str = "自建",
        **_: Any,
    ) -> str:
        nid = (note_id or "").strip()
        clean_type = (note_type or "").strip() or "自建"
        updated = await self.plugin.client.update_note(
            nid,
            note_type=clean_type,
            note=note,
        )
        return (
            f"✅ 已更新助记（ID: {updated.get('id', nid)}）\n"
            f"- 类型：{updated.get('note_type', clean_type)}\n"
            f"- 内容：{updated.get('note', note)}"
        )


class DeleteNoteTool(MaiMemoBaseTool):
    """删除指定 ID 的助记。"""

    is_write_tool = True

    def __init__(self, plugin: MaiMemoPlugin) -> None:
        super().__init__(
            plugin,
            name="maimemo_delete_note",
            description="删除指定 ID 的自建助记（可通过 maimemo_list_notes 查询 ID）。",
            parameters={
                "type": "object",
                "properties": {
                    "note_id": {
                        "type": "string",
                        "description": "要删除的助记 ID",
                    },
                },
                "required": ["note_id"],
            },
        )

    async def execute(self, note_id: str = "", **_: Any) -> str:
        nid = (note_id or "").strip()
        await self.plugin.client.delete_note(nid)
        return f"🗑️ 已删除助记（ID: {nid}）。"
