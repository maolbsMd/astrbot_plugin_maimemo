"""墨墨背单词 LLM 工具基类与参数辅助函数。"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from astrbot.api import FunctionTool
from astrbot.api import logger as _api_logger

from ..client import MaiMemoAPIError

if TYPE_CHECKING:
    from astrbot.core.agent.run_context import ContextWrapper
    from astrbot.core.agent.tool import ToolExecResult
    from astrbot.core.astr_agent_context import AstrAgentContext

    from ..main import MaiMemoPlugin


def clamp_int(value: Any, *, default: int, min_val: int, max_val: int) -> int:
    """安全解析并裁剪整数参数，防止 LLM 传入非法类型或越界值。"""
    if value is None or isinstance(value, bool):
        parsed = default
    else:
        try:
            parsed = int(value)
        except (TypeError, ValueError):
            parsed = default
    return max(min_val, min(max_val, parsed))


class MaiMemoBaseTool(FunctionTool):
    """封装权限校验、只读保护和统一异常处理的墨墨工具基类。"""

    is_write_tool: bool = False
    is_delete_notepad_tool: bool = False

    def __init__(
        self,
        plugin: MaiMemoPlugin,
        *,
        name: str,
        description: str,
        parameters: dict[str, Any],
    ) -> None:
        super().__init__(
            name=name,
            description=description,
            parameters=parameters,
        )
        self.plugin = plugin

    async def call(
        self,
        context: ContextWrapper[AstrAgentContext],
        **kwargs: Any,
    ) -> ToolExecResult:
        event = getattr(getattr(context, "context", None), "event", None)
        allowed, reason = self.plugin.check_access(
            event,
            require_write=self.is_write_tool,
            require_delete_notepad=self.is_delete_notepad_tool,
        )
        if not allowed:
            return reason

        try:
            return await self.execute(**kwargs)
        except MaiMemoAPIError as exc:
            return f"墨墨 API 调用失败：{exc}"
        except Exception as exc:
            plugin_logger = getattr(self.plugin, "logger", None) or _api_logger
            plugin_logger.error("工具 %s 执行异常: %s", self.name, exc, exc_info=True)
            return f"工具 {self.name} 执行出错：{exc}"

    async def execute(self, **kwargs: Any) -> str:
        raise NotImplementedError
