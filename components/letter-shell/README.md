# ECOS Letter Shell 回调约定

SDK 的 C 命令表仍通过 `SHELL_CMD_ITEM` 初始化。注册宏通过 C11 `_Generic` 记录回调类型；不要手工填充函数指针或将真实函数转换成其他原型。结构体布局有变动，迁移时请全量重新编译。

- `SHELL_TYPE_CMD_MAIN`：`int (int, char **)` 或 `void (int, char **)`，参数包括命令名。
- `SHELL_TYPE_CMD_FUNC`：`int` 返回值、零至十五个 `size_t` 参数，数量受 `SHELL_PARAMETER_MAX_NUMBER - 1` 限制。缺省参数只有显式配置 `SHELL_CMD_PARAM_NUM` 才补零。其他原型请写适配器。
- 内置适配：`void (void)`、`void (char *)`、`int (char *, size_t)` 和七参数 `SHELL_AGENCY_FUNC`。字符串参数即便以数字开头也按字符串处理。无效回调或参数数量错误返回负值。
- 节点变量：`get(void *)`、`set(void *, int)` 均返回 `int`。只有一个 `int` 参数的旧 setter 应改用 `.setValue` 字段。

这些检查面向静态命令表，不能验证任意执行地址的原型。不要向非可信输入开放调试执行命令。
