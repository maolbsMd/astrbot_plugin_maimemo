"""墨墨背单词 LLM 工具组汇总与工厂。"""

from __future__ import annotations

from typing import TYPE_CHECKING

from .base import MaiMemoBaseTool
from .interpretation_tools import (
    CreateInterpretationTool,
    DeleteInterpretationTool,
    ListInterpretationsTool,
    UpdateInterpretationTool,
)
from .note_tools import (
    CreateNoteTool,
    DeleteNoteTool,
    ListNotesTool,
    UpdateNoteTool,
)
from .notepad_tools import (
    AddWordsToNotepadTool,
    CreateNotepadTool,
    DeleteNotepadTool,
    GetNotepadTool,
    ListNotepadsTool,
    RemoveWordsFromNotepadTool,
    UpdateNotepadTool,
)
from .phrase_tools import (
    CreatePhraseTool,
    DeletePhraseTool,
    ListPhrasesTool,
    UpdatePhraseTool,
)
from .study_tools import (
    AddWordsToStudyTool,
    AdvanceWordsReviewTool,
    GetStudyProgressTool,
    GetTodayWordsTool,
    QueryStudyRecordsTool,
)
from .vocabulary_tools import (
    BatchLookupWordsTool,
    LookupWordTool,
)

if TYPE_CHECKING:
    from ..main import MaiMemoPlugin

TOOL_GROUP_CLASSES: dict[str, tuple[type[MaiMemoBaseTool], ...]] = {
    "vocabulary": (
        LookupWordTool,
        BatchLookupWordsTool,
    ),
    "study": (
        GetStudyProgressTool,
        GetTodayWordsTool,
        QueryStudyRecordsTool,
        AddWordsToStudyTool,
        AdvanceWordsReviewTool,
    ),
    "notepad": (
        ListNotepadsTool,
        GetNotepadTool,
        CreateNotepadTool,
        UpdateNotepadTool,
        DeleteNotepadTool,
        AddWordsToNotepadTool,
        RemoveWordsFromNotepadTool,
    ),
    "note": (
        ListNotesTool,
        CreateNoteTool,
        UpdateNoteTool,
        DeleteNoteTool,
    ),
    "phrase": (
        ListPhrasesTool,
        CreatePhraseTool,
        UpdatePhraseTool,
        DeletePhraseTool,
    ),
    "interpretation": (
        ListInterpretationsTool,
        CreateInterpretationTool,
        UpdateInterpretationTool,
        DeleteInterpretationTool,
    ),
}


def build_tool_groups(plugin: MaiMemoPlugin) -> dict[str, list[MaiMemoBaseTool]]:
    """按工具组实例化所有墨墨 LLM 工具。"""
    return {
        group_name: [tool_cls(plugin) for tool_cls in tool_classes]
        for group_name, tool_classes in TOOL_GROUP_CLASSES.items()
    }


__all__ = [
    "TOOL_GROUP_CLASSES",
    "MaiMemoBaseTool",
    "build_tool_groups",
    "LookupWordTool",
    "BatchLookupWordsTool",
    "GetStudyProgressTool",
    "GetTodayWordsTool",
    "QueryStudyRecordsTool",
    "AddWordsToStudyTool",
    "AdvanceWordsReviewTool",
    "ListNotepadsTool",
    "GetNotepadTool",
    "CreateNotepadTool",
    "UpdateNotepadTool",
    "DeleteNotepadTool",
    "AddWordsToNotepadTool",
    "RemoveWordsFromNotepadTool",
    "ListNotesTool",
    "CreateNoteTool",
    "UpdateNoteTool",
    "DeleteNoteTool",
    "ListPhrasesTool",
    "CreatePhraseTool",
    "UpdatePhraseTool",
    "DeletePhraseTool",
    "ListInterpretationsTool",
    "CreateInterpretationTool",
    "UpdateInterpretationTool",
    "DeleteInterpretationTool",
]
