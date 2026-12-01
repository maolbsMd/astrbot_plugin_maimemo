"""学习进度与复习规划工具组（study）。"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ..client import parse_words_input
from ..formatters import (
    format_study_progress,
    format_study_records,
    format_today_items,
)
from .base import MaiMemoBaseTool, clamp_int

if TYPE_CHECKING:
    from ..main import MaiMemoPlugin


class GetStudyProgressTool(MaiMemoBaseTool):
    """获取今日学习进度。"""

    def __init__(self, plugin: MaiMemoPlugin) -> None:
        super().__init__(
            plugin,
            name="maimemo_get_study_progress",
            description=(
                "获取墨墨背单词今日学习进度，包括已完成单词数、今日应完成总数、剩余数和今日学习时长。"
                "注意：墨墨学习数据接口处于公测阶段，需在 App 开启自动同步且当日打开过 App 初始化队列。"
            ),
            parameters={
                "type": "object",
                "properties": {},
            },
        )

    async def execute(self, **_: Any) -> str:
        progress = await self.plugin.client.get_study_progress()
        return format_study_progress(progress)


class GetTodayWordsTool(MaiMemoBaseTool):
    """获取今日学习/复习单词列表。"""

    def __init__(self, plugin: MaiMemoPlugin) -> None:
        super().__init__(
            plugin,
            name="maimemo_get_today_words",
            description=(
                "获取墨墨背单词今日学习单词列表，可按是否已完成、是否新学单词筛选，"
                "也可以传入特定单词列表检查它们是否在今日学习队列中。"
            ),
            parameters={
                "type": "object",
                "properties": {
                    "is_finished": {
                        "type": "boolean",
                        "description": "可选：true 仅看已完成，false 仅看未完成；不传则不限",
                    },
                    "is_new": {
                        "type": "boolean",
                        "description": "可选：true 仅看今日新学词，false 仅看今日复习词；不传则不限",
                    },
                    "spellings": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "可选：仅查询指定英文单词是否在今日队列中（传入此项会忽略 is_finished/is_new）",
                    },
                    "limit": {
                        "type": "integer",
                        "description": "最多返回条数（1-1000），默认 50",
                        "minimum": 1,
                        "maximum": 1000,
                        "default": 50,
                    },
                },
            },
        )

    async def execute(
        self,
        is_finished: bool | None = None,
        is_new: bool | None = None,
        spellings: list[str] | str | None = None,
        limit: int = 50,
        **_: Any,
    ) -> str:
        safe_limit = clamp_int(limit, default=50, min_val=1, max_val=1000)
        spelling_list = parse_words_input(spellings) if spellings else None
        items = await self.plugin.client.get_today_items(
            is_finished=is_finished,
            is_new=is_new,
            spellings=spelling_list,
            limit=safe_limit,
        )
        return format_today_items(items, max_show=min(safe_limit, 200))


class QueryStudyRecordsTool(MaiMemoBaseTool):
    """查询学习记录、规划总量、未来复习排期或顽固词。"""

    def __init__(self, plugin: MaiMemoPlugin) -> None:
        super().__init__(
            plugin,
            name="maimemo_query_study_records",
            description=(
                "查询墨墨学习记录与规划统计。支持多种场景："
                "1) 查规划总词数（as_count=true）；"
                "2) 查顽固词（tag='STICKING'）；"
                "3) 查指定单词的学习次数/上次反馈/下次复习日期（传 spellings）；"
                "4) 查某日期或时间段内计划复习的单词或数量（传 next_study_date_start / next_study_date_end，支持 YYYY-MM-DD、today、tomorrow）。"
            ),
            parameters={
                "type": "object",
                "properties": {
                    "spellings": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "可选：按英文单词拼写列表查询（最多 1000 个，传入时忽略日期和 tag 条件）",
                    },
                    "tag": {
                        "type": "string",
                        "enum": ["STICKING"],
                        "description": "可选：按学习标签筛选，目前墨墨官方支持 'STICKING'（顽固词）",
                    },
                    "next_study_date_start": {
                        "type": "string",
                        "description": "可选：下次学习日期下限（含），支持 YYYY-MM-DD、today、tomorrow 或北京时区 ISO 时间",
                    },
                    "next_study_date_end": {
                        "type": "string",
                        "description": "可选：下次学习日期上限（含），支持 YYYY-MM-DD、today、tomorrow 或北京时区 ISO 时间",
                    },
                    "as_count": {
                        "type": "boolean",
                        "description": "是否仅统计符合条件的总数量而不返回明细列表，默认 false",
                        "default": False,
                    },
                    "limit": {
                        "type": "integer",
                        "description": "最多返回条数（1-1000），默认 50",
                        "minimum": 1,
                        "maximum": 1000,
                        "default": 50,
                    },
                },
            },
        )

    async def execute(
        self,
        spellings: list[str] | str | None = None,
        tag: str | None = None,
        next_study_date_start: str | None = None,
        next_study_date_end: str | None = None,
        as_count: bool = False,
        limit: int = 50,
        **_: Any,
    ) -> str:
        safe_limit = clamp_int(limit, default=50, min_val=1, max_val=1000)
        spelling_list = parse_words_input(spellings) if spellings else None
        result = await self.plugin.client.query_study_records(
            next_study_date_start=next_study_date_start,
            next_study_date_end=next_study_date_end,
            spellings=spelling_list,
            tags=tag,
            as_count=bool(as_count),
            limit=safe_limit,
        )
        return format_study_records(
            result,
            as_count=bool(as_count),
            max_show=min(safe_limit, 200),
        )


class AddWordsToStudyTool(MaiMemoBaseTool):
    """添加单个或多个单词进入墨墨学习规划 / 今日复习。"""

    is_write_tool = True

    def __init__(self, plugin: MaiMemoPlugin) -> None:
        super().__init__(
            plugin,
            name="maimemo_add_words_to_study",
            description=(
                "将单个或多个英文单词加入墨墨学习规划。"
                "当 advance=true（默认）时，会一并提前到今日马上学习/复习（无账号等级限制）；"
                "当 advance=false 时，仅加入学习规划待后续排期。"
                "工具会自动将英文拼写解析为 voc_id 并报告未收录词和实际新增数。"
            ),
            parameters={
                "type": "object",
                "properties": {
                    "words": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "要加入的单个或多个英文单词/短语列表（如 ['abandon', 'ubiquitous']）",
                    },
                    "advance": {
                        "type": "boolean",
                        "description": "是否一并提前到今日马上学习/复习（无等级限制）。不传时跟随插件默认配置（默认 true）",
                    },
                },
                "required": ["words"],
            },
        )

    async def execute(
        self,
        words: list[str] | str | None = None,
        advance: bool | None = None,
        **_: Any,
    ) -> str:
        return await self.plugin.add_words_to_study_text(
            words or [],
            advance=advance,
            empty_hint="请至少提供一个要加入学习规划的英文单词。",
        )


class AdvanceWordsReviewTool(MaiMemoBaseTool):
    """将已加入规划的单个或多个单词提前到当下复习。"""

    is_write_tool = True

    def __init__(self, plugin: MaiMemoPlugin) -> None:
        super().__init__(
            plugin,
            name="maimemo_advance_words_review",
            description=(
                "将已经加入墨墨学习规划的单个或多个单词提前到当下（今日）马上复习。"
                "注意：此接口需要墨墨账号达到 10 级解锁提前复习功能；若单词尚未加入规划，请改用 maimemo_add_words_to_study（advance=true 无等级限制）。"
            ),
            parameters={
                "type": "object",
                "properties": {
                    "words": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "要提前复习的单个或多个英文单词列表",
                    },
                },
                "required": ["words"],
            },
        )

    async def execute(self, words: list[str] | str | None = None, **_: Any) -> str:
        return await self.plugin.advance_words_review_text(
            words or [],
            empty_hint="请至少提供一个要提前复习的英文单词。",
        )
