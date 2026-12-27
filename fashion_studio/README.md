# 印象画布 · Fashion Studio

- id: `fashion_studio`
- version: `0.4.49`
- activate: `/ext:fashion_studio`
- entry: `run.py`
- 激活组: `ext_fashion_studio`
- 数据目录: `data/extensions/fashion_studio/`（SQLite `plugin.db` + `uploads/`，不入库）

本地素材库 + 无限画布：素材入库 / 分组 / 打标；画布节点（图片、视频、音频、RunningHub 标准模型、ComfyUI、自定义节点）；提示词模板；历史记录。

## 目录

| 路径 | 内容 |
|---|---|
| `config.json` | 插件清单：86 个 MCP 工具（`fashion_studio__*`）、11 个技能、`ui` 页面（创作中心 / 画布编辑器 / 素材库 / 提示词模板 / 历史记录 / 设置）、provider 配置（bailian / runninghub / comfyui，凭据走密钥槽与 `*_API_KEY` 环境变量，不落盘） |
| `run.py` `actions.py` | 入口与动作分发（`actions.py` 116KB，最大分发面） |
| `storage.py` `schema.sql` | SQLite 表结构 + 内置提示词种子（`prompt_seeds.json`，4MB 静态数据） |
| `canvas_ops.py` `node_contract.py` `look_ops.py` | 画布 / 节点契约 / Look（批量参考图） |
| `job_*.py` `phase4_jobs.py` | 作业生命周期、历史、产物（`job_rh.py` RunningHub、`job_generate.py` 生成） |
| `http_generate.py` `model_http_run.py` `providers/` | 百炼 / RunningHub 等 HTTP 生成通道与密钥桥 |
| `comfy_*.py` `custom_nodes.py` `custom_node/` | 本地 ComfyUI 编译 / 网关 / 自定义节点契约 |
| `image_ops.py` `video_ops.py` `tts_ops.py` `asr_ops.py` | 图片 / 视频 / 语音 / 转写工具 |
| `wm_dsl.py` `sketch_dsl.py` `annotate_dsl.py` | 白模 / 线稿 / 标注 DSL |
| `skills/` | 11 篇 Agent 技能：`handbook`（主说明书 + 16 篇 references）、`page_assist`、`asset_library`、`canvas_edit`、`custom_node`、`model_config`、`white_model`、`sketch_board`、`image_annotate`、`generate_run`、`node_run` |
| `ui/` | 打包好的 React 前端（`index.html` + `assets/*`，由 `ui-src` 构建产物入库，源码不在本仓库） |
| `scripts/` | 29 个一次性调试/修复脚本（画布诊断、ComfyUI 节点修复、DB 探查；硬编码原机 `D:\DesktopAgent\data\extensions\fashion_studio\plugin.db` 路径，换机跑之前改路径），仅作参考留存 |

> 本仓库不含：`__pycache__`、`*.db`、`*.bak*`、`output/`。部署方法见上层 [README](../README.md)「其他电脑部署」。
