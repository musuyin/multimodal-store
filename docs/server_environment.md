# 服务器部署、数据进度与续传

## 数据到位情况

以下为 **2026-11-10（北京时间）** 的服务器检查结果。完整性按表中列出的版本和文件范围判断。

| 数据 | 服务器上的范围 | 完整性与验收 |
|---|---|---|
| DroneRF v1 | 登记的 23 个官方 RAR，合计 4,027,462,446 字节，位于 `raw-data/downloaded/` | **23/23 完整**。服务器逐包重算 SHA-256，与批准清单和迁移记录一致。已有 10000 L/H 的 segment 0 抽检报告。全量 CSV 内容检查及真实 RF 清洗、入库、检索验收待做。 |
| MMAUD UG2+ | 单个验证集归档 `val.zip`，预期 5,325,448,505 字节，存放在仓库外 `~/dataset-downloads/MMAUD-UG2-val-20261110/` | **验证集下载中**。20:07 确认从 317,719,552 字节的旧断点续传到 325,059,584 字节（6.1%）。下载目标仅覆盖验证集归档，其他 split 不在此任务范围。 |
| Anti-UAV300 | 项目仓库有数据卡和历史验收记录 | 服务器项目的原始存储和本次检查的受控下载目录里未找到原始视频包，服务器侧完整性待确认。 |

本地合成 RF 样本的 Data-Juicer、向量入库和关系检索结果见 [小样本验收说明](local_multimodal_pipeline.md)。服务器的真实 RF 数据可用于下一轮小样本验收。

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
