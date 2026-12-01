"""墨墨背单词开放 API 异步客户端。

覆盖 https://open.maimemo.com/open/api/v1/memo 全部 24 个官方端点：
- 单词 (vocabulary): GET /vocabulary, POST /vocabulary/query
- 学习数据 (study, 公测):
    POST /study/get_study_progress
    POST /study/get_today_items
    POST /study/query_study_records
    POST /study/add_words
    POST /study/advance_study
- 云词本 (notepads): GET /notepads, POST /notepads, GET/POST/DELETE /notepads/{id}
- 助记 (notes): GET /notes, POST /notes, POST/DELETE /notes/{id}
- 例句 (phrases): GET /phrases, POST /phrases, POST/DELETE /phrases/{id}
- 释义 (interpretations): GET /interpretations, POST /interpretations, POST/DELETE /interpretations/{id}
"""

from __future__ import annotations

import asyncio
import json
import re
from collections import OrderedDict
from collections.abc import Iterable
from datetime import datetime, timedelta, timezone
from typing import Any, Final
from urllib.parse import quote

import aiohttp

BASE_URL: Final[str] = "https://open.maimemo.com/open/api/v1/memo"
BEIJING_TZ: Final[timezone] = timezone(timedelta(hours=8))
MAX_VOC_CACHE_SIZE: int = 5000

_VALID_STATUSES: Final[frozenset[str]] = frozenset({"PUBLISHED", "UNPUBLISHED"})
_WORD_DELIM_RE: Final[re.Pattern[str]] = re.compile(r"[,，、;；\r\n]+")
_WHITESPACE_RE: Final[re.Pattern[str]] = re.compile(r"\s+")
_ISO_DATE_RE: Final[re.Pattern[str]] = re.compile(r"\d{4}-\d{2}-\d{2}")
_ISO_DATETIME_RE: Final[re.Pattern[str]] = re.compile(
    r"\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(:\d{2})?"
)
_MULTI_SPACE_RE: Final[re.Pattern[str]] = re.compile(r"[ \t]{2,}")
_SPACE_BEFORE_DELIM_RE: Final[re.Pattern[str]] = re.compile(r"\s+([,，、;；])")
_CONSECUTIVE_DELIM_RE: Final[re.Pattern[str]] = re.compile(
    r"([,，、;；])(?:\s*[,，、;；])+"
)
_EDGE_DELIM_RE: Final[re.Pattern[str]] = re.compile(
    r"^\s*[,，、;；]+\s*|\s*[,，、;；]+\s*$"
)


class MaiMemoAPIError(Exception):
    """墨墨开放 API 调用异常。"""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        errors: list[dict[str, Any]] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.errors = errors or []


def _clamp_int(value: Any, *, default: int, minimum: int, maximum: int) -> int:
    """将输入值安全转换为整数并限制在 [minimum, maximum] 范围内。"""
    if value is None or isinstance(value, bool):
        num = default
    else:
        try:
            num = int(value)
        except (TypeError, ValueError):
            num = default
    return max(minimum, min(maximum, num))


def _normalize_status(status: str | None) -> str:
    """规范化发布状态为 PUBLISHED 或 UNPUBLISHED。"""
    val = (status or "UNPUBLISHED").strip().upper()
    return val if val in _VALID_STATUSES else "UNPUBLISHED"


def _normalize_tags(tags: Iterable[str] | str | None) -> list[str]:
    """将 tags 参数统一规范化为去空白的字符串列表。"""
    if tags is None:
        return []
    if isinstance(tags, str):
        return [part.strip() for part in _WORD_DELIM_RE.split(tags) if part.strip()]
    if not isinstance(tags, Iterable):
        text = str(tags).strip()
        return [text] if text else []
    cleaned: list[str] = []
    for item in tags:
        if item is None:
            continue
        text = str(item).strip()
        if text:
            cleaned.append(text)
    return cleaned


def _quote_path_id(value: str) -> str:
    """对 URL 路径段中的资源 ID 进行百分号编码，防止路径注入或畸形 URL。"""
    return quote(value, safe="")


def _format_beijing_day(date_str: str, *, is_end: bool) -> str:
    """将 YYYY-MM-DD 拼装为北京时区起止 ISO 8601 时间字符串。"""
    return f"{date_str}T23:59:59+08:00" if is_end else f"{date_str}T00:00:00+08:00"


def normalize_token(raw_token: str) -> str:
    """清理 Token 中可能误填的 Bearer 前缀与空白字符。"""
    token = (raw_token or "").strip()
    if token.lower().startswith("bearer "):
        token = token[7:].strip()
    return token


def parse_words_input(raw: str | Iterable[str] | None) -> list[str]:
    """将用户输入或工具参数解析为去重、保序的单词列表。

    - 传入可迭代对象（如 list/tuple/set）时，保留短语内部空格，仅按逗号/顿号/分号/换行拆分；
    - 传入 str 时，若包含逗号/顿号/分号/换行，按这些分隔符拆分（保留短语内部空格）；
      否则按空白字符拆分。
    """
    if raw is None:
        return []

    raw_items: list[str] = []
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return []
        if _WORD_DELIM_RE.search(text):
            raw_items = [
                _WHITESPACE_RE.sub(" ", part.strip())
                for part in _WORD_DELIM_RE.split(text)
                if part.strip()
            ]
        else:
            raw_items = [part for part in _WHITESPACE_RE.split(text) if part]
    elif isinstance(raw, Iterable):
        for entry in raw:
            if entry is None:
                continue
            text = str(entry).strip()
            if not text:
                continue
            if _WORD_DELIM_RE.search(text):
                raw_items.extend(
                    _WHITESPACE_RE.sub(" ", part.strip())
                    for part in _WORD_DELIM_RE.split(text)
                    if part.strip()
                )
            else:
                raw_items.append(_WHITESPACE_RE.sub(" ", text))
    else:
        text = str(raw).strip()
        if not text:
            return []
        raw_items = [_WHITESPACE_RE.sub(" ", text)]

    deduped: list[str] = []
    seen: set[str] = set()
    for w in raw_items:
        key = w.lower()
        if key not in seen:
            seen.add(key)
            deduped.append(w)
    return deduped


def normalize_beijing_iso_date(value: str, *, is_end: bool = False) -> str:
    """将自然日期或简写日期规整为北京时区 ISO 8601 字符串。"""
    text = (value or "").strip()
    if not text:
        return ""

    low = text.lower()
    now_bj = datetime.now(BEIJING_TZ)
    if low in ("today", "今天", "今日"):
        return _format_beijing_day(now_bj.strftime("%Y-%m-%d"), is_end=is_end)
    if low in ("tomorrow", "明天", "明日"):
        return _format_beijing_day(
            (now_bj + timedelta(days=1)).strftime("%Y-%m-%d"),
            is_end=is_end,
        )
    if low in ("yesterday", "昨天", "昨日"):
        return _format_beijing_day(
            (now_bj - timedelta(days=1)).strftime("%Y-%m-%d"),
            is_end=is_end,
        )

    if _ISO_DATE_RE.fullmatch(text):
        return _format_beijing_day(text, is_end=is_end)

    if _ISO_DATETIME_RE.fullmatch(text):
        normalized = text.replace(" ", "T")
        if normalized.count(":") == 1:
            normalized += ":00"
        return f"{normalized}+08:00"

    return text


def extract_notepad_parsed_words(notepad: dict[str, Any]) -> list[tuple[str, str]]:
    """从云词本返回数据中提取 (chapter, word) 列表，兼容平铺与嵌套两种结构。"""
    items = notepad.get("list") or []
    result: list[tuple[str, str]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        if item.get("type") != "WORD":
            continue
        data = item.get("data") if isinstance(item.get("data"), dict) else item
        word = str(data.get("word") or "").strip()
        chapter = str(data.get("chapter") or "").strip()
        if word:
            result.append((chapter, word))
    return result


def edit_notepad_content_add(
    content: str,
    words: list[str],
    *,
    chapter: str = "",
    existing_parsed_words: list[str] | None = None,
) -> tuple[str, list[str], list[str]]:
    """向云词本 content 添加单词（自动去重），返回 (new_content, added, skipped)。"""
    lines = content.splitlines() if content else []
    has_meaningful_lines = any(line.strip() for line in lines)

    existing_lower: set[str] = set()
    for w in existing_parsed_words or []:
        if w is not None and str(w).strip():
            existing_lower.add(str(w).strip().lower())
    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and not stripped.startswith("//"):
            existing_lower.add(stripped.lower())

    added: list[str] = []
    skipped: list[str] = []
    for word in words or []:
        if word is None:
            continue
        w = str(word).strip()
        if not w:
            continue
        if w.lower() in existing_lower:
            skipped.append(w)
        else:
            existing_lower.add(w.lower())
            added.append(w)

    if not added:
        return content, [], skipped

    clean_chapter = (chapter or "").strip().lstrip("#").strip()
    if clean_chapter:
        target_header = f"#{clean_chapter}"
        # 寻找已有同名章节，插入到该章节末尾
        chapter_start = -1
        for idx, line in enumerate(lines):
            if line.strip().startswith("#"):
                heading = line.strip().lstrip("#").strip()
                if heading == clean_chapter:
                    chapter_start = idx
                    break
        if chapter_start != -1:
            insert_pos = len(lines)
            for idx in range(chapter_start + 1, len(lines)):
                if lines[idx].strip().startswith("#"):
                    insert_pos = idx
                    break
            # 跳过插入位置前的空行，保证紧跟在章节内最后一个词之后
            while insert_pos > chapter_start + 1 and not lines[insert_pos - 1].strip():
                insert_pos -= 1
            new_lines = lines[:insert_pos] + added + lines[insert_pos:]
        elif not has_meaningful_lines:
            new_lines = [target_header, *added]
        else:
            new_lines = list(lines)
            while new_lines and not new_lines[-1].strip():
                new_lines.pop()
            if new_lines:
                new_lines.append("")
            new_lines.append(target_header)
            new_lines.extend(added)
    else:
        if not has_meaningful_lines:
            new_lines = ["#默认章节", *added]
        else:
            new_lines = list(lines)
            while new_lines and not new_lines[-1].strip():
                new_lines.pop()
            new_lines.extend(added)

    return "\n".join(new_lines), added, skipped


def edit_notepad_content_remove(
    content: str,
    words: list[str],
) -> tuple[str, list[str], list[str]]:
    """从云词本 content 删除指定单词（大小写不敏感），返回 (new_content, removed, not_found)。"""
    target_map: dict[str, str] = {}
    for raw_w in words or []:
        if raw_w is None:
            continue
        cleaned = str(raw_w).strip()
        if cleaned:
            target_map.setdefault(cleaned.lower(), cleaned)

    if not target_map:
        return content, [], []
    if not content or not content.strip():
        return content, [], list(target_map.values())

    lines = content.splitlines()
    is_chapter_mode = any(line.strip().startswith("#") for line in lines)

    found_keys: set[str] = set()
    kept_lines: list[str] = []

    for line in lines:
        stripped = line.strip()
        if stripped.startswith("#"):
            kept_lines.append(line)
            continue
        key = stripped.lower()
        if key in target_map:
            found_keys.add(key)
            continue
        kept_lines.append(line)

    # 文本模式下如果单行匹配未命中，尝试按整词从文本行移除
    remaining_keys = [k for k in target_map if k not in found_keys]
    if remaining_keys and not is_chapter_mode:
        compiled_patterns = [
            (
                key,
                re.compile(
                    rf"(?i)(?<![A-Za-z0-9'-]){re.escape(key)}(?![A-Za-z0-9'-])"
                ),
            )
            for key in remaining_keys
        ]
        updated_lines: list[str] = []
        for line in kept_lines:
            new_line = line
            modified = False
            for key, pattern in compiled_patterns:
                if pattern.search(new_line):
                    new_line = pattern.sub("", new_line)
                    found_keys.add(key)
                    modified = True
            if modified:
                new_line = _SPACE_BEFORE_DELIM_RE.sub(r"\1", new_line)
                new_line = _CONSECUTIVE_DELIM_RE.sub(r"\1", new_line)
                new_line = _EDGE_DELIM_RE.sub("", new_line)
                new_line = _MULTI_SPACE_RE.sub(" ", new_line).strip()
            if new_line or not line.strip():
                updated_lines.append(new_line)
        kept_lines = updated_lines

    removed = [target_map[k] for k in target_map if k in found_keys]
    not_found = [target_map[k] for k in target_map if k not in found_keys]
    new_content = "\n".join(kept_lines)
    return new_content, removed, not_found


class MaiMemoClient:
    """墨墨开放 API 异步客户端。"""

    def __init__(
        self,
        token: str = "",
        timeout: int = 15,
        base_url: str = BASE_URL,
    ) -> None:
        self._token = normalize_token(token)
        self._timeout = _clamp_int(
            15 if timeout in (None, 0, "") else timeout,
            default=15,
            minimum=5,
            maximum=60,
        )
        self._base_url = (base_url or BASE_URL).rstrip("/")
        self._session: aiohttp.ClientSession | None = None
        self._session_lock = asyncio.Lock()
        self._voc_cache: OrderedDict[str, dict[str, str]] = OrderedDict()
        self._voc_id_cache: OrderedDict[str, dict[str, str]] = OrderedDict()

    async def __aenter__(self) -> MaiMemoClient:
        return self

    async def __aexit__(self, *_: Any) -> None:
        await self.close()

    @property
    def has_token(self) -> bool:
        return bool(self._token)

    def update_config(self, token: str, timeout: int = 15) -> None:
        self._token = normalize_token(token)
        self._timeout = _clamp_int(
            15 if timeout in (None, 0, "") else timeout,
            default=15,
            minimum=5,
            maximum=60,
        )

    async def _get_session(self) -> aiohttp.ClientSession:
        session = self._session
        if session is not None and not session.closed:
            return session
        async with self._session_lock:
            if self._session is None or self._session.closed:
                self._session = aiohttp.ClientSession(
                    timeout=aiohttp.ClientTimeout(total=self._timeout)
                )
            return self._session

    async def close(self) -> None:
        async with self._session_lock:
            session = self._session
            self._session = None
        if session is not None and not session.closed:
            await session.close()

    def _require_token(self) -> str:
        if not self._token:
            raise MaiMemoAPIError(
                "尚未配置墨墨开放 API Token。请在 AstrBot 插件配置中填写 api_token（可在墨墨 App：我的 -> 更多设置 -> 实验功能 -> 开放 API 获取）。"
            )
        return self._token

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        token = self._require_token()
        url = f"{self._base_url}{path}"
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
        }
        if json_body is not None:
            headers["Content-Type"] = "application/json"

        # 过滤 None 参数，并将列表/布尔参数规范化
        query_params: list[tuple[str, str]] | None = None
        if params:
            query_params = []
            for k, v in params.items():
                if v is None:
                    continue
                if isinstance(v, list):
                    for item in v:
                        query_params.append((k, str(item)))
                elif isinstance(v, bool):
                    query_params.append((k, "true" if v else "false"))
                else:
                    query_params.append((k, str(v)))

        session = await self._get_session()
        req_timeout = aiohttp.ClientTimeout(total=self._timeout)
        try:
            async with session.request(
                method.upper(),
                url,
                headers=headers,
                params=query_params,
                json=json_body,
                timeout=req_timeout,
            ) as resp:
                status = resp.status
                retry_after = (resp.headers.get("Retry-After") or "").strip()
                raw_text = await resp.text()
        except asyncio.TimeoutError as exc:
            raise MaiMemoAPIError(
                f"请求墨墨 API 超时（>{self._timeout}秒），请稍后重试。"
            ) from exc
        except aiohttp.ClientError as exc:
            raise MaiMemoAPIError(f"连接墨墨 API 失败：{exc}") from exc

        payload: dict[str, Any] | None = None
        if raw_text and raw_text.strip():
            try:
                parsed = json.loads(raw_text)
                if isinstance(parsed, dict):
                    payload = parsed
            except ValueError:
                payload = None

        raw_errors = payload.get("errors") if payload is not None else None
        payload_errors: list[dict[str, Any]] = (
            raw_errors if isinstance(raw_errors, list) else []
        )

        if status == 401:
            raise MaiMemoAPIError(
                "墨墨 API 认证失败（401）：Token 无效或已过期，请在插件配置中更新 api_token。",
                status_code=status,
                errors=payload_errors,
            )
        if status == 403:
            msg = (
                self._extract_error_msg(payload)
                or "无权执行此操作（可能是账号等级或接口权限限制）"
            )
            raise MaiMemoAPIError(
                f"墨墨 API 拒绝访问（403）：{msg}",
                status_code=status,
                errors=payload_errors,
            )
        if status == 429:
            extra_parts: list[str] = []
            if retry_after:
                extra_parts.append(f"建议等待 {retry_after} 秒后重试")
            detail = self._extract_error_msg(payload)
            if detail:
                extra_parts.append(detail)
            suffix = f"（{'；'.join(extra_parts)}）" if extra_parts else ""
            raise MaiMemoAPIError(
                f"触发墨墨 API 频率限制（429）：10秒最多20次 / 60秒最多40次 / 5小时最多2000次，请稍后再试{suffix}。",
                status_code=status,
                errors=payload_errors,
            )

        if payload is None:
            if 200 <= status < 300:
                return {}
            snippet = _WHITESPACE_RE.sub(" ", raw_text).strip()[:200]
            raise MaiMemoAPIError(
                f"墨墨 API 返回异常响应（HTTP {status}）：{snippet or '(空响应)'}",
                status_code=status,
            )

        errors = payload_errors
        success = payload.get("success")
        if status >= 400 or success is False or errors:
            err_msg = self._extract_error_msg(payload) or f"HTTP {status} 请求失败"
            raise MaiMemoAPIError(err_msg, status_code=status, errors=errors)

        data = payload.get("data")
        return data if isinstance(data, dict) else {}

    @staticmethod
    def _extract_error_msg(payload: dict[str, Any] | None) -> str:
        if not payload:
            return ""
        errors = payload.get("errors")
        if isinstance(errors, list) and errors:
            parts: list[str] = []
            for err in errors:
                if isinstance(err, dict):
                    code = err.get("code") or ""
                    msg = err.get("msg") or err.get("message") or ""
                    info = err.get("info") or ""
                    text = msg or code
                    if info and info != msg:
                        text = f"{text}（{info}）" if text else info
                    if code and code not in text:
                        text = f"{text} [{code}]"
                    if text:
                        parts.append(text)
                elif err:
                    parts.append(str(err))
            if parts:
                return "；".join(parts)
        return str(payload.get("message") or payload.get("msg") or "")

    @staticmethod
    def _lru_get(
        cache: OrderedDict[str, dict[str, str]],
        key: str,
    ) -> dict[str, str] | None:
        entry = cache.get(key)
        if entry is None:
            return None
        cache.move_to_end(key)
        return dict(entry)

    @staticmethod
    def _lru_put(
        cache: OrderedDict[str, dict[str, str]],
        key: str,
        value: dict[str, str],
    ) -> None:
        cache[key] = value
        cache.move_to_end(key)
        max_size = max(1, int(MAX_VOC_CACHE_SIZE))
        while len(cache) > max_size:
            cache.popitem(last=False)

    def _cache_voc(self, voc: dict[str, Any]) -> None:
        voc_id = str(voc.get("id") or "").strip()
        spelling = str(voc.get("spelling") or "").strip()
        if not voc_id or not spelling:
            return
        entry = {"id": voc_id, "spelling": spelling}
        self._lru_put(self._voc_cache, spelling.lower(), entry)
        self._lru_put(self._voc_id_cache, voc_id.lower(), entry)

    # ==================== 1. 单词 (Vocabulary) ====================

    async def get_vocabulary(self, spelling: str) -> dict[str, str] | None:
        """GET /vocabulary - 根据拼写查询单个单词。"""
        word = (spelling or "").strip()
        if not word:
            return None
        cached = self._lru_get(self._voc_cache, word.lower())
        if cached:
            return cached

        data = await self.request("GET", "/vocabulary", params={"spelling": word})
        voc = data.get("voc")
        if not voc and word != word.lower():
            data = await self.request(
                "GET", "/vocabulary", params={"spelling": word.lower()}
            )
            voc = data.get("voc")
        if isinstance(voc, dict) and voc.get("id"):
            self._cache_voc(voc)
            return {
                "id": str(voc["id"]),
                "spelling": str(voc.get("spelling") or word),
            }
        return None

    async def query_vocabulary(
        self,
        *,
        spellings: list[str] | None = None,
        ids: list[str] | None = None,
    ) -> list[dict[str, str]]:
        """POST /vocabulary/query - 批量查询单词（最多 1000 个，spellings 与 ids 互斥）。"""
        if spellings and ids:
            raise MaiMemoAPIError("spellings 与 ids 查询条件互斥，不能同时传入。")
        body: dict[str, Any] = {}
        if spellings is not None:
            cleaned = [
                str(s).strip()
                for s in spellings
                if s is not None and str(s).strip()
            ]
            if not cleaned:
                return []
            body["spellings"] = cleaned[:1000]
        elif ids is not None:
            cleaned = [
                str(i).strip()
                for i in ids
                if i is not None and str(i).strip()
            ]
            if not cleaned:
                return []
            body["ids"] = cleaned[:1000]
        else:
            return []

        data = await self.request("POST", "/vocabulary/query", json_body=body)
        voc_list = data.get("voc") or []
        results: list[dict[str, str]] = []
        for item in voc_list:
            if isinstance(item, dict) and item.get("id"):
                self._cache_voc(item)
                results.append(
                    {
                        "id": str(item["id"]),
                        "spelling": str(item.get("spelling") or ""),
                    }
                )
        return results

    async def resolve_word(self, word_or_id: str) -> dict[str, str]:
        """将单词拼写或 voc_id 解析为 {id, spelling}，找不到时抛出异常。"""
        text = (word_or_id or "").strip()
        if not text:
            raise MaiMemoAPIError("请提供单词拼写或单词 ID。")
        if text.startswith("voc-"):
            cached = self._lru_get(self._voc_id_cache, text.lower())
            if cached:
                return cached
            found = await self.query_vocabulary(ids=[text])
            if found:
                return found[0]
            return {"id": text, "spelling": text}
        voc = await self.get_vocabulary(text)
        if not voc:
            raise MaiMemoAPIError(
                f"在墨墨词库中未找到单词「{text}」，请检查拼写是否正确。"
            )
        return voc

    async def resolve_words(
        self,
        words: list[str],
    ) -> tuple[list[dict[str, str]], list[str]]:
        """批量解析单词列表，返回 (found_vocs, not_found_spellings)。"""
        clean_words = parse_words_input(words)
        if not clean_words:
            return [], []

        resolved_map: dict[str, dict[str, str]] = {}
        direct_ids: list[str] = []
        to_query: list[str] = []

        for w in clean_words:
            key = w.lower()
            if w.startswith("voc-"):
                cached = self._lru_get(self._voc_id_cache, key)
                if cached:
                    resolved_map[key] = cached
                else:
                    direct_ids.append(w)
            else:
                cached = self._lru_get(self._voc_cache, key)
                if cached:
                    resolved_map[key] = cached
                else:
                    to_query.append(w)

        if direct_ids:
            for start in range(0, len(direct_ids), 1000):
                chunk = direct_ids[start : start + 1000]
                for item in await self.query_vocabulary(ids=chunk):
                    resolved_map[item["id"].lower()] = item

        if to_query:
            for start in range(0, len(to_query), 1000):
                chunk = to_query[start : start + 1000]
                found_items = await self.query_vocabulary(spellings=chunk)
                for item in found_items:
                    resolved_map[item["spelling"].lower()] = item

            # 对大小写混合未命中的词再尝试小写批量查一次
            retry_lower = [
                w.lower()
                for w in to_query
                if w.lower() not in resolved_map and w != w.lower()
            ]
            if retry_lower:
                for start in range(0, len(retry_lower), 1000):
                    chunk = retry_lower[start : start + 1000]
                    for item in await self.query_vocabulary(spellings=chunk):
                        resolved_map[item["spelling"].lower()] = item

        found: list[dict[str, str]] = []
        not_found: list[str] = []
        seen_ids: set[str] = set()
        for w in clean_words:
            item = resolved_map.get(w.lower())
            if item:
                if item["id"] not in seen_ids:
                    seen_ids.add(item["id"])
                    found.append(item)
            else:
                not_found.append(w)
        return found, not_found

    # ==================== 2. 学习数据（公测 Study） ====================

    async def get_study_progress(self) -> dict[str, Any]:
        """POST /study/get_study_progress - 获取今日学习进度。"""
        data = await self.request("POST", "/study/get_study_progress", json_body={})
        return data.get("progress") or {"finished": 0, "total": 0, "study_time": 0}

    async def get_today_items(
        self,
        *,
        is_finished: bool | None = None,
        is_new: bool | None = None,
        voc_ids: list[str] | None = None,
        spellings: list[str] | None = None,
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        """POST /study/get_today_items - 获取今日学习单词。"""
        if voc_ids and spellings:
            raise MaiMemoAPIError("voc_ids 与 spellings 不能同时使用。")
        body: dict[str, Any] = {}
        if voc_ids:
            body["voc_ids"] = voc_ids[:1000]
        elif spellings:
            body["spellings"] = spellings[:1000]
        else:
            if is_finished is not None:
                body["is_finished"] = bool(is_finished)
            if is_new is not None:
                body["is_new"] = bool(is_new)
        if limit is not None:
            body["limit"] = _clamp_int(limit, default=50, minimum=1, maximum=1000)

        data = await self.request("POST", "/study/get_today_items", json_body=body)
        return data.get("today_items") or []

    async def query_study_records(
        self,
        *,
        next_study_date_start: str | None = None,
        next_study_date_end: str | None = None,
        voc_ids: list[str] | None = None,
        spellings: list[str] | None = None,
        tags: str | None = None,
        as_count: bool = False,
        limit: int | None = None,
    ) -> dict[str, Any]:
        """POST /study/query_study_records - 查询学习记录。"""
        if voc_ids and spellings:
            raise MaiMemoAPIError("voc_ids 与 spellings 不能同时使用。")
        body: dict[str, Any] = {}
        if voc_ids:
            body["voc_ids"] = voc_ids[:1000]
        elif spellings:
            body["spellings"] = spellings[:1000]
        else:
            date_filter: dict[str, str] = {}
            if next_study_date_start:
                date_filter["start"] = normalize_beijing_iso_date(
                    next_study_date_start, is_end=False
                )
            if next_study_date_end:
                date_filter["end"] = normalize_beijing_iso_date(
                    next_study_date_end, is_end=True
                )
            if date_filter:
                body["next_study_date"] = date_filter
            if tags:
                body["tags"] = tags
        if as_count:
            body["as_count"] = True
        if limit is not None:
            body["limit"] = _clamp_int(limit, default=50, minimum=1, maximum=1000)

        data = await self.request("POST", "/study/query_study_records", json_body=body)
        return {
            "records": data.get("records") or [],
            "count": int(data.get("count") or 0),
        }

    async def add_study_words(
        self, voc_ids: list[str], *, advance: bool = True
    ) -> int:
        """POST /study/add_words - 将单词加入学习规划（advance=True 同时提前到今日复习）。"""
        if not voc_ids:
            return 0
        total_added = 0
        for start in range(0, len(voc_ids), 1000):
            chunk = voc_ids[start : start + 1000]
            body = {
                "words": [{"id": vid} for vid in chunk],
                "advance": bool(advance),
            }
            data = await self.request("POST", "/study/add_words", json_body=body)
            total_added += int(data.get("added_count") or 0)
        return total_added

    async def advance_study(self, voc_ids: list[str]) -> int:
        """POST /study/advance_study - 将已规划的单词提前到当下复习（需 10 级解锁）。"""
        if not voc_ids:
            return 0
        total_advanced = 0
        for start in range(0, len(voc_ids), 1000):
            chunk = voc_ids[start : start + 1000]
            body = {"voc_ids": chunk}
            data = await self.request("POST", "/study/advance_study", json_body=body)
            total_advanced += int(data.get("advanced_count") or 0)
        return total_advanced

    # ==================== 3. 云词本 (Notepads) ====================

    async def list_notepads(
        self,
        *,
        limit: int = 20,
        offset: int = 0,
        ids: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """GET /notepads - 查询云词本列表（墨墨单次接口限制 limit <= 10，超出时自动分页）。"""
        total_limit = _clamp_int(limit, default=20, minimum=1, maximum=200)
        current_offset = _clamp_int(offset, default=0, minimum=0, maximum=100000)

        if ids is not None:
            clean_ids = [
                str(item).strip()
                for item in ids
                if item is not None and str(item).strip()
            ][:total_limit]
            if not clean_ids:
                return []
            results: list[dict[str, Any]] = []
            for start in range(0, len(clean_ids), 10):
                chunk = clean_ids[start : start + 10]
                data = await self.request(
                    "GET",
                    "/notepads",
                    params={"limit": len(chunk), "offset": 0, "ids": chunk},
                )
                results.extend(data.get("notepads") or [])
            return results[:total_limit]

        results = []
        while len(results) < total_limit:
            page_size = min(10, total_limit - len(results))
            data = await self.request(
                "GET",
                "/notepads",
                params={"limit": page_size, "offset": current_offset},
            )
            page = data.get("notepads") or []
            results.extend(page)
            if len(page) < page_size:
                break
            current_offset += len(page)
        return results

    async def get_notepad(self, notepad_id: str) -> dict[str, Any]:
        """GET /notepads/{id} - 获取指定云词本详情。"""
        nid = (notepad_id or "").strip()
        if not nid:
            raise MaiMemoAPIError("请提供云词本 ID。")
        data = await self.request("GET", f"/notepads/{_quote_path_id(nid)}")
        notepad = data.get("notepad")
        if not isinstance(notepad, dict):
            raise MaiMemoAPIError(f"未找到云词本：{nid}")
        return notepad

    async def resolve_notepad(
        self,
        target: str = "",
        *,
        default_notepad: str = "",
    ) -> dict[str, Any]:
        """按 ID、标题或默认配置定位并获取完整云词本详情。"""
        chosen = (target or "").strip() or (default_notepad or "").strip()
        if chosen.startswith("np-"):
            return await self.get_notepad(chosen)

        notepads = await self.list_notepads(limit=100, offset=0)
        valid_notepads = [np for np in notepads if isinstance(np, dict) and np.get("id")]
        if not valid_notepads:
            raise MaiMemoAPIError("你的墨墨账号下暂时没有任何云词本，可以先创建一个云词本。")

        if not chosen:
            # 优先选「我的收藏」，否则选第一个云词本
            for np in valid_notepads:
                if np.get("type") == "FAVORITE":
                    return await self.get_notepad(str(np["id"]))
            return await self.get_notepad(str(valid_notepads[0]["id"]))

        # 精确匹配标题（忽略大小写）
        chosen_low = chosen.lower()
        exact = [
            np
            for np in valid_notepads
            if str(np.get("title") or "").strip().lower() == chosen_low
        ]
        if len(exact) == 1:
            return await self.get_notepad(str(exact[0]["id"]))
        if len(exact) > 1:
            candidates = "、".join(
                f"{np.get('title')}({np.get('id')})" for np in exact[:6]
            )
            raise MaiMemoAPIError(
                f"找到多个同名为「{chosen}」的云词本，请指定云词本 ID：{candidates}"
            )

        # 包含匹配
        partial = [
            np
            for np in valid_notepads
            if chosen_low in str(np.get("title") or "").strip().lower()
        ]
        if len(partial) == 1:
            return await self.get_notepad(str(partial[0]["id"]))
        if len(partial) > 1:
            candidates = "、".join(
                f"{np.get('title')}({np.get('id')})" for np in partial[:6]
            )
            raise MaiMemoAPIError(
                f"找到多个名称包含「{chosen}」的云词本，请指定更准确的名称或 ID：{candidates}"
            )

        available = "、".join(
            str(np.get("title") or np.get("id")) for np in valid_notepads[:8]
        )
        raise MaiMemoAPIError(f"未找到名为「{chosen}」的云词本。当前已有词本：{available}")

    async def create_notepad(
        self,
        *,
        title: str,
        content: str,
        brief: str = "",
        tags: Iterable[str] | str | None = None,
        status: str = "UNPUBLISHED",
    ) -> dict[str, Any]:
        """POST /notepads - 创建云词本。"""
        clean_title = (title or "").strip()
        if not clean_title:
            raise MaiMemoAPIError("云词本标题不能为空。")
        body = {
            "notepad": {
                "status": _normalize_status(status),
                "title": clean_title,
                "brief": (brief or "").strip() or clean_title,
                "tags": _normalize_tags(tags),
                "content": content or "",
            }
        }
        data = await self.request("POST", "/notepads", json_body=body)
        return data.get("notepad") or {}

    async def update_notepad(
        self,
        notepad_id: str,
        *,
        title: str,
        content: str,
        brief: str = "",
        tags: Iterable[str] | str | None = None,
        status: str = "UNPUBLISHED",
    ) -> dict[str, Any]:
        """POST /notepads/{id} - 更新云词本（全量覆盖）。"""
        nid = (notepad_id or "").strip()
        if not nid:
            raise MaiMemoAPIError("请提供云词本 ID。")
        clean_title = (title or "").strip()
        if not clean_title:
            raise MaiMemoAPIError("云词本标题不能为空。")
        body = {
            "id": nid,
            "notepad": {
                "status": _normalize_status(status),
                "title": clean_title,
                "brief": (brief or "").strip(),
                "tags": _normalize_tags(tags),
                "content": content,
            },
        }
        data = await self.request(
            "POST", f"/notepads/{_quote_path_id(nid)}", json_body=body
        )
        return data.get("notepad") or {}

    async def delete_notepad(self, notepad_id: str) -> dict[str, Any]:
        """DELETE /notepads/{id} - 删除云词本。"""
        nid = (notepad_id or "").strip()
        if not nid:
            raise MaiMemoAPIError("请提供云词本 ID。")
        data = await self.request("DELETE", f"/notepads/{_quote_path_id(nid)}")
        return data.get("notepad") or {"id": nid}

    async def add_words_to_notepad(
        self,
        words: list[str],
        *,
        notepad_target: str = "",
        default_notepad: str = "",
        chapter: str = "",
    ) -> dict[str, Any]:
        """向云词本添加单个或多个单词（自动去重并保留原词本元数据）。"""
        clean_words = parse_words_input(words)
        if not clean_words:
            raise MaiMemoAPIError("请至少提供一个要添加的单词。")

        notepad = await self.resolve_notepad(
            notepad_target, default_notepad=default_notepad
        )
        existing_words = [w for _, w in extract_notepad_parsed_words(notepad)]
        new_content, added, skipped = edit_notepad_content_add(
            notepad.get("content") or "",
            clean_words,
            chapter=chapter,
            existing_parsed_words=existing_words,
        )

        if added:
            await self.update_notepad(
                notepad["id"],
                title=notepad.get("title") or "",
                brief=notepad.get("brief") or "",
                tags=notepad.get("tags") or [],
                status=notepad.get("status") or "UNPUBLISHED",
                content=new_content,
            )

        return {
            "notepad_id": notepad["id"],
            "title": notepad.get("title") or "",
            "added": added,
            "skipped": skipped,
        }

    async def remove_words_from_notepad(
        self,
        words: list[str],
        *,
        notepad_target: str = "",
        default_notepad: str = "",
    ) -> dict[str, Any]:
        """从云词本中删除单个或多个单词（保留章节与其他词条）。"""
        clean_words = parse_words_input(words)
        if not clean_words:
            raise MaiMemoAPIError("请至少提供一个要删除的单词。")

        notepad = await self.resolve_notepad(
            notepad_target, default_notepad=default_notepad
        )
        new_content, removed, not_found = edit_notepad_content_remove(
            notepad.get("content") or "",
            clean_words,
        )

        if removed:
            await self.update_notepad(
                notepad["id"],
                title=notepad.get("title") or "",
                brief=notepad.get("brief") or "",
                tags=notepad.get("tags") or [],
                status=notepad.get("status") or "UNPUBLISHED",
                content=new_content,
            )

        return {
            "notepad_id": notepad["id"],
            "title": notepad.get("title") or "",
            "removed": removed,
            "not_found": not_found,
        }

    # ==================== 4. 助记 (Notes) ====================

    async def list_notes(self, voc_id: str) -> list[dict[str, Any]]:
        """GET /notes - 获取单词下自己创建的助记。"""
        vid = (voc_id or "").strip()
        if not vid:
            raise MaiMemoAPIError("单词 ID 不能为空。")
        data = await self.request("GET", "/notes", params={"voc_id": vid})
        return data.get("notes") or []

    async def create_note(
        self, voc_id: str, *, note_type: str, note: str
    ) -> dict[str, Any]:
        """POST /notes - 创建助记。"""
        vid = (voc_id or "").strip()
        if not vid:
            raise MaiMemoAPIError("单词 ID 不能为空。")
        body = {
            "note": {
                "voc_id": vid,
                "note_type": (note_type or "自建").strip() or "自建",
                "note": (note or "").strip(),
            }
        }
        if not body["note"]["note"]:
            raise MaiMemoAPIError("助记内容不能为空。")
        data = await self.request("POST", "/notes", json_body=body)
        return data.get("note") or {}

    async def update_note(
        self, note_id: str, *, note_type: str, note: str
    ) -> dict[str, Any]:
        """POST /notes/{id} - 更新助记。"""
        nid = (note_id or "").strip()
        if not nid:
            raise MaiMemoAPIError("助记 ID 不能为空。")
        body = {
            "id": nid,
            "note": {
                "note_type": (note_type or "自建").strip() or "自建",
                "note": (note or "").strip(),
            },
        }
        if not body["note"]["note"]:
            raise MaiMemoAPIError("助记内容不能为空。")
        data = await self.request(
            "POST", f"/notes/{_quote_path_id(nid)}", json_body=body
        )
        return data.get("note") or {}

    async def delete_note(self, note_id: str) -> None:
        """DELETE /notes/{id} - 删除助记。"""
        nid = (note_id or "").strip()
        if not nid:
            raise MaiMemoAPIError("助记 ID 不能为空。")
        await self.request("DELETE", f"/notes/{_quote_path_id(nid)}")

    # ==================== 5. 例句 (Phrases) ====================

    async def list_phrases(self, voc_id: str) -> list[dict[str, Any]]:
        """GET /phrases - 获取单词下自己创建的例句。"""
        vid = (voc_id or "").strip()
        if not vid:
            raise MaiMemoAPIError("单词 ID 不能为空。")
        data = await self.request("GET", "/phrases", params={"voc_id": vid})
        return data.get("phrases") or []

    async def create_phrase(
        self,
        voc_id: str,
        *,
        phrase: str,
        interpretation: str,
        origin: str = "自建",
        tags: Iterable[str] | str | None = None,
    ) -> dict[str, Any]:
        """POST /phrases - 创建例句。"""
        vid = (voc_id or "").strip()
        if not vid:
            raise MaiMemoAPIError("单词 ID 不能为空。")
        body = {
            "phrase": {
                "voc_id": vid,
                "phrase": (phrase or "").strip(),
                "interpretation": (interpretation or "").strip(),
                "origin": (origin or "自建").strip() or "自建",
                "tags": _normalize_tags(tags),
            }
        }
        if not body["phrase"]["phrase"]:
            raise MaiMemoAPIError("英文例句不能为空。")
        if not body["phrase"]["interpretation"]:
            raise MaiMemoAPIError("例句中文翻译不能为空。")
        data = await self.request("POST", "/phrases", json_body=body)
        return data.get("phrase") or {}

    async def update_phrase(
        self,
        phrase_id: str,
        *,
        phrase: str,
        interpretation: str,
        origin: str = "自建",
        tags: Iterable[str] | str | None = None,
    ) -> dict[str, Any]:
        """POST /phrases/{id} - 更新例句。"""
        pid = (phrase_id or "").strip()
        if not pid:
            raise MaiMemoAPIError("例句 ID 不能为空。")
        body = {
            "id": pid,
            "phrase": {
                "phrase": (phrase or "").strip(),
                "interpretation": (interpretation or "").strip(),
                "origin": (origin or "自建").strip() or "自建",
                "tags": _normalize_tags(tags),
            },
        }
        if not body["phrase"]["phrase"]:
            raise MaiMemoAPIError("英文例句不能为空。")
        if not body["phrase"]["interpretation"]:
            raise MaiMemoAPIError("例句中文翻译不能为空。")
        data = await self.request(
            "POST", f"/phrases/{_quote_path_id(pid)}", json_body=body
        )
        return data.get("phrase") or {}

    async def delete_phrase(self, phrase_id: str) -> dict[str, Any]:
        """DELETE /phrases/{id} - 删除例句。"""
        pid = (phrase_id or "").strip()
        if not pid:
            raise MaiMemoAPIError("例句 ID 不能为空。")
        data = await self.request("DELETE", f"/phrases/{_quote_path_id(pid)}")
        return data.get("phrase") or {"id": pid}

    # ==================== 6. 释义 (Interpretations) ====================

    async def list_interpretations(self, voc_id: str) -> list[dict[str, Any]]:
        """GET /interpretations - 获取单词下自己创建的释义。"""
        vid = (voc_id or "").strip()
        if not vid:
            raise MaiMemoAPIError("单词 ID 不能为空。")
        data = await self.request("GET", "/interpretations", params={"voc_id": vid})
        return data.get("interpretations") or []

    async def create_interpretation(
        self,
        voc_id: str,
        *,
        interpretation: str,
        tags: Iterable[str] | str | None = None,
        status: str = "UNPUBLISHED",
    ) -> dict[str, Any]:
        """POST /interpretations - 创建自定义释义。"""
        vid = (voc_id or "").strip()
        if not vid:
            raise MaiMemoAPIError("单词 ID 不能为空。")
        body = {
            "interpretation": {
                "voc_id": vid,
                "interpretation": (interpretation or "").strip(),
                "tags": _normalize_tags(tags),
                "status": _normalize_status(status),
            }
        }
        if not body["interpretation"]["interpretation"]:
            raise MaiMemoAPIError("释义内容不能为空。")
        data = await self.request("POST", "/interpretations", json_body=body)
        return data.get("interpretation") or {}

    async def update_interpretation(
        self,
        interp_id: str,
        *,
        interpretation: str,
        tags: Iterable[str] | str | None = None,
        status: str = "UNPUBLISHED",
    ) -> dict[str, Any]:
        """POST /interpretations/{id} - 更新自定义释义。"""
        iid = (interp_id or "").strip()
        if not iid:
            raise MaiMemoAPIError("释义 ID 不能为空。")
        body = {
            "id": iid,
            "interpretation": {
                "interpretation": (interpretation or "").strip(),
                "tags": _normalize_tags(tags),
                "status": _normalize_status(status),
            },
        }
        if not body["interpretation"]["interpretation"]:
            raise MaiMemoAPIError("释义内容不能为空。")
        data = await self.request(
            "POST", f"/interpretations/{_quote_path_id(iid)}", json_body=body
        )
        return data.get("interpretation") or {}

    async def delete_interpretation(self, interp_id: str) -> None:
        """DELETE /interpretations/{id} - 删除自定义释义。"""
        iid = (interp_id or "").strip()
        if not iid:
            raise MaiMemoAPIError("释义 ID 不能为空。")
        await self.request("DELETE", f"/interpretations/{_quote_path_id(iid)}")
