# Desktop → Agent CLI · INDEX

## Workspace
- ABS: D:\DesktopAgent\extensions\user\talk_studio
- Instruction library: D:\DesktopAgent\extensions\user\talk_studio\chat\
- Index: D:\DesktopAgent\extensions\user\talk_studio\chat\README.md

## Read order (mandatory)
1. chat/README.md
2. chat/00-brief.md
3. chat/01-review.md
4. chat/06-acceptance.md

## This turn
- Goal: 对 talk_studio 插件做一次**只读**全面 review：复核 01-review 的结论，补查其它真 bug / 隐患 / 死代码 / 文档不一致，给出按优先级排序的修复计划（P0 必修 / P1 该修 / P2 清理）。
- Mode: plan（只读，不改任何文件）
- Focus docs: chat/00-brief.md, chat/01-review.md, chat/06-acceptance.md

## Constraints
- 先读 chat/ 四份文档，再动手看代码；不要编造与文档冲突的需求
- 只读：不要修改仓库任何文件（本轮的产出是**回复里的 plan 文本**）
- 不要开 IDE / GUI；不要调用网络付费接口（RunningHub / 百炼）
- 不要打印 coding_cli: turn_* 标记
- 输出要具体到「文件:行号 + 问题 + 建议改法」，可执行、可验收
- 控制篇幅：总长 ≤ 250 行；先 P0 后 P2

## 输出结构（请照此）
1. 复核结论（01-review 的 A/B/C 三项是否成立，有无修正）
2. 新发现（按 P0/P1/P2 分级，每条：文件:行号 / 问题 / 为什么是问题 / 建议改法）
3. 建议的写入范围（要改哪些文件、不碰哪些）
4. 风险与回滚

## Completion signal (soft)
- When fully done, final line ONLY: 本轮结束
