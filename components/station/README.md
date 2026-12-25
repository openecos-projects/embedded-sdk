# 工位协议 v1 固件组件

工程声明 `components: [test, station]`、`requires: [console]` 和 `test.backends: [station]`，配置头提供 `ECOS_STATION_BUILD_ID`。应用初始化 BSP Console 后，在前台调用一次 `ecos_station_run(name, ECOS_STATION_BUILD_ID, cases, count)`。`name` 和有序的静态用例表必须与示例清单一致，套件名、两处空格、十进制用例数和换行合计最多 95 字节。协议字段使用 ASCII，控制台须支持双向通信。

组件依赖 `validation` 和 `driver-uart`。它在发送 READY 前启动等待，校验完整 START、16 位小写十六进制会话号及固定参数，再逐例输出 DATA 和唯一 END。非法输入直接终止，无重试。成功返回 0，断言失败返回 1，通信或参数异常返回负值。主机额外拒绝全部跳过。等待上限、授权和接线见[工位自检示例](../../examples/validation/station-smoke/README.md)，消息格式见[开发手册第六章](../../docs/hardware/development-guide-v4.md)。
