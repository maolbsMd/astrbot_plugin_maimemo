"""墨墨背单词响应格式化工具。

统一生成清晰、紧凑的中文文本，同时适合直接回复聊天消息和返回给 LLM 总结。
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final

from .client import extract_notepad_parsed_words

STUDY_RESPONSE_LABELS: Final[dict[str, str]] = {
    "FAMILIAR": "认识",
    "VAGUE": "模糊",
    "FORGET": "忘记",
    "WELL_FAMILIAR": "熟知",
    "CANCEL_WELL_FAMILIAR": "取消熟知",
}

STUDY_TAG_LABELS: Final[dict[str, str]] = {
    "STICKING": "顽固词",
    "WELL_FAMILIAR": "已熟知",
}

NOTEPAD_TYPE_LABELS: Final[dict[str, str]] = {
    "FAVORITE": "我的收藏",
    "NOTEPAD": "云词本",
}

STATUS_LABELS: Final[dict[str, str]] = {
    "PUBLISHED": "公开",
    "UNPUBLISHED": "私密",
    "DELETED": "已删除",
}


def _clamp_positive(value: Any, *, default: int) -> int:
    """将展示上限安全转换为 >= 1 的整数。"""
    if value is None or isinstance(value, bool):
        return default
    try:
        num = int(value)
    except (TypeError, ValueError):
        return default
    return max(1, num)


def _lookup_label(mapping: Mapping[str, str], value: Any) -> str:
    """安全查找枚举中文标签，避免 None 被转换成 'None'。"""
    if value is None:
        return ""
    key = str(value).strip()
    if not key:
        return ""
    return mapping.get(key, key)


def _format_tags(
    raw_tags: Any,
    sep: str = ",",
    *,
    label_map: Mapping[str, str] | None = None,
) -> str:
    """安全格式化标签（兼容 list/tuple/set/str/None 与非字符串元素）。"""
    if not raw_tags:
        return ""
    if isinstance(raw_tags, str):
        items = [part.strip() for part in raw_tags.split(",") if part.strip()]
    elif isinstance(raw_tags, (list, tuple, set)):
        items = [
            str(item).strip()
            for item in raw_tags
            if item is not None and str(item).strip()
        ]
    else:
        text = str(raw_tags).strip()
        items = [text] if text else []
    if label_map:
        items = [label_map.get(item, item) for item in items]
    return sep.join(items)


def format_duration_ms(ms: int | float) -> str:
    """将毫秒学习时长格式化为可读文本。"""
    try:
        ms_val = int(ms or 0)
    except (TypeError, ValueError):
        ms_val = 0
    seconds = max(0, ms_val // 1000)
    hours, rem = divmod(seconds, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours}小时{minutes}分{secs}秒"
    if minutes > 0:
        return f"{minutes}分{secs}秒"
    return f"{secs}秒"


def format_short_date(iso_str: str | None) -> str:
    """将 ISO 8601 时间字符串裁剪为 YYYY-MM-DD HH:MM 紧凑格式。"""
    if not iso_str:
        return "-"
    text = str(iso_str).strip()
    if not text:
        return "-"
    return text.replace("T", " ")[:16]


def format_study_progress(progress: dict[str, Any]) -> str:
    """格式化今日学习进度。"""
    data = progress or {}
    finished = int(data.get("finished") or 0)
    total = int(data.get("total") or 0)
    study_time = int(data.get("study_time") or 0)
    pct = f"{(finished / total * 100):.1f}%" if total > 0 else "0%"
    lines = [
        "📊 墨墨今日学习进度",
        f"- 完成情况：{finished} / {total}（{pct}）",
        f"- 剩余待学：{max(0, total - finished)} 词",
        f"- 今日学习时长：{format_duration_ms(study_time)}",
    ]
    if total == 0:
        lines.append(
            "💡 提示：若今日尚未打开墨墨 App 初始化学习队列，总数可能显示为 0（同时请确认 App 已开启自动同步）。"
        )
    return "\n".join(lines)


def format_today_items(items: list[dict[str, Any]], *, max_show: int = 50) -> str:
    """格式化今日学习单词列表。"""
    if not items:
        return "今日学习单词列表为空（可能已完成、尚未打开 App 初始化今日队列，或筛选条件下无匹配单词）。"

    limit = _clamp_positive(max_show, default=50)
    lines = [f"📖 今日学习单词（共返回 {len(items)} 条）："]
    for idx, item in enumerate(items[:limit], start=1):
        spelling = item.get("voc_spelling") or item.get("voc_id") or "?"
        done = "✅已完成" if item.get("is_finished") else "⏳待学"
        kind = "新词" if item.get("is_new") else "复习"
        resp_label = _lookup_label(STUDY_RESPONSE_LABELS, item.get("first_response"))
        extra = f" | 首评:{resp_label}" if resp_label else ""
        order = item.get("order")
        order_str = f"#{order} " if order is not None else ""
        lines.append(f"{idx}. {order_str}{spelling} [{kind} / {done}{extra}]")

    if len(items) > limit:
        lines.append(
            f"... 其余 {len(items) - limit} 条已省略，可缩小筛选范围或调大 limit。"
        )
    return "\n".join(lines)


def format_study_records(
    result: dict[str, Any], *, as_count: bool = False, max_show: int = 50
) -> str:
    """格式化学习记录列表或统计数量。"""
    data = result or {}
    count = int(data.get("count") or 0)
    records = data.get("records") or []
    if as_count:
        return f"📈 符合条件的规划/学习记录总数：{count} 词"

    if not records:
        return "未查询到符合条件的学习记录（若刚在 App 操作，请确保 App 已开启自动同步）。"

    limit = _clamp_positive(max_show, default=50)
    lines = [f"📚 学习记录（共返回 {len(records)} 条）："]
    for idx, rec in enumerate(records[:limit], start=1):
        spelling = rec.get("voc_spelling") or rec.get("voc_id") or "?"
        study_cnt = int(rec.get("study_count") or 0)
        next_dt = format_short_date(rec.get("next_study_date"))
        resp_str = _lookup_label(STUDY_RESPONSE_LABELS, rec.get("last_response")) or "-"
        tag_str = _format_tags(rec.get("tags"), label_map=STUDY_TAG_LABELS)
        tag_part = f" | 标签:{tag_str}" if tag_str else ""
        lines.append(
            f"{idx}. {spelling} | 学过{study_cnt}次 | 上次:{resp_str} | 下次复习:{next_dt}{tag_part}"
        )

    if len(records) > limit:
        lines.append(f"... 其余 {len(records) - limit} 条已省略。")
    return "\n".join(lines)


def format_notepad_list(notepads: list[dict[str, Any]]) -> str:
    """格式化云词本列表。"""
    if not notepads:
        return "当前没有任何云词本。"
    lines = [f"📒 云词本列表（共 {len(notepads)} 个）："]
    for idx, np in enumerate(notepads, start=1):
        title = np.get("title") or "(无标题)"
        np_id = np.get("id") or ""
        np_type = _lookup_label(NOTEPAD_TYPE_LABELS, np.get("type"))
        status = _lookup_label(STATUS_LABELS, np.get("status"))
        brief = str(np.get("brief") or "").strip()
        tag_str = _format_tags(np.get("tags"))
        updated = format_short_date(np.get("updated_time"))

        meta_parts = [p for p in (np_type, status) if p]
        header_meta: list[str] = []
        if meta_parts:
            header_meta.append(" / ".join(meta_parts))
        if tag_str:
            header_meta.append(f"标签:{tag_str}")
        meta_suffix = f"({' | '.join(header_meta)})" if header_meta else ""
        brief_part = f"\n   简介：{brief}" if brief and brief != title else ""
        lines.append(
            f"{idx}. 【{title}】{meta_suffix}\n   ID：{np_id} | 更新：{updated}{brief_part}"
        )
    return "\n".join(lines)


def format_notepad_detail(notepad: dict[str, Any], *, max_words: int = 80) -> str:
    """格式化单个云词本详情与词表预览。"""
    data = notepad or {}
    limit = _clamp_positive(max_words, default=80)
    title = data.get("title") or "(无标题)"
    np_id = data.get("id") or ""
    np_type = _lookup_label(NOTEPAD_TYPE_LABELS, data.get("type"))
    status = _lookup_label(STATUS_LABELS, data.get("status"))
    brief = str(data.get("brief") or "").strip()
    tag_str = _format_tags(data.get("tags"), sep=", ")
    parsed_words = extract_notepad_parsed_words(data)
    type_status = " / ".join(p for p in (np_type, status) if p) or "-"

    lines = [
        f"📘 云词本详情：【{title}】",
        f"- ID：{np_id}",
        f"- 类型/状态：{type_status}",
    ]
    if brief:
        lines.append(f"- 简介：{brief}")
    if tag_str:
        lines.append(f"- 标签：{tag_str}")
    lines.append(f"- 已解析单词数：{len(parsed_words)}")

    if parsed_words:
        grouped: dict[str, list[str]] = {}
        for ch, w in parsed_words[:limit]:
            grouped.setdefault(ch or "未分章节", []).append(w)
        lines.append("- 词表预览：")
        for ch, wlist in grouped.items():
            lines.append(f"  [{ch}] {', '.join(wlist)}")
        if len(parsed_words) > limit:
            lines.append(f"  ... 其余 {len(parsed_words) - limit} 个单词已省略")
    else:
        raw_content = str(data.get("content") or "").strip()
        if raw_content:
            preview = raw_content[:400] + ("..." if len(raw_content) > 400 else "")
            lines.append(f"- 原始内容：\n{preview}")
        else:
            lines.append("- 内容为空")

    return "\n".join(lines)


def format_notes(word: str, notes: list[dict[str, Any]]) -> str:
    """格式化单词下的自建助记列表。"""
    if not notes:
        return f"单词「{word}」下暂无自建助记。"
    lines = [f"🧠 「{word}」的自建助记（共 {len(notes)} 条）："]
    for idx, item in enumerate(notes, start=1):
        ntype = item.get("note_type") or "未分类"
        content = item.get("note") or ""
        nid = item.get("id") or ""
        lines.append(f"{idx}. [{ntype}] {content}\n   ID：{nid}")
    return "\n".join(lines)


def format_phrases(word: str, phrases: list[dict[str, Any]]) -> str:
    """格式化单词下的自建例句列表。"""
    if not phrases:
        return f"单词「{word}」下暂无自建例句。"
    lines = [f"💬 「{word}」的自建例句（共 {len(phrases)} 条）："]
    for idx, item in enumerate(phrases, start=1):
        en = item.get("phrase") or ""
        zh = item.get("interpretation") or ""
        origin = str(item.get("origin") or "").strip()
        tag_str = _format_tags(item.get("tags"))
        pid = item.get("id") or ""
        meta: list[str] = []
        if origin:
            meta.append(f"来源:{origin}")
        if tag_str:
            meta.append(f"标签:{tag_str}")
        meta_str = f"（{' | '.join(meta)}）" if meta else ""
        lines.append(f"{idx}. {en}\n   译：{zh}{meta_str}\n   ID：{pid}")
    return "\n".join(lines)


def format_interpretations(word: str, interpretations: list[dict[str, Any]]) -> str:
    """格式化单词下的自建释义列表。"""
    if not interpretations:
        return f"单词「{word}」下暂无自建释义。"
    lines = [f"📝 「{word}」的自建释义（共 {len(interpretations)} 条）："]
    for idx, item in enumerate(interpretations, start=1):
        text = item.get("interpretation") or ""
        status = _lookup_label(STATUS_LABELS, item.get("status"))
        tag_str = _format_tags(item.get("tags"))
        iid = item.get("id") or ""
        meta: list[str] = []
        if status:
            meta.append(status)
        if tag_str:
            meta.append(f"标签:{tag_str}")
        meta_str = f"（{' | '.join(meta)}）" if meta else ""
        lines.append(f"{idx}. {text}{meta_str}\n   ID：{iid}")
    return "\n".join(lines)


def format_word_detail(
    voc: dict[str, str],
    *,
    study_res: Any = None,
    interps_res: Any = None,
    notes_res: Any = None,
    phrases_res: Any = None,
    include_details: bool = True,
) -> str:
    """统一格式化单词查询结果（词条信息 + 学习记录 + 自建释义/助记/例句）。"""
    spelling = str(voc.get("spelling") or "").strip() or "?"
    voc_id = str(voc.get("id") or "").strip() or "-"
    lines = [
        f"🔍 单词：{spelling}",
        f"- 词条 ID：{voc_id}",
    ]
    if not include_details:
        return "\n".join(lines)

    if isinstance(study_res, Exception):
        lines.append(f"- 学习记录查询失败：{study_res}")
    elif isinstance(study_res, dict) and study_res.get("records"):
        lines.append("")
        lines.append(format_study_records(study_res, max_show=1))
    else:
        lines.append("- 学习规划状态：尚未加入学习规划（或未同步）")

    has_custom_content = False
    has_custom_error = False
    sections = (
        ("自建释义", interps_res, format_interpretations),
        ("自建助记", notes_res, format_notes),
        ("自建例句", phrases_res, format_phrases),
    )
    for label, res, formatter in sections:
        if isinstance(res, Exception):
            has_custom_error = True
            lines.append(f"- {label}查询失败：{res}")
        elif isinstance(res, list) and res:
            has_custom_content = True
            lines.append("")
            lines.append(formatter(spelling, res))

    if not has_custom_content and not has_custom_error:
        lines.append("- 自建内容：暂无自建释义、助记或例句。")

    return "\n".join(lines)


def format_notepad_add_result(res: dict[str, Any], *, include_id: bool = False) -> str:
    """格式化云词本加词结果。"""
    title = res.get("title") or "(无标题)"
    nid = res.get("notepad_id") or ""
    id_suffix = f"（ID: {nid}）" if include_id and nid else ""
    added = res.get("added") or []
    skipped = res.get("skipped") or []
    lines = [f"📒 云词本【{title}】加词完成{id_suffix}"]
    if added:
        lines.append(f"- 新增（{len(added)}）：{', '.join(added)}")
    else:
        lines.append("- 新增：无")
    if skipped:
        lines.append(f"- 已存在跳过（{len(skipped)}）：{', '.join(skipped)}")
    return "\n".join(lines)


def format_notepad_remove_result(
    res: dict[str, Any], *, include_id: bool = False
) -> str:
    """格式化云词本删词结果。"""
    title = res.get("title") or "(无标题)"
    nid = res.get("notepad_id") or ""
    id_suffix = f"（ID: {nid}）" if include_id and nid else ""
    removed = res.get("removed") or []
    not_found = res.get("not_found") or []
    lines = [f"🗑️ 云词本【{title}】删词结果{id_suffix}"]
    if removed:
        lines.append(f"- 已删除（{len(removed)}）：{', '.join(removed)}")
    else:
        lines.append("- 已删除：无")
    if not_found:
        lines.append(f"- 词本中未找到（{len(not_found)}）：{', '.join(not_found)}")
    return "\n".join(lines)
