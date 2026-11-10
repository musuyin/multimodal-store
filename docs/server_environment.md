# 服务器数据与检索

## 数据到位情况

| 数据 | 服务器位置 | 已核实范围 |
| --- | --- | --- |
| [DroneRF v1](https://data.mendeley.com/datasets/f4c2b4n755/1) | 项目内 `raw-data/downloaded/` | 23 个官方 RAR，约 4.03 GB，全部通过 SHA-256 校验。 |
| [MMAUD UG2+](https://cvpr2024ug2challenge.github.io/dataset24_t5.html) | `~/dataset-downloads/MMAUD-UG2-val-20261110/val.zip` | 5.33 GB 验证包已通过大小、SHA-256 和 ZIP 校验。[MMAUD 完整发布](https://huggingface.co/datasets/Yuan-Shenghai/MMAUD)另有约 372.70 GB。 |
| [Anti-UAV300](https://github.com/ZhaoJ9014/Anti-UAV) | `~/dataset-downloads/Anti-UAV300-full-20261110/` | 官方 ZIP 约 6.04 GB。任务的 `partial/` 保存断点，`download.log` 记录进度，SHA-256 验收后归档到 `files/`。 |

原始归档可以保留在现有目录，处理时按原路径读取，抽样和索引写到项目的 `data/staging/`。Data-Juicer 的 12 个交付 JSONL 已在服务器的 `data/staging/datajuicier-delivery-20261110/`，可用 [交付清单](../data/reports/datajuicier_delivery_audit.json) 核对。

## 启动已有快照

在 Windows PowerShell 中把 `$server` 设为本机 SSH 登录地址，再用本地端口转发登录。

```powershell
ssh -F none -o StrictHostKeyChecking=yes -o ExitOnForwardFailure=yes -L 127.0.0.1:8091:127.0.0.1:8091 $server
```

在服务器启动 RF 快照，保持会话打开。

```bash
cd ~/rag-data-collector
.venv/bin/python scripts/serve_multimodal.py \
  --home data/staging/server-rf-real-20261110.4dM11a/work/run-da52754fb974402da782dd3ada1a93d6/retrieval
```

本机打开 [Swagger](http://127.0.0.1:8091/docs)，通过 `GET /health` 查看快照，通过 `POST /search/rf` 查询。要试用 MMAUD 关系查询，将 `--home` 换成 `data/staging/server-mmaud-pilot-20261110.XAWJ0N/retrieval`，使用 `POST /expand`。[查询样例与导入步骤](local_multimodal_pipeline.md)

## 下载与同步

服务器外网通过 SSH 反向转发连接 Windows HTTP 代理。Windows 代理监听 `7897` 时，另开终端执行以下命令。保持代理和 SSH 会话在线，服务器下载器使用 `http://127.0.0.1:12334`。

```powershell
ssh -F none -N -T -o StrictHostKeyChecking=yes -o ExitOnForwardFailure=yes -o ServerAliveInterval=60 -o ServerAliveCountMax=3 -R 127.0.0.1:12334:127.0.0.1:7897 $server
```

下载暂停后保留任务目录和断点文件，恢复隧道后用原任务续传。代码同步走 Git bundle 和 SCP，先核对服务器工作区，再用 `git merge --ff-only FETCH_HEAD` 更新并比对两侧提交。大文件在受控目录单独交接，Git 保留哈希和报告。

## 验收范围

- **DroneRF** 已用官方 segment 0 的 L/H 样本跑通清洗、2,000 个窗口入库、自查询和 L/H 关系回查。全量及陌生样本检索质量待验收。
- **MMAUD** 已在验证集 16 个序列中读取 64 个样本，全部 16 次关系查询返回相机、两路 LiDAR 和雷达。13 个空数组保留告警，时间同步状态为 `NOT_CONFIRMED`。

[服务器初验报告](../data/reports/server_pilot_validation_20261110.json)
