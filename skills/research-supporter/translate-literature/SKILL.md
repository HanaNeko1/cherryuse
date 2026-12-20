---
name: translate-literature
description: Faithfully translate complete medical or scientific literature into Chinese and deliver verified Word documents. Use when the user asks to translate one paper, multiple papers, PDFs, DOCX files, text files, folders, ZIP archives, or tar archives; requests full-text translation, bilingual paragraph alignment, translation plus plain-language explanation, or batch literature translation; or explicitly wants translation without the source being summarized or shortened.
---

# Translate Literature

Translate every requested source completely. Never replace translation with a summary.

## Required mode gate

If the user has not already selected a mode, stop before translating and ask them to choose:

1. **纯全文翻译**：只交付完整中文译文。
2. **全文翻译＋整体讲解**：完整译文之后附整体白话讲解。
3. **中英逐段对照**：每段原文后紧跟对应中文译文。
4. **分节翻译＋分节讲解**：每节完整翻译后紧跟本节白话讲解。

Accept either the number or mode name. Do not ask again when the request already makes the choice clear. For a batch, ask for one default mode and allow overrides by item number or relative path.

Read [references/mode-contracts.md](references/mode-contracts.md) before translating. Follow only the selected mode's additions; all modes retain the complete-translation contract.

## Inputs

Accept:

- Individual or multiple `.pdf`, `.docx`, `.txt`, and `.md` files.
- A directory containing supported files at any depth.
- `.zip`, `.tar`, `.tar.gz`, and `.tgz` archives.

Ask the user to repackage `.rar` or `.7z` inputs as ZIP. Do not recursively unpack an archive found inside another submitted archive; record it as requiring user action.

For PDFs, use the PDF skill to extract and inspect content. If a PDF lacks an extractable text layer, use OCR. For Word creation, use the Documents skill and follow its render-and-verify workflow.

## Single-document workflow

1. Confirm the selected mode.
2. Inventory the source before translating: title, headings, paragraph sequence, tables, figures and captions, equations, appendices, citations, and reference list.
3. Extract the complete source. Mark illegible text as `【原文无法辨认】`; never reconstruct it by guessing.
4. Translate in source order. Preserve paragraph boundaries unless a sentence is split only by page layout.
5. Apply the selected mode contract.
6. Build a cleanly reflowed `.docx`; do not overwrite the source.
7. Compare the output against the inventory and confirm that every translatable unit is present.
8. Render the DOCX and inspect headings, Chinese fonts, tables, captions, equations, pagination, and bilingual alignment when applicable.
9. Deliver only the final DOCX unless the user asks for working files.

Name the output `<source-stem>_<mode-name>_中文翻译.docx`.

## Faithfulness contract

- Translate the title, abstract, body, table text, text visible in figures when legible, captions, footnotes, and appendices.
- Preserve heading order, paragraph order, equation content, statistical symbols, units, citation markers, and cross-references.
- Keep the reference list unchanged, including article titles. Do not translate or normalize references unless explicitly requested.
- Do not omit, compress, summarize, merge, silently correct, or add claims.
- Preserve uncertainty, hedging, negation, comparison direction, and distinction between association and causation.
- On first use, render a specialized term as `中文名称（English full term，abbreviation）` when an English full form or abbreviation exists. Use one consistent Chinese term thereafter.
- Preserve numbers exactly. Recheck decimal points, minus signs, confidence intervals, P values, units, group labels, table denominators, and superscripts.
- When the source itself appears inconsistent, translate it faithfully and add a clearly separated translator note only if needed to prevent misunderstanding.

## Batch workflow

Run the deterministic preflight before translating:

```bash
python scripts/prepare_batch.py prepare \
  --input "/path/to/input-or-folder" \
  --work-dir "/path/to/batch-work"
```

Repeat `--input` for multiple independent inputs. The script safely extracts supported archives, mirrors directory structure, computes SHA-256 hashes, detects exact duplicates, and writes `batch_manifest.json` plus `batch_manifest.csv`.

Then:

1. Show the user the document count, numbered relative paths, readable state, duplicates, and problems.
2. Ask for the batch default mode if it was not supplied, plus optional per-document overrides.
3. Record modes in the manifest. Translate only canonical items whose status is `待处理`.
4. After each document, atomically update its checkpoint:

```bash
python scripts/prepare_batch.py mark \
  --manifest "/path/to/batch-work/batch_manifest.json" \
  --id 3 \
  --status completed \
  --output "translated/subfolder/paper_纯全文翻译_中文翻译.docx"
```

5. Continue after individual unreadable, unsupported, encrypted, or failed files. Never discard completed outputs.
6. Put each translated DOCX under `translated/`, mirroring the canonical source's relative directory.
7. Create `批量翻译总目录.docx` with item number, source path, detected title when available, selected mode, Chinese status, output path, duplicate mapping, and failure reason.
8. Render and inspect the index plus every final DOCX.
9. Package `批量翻译总目录.docx` and `translated/` into one ZIP. Do not include extraction directories, manifests, OCR intermediates, or debug artifacts in the delivered ZIP.

For an exact duplicate, translate only the canonical first occurrence. List every duplicate source path in the index and point it to the canonical output.

## Resume and failure rules

- Reuse an existing manifest when rerunning the same work directory. Preserve `已完成` items whose recorded output still exists.
- Continue with other items after `无法读取`, `格式不支持`, `处理失败`, or `需要用户补充文件`.
- Never treat a corrupt, encrypted, partially extracted, or unreadable source as successfully translated.
- Do not silently skip a file. Every discovered file must appear in the manifest or the ignored-files section with a reason.
- Do not claim completion until the source inventory, translation output, rendered DOCX, and batch index agree.

## Explanation rules

Modes 2 and 4 explain for a medical professional who is new to the specific topic:

- Explain the research question, design, participants, exposure or intervention, comparator, outcomes, key results, clinical meaning, and limitations in plain Chinese.
- Explain statistics as what was compared, what the number means, how certain it is, and whether it supports causation.
- Label invented analogies or examples as `帮助理解的例子`; never present them as study observations.
- Clearly separate `作者实际报告` from `通俗解释`.
- Do not let explanations replace, interrupt, or shorten any required translation.

## Completion report

For a single paper, return the final DOCX and state the selected mode and that completeness and rendering were checked.

For a batch, return the final ZIP and briefly report total discovered, completed, duplicate, skipped, failed, and user-action-required counts. Surface any needed user action in natural language.
