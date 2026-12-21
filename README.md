# RAG 销售助手

把产品手册变成可追溯的销售问答，支持追问、澄清和原文定位。

[下载 Windows 启动源码 ZIP](https://github.com/davisqu299-tech/rag-sales-assistant/archive/refs/heads/main.zip) · [快速体验](#快速体验) · [模型设置](#模型设置) · [使用指南](docs/guide.md) · [依赖与授权](THIRD_PARTY.md)

![产品界面](docs/images/home.png)

## 快速体验

1. 在 Windows x64 上选择 **Code → Download ZIP**，把压缩包完整解压到单独的短路径，如 `D:\Studio\rag-sales-assistant`。也可在终端运行 `git clone https://github.com/davisqu299-tech/rag-sales-assistant.git`。
2. 进入包含 README 的文件夹，双击 **启动产品.cmd**。首次启动会联网下载并校验 Python、解析依赖和本地 BGE 模型（约 95 MB）。需要能访问 Python、PyPI 和 Hugging Face 文件服务。启动后浏览器自动打开。无需预装开发环境或填写 API Key 即可体验示例。
3. 选择「立即体验示例」，回答“这个套餐能商用吗”，选「团队版」，点「第 4 页 · 商用授权」核对高亮。示例使用固定回放，不会发起真实推理。

首次下载较大文件时请保持窗口开启。网络中断后再次双击启动，同一版本会优先尝试断点续传。下载完成后自动校验文件。双击 **检查运行环境.cmd** 查看状态和实际端口。源码 ZIP 首次启动需要联网。

![业务示例](docs/images/result.png)

## 模型设置

文本生成支持 Chat Completions 和 Responses 兼容的 JSON 输出。向量默认使用本机 BGE（512 维 CPU），也可单独配置 Embeddings 服务。更换模型或地址后重新建库。云端向量会收到原文和问题，本地向量模式下文本模型仍会接收所需内容。扫描件须先转为文字型 PDF。

点击「模型设置」，填写服务商给出的版本根地址、模型 ID 和 API Key。请勿粘贴整个请求路径。高级设置选择接口协议。HTTPS 为默认要求，自建回环服务支持 HTTP。服务商及模型兼容性需要自行验证。

- 「检查配置」离线校验。直接保存不会发起模型请求。
- 「测试连接」读取模型目录，部分兼容服务不提供该接口。「最小调用」和「业务样例测试」使用演示输入。联网测试需要确认，可能收费。
- 配置文本服务后，上传文字型 PDF、TXT 或粘贴手册，写清想覆盖的业务范围。建库完成后切到销售问答，可从引用定位原文。换资料会保留历史版本。

![模型设置](docs/images/settings.png)

## 技术与隐私

Python 3.12 · SQLite · pypdf · ONNX Runtime · Tokenizers。服务只监听本机，默认地址为 http://127.0.0.1:4611/rag/ 。端口占用时请以启动提示为准。不要双击 HTML 操作业务。关闭标签页后可运行「停止产品.cmd」结束服务。

数据保存在 %LOCALAPPDATA%\DavisStudio\rag-sales-assistant 。Windows 密钥使用当前用户 DPAPI 加密。设置接口不会返回已保存的完整密钥。只有主动使用已配置的在线功能时，相关资料才会提交给所选服务商。请先核实授权和服务商的数据政策。无行为追踪。
 
## 测试与限制

参见 [安装、排错及测试](docs/guide.md)。样例展示流程，不代表真实客户效果。正式一键启动范围为 Windows x64。其他平台及供应商的真实效果尚未认证。

## 更新与许可

候选版 1.0.0-rc.1 提供本机启动、示例与独立模型设置。停止旧版再启动新版，保留原数据目录。自有代码许可待确定，第三方许可见 [THIRD_PARTY.md](THIRD_PARTY.md)。
