# 量规匣装载设计

- `wire_frames` 负责从字节分块读可诊断帧，从 `push` 操作。
- `instrument_record` 负责校验业务读数和身份关联，从 `frames` 操作。
- `run_ledger` 负责接收及关闭物流流，从 `received` 操作。
- `cassette_assembly` 负责检查零位和边界是否成对，从 `cassette` 操作。
- `repair_queue` 负责定位并登记坏帧字节范围，从 `faults` 操作。
- `bench_receiver` 负责装载匣并比较量规结果，从 `read-gauge` 操作。
- `dock_console` 负责查看字节范围和装载准备状态，从 `readiness` 操作。

帧处理保留以字节为单位的原始范围。流水库把读入水位和已完帧放到同一事务中，关流将不完整尾记作坏帧。坏帧位置可按实际范围定位。量规匣先汇总可确认的零位和边界，再将可装匣的读数固化到工位安装历史。
