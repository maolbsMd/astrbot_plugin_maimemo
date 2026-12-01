"""墨墨背单词助手（astrbot_plugin_maimemo）。

对接墨墨开放 API（https://open.maimemo.com/open/api/v1/memo），
提供 6 大 LLM 工具组（26 个细粒度读写工具）与完整中文/英文双语指令组及高频快捷指令。
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Awaitable, Callable
from typing import Any

from astrbot.api import AstrBotConfig
from astrbot.api import logger as _api_logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star

# AstrBot v4.29 尚未在 astrbot.api 中导出 GreedyStr，这是唯一必需的 core 兼容导入
from astrbot.core.star.filter.command import GreedyStr

from .client import MaiMemoAPIError, MaiMemoClient, parse_words_input
from .formatters import (
    format_interpretations,
    format_notepad_add_result,
    format_notepad_detail,
    format_notepad_list,
    format_notepad_remove_result,
    format_notes,
    format_phrases,
    format_study_progress,
    format_study_records,
    format_today_items,
    format_word_detail,
)
from .tools import TOOL_GROUP_CLASSES, build_tool_groups

_PIPE_RE = re.compile(r"[|｜]")
_WHITESPACE_RE = re.compile(r"\s")
_NOTEPAD_ARG_RE = re.compile(r"(?:^|\s)@([^\s#]+)")
_CHAPTER_ARG_RE = re.compile(r"(?:^|\s)#([^\s@]+)")
_ISO_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
_DATE_KEYWORDS = frozenset(
    {"today", "tomorrow", "yesterday", "今天", "明天", "昨天", "今日", "明日", "昨日"}
)


def _split_pipes(text: str) -> list[str]:
    """按英文 | 或中文 ｜ 切分参数段并去除首尾空白。"""
    return [seg.strip() for seg in _PIPE_RE.split(text or "")]


def _parse_notepad_word_args(raw: str) -> tuple[list[str], str, str]:
    """解析词本增删词指令参数：支持可选 @词本名 和 #章节名。

    示例：
    - 'abandon apple' -> (['abandon', 'apple'], '', '')
    - 'abandon apple @我的收藏' -> (['abandon', 'apple'], '我的收藏', '')
    - 'give up, abandon @生词本 #Unit1' -> (['give up', 'abandon'], '生词本', 'Unit1')
    """
    text = (raw or "").strip()
    if not text:
        return [], "", ""

    notepad = ""
    chapter = ""

    # 提取 @词本名（支持末尾或中间，以空格或 # 结束）
    np_match = _NOTEPAD_ARG_RE.search(text)
    if np_match:
        notepad = np_match.group(1).strip()
        text = text[: np_match.start()] + " " + text[np_match.end() :]

    ch_match = _CHAPTER_ARG_RE.search(text)
    if ch_match:
        chapter = ch_match.group(1).strip()
        text = text[: ch_match.start()] + " " + text[ch_match.end() :]

    words = parse_words_input(text.strip())
    return words, notepad, chapter


def _parse_word_and_body(raw: str) -> tuple[str, str, str]:
    """解析 '<单词> <正文> [| 附加项]' 或 '<单词> | <正文> [| 附加项]'。"""
    text = (raw or "").strip()
    if not text:
        return "", "", ""
    parts = _split_pipes(text)
    if len(parts) >= 3:
        return parts[0], parts[1], parts[2]
    if len(parts) == 2:
        first, second = parts[0], parts[1]
        if _WHITESPACE_RE.search(first):
            word, body = first.split(None, 1)
            return word.strip(), body.strip(), second
        return first, second, ""
    # 无管道符：按第一个空白拆出单词和正文
    if not _WHITESPACE_RE.search(text):
        return text, "", ""
    word, body = text.split(None, 1)
    return word.strip(), body.strip(), ""


def _parse_phrase_args(raw: str) -> tuple[str, str, str, str]:
    """解析例句参数，返回 (target_word_or_id, en_phrase, zh_interp, origin)。

    支持：
    - '<单词或ID> <英文例句> | <中文翻译> [| 来源]'
    - '<单词或ID> | <英文例句> | <中文翻译> [| 来源]'
    """
    text = (raw or "").strip()
    if not text:
        return "", "", "", "自建"
    parts = _split_pipes(text)
    if len(parts) >= 4:
        return parts[0], parts[1], parts[2], parts[3] or "自建"
    if len(parts) == 3:
        # 若第一段包含空白，判定为 '<单词> <英文例句> | <中文翻译> | <来源>'
        if _WHITESPACE_RE.search(parts[0]):
            target, en = parts[0].split(None, 1)
            return target.strip(), en.strip(), parts[1], parts[2] or "自建"
        # 否则判定为 '<单词或ID> | <英文例句> | <中文翻译>'
        return parts[0], parts[1], parts[2], "自建"
    if len(parts) == 2:
        if not _WHITESPACE_RE.search(parts[0]):
            return parts[0], "", parts[1], "自建"
        target, en = parts[0].split(None, 1)
        return target.strip(), en.strip(), parts[1], "自建"
    return text, "", "", "自建"


class MaiMemoPlugin(Star):
    """墨墨背单词助手插件。

    使用 `/墨墨` 或 `/mm` 查看全部子指令，也可直接使用 `/添加单词`、`/删除单词`、`/今日进度`、`/今日单词`、`/查词`、`/提前复习` 等快捷指令，
    或在日常对话中直接让 AI 调用墨墨工具组完成查词、加复习、管云词本、写助记/例句/释义。
    """

    def __init__(
        self,
        context: Context,
        config: AstrBotConfig | dict[str, Any] | None = None,
    ) -> None:
        super().__init__(context, config)
        if not hasattr(self, "logger"):
            self.logger = _api_logger
        self.config: AstrBotConfig | dict[str, Any] = config if config is not None else {}

        api_token = str(self.config.get("api_token") or "")
        raw_timeout = self.config.get("request_timeout")
        try:
            timeout = (
                int(raw_timeout)
                if raw_timeout is not None and not isinstance(raw_timeout, bool)
                else 15
            )
        except (TypeError, ValueError):
            timeout = 15

        self.default_notepad = str(self.config.get("default_notepad") or "").strip()
        self.default_advance_on_add = bool(self.config.get("default_advance_on_add", True))
        self.allow_write = bool(self.config.get("allow_write", True))
        self.allow_delete_notepad = bool(self.config.get("allow_delete_notepad", True))
        self.private_only = bool(self.config.get("private_only", False))
        raw_users = self.config.get("allowed_users") or []
        if isinstance(raw_users, str):
            raw_users = [raw_users]
        self.allowed_users = {str(u).strip() for u in raw_users if str(u).strip()}

        self.client = MaiMemoClient(token=api_token, timeout=timeout)
        self._registered_tool_names: list[str] = []
        self._register_tool_groups()

    def _remove_llm_tool(self, name: str) -> None:
        """从运行时工具管理器中移除单个 LLM 工具（不写入全局禁用配置）。"""
        get_mgr = getattr(self.context, "get_llm_tool_manager", None)
        if callable(get_mgr):
            mgr = get_mgr()
            if mgr is not None and hasattr(mgr, "remove_func"):
                mgr.remove_func(name)
                return
        unregister = getattr(self.context, "unregister_llm_tool", None)
        if callable(unregister):
            unregister(name)

    def _register_tool_groups(self) -> None:
        tool_groups_cfg = self.config.get("tool_groups")
        if not isinstance(tool_groups_cfg, dict):
            tool_groups_cfg = {}

        groups = build_tool_groups(self)
        enabled_tools = []
        disabled_names: list[str] = []
        for group_name, tools in groups.items():
            enabled = bool(tool_groups_cfg.get(group_name, True))
            if enabled:
                enabled_tools.extend(tools)
            else:
                disabled_names.extend(tool.name for tool in tools)

        if enabled_tools:
            self.context.add_llm_tools(*enabled_tools)
        for name in disabled_names:
            self._remove_llm_tool(name)

        self._registered_tool_names = [tool.name for tool in enabled_tools]

    async def initialize(self) -> None:
        """插件初始化完成后输出加载状态日志。"""
        if self.client.has_token:
            self.logger.info(
                "墨墨背单词助手已就绪，已注册 %d 个 LLM 工具（已配置 Token）",
                len(self._registered_tool_names),
            )
        else:
            self.logger.warning(
                "墨墨背单词助手已加载，已注册 %d 个 LLM 工具，但尚未配置 api_token，请在插件配置中填写后使用。",
                len(self._registered_tool_names),
            )

    async def terminate(self) -> None:
        """插件卸载或重载时释放 HTTP 会话并注销工具。"""
        for name in self._registered_tool_names:
            try:
                self._remove_llm_tool(name)
            except Exception as exc:
                self.logger.debug("注销 LLM 工具 %s 失败: %s", name, exc)
        self._registered_tool_names.clear()
        await self.client.close()
        self.logger.info("墨墨背单词助手已卸载并关闭连接。")

    # ==================== 权限校验 ====================

    def check_access(
        self,
        event: AstrMessageEvent | None,
        *,
        require_write: bool = False,
        require_delete_notepad: bool = False,
    ) -> tuple[bool, str]:
        if event is not None:
            group_id = ""
            try:
                group_id = str(event.get_group_id() or "")
            except Exception:
                group_id = ""
            if self.private_only and group_id:
                return False, "当前墨墨插件已开启「仅限私聊使用」，请在私聊中操作。"

            if self.allowed_users:
                try:
                    sender_id = str(event.get_sender_id() or "")
                    is_admin = bool(event.is_admin())
                except Exception:
                    sender_id = ""
                    is_admin = False
                if sender_id not in self.allowed_users and not is_admin:
                    return False, "你不在当前墨墨单词助手的允许使用名单中。"

        if require_write and not self.allow_write:
            return False, "墨墨插件当前处于只读模式（allow_write=false），已拒绝写入/删除操作。"

        if require_delete_notepad and not self.allow_delete_notepad:
            return (
                False,
                "墨墨插件当前未开启删除整个云词本权限（allow_delete_notepad=false）。"
                "如果只是想删除词本里的某个单词，请使用删词功能。",
            )

        return True, ""

    # ==================== 共享业务执行方法（指令与 LLM 工具共用） ====================

    async def lookup_word_detail(
        self,
        word_text: str,
        *,
        include_details: bool = True,
        empty_hint: str = "请提供要查询的英文单词。",
    ) -> str:
        """查询单词基础词条信息及可选的学习记录、自建释义/助记/例句。"""
        word = (word_text or "").strip()
        if not word:
            return empty_hint
        voc = await self.client.get_vocabulary(word)
        if not voc:
            return f"在墨墨词库中未找到单词「{word}」，请检查拼写是否正确。"
        if not include_details:
            return format_word_detail(voc, include_details=False)

        voc_id = voc["id"]
        interps_res, notes_res, phrases_res, study_res = await asyncio.gather(
            self.client.list_interpretations(voc_id),
            self.client.list_notes(voc_id),
            self.client.list_phrases(voc_id),
            self.client.query_study_records(voc_ids=[voc_id], limit=1),
            return_exceptions=True,
        )
        return format_word_detail(
            voc,
            study_res=study_res,
            interps_res=interps_res,
            notes_res=notes_res,
            phrases_res=phrases_res,
            include_details=True,
        )

    async def add_words_to_study_text(
        self,
        raw_words: str | list[str],
        *,
        advance: bool | None = None,
        empty_hint: str = "请至少提供一个要加入学习规划的英文单词。",
    ) -> str:
        """将单个或多个单词加入学习规划（可选提前到今日复习）并格式化结果。"""
        words = parse_words_input(raw_words)
        if not words:
            return empty_hint
        do_advance = self.default_advance_on_add if advance is None else bool(advance)
        found, not_found = await self.client.resolve_words(words)
        if not found:
            return f"以下单词均未在墨墨词库中收录，无法添加：{', '.join(not_found)}"
        added_count = await self.client.add_study_words(
            [item["id"] for item in found],
            advance=do_advance,
        )
        mode = "学习规划并提前至今日复习" if do_advance else "学习规划（等待后续排期）"
        lines = [
            f"✅ 已提交 {len(found)} 个单词到墨墨{mode}",
            f"- 实际新增：{added_count} 词（若低于提交数，通常因为部分词已在规划中或已达单词上限）",
            f"- 提交词汇：{', '.join(item['spelling'] for item in found)}",
        ]
        if not_found:
            lines.append(f"- 未收录跳过：{', '.join(not_found)}")
        return "\n".join(lines)

    async def advance_words_review_text(
        self,
        raw_words: str | list[str],
        *,
        empty_hint: str = "请至少提供一个要提前复习的英文单词。",
    ) -> str:
        """将已规划的单个或多个单词提前到当下复习并格式化结果。"""
        words = parse_words_input(raw_words)
        if not words:
            return empty_hint
        found, not_found = await self.client.resolve_words(words)
        if not found:
            return f"以下单词均未在墨墨词库中收录：{', '.join(not_found)}"
        advanced_count = await self.client.advance_study([item["id"] for item in found])
        lines = [
            f"⏩ 已请求将 {len(found)} 个单词提前到当下复习",
            f"- 成功提前：{advanced_count} 词（需单词已在规划中且账号满 10 级）",
            f"- 目标词汇：{', '.join(item['spelling'] for item in found)}",
        ]
        if not_found:
            lines.append(f"- 未收录跳过：{', '.join(not_found)}")
        return "\n".join(lines)

    async def add_words_to_notepad_text(
        self,
        raw_words: str | list[str],
        *,
        notepad_target: str = "",
        chapter: str = "",
        include_id: bool = False,
        empty_hint: str = "请至少提供一个要添加的单词。",
    ) -> str:
        """向云词本添加单词并格式化结果。"""
        words = parse_words_input(raw_words)
        if not words:
            return empty_hint
        res = await self.client.add_words_to_notepad(
            words,
            notepad_target=notepad_target,
            default_notepad=self.default_notepad,
            chapter=chapter,
        )
        return format_notepad_add_result(res, include_id=include_id)

    async def remove_words_from_notepad_text(
        self,
        raw_words: str | list[str],
        *,
        notepad_target: str = "",
        include_id: bool = False,
        empty_hint: str = "请至少提供一个要删除的单词。",
    ) -> str:
        """从云词本删除单词并格式化结果。"""
        words = parse_words_input(raw_words)
        if not words:
            return empty_hint
        res = await self.client.remove_words_from_notepad(
            words,
            notepad_target=notepad_target,
            default_notepad=self.default_notepad,
        )
        return format_notepad_remove_result(res, include_id=include_id)

    # ==================== 指令内部执行辅助 ====================

    async def _run_lookup(self, word_text: str) -> str:
        return await self.lookup_word_detail(
            word_text,
            include_details=True,
            empty_hint="用法：/查词 <英文单词> 或 /墨墨 查词 <英文单词>",
        )

    async def _run_add_study(self, raw_words: str, *, advance: bool) -> str:
        return await self.add_words_to_study_text(
            raw_words,
            advance=advance,
            empty_hint="请提供要添加的单词，例如：/添加单词 abandon apple",
        )

    async def _run_advance_review(self, raw_words: str) -> str:
        return await self.advance_words_review_text(
            raw_words,
            empty_hint="请提供要提前复习的单词，例如：/提前复习 abandon apple",
        )

    async def _run_today(self, raw_args: str) -> str:
        tokens = (raw_args or "").strip().split()
        is_finished: bool | None = None
        is_new: bool | None = None
        limit = 50
        for tok in tokens:
            low = tok.lower()
            if low in ("todo", "unfinished", "未完成", "待学"):
                is_finished = False
            elif low in ("done", "finished", "已完成"):
                is_finished = True
            elif low in ("new", "新词", "新学"):
                is_new = True
            elif low in ("review", "old", "复习"):
                is_new = False
            elif low in ("all", "全部"):
                pass
            elif tok.isdigit():
                limit = max(1, min(200, int(tok)))

        items = await self.client.get_today_items(
            is_finished=is_finished,
            is_new=is_new,
            limit=limit,
        )
        return format_today_items(items, max_show=limit)

    async def _run_notepad_add(self, raw_args: str) -> str:
        words, target, chapter = _parse_notepad_word_args(raw_args)
        return await self.add_words_to_notepad_text(
            words,
            notepad_target=target,
            chapter=chapter,
            include_id=False,
            empty_hint="用法：/墨墨 词本 加词 <单词1> [单词2...] [@词本名或ID] [#章节名]",
        )

    async def _run_notepad_remove(self, raw_args: str) -> str:
        words, target, _ = _parse_notepad_word_args(raw_args)
        return await self.remove_words_from_notepad_text(
            words,
            notepad_target=target,
            include_id=False,
            empty_hint="用法：/删除单词 <单词1> [单词2...] [@词本名或ID]",
        )

    async def _get_progress_text(self) -> str:
        return format_study_progress(await self.client.get_study_progress())

    async def _safe_execute(
        self,
        event: AstrMessageEvent,
        coro_fn: Callable[[], Awaitable[str]],
        *,
        require_write: bool = False,
        require_delete_notepad: bool = False,
    ) -> str:
        ok, reason = self.check_access(
            event,
            require_write=require_write,
            require_delete_notepad=require_delete_notepad,
        )
        if not ok:
            return reason
        try:
            return await coro_fn()
        except MaiMemoAPIError as exc:
            return f"❌ 墨墨 API 调用失败：{exc}"
        except Exception as exc:
            self.logger.error("指令执行异常: %s", exc, exc_info=True)
            return f"❌ 执行出错：{exc}"

    def _build_help_text(self) -> str:
        tool_groups_cfg = self.config.get("tool_groups")
        if not isinstance(tool_groups_cfg, dict):
            tool_groups_cfg = {}
        enabled_groups = [
            f"{k}({len(v)}个)"
            for k, v in TOOL_GROUP_CLASSES.items()
            if bool(tool_groups_cfg.get(k, True))
        ]
        return "\n".join(
            [
                "📚 墨墨背单词助手（支持 /墨墨、/mm、/maimemo 前缀）",
                "",
                "【快捷指令】",
                "• /添加单词 <单词...> — 加入学习规划并提前到今日复习",
                "• /删除单词 <单词...> [@词本名] — 从默认/指定云词本删除单词",
                "• /提前复习 <单词...> — 将已规划单词提前到当下复习",
                "• /今日进度 — 查看今日背词进度与学习时长",
                "• /今日单词 [all|todo|done|new|review] [数量] — 查看今日学习单词",
                "• /查词 <单词> — 查询词库收录、学习记录与自建释义/助记/例句",
                "",
                "【主指令组 /墨墨（或 /mm）】",
                "• /mm 进度 | 今日 | 顽固词 [数量] | 记录 <count|日期|单词>",
                "• /mm 添加单词 <单词...>（加入今日复习） | /mm 规划单词 <单词...>（仅加入规划）",
                "• /mm 提前复习 <单词...> | /mm 查词 <单词>",
                "• /mm 词本 列表 | 查看 [词本] | 新建 <标题|简介|单词> | 更新 | 加词 | 删词 | 删除",
                "• /mm 助记 查看 <词> | 添加 <词 内容|类型> | 更新 <ID 内容|类型> | 删除 <ID>",
                "• /mm 例句 查看 <词> | 添加 <词 英文|译文|来源> | 更新 <ID 英文|译文|来源> | 删除 <ID>",
                "• /mm 释义 查看 <词> | 添加 <词 释义> | 更新 <ID 释义> | 删除 <ID>",
                "",
                f"【已启用 LLM 工具组（共 {len(self._registered_tool_names)} 个工具）】",
                "• " + (", ".join(enabled_groups) if enabled_groups else "无"),
                "可直接用自然语言对机器人说，例如：「把 ubiquitous 和 ephemeral 加入今天复习，并写个助记和例句」。",
            ]
        )

    # ==================== 顶层高频快捷指令 ====================

    @filter.command("添加单词", alias={"加词"})
    async def shortcut_add_word(self, event: AstrMessageEvent, words: GreedyStr):
        """添加单个或多个单词进入墨墨学习规划并提前到今日复习"""
        msg = await self._safe_execute(
            event,
            lambda: self._run_add_study(words, advance=self.default_advance_on_add),
            require_write=True,
        )
        yield event.plain_result(msg)

    @filter.command("删除单词", alias={"删词"})
    async def shortcut_remove_word(self, event: AstrMessageEvent, args: GreedyStr):
        """从默认云词本（或 @指定词本）中删除单个或多个单词"""
        msg = await self._safe_execute(
            event,
            lambda: self._run_notepad_remove(args),
            require_write=True,
        )
        yield event.plain_result(msg)

    @filter.command("提前复习")
    async def shortcut_advance_review(self, event: AstrMessageEvent, words: GreedyStr):
        """将已规划的单个或多个单词提前到今日马上复习"""
        msg = await self._safe_execute(
            event,
            lambda: self._run_advance_review(words),
            require_write=True,
        )
        yield event.plain_result(msg)

    @filter.command("今日进度", alias={"背词进度"})
    async def shortcut_progress(self, event: AstrMessageEvent):
        """查看墨墨今日学习进度"""
        msg = await self._safe_execute(event, self._get_progress_text)
        yield event.plain_result(msg)

    @filter.command("今日单词")
    async def shortcut_today(self, event: AstrMessageEvent, args: GreedyStr):
        """查看墨墨今日学习单词列表（支持 todo/done/new/review）"""
        msg = await self._safe_execute(
            event,
            lambda: self._run_today(args),
        )
        yield event.plain_result(msg)

    @filter.command("查词")
    async def shortcut_lookup(self, event: AstrMessageEvent, word: GreedyStr):
        """查询单词在墨墨中的收录、学习记录与自建内容"""
        msg = await self._safe_execute(
            event,
            lambda: self._run_lookup(word),
        )
        yield event.plain_result(msg)

    # ==================== 主指令组：/墨墨 (/mm /maimemo) ====================

    @filter.command_group("墨墨", alias={"mm", "maimemo"})
    def maimemo(self):
        """墨墨背单词助手指令组"""
        pass

    @maimemo.command("帮助", alias={"help"})
    async def cmd_help(self, event: AstrMessageEvent):
        """查看墨墨背单词助手完整使用说明"""
        ok, reason = self.check_access(event)
        yield event.plain_result(self._build_help_text() if ok else reason)

    @maimemo.command("查词", alias={"voc", "lookup"})
    async def cmd_lookup(self, event: AstrMessageEvent, word: GreedyStr):
        """查询单词收录状态、学习记录与自建释义/助记/例句"""
        msg = await self._safe_execute(event, lambda: self._run_lookup(word))
        yield event.plain_result(msg)

    @maimemo.command("进度", alias={"progress", "今日进度"})
    async def cmd_progress(self, event: AstrMessageEvent):
        """查看墨墨今日学习进度与时长"""
        msg = await self._safe_execute(event, self._get_progress_text)
        yield event.plain_result(msg)

    @maimemo.command("今日", alias={"today", "今日单词"})
    async def cmd_today(self, event: AstrMessageEvent, args: GreedyStr):
        """查看今日学习单词（可选参数：todo|done|new|review|all 和数量）"""
        msg = await self._safe_execute(event, lambda: self._run_today(args))
        yield event.plain_result(msg)

    @maimemo.command("顽固词", alias={"sticking", "hard"})
    async def cmd_sticking(self, event: AstrMessageEvent, args: GreedyStr):
        """查询墨墨顽固词列表（可选数量，默认 30）"""

        async def _action() -> str:
            text = (args or "").strip()
            limit = int(text) if text.isdigit() else 30
            limit = max(1, min(200, limit))
            res = await self.client.query_study_records(tags="STICKING", limit=limit)
            return format_study_records(res, max_show=limit)

        msg = await self._safe_execute(event, _action)
        yield event.plain_result(msg)

    @maimemo.command("记录", alias={"records", "学习记录"})
    async def cmd_records(self, event: AstrMessageEvent, args: GreedyStr):
        """查询学习记录（count 查规划总数 / YYYY-MM-DD 查排期 / 英文单词查明细）"""

        async def _action() -> str:
            text = (args or "").strip()
            if not text:
                res = await self.client.query_study_records(limit=20)
                return format_study_records(res, max_show=20)
            low = text.lower()
            if low in ("count", "总数", "统计"):
                res = await self.client.query_study_records(as_count=True)
                return format_study_records(res, as_count=True)
            if _ISO_DATE_RE.fullmatch(text) or low in _DATE_KEYWORDS:
                res = await self.client.query_study_records(next_study_date_end=text, limit=50)
                return format_study_records(res, max_show=50)
            words = parse_words_input(text)
            res = await self.client.query_study_records(spellings=words, limit=50)
            return format_study_records(res, max_show=50)

        msg = await self._safe_execute(event, _action)
        yield event.plain_result(msg)

    @maimemo.command("添加单词", alias={"add", "加词"})
    async def cmd_add_study(self, event: AstrMessageEvent, words: GreedyStr):
        """添加单个或多个单词到学习规划并加入今日复习"""
        msg = await self._safe_execute(
            event,
            lambda: self._run_add_study(words, advance=self.default_advance_on_add),
            require_write=True,
        )
        yield event.plain_result(msg)

    @maimemo.command("规划单词", alias={"plan"})
    async def cmd_plan_study(self, event: AstrMessageEvent, words: GreedyStr):
        """仅将单词加入学习规划（不提前到今日复习）"""
        msg = await self._safe_execute(
            event,
            lambda: self._run_add_study(words, advance=False),
            require_write=True,
        )
        yield event.plain_result(msg)

    @maimemo.command("提前复习", alias={"advance", "复习"})
    async def cmd_advance(self, event: AstrMessageEvent, words: GreedyStr):
        """将已规划的单个或多个单词提前到当下复习（需 10 级）"""
        msg = await self._safe_execute(
            event,
            lambda: self._run_advance_review(words),
            require_write=True,
        )
        yield event.plain_result(msg)

    # ==================== 子指令组：云词本 (/mm 词本 | /mm notepad | /mm np) ====================

    @maimemo.group("词本", alias={"notepad", "np"})
    def maimemo_notepad(self):
        """云词本管理指令组"""
        pass

    @maimemo_notepad.command("列表", alias={"list", "ls"})
    async def cmd_notepad_list(self, event: AstrMessageEvent):
        """查看所有云词本"""

        async def _action() -> str:
            return format_notepad_list(await self.client.list_notepads(limit=50, offset=0))

        msg = await self._safe_execute(event, _action)
        yield event.plain_result(msg)

    @maimemo_notepad.command("查看", alias={"get", "show"})
    async def cmd_notepad_get(self, event: AstrMessageEvent, target: GreedyStr):
        """查看云词本详情与词表（留空默认查看「我的收藏」或默认词本）"""

        async def _action() -> str:
            detail = await self.client.resolve_notepad(
                target,
                default_notepad=self.default_notepad,
            )
            return format_notepad_detail(detail)

        msg = await self._safe_execute(event, _action)
        yield event.plain_result(msg)

    @maimemo_notepad.command("新建", alias={"create", "new"})
    async def cmd_notepad_create(self, event: AstrMessageEvent, args: GreedyStr):
        """新建云词本，格式：<标题> [| 简介] [| 初始单词1 单词2...]"""

        async def _action() -> str:
            parts = _split_pipes(args)
            title = parts[0] if parts else ""
            if not title:
                return "用法：/墨墨 词本 新建 <标题> [| 简介] [| 初始单词1 单词2...]"
            brief = parts[1] if len(parts) >= 2 and parts[1] else title
            init_words = parse_words_input(parts[2]) if len(parts) >= 3 and parts[2] else []
            content = "#默认章节\n" + "\n".join(init_words) if init_words else "#默认章节\n"
            created = await self.client.create_notepad(
                title=title,
                brief=brief,
                content=content,
                tags=[],
                status="UNPUBLISHED",
            )
            return (
                f"✅ 已创建云词本【{created.get('title', title)}】\n"
                f"- ID：{created.get('id', '-')}\n"
                f"- 初始词数：{len(init_words)}"
            )

        msg = await self._safe_execute(event, _action, require_write=True)
        yield event.plain_result(msg)

    @maimemo_notepad.command("更新", alias={"update", "edit"})
    async def cmd_notepad_update(self, event: AstrMessageEvent, args: GreedyStr):
        """更新云词本标题/简介/状态，格式：<词本名或ID> | <新标题> [| 新简介] [| PUBLISHED/UNPUBLISHED]"""

        async def _action() -> str:
            parts = _split_pipes(args)
            if len(parts) < 2 or not parts[0] or not parts[1]:
                return "用法：/墨墨 词本 更新 <词本名或ID> | <新标题> [| 新简介] [| PUBLISHED/UNPUBLISHED]"
            target, new_title = parts[0], parts[1]
            new_brief = parts[2] if len(parts) >= 3 and parts[2] else None
            new_status = parts[3].upper() if len(parts) >= 4 and parts[3] else None

            existing = await self.client.resolve_notepad(
                target,
                default_notepad=self.default_notepad,
            )
            updated = await self.client.update_notepad(
                existing["id"],
                title=new_title,
                brief=new_brief if new_brief is not None else (existing.get("brief") or ""),
                content=existing.get("content") or "",
                tags=existing.get("tags") or [],
                status=(
                    new_status
                    if new_status in ("PUBLISHED", "UNPUBLISHED")
                    else (existing.get("status") or "UNPUBLISHED")
                ),
            )
            return f"✅ 已更新云词本【{updated.get('title', new_title)}】（ID: {existing['id']}）"

        msg = await self._safe_execute(event, _action, require_write=True)
        yield event.plain_result(msg)

    @maimemo_notepad.command("加词", alias={"add"})
    async def cmd_notepad_add(self, event: AstrMessageEvent, args: GreedyStr):
        """往云词本添加单词，格式：<单词...> [@词本名或ID] [#章节名]"""
        msg = await self._safe_execute(
            event,
            lambda: self._run_notepad_add(args),
            require_write=True,
        )
        yield event.plain_result(msg)

    @maimemo_notepad.command("删词", alias={"rm", "remove", "删除单词"})
    async def cmd_notepad_remove(self, event: AstrMessageEvent, args: GreedyStr):
        """从云词本删除单词，格式：<单词...> [@词本名或ID]"""
        msg = await self._safe_execute(
            event,
            lambda: self._run_notepad_remove(args),
            require_write=True,
        )
        yield event.plain_result(msg)

    @maimemo_notepad.command("删除", alias={"delete"})
    async def cmd_notepad_delete(self, event: AstrMessageEvent, target: GreedyStr):
        """删除整个云词本（不可恢复）"""

        async def _action() -> str:
            clean_target = (target or "").strip()
            if not clean_target:
                return "用法：/墨墨 词本 删除 <云词本ID或准确名称>"
            existing = await self.client.resolve_notepad(clean_target)
            if existing.get("type") == "FAVORITE":
                return "「我的收藏」不支持删除整个词本；如需删词请用 /墨墨 词本 删词。"
            await self.client.delete_notepad(existing["id"])
            return f"🗑️ 已删除云词本【{existing.get('title', clean_target)}】（ID: {existing['id']}）"

        msg = await self._safe_execute(
            event,
            _action,
            require_write=True,
            require_delete_notepad=True,
        )
        yield event.plain_result(msg)

    # ==================== 子指令组：助记 (/mm 助记 | /mm note) ====================

    @maimemo.group("助记", alias={"note"})
    def maimemo_note(self):
        """单词助记管理指令组"""
        pass

    @maimemo_note.command("查看", alias={"list", "ls"})
    async def cmd_note_list(self, event: AstrMessageEvent, word: GreedyStr):
        """查看指定单词的自建助记"""

        async def _action() -> str:
            clean_word = (word or "").strip()
            if not clean_word:
                return "用法：/墨墨 助记 查看 <英文单词>"
            voc = await self.client.resolve_word(clean_word)
            return format_notes(voc["spelling"], await self.client.list_notes(voc["id"]))

        msg = await self._safe_execute(event, _action)
        yield event.plain_result(msg)

    @maimemo_note.command("添加", alias={"add", "create"})
    async def cmd_note_create(self, event: AstrMessageEvent, args: GreedyStr):
        """为单词创建助记，格式：<单词> <助记内容> [| 助记类型]"""

        async def _action() -> str:
            word, content, note_type = _parse_word_and_body(args)
            if not word or not content:
                return "用法：/墨墨 助记 添加 <单词> <助记内容> [| 类型，如 词根词缀/谐音]"
            clean_type = (note_type or "").strip() or "自建"
            voc = await self.client.resolve_word(word)
            created = await self.client.create_note(
                voc["id"],
                note_type=clean_type,
                note=content,
            )
            return (
                f"✅ 已为「{voc['spelling']}」添加助记\n"
                f"- ID：{created.get('id', '-')}\n"
                f"- [{created.get('note_type', clean_type)}] {created.get('note', content)}"
            )

        msg = await self._safe_execute(event, _action, require_write=True)
        yield event.plain_result(msg)

    @maimemo_note.command("更新", alias={"update", "edit"})
    async def cmd_note_update(self, event: AstrMessageEvent, args: GreedyStr):
        """更新助记，格式：<助记ID> <新助记内容> [| 助记类型]"""

        async def _action() -> str:
            note_id, content, note_type = _parse_word_and_body(args)
            if not note_id or not content:
                return "用法：/墨墨 助记 更新 <助记ID> <新助记内容> [| 助记类型]"
            clean_type = (note_type or "").strip() or "自建"
            updated = await self.client.update_note(
                note_id,
                note_type=clean_type,
                note=content,
            )
            return f"✅ 已更新助记（ID: {updated.get('id', note_id)}）"

        msg = await self._safe_execute(event, _action, require_write=True)
        yield event.plain_result(msg)

    @maimemo_note.command("删除", alias={"rm", "delete"})
    async def cmd_note_delete(self, event: AstrMessageEvent, note_id: GreedyStr):
        """删除指定 ID 的助记"""

        async def _action() -> str:
            nid = (note_id or "").strip()
            if not nid:
                return "用法：/墨墨 助记 删除 <助记ID>"
            await self.client.delete_note(nid)
            return f"🗑️ 已删除助记（ID: {nid}）"

        msg = await self._safe_execute(event, _action, require_write=True)
        yield event.plain_result(msg)

    # ==================== 子指令组：例句 (/mm 例句 | /mm phrase) ====================

    @maimemo.group("例句", alias={"phrase"})
    def maimemo_phrase(self):
        """单词例句管理指令组"""
        pass

    @maimemo_phrase.command("查看", alias={"list", "ls"})
    async def cmd_phrase_list(self, event: AstrMessageEvent, word: GreedyStr):
        """查看指定单词的自建例句"""

        async def _action() -> str:
            clean_word = (word or "").strip()
            if not clean_word:
                return "用法：/墨墨 例句 查看 <英文单词>"
            voc = await self.client.resolve_word(clean_word)
            return format_phrases(voc["spelling"], await self.client.list_phrases(voc["id"]))

        msg = await self._safe_execute(event, _action)
        yield event.plain_result(msg)

    @maimemo_phrase.command("添加", alias={"add", "create"})
    async def cmd_phrase_create(self, event: AstrMessageEvent, args: GreedyStr):
        """为单词创建例句，格式：<单词> <英文例句> | <中文翻译> [| 来源]"""

        async def _action() -> str:
            word, en_phrase, zh_interp, origin = _parse_phrase_args(args)
            if not word or not en_phrase or not zh_interp:
                return "用法：/墨墨 例句 添加 <单词> <英文例句> | <中文翻译> [| 来源]"
            voc = await self.client.resolve_word(word)
            created = await self.client.create_phrase(
                voc["id"],
                phrase=en_phrase,
                interpretation=zh_interp,
                origin=origin,
                tags=[],
            )
            return (
                f"✅ 已为「{voc['spelling']}」添加例句\n"
                f"- ID：{created.get('id', '-')}\n"
                f"- {created.get('phrase', en_phrase)}\n"
                f"- 译：{created.get('interpretation', zh_interp)}"
            )

        msg = await self._safe_execute(event, _action, require_write=True)
        yield event.plain_result(msg)

    @maimemo_phrase.command("更新", alias={"update", "edit"})
    async def cmd_phrase_update(self, event: AstrMessageEvent, args: GreedyStr):
        """更新例句，格式：<例句ID> <英文例句> | <中文翻译> [| 来源]"""

        async def _action() -> str:
            phrase_id, en_phrase, zh_interp, origin = _parse_phrase_args(args)
            if not phrase_id or not en_phrase or not zh_interp:
                return "用法：/墨墨 例句 更新 <例句ID> <英文例句> | <中文翻译> [| 来源]"
            updated = await self.client.update_phrase(
                phrase_id,
                phrase=en_phrase,
                interpretation=zh_interp,
                origin=origin,
                tags=[],
            )
            return f"✅ 已更新例句（ID: {updated.get('id', phrase_id)}）"

        msg = await self._safe_execute(event, _action, require_write=True)
        yield event.plain_result(msg)

    @maimemo_phrase.command("删除", alias={"rm", "delete"})
    async def cmd_phrase_delete(self, event: AstrMessageEvent, phrase_id: GreedyStr):
        """删除指定 ID 的例句"""

        async def _action() -> str:
            pid = (phrase_id or "").strip()
            if not pid:
                return "用法：/墨墨 例句 删除 <例句ID>"
            await self.client.delete_phrase(pid)
            return f"🗑️ 已删除例句（ID: {pid}）"

        msg = await self._safe_execute(event, _action, require_write=True)
        yield event.plain_result(msg)

    # ==================== 子指令组：释义 (/mm 释义 | /mm interp) ====================

    @maimemo.group("释义", alias={"interp"})
    def maimemo_interp(self):
        """单词自定义释义管理指令组"""
        pass

    @maimemo_interp.command("查看", alias={"list", "ls"})
    async def cmd_interp_list(self, event: AstrMessageEvent, word: GreedyStr):
        """查看指定单词的自建释义"""

        async def _action() -> str:
            clean_word = (word or "").strip()
            if not clean_word:
                return "用法：/墨墨 释义 查看 <英文单词>"
            voc = await self.client.resolve_word(clean_word)
            return format_interpretations(
                voc["spelling"],
                await self.client.list_interpretations(voc["id"]),
            )

        msg = await self._safe_execute(event, _action)
        yield event.plain_result(msg)

    @maimemo_interp.command("添加", alias={"add", "create"})
    async def cmd_interp_create(self, event: AstrMessageEvent, args: GreedyStr):
        """为单词创建自定义释义，格式：<单词> <释义内容> [| PUBLISHED/UNPUBLISHED]"""

        async def _action() -> str:
            word, content, status = _parse_word_and_body(args)
            if not word or not content:
                return "用法：/墨墨 释义 添加 <单词> <释义内容> [| PUBLISHED/UNPUBLISHED]"
            clean_status = (status or "").strip().upper() or "UNPUBLISHED"
            voc = await self.client.resolve_word(word)
            created = await self.client.create_interpretation(
                voc["id"],
                interpretation=content,
                tags=[],
                status=clean_status,
            )
            return (
                f"✅ 已为「{voc['spelling']}」添加自定义释义\n"
                f"- ID：{created.get('id', '-')}\n"
                f"- 释义：{created.get('interpretation', content)}"
            )

        msg = await self._safe_execute(event, _action, require_write=True)
        yield event.plain_result(msg)

    @maimemo_interp.command("更新", alias={"update", "edit"})
    async def cmd_interp_update(self, event: AstrMessageEvent, args: GreedyStr):
        """更新自定义释义，格式：<释义ID> <新释义内容> [| PUBLISHED/UNPUBLISHED]"""

        async def _action() -> str:
            interp_id, content, status = _parse_word_and_body(args)
            if not interp_id or not content:
                return "用法：/墨墨 释义 更新 <释义ID> <新释义内容> [| PUBLISHED/UNPUBLISHED]"
            clean_status = (status or "").strip().upper() or "UNPUBLISHED"
            updated = await self.client.update_interpretation(
                interp_id,
                interpretation=content,
                tags=[],
                status=clean_status,
            )
            return f"✅ 已更新自定义释义（ID: {updated.get('id', interp_id)}）"

        msg = await self._safe_execute(event, _action, require_write=True)
        yield event.plain_result(msg)

    @maimemo_interp.command("删除", alias={"rm", "delete"})
    async def cmd_interp_delete(self, event: AstrMessageEvent, interp_id: GreedyStr):
        """删除指定 ID 的自定义释义"""

        async def _action() -> str:
            iid = (interp_id or "").strip()
            if not iid:
                return "用法：/墨墨 释义 删除 <释义ID>"
            await self.client.delete_interpretation(iid)
            return f"🗑️ 已删除自定义释义（ID: {iid}）"

        msg = await self._safe_execute(event, _action, require_write=True)
        yield event.plain_result(msg)
