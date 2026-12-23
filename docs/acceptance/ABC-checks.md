# ABC 增量验收索引 · 2026-12-23

本地审查范围为 a550ce1 到交付提交。ABC 从 c5d978e 继续。以下结论只覆盖已运行的测试和样本，未通过发布验收。

| 范围 | 实现和主要测试 | 证据与结果 |
|---|---|---|
| 既有 IR-01、02、03 | `tests/test_independent_review.py`、`test_ir_*.py`、`scripts/review_ir.py` | [复验记录](IR-2026-12-23.md)。17 项回归再次通过，未重新实现已核验修复 |
| A 运行故障 | 94c72fa 红测，946d4b2 监督器，361232f 唤醒反例，69c407e 迟到跳过与错误计数。`tests/test_reliability.py` 9 项 | [实测](A-reliability.md) · [原失败](A-original.json) · [预检一](A-preflight.json) · [预检二](A-confirmation.json)。原实例未到期。两次短预检各自保留失败或成功结论 |
| B / C 方案 | 4137676 固定样本和方法，6f7e07c 先写缺接口测试，014350e 回放与派样。`tests/test_studies.py` 8 项 | [方案](ABC-design.md) · [实测](BC-study.md) · [计数](BC-results.json)。首次六项因新模块缺失失败，另两项独立核对派样预算与时间。原策略保持不变 |

## 已执行

工作树 macOS arm64，Python 3.12.5。014350e 的全量回归保留原 223 项并新增 17 项，240 项通过。没有用开发会话替代外部工程师签字，未声称远程 CI 通过。

```sh
python -m compileall -q polyarb scripts
python -m unittest discover -s tests -q
python scripts/check_wheel.py
python -B scripts/review_ir.py
python -B scripts/check_studies.py
python -B scripts/check_studies.py --private "$scratch"
python scripts/smoke_web.py
python scripts/check_hosted_web.py
python scripts/check_release.py
git diff --check a550ce1 HEAD
```

- 干净 wheel 安装使用临时 venv 与无索引构建。demo、replay-live、forward replay、discovery replay 在源码与安装版一致，两边都验证导出。`check_wheel.py` 需构建环境已有 setuptools 68+ 和 wheel。网页检查使用本机回环地址。没有前端改动，未做本轮浏览器视觉回归。
- `scripts/review_ir.py` 用独立公式验证模拟现金、对价、费用和四处篡改，枚举 2,352 个状态。`scripts/check_studies.py` 用脱敏数据重新派样与核算。`--private` 在本机用冻结原件额外重建 155 条决策与 2,353 次周期检查。独立核对预算和每一个方向的时点顺序。附件可以复算 B、C 统计与派样。私有原始规则与盘口逐档重建只在原机验证。
- 索引检查脚本与 git diff 需要真实开发仓库。解压后在 source 目录运行 `python -m unittest discover -s tests -q`、`python scripts/review_ir.py`、`python scripts/check_studies.py`。干净 wheel 检查可按需运行。没有打包 .git、环境变量文件、认证资料、运行库、账户和私有日志。
- 复核用原始证据的冻结命令如下。仅用于获准访问同批私有输入时，目录必须不同。广域源按台北 09:40 前的已经发布行截断。由于旧 M4 原件持续轮转，日后从原库再冻结得到的样本可能更少，不能补造缺失数据。

```sh
python -B scripts/freeze_studies.py "$old_m4" "$broad" "$new_scratch" --last 103 --day 2026-12-23 --before 1797990000
```

## 仍受阻的工作

1. 原 M4 自然截止后的终报。原实验确已不通过，原始观察尚未结束。长时间主机休眠尚无经授权的解决条件。
2. 新 24 小时正式验收尚未登记。预检一失败，预检二通过短时覆盖门槛。不能用两次短测拼接，也不能因为没有正收益放宽条件。
3. 当前回放无法从有限数据证明全市场覆盖、跨日稳健性、交易所实际接单或 AI 增量。M5 未启动，发布冻结。
