#include "shell_ext.h"
#include <string.h>
#define CHECK(c) do { if (!(c)) return __LINE__; } while (0)

static int sum7(size_t a, size_t b, size_t c, size_t d, size_t e, size_t f, size_t g)
{
    return (int)(a + b + c + d + e + f + g);
}
static int called;
static void action(void) { ++called; }
static void path(char *name) { called = strcmp(name, "123") == 0 ? 2 : -1; }
static int set(char *name, size_t value) { return *name == 'n' ? (int)value : -1; }

ShellCommand *shellSeekCommand(Shell *s, const char *n, ShellCommand *b, unsigned short l)
{
    (void)s; (void)n; (void)b; (void)l;
    return NULL;
}
size_t shellGetVarValue(Shell *s, ShellCommand *cmd) { (void)s; (void)cmd; return 0; }

int main(void)
{
    ShellCommand sum = SHELL_CMD_ITEM(SHELL_CMD_TYPE(SHELL_TYPE_CMD_FUNC), sum, sum7, sum);
    ShellCommand clear = SHELL_CMD_ITEM(SHELL_CMD_TYPE(SHELL_TYPE_CMD_FUNC), clear, action, clear);
    ShellCommand cd = SHELL_CMD_ITEM(SHELL_CMD_TYPE(SHELL_TYPE_CMD_FUNC), cd, path, cd);
    ShellCommand var = SHELL_CMD_ITEM(SHELL_CMD_TYPE(SHELL_TYPE_CMD_FUNC), var, set, set);
    ShellCommand missing = SHELL_CMD_ITEM(SHELL_CMD_TYPE(SHELL_TYPE_CMD_FUNC), missing, NULL, missing);
    char *args[] = {"sum", "1", "2", "3", "4", "5", "6", "7"};
    CHECK(shellExtRun(NULL, &sum, 8, args) == 28);
    CHECK(shellExtRun(NULL, &sum, 7, args) < 0);
    CHECK(shellExtRun(NULL, &sum, SHELL_PARAMETER_MAX_NUMBER + 1, args) < 0);
    CHECK(shellExtRun(NULL, &missing, 1, args) < 0);
    CHECK(shellExtRun(NULL, &clear, 2, args) < 0 && !called);
    CHECK(shellExtRun(NULL, &clear, 1, args) == 0 && called == 1);
    char numeric[] = "123", name[] = "name";
    args[1] = numeric;
    CHECK(shellExtRun(NULL, &cd, 2, args) == 0 && called == 2);
    args[1] = name;
    CHECK(shellExtRun(NULL, &var, 3, args) == 2);
    return 0;
}
