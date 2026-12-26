# 真实教材验证语料（eval_materials）

本目录保存用于**真实教材验证**的公开教材章节纯文本，均来自可公开访问的开源教材，抓取时去除了网页导航与样式，转换为连续自然文本，**没有**人为添加「定义：」「核心概念：」「先修知识：」等结构化标记——用于验证系统在未知、未预处理教材上的真实抽取与建课能力。

| 文件 | 来源教材 | 章节 | 许可 | 抓取方式 |
|---|---|---|---|---|
| `openstax_principles-economics-2e_ch1-2.txt` | Principles of Economics 2e（OpenStax） | Chapter 1–2（1.1–1.4、2.1–2.3 共 7 节） | CC BY 4.0 | `python backend/fetch_openstax.py principles-economics-2e 1 2 --out ...` |
| `openstax_psychology-2e_ch1.txt` | Psychology 2e（OpenStax） | Chapter 1（1.1–1.4 共 4 节） | CC BY 4.0 | `python backend/fetch_openstax.py psychology-2e 1 --out ...` |
| `libretexts_curtis-irvine_micro_ch1-2.txt` | Principles of Microeconomics (Curtis and Irvine)，LibreTexts / Lyryx | Chapter 1–2（1.1–1.5、2.1–2.3 共 8 节） | CC BY-NC-SA 4.0 | `python backend/fetch_libretexts.py --out ...` |

**备用/探索语料**（已抓取并保留来源元数据，`run_llm_validation.py` 最终轮未使用；可用于后续扩展真实教材评测，不作为本轮报告数据来源）：

| 文件 | 来源教材 | 章节 | 许可 |
|---|---|---|---|
| `openstax_principles-economics-3e_ch1-2.txt` | Principles of Economics 3e（OpenStax） | Chapter 1–2 | CC BY 4.0 |
| `openstax_principles-microeconomics-2e_ch1-2.txt` | Principles of Microeconomics 2e（OpenStax） | Chapter 1–2 | CC BY 4.0 |
| `openstax_introduction-business_ch1-2.txt` | Introduction to Business（OpenStax） | Chapter 1–2 | CC BY 4.0 |

（上述三份的抓取命令与来源 URL 见各自 `.meta.json`；备用语料未将结果写入 `docs/LLM真实验证报告.md`。）

说明：

- 抓取时间：2026-12-26；OpenStax 内容通过其公开站点 `openstax.org` 的章节接口获得；LibreTexts 通过 `socialsci.libretexts.org` 页面获得；原始页面 URL 与抓取元数据记录在同名 `.meta.json` 文件中。
- 每个文本文件开头保留书名与许可/来源说明；正文保留章节编号标题（如 `1.1 What Is Economics, and Why Is It Important?`），无其他人工结构化标记。
- 语料仅用于教学研究中的真实文本验证与人工质量审查，版权归原作者/出版方所有，遵循对应 CC 许可；如需再分发请保留署名与许可声明。
- 评测结果见 `docs/LLM真实验证报告.md` 与 `docs/llm_validation_results.json`；重新运行：配置 LLM 环境变量后执行 `python -X utf8 backend/run_llm_validation.py`。
