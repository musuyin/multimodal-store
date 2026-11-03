# DroneRF 服务器基础环境

2026-11-01：先部署统一项目、基础依赖和原始数据存储；不宣称完整 RF 清洗/embedding/图检索已完成。

此文记录 2026-11-01 的服务器历史实测，下载进度和连通性不代表当前状态。2026-11-03 的独立本地小样本链路见 [本地流程说明](local_multimodal_pipeline.md)。

## 目录与依赖

```text
~/rag-data-collector/
├── pyproject.toml / uv.lock    # 唯一依赖声明与版本锁
├── .venv/                     # 项目环境，忽略
├── configs/                   # 下载清单、清洗 recipe
├── scripts/run_cleaning.py    # 显式执行指定 Data-Juicer recipe
├── scripts/import_lancedb.py  # 现有元数据入库入口
├── scripts/serve_lancedb.py   # 本地 Web/API 入口
├── raw-data/downloaded/       # 原始载荷，只增不改、Git 忽略
├── raw-data/collected/        # 显式获准保存的来源附件
├── data/staging/              # 可重建解包、清洗、切片
└── data/local/                # LanceDB、审计和未来图目录，忽略
```

同一仓库、同一 `pyproject.toml`，用 `cleaning` 依赖组固定 `py-data-juicer==1.6.1`、`torch==2.8.0` 和 `ray==2.59.0`。真实烟测发现 Data-Juicer 也会延迟导入 torch/Ray，因此显式锁定，避免运行中自动安装任意版本。当前使用默认单机执行器，没有启动 Ray 集群。不安装 `[all]` 的全部视觉扩展；RF 特征模型在确定后增加。SQLite 是 Python 标准库，不必部署数据库服务。LanceDB 也是嵌入式库。

```bash
cd ~/rag-data-collector
~/.local/bin/uv sync --all-groups --locked
export PATH="$HOME/.local/bin:$PATH"
uv run --group cleaning python scripts/check_environment.py --check-gpu --check-cleaning
uv run --group cleaning python scripts/run_cleaning.py --config configs/cleaning/your-reviewed-recipe.yaml
uv run python scripts/import_lancedb.py --dry-run
uv run python scripts/serve_lancedb.py
```

recipe 必须真实存在并经过审阅；不能把示例路径当作已经完成的 DroneRF 清洗配置。RF 数值不是文本语料，不应用文本长度/语言过滤器，也不将未知采样率自动转换为秒。

环境烟测可生成一行带不换行空格的合成文本到 `data/staging/environment-smoke/input.jsonl`，然后执行 `uv run --group cleaning python scripts/run_cleaning.py --config configs/cleaning/smoke.yaml --offline`。该 recipe 仅测试空白规范化与导出，不是 RF 清洗配置。

## 下载与迁移

下载器默认目标改为 `raw-data/downloaded/`；可用 `--raw-root` 显式指定其他受控目录。原有 `data/raw/` 不自动删除；已有历史收据保留原路径语义。

```bash
uv run python scripts/download_artifacts.py --target DOWNLOAD-DRONERF-RF-DATA-10000-L-RAR --allow-download
```

完整 23 个 v1 工件已登记到 `configs/download_targets.json`，逐文件包含 HTTPS URL、预期 SHA-256、大小上限与许可。11 月 1 日启动的旧下载任务按旧目录写入；迁移器仅处理持有 accepted 收据的完整文件，检查来源和目标哈希后移动，并记录映射。不移动正在写入的 `.partial` 文件，不更改旧收据。迁移结束后新下载一律用项目中的入口。

GitHub 不可达时，通过本地 `git bundle` 经 SCP 传输，在服务器 clone bundle，再将 origin 设为正常远程 URL；保留历史，不需要把原件或受限数据推送到 Gitee。服务器 overlay 与本地工作区修改尚未自动成为 Git 提交。

## 验收边界

环境验收应包括版本/import、真实 LanceDB 读写、现有回归测试及一个不读取受限原件的 Data-Juicer 最小 recipe。全量 RF 数据清洗、数值解析、窗口哈希复验、RF embedding、图关系批处理及查询验收属于后续阶段。基础环境成功不等于 GPU 模型或业务质量通过。

本轮服务器实测：Data-Juicer 1.6.1、LanceDB 0.40.0、PyArrow 26.0.0、PyTorch 2.8.0；CUDA 12.8 在 RTX PRO 4500 Blackwell 上完成矩阵运算。LanceDB/SQLite 读写及离线合成清洗通过，25 项回归测试通过。轻量证据见 [环境检查 JSON](../data/reports/server_environment_check_20261101.json)。该结果不是 RF 业务清洗或检索效果评测。
