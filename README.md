# multimodal-store

multimodal-store 是无人机资料和多模态研究数据的工程底座，支持受控采集、原件校验、标准化入库、质量门禁和检索。数据记录保留来源、SHA-256、许可状态和原件定位。检索先对单一模态召回，再沿关系图查询关联证据。

代码仓库统一使用 [musuyin/multimodal-store](https://github.com/musuyin/multimodal-store)。

## 环境与安装

需要 Git、Python 3.12 或更高版本和 [uv](https://docs.astral.sh/uv/)。版本由 `pyproject.toml` 和 `uv.lock` 管理。基础依赖包括 LanceDB、PyArrow、NumPy、JSON Schema、FastAPI 和 Uvicorn。清洗依赖组提供 Data-Juicer、Torch、Pillow 和 Ray。

```bash
git clone https://github.com/musuyin/multimodal-store.git
cd multimodal-store
uv sync --locked --all-groups
```

准备全量数据时需要独立的归档与工作空间。部署路径、磁盘和下载服务见[服务器运行说明](docs/server_environment.md)。

## 基本使用

### 导入标准化记录并启动管理页

```bash
uv run --locked python scripts/import_lancedb.py --dry-run
uv run --locked python scripts/import_lancedb.py
uv run --locked python scripts/serve_lancedb.py --port 8000
```

打开 [本地管理页](http://127.0.0.1:8000/)。可通过 `--input` 导入 JSON、JSONL 或 CSV。数据库、收据和编辑历史保存在 `data/local/`。 [入库与管理说明](docs/local_lancedb.md)

### 重建质量报告或验证样本

```bash
uv run --locked python scripts/run_all.py
uv run --locked python scripts/run_data_pipeline.py
uv run --locked python -m unittest discover -s tests -v
uv run --locked ruff check scripts tests
```

`run_all.py` 重建标准化记录、关系、冲突、哈希清单和质量报告。`run_data_pipeline.py` 复验受控样本，并生成可追溯的样本索引。

### 采集与下载

```bash
uv run --locked python scripts/collect_sources.py --target COLLECT-DRONERF-GITHUB --dry-run
uv run --locked python scripts/collect_sources.py --target COLLECT-DRONERF-MENDELEY
uv run --locked python scripts/download_artifacts.py \
  --target DOWNLOAD-DRONERF-RF-DATA-10000-L-RAR --allow-download
```

下载前在 `configs/download_targets.json` 登记并审批 HTTPS URL、来源、许可、大小上限和预期 SHA-256。校验通过后归档到 `raw-data/downloaded/` 并生成收据。未知许可及再分发限制随数据保留。

## 检索部署

将准备好的 `assets`、`chunks`、`associations` 和 `anomalies` JSONL 放入导入目录。以下以 `data/staging/bundle/` 为例。

```bash
uv run --locked python scripts/import_multimodal.py \
  --input data/staging/bundle --home data/local/retrieval
uv run --locked python scripts/serve_multimodal.py \
  --home data/local/retrieval --port 8091
curl http://127.0.0.1:8091/health
```

导入时可用 `--raw-root` 指定原件目录，校验 `workspace:/` URI 指向的载荷。服务在 `127.0.0.1` 监听。远程部署时，在服务器启动服务，再从客户端建立 SSH 转发。将示例中的账号和主机名换成实际值。

```bash
ssh -N -L 127.0.0.1:8091:127.0.0.1:8091 user@server.example.com
```

在客户端访问 [API 文档](http://127.0.0.1:8091/docs)。`POST /search/rf` 查询 RF 窗口，`POST /expand` 按资产 ID 查询关联证据。 [多模态导入和检索指南](docs/local_multimodal_pipeline.md) · [服务器运行说明](docs/server_environment.md)

## 目录结构

```text
multimodal-store/
├── configs/             来源注册、采集目标与下载审批
├── datasets/            只读原始交付和受控样本
├── raw-data/            只增不改的原始下载，Git 忽略
├── schemas/             数据、证据和关系的结构约定
├── templates/           记录和报告模板
├── scripts/             采集、导入、验证和服务入口
├── tests/               回归测试
├── data/
│   ├── records/         标准化记录
│   ├── normalized/      证据和治理汇总
│   ├── manifests/       文件清单、哈希和重复检测
│   ├── reports/         质量、复现和性能报告
│   ├── staging/         可重建的处理中间产物
│   ├── curated/         受控发布索引
│   └── local/           本地数据库和审计日志，Git 忽略
└── docs/                技术报告和操作说明
```

## 测试与技术资料

- [MMAUD 全量归档与召回测试记录](data/reports/mmaud_full_retrieval_benchmark_20261205.json)
- [项目技术报告](docs/reports/project_technical_report.md)
- [数据集模态统计](data/reports/dataset_modality_report.html)
- [治理看板](data/reports/governance_dashboard.html)
