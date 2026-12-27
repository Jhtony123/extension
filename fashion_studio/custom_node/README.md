# 自定义画布节点

运行时用户/AI 定义写在：

`data/extensions/fashion_studio/custom_node/{type}.json`

该数据目录**不被插件升级覆盖**（商店换包与 OTA 都不碰 `data/extensions/{id}`）。

本插件目录只放说明与 `_schema.json`。升级会替换本 README，不会删除数据目录里的节点定义。

对话里 `/ext:fashion_studio` 后说「新增一种画布节点」，走 skill `custom_node` 与工具 `fashion_studio__custom_node_*`。
