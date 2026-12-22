# 组件与许可说明

本产品配套示例为自编销售手册。自有代码与示例的对外许可仍待作者确认，公开源码不自动授予任意再分发权。以下第三方组件仍适用各自许可。下载来源、版本与 SHA-256 见 [runtime-lock.json](runtime-lock.json)，运行文件及校验见 Windows 包 manifest.json。

| 组件 | 来源与材料 |
| --- | --- |
| Python 3.12.10 嵌入版和 SQLite | [CPython](https://www.python.org/downloads/release/python-31210/)，保留 runtime/LICENSE.txt 及内置声明 |
| pypdf、NumPy、colorama、coloredlogs、flatbuffers、humanfriendly、mpmath、packaging、protobuf、sympy | 固定 PyPI wheel，保留各自 dist-info 和许可文件，便携包另附 licenses 目录 |
| ONNX Runtime 1.23.2 | [项目与 Windows 依赖说明](https://onnxruntime.ai/docs/install/)，保留 LICENSE 和 ThirdPartyNotices.txt |
| Tokenizers 0.22.2 | [上游 Apache 2.0](https://github.com/huggingface/tokenizers/blob/v0.22.2/LICENSE)，见 licenses/tokenizers-Apache-2.0.txt |
| Microsoft Visual C++ | CPython 包内的运行库及 [msvc-runtime 14.51.36231](https://pypi.org/project/msvc-runtime/14.51.36231/) 中的 msvcp140.dll、msvcp140_1.dll。仅供应用本地加载，保留组件声明。正式分发前须核对[微软运行库条款](https://learn.microsoft.com/en-us/cpp/windows/redistributing-visual-cpp-files)和实际授权 |
| BGE | [BAAI/bge-small-zh-v1.5](https://huggingface.co/BAAI/bge-small-zh-v1.5) 标注 MIT。随附 [FlagEmbedding 项目许可](licenses/FlagEmbedding-MIT.txt)。实际文件来自 [Xenova 固定修订](https://huggingface.co/Xenova/bge-small-zh-v1.5/tree/75c43b069aac4d136ba6bc1122f995fedcfd2781)，使用未修改的 ONNX 权重和 tokenizer.json。原项目许可与转换产物分发核对分别记录。 |

本地候选只用于验收。正式发布前须确认原始资料、转换模型、运行组件及自有代码的分发条件，审核未完成时不发布二进制或模型资源。
