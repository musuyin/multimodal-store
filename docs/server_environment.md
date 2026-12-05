# multimodal-store 服务器数据与检索

## 数据到位情况

| 数据 | 服务器位置 | 已核实范围 |
| --- | --- | --- |
| [DroneRF v1](https://data.mendeley.com/datasets/f4c2b4n755/1) | `/data/archive-hdd/multimodal-store-data/raw-data/downloaded/` | 23 个官方 RAR，约 4.03 GB，迁移时全部重新通过 SHA-256 校验。项目内的 `raw-data/downloaded/` 指向该目录。 |
| [MMAUD UG2+](https://cvpr2024ug2challenge.github.io/dataset24_t5.html) | `~/dataset-downloads/MMAUD-UG2-val-20261110/val.zip` | 5.33 GB 验证包已通过大小、SHA-256 和 ZIP 校验。 |
| [MMAUD 完整发布](https://huggingface.co/datasets/Yuan-Shenghai/MMAUD) | `/data/archive-hdd/multimodal-store-data/MMAUD-full/` | 固定版本包含 83,488 个文件，约 372.70 GB。`partial/` 保存断点，`files/` 存放已通过大小和 SHA-256 核验的文件。 |
| [Anti-UAV300](https://github.com/ZhaoJ9014/Anti-UAV) | `~/dataset-downloads/Anti-UAV300-full-20261110/` | 官方 ZIP 约 6.04 GB。任务的 `partial/` 保存断点，`download.log` 记录进度，SHA-256 验收后归档到 `files/`。 |

原始归档可以保留在现有目录，处理时按原路径读取，抽样和索引写到项目的 `data/staging/`。Data-Juicer 的 12 个交付 JSONL 已在服务器的 `data/staging/datajuicier-delivery-20261110/`，可用 [交付清单](../data/reports/datajuicier_delivery_audit.json) 核对。

## 启动已有快照

在 Windows PowerShell 中把 `$server` 设为本机 SSH 登录地址，再用本地端口转发登录。

```powershell
ssh -F none -o StrictHostKeyChecking=yes -o ExitOnForwardFailure=yes -L 127.0.0.1:8091:127.0.0.1:8091 $server
```

在服务器启动 RF 快照，保持会话打开。

```bash
cd ~/multimodal-store
.venv/bin/python scripts/serve_multimodal.py \
  --home data/staging/server-rf-real-20261110.4dM11a/work/run-da52754fb974402da782dd3ada1a93d6/retrieval
```

本机打开 [Swagger](http://127.0.0.1:8091/docs)，通过 `GET /health` 查看快照，通过 `POST /search/rf` 查询。要试用 MMAUD 关系查询，将 `--home` 换成 `data/staging/server-mmaud-pilot-20261110.XAWJ0N/retrieval`，使用 `POST /expand`。[查询样例与导入步骤](local_multimodal_pipeline.md)

## 下载与同步

MMAUD 全量任务由 `rag-download-mmaud.service` 托管，通过服务器本地的 Mihomo 代理下载。独立的 `rag-mmaud-watchdog.service` 每 15 秒检查下载进程。临时网络错误导致退出，或持续 10 分钟没有文件读写进展时，监控会从 15 秒开始指数退避，最长等 15 分钟，确认代理和下载端点可达后用原任务目录续传。读盘校验已有文件也算进展。证书校验失败、访问被拒、限流、哈希不符和磁盘错误会保留暂停状态。两个服务在 SSH 退出后继续运行。

在服务器查看代理、下载服务和磁盘状态。

```bash
systemctl --user status rag-mihomo.service rag-download-mmaud.service rag-mmaud-watchdog.service
journalctl --user -u rag-download-mmaud.service -u rag-mmaud-watchdog.service -f
df -hT /data/archive-hdd/multimodal-store-data
```

手动停止下载后，监控会保留停止状态。排除错误后，可保留原任务目录并运行 `systemctl --user restart rag-download-mmaud.service` 续传。

下载器恢复时先处理清单中的缺失项。归档文件的 SHA-256 校验结果记录在任务目录的 `verification.sqlite3`，只有清单哈希和文件状态都一致时才复用结果。新文件仍在归档前核对大小和 SHA-256，已归档文件发生变化会重新校验。

需要临时使用 Windows 代理时，可以保留 SSH 反向转发作为备用入口。Windows 代理监听 `7897` 时，另开终端执行以下命令，使用这个入口的下载器连接 `http://127.0.0.1:12334`。

```powershell
ssh -F none -N -T -o StrictHostKeyChecking=yes -o ExitOnForwardFailure=yes -o ServerAliveInterval=60 -o ServerAliveCountMax=3 -R 127.0.0.1:12334:127.0.0.1:7897 $server
```

代码同步走 Git bundle 和 SCP，先核对服务器工作区，再用 `git merge --ff-only FETCH_HEAD` 更新并比对两侧提交。大文件在受控目录单独交接，Git 保留哈希和报告。

## 验收范围

- **DroneRF** 已用官方 segment 0 的 L/H 样本跑通清洗、2,000 个窗口入库、自查询和 L/H 关系回查。全量及陌生样本检索质量待验收。
- **MMAUD** 已在验证集 16 个序列中读取 64 个样本，全部 16 次关系查询返回相机、两路 LiDAR 和雷达。13 个空数组保留告警，时间同步状态为 `NOT_CONFIRMED`。

[服务器初验报告](../data/reports/server_pilot_validation_20261110.json)
