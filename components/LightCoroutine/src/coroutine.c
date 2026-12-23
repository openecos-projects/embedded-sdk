#include "coroutine.h"
#include "ecos/log.h"
#include <stddef.h>

static task_t avail_tasks[MAX_TASK_NUM];
static uint8_t suspended[MAX_TASK_NUM];
static uint32_t resume_cnt;
static uint32_t suspend_cnt;
static uint32_t generation;

/* Callers may keep a copy of the handle. A recycled slot must not accept it. */
static int valid(const task_t *task)
{
    return task && task->id >= 0 && task->id < MAX_TASK_NUM && task->func &&
           avail_tasks[task->id].func == task->func &&
           avail_tasks[task->id].generation == task->generation;
}

task_t create_task(int id, func_t func, void *args)
{
    if (id < 0 || id >= MAX_TASK_NUM || !func || avail_tasks[id].func)
        return (task_t){ .id = -1 };
    avail_tasks[id] = (task_t){ .id = id, .func = func, .args = args,
                                .generation = ++generation };
    suspended[id] = 0;
    ++resume_cnt;
    return avail_tasks[id];
}

void delete_task(task_t *task)
{
    if (!valid(task))
        return;
    if (suspended[task->id])
        --suspend_cnt;
    else
        --resume_cnt;
    avail_tasks[task->id].func = NULL;
    task->func = NULL;
}

void suspend_task(task_t *task)
{
    if (valid(task) && !suspended[task->id]) {
        suspended[task->id] = 1;
        --resume_cnt;
        ++suspend_cnt;
    }
}

void resume_task(task_t *task)
{
    if (valid(task) && suspended[task->id]) {
        suspended[task->id] = 0;
        ++resume_cnt;
        --suspend_cnt;
    }
}

#ifdef USE_IDLE_TASK
static void idleHook(void)
{
    (void)ECOS_LOGI("light-coroutine", "enter idle task");
    (void)ECOS_LOGI("light-coroutine", "suspend tasks: %u", (unsigned)suspend_cnt);
    (void)ECOS_LOGI("light-coroutine", "resume tasks: %u", (unsigned)resume_cnt);
    (void)ECOS_LOGI("light-coroutine", "exit idle task");
}
#endif

void task_scheduler(int round)
{
    while (round == -1 || round > 0) {
        for (int i = 0; i < MAX_TASK_NUM; ++i) {
            if (avail_tasks[i].func && (!suspended[i] || EXEC_WAIT_POLICY))
                avail_tasks[i].func(&avail_tasks[i]);
        }
#ifdef USE_IDLE_TASK
        idleHook();
#endif
        if (round > 0)
            --round;
    }
}
