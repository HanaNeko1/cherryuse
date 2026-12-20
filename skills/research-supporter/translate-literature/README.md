# Translate Literature

一个面向医学与科研文献的 Codex Skill：**先完整翻译，再按用户选择决定是否讲解**。

它解决的核心问题很简单——当用户要求“全文翻译”时，不再擅自把文章压缩成摘要，也不会用几段总结代替逐段译文。

## 主要优势

### 1. 全文翻译就是全文翻译

- 翻译标题、摘要、正文、表格、图注、附录和可辨认的图中文字。
- 保留原文顺序、标题层级、段落对应、公式、统计符号、单位和引文编号。
- 参考文献列表默认保持原样。
- 禁止静默删减、合并段落、弱化限定词，或把相关性改写成因果关系。
- 无法辨认的文字明确标记，不靠猜测补全。

### 2. 四种模式，每次明确选择

| 模式 | 输出 |
|---|---|
| 1. 纯全文翻译 | 只输出完整中文译文，不附加总结或讲解 |
| 2. 全文翻译＋整体讲解 | 完整译文之后，再解释研究问题、方法、结果、临床意义和局限 |
| 3. 中英逐段对照 | 每个原文段落后紧跟对应中文译文 |
| 4. 分节翻译＋分节讲解 | 每节完整翻译后，立即用通俗语言解释该节 |

如果用户没有选模式，Skill 必须先询问，不能自行决定。

### 3. 解释面向医学专业小白

讲解尽量回答：

- 研究到底想解决什么问题？
- 研究对象、干预或暴露、对照和结局分别是什么？
- 统计数字实际代表什么？
- 结果能否说明因果关系？
- 对临床或科研有什么意义？
- 哪些局限会影响结论？

类比和举例会标记为“帮助理解的例子”，不会伪装成论文中的真实数据。

### 4. 支持批量文献

- 单个文件、多个文件或整个文件夹。
- ZIP、tar、tar.gz、tgz 压缩包。
- 递归扫描嵌套目录并保留原目录结构。
- 使用 SHA-256 识别内容完全相同的重复文献，只翻译一次。
- 某篇文献损坏、加密或不支持时，记录原因并继续处理其他文献。
- 每篇完成后保存状态，可在长批次中断后续跑。
- 批量交付包含每篇独立 Word、处理总目录和最终 ZIP。

### 5. 把安全和可核对放在速度前面

批量预检脚本会：

- 阻止压缩包目录穿越。
- 拒绝符号链接和特殊归档条目。
- 限制异常大的归档成员数量与解压体积。
- 不覆盖原始文献。
- 为每个文件记录相对路径、格式、SHA-256、重复关系、可读状态、模式和输出位置。

## 安装

将仓库克隆到 Codex 技能目录：

```bash
git clone https://github.com/zhangxiaoxi2025/translate-literature-skill.git \
  ~/.codex/skills/translate-literature
```

如果目标目录已经存在，请先备份或改用其他目录名，不要直接覆盖自己的修改。

## 使用

在 Codex 中调用：

```text
用 $translate-literature 翻译这篇文献
```

批量示例：

```text
用 $translate-literature 翻译这个 ZIP 里的全部医学文献。
整批默认使用模式 2，methods/paper-a.pdf 改用模式 3。
```

如果请求中没有指定模式，Skill 会先显示四种模式并等待选择。

## 批量预检脚本

Skill 内置一个只负责文件准备的确定性脚本。它**不会翻译、总结或改写文献**。

```bash
python scripts/prepare_batch.py prepare \
  --input "/path/to/papers" \
  --input "/path/to/more-papers.zip" \
  --work-dir "/path/to/batch-work" \
  --default-mode 2
```

生成：

- `batch_manifest.json`：供断点续跑和状态更新使用。
- `batch_manifest.csv`：方便人工查看和核对。
- `sources/`：安全解压或复制后的受控来源副本。

逐篇完成后更新状态：

```bash
python scripts/prepare_batch.py mark \
  --manifest "/path/to/batch-work/batch_manifest.json" \
  --id 3 \
  --status completed \
  --output "translated/subfolder/paper_纯全文翻译_中文翻译.docx"
```

只有当输出文件真实存在且已经选择翻译模式时，脚本才允许标记为完成。

## 支持范围

| 类别 | 支持情况 |
|---|---|
| 文献文件 | PDF、DOCX、TXT、Markdown |
| 压缩包 | ZIP、tar、tar.gz、tgz |
| RAR、7z | 不直接保证支持，建议重新打包为 ZIP |
| 扫描 PDF | 可进入 OCR 流程，实际识别质量取决于扫描清晰度和当前运行环境 |
| Word 输出 | 需要 Codex 的文档生成与渲染能力 |
| PDF 提取 | 需要 Codex 的 PDF 提取能力 |

## 真实边界

- 这是一个 Codex 工作流 Skill，不是独立的机器翻译模型或桌面应用。
- 医学术语翻译仍可能需要专业人员复核，尤其是罕见术语、药名、量表和专业缩写。
- OCR 不能保证还原模糊、倾斜、遮挡或低分辨率页面。
- 图中嵌入文字和复杂公式的还原能力取决于源文件质量。
- “完整性检查通过”表示输出已按源文档结构核对，不代表译文无需任何人工学术审校。
- Skill 不会自动验证论文结论、参考文献真实性或研究质量；这些属于其他审查任务。

## 验证

运行标准库测试：

```bash
python scripts/test_prepare_batch.py
```

当前测试覆盖：

- ZIP 目录穿越攻击。
- tar 符号链接。
- ZIP/tar 正常嵌套目录解压。
- 同名重复文献识别。
- 损坏文献不阻断整批任务。
- DOCX 容器检查。
- 断点续跑。
- “已完成”状态必须对应真实输出文件。

## 仓库结构

```text
translate-literature/
├── SKILL.md
├── agents/
│   └── openai.yaml
├── references/
│   └── mode-contracts.md
└── scripts/
    ├── prepare_batch.py
    └── test_prepare_batch.py
```

核心翻译规则见 [`SKILL.md`](SKILL.md)，四种模式的详细输出契约见 [`references/mode-contracts.md`](references/mode-contracts.md)。
