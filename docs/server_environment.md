# 服务器部署、数据进度与续传

## 数据到位情况

以下为 **2026-11-10（北京时间）** 的服务器检查结果。完整性按表中列出的版本和文件范围判断。

| 数据 | 服务器上的范围 | 完整性与验收 |
|---|---|---|
| DroneRF v1 | 登记的 23 个官方 RAR，合计 4,027,462,446 字节，位于 `raw-data/downloaded/` | **23/23 完整**。服务器逐包重算 SHA-256，与批准清单和迁移记录一致。已有 10000 L/H 的 segment 0 抽检报告。全量 CSV 内容检查及真实 RF 清洗、入库、检索验收待做。 |
| MMAUD UG2+ | 验证归档 `~/dataset-downloads/MMAUD-UG2-val-20261110/val.zip`，5,325,448,505 字节 | **验证包完整**。20:23 核对状态为 `complete`，大小、SHA-256 和 ZIP 校验均通过。训练集、测试集及 [MMAUD 完整发布](https://huggingface.co/datasets/Yuan-Shenghai/MMAUD)（约 372.70 GB）不在本次下载范围。 |
| Anti-UAV300 | 官方 `Anti-UAV-RGBT.zip`，6,037,566,331 字节，任务目录 `~/dataset-downloads/Anti-UAV300-full-20261110/` | 20:44 已写入约 1.45 GB。下载器通过 SSH 桥接按 64 MiB 分段续传，按成员二验收清单核对大小与 SHA-256 后发布到 `files/`。进度查看任务目录下的 `download.log` 和 `partial/`。 |

## 服务器初步验证

- **DroneRF**：从已校验的官方归档抽取 BUI 10000 的 segment 0 L/H。真实 Data-Juicer 清洗、窗口哈希复验、LanceDB 和关系图入库通过，生成 2,000 个窗口及向量、2,002 条边。API 自查询命中原切片，能回溯到原 CSV 并扩展到配对 H 资产。默认图扩展达到 200 节点上限并标记截断。此轮验收覆盖一对信号和自查询，检索质量评测及全量验收待做。
- **MMAUD**：从 UG2+ 验证包的 16 个序列抽查 64 个真实文件。每个序列从一个相机帧出发，按文件名时间找最近的两路 LiDAR 和雷达记录。16 次 API 扩展均返回该序列的四类资产，13 个空数组保留告警。时间关联保持 `NOT_CONFIRMED`，视觉向量和跨传感器同步待验证。

可审计的计数、原始文件摘要和验收范围见 [服务器初验记录](../data/reports/server_pilot_validation_20261110.json)。合成 RF 示例和真实样本运行入口见 [小样本运行说明](local_multimodal_pipeline.md)。

## Data-Juicer 清洗交付

服务器上的受控使用目录为 `data/staging/datajuicier-delivery-20261110/`，按 Anti-UAV300、DroneRF、MMAUD 分三个子目录。对应本地交付的 12 个 JSONL 文件共 773,577,661 字节，文件大小、记录数及 SHA-256 见 [清洗交付审计](../data/reports/datajuicier_delivery_audit.json)。载荷通过 SSH 传输并在服务器校验，Git 保存清单和验收摘要。

按数据集选择输入目录。现有单个 JSONL 上限为 200,000 条，Anti-UAV300 的切片和关联文件需要分成引用完整的小批次后再入库。交付索引保留原始载荷定位，原始视频、点云和信号文件仍由各自的归档保存。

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

## SSH 出网桥接

服务器的外网请求走 SSH 反向转发。链路为服务器上的下载器 → 服务器回环端口 `127.0.0.1:12334` → SSH → Windows 上正在监听的 HTTP 代理。2026-11-10 实测 Windows HTTP 代理端口为 `7897`，服务器经桥接访问下载源的 HTTPS CONNECT 返回 200。

在 Windows 上确认代理的实际端口，再在单独的终端运行。把 `<SSH_DEST>` 替换为本机 SSH 配置里的目标或登录地址。

```powershell
ssh -F none -N -T -o StrictHostKeyChecking=yes -o ExitOnForwardFailure=yes -o ServerAliveInterval=60 -o ServerAliveCountMax=3 -o TCPKeepAlive=yes -R 127.0.0.1:12334:127.0.0.1:7897 <SSH_DEST>
```

上面的命令显式指定转发并跳过用户 SSH 配置，避免重复绑定同一个服务器端口。已有 SSH 配置且本机代理恰好监听 `12334` 时，也可用配置里的 `RemoteForward 12334 127.0.0.1:12334`。只读登录时可加 `-o ClearAllForwardings=yes`。

在服务器上检查隧道和 HTTPS 连通性。下面的请求只检查连接和响应头。

```bash
ss -ltn 'sport = :12334'
curl --noproxy '' --proxy http://127.0.0.1:12334 --head --max-time 15 \
  -o /dev/null -w 'CONNECT=%{http_connect} HTTPS=%{http_code}\n' \
  https://drive.usercontent.google.com/
```

保持 Windows 代理和 SSH 隧道在线。服务器上的 `nohup` 进程可以在操作终端退出后继续运行，网络仍依赖 Windows 端的隧道。隧道断开时先恢复转发，再用原目录续传。代理只绑定服务器回环地址。

## MMAUD 验证集续传

服务器仓库外的独立下载任务保留了 `download_mmaud_verified.py`、授权记录、`download_state.json` 和 `val.zip.part`。状态文件记载已提交字节数、累计正文预算和重试次数。保持这两个断点文件配套，并且同一目录只启动一个下载器。

```bash
job="$HOME/dataset-downloads/MMAUD-UG2-val-20261110"
cd "$job" || exit
nohup python3 -B ./download_mmaud_verified.py \
  --output-dir "$job" --proxy http://127.0.0.1:12334 \
  </dev/null >>download-resume.log 2>&1 &
printf '%s\n' "$!" > download-resume.pid

tail -n 10 download-resume.log
ps -p "$(cat download-resume.pid)" -o pid,stat,etime,comm
```

下载器从已提交偏移继续请求，要求返回 HTTP 206 及匹配的 `Content-Range`。8 GB 的响应正文预算和最多 3 次自动重试由状态文件跨重启累计。遇到非预期 Range 响应、预算不足或校验错误时，查看日志和 `pause_reason` 再处理。完成时须同时看到状态 `complete` 和正式文件 `val.zip`。下载器验证预期大小、SHA-256 和 ZIP 后才原子改名。验收后的归档也留在受控目录。

## DroneRF 下载与迁移

下载器默认目标改为 `raw-data/downloaded/`；可用 `--raw-root` 显式指定其他受控目录。原有 `data/raw/` 不自动删除；已有历史收据保留原路径语义。

```bash
uv run python scripts/download_artifacts.py --target DOWNLOAD-DRONERF-RF-DATA-10000-L-RAR --allow-download
```

完整 23 个 v1 工件已登记到 `configs/download_targets.json`，逐文件包含 HTTPS URL、预期 SHA-256、大小上限与许可。11 月 1 日启动的旧下载任务已迁移完成，映射保存在 `data/local/migrations/dronerf_downloads.json`。迁移器仅移动持有 accepted 收据且哈希通过的完整文件，保留原收据。新的 DroneRF 下载使用项目入口。

## 代码同步

服务器无法直连 GitHub 时，从本地已提交的 `main` 创建 Git bundle，经 SCP 送到服务器的仓库外目录。在服务器先检查 `git status`，核对未提交改动并保留备份，再执行 `git bundle verify <bundle>`、`git fetch <bundle> refs/heads/main`、`git merge --ff-only FETCH_HEAD`。最后比对两侧的 `git rev-parse HEAD` 和 `git status --porcelain --untracked-files=no`。原始数据、下载断点、虚拟环境和其他本地生成物留在各自存储位置。

2026-11-10 同步前，服务器在 `4a92a5a`，有 17 个部署相关的未提交文件。逐文件核对后，13 个与本地已提交版本一致，其余 4 个是 README、部署说明、依赖声明和锁文件的旧版本，本地版本包含后续文档修订及 NumPy、Pillow 依赖。真实数据和任务状态另见上面的数据清单。

## 历史环境验收

环境验收应包括版本/import、真实 LanceDB 读写、现有回归测试及一个不读取受限原件的 Data-Juicer 最小 recipe。全量 RF 数据清洗、数值解析、窗口哈希复验、RF embedding、图关系批处理及查询验收属于后续阶段。基础环境成功不等于 GPU 模型或业务质量通过。

2026-11-01 服务器实测：Data-Juicer 1.6.1、LanceDB 0.40.0、PyArrow 26.0.0、PyTorch 2.8.0；CUDA 12.8 在 RTX PRO 4500 Blackwell 上完成矩阵运算。LanceDB/SQLite 读写及离线合成清洗通过，25 项回归测试通过。轻量证据见 [环境检查 JSON](../data/reports/server_environment_check_20261101.json)。该轮验收覆盖运行环境。
