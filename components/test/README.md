# ECOS C 测试框架

组件 ID 为 `test`，CMake Target 为 `ecos::test::runner`，公共头文件为 [ecos/test.h](include/ecos/test.h)。在 Example 的 `components` 中加入 `test` 即可。该组件只声明 `libc` 依赖，通过静态表注册用例，不分配堆内存，不需要专用链接段、UART、Shell 或 RTOS。没有选择 `test` 的工程不引入运行器。

## 最小宿主程序

将下列程序保存为 `testdir/test-demo/main.c`。静态表顺序就是执行顺序。可以在同一源文件中使用 `ECOS_TEST_CASE(fn)`，也可以写 `{ "name", fn }` 指定名称。名称在一个套件内必须唯一。

```c
#include <ecos/test.h>

static void clear_buffer(ecos_test_context_t *ctx)
{
    unsigned char *bytes = ecos_test_fixture(ctx);
    memset(bytes, 0, 4);
}

static void zeroed(ecos_test_context_t *ctx)
{
    const unsigned char expected[4] = {0};
    ECOS_TEST_ASSERT_MEM_EQ(ctx, expected, ecos_test_fixture(ctx), sizeof(expected));
}

int main(void)
{
    static const ecos_test_case_t cases[] = { ECOS_TEST_CASE(zeroed) };
    static const ecos_test_suite_t suite = {
        .cases = cases,
        .count = sizeof(cases) / sizeof(cases[0]),
        .setup = clear_buffer
    };
    unsigned char bytes[4] = {1, 2, 3, 4};
    ecos_test_summary_t summary;
    int rc = ecos_test_run(&suite, bytes, NULL, NULL, &summary);
    return rc != 0 || summary.passed != 1;
}
```

从 SDK 根目录用宿主 C 编译器运行，成功返回 0。

```sh
cc -std=c11 -Wall -Wextra -Werror -Icomponents/test/include \
  components/test/src/test.c testdir/test-demo/main.c -o testdir/test-demo/demo
testdir/test-demo/demo
```

板端示例见 [test-smoke](../../examples/validation/test-smoke/README.md)。

## 生命周期与错误处理

`ecos_test_run(suite, fixture, report, user, summary)` 同步执行。`suite`、用例数组和 `summary` 必填。用例不能为空，名称非空且不重复，函数指针有效。执行前扫描整张表，重名检查使用两层循环，适合小型套件。表和名称在运行期间保持不变。

| 返回值 | 含义 |
| --- | --- |
| `-1` | 参数或表无效，不执行任何用例。若提供了 `summary`，三个计数均清零 |
| `0` | 没有失败。可能全部跳过，验收方需另查必测项是否执行 |
| `1` | 至少一次失败，其他用例继续运行 |

每个用例独立创建上下文，依次执行 `setup`、用例主体、`teardown`、统计、`report`。前后置动作和报告函数均可留空。`fixture` 指向调用者提供的共享数据，可通过 `ecos_test_fixture(ctx)` 访问。框架不清零调用者的数据。`user` 只传给报告函数。

- `setup` 失败或跳过时不执行主体。只要控制流正常返回，`teardown` 仍执行一次，因此清理函数需能处理初始化到一半的资源。
- 清理阶段失败或请求跳过时，最终结果为失败，`teardown_failed` 置位。已有失败保留首次失败的位置和描述，清理失败可以覆盖先前的跳过。
- `report(const ecos_test_result_t *result, void *user)` 每个用例调用一次。`name`、`status`、`phase`、`file`、`line`、`detail` 和 `teardown_failed` 描述本次结果。通过时 `phase` 为 `ECOS_TEST_BODY`，没有诊断位置。上下文和结果对象仅在本次回调期间借用。保存报告时按需复制字符串，显式提供的原因要保持有效至报告结束。
- 框架没有抢占、故障隔离或超时中止机制。异常、死循环、复位可能阻止清理和报告，涉及设备的用例需另设独立超时与恢复方案。

## 断言

下表宏的第一个参数均为 `ctx`。断言失败和跳过会立即从**当前 `void` 函数**返回。在辅助函数内使用时，外层调用者仍会继续运行。推荐将断言放在用例、前置或清理函数本体。比较操作数各求值一次，遵守 C 的类型转换和求值顺序规则。

| 宏 | 条件或行为 |
| --- | --- |
| `ECOS_TEST_ASSERT(ctx, expr)` | 表达式为真 |
| `ECOS_TEST_ASSERT_EQ(ctx, expected, actual)` | 用 C 的 `==` 比较整数或兼容指针 |
| `ECOS_TEST_ASSERT_NULL(ctx, ptr)`、`ECOS_TEST_ASSERT_NOT_NULL(ctx, ptr)` | 空指针、非空指针 |
| `ECOS_TEST_ASSERT_STR_EQ(ctx, a, b)` | 两个非空指针指向内容相同的 NUL 结尾字符串 |
| `ECOS_TEST_ASSERT_MEM_EQ(ctx, a, b, size)` | 比较指定字节数，长度为零时允许空指针 |
| `ECOS_TEST_FAIL_NOW(ctx, detail)` | 立即失败，记录说明和源码位置 |
| `ECOS_TEST_SKIP(ctx, reason)` | 跳过并记录原因 |

`ECOS_TEST_PASS`、`ECOS_TEST_FAIL`、`ECOS_TEST_SKIPPED` 是软件执行结果。实板验收中的 `BLOCKED` 与 `N/A` 需要结合测试条件单独判定，见[证据等级](../../docs/hardware/validation.md)。
