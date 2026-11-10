# 本地小样本链路与交接接入

2026-11-03 在本地用合成 RF CSV 跑通了 Data-Juicer CLI → 自定义 reader/切片 → v1 JSONL → RF 特征 → LanceDB → SQLite 关系 → 检索 batch。该轮验收覆盖合成样本的工程链路。服务器已下载的真实数据范围和完整性见 [服务器数据进度](server_environment.md#数据到位情况)。

## 直接运行

```bash
uv sync --all-groups --locked
uv run --all-groups python scripts/run_rf_pipeline.py --handoff datasets/multimodal_cleaning_handoff_20261101
```

默认在 `data/staging/local-rf-pilot/run-<uuid>/` 建立独立目录，保存输入、有效 YAML recipe、DJ 原始输出、完整日志、四类标准化 JSONL、数据库和 `report.json`。每次运行新建目录，`datasets/` 始终只读。可不传 `--handoff`，因此源码在另一台机器不必附带内部交付包也能运行合成示例；传入后会核验清单中的全部 55 个文件，并确认本地算子副本与交付版本字节相同。

真实小批次的入口相同，必须显式指定独立的输入与工作目录：

```bash
uv run --all-groups python scripts/run_rf_pipeline.py --input-root raw-data/pilot/DroneRF --workspace data/staging/rf-real-pilot --window-size 10000 --license-status unknown
```

输入名称必须匹配 `<五位BUI><L或H>_<segment>.csv`。最多 32 个资产，遇到同一 BUI/segment 下的重复 band 会失败，避免不同目录被错误合并。未知标签、采样率和 L/H 频段含义不推断。许可参数应保留已审核事实；示例使用 `unknown`。原始文件不写回、不删除。

## 接口与 ID

已复制交付包四个 `multimodal_*.v1.schema.json` 到项目 `schemas/`，供独立导入校验；未改写成员定义。reader/算子副本位于 `scripts/cleaning_ops/sensor_mappers.py`，原交付 SHA-256 为 `049da10b0dadd8132aaa3f5407a82830a17b8919a759f6c32665f5503445573c`。归属和限制来自 `datasets/multimodal_cleaning_handoff_20261101/README_HANDOFF.md` 与包内复现报告；不运行其固定目录 runner/exporter。

保留实际 v1 规则：asset 为 `asset:SHA256('DroneRF/'+相对路径)`，chunk 为 `chunk:SHA256(asset_id+'/'+start)`，关联组为 `assoc:SHA256('DroneRF/'+bui+'/'+segment)`。这些是路径派生 ID，源文件内容哈希单独保存；更换相对路径会改变资产和切片 ID。本地不把规划中的内容寻址规则冒充成员当前算法。

`assets.jsonl / chunks.jsonl / associations.jsonl / anomalies.jsonl` 是新导入入口；与旧 metadata CRUD 的 `records_v1` 分开存储。导入执行 Schema、来源注册、许可字段、重复 ID、父资产、关联成员、异常引用检查。RF 会逐文件核验源 SHA-256，再核验每个窗口的 float64 小端哈希、有限值个数及完整无重叠覆盖；不信任历史路径或只有统计信息的向量。

已有交付只导入元数据和图：

```bash
uv run python scripts/import_multimodal.py --input datasets/datajuicier/DroneRF --home data/local/rf-delivery
```

增加 `--raw-root <目录>` 后，`workspace:/xxx` 映射到 `<目录>/xxx`，拒绝绝对路径、`..` 和符号链接逃逸。必须保持 URI 后的相对目录层级。没有真实载荷时不会伪造向量或宣称重算成功。Anti-UAV300/MMAUD 也可以按同一合同导入元数据与关联；仅 DroneRF/rf 提供载荷向量化。单个 JSONL 当前上限 200,000 条，Anti 大索引需要先生成带完整引用的小批次；多批聚合及全量流式入库仍待实现。

每个 `--home` 是**一个 bundle 的完整快照**，新导入切换当前快照，不是跨数据集自动追加。为不同批次/数据集选择不同 home，不能将它误用为全量汇总入口。

## 向量计算的实际含义

当前实现 `rf-relative-spectrum-17-v1`：对真实窗口做幅值缩放，计算 rFFT 功率谱，取 DC 功率与 16 个等分频率区间的功率和，再进行 L2 归一化，得到 17 维 float32，使用 cosine 距离。没有训练权重，也不调用语言模型或外部 API；采样率未知时只有相对频率，不能解释为物理 Hz。该特征对幅值缩放不敏感，也丢失相位等信息，不能用于证明目标身份。

NaN/无穷、少于四个点及全零窗口不向量化，但其元数据、异常和结构关系保留，并在收据中记录跳过原因。每个向量关联原 chunk ID；数据库记录编码器名称、维度、距离、代码/Schema/输入哈希。图像、视频、点云和 RF 不能混用一个向量空间；图像模型及跨模态识别尚未接入。

LanceDB 小样本采用精确扫描，无需建立 ANN 索引。查询与入库使用同一特征程序和 cosine 距离，见 [LanceDB 向量检索文档](https://docs.lancedb.com/search/vector-search)。实际清洗仍通过 `dj-process --config`，见 [Data-Juicer 处理文档](https://datajuicer.github.io/data-juicer/en/main/docs/ProcessData.html)。Windows 使用显式 local dataset 配置，并为 spawn 子进程传递算子模块路径，避免历史脚本在新目录无法导入自定义算子。

## 关系与图扩展

SQLite 存储独立的 nodes/edges，外键约束保证引用；LanceDB 存向量。图包含 asset、chunk 和 association 三种节点，边只有：

| 边 | 建立依据 | 含义 |
|---|---|---|
| chunk → asset，`derived_from` | chunk.asset_id | 切片来源 |
| asset/chunk → association，`member_of` | association.members | 进入某个关联组 |

关联组完整保存方法、质量标记、时间差及同步状态。`recorded` 表示上游记载了该结构，不是确认同一物理目标；MMAUD 的 `NOT_CONFIRMED` 不会升级为同步。尚未创建“同一架无人机”实体或任何 LLM 推断边。

检索先在 LanceDB 取种子 chunk，再沿允许的边双向 BFS，去重并返回节点、证据边和元数据 batch。默认深度 3，可设 0～6；节点默认最多 200，上限 10,000，边最多 20,000，超过返回 `truncated: true`。返回的 batch 是资产/切片描述和原始 URI，不包含自动读取的全部媒体字节；下游需按授权解析载荷。

RF 的组关联在资产层，因此从 L 切片取到 H 资产需要 3 条边，取到 H 的切片需要 4 条：

```text
L chunk — derived_from — L asset — member_of — 关联组 — member_of — H asset — derived_from — H chunks
```

大模型可以后续辅助生成带证据的语义候选边，但当前确定性结构关系不需要它。自动实体消歧、人工确认、候选/撤回状态机与模型质量评估尚未实现。

## 上层接口

将 `report.json` 中的 `retrieval_home` 作为参数：

```bash
uv run python scripts/serve_multimodal.py --home <retrieval_home> --port 8091
```

在 `http://127.0.0.1:8091/docs` 查看和试用接口：

- `GET /health`：当前快照和构建收据。
- `POST /expand`：`{"seeds":["chunk:..."],"depth":4,"max_nodes":200,"edge_types":["derived_from","member_of"]}`。
- `POST /search/rf`：`{"samples":[0.1,0.2,0.3,0.4],"top_k":1,"depth":4,"max_nodes":200}`，samples 必须是待查询的实际 RF 数值。

服务仅监听 localhost。这是内部本地接口，没有远程部署、多用户授权或图像上传搜索功能。

## 失败恢复与测试

每次导入先在新 generation 中完成 SQLite、LanceDB 和回读检查，成功后原子替换 `CURRENT.json`；查询每个请求只读取一个 generation。中断留下未发布目录，不影响旧快照。相同输入、实现和编码器重复导入会复用当前快照；原件仍重验。写入用独占锁串行化，崩溃遗留 `import.lock` 时需确认无导入进程再人工移除。不会自动删除历史快照；快照保留和磁盘回收需后续制定。

```powershell
$env:RUN_DJ_INTEGRATION='1'
uv run --all-groups python -m unittest discover -s tests -v
```

常规测试含实际 LanceDB 查询、关联展开、API、原件/窗口哈希篡改、孤立引用、URI 越界、未确认同步保留和两库写入中途失败。环境变量开启额外的真实 Data-Juicer CLI 端到端测试；不设置时该项明确标记 skipped，不能算作清洗复现通过。

具体本地执行证据见 `data/reports/local_multimodal_validation_20261103.json`。验收范围是合成 RF 小样本和小图；三个历史批次不等于这次独立重跑，尚未验收全量原始数据、视频解码、点云处理或服务器现状。
