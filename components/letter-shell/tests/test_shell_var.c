#include "shell.h"

#include <assert.h>
#include <stdint.h>

/* Keep the host fixture linkable when section garbage collection is unavailable. */
const ShellCommand shellCommandList[1] = { { 0 } };
const unsigned short shellCommandCount = 0;

extern size_t shellGetVarValue(Shell *shell, ShellCommand *command);

static size_t agency_value;

static void record_agency_value(size_t value)
{
    agency_value = value;
}

SHELL_AGENCY_FUNC(record_agency_value, p1)

static unsigned short recorded_bytes;

static short record_output(char *data, unsigned short size)
{
    for (unsigned short i = 0; i < size; ++i)
        assert(data[i] == 'x');
    recorded_bytes = size;
    return (short)size;
}

static void test_print_truncation(void)
{
    Shell shell = {0};
    char text[SHELL_PRINT_BUFFER + 2];
    shell.write = record_output;
    for (size_t i = 0; i < sizeof(text); ++i)
        text[i] = 'x';
    for (size_t n = SHELL_PRINT_BUFFER - 1; n <= SHELL_PRINT_BUFFER + 1; ++n) {
        text[n] = 0;
        recorded_bytes = 0;
        shellPrint(&shell, "%s", text);
        assert(recorded_bytes == SHELL_PRINT_BUFFER - 1);
        text[n] = 'x';
    }
}

int main(void)
{
    char text[] = "hello";
    int number = -42;
    ShellCommand string_var = SHELL_VAR_ITEM(
        SHELL_CMD_PERMISSION(0) | SHELL_CMD_TYPE(SHELL_TYPE_VAR_STRING),
        text, text, text variable);
    ShellCommand pointer_var = SHELL_VAR_ITEM(
        SHELL_CMD_PERMISSION(0) | SHELL_CMD_TYPE(SHELL_TYPE_VAR_POINT),
        address, text, pointer variable);
    ShellCommand integer_var = SHELL_VAR_ITEM(
        SHELL_CMD_PERMISSION(0) | SHELL_CMD_TYPE(SHELL_TYPE_VAR_INT),
        number, &number, integer variable);

    ShellCommand key = {0};
    key.attr.value = SHELL_CMD_PERMISSION(127) | SHELL_CMD_TYPE(SHELL_TYPE_KEY)
        | SHELL_CMD_ENABLE_UNCHECKED | SHELL_CMD_DISABLE_RETURN
        | SHELL_CMD_READ_ONLY | SHELL_CMD_PARAM_NUM(7);
    assert(sizeof(key.attr) == sizeof(key.attr.value));
    assert(key.attr.attrs.permission == 127);
    assert(key.attr.attrs.type == SHELL_TYPE_KEY);
    assert(key.attr.attrs.enableUnchecked && key.attr.attrs.disableReturn);
    assert(key.attr.attrs.readOnly && key.attr.attrs.paramNum == 7);

    test_print_truncation();
    assert(shellGetVarValue(NULL, &string_var) == (size_t)(uintptr_t)text);
    assert(shellGetVarValue(NULL, &pointer_var) == (size_t)(uintptr_t)text);
    assert((int)shellGetVarValue(NULL, &integer_var) == -42);
    agencyrecord_agency_value((size_t)(uintptr_t)text, 0u, 0u, 0u, 0u, 0u, 0u);
    assert(agency_value == (size_t)(uintptr_t)text);
    return 0;
}
