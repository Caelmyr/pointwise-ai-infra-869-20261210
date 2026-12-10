# 气动量规装载协议

每个记录为八位小写十六进制 CRC32、一个制表符、UTF-8 JSON 对象和一个换行。校验覆盖制表符之后、换行之前的原始字节。`event` 为事件标识，`gauge` 为量规标识，`kind` 取 `zero` 或 `limit`，`counts` 为原始整数，`generation` 为正整数，`limit` 带 `reference` 指明零位记录。单帧上限为 8192 字节，偏移按从零开始的原始字节计，右端开区间。

`push` 需要 `stream`, `offset`, `data_hex`。`received` 显示读入游标，`frames` 查看事件及来源，`extent` 使用 `stream`, `start`, `stop` 读取相交记录。`close` 需 `stream`。`cassette` 按 `stream` 查状态。`faults` 按 `stream` 查故障，`fault-at` 多带一个 `offset`，`ack-fault` 需要 `fault`, `operator`, `note`。

`install` 和 `readiness` 使用 `stream`, `bench`, `shift`。`mount` 可读 `bench` 的当前版本或指定 `installation`，`history` 需 `bench`。`read-gauge` 需要 `bench`, `gauge`, `counts`，也可带 `installation`。

`preview-bytes` 查看局部报文，可带 `origin` 和 `complete`。`streams` 可按 `closed` 筛选。`repair-handoff` 读取 `stream` 的未确认范围，`repair-summary` 查累计处理状态。`event` 以 `stream` 与 `event` 查看原始位置。`gauge-sources` 和 `max-span` 汇总指定流。`compare-cassettes` 需 `from_stream`, `to_stream`，`compare-mounts` 对照同一 `bench` 的 `earlier` 与 `later`。`shift-mount` 需 `bench`, `shift`。`read-gauges` 在 `read-gauge` 的 `bench` 和可选 `installation` 上传一组 `measurements`。
