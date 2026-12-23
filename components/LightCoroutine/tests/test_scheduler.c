#include <stddef.h>
#include "coroutine.h"
#define CHECK(c) do { if (!(c)) return __LINE__; } while (0)
static int calls[MAX_TASK_NUM];
static void worker(task_t *task) { ++calls[task->id]; }

int main(void)
{
    CHECK(create_task(-1, worker, NULL).id == -1);
    CHECK(create_task(MAX_TASK_NUM, worker, NULL).func == NULL);
    CHECK(create_task(0, NULL, NULL).func == NULL);
    task_t a = create_task(0, worker, NULL);
    task_t old = a;
    task_t b = create_task(1, worker, NULL);
    task_t c = create_task(MAX_TASK_NUM - 1, worker, NULL);
    CHECK(create_task(0, worker, NULL).id == -1);
    suspend_task(&c);
    suspend_task(&c);
    task_scheduler(2);
    CHECK(calls[0] == 2 && calls[c.id] == 0);
    suspend_task(&b);
    task_scheduler(1);
    CHECK(calls[c.id] == 1); /* wait policy polls when suspended >= ready */
    resume_task(&b);
    resume_task(&b);
    task_scheduler(1);
    CHECK(calls[c.id] == 1);
    delete_task(&a);
    delete_task(&a);
    a = create_task(0, worker, NULL);
    delete_task(&old);
    suspend_task(NULL);
    resume_task(NULL);
    delete_task(NULL);
    task_scheduler(1);
    CHECK(calls[0] == 5 && calls[c.id] == 1);
    delete_task(&a);
    delete_task(&b);
    delete_task(&c);
    task_scheduler(1);
    CHECK(calls[0] == 5);
    return 0;
}
