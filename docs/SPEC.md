# 气动量规装载协议

每个记录为八位小写十六进制 CRC32、一个制表符、UTF-8 JSON 对象和一个换行。校验覆盖制表符之后、换行之前的原始字节。`event` 为事件标识，`gauge` 为量规标识，`kind` 取 `zero` 或 `limit`，`counts` 为原始整数，`generation` 为正整数，`limit` 带 `reference` 指明零位记录。单帧上限为 8192 字节，偏移按从零开始的原始字节计，右端开区间。

`push` 需要 `stream`, `offset`, `data_hex`。`received` 显示读入游标，`frames` 查看事件及来源，`extent` 使用 `stream`, `start`, `stop` 读取相交记录。`close` 需 `stream`。`cassette` 按 `stream` 查状态。`faults` 按 `stream` 查故障，`fault-at` 多带一个 `offset`，`ack-fault` 需要 `fault`, `operator`, `note`。

`install` 和 `readiness` 使用 `stream`, `bench`, `shift`。`mount` 可读 `bench` 的当前版本或指定 `installation`，`history` 需 `bench`。`read-gauge` 需要 `bench`, `gauge`, `counts`，也可带 `installation`。

`preview-bytes` 查看局部报文，可带 `origin` 和 `complete`。`streams` 可按 `closed` 筛选。`repair-handoff` 读取 `stream` 的未确认范围，`repair-summary` 查累计处理状态。`event` 以 `stream` 与 `event` 查看原始位置。`gauge-sources` 和 `max-span` 汇总指定流。`compare-cassettes` 需 `from_stream`, `to_stream`，`compare-mounts` 对照同一 `bench` 的 `earlier` 与 `later`。`shift-mount` 需 `bench`, `shift`。`read-gauges` 在 `read-gauge` 的 `bench` 和可选 `installation` 上传一组 `measurements`。

## 关流后的补传（repair）

补传只在 `close` 之后、且流上仍有未恢复故障时使用，入口为 `repair-push`，参数与 `push` 相同（`stream`, `offset`, `data_hex`），单段不超过 8192 字节。它不推进正常流水水位，只把字节写入独立的补丁表，并按原始字节坐标重组：

- 原始分块字节保存在 `stream_chunks`，任何补传都不改写原始报文；已采用的装载记录也永不被覆写。
- 补丁只在**未恢复故障区间内**具权威性。坏 CRC、坏编码等损坏故障的原始基线字节不可信，补丁未覆盖的坐标保持“未知”，不参与组帧；`incomplete-line` 截断故障已收到的字节仍可信，只补缺失尾缀（可越过原水位至多一个帧长）。
- 合法补传：覆盖某个未恢复故障，且与已采用字节、已存补丁在重叠坐标同值。允许从坏帧内部（含半个 UTF-8 字符处）开始，也允许只补后缀；缺前缀时帧保持不可验证，直到前缀补齐。
- 同值重试：同起点同字节幂等，不新增区间；同起点的更长重发在与旧补丁前缀一致时替换未验证补丁，缩短或冲突的重发被拒绝。
- 冲突：在已采用区间写入不同字节，或在故障区间内与已存补丁同坐标不同值，整段拒绝、不落任何字节。与任何故障都不相交的补传也拒绝。
- 只有凑齐某帧从 CRC 头到换行的全部已知字节并通过校验，该帧才替换对应故障记录，台车这一段原始源区间才算恢复；坏段之后的独立合法帧始终可核对，不等待修复。待拼接补丁总量有上限（默认 64 个帧长）。
- 不相关流或不相关故障的水位不会因补传推进；`line-too-long` 超长帧不可恢复。

`repair-coverage` 以 `stream` 查看 `covered_ranges`、`missing_ranges`、`patched_ranges`、`patch_segments`、未恢复故障和 `repaired_complete`；`recoveries` 列出每次成功恢复的原始区间与补丁来源。修复成功会把对应维修票据标记为 recovered。

## 安装代与冻结装载

零位与边界的关联要求同 `gauge` 且同 `generation`；旧安装代的零位不能证明新代边界（记 `generation-mismatch`）。事件身份、安装代、原始字节区间和零位依赖共同决定一个边界可否使用。

工位每个班次只有一次实际装载。提供两种现场策略，本仓库的 `replay` 落地“保留旧匣”：新匣资料不完整时继续用旧匣的两个冻结范围，待新匣全部帧可验证完整后，再走既有 `install` 流程切换。读头在装载时绑定实际安装的匣和已冻结的范围；之后到达的上游报文（含更新一代的匣）不改变已签发的 `installation`，用 `installation` 凭据永远能读回它原来的范围和数值。

