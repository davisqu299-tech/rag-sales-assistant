# RAG 销售助手 · Windows 使用指南

## 下载与启动

- **Windows 便携包**。打开[发布记录](https://github.com/davisqu299-tech/rag-sales-assistant/releases)，在正式产品版本的 Assets 中找结尾为 `-windows-x64.zip` 的附件。与旁边的 `.sha256` 对照，PowerShell 可运行 `Get-FileHash -Algorithm SHA256 .\文件名.zip`。只有在正式包发布后才有这项下载。
- **源码**。打开[项目](https://github.com/davisqu299-tech/rag-sales-assistant) 的 Code → Download ZIP，或用 Git Clone。首次运行须允许 Python 官网和 PyPI 文件下载。无需全局安装 Python、Git 或修改 PATH。
- 在 Windows 10 / 11 x64 上，右键压缩包，选「全部解压」，选一个较短且可写的路径。进入包含「启动产品.cmd」的文件夹，双击启动。不要在压缩包里直接运行。仅运行来自自己信任来源的程序，不要关闭安全防护。
- 浏览器未自动打开时，复制窗口打印的本机地址，默认 `http://127.0.0.1:4611/rag/`。若默认端口被占用，以窗口中的实际地址为准。重开启动器会打开同一实例。关闭标签页不会停止服务。使用「停止产品.cmd」退出。

## 第一次试用

![欢迎与两条路径](images/welcome.png)

无需配置模型。进入「开始体验」，可以先打开五页示例手册。在知识库点击「示例回放 · 这个套餐能商用吗？」→「团队版」→「第 4 页 · 商用授权」。右侧或手机弹窗会高亮依据。问答是预置案例，不会上传文件或调用模型。

![定位](images/result.png)

## 自定义接口

在顶部进入「模型设置」。手机点右侧菜单。文本生成选择「自定义接口」，填写服务商给出的基础地址（如 `https://api.example.com/v1`）、实际可用的模型 ID 和 API Key。示例地址仅说明格式。远程接口使用 HTTPS，本机回环服务可用 HTTP。

![配置](images/config.png)

- 默认使用 Chat Completions，需要 Responses 协议时在高级设置中切换。服务需支持指定 JSON 结构及原文引用。接口地址请保留服务商要求的版本路径，不要重复填写具体操作路径。
- 「检查配置」只检查格式。「保存配置」写入本机，不请求模型。已保存的密钥不回显，修改地址后需重新输入。可填写新密钥替换，或取消该能力并勾选清除密钥后保存。
- 「测试连接」检查模型目录。「最小调用」检查返回格式。「业务样例测试」校验样例答案及引用或向量数值。只有确认后才发出请求，可能计费。验证通过状态限本次服务运行和相同配置，重启后可再次自愿验证。不支持模型目录的服务可能仍能按协议调用。
- 返回产品，选择「用我的资料建库」→ 上传文字型 PDF、TXT 或粘贴文字 → 描述销售业务范围 → 建立知识库 → 销售问答。实际操作可能发出多次模型请求。文件上限 10 MiB、50 页、6 万字。单纯保存地址并不代表服务商保证兼容或拥有额度。

## 向量检索与恢复

BGE 负责找出语义相近的原文，文本服务负责组织回答。Windows 完整版内置模型，源码版后台下载。默认本地 CPU 计算 512 维向量，无需向量 API Key。运行自检会校验两个文件、加载推理组件、验证 512 维归一化向量，并将售后政策与天气文本的相关度进行比较。

![自检成功](images/ready.png)

- 基础环境下载失败时，检查 Python 官网和 PyPI 连接、写入权限与磁盘余量后重新启动。预留约 1 GB 空间供首次安装和临时文件使用。已校验下载可复用。
- 向量下载失败时，可以继续回放示例、读历史。点「重新下载」，支持断点续传。服务端拒绝续传时重新获取该文件。模型首先尝试本项目固定 GitHub 资源，再尝试固定修订的 Hugging Face 文件。
- 导入时选择 `rag-bge-small-zh-v1.5-onnx-512.zip`，或按 Ctrl 同时选中固定版本的 [model.onnx](https://huggingface.co/Xenova/bge-small-zh-v1.5/resolve/75c43b069aac4d136ba6bc1122f995fedcfd2781/onnx/model.onnx) 和 [tokenizer.json](https://huggingface.co/Xenova/bge-small-zh-v1.5/resolve/75c43b069aac4d136ba6bc1122f995fedcfd2781/tokenizer.json)。文件只在本机校验。源码版缺少推理组件时仍需先联网。不要导入整个产品 ZIP。
- 若提示运行组件异常，先点「修复运行环境」。仍失败时检查 Windows 更新和[微软 x64 运行库说明](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist)。不从不明站点下载 DLL。损坏的便携包可直接重新解压。
- 也可选择云端向量 API，填写 Embeddings 兼容地址、模型、密钥并保存。可主动复用文字服务地址和密钥。启用云端后不自动准备本地模型。更改索引模型后请按提示重建，历史仍可查看。

![下载失败恢复](images/settings.png)

## 数据、费用与更新

`%LOCALAPPDATA%\DavisStudio\rag-sales-assistant` 下的 data 是资料与问答，settings 是配置，backups 为数据库结构备份，engines 和 downloads 为运行环境缓存，logs 为启动诊断。密钥通过当前 Windows 用户的 DPAPI 加密，不能保证换 Windows 用户后可解密。资料与备份请自行保护。选择本地 BGE 时文本模型仍会接收必要资料，云端向量服务还会收到需要检索的文本。不含行为追踪。

更新时先停止产品，备份数据目录。Clone 用户拉取新代码，ZIP 用户解压至新目录。再双击启动，沿用当前用户数据。清除所有本机数据前请先停止产品并备份，确认目录仅属于这个产品。恢复旧版时同时恢复匹配的备份。出现问题可运行「检查运行环境.cmd」，分享前检查截图是否含私人内容。

## 开发验证

Windows x64 在仓库根执行 `powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts\verify.ps1 -BuildVersion 1.0.0-rc.2`。构建工具需有 Python 3.12。验证使用临时数据，真实 BGE 自检、模拟文本与向量接口、独立进程、离线解压启动和故障恢复均不需要付费 API。正式发布需通过分发审核。
