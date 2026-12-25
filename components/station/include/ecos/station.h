#ifndef ECOS_STATION_H
#define ECOS_STATION_H

#include "ecos/test.h"

/* Initialize the console first. One foreground session per boot. */
int ecos_station_run(const char *suite, const char *build_id, const ecos_test_case_t *cases, unsigned count);

#endif
