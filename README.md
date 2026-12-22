# RAG 销售助手

把产品手册变成可追溯的销售问答。先澄清客户需求，再给出答案，点击引用就能核对原文。

[下载 Windows 启动源码 ZIP](https://github.com/davisqu299-tech/rag-sales-assistant/archive/refs/heads/main.zip)　·　[三分钟体验](#三分钟体验)　·　[模型配置与安装排错](docs/guide.md)　·　[发布记录](https://github.com/davisqu299-tech/rag-sales-assistant/releases)

Windows 10 / 11 x64 · 无需手动安装 Python · 本地 SQLite · 支持无 API 示例

![销售助手知识库](docs/images/home.png)

## 三分钟体验

1. 下载后右键 ZIP，选择「全部解压」。打开解压后的项目文件夹，双击 **启动产品.cmd**。源码首次运行需联网，Windows 可能隐藏 .cmd 扩展名。
2. 浏览器自动打开本机页面，点「开始体验」，在示例手册下点「这个套餐能商用吗？」。
3. 选择「团队版」，点击回答下的「第 4 页 · 商用授权」，核对高亮原文。示例是固定回放，无需模型或密钥，无调用费用。
4. 结束时双击「停止产品.cmd」。再次打开会保留本机资料和配置。

![首次引导](docs/images/welcome.png)
![澄清问题](docs/images/clarify.png)
![对话和引用定位](docs/images/result.png)

## 选一种下载方式

| 目标 | 获取方式 | 第一次启动 |
| --- | --- | --- |
| 获取最新源码，无 Git | Code → Download ZIP | 联网准备 Python 和 PDF 组件，打开页面后后台准备 BGE |
| 参与开发 | `git clone https://github.com/davisqu299-tech/rag-sales-assistant.git` | 与源码 ZIP 相同 |
| 使用完整 Windows 版 | 在发布记录中选择稳定版本的 `rag-sales-assistant-v…-windows-x64.zip`，以实际发布的附件为准 | 含 Python、推理组件和 BGE，可离线体验 |

发布页的 **Source code (zip)** 也是源码，需要首次联网。独立 BGE 模型包只用于修复。若暂时没有 Windows 版附件，请先使用上方启动源码 ZIP。

## 使用自己的资料

顶部「模型设置」→「文本生成」→「自定义接口」。填写服务商提供的 Base URL、模型 ID 和 API Key。支持 Chat Completions 和 Responses 兼容接口，需能按业务要求返回 JSON。保存配置不会请求模型，联网测试需单独确认，可能产生费用。

向量检索默认使用本地 **bge-small-zh-v1.5**，CPU、512 维，无需向量密钥。也可独立配置兼容 Embeddings 协议的云端服务。看到 BGE 下载异常时可以继续使用示例和历史，在设置中重试或导入。详见[向量检索与恢复](docs/guide.md#向量检索与恢复)。

![本地向量自检](docs/images/ready.png)

回到「知识库」→「用我的资料建库」，上传文字型 PDF、TXT 或粘贴手册，说明要回答的业务范围，建库后在「销售问答」提问。扫描版 PDF 请先转为可复制的文字。更换向量模型后，按界面提示重建索引。

## 本机存储与更新

网页只监听本机回环。后端使用 Python 3.12、SQLite 和 PDF 解析，独立推理进程负责本地向量。资料、问答、密钥配置保存在 `%LOCALAPPDATA%\DavisStudio\rag-sales-assistant`。Windows 密钥使用当前用户 DPAPI 加密。选择云端服务会向服务商发送必要文本，使用本地向量时文本生成服务仍可能收到资料。请先核实资料授权与服务商政策。无行为追踪。

升级前先停止服务、备份数据目录。Clone 用户执行 `git pull`，ZIP 用户解压新版到新文件夹，再启动。已下载的副本不会自行升级。稳定包通过测试后才上线，可能略晚于 main。查看「使用指南」中的版本信息。

## 验证与许可

[安装教程、诊断和离线测试](docs/guide.md) · [第三方组件、模型来源及许可](THIRD_PARTY.md)

当前候选改进了启动隔离、模型修复、首次引导与发布检查。示例展示交互，不代表真实客户或服务商评测结果。正式一键启动仅面向 Windows x64。自有代码的开源许可尚待确认。
