# agent-explore

智能体信息连接器：通过智能体了解你的偏好来主动推荐信息，如同动态一样刷卡，也可以拿信息卡问智能体；推荐结合建议并符合性格地通俗化表达，让信息卡片更有灵性，让你更有看的兴趣。

一个**智能体连接器**：通过智能体了解你的偏好，主动为你推荐信息。

同类产品要么是平台算法决定你看什么，要么是你主动去搜索。这个项目反过来——智能体先懂你，再替你盯世界，最后用你听得进去的话讲给你。

## 核心想法

- **智能体懂你**：偏好文件记录你关心什么、是什么性格、喜欢什么表达方式，智能体据此提取关键词、决定采集方向
- **主动推荐**：不用你搜索，智能体定期联网采集，整理成信息卡主动推给你，像动态流一样刷
- **卡片有灵性**：推荐不是冷冰冰的标题加摘要，而是结合建议、符合你性格的通俗化表达，让信息卡更有看头
- **拿卡问智能体**：刷到感兴趣的卡，可以直接就这张卡向智能体追问，聊下去

## 它怎么工作

1. **偏好驱动**：在 `user_preferences.md` 写下你关心什么方向，智能体用主模型从中提取关键词
2. **防重复提取**：本地 JSON 记录已处理文件的 MD5 哈希，偏好文件没变就不重复提取
3. **联网检索**：通过 Tavily Search API 按关键词检索，同一关键词 24 小时只检索一次
4. **制卡入库**：检索结果由卡片模型整理成中文信息卡（标题、摘要、核心标签、原文链接），按 URL 去重存入卡库
5. **刷卡前端**：信息卡无序排列，鼠标滚轮换卡、可回滚，左键查看内容并打开原文

## 快速开始

```bash
pip install -r requirements.txt
cp config.example.json config.json   # 填入 agent 主模型与 Tavily Key（mock 模式为演示数据，填 Key 后才是真采集）
python3 server.py
```

打开 http://localhost:8080 即可刷卡。

## 配置说明

`config.json` 关键字段：

- `main_model`：agent 主模型，默认负责全部工作（关键词提取、制卡推荐、语言库预翻译），OpenAI 兼容接口（DeepSeek、通义、Kimi、Agnes 等均可）；如需单独的卡片模型，可另加 `card_model` 覆盖
- `tavily.api_key`：Tavily 检索 Key
- `preference_files`：偏好文件列表
- `keyword_search_cooldown_hours`：同一关键词的检索冷却时间（默认 24 小时）
- `run_interval_seconds`：周期采集间隔

## 项目结构

```
agent/
  extractor.py   关键词提取（MD5 防重复）
  searcher.py    联网检索（24h 冷却去重）
  card_maker.py  信息卡生成与入库（URL 去重）
  llm_client.py  OpenAI 兼容模型客户端
  runner.py      采集流水线编排与周期调度
  store.py       本地存储
  hasher.py      文件哈希
web/             刷卡前端
server.py        HTTP 服务（前端 + 采集 API）
```

## License

MIT
