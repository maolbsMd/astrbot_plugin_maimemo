"""云词本管理与词库增删词工具组（notepad）。"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ..client import parse_words_input
from ..formatters import format_notepad_detail, format_notepad_list
from .base import MaiMemoBaseTool, clamp_int

if TYPE_CHECKING:
    from ..main import MaiMemoPlugin


class ListNotepadsTool(MaiMemoBaseTool):
    """查询云词本列表。"""

    def __init__(self, plugin: MaiMemoPlugin) -> None:
        super().__init__(
            plugin,
            name="maimemo_list_notepads",
            description="获取墨墨账号下的云词本列表（包括「我的收藏」与自建云词本），返回名称、ID、类型、状态和更新时间。",
            parameters={
                "type": "object",
                "properties": {
                    "limit": {
                        "type": "integer",
                        "description": "最多返回数量（1-200），默认 50",
                        "minimum": 1,
                        "maximum": 200,
                        "default": 50,
                    },
                    "offset": {
                        "type": "integer",
                        "description": "分页跳过条数（>=0），默认 0",
                        "minimum": 0,
                        "default": 0,
                    },
                },
            },
        )

    async def execute(self, limit: int = 50, offset: int = 0, **_: Any) -> str:
        safe_limit = clamp_int(limit, default=50, min_val=1, max_val=200)
        safe_offset = clamp_int(offset, default=0, min_val=0, max_val=100000)
        notepads = await self.plugin.client.list_notepads(limit=safe_limit, offset=safe_offset)
        return format_notepad_list(notepads)


class GetNotepadTool(MaiMemoBaseTool):
    """获取指定云词本的详情与词表。"""

    def __init__(self, plugin: MaiMemoPlugin) -> None:
        super().__init__(
            plugin,
            name="maimemo_get_notepad",
            description=(
                "获取指定云词本的详细内容与解析后的章节/单词列表。"
                "可传入云词本 ID（np- 开头）或云词本名称（如「我的收藏」）；都不传时默认读取配置的默认云词本或「我的收藏」。"
            ),
            parameters={
                "type": "object",
                "properties": {
                    "notepad": {
                        "type": "string",
                        "description": "可选：云词本 ID 或云词本名称；留空则使用默认云词本",
                        "default": "",
                    },
                    "max_words": {
                        "type": "integer",
                        "description": "最多展示多少个单词（10-500），默认 100",
                        "minimum": 10,
                        "maximum": 500,
                        "default": 100,
                    },
                },
            },
        )

    async def execute(self, notepad: str = "", max_words: int = 100, **_: Any) -> str:
        safe_max_words = clamp_int(max_words, default=100, min_val=10, max_val=500)
        detail = await self.plugin.client.resolve_notepad(
            notepad,
            default_notepad=self.plugin.default_notepad,
        )
        return format_notepad_detail(detail, max_words=safe_max_words)


class CreateNotepadTool(MaiMemoBaseTool):
    """创建新的云词本。"""

    is_write_tool = True

    def __init__(self, plugin: MaiMemoPlugin) -> None:
        super().__init__(
            plugin,
            name="maimemo_create_notepad",
            description=(
                "在墨墨背单词中创建一个新的云词本。可以传入初始单词列表 words 或直接传入章节/文本格式的 content。"
            ),
            parameters={
                "type": "object",
                "properties": {
                    "title": {
                        "type": "string",
                        "description": "云词本标题",
                    },
                    "brief": {
                        "type": "string",
                        "description": "云词本简介，留空默认与标题相同",
                        "default": "",
                    },
                    "words": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "可选：初始单词列表（若提供且未提供 content，会自动按章节格式组装）",
                    },
                    "chapter": {
                        "type": "string",
                        "description": "可选：配合 words 使用的章节名称，默认「默认章节」",
                        "default": "默认章节",
                    },
                    "content": {
                        "type": "string",
                        "description": "可选：直接指定云词本原始内容（以 # 开头为章节模式，否则为文本模式）",
                        "default": "",
                    },
                    "tags": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "可选：云词本标签列表，默认空列表",
                    },
                    "status": {
                        "type": "string",
                        "enum": ["UNPUBLISHED", "PUBLISHED"],
                        "description": "词本状态：UNPUBLISHED（私密，默认）或 PUBLISHED（公开）",
                        "default": "UNPUBLISHED",
                    },
                },
                "required": ["title"],
            },
        )

    async def execute(
        self,
        title: str = "",
        brief: str = "",
        words: list[str] | str | None = None,
        chapter: str = "默认章节",
        content: str = "",
        tags: list[str] | None = None,
        status: str = "UNPUBLISHED",
        **_: Any,
    ) -> str:
        final_content = (content or "").strip()
        if not final_content:
            parsed = parse_words_input(words or [])
            ch = (chapter or "默认章节").strip().lstrip("#").strip() or "默认章节"
            if parsed:
                final_content = f"#{ch}\n" + "\n".join(parsed)
            else:
                final_content = f"#{ch}\n"

        clean_status = (status or "").strip().upper() or "UNPUBLISHED"
        created = await self.plugin.client.create_notepad(
            title=title,
            brief=brief,
            content=final_content,
            tags=tags if tags is not None else [],
            status=clean_status,
        )
        return (
            f"✅ 已创建云词本【{created.get('title', title)}】\n"
            f"- ID：{created.get('id', '-')}\n"
            f"- 状态：{created.get('status', clean_status)}"
        )


class UpdateNotepadTool(MaiMemoBaseTool):
    """更新云词本的标题、简介、状态、标签或完整内容。"""

    is_write_tool = True

    def __init__(self, plugin: MaiMemoPlugin) -> None:
        super().__init__(
            plugin,
            name="maimemo_update_notepad",
            description=(
                "更新已有云词本的标题、简介、标签、公开状态或完整正文（未传入的字段会自动保留原值）。"
                "如果只是增删个别单词，建议优先使用 maimemo_add_words_to_notepad 或 maimemo_remove_words_from_notepad。"
            ),
            parameters={
                "type": "object",
                "properties": {
                    "notepad": {
                        "type": "string",
                        "description": "要更新的云词本 ID 或当前名称",
                    },
                    "title": {
                        "type": "string",
                        "description": "可选：新标题",
                    },
                    "brief": {
                        "type": "string",
                        "description": "可选：新简介",
                    },
                    "content": {
                        "type": "string",
                        "description": "可选：新的完整云词本内容（覆盖原内容）",
                    },
                    "tags": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "可选：新标签列表",
                    },
                    "status": {
                        "type": "string",
                        "enum": ["UNPUBLISHED", "PUBLISHED"],
                        "description": "可选：新状态（UNPUBLISHED 私密 / PUBLISHED 公开）",
                    },
                },
                "required": ["notepad"],
            },
        )

    async def execute(
        self,
        notepad: str = "",
        title: str | None = None,
        brief: str | None = None,
        content: str | None = None,
        tags: list[str] | None = None,
        status: str | None = None,
        **_: Any,
    ) -> str:
        existing = await self.plugin.client.resolve_notepad(
            notepad,
            default_notepad=self.plugin.default_notepad,
        )
        new_status = (
            str(status).strip().upper()
            if status is not None and str(status).strip()
            else (existing.get("status") or "UNPUBLISHED")
        )
        updated = await self.plugin.client.update_notepad(
            existing["id"],
            title=title if title is not None else (existing.get("title") or ""),
            brief=brief if brief is not None else (existing.get("brief") or ""),
            content=content if content is not None else (existing.get("content") or ""),
            tags=tags if tags is not None else (existing.get("tags") or []),
            status=new_status,
        )
        return (
            f"✅ 已更新云词本【{updated.get('title', existing.get('title'))}】\n"
            f"- ID：{updated.get('id', existing['id'])}\n"
            f"- 状态：{updated.get('status', new_status)}"
        )


class DeleteNotepadTool(MaiMemoBaseTool):
    """删除整个云词本。"""

    is_write_tool = True
    is_delete_notepad_tool = True

    def __init__(self, plugin: MaiMemoPlugin) -> None:
        super().__init__(
            plugin,
            name="maimemo_delete_notepad",
            description=(
                "⚠️ 高危不可逆操作：删除整个云词本。请仅在用户明确要求删除整个词本时调用；"
                "如果只是要删除词本里的某个单词，请使用 maimemo_remove_words_from_notepad。"
            ),
            parameters={
                "type": "object",
                "properties": {
                    "notepad": {
                        "type": "string",
                        "description": "要删除的云词本 ID（np- 开头）或准确名称",
                    },
                },
                "required": ["notepad"],
            },
        )

    async def execute(self, notepad: str = "", **_: Any) -> str:
        target = (notepad or "").strip()
        if not target:
            return "请明确提供要删除的云词本 ID 或名称。"
        existing = await self.plugin.client.resolve_notepad(target)
        if existing.get("type") == "FAVORITE":
            return "「我的收藏」是墨墨系统收藏词本，不允许直接删除整个词本；如需删词请使用 maimemo_remove_words_from_notepad。"
        await self.plugin.client.delete_notepad(existing["id"])
        return f"🗑️ 已删除云词本【{existing.get('title', target)}】（ID: {existing['id']}）。"


class AddWordsToNotepadTool(MaiMemoBaseTool):
    """往指定云词本（或默认词本/我的收藏）添加单个或多个单词。"""

    is_write_tool = True

    def __init__(self, plugin: MaiMemoPlugin) -> None:
        super().__init__(
            plugin,
            name="maimemo_add_words_to_notepad",
            description=(
                "向指定云词本（或「我的收藏」）添加单个或多个单词，自动去重并保留原有章节结构。"
                "支持可选指定 chapter 章节名；不传 notepad 时自动操作默认云词本或「我的收藏」。"
            ),
            parameters={
                "type": "object",
                "properties": {
                    "words": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "要添加的单个或多个英文单词/短语列表",
                    },
                    "notepad": {
                        "type": "string",
                        "description": "可选：目标云词本 ID 或名称；留空则使用默认云词本/我的收藏",
                        "default": "",
                    },
                    "chapter": {
                        "type": "string",
                        "description": "可选：要放入的章节名称（如 2026-12、阅读生词）；留空则追加到词本末尾",
                        "default": "",
                    },
                },
                "required": ["words"],
            },
        )

    async def execute(
        self,
        words: list[str] | str | None = None,
        notepad: str = "",
        chapter: str = "",
        **_: Any,
    ) -> str:
        return await self.plugin.add_words_to_notepad_text(
            words or [],
            notepad_target=notepad,
            chapter=chapter,
            include_id=True,
        )


class RemoveWordsFromNotepadTool(MaiMemoBaseTool):
    """从指定云词本（词库）中删除单个或多个单词。"""

    is_write_tool = True

    def __init__(self, plugin: MaiMemoPlugin) -> None:
        super().__init__(
            plugin,
            name="maimemo_remove_words_from_notepad",
            description=(
                "从指定云词本（或默认词本/我的收藏）中删除单个或多个单词，保留原有章节与其他词条。"
                "注意：墨墨官方开放 API 仅支持从云词本删词，不支持直接从系统学习规划记录中彻底抹除单词。"
            ),
            parameters={
                "type": "object",
                "properties": {
                    "words": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "要从词本中删除的单个或多个英文单词列表",
                    },
                    "notepad": {
                        "type": "string",
                        "description": "可选：目标云词本 ID 或名称；留空则使用默认云词本/我的收藏",
                        "default": "",
                    },
                },
                "required": ["words"],
            },
        )

    async def execute(
        self,
        words: list[str] | str | None = None,
        notepad: str = "",
        **_: Any,
    ) -> str:
        return await self.plugin.remove_words_from_notepad_text(
            words or [],
            notepad_target=notepad,
            include_id=True,
        )
