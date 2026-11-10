# 多模态导入与检索

当前服务提供 RF 数值窗口相似检索和按资产 ID 查关联。原始文件先通过 SCP 放到服务器，入库由命令行执行。HTTP 接口接收 RF 数值或节点 ID。

## 入库

首次安装用 `uv sync --all-groups --locked`。对已审核的官方 DroneRF 小批次，在项目目录运行：

```bash
uv run --all-groups python scripts/run_rf_pipeline.py \
  --input-root raw-data/pilot/DroneRF \
  --workspace data/staging/rf-real-pilot \
  --window-size 10000 --license-status CC-BY-4.0
```

文件名采用 `10000L_0.csv`、`10000H_0.csv` 这类格式，每批最多 32 个 CSV。流程校验原文件与窗口哈希，完成 Data-Juicer 清洗、切片、向量和图入库。用输出中的 `retrieval_home` 启动 [查询服务](server_environment.md#启动已有快照)。

已交付的 `assets / chunks / associations / anomalies` 四类 JSONL 可用 `scripts/import_multimodal.py --input <交付子目录> --home <快照目录>` 导入关系和元数据。提供 `--raw-root` 后按 `workspace:/` 的相对路径校验载荷，并为 RF 生成向量。每个 `home` 服务一份快照。单个 JSONL 上限为 200,000 条，Anti-UAV300 的大型索引需要先分批并保留完整引用。

## 查询

打开 Swagger 后，`POST /search/rf` 接收 `samples`、`top_k` 和 `depth`。用服务器初验中同一个真实窗口试查时，在另一个服务器终端进入项目目录并运行：

```bash
PYTHONPATH=scripts .venv/bin/python - <<'PY' | curl -fsS -H 'Content-Type: application/json' --data-binary @- http://127.0.0.1:8091/search/rf
from itertools import islice
from pathlib import Path
import json
from multimodal.rf import values

csv = Path("data/staging/server-rf-real-20261110.4dM11a/input/10000L_0.csv")
print(json.dumps({"samples": list(islice(values(csv), 10000)), "top_k": 1, "depth": 0}, allow_nan=False))
PY
```

命中结果含 `chunk_id` 和 `asset_id`。将命中的 `asset_id` 填入 `POST /expand` 的 `seeds`，设 `depth: 2`、`edge_types: ["member_of"]`，即可查配对资产。响应包含记录、关联依据和源文件位置。浏览器文件上传和图片相似检索待实现。

## 关联规则

LanceDB 按 17 维 RF 相对频谱特征召回相似窗口，SQLite 沿图中的边查证据。窗口以 `derived_from` 指向源文件，资产或窗口以 `member_of` 指向关联组。

| 数据 | 当前关联依据 |
| --- | --- |
| DroneRF | 按文件名中的同一 BUI 和 segment 配对 L/H。 |
| MMAUD | 在同一序列内选取与相机帧时间戳最近的传感器样本，保留时间差和 `NOT_CONFIRMED`。 |
| Anti-UAV300 | 上游索引用同一序列和帧号配对可见光与红外。 |

这些边表达来源、配对或时间近邻。图扩展达到节点上限时会返回 `truncated: true`。[初验记录](../data/reports/server_pilot_validation_20261110.json)
