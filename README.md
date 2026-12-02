<p align="center">
  <img src="logo.png" width="160" alt="墨墨背单词助手" />
</p>

# astrbot_plugin_maimemo — 墨墨背单词助手

基于墨墨背单词官方开放 API（`https://open.maimemo.com/open/api/v1/memo`）的 AstrBot 单人单词助手插件，完整覆盖官方全部 **24 个读写端点**，提供 **6 大 LLM 工具组（26 个细粒度工具）** 与 **完整指令组 + 高频快捷指令**。

## 安装方式

在 AstrBot WebUI 的 **插件管理 -> 安装插件** 中填入本仓库地址：

```text
https://github.com/maolbsMd/astrbot_plugin_maimemo
```

或手动克隆到 `AstrBot/data/plugins/astrbot_plugin_maimemo` 后重载插件。

## 配置说明

在 AstrBot WebUI 的插件管理中配置：

- `api_token`：墨墨开放 API Token（墨墨 App：`我的 -> 更多设置 -> 实验功能 -> 开放 API` 获取，仅填 Token 本体）<img width="1186" height="1188" alt="a94d58aa3f02e32a4fe61ae6c14baa51" src="https://github.com/user-attachments/assets/6dd30715-3060-49d7-850a-39998a3528a8" /><img width="1188" height="1067" alt="4a590b8047bd617995bd4d163cc02fea" src="https://github.com/user-attachments/assets/2b8065c4-dd70-4efd-be0a-31a7e1a52660" /><img width="1143" height="936" alt="078ef981011a73f3d2c2edaf2b267b88" src="https://github.com/user-attachments/assets/44bbfa4a-aba0-47b4-b5a9-da2cbec514ba" />



- `default_notepad`：默认云词本名称或 ID（留空自动定位「我的收藏」或第一个云词本）
- `default_advance_on_add`：添加单词到学习规划时是否默认提前到今日复习（默认 `true`，无账号等级限制）
- `allow_write`：是否允许写入与删除操作（关闭进入只读模式）
- `allow_delete_notepad`：是否允许删除整个云词本
- `private_only` / `allowed_users`：私聊限制与单人白名单
- `request_timeout`：API 单次请求超时时间（秒，默认 `15`，建议 `5–60`）
- `tool_groups`：按工具组独立开关 `vocabulary` / `study` / `notepad` / `note` / `phrase` / `interpretation`

## LLM 工具组（26 个）

| 工具组 | 工具名 | 能力 |
| :--- | :--- | :--- |
| **词汇 (`vocabulary`)** | `maimemo_lookup_word` | 查单词收录状态 + 可选学习记录/释义/助记/例句 |
| | `maimemo_batch_lookup_words` | 批量查词（最多 1000 个） |
| **学习 (`study`)** | `maimemo_get_study_progress` | 获取今日学习进度与时长 |
| | `maimemo_get_today_words` | 获取今日学习单词列表（支持完成/新学筛选） |
| | `maimemo_query_study_records` | 查询学习记录、规划总量、未来复习排期、顽固词 (`STICKING`) |
| | `maimemo_add_words_to_study` | 将单个/多个单词加入学习规划并可选提前至今日复习 |
| | `maimemo_advance_words_review` | 将已规划的单个/多个单词提前到当下复习（需 10 级） |
| **云词本 (`notepad`)** | `maimemo_list_notepads` | 获取云词本列表 |
| | `maimemo_get_notepad` | 获取云词本详情与解析词表 |
| | `maimemo_create_notepad` | 创建云词本 |
| | `maimemo_update_notepad` | 更新云词本元信息或内容 |
| | `maimemo_delete_notepad` | 删除整个云词本 |
| | `maimemo_add_words_to_notepad` | 向指定/默认云词本添加单词（支持指定章节、自动去重） |
| | `maimemo_remove_words_from_notepad` | 从指定/默认云词本删除单个或多个单词 |
| **助记 (`note`)** | `maimemo_list_notes` / `maimemo_create_note` / `maimemo_update_note` / `maimemo_delete_note` | 助记增删改查 |
| **例句 (`phrase`)** | `maimemo_list_phrases` / `maimemo_create_phrase` / `maimemo_update_phrase` / `maimemo_delete_phrase` | 例句增删改查 |
| **释义 (`interpretation`)** | `maimemo_list_interpretations` / `maimemo_create_interpretation` / `maimemo_update_interpretation` / `maimemo_delete_interpretation` | 自定义释义增删改查 |

## 指令使用

### 高频快捷指令
- `/添加单词 abandon apple`（别名 `/加词`）— 加入学习规划并提前至今日复习
- `/删除单词 abandon [@我的收藏]`（别名 `/删词`）— 从默认或指定云词本删除单词
- `/提前复习 abandon` — 将已规划单词提前到当下复习
- `/今日进度`（别名 `/背词进度`）— 查看今日背词进度
- `/今日单词 [todo|done|new|review] [数量]` — 查看今日学习单词
- `/查词 abandon` — 查看单词完整信息

### 主指令组 `/墨墨`（别名 `/mm`、`/maimemo`）
- `/mm 帮助` — 查看完整指令说明
- `/mm 进度` / `/mm 今日` / `/mm 顽固词 [数量]` / `/mm 记录 <count|日期|单词>`
- `/mm 添加单词 <单词...>` / `/mm 规划单词 <单词...>` / `/mm 提前复习 <单词...>` / `/mm 查词 <单词>`
- `/mm 词本 列表 | 查看 [词本] | 新建 <标题|简介|单词> | 更新 | 加词 | 删词 | 删除`
- `/mm 助记 查看 <词> | 添加 <词 内容|类型> | 更新 <ID 内容|类型> | 删除 <ID>`
- `/mm 例句 查看 <词> | 添加 <词 英文|译文|来源> | 更新 <ID 英文|译文|来源> | 删除 <ID>`
- `/mm 释义 查看 <词> | 添加 <词 释义> | 更新 <ID 释义> | 删除 <ID>`
