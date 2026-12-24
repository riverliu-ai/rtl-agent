# RTL Agent · FPGA 数字电路设计与验证

创新实践课程的 RTL 子项目。输入电路功能和端口定义，模型生成 SystemVerilog 代码。智能体用 Icarus Verilog 编译、仿真，再用 Yosys 做逻辑综合。若检查失败，智能体把失败阶段和诊断摘要反馈给模型，最多修改五次。

## 实验结果

在 VerilogEval-Human v1 的 156 道题上，每道题从同一份初稿开始，按不同反馈上限统计结果。模型为 GPT-4o mini（2024-07-18 快照），温度为 0，每轮生成一个候选版本。

| 反馈上限 | 累计模型调用 | 无警告仿真通过 | 仿真通过率 | 逻辑综合通过 |
|---|---:|---:|---:|---:|
| 仅初稿 | 156 | 85 | 54.49% | 85 |
| 一轮 | 227 | 87 | 55.77% | 87 |
| 两轮 | 285 | 89 | 57.05% | 88 |
| 五轮 | 453 | 92 | 58.97% | 92 |

无警告仿真要求编译与仿真正常退出、标准错误输出为空、测试样本数大于零且所有输出匹配。逻辑综合要求仿真结果匹配且 Yosys 综合与 `check -assert` 通过，不等于已经上板验证。

从两轮增加到五轮，仿真净增 3 题。新增 168 次回复中，97 次的模块代码与同题某个旧版完全相同，重复率为 **57.74%**。这个比例描述重复回复，不代表能省掉同样比例的调用。

## 什么情况下停止，最后保留哪一版

- 一旦综合通过就停止。第一次修改返回的非空模块与初稿完全相同时，也提前停止。本次有 11 题触发重复早停。
- 如果末版编译失败，则选择最近能编译的版本。没有版本能编译时保留末版。选版不使用最终仿真分数。此次 1 题回退后恢复编译，但没有通过仿真。
- [dff8 初稿](examples/dff8/initial.sv) 在 41 个样本里有 1 个输出不匹配。[第三次修改](examples/dff8/repaired.sv) 加入初始值后，41 个样本全部匹配。两个文件是同一模块的不同版本，分别使用。

## 核对报告数据

在项目目录执行以下命令，只需 Python 3.10 或更高版本，不访问网络，不调用模型。

```sh
python3 check_results.py
```

脚本读取 [453 条逐次评测记录](results/attempts.csv)，按同题代码摘要比对重复版本，重算各轮通过率并核对[逐题结果](results/rtl_results.csv)与[逐轮汇总](results/rounds.csv)。这里只复核统计，不重新运行电路。仓库不包含 API 请求、原始回复或个人凭据。

## 运行新的实验

核心逻辑见 [rtl_eval.py](rtl_eval.py) 的 `one`、`check` 和 `pick`。模型调用与代码提取见 [mini_api.py](mini_api.py)。课程实验从两轮缓存继续运行；仓库增加了显式的 `--from-scratch` 入口，允许在没有原缓存时重新生成。模型输出可能变化，历史测量值单独保存在 `results/`。

在隔离的 Linux 环境中准备 Python 3、curl、Icarus Verilog 12（含 vvp）、Yosys 0.52（含 ABC）和 prlimit。不要以管理员身份运行生成的电路代码。以下命令下载固定版本的公开题集，先检查工具链，不消耗模型额度。

```sh
base=https://raw.githubusercontent.com/NVlabs/verilog-eval/4fa0ac4ed70ff1685114c25cd2e4c17cbba6a0c4
curl -fsSLO "$base/data/VerilogEval_Human.jsonl"
curl -fsSLO "$base/descriptions/VerilogDescription_Human.jsonl"
python3 rtl_eval.py --check
```

下列第一条命令会调用付费 API，需要可访问实验模型快照的账号。按终端提示输入自己的密钥，或使用环境变量 `OPENAI_API_KEY`。模型快照不同，脚本会停止，不会自动更换模型。

```sh
python3 rtl_eval.py --resume --from-scratch
python3 rounds.py
python3 verify.py
```

`rounds.py` 汇总当前运行的各轮结果。`verify.py` 基于本地生成的 `measure/` 重跑电路检查并核验反馈链，不再次调用模型。不要将运行目录或凭据提交到 Git。

## 参考

- [NVIDIA VerilogEval · 固定题集版本](https://github.com/NVlabs/verilog-eval/tree/4fa0ac4ed70ff1685114c25cd2e4c17cbba6a0c4)，[上游许可](VerilogEval-LICENSE.txt)
- [AutoChip · 使用工具反馈迭代生成 RTL](https://arxiv.org/abs/2411.11856)
- [MEIC · RTL 调试与版本回退](https://arxiv.org/abs/2405.06840)

上表仅列本组实测结果，不包含 AutoChip 的论文数据。
