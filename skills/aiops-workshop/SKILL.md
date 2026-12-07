---
name: aiops-workshop
description: 查询结账和支付的固定故障演练快照，核对一分钟的影响、跨服务 trace 和发布记录，给值班工程师写交接摘要。
---

# 结账故障排查

本技能随包提供 scripts/opsctl.py，只依赖 Python 标准库。数据来自演练网关，工具经 Studio 托管凭据入口读取当前快照。不要打印环境变量；warmup 执行手册原命令，只输出命令名与占位符校验结果。
在 Studio 调用当前环境的 run_skill_script。skill_name 填 aiops-workshop，file_path 始终填 scripts/opsctl.py。command 使用 python3 加上当前系统提供的技能物化目录，再追加 /aiops-workshop/scripts/opsctl.py 和下表参数。把物化目录替换成当前会话系统说明中的真实绝对路径。执行目录与技能目录不同。不要另写脚本、创建样本或读取其他目录来代替查询。

| 问题 | 脚本参数 | 如何读结果 |
| --- | --- | --- |
| 检查凭据占位符 | warmup | 只在 placeholder_verified 为 true 时，按返回的 command 告知已执行的命令和就绪状态 |
| 当前告警 | alerts | 引用告警状态和发生时间 |
| 某一分钟的失败比例 | impact checkout HH:MM | HH:MM 替换成用户的时间；用户指定日期时加 --date YYYY-MM-DD。每行算本版本失败数 / 请求数，整服务用 total_errors / total_requests |
| 下游支付成功、结账仍报错 | evidence | 从 matched_requests 引用双方共有的失败 trace、超时阈值及下游耗时，对照 checkout_releases 的时间和配置变化 |
| 只查看一种原始证据 | metrics、logs 或 releases，后接 checkout 或 payment | 引用返回的行及时间戳 |

影响和原因要有成功返回的 JSON（source、snapshot、as_of）。有退出错误时，只在能纠正参数时重试；仍不能取得数据就报告具体错误。没有该分钟的值就说没有数据。失败率只按同一分钟汇总，不把历史错误日志当作该分钟的抽样。交接时沿用已核实的证据，标明冻结审批及下一步。生产变更由值班人员执行。
