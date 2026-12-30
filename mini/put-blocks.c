// SPDX-License-Identifier: GPL-2.0-only
/*
 * put-blocks FILE FIRST COUNT direct|cached
 *
 * Writes COUNT random blocks of 4 KiB to FILE from block FIRST on, then calls fsync. The dd of the
 * recovery knows neither direct writes nor fsync. Exit 0 only if everything was written.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

int main(int argc, char **argv)
{
	int direct = argc == 5 && !strcmp(argv[4], "direct"), fd, source;
	long i, first, count;
	void *block;

	if (argc != 5 || (!direct && strcmp(argv[4], "cached")))
		return printf("usage: put-blocks FILE FIRST COUNT direct|cached\n"), 2;
	first = atol(argv[2]);
	count = atol(argv[3]);
	source = open("/dev/urandom", O_RDONLY | O_CLOEXEC);
	fd = open(argv[1], O_WRONLY | O_CREAT | O_CLOEXEC | (direct ? O_DIRECT : 0), 0600);
	if (source < 0 || fd < 0 || posix_memalign(&block, 4096, 4096))
		return printf("%s: %s\n", argv[1], strerror(errno)), 1;
	for (i = 0; i < count; i++)
		if (read(source, block, 4096) != 4096 || pwrite(fd, block, 4096, (first + i) * 4096) != 4096)
			return printf("%s: block %ld: %s\n", argv[1], first + i, strerror(errno)), 1;
	if (fsync(fd))
		return printf("%s: fsync: %s\n", argv[1], strerror(errno)), 1;
	return 0;
}
